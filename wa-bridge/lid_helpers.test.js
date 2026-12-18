// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const { lidPairFromContact, lidPairsFromMappings, memberJid, withoutDevice } = require("./lid_helpers");

test("a 7.x contact whose id is the LID gives the LID and its phone id", () => {
  assert.deepEqual(lidPairFromContact({ id: "111@lid", phoneNumber: "9198@s.whatsapp.net" }), ["111@lid", "9198@s.whatsapp.net"]);
});

test("a contact whose id is the phone id and which names its LID gives the same pair", () => {
  assert.deepEqual(lidPairFromContact({ id: "9198@s.whatsapp.net", lid: "111@lid" }), ["111@lid", "9198@s.whatsapp.net"]);
});

test("a contact that tells us only one of the two gives nothing", () => {
  assert.equal(lidPairFromContact({ id: "111@lid" }), null);
  assert.equal(lidPairFromContact({ id: "9198@s.whatsapp.net" }), null);
  assert.equal(lidPairFromContact({ id: "120363@g.us", lid: "111@lid" }), null);
  assert.equal(lidPairFromContact(null), null);
});

test("a device number is dropped so the same person is one entry", () => {
  assert.equal(withoutDevice("9198:7@s.whatsapp.net"), "9198@s.whatsapp.net");
  assert.deepEqual(lidPairFromContact({ id: "111:3@lid", phoneNumber: "9198:7@s.whatsapp.net" }), ["111@lid", "9198@s.whatsapp.net"]);
});

test("the history list of { lid, pn } is read and bad rows are skipped", () => {
  const out = lidPairsFromMappings([
    { lid: "1@lid", pn: "91@s.whatsapp.net" },
    { lid: "2@lid" },
    { pn: "93@s.whatsapp.net" },
    { lid: "x", pn: "y" },
    null,
  ]);
  assert.deepEqual(out, [["1@lid", "91@s.whatsapp.net"]]);
  assert.deepEqual(lidPairsFromMappings(undefined), []);
});

test("a group member shows its phone id when the member carries it, else the bridge lookup", () => {
  assert.equal(memberJid({ id: "111@lid", phoneNumber: "9198@s.whatsapp.net" }, () => "WRONG"), "9198@s.whatsapp.net");
  assert.equal(memberJid({ id: "111@lid" }, (j) => (j === "111@lid" ? "9198@s.whatsapp.net" : j)), "9198@s.whatsapp.net");
  assert.equal(memberJid({ id: "111@lid" }, () => ""), "111@lid");
  assert.equal(memberJid({ id: "9198@s.whatsapp.net" }), "9198@s.whatsapp.net");
  assert.equal(memberJid(null), "");
});
