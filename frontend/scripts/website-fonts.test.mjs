import { test } from "node:test";
import assert from "node:assert/strict";
import { findFont, fontStack, fontsUsedBy, OFFICE_FONTS, textStyleCss } from "../src/components/website/fonts.js";

test("Office fonts carry a matching web-font fallback", () => {
  for (const name of ["Calibri", "Cambria", "Arial", "Times New Roman", "Garamond", "Century Gothic", "Aptos", "Courier New"]) {
    const f = findFont(name);
    assert.ok(f, `${name} is offered`);
    assert.ok(f.google, `${name} has a web fallback`);
    assert.ok(f.stack.includes(name.includes(" ") ? `'${name}'` : name), `${name} is tried first`);
  }
  assert.ok(OFFICE_FONTS.length >= 25);
  assert.equal(fontStack("Calibri"), "Calibri, Carlito, 'Segoe UI', sans-serif");
  assert.equal(fontStack(""), undefined);
});

test("text styles become inline CSS", () => {
  const css = textStyleCss({ font: "Cambria", size: 40, bold: true, italic: true, underline: true, strike: true,
    color: "#16C7A2", highlight: "#FEF08A", align: "center", transform: "uppercase", lineHeight: "1.5", letterSpacing: 2 });
  assert.equal(css.fontFamily, "Cambria, Caladea, Georgia, serif");
  assert.equal(css.fontSize, "40px");
  assert.equal(css.fontWeight, 800);
  assert.equal(css.fontStyle, "italic");
  assert.equal(css.textDecoration, "underline line-through");
  assert.equal(css.textAlign, "center");
  assert.equal(css.letterSpacing, "2px");
  assert.deepEqual(textStyleCss(null), {});
});

test("fonts used anywhere on the site are collected for preloading", () => {
  const builder = {
    pages: [{ sections: [{ textStyles: { title: { font: "Calibri" }, "items:0:title": { font: "Lora" } } }] }],
    global: { header: { textStyles: { siteName: { font: "Garamond" } } }, footer: {}, design: { font: "Inter" } },
  };
  assert.deepEqual(fontsUsedBy(builder).sort(), ["Calibri", "Garamond", "Inter", "Lora"]);
});
