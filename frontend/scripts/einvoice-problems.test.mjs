// E-invoice list filters: problem kinds and document types.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { matchesProblem, problemCounts, PROBLEM_KINDS, DOC_TYPES } from "../src/lib/einvoiceProblems.js";

const docs = [
  { id: 1, doc_type: "INV", problem_kinds: ["hsn"] },
  { id: 2, doc_type: "INV", problem_kinds: [] },
  { id: 3, doc_type: "CRN", problem_kinds: ["hsn", "buyer_address"] },
];

test("problem filter", () => {
  assert.deepEqual(docs.filter((d) => matchesProblem(d, "hsn")).map((d) => d.id), [1, 3]);
  assert.deepEqual(docs.filter((d) => matchesProblem(d, "any")).map((d) => d.id), [1, 3]);
  assert.deepEqual(docs.filter((d) => matchesProblem(d, "none")).map((d) => d.id), [2]);
  assert.equal(docs.filter((d) => matchesProblem(d, "")).length, 3);
  assert.deepEqual(problemCounts(docs), { any: 2, none: 1, hsn: 2, buyer_address: 1 });
  assert.ok(PROBLEM_KINDS.some((k) => k.id === "hsn") && DOC_TYPES.map((t) => t.id).join() === "INV,CRN,DBN");
});

test("the list has the problem filter, type chips, bulk delete, Excel and Reset", () => {
  const src = fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "../src/pages/GSTEInvoice.jsx"), "utf8");
  for (const s of ['aria-label="Filter by problem"', "/docs/bulk-delete", "/export-excel", "/docs/reset", "Type RESET to confirm", "Credit note", "not_in_file"]) {
    assert.ok(src.includes(s), s);
  }
});
