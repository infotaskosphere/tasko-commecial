import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { launchOfferIsOn, plansWithoutPrice } from "../src/components/website/pricingPlans.js";

test("the launch offer ends by itself after 15 January 2027, Indian time", () => {
  assert.equal(launchOfferIsOn({}, Date.parse("2027-01-15T23:59:00+05:30")), true);
  assert.equal(launchOfferIsOn({}, Date.parse("2027-01-16T00:00:30+05:30")), false);
  assert.equal(launchOfferIsOn({ launchOffer: false }, Date.parse("2027-01-05T10:00:00+05:30")), false);
});

test("no built-in price can appear when the saved website cannot be read", () => {
  for (const p of plansWithoutPrice()) assert.equal(/\d/.test(p.price), false);
  for (const f of ["WebsiteRenderer.jsx", "SectionLibraryModal.jsx", "studioTemplates.js", "ModernOneNexaHome.jsx"]) {
    const text = readFileSync(new URL(`../src/components/website/${f}`, import.meta.url), "utf8");
    assert.equal(/₹\s?\d/.test(text), false, `${f} holds an amount`);
  }
});
