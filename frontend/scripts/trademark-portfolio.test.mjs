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

test("an IP India eFiling history: application numbers from TM-A rows and later forms, never transaction numbers", async () => {
  const { parseApplicationSheet } = await import("../src/lib/trademarkPortfolio.js");
  const rows = [
    [1, "TM-A", 2847776, 4016271, 30, 43438, "APPLICATION", null, "Abandoned"],
    [2, "TM-A", 2866352, 4021622, 30, 43442, "APPLICATION", null, "Registered"],
    [3, "TM-P", 2900170, 223521, 35, 43454, "PR Request", 2940621, null],
    [4, "MIS-F", 2985401, 7646317, null, 43483, "Other Forms", 4021622, null],
    [5, "TM-R", 2985402, 7646318, null, 43484, "Renewal", 1234567, null],
  ];
  const out = parseApplicationSheet(rows);
  assert.equal(out.kind, "efiling-history");
  assert.deepEqual(out.numbers, ["4016271", "4021622", "2940621", "1234567"]);
  assert.deepEqual(out.details[1], { application_number: "4021622", class_number: "30", filing_date: "2018-12-08", tm_status: "Registered" });
  for (const junk of ["2847776", "223521", "7646317"]) assert.ok(!out.numbers.includes(junk), junk);
});

test("a sheet with an Application No header uses that column only", async () => {
  const { parseApplicationSheet } = await import("../src/lib/trademarkPortfolio.js");
  const out = parseApplicationSheet([["Sr", "Application No", "Mark", "Class", "Status", "Phone"], [1, 5786788, "SPECTEVO", 9, "Objected", 9876543]]);
  assert.equal(out.kind, "header");
  assert.deepEqual(out.numbers, ["5786788"]);
  assert.equal(out.details[0].word_mark, "SPECTEVO");
});
