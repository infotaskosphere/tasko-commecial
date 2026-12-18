// What the bridge sends the backend for an incoming message: real messages and photos yes, reactions and notices no.
// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

process.env.WA_BRIDGE_TEST = "1";
process.env.WA_LOG_LEVEL = "silent";
// The bridge prints start-up lines at arbitrary moments. These tests are so quick that those lines land between
// the test runner's own result frames and garble them ("Unable to deserialize cloned data"), so keep them quiet here.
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
    posts.push({ url: req.url, body: JSON.parse(body || "{}") });
    res.writeHead(200, { "content-type": "application/json" });
    res.end("{}");
  });
});

let bridge;
test.before(async () => {
  await new Promise((r) => mock.listen(0, "127.0.0.1", r));
  process.env.BACKEND_URL = `http://127.0.0.1:${mock.address().port}`;
  bridge = require("./index.js");
  await bridge.baileysReady;
});
test.after(() => { bridge.server.close(); mock.close(); setTimeout(() => process.exit(0), 200).unref(); });
test.beforeEach(() => { posts.length = 0; });

const JID = "919825010001@s.whatsapp.net";
const msg = (id, message, extra = {}) => ({ key: { remoteJid: JID, id, fromMe: false }, message, messageTimestamp: 1766000000, ...extra });
const sent = () => posts.filter((p) => p.url.endsWith("/webhook/message")).map((p) => p.body);

test("a text message reaches the backend with its words", async () => {
  await bridge.notifyHubIncoming("wa_in_1", "Office", msg("T1", { conversation: "Please send the challan" }, { pushName: "Ramesh" }));
  assert.equal(sent().length, 1);
  assert.deepEqual([sent()[0].body, sent()[0].media_type, sent()[0].contact_name], ["Please send the challan", null, "Ramesh"]);
});

test("reactions, notices and key exchanges are not stored as messages", async () => {
  for (const [i, m] of [{ reactionMessage: { text: "👍" } }, { protocolMessage: { type: 0 } }, { senderKeyDistributionMessage: {} }, null].entries()) {
    await bridge.notifyHubIncoming("wa_in_2", "Office", msg(`R${i}`, m));
  }
  assert.equal(sent().length, 0);
});

test("a photo in a disappearing-message chat is sent as a photo; when it cannot be downloaded its preview is sent", async () => {
  const thumb = Buffer.from("tiny-jpeg-bytes");
  await bridge.notifyHubIncoming("wa_in_3", "Office", msg("P1", { ephemeralMessage: { message: { imageMessage: { mimetype: "image/jpeg", caption: "GST bill", jpegThumbnail: thumb } } } }));
  const b = sent()[0];
  assert.deepEqual([b.media_type, b.body], ["image", "GST bill"]);
  assert.equal(b.media_url, `data:image/jpeg;base64,${thumb.toString("base64")}`);
  assert.equal(b.media_b64, null);
});

test("a photo that cannot be downloaded and has no preview is still a photo, not '[media]'", async () => {
  await bridge.notifyHubIncoming("wa_in_4", "Office", msg("P2", { imageMessage: { mimetype: "image/jpeg" } }));
  const b = sent()[0];
  assert.deepEqual([b.media_type, b.body, b.media_url], ["image", "[image]", null]);
});

test("a location and a view-once photo arrive as readable lines", async () => {
  await bridge.notifyHubIncoming("wa_in_5", "Office", msg("L1", { locationMessage: { name: "Office", degreesLatitude: 21.17, degreesLongitude: 72.83 } }));
  await bridge.notifyHubIncoming("wa_in_5", "Office", msg("V1", { viewOnceMessageV2: { message: { imageMessage: { mimetype: "image/jpeg" } } } }));
  assert.match(sent()[0].body, /^📍 Location: Office/);
  assert.match(sent()[1].body, /View-once image/);
  assert.equal(sent()[1].media_type, null);
});
