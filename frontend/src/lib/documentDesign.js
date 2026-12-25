// documentDesign.js — one place that decides how a QUOTATION looks.
//
// A quotation is drawn by the same engine as a Sales invoice (InvoiceTemplates.jsx), so it has to be given the
// same two things the Sales page gives it:
//   1. the COMPANY (logo, address, GSTIN, bank/UPI, signature) — read from the company created in Master Data,
//      with the same fall-backs the Sales page uses;
//   2. the DESIGN (template + colour theme) — by default the company's current Sales design.
//
// This module is deliberately pure (it imports only the design lists) so it can be used by the quotation form,
// the quotation templates and both settings pages without importing each other.
import { COLOR_THEMES, INVOICE_TEMPLATES } from '@/pages/InvoiceTemplates';

// Theme ids the quotation screens used to save before they were aligned with the invoice engine.
const LEGACY_THEME = {
  ocean: 'classic_blue', forest: 'emerald', sunset: 'coral', violet: 'purple',
  crimson: 'rose', charcoal: 'slate', gold: 'amber',
};

export const DEFAULT_TEMPLATE = 'classic';
export const DEFAULT_THEME = 'classic_blue';
export const DEFAULT_COLOR = '#0D3B66';

/** A theme id the invoice engine knows ('' when it does not). Old quotation ids are translated. */
export function themeIdOf(id) {
  if (!id) return '';
  if (id === 'custom') return 'custom';
  const mapped = LEGACY_THEME[id] || id;
  return COLOR_THEMES.some((t) => t.id === mapped) ? mapped : '';
}

/** A template id the invoice engine knows ('' when it does not). */
export function templateIdOf(id) {
  return INVOICE_TEMPLATES.some((t) => t.id === id) ? id : '';
}

/** The main colour of a theme (or the custom colour). */
export function themeColor(themeId, customColor) {
  if (themeId === 'custom') return customColor || DEFAULT_COLOR;
  return (COLOR_THEMES.find((t) => t.id === themeId) || COLOR_THEMES[0]).primary;
}

export function themeName(themeId) {
  if (themeId === 'custom') return 'Custom colour';
  return (COLOR_THEMES.find((t) => t.id === themeId) || COLOR_THEMES[0]).name;
}

export function templateName(templateId) {
  return (INVOICE_TEMPLATES.find((t) => t.id === templateId) || INVOICE_TEMPLATES[0]).name;
}

function designFrom(settings, company) {
  const s = settings || {};
  return {
    template: templateIdOf(s.template) || DEFAULT_TEMPLATE,
    theme: themeIdOf(s.theme) || DEFAULT_THEME,
    customColor: s.custom_color || (company && company.invoice_custom_color) || DEFAULT_COLOR,
  };
}

/** The design the company's Sales invoices use. `sales` is getInvSettings(companyId). */
export function salesDesign(sales, company) {
  return designFrom(sales, company);
}

/**
 * The design a quotation is drawn with.
 *   1. a design picked for this one quotation (`design_locked`), else
 *   2. the company's quotation settings when "same as Sales" has been switched off, else
 *   3. the company's current Sales design (the default).
 * `sales` is getInvSettings(companyId); `own` is getQtnSettings(companyId).
 * Returns { template, theme, customColor, source } with source 'quotation' | 'quotation-settings' | 'sales'.
 */
export function resolveQuotationDesign(q, { company, sales, own } = {}) {
  if (q && q.design_locked) {
    const template = templateIdOf(q.invoice_template);
    const theme = themeIdOf(q.invoice_theme);
    if (template && theme) {
      return { template, theme, customColor: q.invoice_custom_color || DEFAULT_COLOR, source: 'quotation' };
    }
  }
  if (own && own.follow_sales === false) {
    return { ...designFrom(own, company), source: 'quotation-settings' };
  }
  return { ...designFrom(sales, company), source: 'sales' };
}

/**
 * The company record handed to the template engine. Same merge the Sales page does (logo fall-backs, signature,
 * bank / UPI from the company first and the settings second), with the quotation's own title, footer and signatory.
 */
export function buildDocCompany(base, { sales, own } = {}) {
  const b = base || {};
  const inv = sales || {};
  const qt = own || {};
  const first = (...values) => values.find((v) => v) || '';
  return {
    ...b,
    bank_name: first(b.bank_name, qt.bank_name, inv.bank_name),
    bank_account_no: first(b.bank_account_no, qt.bank_account_no, inv.bank_account_no),
    bank_account: first(b.bank_account, b.bank_account_no, qt.bank_account_no, inv.bank_account_no),
    bank_ifsc: first(b.bank_ifsc, qt.bank_ifsc, inv.bank_ifsc),
    bank_branch: first(b.bank_branch, qt.bank_branch, inv.bank_branch),
    upi_id: first(b.upi_id, qt.upi_id, inv.upi_id),
    show_qr_code: qt.show_qr_code === undefined ? false : !!qt.show_qr_code,
    invoice_title: first(qt.quotation_title, 'Quotation'),
    signatory_name: first(qt.signatory_name, inv.signatory_name),
    signatory_label: first(qt.signatory_label, inv.signatory_label, 'Authorised Signatory'),
    footer_line: first(qt.footer_line, ''),
    signature_image: first(b.signature_image, b.signature_base64, b.signature_url, inv.signature_image),
    signature_base64: first(b.signature_base64, b.signature_image),
    logo_url: first(b.logo_url, b.logo),
    logo_base64: first(b.logo_base64),
  };
}

