// Rectification of documents: what a second reading may change, and what must stay. Three things are compared: what is
// on screen now, what the documents said last time (`base`) and what they say now. A value the corrected documents
// state differently is taken; everything else stays as it is, so nothing typed by hand is lost. Kept free of React,
// so it is tested with node (backend/tests/test_roc_rectify.py).

const isObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
const blank = (v) => (Array.isArray(v) ? v.every(blank) : isObject(v) ? Object.values(v).every(blank) : v === '' || v === null || v === undefined);
export const bare = (v) => String(v || '').toLowerCase().replace(/private|pvt|limited|ltd|[^a-z0-9]/g, '');

/** Long text (the auditor's report, section by section) is remembered by a fingerprint only. */
export const squash = (v) => {
  if (typeof v === 'string') {
    const text = v.trim();
    if (text.length <= 200) return text;
    let h = 2166136261;
    for (let i = 0; i < text.length; i += 1) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
    return `#${text.length}:${(h >>> 0).toString(36)}`;
  }
  if (Array.isArray(v)) return v.map(squash);
  if (isObject(v)) return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, squash(x)]));
  return v;
};
const flat = (v) => (v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(squash(v)) : String(squash(String(v))));
const same = (a, b) => flat(a) === flat(b);

// never from a reading: chosen or typed on the screen (or brought from the meeting records), so only a blank is filled
const YOURS = new Set(['related_approval', 'request_date', 'consent_date', 'agm_date', 'agm_time', 'meeting_time', 'meeting_count',
  'meeting_dates', 'meeting_absent', 'meeting_date', 'egm_dates', 'linked_meetings', 'linked_agm', 'linked_egms', 'auditor_bm_date',
  'report_date', 'disclosure_date', 'disclosure_place', 'posh_received', 'posh_disposed', 'posh_pending', 'maternity', 'signer1',
  'signer2', 'place', 'auditor_since', 'appointing', 'documents', 'certifier', 'entity', 'fy_start', 'paper', 'deed', 'read_base',
  'read_typed', 'read_filed', 'papers', 'read_figures', 'read_previous', 'read_fy']);
// these can also come from a KYC card or an old form, which may not have been read again: never cleared
const FROM_SIDE_PAPERS = new Set(['relative', 'address', 'office', 'email', 'pan', 'date_of_incorporation']);

const who = (p) => p.din || bare(p.name);
const ROWS = {
  people: { key: who, say: (p) => p.name, name: 'Director', fields: ['name', 'din', 'designation', 'appointed', 'relative', 'address'] },
  members: { key: (p) => bare(p.name), say: (p) => p.name, name: 'Shareholder', fields: ['name', 'folio', 'shares', 'address'] },
  related: { key: (r) => `${bare(r.party)}|${bare(r.nature)}`, say: (r) => `${r.party}, ${r.nature}`, name: 'Related party' },
  statements: { key: (r) => bare(r[0]), say: (r) => r[0], name: 'Accounts line' },
};

const NAMES = {
  name: 'Company name', cin: 'CIN', office: 'Registered office', email: 'Email', face_value: 'Face value',
  'auditor.name': 'Auditor', 'auditor.mem_no': 'Membership no.', 'details.udin': 'UDIN', 'details.frn': 'Firm registration no.',
  'details.firm_name': 'Auditor’s firm', 'details.signed_on': 'Audit report date', 'details.opinion': 'Audit opinion',
  'details.paid_up_capital': 'Paid-up capital', 'details.authorized_capital': 'Authorised capital', 'details.pan': 'PAN',
  'figures.revenue': 'Revenue', 'figures.other_income': 'Other income', 'figures.total_expenses': 'Total expenses',
};
const WORKING = new Set(['unit_name', 'tolerance', 'membership_no', 'caro_applies', 'scanned']);   // not worth telling
const label = (path) => {
  if (NAMES[path]) return NAMES[path];
  const [group, ...rest] = path.split('.');
  const last = (rest.pop() || group).replace(/_/g, ' ');
  if (group === 'previous') return `${NAMES[`figures.${last.replace(/ /g, '_')}`] || last} (year before)`;
  if (group === 'report' || group === 'report_unsure') return `Auditor’s report: ${last}`;
  if (group === 'aoc') return `Form box: ${last}`;
  return last.charAt(0).toUpperCase() + last.slice(1);
};
const noted = (ctx, path, from, to) => {
  const [group, last] = [path.split('.')[0], path.split('.').pop()];
  if (ctx.quiet || WORKING.has(last) || group === 'report_unsure') return;
  const long = group === 'report' || typeof to === 'object';
  ctx.changed.push({ what: label(path), from: long ? '' : String(from ?? ''), to: long ? 'updated' : String(to ?? '') });
};

