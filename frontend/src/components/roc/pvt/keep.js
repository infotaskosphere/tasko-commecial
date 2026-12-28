// What a person typed beside the documents must survive going back, checking again, or reading the files again.
import { NO_DATES } from './DateFields';

const filled = (o) => Object.fromEntries(Object.entries(o || {}).filter(([, v]) => v !== '' && v != null && !(Array.isArray(v) && !v.length)));
const same = (a, b) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();
const person = (a) => (b) => (a.din && b.din ? a.din === b.din : same(a.name, b.name));

/** The directors as read, with what their KYC cards gave. */
export const withCards = (review) => review.directors.map((d) => {
  const card = review.kyc?.people.find((p) => p.director === d.name);
  return card ? { ...d, relative: card.relative, address: card.address } : d;
});

/** KYC cards read on their own: what a card shows replaces that person's name of parent or spouse and address. */
export const withSavedCards = (form, matched = {}) => {
  const filled = new Set();
  const put = (p, keys) => {
    const card = matched[p.name];
    const patch = Object.fromEntries(keys.filter((k) => card?.[k] && !same(card[k], p[k])).map((k) => [k, card[k]]));
    if (Object.keys(patch).length) filled.add(p.name);
    return { ...p, ...patch };
  };
  return {
    form: { ...form, people: (form.people || []).map((p) => put(p, ['relative', 'address'])), members: (form.members || []).map((m) => put(m, ['address'])) },
    filled: [...filled],
  };
};

/**
 * What last year's filed forms gave, put into the blanks of the form. Nothing typed or read is replaced. An ADT-1 reference
 * number is left out when the auditor is appointed afresh this year (`freshAuditor`), as the old one no longer applies.
 * `freshAuditor(since, adtYear)`: `adtYear` is the AGM of an uploaded ADT-1, which may be the one filed for this year.
 */
export const withFiled = (form, filed, freshAuditor = () => false) => {
  if (!filed || !form) return form;
  const since = form.auditor_since || filed.since || '';
  const boxes = { ...filed.boxes };
  if (freshAuditor(Number(since || 0), Number(filed.since || 0))) delete boxes.adt1_srn;
  const details = { ...form.details };
  if (!details.date_of_incorporation && filed.incorporated) details.date_of_incorporation = filed.incorporated;
  // from the other papers (certificates, a company PAN card, a return): blanks only
  Object.entries(filed.details || {}).forEach(([k, v]) => { if (!details[k]) details[k] = v; });
  const identity = {};
  ['office', 'email'].forEach((k) => { if (!form[k] && filed[k]) identity[k] = filed[k]; });
  const auditor = { ...form.auditor };
  if (!auditor.address && filed.auditor_address) auditor.address = filed.auditor_address;
  return { ...form, ...identity, aoc: { ...boxes, ...filled(form.aoc) }, details, auditor, auditor_since: since };
};

// typed only beside the documents, so the files never overwrite them
const TYPED = ['related_approval', 'request_date', 'consent_date', 'agm_time', 'meeting_time', 'meeting_count', 'disclosure_date',
  'disclosure_place', 'posh_received', 'posh_disposed', 'posh_pending', 'maternity', 'signer1', 'signer2', 'place', 'auditor_since', 'appointing'];
// also asked on the check screen, so what comes from there is newer; the old one only fills a blank
const DATES = ['agm_date', 'meeting_dates', 'meeting_absent', 'auditor_bm_date', 'report_date'];
const blank = (v) => (Array.isArray(v) ? v.every(blank) : v === '' || v == null);

/** Leaving the documents: the check screen must show what was last typed beside them, not what it had before. */
export const backFromDocuments = (state) => {
  const form = state.form;
  if (state.step < 3 || !form) return {};
  return {
    dates: Object.fromEntries(Object.keys(NO_DATES).map((k) => [k, form[k] ?? NO_DATES[k]])),
    directors: state.directors.map((d) => {
      const p = (form.people || []).find(person(d));
      return p ? { ...d, relative: p.relative || d.relative || '', address: p.address || d.address || '' } : d;
    }),
  };
};

/** A figure typed over what was read stays; otherwise the newly checked one is used. */
const figures = (old, read, fresh) => Object.fromEntries(Object.entries(fresh || {}).map(([k, v]) => [k, read && old?.[k] !== read[k] ? old?.[k] : v]));

const related = (old = [], fresh = []) => {
  const left = [...old];
  const rows = fresh.map((row) => {
    const i = left.findIndex((o) => o.read !== undefined && same(o.party, row.party) && same(o.nature, row.nature));
    if (i < 0) return row;
    const [kept] = left.splice(i, 1);
    return { ...kept, amount: kept.amount === kept.read ? row.amount : kept.amount, read: row.read };
  });
  return [...rows, ...left.filter((o) => o.read === undefined)];     // the ones added by hand
};

export function keepTyped(old, fresh) {
  if (!old) return fresh;
  const out = { ...fresh };
  TYPED.forEach((k) => { if (!blank(old[k])) out[k] = old[k]; });
  DATES.forEach((k) => { if (blank(fresh[k]) && !blank(old[k])) out[k] = old[k]; });
  out.people = fresh.people.map((p) => { const was = (old.people || []).find(person(p)); return was ? { ...was, ...filled(p), interests: was.interests?.length ? was.interests : p.interests } : p; });
  // another year's papers: the people stay, that year's meetings, figures and transactions do not
  if (old.read_fy && old.read_fy !== fresh.read_fy) return { ...fresh, people: out.people };
  out.members = fresh.members.map((m) => { const was = (old.members || []).find((o) => same(o.name, m.name)); return was ? { ...was, ...filled(m) } : m; });
  out.auditor = { ...old.auditor, ...filled(fresh.auditor) };
  out.figures = figures(old.figures, old.read_figures, fresh.figures);
  out.previous = figures(old.previous, old.read_previous, fresh.previous);
  out.related = related(old.related, fresh.related);
  // the boxes of the AOC-4 drafts typed by hand stay; a reading with no audit report leaves the one already read
  out.aoc = { ...fresh.aoc, ...filled(old.aoc) };          // what was typed wins; last year's forms fill the blanks
  if (!Object.keys(fresh.report || {}).length) { out.report = old.report || {}; out.report_unsure = old.report_unsure || {}; }
  if (!Object.keys(fresh.accounts || {}).length) out.accounts = old.accounts || {};
  return out;
}
