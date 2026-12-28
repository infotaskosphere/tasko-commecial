// What is typed on each meeting paper, and what Save hands on to the others, while the app stays open. It lives in
// the browser session only; nothing is sent to the server for it.
const KEY = (companyId) => `roc-meeting-session:${companyId}`;

// which meeting each paper is about. 'any' follows the meeting that was saved; '' is not about a meeting.
const PAPERS = {
  notice: 'any', resolution: 'board', minutes: 'any', 'general-resolution': 'general',
  'leave-of-absence': 'board', 'explanatory-statement': 'general', 'proxy-form': 'general', 'attendance-slip': 'general',
  'dir-2': '', 'dir-8': '', 'cs-consent': '',
};
const TYPED = ['notice', 'resolution', 'minutes', 'general-resolution'];        // the rest are the ready formats

const EVERY = ['venue', 'chairman', 'contact', 'director', 'signing_place', 'signing_date',
  'signatory_name', 'signatory_designation', 'signatory_number'];
const OF_THE_MEETING = ['meeting_date', 'meeting_time', 'meeting_number', 'notice_date'];
const ATTENDANCE = ['directors_present', 'directors_absent'];

const filled = (v) => (Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null && v !== '');
const kindOf = (type) => (type === 'agm' || type === 'egm' ? 'general' : 'board');
const businessOf = (values) => (values.special_business?.length ? values.special_business
  : (values.resolutions || []).filter((r) => r && typeof r === 'object'));

const read = (companyId) => {
  try { return JSON.parse(sessionStorage.getItem(KEY(companyId)) || '{}') || {}; } catch { return {}; }
};
const write = (companyId, all) => {
  try { sessionStorage.setItem(KEY(companyId), JSON.stringify(all)); } catch { /* storage switched off */ }
};

export const paperOf = (slug) => (slug === 'board-resolution' ? 'resolution' : slug);

export const draftOf = (companyId, paper) => read(companyId)[paper] || {};

// a ready format is sent its resolutions as bare titles; it is typed as one box of lines
const asTyped = (paper, values) => {
  if (TYPED.includes(paper)) return values;
  const { resolutions = [], ...rest } = values;
  return { ...rest, lines: resolutions.join('\n') };
};

/** Kept as it is typed, so moving to another paper and back loses nothing. */
export function keepDraft(companyId, paper, values) {
  write(companyId, { ...read(companyId), [paper]: asTyped(paper, values) });
}

function carry(paper, values, target, draft) {
  const next = { ...draft };
  EVERY.forEach((k) => { if (filled(values[k])) next[k] = values[k]; });
  const kind = PAPERS[paper] === 'any' ? kindOf(values.meeting_type) : PAPERS[paper];
  const wants = PAPERS[target];
  if (!kind || !wants) return next;

  const business = businessOf(values).map((r) => ({ ...r }));
  const same = wants === 'any' || wants === kind;
  if (same) {
    const type = kind === 'board' ? 'board' : values.meeting_type || next.meeting_type || 'agm';
    // another kind of meeting: nothing of the earlier one's date or attendance belongs to it
    if (next.meeting_type && next.meeting_type !== type) {
      [...OF_THE_MEETING, ...ATTENDANCE, 'members_present', 'resolutions', 'special_business', 'agenda_items'].forEach((k) => delete next[k]);
    }
    next.meeting_type = type;
    OF_THE_MEETING.forEach((k) => { if (filled(values[k])) next[k] = values[k]; });
    if (kind === 'board') ATTENDANCE.forEach((k) => { if (filled(values[k])) next[k] = values[k]; });
    if (target === 'minutes') { delete next.selected_record_id; delete next.occasion; }
  }
  // the other kind of meeting only gets the business when it has none of its own
  if (business.length && (same || !businessOf(next).length)) {
    if (target === 'notice') next.special_business = business;
    else if (TYPED.includes(target)) next.resolutions = business;
    else next.lines = business.map((r) => r.particulars).filter(Boolean).join('\n');
  }
  return next;
}

/** Save: keep this paper and hand what is filled on it to every other paper. */
export function saveDraft(companyId, paper, typed) {
  const values = asTyped(paper, typed);
  const all = read(companyId);
  all[paper] = values;
  Object.keys(PAPERS).filter((target) => target !== paper)
    .forEach((target) => { all[target] = carry(paper, typed, target, all[target] || {}); });
  write(companyId, all);
}
