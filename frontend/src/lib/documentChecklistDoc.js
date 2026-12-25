// documentChecklistDoc.js — draws a Document Checklist in the company's invoice / quotation design.
//
// The page, the print view, the PDF and the WhatsApp attachment all come from generateChecklistHTML(), so what the
// user sees is what the client receives. It uses the Sales invoice engine (InvoiceTemplates.jsx) in its "checklist"
// mode, so the logo, colours, header, signature and footer are the company's own.
import { generateInvoiceHTML } from '@/pages/InvoiceTemplates';
import { buildDocCompany, tidyChecklistDocument, escapeHtml, DEFAULT_TEMPLATE, templateIdOf, themeIdOf, DEFAULT_THEME, DEFAULT_COLOR } from './documentDesign';
import { DEFAULT_NOTE, countDocuments } from './documentChecklists';

// The designs whose item table is shared by the engine. The other four (GST Theme 1, Tally and the two thermal
// rolls) draw their own invoice tables, so a checklist is shown in Classic instead.
export const CHECKLIST_TEMPLATE_IDS = [
  'classic', 'theme2', 'theme3', 'theme4', 'theme5', 'theme6', 'theme7', 'theme8', 'frenchelite', 'doubledivine',
];

export function checklistTemplateOf(id) {
  return CHECKLIST_TEMPLATE_IDS.includes(id) ? id : DEFAULT_TEMPLATE;
}

/** Is this template one that can draw a checklist? */
export function supportsChecklist(id) {
  return CHECKLIST_TEMPLATE_IDS.includes(id);
}

/** "25 Dec 2026" */
export function todayLabel(now = new Date()) {
  return now.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}

/** The company's Sales design, or the design picked on the checklist page when "Same as Sales" is off. */
export function resolveChecklistDesign({ sales, own, company } = {}) {
  const src = own && own.follow_sales === false ? own : (sales || {});
  const asked = templateIdOf(src.template) || DEFAULT_TEMPLATE;
  const template = checklistTemplateOf(asked);
  return {
    template,
    asked,                                   // what the Sales design uses (may be a template a checklist cannot use)
    substituted: template !== asked,
    theme: themeIdOf(src.theme) || DEFAULT_THEME,
    customColor: src.custom_color || (company && company.invoice_custom_color) || DEFAULT_COLOR,
    source: own && own.follow_sales === false ? 'checklist' : 'sales',
  };
}

/**
 * The checklist as a complete HTML document.
 *   cl       the checklist ({ name, short, sections, notes, note })
 *   company  the company record (Master Data)
 *   design   { template, theme, customColor }
 *   sales    the company's Sales settings (getInvSettings) for the bank / signature fall-backs
 *   client   { name, phone, email } (optional)
 */
export function generateChecklistHTML(cl, { company, design, sales, client, date } = {}) {
  const c = client || {};
  const notes = [...((cl && cl.notes) || []), (cl && cl.note) || DEFAULT_NOTE].filter(Boolean);
  const inv = {
    invoice_no: escapeHtml((cl && (cl.short || cl.name)) || 'Document Checklist'),
    invoice_type: 'checklist',
    invoice_date: date || todayLabel(),
    client_name: escapeHtml(c.name || ''),
    client_phone: escapeHtml(c.phone || ''),
    client_email: escapeHtml(c.email || ''),
    client_address: '', client_gstin: '', client_state: '',
    items: [], amount_paid: 0,
    notes: notes.map(escapeHtml).join('<br>'),
    terms_conditions: '',
    payment_terms: 'Documents required',
    checklist: cl || { sections: [] },
  };
  const d = design || {};
  const doc = buildDocCompany(company, { sales, own: { quotation_title: 'Document Checklist' } });
  const html = generateInvoiceHTML(inv, {
    company: doc,
    template: checklistTemplateOf(d.template),
    theme: d.theme || DEFAULT_THEME,
    customColor: d.customColor || DEFAULT_COLOR,
  });
  return tidyChecklistDocument(html, { service: escapeHtml((cl && (cl.short || cl.name)) || ''), count: countDocuments(cl) });
}

/** "GST registration - Document Checklist.pdf" (letters, digits, spaces, dots, dashes only). */
export function checklistFileName(cl, ext = 'pdf') {
  const base = String((cl && (cl.short || cl.name)) || 'Checklist').replace(/[^A-Za-z0-9 .\-]+/g, ' ').replace(/\s+/g, ' ').trim() || 'Checklist';
  return `${base} - Document Checklist.${ext}`;
}

/** The title of the printed page = the name the saved PDF starts with ("GST registration - Document Checklist"). */
export function checklistPrintTitle(cl) {
  return checklistFileName(cl, '').replace(/\.$/, '');
}

export { countDocuments };
