// Board meetings, EGMs and the AGM in the company's meeting records (prepared in ROC Yearly Compliance, or read from
// uploaded papers), carried into the annual papers' dates.
// What a person typed, changed or removed here stays theirs; what was only brought in follows the register.

const norm = (name) => String(name || '').trim().toLowerCase().replace(/\s+/g, ' ');
const same = (a = [], b = []) => [...a].map(norm).sort().join('|') === [...b].map(norm).sort().join('|');

/** `value` holds the dates (the check screen's, or the whole form), `source` what the server read from the register.
 * Returns `value` itself when nothing changes. */
export function withMeetings(value, source, names = []) {
  const spelled = (name) => names.find((n) => norm(n) === norm(name)) || name;     // as written on these papers
  const found = new Map(source.meetings.map((m) => [m.date, m.absent.map(spelled)]));
  const linked = { ...(value.linked_meetings || {}) };
  let rows = (value.meeting_dates || []).map((date, i) => ({ date, absent: value.meeting_absent?.[i] || [] }));

  // brought in earlier but no longer in the register (deleted, or its date corrected): goes, unless changed here
  Object.keys(linked).filter((date) => !found.has(date)).forEach((date) => {
    rows = rows.filter((r) => r.date !== date || !same(r.absent, linked[date]));
    delete linked[date];
  });

  let added = false;
  found.forEach((absent, date) => {
    const row = rows.find((r) => r.date === date);
    if (row) {
      const untouched = date in linked ? same(row.absent, linked[date]) : !row.absent.length;
      if (untouched) row.absent = absent;
      linked[date] = absent;
    } else if (!(date in linked)) {          // one that was brought in and then removed here is not brought back
      rows.push({ date, absent });
      linked[date] = absent;
      added = true;
    }
  });
  if (added) rows = rows.filter((r) => r.date).sort((a, b) => a.date.localeCompare(b.date));

  let { agm_date: agm = '' } = value;
  let linkedAgm = value.linked_agm || '';
  if (source.agm_date !== linkedAgm) {
    if (!agm || agm === linkedAgm) agm = source.agm_date;
    linkedAgm = source.agm_date;
  }

  // EGMs: the same rule, dates only
  const egmsFound = source.egms || [];
  let egms = [...(value.egm_dates || [])];
  let linkedEgms = [...(value.linked_egms || [])];
  const gone = linkedEgms.filter((d) => !egmsFound.includes(d));
  egms = egms.filter((d) => !gone.includes(d));
  linkedEgms = linkedEgms.filter((d) => !gone.includes(d));
  egmsFound.filter((d) => !linkedEgms.includes(d)).forEach((d) => {
    if (!egms.includes(d)) egms = [...egms, d].filter(Boolean).sort();
    linkedEgms.push(d);
  });

  const next = {
    egm_dates: egms, linked_egms: linkedEgms,
    meeting_dates: rows.map((r) => r.date),
    meeting_absent: rows.some((r) => r.absent.length) ? rows.map((r) => r.absent) : [],
    agm_date: agm, linked_meetings: linked, linked_agm: linkedAgm,
  };
  const before = {
    egm_dates: value.egm_dates || [], linked_egms: value.linked_egms || [],
    meeting_dates: value.meeting_dates || [],
    meeting_absent: (value.meeting_absent || []).some((a) => a?.length) ? (value.meeting_dates || []).map((_, i) => value.meeting_absent[i] || []) : [],
    agm_date: value.agm_date || '', linked_meetings: value.linked_meetings || {}, linked_agm: value.linked_agm || '',
  };
  return JSON.stringify(next) === JSON.stringify(before) ? value : { ...value, ...next };
}