function value(cur, base, now, ctx, key, path, side) {
  if (key === 'interests' && !blank(cur)) return cur;          // a director's other companies are kept as on screen
  if (isObject(now) || isObject(cur)) return object(cur || {}, base || {}, now || {}, ctx, path, side || key === 'aoc');
  if (blank(now)) {
    // every paper of last time was read again and none says this any more: it came from the one taken out
    if (ctx.full && !side && !FROM_SIDE_PAPERS.has(key) && !blank(base) && !blank(cur) && same(cur, base)) {
      noted(ctx, path, cur, '');
      if (!Array.isArray(cur)) return now ?? '';
      return path.startsWith('report_unsure') ? [] : cur.map(() => '');      // a line of the accounts keeps its two cells
    }
    return cur ?? now;
  }
  if (base !== undefined && same(now, base)) return cur === undefined ? now : cur;         // the correction left it alone
  if (!same(cur, now)) noted(ctx, path, cur, now);
  return now;
}

function object(cur, base, now, ctx, path, side) {
  const out = { ...cur };
  new Set([...Object.keys(cur), ...Object.keys(now)]).forEach((k) => {
    if (!path && ctx.skip?.includes(k)) return;
    if (!path && YOURS.has(k)) { if (blank(cur[k]) && now[k] !== undefined) out[k] = now[k]; return; }
    const at = path ? `${path}.${k}` : k;
    if (!path && ROWS[k]) { out[k] = rows(cur[k] || [], base[k] || [], now[k] || [], ROWS[k], ctx); return; }
    const next = value(cur[k], base[k], now[k], ctx, k, at, side);
    if (next !== undefined) out[k] = next;
  });
  return out;
}

const row = (cur, base, now, spec, ctx) => {
  const inner = { ...ctx, changed: [] };
  const out = Array.isArray(now)                    // a line of the accounts: [label, this year, the year before]
    ? now.map((x, i) => (i === 0 ? cur[0] : value(cur[i], base?.[i], x, inner, String(i), `statements.${i}`, false)))
    : object(cur, base || {}, now, inner, 'row', false);
  // a row you added by hand has only had its blanks filled: nothing of yours changed
  if (inner.changed.some((c) => base !== undefined || c.from !== '')) ctx.changed.push({ what: `${spec.name} ${spec.say(out)}`, from: '', to: 'updated' });
  return out;
};

const untouched = (cur, base) => Object.keys(base).every((k) => same(cur[k], base[k]));

/** Rows of a list, matched by who or what they are. */
export function rows(cur, base, now, spec, ctx) {
  const left = [...cur];
  const was = [...base];
  const take = (list, k) => { const i = list.findIndex((r) => spec.key(r) === k); return i < 0 ? undefined : list.splice(i, 1)[0]; };
  const tell = (r, to) => { if (!ctx.quiet) ctx.changed.push({ what: `${spec.name} ${spec.say(r)}`, from: '', to }); };
  const out = [];
  now.forEach((n) => {
    const k = spec.key(n);
    const c = take(left, k);
    const b = take(was, k);
    if (c) out.push(row(c, b, n, spec, ctx));
    else if (!b) { out.push(n); tell(n, 'added'); } else if (!untouched(n, b)) { out.push(n); tell(n, 'added again'); }   // else: you removed it
  });
  left.forEach((c) => {
    const b = take(was, spec.key(c));
    if (!b || !ctx.full) out.push(c);                                  // typed in by hand, or not all papers read again
    else if (!untouched(c, b)) { out.push(c); tell(c, 'kept, as you had changed it'); } else tell(c, 'removed');
  });
  return out;
}

