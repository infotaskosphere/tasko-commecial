const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { FILE, isRealName, emptyStore, loadStore, saveStore, rememberName, promoteLidName, allNames } = require("./name_store");

const PN = "919825010001@s.whatsapp.net";
const LID = "98765432109@lid";

test("a phone number is not a name", () => {
  assert.equal(isRealName("919825010001", "919825010001"), false);
  assert.equal(isRealName("+91 98250 10001", ""), false);
  assert.equal(isRealName("  ", ""), false);
  assert.equal(isRealName("Ramesh Sharma", "919825010001"), true);
});

test("a saved name beats a self-set name and is never replaced by one", () => {
  const m = {};
  assert.equal(rememberName(m, PN, "~Ramesh", 1), true);
  assert.equal(rememberName(m, PN, "Ramesh Sharma (CA)", 2), true);
  assert.equal(m[PN].name, "Ramesh Sharma (CA)");
  assert.equal(rememberName(m, PN, "~Ramesh again", 1), false);
  assert.equal(m[PN].name, "Ramesh Sharma (CA)");
});

test("the same tier keeps the newest name, and an unchanged name is not a change", () => {
  const m = {};
  rememberName(m, PN, "Ramesh", 2);
  assert.equal(rememberName(m, PN, "Ramesh", 2), false);
  assert.equal(rememberName(m, PN, "Ramesh Sharma", 2), true);
  assert.equal(m[PN].name, "Ramesh Sharma");
});

test("digits are never stored as a name", () => {
  const m = {};
  assert.equal(rememberName(m, PN, "919825010001", 2), false);
  assert.deepEqual(m, {});
});

test("a name learned under the hidden id moves to the phone number once it is known", () => {
  const s = emptyStore();
  rememberName(s.lidNames, LID, "Anita Patel", 2);
  assert.equal(promoteLidName(s, LID, "919825010002@s.whatsapp.net").name, "Anita Patel");
  assert.deepEqual(s.lidNames, {});
  assert.equal(s.names["919825010002@s.whatsapp.net"].tier, 2);
  assert.equal(promoteLidName(s, LID, PN), null); // nothing left to move
});

test("promoting never replaces a better name already on the phone number", () => {
  const s = emptyStore();
  rememberName(s.names, PN, "Ramesh Sharma", 2);
  rememberName(s.lidNames, LID, "~Ramesh", 1);
  assert.equal(promoteLidName(s, LID, PN), null);
  assert.equal(s.names[PN].name, "Ramesh Sharma");
});

test("names survive a restart", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "names-"));
  const s = emptyStore();
  rememberName(s.names, PN, "Ramesh Sharma", 2);
  rememberName(s.lidNames, LID, "Anita", 1);
  s.resyncedAt = "2026-12-18T10:00:00.000Z";
  assert.equal(saveStore(dir, s), true);
  const back = loadStore(dir);
  assert.deepEqual(back, s);
  assert.deepEqual(allNames(back), [{ jid: PN, phone: "919825010001", name: "Ramesh Sharma", tier: 2 }]);
  assert.equal(fs.existsSync(path.join(dir, FILE + ".tmp")), false);
});

test("a missing or damaged file starts empty instead of failing", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "names-"));
  assert.deepEqual(loadStore(dir), emptyStore());
  fs.writeFileSync(path.join(dir, FILE), "{not json");
  assert.deepEqual(loadStore(dir), emptyStore());
  fs.writeFileSync(path.join(dir, FILE), JSON.stringify({ names: [1, 2], lidNames: "x" }));
  assert.deepEqual(loadStore(dir), emptyStore());
});

test("saving never brings back a deleted number's folder", () => {
  const dir = path.join(os.tmpdir(), `gone-${Date.now()}`);
  assert.equal(saveStore(dir, emptyStore()), false);
  assert.equal(fs.existsSync(dir), false);
});
