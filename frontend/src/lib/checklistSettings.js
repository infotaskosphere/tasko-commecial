// checklistSettings.js — the design a company's Document Checklists use, kept on this computer per company
// (the same way the invoice and quotation design settings are).
//   { follow_sales: true }                                  -> the company's Sales invoice design (the default)
//   { follow_sales: false, template, theme, custom_color }  -> a design chosen on the checklist page
const KEY = 'taskosphere_chk_settings_v1';
const COMPANY_KEY = 'taskosphere_chk_company_v1';

function readAll() {
  try {
    const parsed = JSON.parse(localStorage.getItem(KEY) || '{}');
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

export function getChecklistSettings(companyId) {
  return { follow_sales: true, ...(readAll()[companyId] || {}) };
}

export function saveChecklistSettings(companyId, settings) {
  try {
    const all = readAll();
    all[companyId] = settings;
    localStorage.setItem(KEY, JSON.stringify(all));
  } catch { /* storage full or blocked: the design still applies until the page is closed */ }
}

export function rememberedCompany() {
  try { return localStorage.getItem(COMPANY_KEY) || ''; } catch { return ''; }
}

export function rememberCompany(id) {
  try { localStorage.setItem(COMPANY_KEY, id || ''); } catch { /* ignore */ }
}