/** `full`: every paper read last time was read again (or taken out on purpose). `skip`: lists settled elsewhere. */
export function rectified(cur, base, now, full, skip) {
  const ctx = { full, changed: [], skip };
  return { form: object(cur || {}, base || {}, now || {}, ctx, '', false), changed: ctx.changed };
}

const samePerson = (kind, a, b) => (kind === 'people' && a.din && b.din ? a.din === b.din : bare(a.name) === bare(b.name));

/** For a list the check screen has already settled (directors, shareholders): who came, went or was changed. */
export function rowsChanged(kind, before, after) {
  const spec = ROWS[kind];
  const left = [...(before || [])];
  const out = [];
  (after || []).forEach((row) => {
    const i = left.findIndex((r) => samePerson(kind, r, row));
    const [was] = i < 0 ? [] : left.splice(i, 1);
    const to = !was ? 'added' : spec.fields.some((k) => !same(was[k], row[k]) && !(k === 'designation' && !was[k])) ? 'updated' : '';
    if (to) out.push({ what: `${spec.name} ${spec.say(row)}`, from: '', to });
  });
  return [...out, ...left.map((r) => ({ what: `${spec.name} ${spec.say(r)}`, from: '', to: 'removed' }))];
}

/** What the documents say now, to compare the next reading with. Details only a person gives are left out. */
export function newBase(base, now, full) {
  const read = Object.fromEntries(Object.entries(now || {}).filter(([k]) => !YOURS.has(k)));
  if (!base || !Object.keys(base).length) return squash(read);
  const ctx = { full, changed: [], quiet: true };
  return squash(object(base, base, read, ctx, '', false));
}

/** The boxes of last year's forms: one that came from a wrong form takes the corrected form's value. */
export function refiled(aoc, was, now) {
  const out = { ...aoc };
  const changed = [];
  Object.entries(now || {}).forEach(([k, v]) => {
    if (was?.[k] === undefined || same(v, was[k]) || !same(out[k], was[k]) || blank(v)) return;
    changed.push({ what: label(`aoc.${k}`), from: String(out[k]), to: String(v) });
    out[k] = v;
  });
  return { aoc: out, changed };
}

// ── the check screen ──────────────────────────────────────────────────────────

const readValue = (review, key) => (key === 'unit_name' ? review.unit_name
  : key.startsWith('row:') ? [...(review.figures || []), ...(review.balance || [])].find((r) => r.key === key.slice(4))?.current
    : review.fields?.[key]?.value);

/** What was answered or typed on the check screen, with what had been read there. */
export const answered = (review, values) => Object.fromEntries(Object.entries(values || {})
  .filter(([, v]) => String(v).trim() !== '').slice(0, 80).map(([k, v]) => [k, [readValue(review, k) ?? '', v]]));

/** Those answers, for every detail the new reading still reads the same way. */
export const carried = (review, typed) => Object.fromEntries(Object.entries(typed || {})
  .filter(([k, [read]]) => same(readValue(review, k) ?? '', read)).map(([k, [, v]]) => [k, v]));

export const asDirector = (p) => ({ name: p.name, din: p.din || '', designation: p.designation || 'Director',
  date_of_appointment: p.appointed || '', relative: p.relative || '', address: p.address || '' });
export const asPerson = (d) => ({ name: d.name, din: d.din || '', designation: d.designation || 'Director',
  appointed: d.date_of_appointment || '', relative: d.relative || '', address: d.address || '' });
