import test from "node:test";
import assert from "node:assert/strict";
import { addToContext } from "../src/lib/aiweaveContext.js";

test("the words of a file travel with the chat, beginning kept when too long", () => {
  const first = addToContext("", [{ filename: "deed.pdf", text: "Between Asha Rao and Kabir Das" }]);
  assert.equal(first.cut, false);
  assert.match(first.text, /DOCUMENT: deed\.pdf\nTEXT:\nBetween Asha Rao/);

  const long = addToContext("", [{ filename: "long.pdf", text: "PARTIES " + "x".repeat(5000) }], 1000);
  assert.equal(long.cut, true);
  assert.match(long.text, /PARTIES/);
  assert.ok(long.text.length <= 1000);
});

test("older files make way for newer ones", () => {
  const old = addToContext("", [{ filename: "old.pdf", text: "a".repeat(700) }], 1000);
  const next = addToContext(old.text, [{ filename: "new.pdf", text: "b".repeat(700) }], 1000);
  assert.equal(next.cut, true);
  assert.doesNotMatch(next.text, /old\.pdf/);
  assert.match(next.text, /new\.pdf/);
});
