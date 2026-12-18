// Drives the bridge's push code against a fake backend. Needs the bridge's dependencies installed (npm install).
// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

process.env.WA_BRIDGE_TEST = "1";
process.env.WA_BRIDGE_SECRET = "test-secret";
process.env.PORT = "0";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ── fake backend ────────────────────────────────────────────────────────────
const backend = { inFlight: 0, maxInFlight: 0, requests: 0, messageIds: [], contactJids: [], failNext: 0, delayMs: 60 };
const mock = http.createServer((req, res) => {
  if (req.method === "GET") { res.writeHead(200); return res.end("ok"); }
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", async () => {
    backend.inFlight++;
    backend.maxInFlight = Math.max(backend.maxInFlight, backend.inFlight);
    await sleep(backend.delayMs);
    backend.inFlight--;
    if (backend.failNext > 0) { backend.failNext--; res.writeHead(500); return res.end("boom"); }
    const j = JSON.parse(body || "{}");
    backend.requests++;
    for (const m of j.messages || []) backend.messageIds.push(m.message_id);
    for (const c of j.contacts || []) backend.contactJids.push(c.jid);
    for (const c of j.names || []) backend.contactJids.push(c.jid);
    res.writeHead(200, { "content-type": "application/json" });
    res.end("{}");
  });
});

let bridge;
test.before(async () => {
  await new Promise((r) => mock.listen(0, "127.0.0.1", r));
  process.env.BACKEND_URL = `http://127.0.0.1:${mock.address().port}`;
  bridge = require("./index.js");
  await sleep(300);
});
test.after(async () => {
  bridge.server.close();
  mock.close();
  setTimeout(() => process.exit(0), 200).unref();
});
test.beforeEach(() => {
  Object.assign(backend, { inFlight: 0, maxInFlight: 0, requests: 0, messageIds: [], contactJids: [], failNext: 0 });
  for (const k of Object.keys(bridge._delivered)) delete bridge._delivered[k];
});

// ── synthetic history in the shape Baileys gives ────────────────────────────
function history(chatFrom, chatTo, msgFrom, msgTo) {
  const chats = [], messages = [];
  for (let i = chatFrom; i < chatTo; i++) chats.push({ id: `91900000${String(i).padStart(4, "0")}@s.whatsapp.net`, name: `Client ${i}`, lastMsgTimestamp: 1766000000 + i });
  for (let i = msgFrom; i < msgTo; i++) {
    messages.push({
      key: { remoteJid: `91900000${String(i % 300).padStart(4, "0")}@s.whatsapp.net`, id: `MSG${i}`, fromMe: false },
      message: { conversation: `hello ${i}` }, messageTimestamp: 1766000000 + i, pushName: "x",
    });
  }
  return { chats, messages, contacts: [] };
}

test("five history pieces arriving at once reach the backend one request at a time, each message once", async () => {
  const sid = "wa_test_1";
  const a = history(0, 300, 0, 600);        // messages 0..599
  const b = history(0, 300, 0, 600);        // the same again (the cache push)
  const c = history(0, 300, 300, 900);      // overlaps a half
  const d = history(0, 300, 900, 1200);
  const e = history(0, 300, 1200, 1500);
  await Promise.all([a, b, c, d, e].map((h) => bridge.syncHubHistory(sid, "Test", h.chats, h.messages, h.contacts)));

  assert.equal(backend.maxInFlight, 1, "more than one big push reached the backend at the same time");
  assert.equal(backend.messageIds.length, 1500, `messages sent ${backend.messageIds.length}`);
  assert.equal(new Set(backend.messageIds).size, 1500, "a message was sent twice");
  assert.equal(new Set(backend.contactJids).size, backend.contactJids.length, "a chat was sent twice");
  assert.equal(backend.contactJids.length, 300);
});

test("pushing the same history again sends nothing", async () => {
  const sid = "wa_test_2";
  const h = history(0, 100, 0, 400);
  await bridge.syncHubHistory(sid, "Test", h.chats, h.messages, h.contacts);
  const before = backend.requests;
  assert.ok(before > 0);
  await bridge.syncHubHistory(sid, "Test", h.chats, h.messages, h.contacts);
  assert.equal(backend.requests, before, "a second identical push still sent requests");
});

test("a batch the backend refuses is sent again on the next push, the rest are not", async () => {
  const sid = "wa_test_3";
  const h = history(0, 0, 0, 500);          // two batches of 250 messages, no chats
  backend.failNext = 3;                      // first batch fails all 3 tries (the bridge retries a failed post)
  await bridge.syncHubHistory(sid, "Test", h.chats, h.messages, h.contacts);
  assert.equal(backend.messageIds.length, 250, "only the second batch should have got through");
  await bridge.syncHubHistory(sid, "Test", h.chats, h.messages, h.contacts);
  assert.equal(backend.messageIds.length, 500);
  assert.equal(new Set(backend.messageIds).size, 500);
});

test("a flood of contact names is sent in pieces of at most 250, through the same queue", async () => {
  const sid = "wa_test_4";
  const changed = [];
  for (let i = 0; i < 900; i++) changed.push({ jid: `9188000${String(i).padStart(5, "0")}@s.whatsapp.net`, phone: String(i), name: `Name ${i}` });
  bridge.queueContactNameSync(sid, "Test", changed);
  await sleep(4000 + 2500);                  // the names are sent 4 s after they arrive
  assert.equal(backend.contactJids.length, 900);
  assert.equal(backend.requests, 4);         // 250 + 250 + 250 + 150
  assert.equal(backend.maxInFlight, 1);
});
