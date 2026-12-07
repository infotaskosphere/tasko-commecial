// Trademark Sphere — agent portfolio helpers and page wiring.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { extractApplicationNumbers, statusTone } from "../src/lib/trademarkPortfolio.js";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "../src");
const src = (p) => fs.readFileSync(path.join(root, p), "utf8");

test("picks application numbers out of pasted text or a sheet export, once each", () => {
  assert.deepEqual(extractApplicationNumbers("5786788\n6012230, 4410921; 5786788"), ["5786788", "6012230", "4410921"]);
  assert.deepEqual(extractApplicationNumbers("App No,Mark\n5786788,SPECTEVO\nClass 9, 2024"), ["5786788"]);
  assert.deepEqual(extractApplicationNumbers(""), []);
});

test("status pills", () => {
  assert.equal(statusTone("Registered"), "green");
  assert.equal(statusTone("Objected"), "amber");
  assert.equal(statusTone("Opposed"), "amber");
  assert.equal(statusTone("Refused"), "red");
  assert.equal(statusTone("Accepted & Advertised"), "blue");
  assert.equal(statusTone("Formalities Chk Pass"), "slate");
});

test("the page opens on the portfolio and keeps search and reports as the last tab", () => {
  const page = src("pages/TrademarkSphere.jsx");
  const ws = src("components/trademark/TrademarkWorkspace.jsx");
  assert.match(page, /<TrademarkWorkspace tab=\{tsTab\}/);
  assert.match(page, /: 'portfolio'\)/);
  for (const id of ["portfolio", "lookalikes", "journal", "search"]) assert.match(ws, new RegExp(`id: '${id}'`));
  // managing agent codes is permission-based on the server; the screen only hides the buttons
  assert.match(ws, /overview\?\.can_manage/);
  // the eFiling password is used for the one sign-in only
  assert.doesNotMatch(ws, /localStorage\.setItem\([^)]*password/i);
});
