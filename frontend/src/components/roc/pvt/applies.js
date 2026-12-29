// Which forms a company files for a year. ADT-1: only when an auditor is appointed at this AGM (the first AGM, or the
// five years of the last appointment are over). MGT-7A: a small company (or an OPC); MGT-7: every other company.
// AOC-4 and MBP-1: every company. Kept free of React, so it is tested with node (backend/tests/test_roc_applies.py).

export const CRORE = 10000000;
const num = (v) => {
  const text = String(v ?? '').replace(/,/g, '').trim();
  return text !== '' && Number.isFinite(Number(text)) ? Number(text) : null;
};

/** The year of the meeting that appoints: its accounting years run from that April. */
export function agmYear(agmDate, fyStart) {
  const m = /^(\d{4})-(\d{2})/.exec(agmDate || '');
  if (!m) return fyStart + 1;
  return Number(m[2]) >= 4 ? Number(m[1]) : Number(m[1]) - 1;
}

/** The company's first financial year, so its first AGM. A company formed on or after 1 January has that year end on
 * 31 March of the following year (section 2(41)). */
export const firstYear = (incorporated, fyStart) => {
  const text = String(incorporated || '').trim();
  const typed = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(text);
  const iso = typed ? `${typed[3]}-${typed[2].padStart(2, '0')}-${typed[1].padStart(2, '0')}` : /^\d{4}-/.test(text) ? text : '';
  return !!iso && iso >= `${fyStart}-01-01`;
};

/** `since`: the year of the AGM at which the present auditor was appointed (0: not said). `override`: the person's own answer. */
export function auditorDue({ since, year, first, override }) {
  if (override === true || override === false) return override;
  if (first || !since) return true;
  return since >= year || year - since >= 5;
}

/** A company or LLP holding more than half the shares makes this one its subsidiary. */
export function holder(members = []) {
  const shares = members.map((m) => ({ name: String(m.name || ''), n: num(m.shares) || 0 }));
  const total = shares.reduce((sum, m) => sum + m.n, 0);
  const top = shares.find((m) => total && m.n * 2 > total && /\b(private|pvt|limited|ltd|llp)\b/i.test(m.name));
  return top ? { name: top.name, percent: (top.n * 100) / total } : null;
}

/**
 * A small company: private, paid-up capital up to ₹10 crore and turnover of the year before up to ₹100 crore, and
 * neither a holding nor a subsidiary company. A public or Section 8 company never is.
 */
export function smallCompany({ companyType, name, capital, turnoverBefore, turnover, first, members }) {
  if (companyType !== 'private') return { small: false, why: `${companyType === 'section_8' ? 'A Section 8 company' : 'A public company'} is never a small company, so it files MGT-7.` };
  if (/\bOPC\b/i.test(name || '')) return { small: true, why: 'A one person company files MGT-7A.' };
  const owner = holder(members);
  if (owner) return { small: false, why: `${owner.name} holds ${owner.percent.toFixed(2)}% of the shares, so this is a subsidiary and never a small company: MGT-7.` };
  const paid = num(capital) || 0;
  if (paid > 10 * CRORE) return { small: false, why: 'Paid-up capital is above ₹10 crore, so MGT-7.' };
  const before = num(turnoverBefore);
  const sales = first ? 0 : before ?? num(turnover) ?? 0;
  if (sales > 100 * CRORE) return { small: false, why: 'Turnover is above ₹100 crore, so MGT-7.' };
  const basis = first ? 'in its first year' : before === null ? '(this year’s turnover: the year before is not filled)' : 'and the year before’s turnover is up to ₹100 crore';
  return { small: true, why: `Small company: capital up to ₹10 crore ${basis}, so MGT-7A.` };
}

/** MGT-8, a practising company secretary's certificate: capital of ₹10 crore or turnover of ₹50 crore, or when asked for. */
export const needsMgt8 = ({ capital, turnover, asked }) => asked === 'Yes' || (num(capital) || 0) >= 10 * CRORE || (num(turnover) || 0) >= 50 * CRORE;

/** An audit report signed this late leaves too little time for a full notice of the AGM, so a shorter notice is
 * prepared too: after 4 September of the year the accounts close (AGM by 30 September), or after 5 December for a
 * first AGM, which may be held up to 31 December. */
export const signedLate = (text, fy, first = false) => {
  const t = String(text || '').trim();
  const typed = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(t);
  const iso = typed ? `${typed[3]}-${typed[2].padStart(2, '0')}-${typed[1].padStart(2, '0')}` : /^\d{4}-\d{2}-\d{2}$/.test(t) ? t : '';
  return !!iso && iso > `${fy ? Number(fy) + 1 : iso.slice(0, 4)}-${first ? '12-05' : '09-04'}`;
};
