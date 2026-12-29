// The four-step search report (backend/trademark_study_router.py).
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';

const BASE = '/trademark-qc/study';
const data = (r) => r.data;

export const searchName = (body) => api.post(`${BASE}/search`, body, { timeout: 240000 }).then(data);
export const makePages = (body) => api.post(`${BASE}/pages`, body, { timeout: 150000 }).then(data);
export const openSaved = (id) => api.get(`${BASE}/saved/${encodeURIComponent(id)}`, { _silent: true }).then(data);
export const getBranding = (companyId) => api.get(`${BASE}/branding`, { params: { company_id: companyId || '' }, _silent: true }).then(data);
export const saveBranding = (body) => api.put(`${BASE}/branding`, body).then(data);

/** Search times are kept in UTC without saying so; unmarked, the browser would read them as this computer's time. */
export const asUtc = (t) => (typeof t === 'string' && /T\d/.test(t) && !/(Z|[+-]\d{2}:?\d{2})$/.test(t) ? `${t}Z` : t);

export async function downloadReport(format, body) {
  const res = await api.post(`${BASE}/file`, body, { params: { format }, responseType: 'blob', timeout: 150000 });
  downloadBlob(res.data, filenameFromDisposition(res.headers?.['content-disposition'], `${body.file_name}.${format}`));
}

/** The server's words for a failure, also when the reply was asked for as a file. */
export async function reason(e, otherwise) {
  let body = e?.response?.data;
  try { if (body instanceof Blob) body = JSON.parse(await body.text()); } catch { body = null; }
  return typeof body?.detail === 'string' ? body.detail : otherwise;
}

export const VERDICT = {
  high: { label: 'High risk', cls: 'border-red-300 bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300 dark:border-red-800' },
  medium: { label: 'Proceed with care', cls: 'border-amber-300 bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800' },
  low: { label: 'Low risk', cls: 'border-green-300 bg-green-100 text-green-800 dark:bg-green-950/50 dark:text-green-300 dark:border-green-800' },
  unchecked: { label: 'Not checked', cls: 'border-slate-300 bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200 dark:border-slate-600' },
};

export const RISK_CLS = { High: VERDICT.high.cls, Medium: VERDICT.medium.cls, Low: VERDICT.low.cls };

// the same colours as backend/trademark_study_pages.py
export const THEMES = [
  { id: 'classic', label: 'Classic Navy', main: '#0D3B66', accent: '#B4851C', head: '#E8EEF6', font: 'Calibri', note: 'Blue headings, gold lines' },
  { id: 'executive', label: 'Executive Gold', main: '#1F1F1F', accent: '#A67C1F', head: '#F4EEDF', font: 'Caladea', note: 'Black and gold, serif' },
  { id: 'modern', label: 'Modern Teal', main: '#0F766E', accent: '#0F766E', head: '#E3F2F0', font: 'Calibri', note: 'Light teal blocks' },
  { id: 'plain', label: 'Plain Print', main: '#000000', accent: '#000000', head: '#EDEDED', font: 'Calibri', note: 'Black and white' },
];
export const themeOf = (id) => THEMES.find((t) => t.id === id) || THEMES[0];
