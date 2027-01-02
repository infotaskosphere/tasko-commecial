// Databridge: thin wrappers around the /databridge endpoints, plus the small helpers every screen shares.
import { saveAs } from 'file-saver';
import api from '@/lib/api';

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 };

export function errText(e, fallback = 'Something went wrong. Please try again.') {
  const d = e?.response?.data?.detail;
  if (typeof d === 'string' && d) return d;
  if (d && typeof d === 'object' && !Array.isArray(d) && d.message) return d.message;
  if (Array.isArray(d) && d.length) return d.map((x) => x?.msg || x?.message || '').filter(Boolean).join(' ') || fallback;
  if (e?.code === 'ECONNABORTED') return 'This took too long. Try again, or use fewer files at a time.';
  if (e?.response?.status === 413) return 'This file is too large.';
  if (e?.response?.status === 403) return 'You do not have permission to do this.';
  return fallback;
}

export function formOf(fields) {
  const f = new FormData();
  Object.entries(fields).forEach(([k, v]) => { if (v !== undefined && v !== null) f.append(k, v); });
  return f;
}

const get = (url, params) => api.get(url, { params }).then((r) => r.data);
const post = (url, body, cfg) => api.post(url, body, cfg).then((r) => r.data);

export const dbApi = {
  context: () => get('/databridge/context'),
  addClient: (body) => post('/databridge/clients', body),
  editClient: (id, body) => api.put(`/databridge/clients/${id}`, body).then((r) => r.data),
  removeClient: (id) => api.delete(`/databridge/clients/${id}`).then((r) => r.data),
  settings: (client_id) => get('/databridge/settings', { client_id }),
  saveSettings: (client_id, body) => api.put('/databridge/settings', body, { params: { client_id } }).then((r) => r.data),
  ledgers: (client_id, q = '') => get('/databridge/ledgers', { client_id, q, limit: 80 }),
  rules: (client_id, kind = '') => get('/databridge/rules', { client_id, kind }),
  deleteRule: (id) => api.delete(`/databridge/rules/${id}`).then((r) => r.data),

  documents: (params) => get('/databridge/documents', params),
  document: (id) => get(`/databridge/documents/${id}`),
  uploadDocument: (file, { client_id, kind, fy, mode, use_ai, is_return }) =>
    post('/databridge/documents/upload', formOf({ file, client_id, kind, fy, mode, use_ai: use_ai ? 'true' : 'false', is_return: is_return ? 'true' : 'false' }), MULTIPART),
  patchDocument: (id, body) => api.patch(`/databridge/documents/${id}`, body).then((r) => r.data),
  confirmDocuments: (ids) => post('/databridge/documents/confirm', { ids }),
  rereadDocument: (id, use_ai) => api.post(`/databridge/documents/${id}/reread`, {}, { params: { use_ai: !!use_ai }, timeout: 180000 }).then((r) => r.data),
  deleteDocuments: (ids) => post('/databridge/documents/delete', { ids }),
  documentBlob: (id) => api.get(`/databridge/documents/${id}/file`, { responseType: 'blob' }).then((r) => r.data),

  excelPreview: (file, client_id, kind, returns) => post('/databridge/excel/preview', formOf({ file, client_id, kind, is_return: returns ? 'true' : 'false' }), MULTIPART),
  excelImport: (body) => post('/databridge/excel/import', body),

  mastersCheck: (file, client_id, finix_company_id) =>
    post('/databridge/masters/check', formOf({ file, client_id, finix_company_id: finix_company_id || '' }), MULTIPART),
  mastersCreate: (body) => post('/databridge/masters/create', body),
  masters: (client_id, kind) => get('/databridge/masters', { client_id, kind }),
  mastersTallyFile: (client_id, tally_company) =>
    api.post('/databridge/masters/tally-file', { client_id, tally_company: tally_company || '', only_new: true }, { responseType: 'blob' })
      .then((r) => ({ blob: r.data, count: Number(r.headers?.['x-masters-count'] || 0) })),

  mastersCount: (client_id) => get('/databridge/masters', { client_id, count_only: true }),
  tallyNames: (file, client_id, company = '') => post('/databridge/tally-names', formOf({ file, client_id, company }), MULTIPART),
  forgetTallyNames: (client_id) => api.delete('/databridge/tally-names', { params: { client_id } }).then((r) => r.data),

  read2b: (file, client_id) => post('/databridge/gstr2b/read', formOf({ file, client_id }), MULTIPART),
  create2b: (body) => post('/databridge/gstr2b/create', body, { timeout: 180000 }),

  sendPieces: (id) => get(`/databridge/tally-send/${id}`),
  sendAnswers: (id, body) => post(`/databridge/tally-send/${id}/answers`, body),
  sendAgain: (id, ids) => post(`/databridge/tally-send/${id}/again`, { ids }),
  sendFound: (id, ids) => post(`/databridge/tally-send/${id}/found`, { ids }),
  sendGiveBack: (id) => post(`/databridge/tally-send/${id}/give-back`, {}),

  exportPreview: (body) => post('/databridge/export/preview', body),
  exportRun: (body) => post('/databridge/export/run', body),
  batches: (client_id, page = 1) => get('/databridge/batches', { client_id, page, page_size: 30 }),
  undoBatch: (id) => post(`/databridge/batches/${id}/undo`, {}),
  reopenBatch: (id) => post(`/databridge/batches/${id}/reopen`, {}),

  readStatement: (file, { client_id, fy, bank_ledger, password, use_ai }) =>
    post('/databridge/bank/read', formOf({ file, client_id, fy, bank_ledger, password: password || '', use_ai: use_ai ? 'true' : 'false' }), MULTIPART),
  statements: (client_id) => get('/databridge/bank/statements', { client_id }),
  statement: (id) => get(`/databridge/bank/statements/${id}`),
  deleteStatement: (id) => api.delete(`/databridge/bank/statements/${id}`).then((r) => r.data),
  bankLines: (params) => get('/databridge/bank/lines', params),
  bankParties: (params) => get('/databridge/bank/parties', params),
  bankAssign: (body) => post('/databridge/bank/assign', body),
  lineBills: (id) => get(`/databridge/bank/lines/${id}/bills`),
  setLineBills: (id, bills) => api.put(`/databridge/bank/lines/${id}/bills`, { bills }).then((r) => r.data),
  setLineSplits: (id, splits) => api.put(`/databridge/bank/lines/${id}/splits`, { splits }).then((r) => r.data),
  matchBills: (statement_id) => post('/databridge/bank/match', { statement_id }),
  patchLine: (id, body) => api.patch(`/databridge/bank/lines/${id}`, body).then((r) => r.data),
};

