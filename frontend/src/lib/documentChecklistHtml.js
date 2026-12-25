// documentChecklistHtml.js — the checklist table and the "Prepared for" boxes, as HTML for the invoice design engine.
//
// Pure (no imports from the engine) so InvoiceTemplates.jsx can call it when a document is a checklist
// (invoice_type === 'checklist'). Everything is styled inline so it looks the same inside any template, and every
// text that people typed is escaped.
import { escapeHtml as esc } from './htmlEscape';

/** The rows of a checklist: one numbered row per document, group headings between them. */
export function checklistTableHTML(cl, p, light) {
  const sections = (cl && cl.sections) || [];
  let n = 0;
  const rows = [];
  sections.forEach((s) => {
    if (s.title) {
      rows.push('<tr><td colspan="4" style="background:' + light + ';color:' + p + ';font-size:8.5px;font-weight:800;letter-spacing:1.3px;'
        + 'text-transform:uppercase;padding:6px 8px;border-left:3px solid ' + p + ';border-bottom:1px solid #ECEFF1">' + esc(s.title) + '</td></tr>');
    }
    (s.items || []).forEach((it) => {
      n += 1;
      // The tags are plain inline text with a background (no inline-block, text-transform or letter-spacing): the PDF is
      // drawn by html2canvas, which places text inside a fixed-height box lower than the box and crops it.
      const optional = it.optional
        ? '&nbsp;&nbsp;<span style="font-size:8px;font-weight:700;color:#78909C;border:1px solid #CFD8DC;padding:2px 5px 4px">OPTIONAL</span>' : '';
      const pick = (it.pick && it.options && it.options.length)
        ? '&nbsp;&nbsp;<span style="font-size:8px;font-weight:800;color:#fff;background:' + p + ';padding:3px 6px 4px">' + esc(String(it.pick).toUpperCase()) + '</span>' : '';
      const options = (it.options && it.options.length)
        ? '<div style="margin-top:4px;font-weight:400">' + it.options.map((o) =>
          '<div style="font-size:10px;color:#455A64;padding:1.5px 0 1.5px 11px;position:relative;line-height:1.45">'
          + '<span style="position:absolute;left:1px;top:7px;width:4px;height:4px;background:' + p + ';display:block"></span>' + esc(o) + '</div>').join('') + '</div>' : '';
      rows.push('<tr style="page-break-inside:avoid;' + (n % 2 === 0 ? 'background:' + light : '') + '">'
        + '<td style="text-align:center;width:34px;padding:6px;font-size:10.5px;border-bottom:1px solid #ECEFF1;color:#424242;vertical-align:top">' + n + '</td>'
        + '<td style="padding:6px;font-size:10.5px;border-bottom:1px solid #ECEFF1;font-weight:600;color:#212121;vertical-align:top">' + esc(it.text) + optional + pick + options + '</td>'
        + '<td style="width:33%;padding:6px;font-size:10px;border-bottom:1px solid #ECEFF1;color:#546E7A;vertical-align:top">' + esc(it.note) + '</td>'
        + '<td style="text-align:center;width:60px;padding:6px;border-bottom:1px solid #ECEFF1;vertical-align:top">'
        + '<span style="display:inline-block;width:13px;height:13px;border:1.4px solid #90A4AE;background:#fff"></span></td></tr>');
    });
  });
  const th = 'color:#fff;padding:7px 6px;font-size:9px;font-weight:700;white-space:nowrap;';
  return '<table style="width:100%;border-collapse:collapse;border:1px solid #CFD8DC;margin-bottom:0"><thead><tr style="background:' + p + '">'
    + '<th style="' + th + 'text-align:center">Sr</th><th style="' + th + 'text-align:left">Document</th>'
    + '<th style="' + th + 'text-align:left">Details</th><th style="' + th + 'text-align:center">Received</th></tr></thead><tbody>'
    + rows.join('') + '</tbody></table>';
}

/**
 * "Prepared For" and "Checklist Details", in the same two boxes the invoice uses for Bill To / Invoice Details.
 * The client_* and date fields of `inv` are printed as they are, like every other field the invoice engine prints
 * (generateChecklistHTML escapes them before they get here); the checklist's own text is escaped here.
 */
export function checklistPartyHTML(inv, p) {
  const head = 'font-size:8px;font-weight:800;text-transform:uppercase;letter-spacing:1.5px;color:' + p
    + ';margin-bottom:5px;padding-bottom:3px;border-bottom:1px solid #E0E0E0';
  const cl = (inv && inv.checklist) || {};
  const count = ((cl.sections) || []).reduce((n, s) => n + ((s.items) || []).length, 0);
  return '<div style="display:grid;grid-template-columns:1fr 1fr;border:1px solid #E0E0E0;border-radius:4px;overflow:hidden;margin-bottom:8px">'
    + '<div style="padding:9px 12px;border-right:1px solid #E0E0E0"><div style="' + head + '">Prepared For</div>'
    + '<div style="font-size:12.5px;font-weight:700;color:#212121;margin-bottom:3px">' + (inv.client_name || '\u2014') + '</div>'
    + (inv.client_phone ? '<div style="font-size:10px;color:#424242">\uD83D\uDCDE ' + inv.client_phone + '</div>' : '')
    + (inv.client_email ? '<div style="font-size:10px;color:#424242">\u2709 ' + inv.client_email + '</div>' : '')
    + '</div><div style="padding:9px 12px"><div style="' + head + '">Checklist Details</div>'
    + '<div style="font-size:10.5px;color:#424242;line-height:1.75">'
    + '<div><strong>Service:</strong> ' + esc(cl.short || cl.name || '') + '</div>'
    + '<div><strong>Date:</strong> ' + (inv.invoice_date || '\u2014') + '</div>'
    + '<div><strong>Documents listed:</strong> ' + count + '</div></div></div></div>';
}
