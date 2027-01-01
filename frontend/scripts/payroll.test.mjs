// Payroll: professional tax follows the firm's state, and nothing about salaries stays in the browser.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PT_STATES, isOldDefault, professionalTax, ptForState, stateFromCompany } from "../src/lib/payroll/professionalTax.js";
import { DEFAULT_SETTINGS, computePayrollLine } from "../src/lib/payroll/statutory.js";

const tax = (code, gross, month = 12, gender = "M") => professionalTax(ptForState(code), { gross, full: gross, month, gender });
const year = (code, gross, gender) => Array.from({ length: 12 }, (_, i) => tax(code, gross, i + 1, gender)).reduce((a, b) => a + b, 0);

test("each state's own slab is used", () => {
  assert.deepEqual([tax("GJ", 12000), tax("GJ", 12001)], [0, 200]);
  assert.deepEqual([tax("MH", 7500), tax("MH", 9000), tax("MH", 30000), tax("MH", 30000, 2)], [0, 175, 200, 300]);
  assert.deepEqual([tax("KA", 24999), tax("KA", 25000), tax("KA", 25000, 2)], [0, 200, 300]);
  assert.deepEqual([tax("WB", 20000), tax("WB", 45000), tax("WB", 150000)], [0, 140, 208]);
  assert.deepEqual([tax("TS", 15000), tax("AP", 18000), tax("AS", 25000)], [0, 150, 208]);
  assert.equal(tax("DL", 90000), 0);
});

test("women in Maharashtra pay nothing up to 25,000", () => {
  assert.deepEqual([tax("MH", 25000, 12, "F"), tax("MH", 25001, 12, "F"), tax("GJ", 25000, 12, "F")], [0, 200, 200]);
});

test("yearly and half-yearly states add up to the slab, and no state takes more than 2,500 a year", () => {
  assert.equal(year("MP", 50000), 2500);
  assert.equal(tax("MP", 50000, 3), 212);
  assert.equal(year("BR", 30000), 1000);
  assert.equal(year("KL", 50000), 2500);
  assert.equal(tax("KL", 50000, 8), 1250);
  for (const s of PT_STATES) for (const g of [5000, 15000, 25000, 60000, 300000]) assert.ok(year(s.code, g) <= 2500, `${s.code} ${g}`);
});

test("the state comes from the company's GST number, else its name", () => {
  assert.equal(stateFromCompany({ code: "24" }), "GJ");
  assert.equal(stateFromCompany({ code: "3", name: "" }), "PB");
  assert.equal(stateFromCompany({ code: "", name: "tamil nadu" }), "TN");
  assert.equal(stateFromCompany({ code: "", name: "" }), "");
  assert.equal(new Set(PT_STATES.flatMap((s) => s.gst)).size, PT_STATES.flatMap((s) => s.gst).length);
});

test("the old starting slabs are not a choice, slabs somebody changed are", () => {
  const old = { enabled: true, state: "MH", slabs: [{ upto: 7500, amount: 0 }, { upto: 10000, amount: 175 }, { upto: null, amount: 200, februaryAmount: 300 }] };
  assert.ok(isOldDefault(old));
  assert.ok(!isOldDefault({ ...old, slabs: [{ upto: null, amount: 100 }] }));
  assert.ok(!isOldDefault(ptForState("MH")));
});

test("no state chosen takes nothing; a payroll line uses the person's gender and the state", () => {
  const person = { id: "a", gender: "F", structure: { basic: 20000 }, pf: {}, esi: {} };
  const line = (pt) => computePayrollLine(person, { month: 12, year: 2026 }, { ...DEFAULT_SETTINGS, pt }).pt;
  assert.deepEqual([line(DEFAULT_SETTINGS.pt), line(ptForState("MH")), line(ptForState("GJ"))], [0, 0, 200]);
});

test("payroll is read from and saved to the server; the browser copy is only moved and removed", () => {
  const store = readFileSync(new URL("../src/lib/payroll/store.js", import.meta.url), "utf8");
  assert.match(store, /\/payroll\/data/);
  assert.equal(store.match(/localStorage\.setItem/g).length, 1);      // what belongs to another firm stays where it was
  assert.match(store, /localStorage\.removeItem\(OLD_KEY\)/);
});
