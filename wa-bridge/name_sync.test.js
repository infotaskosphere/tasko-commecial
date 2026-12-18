// Contact names: sent on their own (never as chats), kept on disk, retried when the backend is busy.
// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

process.env.WA_BRIDGE_TEST = "1";
process.env.WA_BRIDGE_SECRET = "test-secret";
process.env.PORT = "0";
process.env.WA_NAME_RETRY_BASE_MS = "150";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PN = "919825010001@s.whatsapp.net";
const LID = "98765432109@lid";

const backend = { posts: [], failNext: 0 };
const mock = http.createServer((req, res) => {
  if (req.method === "GET") { res.writeHead(200); return res.end("ok"); }
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", () => {
    if (backend.failNext > 0) { backend.failNext--; res.writeHead(503); return res.end("busy"); }
    backend.posts.push({ url: req.url, body: JSON.parse(body || "{}") });
    res.writeHead(200, { "content-type": "application/json" });
    res.end("{}");
  });
});

let bridge;
const dirs = [];
function sessionDir(id) {
  const d = path.join(__dirname, "sessions", id);
  fs.mkdirSync(d, { recursive: true });
  dirs.push(d);
  return d;
}
const namePosts = () => backend.posts.filter((p) => p.url.endsWith("/webhook/contact-names"));
const allSent = () => namePosts().flatMap((p) => p.body.names);

test.before(async () => {
  await new Promise((r) => mock.listen(0, "127.0.0.1", r));
  process.env.BACKEND_URL = `http://127.0.0.1:${mock.address().port}`;
  bridge = require("./index.js");
  await sleep(300);
});
test.after(async () => {
  for (const d of dirs) fs.rmSync(d, { recursive: true, force: true });
  bridge.server.close();
  mock.close();
  setTimeout(() => process.exit(0), 200).unref();
});
test.beforeEach(() => { backend.posts = []; backend.failNext = 0; });

test("saved names go to the names endpoint with their tier, and never as chats", async () => {
  const sid = "wa_names_1";
  const learned = bridge.cacheContactNames(sid, [
    { id: PN, name: "Ramesh Sharma (CA)" },
    { id: "919825010002@s.whatsapp.net", notify: "~Anita" },
    { id: "919825010003@s.whatsapp.net", name: "919825010003" },    // digits: not a name
    { id: "120363000000000001@g.us", name: "A group" },            // groups are not contacts
  ]);
  assert.deepEqual(learned.map((c) => [c.jid, c.tier]), [[PN, 2], ["919825010002@s.whatsapp.net", 1]]);
  bridge.queueContactNameSync(sid, "Office", learned, 0);
  await sleep(400);
  assert.equal(backend.posts.filter((p) => p.url.endsWith("/webhook/bulk-sync")).length, 0, "names must not be sent as chats");
  const sent = allSent();
  assert.deepEqual(sent.map((n) => [n.jid, n.display_name, n.tier]), [[PN, "Ramesh Sharma (CA)", 2], ["919825010002@s.whatsapp.net", "~Anita", 1]]);
  assert.equal(namePosts()[0].body.session_id, sid);
});

test("names the backend could not take are sent again, not dropped", async () => {
  const sid = "wa_names_2";
  backend.failNext = 3;                                              // the whole first try (3 attempts) fails
  bridge.queueContactNameSync(sid, "Office", [{ jid: PN, phone: "919825010001", name: "Ramesh Sharma", tier: 2 }], 0);
  await sleep(300);
  assert.equal(allSent().length, 0);
  await sleep(7500);                                                 // 3 quick tries take about 6 s, then the bridge tries again after a pause
  assert.deepEqual(allSent().map((n) => n.display_name), ["Ramesh Sharma"]);
});

test("a name learned under the hidden id reaches the Hub once the phone number is known", async () => {
  const sid = "wa_names_3";
  const learned = bridge.cacheContactNames(sid, [{ id: LID, name: "Anita Patel" }]);
  assert.equal(learned.length, 0, "no phone number yet, nothing to send");
  assert.equal(bridge.nameStoreFor(sid).lidNames[LID].name, "Anita Patel");
  bridge.addLidPairs(sid, [[LID, "919825010002@s.whatsapp.net"]]);
  await sleep(4600);                                                 // names are sent 4 s after they are learned
  assert.deepEqual(allSent().map((n) => [n.jid, n.display_name]), [["919825010002@s.whatsapp.net", "Anita Patel"]]);
  assert.deepEqual(bridge.nameStoreFor(sid).lidNames, {});
});

test("names are written to the volume and all of them are sent once after a connect", async () => {
  const sid = "wa_names_4";
  const dir = sessionDir(sid);
  bridge.cacheContactNames(sid, [{ id: PN, name: "Ramesh Sharma" }, { id: "919825010002@s.whatsapp.net", name: "Anita Patel" }]);
  bridge.saveNameStoreNow(sid);
  const file = JSON.parse(fs.readFileSync(path.join(dir, "contact_names.json"), "utf8"));
  assert.equal(file.names[PN].name, "Ramesh Sharma");
  bridge.pushStoredNames(sid);
  bridge.pushStoredNames(sid);                                       // a second connect does not send them again
  await sleep(400);
  assert.deepEqual(allSent().map((n) => n.display_name).sort(), ["Anita Patel", "Ramesh Sharma"]);
});