// The Excel report of everything read, errors marked yellow. No ids = every invoice of this kind and year.
export async function downloadInvoiceReport(body, name) {
  try {
    const r = await api.post('/databridge/documents/report', body, { responseType: 'blob', timeout: 120000 });
    saveAs(r.data, name);
  } catch (e) {
    const text = await e?.response?.data?.text?.().catch(() => '');
    let detail = '';
    try { detail = JSON.parse(text || '{}').detail || ''; } catch { /* not JSON */ }
    throw detail ? { response: { data: { detail } } } : e;
  }
}

// The bank statement with its ledgers, as Excel. Nothing is marked as exported.
export const downloadBankExcel = (statementId, name) => downloadFile(`/databridge/bank/statements/${statementId}/excel`, name);

export async function downloadFile(url, name, params) {
  const r = await api.get(url, { responseType: 'blob', params });
  saveAs(r.data, name);
}

export const downloadBatchFile = (batchId, name) => downloadFile(`/databridge/batches/${batchId}/file`, name, { name });
export const downloadBatchZip = (batch) => downloadFile(`/databridge/batches/${batch.id}/zip`, `${batch.client_name || 'Client'} ${batch.fy} Databridge export.zip`);
export const downloadMastersTemplate = () => downloadFile('/databridge/masters/template', 'Databridge ledgers and items template.xlsx');

// Run async work over a list with a few in flight at a time, reporting progress as it goes.
export async function inBatches(items, worker, { size = 3, onProgress } = {}) {
  let done = 0;
  const out = new Array(items.length);
  let next = 0;
  async function lane() {
    while (next < items.length) {
      const i = next; next += 1;
      try { out[i] = { ok: true, value: await worker(items[i], i) }; } catch (e) { out[i] = { ok: false, error: e }; }
      done += 1;
      if (onProgress) onProgress(done, items.length);
    }
  }
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, lane));
  return out;
}

const INR = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const inr = (n) => (n === null || n === undefined || n === '' || Number.isNaN(Number(n)) ? '—' : INR.format(Number(n)));
export const inrRs = (n) => `₹${INR.format(Number(n) || 0)}`;
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fmtDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
  return m ? `${m[3]}-${MON[Number(m[2]) - 1]}-${m[1]}` : (iso || '—');
}
export function fmtWhen(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getDate())}-${MON[d.getMonth()]}-${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