// ─── Make an invoice layout read as a quotation ───────────────────────────────

const DATE_ISO = String.raw`\d{4}-\d{2}-\d{2}`;

// Order matters: specific labels first, then the general ones.
const RENAMES = [
  [/Invoice Amount in Words/gi, 'Amount in Words'],
  [/Invoice Details/gi, 'Quotation Details'],
  [/Invoice Info(rmation)?/gi, 'Quotation Info'],
  [/Invoice (No\.?|Number)/gi, 'Quotation No'],
  [/Invoice Date/gi, 'Date'],
  [/^(\s*)Invoice\s*:/i, '$1Quotation No:'],
  [/\bInvoice To\b/gi, 'Prepared For'],
  [/\bBill(ed)? To\b/gi, 'Prepared For'],
  // the payment QR caption: a quotation has no balance, so it just says what the QR is for
  [/Scan to Pay\s*(?:·|-|–)\s*Balance Due\s*:?\s*(?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d{1,2})?/gi, 'Scan to Pay'],
  [/Scan to Pay\s*\(\s*Balance Due\s*\)/gi, 'Scan to Pay'],
  [/Due Date/gi, 'Valid Till'],
  [/Amount Summary/gi, 'Quotation Summary'],
  [/^(\s*)Issued\s*:/, '$1Date:'],
  // "Due: 2027-01-23", "· Due: …", "→ Due 2027-…" (a date follows) and a bare "Due:" label
  [new RegExp(String.raw`\bDue(\s*:)?(?=\s*${DATE_ISO})`, 'g'), (m, colon) => `Valid till${colon || ''}`],
  [/^(\s*)Due\s*:(\s*)$/, '$1Valid till:$2'],
  // an invoice's default payment term means nothing on a quotation
  [/^(\s*)Due on receipt\s*$/i, '$1As agreed'],
];

// A line that only states what has been paid / is still owed (it always ends in an amount). A quotation has neither.
const PAYMENT_LINE = new RegExp(
  String.raw`^(balance due|balance|paid|amount paid|amount due|due amount|due|payment status)(\s+at\s+delivery)?\s*:?\s*`
  + String.raw`((₹|rs\.?|inr)\s*)?\d[\d,]*(\.\d{1,2})?\s*(only)?$`,
  'i',
);

const squash = (s) => String(s || '').replace(/\s+/g, ' ').trim();

/**
 * Takes the HTML of an invoice layout and makes it a quotation: invoice wording renamed, paid / balance lines removed,
 * and the company logo shown in its own colours on a white tile that fits any logo shape.
 * The Sales invoice itself is not touched: this runs on the quotation output only.
 */
export function tidyQuotationDocument(html) {
  if (typeof DOMParser === 'undefined' || !html) return html;
  let doc;
  try {
    doc = new DOMParser().parseFromString(html, 'text/html');
  } catch {
    return html;
  }

  // 1. paid / balance lines first (the outermost element that holds nothing else), before any renaming
  Array.from(doc.body.querySelectorAll('tr, p, div, li')).forEach((el) => {
    if (!el.isConnected) return;
    if (PAYMENT_LINE.test(squash(el.textContent))) el.remove();
  });

  // 2. wording — text only, never attributes, CSS or class names
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach((node) => {
    let text = node.nodeValue;
    RENAMES.forEach(([from, to]) => { text = text.replace(from, to); });
    if (text !== node.nodeValue) node.nodeValue = text;
  });

  // 3. logo: own colours on a white tile (an opaque or wide logo can no longer turn into a blank box)
  const logos = Array.from(doc.body.querySelectorAll('img')).filter((img) => /invert\(1\)/.test(img.getAttribute('style') || ''));
  logos.forEach((img) => {
    const style = (img.getAttribute('style') || '')
      .replace(/filter\s*:[^;]*;?/g, '')
      .replace(/height\s*:\s*\d+px/, 'height:46px')
      .replace(/max-width\s*:\s*\d+px/, 'max-width:160px');
    img.setAttribute('style', `${style};object-fit:contain;display:block;`);
    const tile = doc.createElement('span');
    tile.setAttribute('style',
      'display:inline-flex;align-items:center;justify-content:center;background:#fff;border-radius:10px;'
      + 'padding:6px 10px;box-shadow:0 1px 4px rgba(0,0,0,.18);flex-shrink:0;');
    img.parentNode.insertBefore(tile, img);
    tile.appendChild(img);
    // designs that frame the logo in a fixed circle: let the tile size itself
    const frame = tile.parentElement;
    if (frame && frame !== doc.body && /\bring\b|logo/i.test(frame.className || '')) {
      frame.style.cssText += ';width:auto!important;height:auto!important;background:none!important;border:none!important;border-radius:0!important;padding:0!important;';
    }
  });

  return `<!DOCTYPE html>${doc.documentElement.outerHTML}`;
}

/** Escape text before it goes into generated HTML (document names and terms are typed by people). */
export function escapeHtml(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
