// WorkBox: only a text the owner of a number wrote to that same number is passed to the backend.
// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

process.env.WA_BRIDGE_TEST = "1";
process.env.WA_LOG_LEVEL = "silent";
console.log = () => {};
console.warn = () => {};
process.env.WA_BRIDGE_SECRET = "test-secret";
process.env.PORT = "0";

const posts = [];
const mock = http.createServer((req, res) => {
  if (req.method === "GET") { res.writeHead(200); return res.end("ok"); }
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", () => {
    posts.push({ url: req.url, secret: req.headers["x-wa-bridge-secret"], body: JSON.parse(body || "{}") });
    res.writeHead(200, { "content-type": "application/json" });
    res.end("{}");
  });
});

const { readSelfNote } = require("./self_chat");

let bridge;
test.before(async () => {
  await new Promise((r) => mock.listen(0, "127.0.0.1", r));
  process.env.BACKEND_URL = `http://127.0.0.1:${mock.address().port}`;
  bridge = require("./index.js");
  await bridge.baileysReady;
});
test.after(() => { bridge.server.close(); mock.close(); setTimeout(() => process.exit(0), 200).unref(); });
test.beforeEach(() => { posts.length = 0; });

const ME = { id: "919800000001:7@s.whatsapp.net", lid: "100200300:7@lid" };
const MINE = "919800000001@s.whatsapp.net";
const now = () => Math.floor(Date.now() / 1000);
const note = (id, message, key = {}) => ({ key: { remoteJid: MINE, id, fromMe: true, ...key }, message, messageTimestamp: now() });

test("a note to yourself is passed on, with the bridge secret", async () => {
  await bridge.forwardSelfNote("wa_self", ME, note("N1", { conversation: " todo call the bank " }));
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, "/api/whatsapp/hub/webhook/self-message");
  assert.equal(posts[0].secret, "test-secret");
  const { timestamp, ...body } = posts[0].body;
  assert.ok(timestamp > 0);
  assert.deepEqual(body, { session_id: "wa_self", message_id: "N1", jid: MINE, text: "todo call the bank" });
});

test("the same chat under its hidden id, or wrapped as sent from your phone", () => {
  assert.equal(readSelfNote(ME, note("N2", { conversation: "list" }, { remoteJid: "100200300@lid" })).jid, MINE);
  assert.equal(readSelfNote(ME, note("N3", { deviceSentMessage: { message: { conversation: "help" } } })).text, "help");
  assert.equal(readSelfNote(ME, note("N4", { ephemeralMessage: { message: { extendedTextMessage: { text: "undo" } } } })).text, "undo");
});

test("nothing else is passed on", () => {
  const text = { conversation: "task not for WorkBox" };
  const no = [
    note("X1", text, { remoteJid: "919825010001@s.whatsapp.net" }),            // to someone else
    note("X2", text, { fromMe: false }),                                        // from someone else
    note("X3", text, { remoteJid: "12036300@g.us" }),                           // a group
    note("X4", text, { remoteJid: "status@broadcast" }),
    note("X5", { extendedTextMessage: { text: "task x", contextInfo: { isForwarded: true } } }),
    note("X6", { imageMessage: { caption: "task from a photo" } }),
    note("X7", { reactionMessage: { text: "👍" } }),
    { ...note("X8", text), messageTimestamp: now() - 3 * 86400 },               // old
  ];
  for (const msg of no) assert.equal(readSelfNote(ME, msg), null, msg.key.id);
  assert.equal(readSelfNote(undefined, note("X9", text)), null);
});

test("what the bridge sent itself is not read back", async () => {
  await bridge.enqueueSend("wa_self", async () => ({ key: { id: "REPLY1" } }));
  await bridge.forwardSelfNote("wa_self", ME, note("REPLY1", { conversation: "What should it say?" }));
  assert.equal(posts.length, 0);
});