export const asMember = (h) => ({ ...h, shares: String(h.shares ?? '') });

/** The directors or shareholders for the check screen: as now read, with what had been typed. */
export const checkRows = (cur, base, now, kind, full) => rows(cur, base, now, ROWS[kind], { full, changed: [], quiet: true });

// ── the list of documents ─────────────────────────────────────────────────────

export const MAIN = ['master', 'certificate', 'audit', 'financials', 'shareholders', 'deed', 'accounts'];
export const paperId = (kind, f) => `${kind}|${f.name}|${f.size}`;
const filesOf = (chosen) => Object.entries(chosen || {}).flatMap(([kind, f]) => [].concat(f || []).map((file) => ({ kind, name: file.name, size: file.size, file })));

/** Every document read for this company: the file itself where this screen or this computer still has it.
 * `onlyRecorded`: files chosen on screen but never read for this company are not listed. */
export function listPapers(recorded, chosen, kept, onlyRecorded) {
  const out = new Map();
  const known = new Set((recorded || []).map((p) => paperId(p.kind, p)));
  [...(kept || []).map(({ kind, file }) => ({ kind, name: file.name, size: file.size, file })), ...filesOf(chosen)]
    .forEach((e) => { if (!onlyRecorded || known.has(paperId(e.kind, e))) out.set(paperId(e.kind, e), e); });
  (recorded || []).forEach((p) => { if (!out.has(paperId(p.kind, p))) out.set(paperId(p.kind, p), { ...p, file: null }); });
  return [...out.values()];
}

/** The names to remember after a reading: what was sent, and earlier ones neither taken out nor replaced. */
export function papersAfter(recorded, sent, removed = []) {
  const gone = new Set(removed);
  const now = filesOf(sent).map(({ kind, name, size }) => ({ kind, name, size }));
  const has = new Set(now.map((p) => paperId(p.kind, p)));
  const replaced = new Set(now.map((p) => p.kind).filter((k) => MAIN.includes(k)));
  return [...now, ...(recorded || []).filter((p) => !gone.has(paperId(p.kind, p)) && !has.has(paperId(p.kind, p)) && !replaced.has(p.kind))].slice(0, 40);
}

/** Were all the company papers of last time read again (or taken out on purpose)? */
export const allRead = (recorded, sent, removed = []) => {
  const kinds = new Set([...filesOf(sent).map((e) => e.kind), ...removed.map((id) => id.split('|')[0])]);
  return (recorded || []).every((p) => !MAIN.includes(p.kind) || kinds.has(p.kind));
};

/** Was a company paper (not just a KYC card or an "other" document) taken out or added? */
export const mainChanged = (removed, added) => removed.some((id) => MAIN.includes(id.split('|')[0]))
  || Object.entries(added).some(([kind, list]) => MAIN.includes(kind) && list.length);

/** What to send when "Proceed" is pressed. A changed company paper is read together with the others still to hand;
 * a changed KYC card or other document is read on its own. */
export function toRead(entries, removed, added) {
  const gone = new Set(removed);
  const files = {};
  const put = (kind, file) => { files[kind] = [...(files[kind] || []), file]; };
  if (mainChanged(removed, added)) {
    entries.filter((e) => e.file && !gone.has(paperId(e.kind, e))).forEach((e) => put(e.kind, e.file));
  }
  Object.entries(added).forEach(([kind, list]) => list.forEach((file) => put(kind, file)));
  return files;
}

/** Why these files cannot be read on their own, if they cannot. `saved`: the company's people are already on file. */
export function needsMain(files, saved) {
  if (!Object.keys(files).length || files.master || files.audit) return '';
  if (files.certificate || files.financials || files.shareholders) {
    return 'This document is read together with the MCA master data or the audit report, and neither is kept on this computer. Please add one of them with + as well.';
  }
  if (files.kyc && !saved) return 'No details are saved for this company yet, so a KYC card cannot be read on its own. Add the MCA master data or the audit report with + as well.';
  return '';
}
