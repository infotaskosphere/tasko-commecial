// ROC Sphere annual compliance: what the company tabs and the LLP tab share — the blank form, the company's details as
// read from Clients, and the words for a failure.

import { DEED } from './llp/LlpBoxes';

export const AUDITOR = { name: '', title: 'CHARTERED ACCOUNTANT', mem_no: '', address: '', proceedings: '' };
export const FIGURES = { revenue: '', other_income: '', total_expenses: '', prior_period: '', exceptional: '', current_tax: '', deferred_tax: '', earlier_tax: '' };
export const FIGURE_LABELS = [['revenue', 'Revenue from operations'], ['other_income', 'Other income'], ['total_expenses', 'Total expenses'],
  ['prior_period', 'Prior period expense'], ['exceptional', 'Exceptional items'], ['current_tax', 'Current tax'], ['deferred_tax', 'Deferred tax'], ['earlier_tax', 'Tax of earlier years']];

/** The year that has just ended: FY 2025-26 from April 2026 to March 2027. */
export const lastFyStart = () => { const d = new Date(); return d.getMonth() >= 3 ? d.getFullYear() - 1 : d.getFullYear() - 2; };

export const emptyForm = (entity) => ({
  entity, name: '', cin: '', office: '', email: '', fy_start: lastFyStart(), place: '', report_date: '', request_date: '', consent_date: '',
  agm_date: '', agm_time: '11:00', meeting_time: '11:00', disclosure_date: '', disclosure_place: '', posh_received: '0', posh_disposed: '0', posh_pending: '0', maternity: true, auditor_bm_date: '', meeting_dates: ['', '', '', ''], meeting_date: '', face_value: '10',
  people: [], members: [], signer1: 0, signer2: 1, auditor: { ...AUDITOR }, figures: { ...FIGURES }, documents: null,
  paper: 'annual', deed: { ...DEED },
});

// What actually went wrong, in words: the server's own message, the box it refused, or why nothing came back.
export const errMsg = (e, fallback) => {
  const detail = e?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  const what = fallback.replace(/ Please try again\.$/, '');
  if (Array.isArray(detail) && detail.length) {
    const d = detail[0];
    return `${what} Reason: ${(d.loc || []).filter((x) => x !== 'body').join(' → ')}: ${d.msg}`;
  }
  const code = e?.response?.status;
  if (code) return `${what} Reason: the server answered with error ${code}${code >= 502 ? ' (it may be restarting; try again in a minute)' : ''}.`;
  if (e?.code === 'ECONNABORTED') return `${what} Reason: the server took too long to answer.`;
  if (e?.request) return `${what} Reason: the server could not be reached. Check your internet connection.`;
  return e?.message ? `${what} Reason: ${e.message}` : fallback;
};
export async function blobError(e, fallback) {
  const d = e?.response?.data;
  if (d instanceof Blob) {
    let data = {};
    try { data = JSON.parse(await d.text()); } catch { /* not JSON */ }
    return errMsg({ response: { ...e.response, data } }, fallback);
  }
  return errMsg(e, fallback);
}

export const belongs = (entity, c) => {
  const llp = c.category === 'llp' || (!!c.llpin && !c.cin);
  if (entity === 'llp') return llp;
  return !llp && (c.category === 'section_8') === (entity === 's8');
};

export const fromCompany = (entity, c) => {
  let list = entity === 'llp' ? (c.designated_partners?.length ? c.designated_partners : c.directors) : c.directors;
  if (entity === 'llp') {
    const key = (p) => String(p.din || p.name || '').trim().toLowerCase();
    const have = new Set((list || []).map(key));
    list = [...(list || []), ...(c.partners || []).filter((p) => !have.has(key(p))).map((p) => ({ ...p, designated: false }))];
  }
  return {
    name: c.company_name || '', cin: c.cin || c.llpin || '', office: c.registered_office_address || '', email: c.email || '',
    ...(entity === 'llp' && c.date_of_incorporation ? { details: { date_of_incorporation: String(c.date_of_incorporation).slice(0, 10) } } : {}),
    people: (list || []).filter((p) => !p.date_of_cessation).map((p) => ({ name: p.name || '', din: p.din || '', appointed: p.date_of_appointment || '', contribution: '', ...(entity !== 'llp' && p.designation ? { designation: p.designation } : {}), ...(p.designated === false ? { designated: false } : {}) })),
    members: (c.shareholders || []).map((m) => ({ name: m.name || '', address: m.address || m.details || '', folio: m.folio_no || '', shares: String(m.shares_held || m.shares || '') })),
    signer1: 0, signer2: 1,
  };
};
