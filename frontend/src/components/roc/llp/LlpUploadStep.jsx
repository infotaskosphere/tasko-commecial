// LLP Compliance → 1. Upload: the LLP's papers are read on the server and discarded. What was read is offered on step 2,
// where a person ticks what goes into the form.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, Loader2, Plus, Upload, X } from 'lucide-react';
import api, { upload } from '@/lib/api';
import { WAIT_FOR_SERVER, awayText, sendWhenBack, serverIsAway } from '@/lib/serverWait';
import { BALANCE, BOXES, INCOME } from './LlpForms';
import { rectified } from '../pvt/rectify';
import { NAVY, styles } from '../pvt/ui';

const READER = '/roc-sphere/reader';
const BLUE = 'var(--onx-shade-mid, #1d4ed8)';
export const SLOTS = [
  { key: 'master', title: 'LLP master data', tag: 'Needed', hint: 'MCA · PDF or Excel', accept: '.pdf,.xlsx,.xlsm' },
  { key: 'certificate', title: 'Incorporation certificate', tag: 'Recommended', hint: 'PDF', accept: '.pdf' },
  { key: 'deed', title: 'LLP agreement in force', tag: 'For the partners’ shares', hint: 'PDF or Word', accept: '.pdf,.docx' },
  { key: 'accounts', title: 'Balance sheet and P&L', tag: 'For Form 8', hint: 'PDF, Word or Excel', accept: '.pdf,.doc,.docx,.xlsx,.xlsm' },
  { key: 'kyc', title: 'Partners’ KYC', tag: 'For addresses', hint: 'PAN and Aadhaar of each', accept: '.pdf,.jpg,.jpeg,.png', many: true },
  { key: 'other', title: 'Other documents', tag: 'Optional', hint: 'Resolutions, old forms, KYC · PDF, Word or photo', accept: '.pdf,.docx,.jpg,.jpeg,.png', many: true },
];
const PICKED = [
  ['LLP', 'Name, LLPIN, registered office, email, incorporation date', 'Master data, certificate'],
  ['Partners', 'Names, DPIN, contribution and profit share, parent or spouse name and home address', 'Master data, agreement, KYC'],
  ['Figures', 'Balance sheet and income and expenditure, this year and last', 'Accounts'],
  ['Boxes of the forms', 'Police station, business classification, activity code, contribution received, last year’s figures', 'Last year’s Form 8 and Form 11'],
];
const bare = (v) => String(v || '').toLowerCase().replace(/[^a-z0-9]/g, '');
const count = (files) => Object.values(files).reduce((n, f) => n + [].concat(f || []).length, 0);

/** The reading itself. Kept by the tab, so moving between its steps does not stop it; chosen files stay when the LLP changes. */
export function useLlpRead(companyId, saved, errMsg) {
  const [files, setFiles] = useState(saved || {});
  const [reading, setReading] = useState(false);
  const [progress, setProgress] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const poll = useRef(0);
  const reset = useCallback(() => { poll.current += 1; setReading(false); setResult(null); setError(''); }, []);
  useEffect(() => { reset(); }, [companyId, reset]);       // a reading belongs to the LLP it was made for
  useEffect(() => () => { poll.current += 1; }, []);

  // `sending`: other files than those on the cards, from "Rectification of documents"
  const read = async (names, fyStart, sending) => {
    if (sending) setFiles(sending);
    const data = new FormData();
    Object.entries(sending || files).forEach(([k, f]) => [].concat(f || []).forEach((one) => data.append(k, one)));
    data.append('names', JSON.stringify(names));
    data.append('fy_start', fyStart);
    const n = ++poll.current;
    setReading(true); setError(''); setResult(null); setProgress('Sending the files…');
    try {
      const send = async () => (await upload(`${READER}/companies/${companyId}/llp-jobs`, data, { timeout: 180000, _silent: true })).data.job_id;
      let jobId = await sendWhenBack(send, { onWait: setProgress, live: () => n === poll.current });
      let lastAnswer = Date.now();
      let resent = 0;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (n !== poll.current) return;
        let now;
        try {
          if (!jobId) jobId = await send();
          ({ data: now } = await api.get(`${READER}/jobs/${jobId}`, { _silent: true }));
          lastAnswer = Date.now();
        } catch (e) {
          const code = e?.response?.status;
          if (code === 404 && jobId && resent < 2) { resent += 1; jobId = ''; continue; }      // the server restarted: send again
          if ((code >= 400 && code < 500) || Date.now() - lastAnswer > WAIT_FOR_SERVER) throw e;
          if (n !== poll.current) return;
          if (serverIsAway(e)) setProgress(awayText());
          continue;
        }
        if (n !== poll.current) return;
        if (now.status === 'failed') throw Object.assign(new Error(), { response: { data: { detail: now.error } } });
        if (now.status === 'done') { setResult(now.result); break; }
        setProgress(now.progress);
      }
    } catch (e) {
      if (n === poll.current) setError(errMsg(e, serverIsAway(e)
        ? 'OneNexa’s server is not answering. Your files are still here: try again in a few minutes.'
        : 'The documents could not be read just now. Please try again.'));
    }
    if (n === poll.current) setReading(false);
  };
  return { files, setFiles, reading, progress, error, result, setResult, read };
}

// adds what was read to the partners already there: nothing typed is replaced, and nobody is removed
function mergePartners(people, found) {
  const out = people.map((p) => ({ ...p }));
  found.forEach((f) => {
    let mine = out.find((p) => (p.din && f.din && p.din === f.din) || (bare(p.name) && bare(p.name) === bare(f.name)));
    if (!mine) { mine = { name: f.name, din: '', appointed: '', contribution: '' }; out.push(mine); }
    ['din', 'contribution', 'share', 'relative', 'address'].forEach((k) => { if (f[k] && !String(mine[k] || '').trim()) mine[k] = f[k]; });
    if (f.designated === false) mine.designated = false;
  });
  return out;
}

const LINES = Object.fromEntries([...BALANCE, ...INCOME].flatMap(([, rows]) => rows).map(([k, label]) => [k, label.replace(/ \(blank.*\)$/, '')]));

// last year's form fills what is blank; it adds partners only where none are listed yet, so nobody who left comes back
function fillPartners(people, found) {
  if (!people.some((p) => String(p.name || '').trim())) return mergePartners([], found);
  const out = people.map((p) => ({ ...p }));
  found.forEach((f) => {
    const mine = out.find((p) => (p.din && f.din && p.din === f.din) || (bare(p.name) && bare(p.name) === bare(f.name)));
    if (mine) ['din', 'appointed', 'contribution'].forEach((k) => { if (f[k] && !String(mine[k] || '').trim()) mine[k] = f[k]; });
  });
  return out;
}

const BOX_LABELS = Object.fromEntries(BOXES.flatMap(([, rows]) => rows));

/** The cells of Form 8's figures that last year's forms can fill: only those still blank. */
const blanks = (accounts, typed = {}) => Object.entries(accounts || {}).flatMap(([k, row]) => row.map((v, y) => ({ k, y, v }))
  .filter((c) => c.v !== '' && !String(typed[c.k]?.[c.y] ?? '').trim()));

const fillBlanks = (accounts, found) => blanks(found, accounts).reduce((out, c) => {
  const row = [...(out[c.k] || ['', ''])];
  row[c.y] = c.v;
  return { ...out, [c.k]: row };
}, { ...(accounts || {}) });

/** What the papers say, shaped like the form, so a second reading is compared with the first (pvt/rectify.js). */
export function said(result) {
  const found = result.found || {};
  return {
    name: found.name || '', cin: found.cin || '', office: found.office || '', email: found.email || '',
    details: { date_of_incorporation: found.date_of_incorporation || '' }, accounts: result.accounts || {},
    deed_original: result.original_date || '', deed_business: result.business || '',
    people: mergePartners([], result.partners || []), aoc: { ...result.filed?.boxes },       // the same rows as go into the form
  };
}

/** A second reading for the same LLP and year: only what the papers now say differently is changed. */
export function secondReading(form, result, full) {
  const cur = { ...form, deed_original: form.deed?.original_date || '', deed_business: form.deed?.business || '' };
  const { form: merged, changed } = rectified(cur, form.read_base, said(result), full);
  const { deed_original: original, deed_business: business, ...next } = merged;
  next.deed = { ...form.deed, original_date: original, business };
  // last year's forms fill what is blank, as on a first reading
  if (result.filed?.partners?.length) next.people = fillPartners(next.people, result.filed.partners);
  if (result.filed?.accounts) next.accounts = fillBlanks(next.accounts, result.filed.accounts);
  return { form: next, changed: changed.map((c) => ({ ...c, what: c.what.replace(/^Director /, 'Partner ') })) };
}

/** What could go into the form: each item with what is there now. */
export function choices(result, form) {
  if (!result) return [];
  const out = [];
  const add = (key, label, now, read, apply) => { if (read && bare(read) !== bare(now)) out.push({ key, label, now, read, apply }); };
  [['name', 'LLP name'], ['cin', 'LLPIN'], ['office', 'Registered office'], ['email', 'Email']]
    .forEach(([k, label]) => add(k, label, form[k], result.found[k], (f) => ({ ...f, [k]: result.found[k] })));
  add('place', 'Place of signing', form.place, result.place, (f) => ({ ...f, place: result.place }));
  const born = result.found.date_of_incorporation;
  add('born', 'Date of incorporation', form.details?.date_of_incorporation, born, (f) => ({ ...f, details: { ...f.details, date_of_incorporation: born } }));
  const read = Object.entries(result.accounts || {});
  const typed = form.accounts || {};
  if (read.some(([k, row]) => row.some((v, y) => v !== (typed[k]?.[y] || '') && v !== ''))) {
    out.push({ key: 'accounts', label: 'Figures for Form 8, from the accounts', now: Object.values(typed).some((r) => r.some(Boolean)) ? 'figures already typed' : '',
      read: read.map(([k, row]) => `${LINES[k] || k} ${row.filter((v) => v !== '').join(' / ')}`).join('; '),
      apply: (f) => ({ ...f, accounts: { ...f.accounts, ...result.accounts } }) });
  }
  add('original', 'Original agreement date', form.deed?.original_date, result.original_date, (f) => ({ ...f, deed: { ...f.deed, original_date: result.original_date } }));
  add('business', 'Business of the LLP', form.deed?.business, result.business, (f) => ({ ...f, deed: { ...f.deed, business: result.business } }));
  if (result.partners.length && JSON.stringify(mergePartners(form.people, result.partners)) !== JSON.stringify(form.people)) {
    out.push({ key: 'partners', label: 'Partners and their details', now: '', read: result.partners.map((p) => p.name).join(', '),
      apply: (f) => ({ ...f, people: mergePartners(f.people, result.partners) }) });
  }
  const filed = result.filed;
  if (filed) {
    Object.entries(filed.boxes || {}).forEach(([k, v]) => {
      if (!String(form.aoc?.[k] || '').trim()) add(`box:${k}`, `${BOX_LABELS[k] || k} (last year’s form)`, '', v, (f) => ({ ...f, aoc: { ...f.aoc, [k]: v } }));
    });
    const cells = blanks(filed.accounts, form.accounts);
    if (cells.length) {
      const said = cells.filter((c) => Number(c.v)).map((c) => `${LINES[c.k] || c.k} ${c.v} (${c.y ? 'last' : 'this'} year)`);
      out.push({ key: 'filed_figures', label: 'Figures from the filed Form 8', now: '', read: said.join('; ') || 'All nil',
        apply: (f) => ({ ...f, accounts: fillBlanks(f.accounts, filed.accounts) }) });
    }
    if (filed.partners?.length && JSON.stringify(fillPartners(form.people, filed.partners)) !== JSON.stringify(form.people)) {
      out.push({ key: 'filed_partners', label: 'Partners, from last year’s Form 11', now: '', read: filed.partners.map((p) => p.name).join(', '),
        apply: (f) => ({ ...f, people: fillPartners(f.people, filed.partners) }) });
    }
  }
  return out;
}

const listed = (f) => [].concat(f || []);

export default function LlpUploadStep({ reader, chosen, onRead, onByHand, isDark }) {
  const st = styles(isDark);
  const { files, setFiles, reading, progress, error, setResult } = reader;
  const put = (key, more) => { setFiles((f) => ({ ...f, [key]: more.length ? more : null })); setResult(null); };
  const add = (slot, picked) => {
    const had = listed(files[slot.key]);
    put(slot.key, slot.many ? [...had, ...picked.filter((f) => !had.some((o) => o.name === f.name && o.size === f.size))] : picked.slice(0, 1));
  };
  return (
    <div className={`border ${st.card} p-3 space-y-3`}>
      <div className="grid gap-2 sm:grid-cols-3 2xl:grid-cols-6">
        {SLOTS.map((slot) => {
          const list = listed(files[slot.key]);
          const off = !chosen || reading;
          const picker = (label, Icon, look) => (
            <label className={`h-8 w-full shrink-0 inline-flex items-center justify-center gap-1.5 text-[12px] font-semibold cursor-pointer ${look} ${off ? 'opacity-50 pointer-events-none' : ''}`}
              style={look.includes('text-white') ? { background: BLUE } : { borderColor: BLUE, color: BLUE }}>
              <Icon className="w-3.5 h-3.5" />{label}
              <input type="file" className="hidden" multiple={!!slot.many} accept={slot.accept} aria-label={slot.title} disabled={off}
                onChange={(e) => { add(slot, Array.from(e.target.files || [])); e.target.value = ''; }} />
            </label>
          );
          return (
            <div key={slot.key} className={`flex flex-col border border-dashed p-2.5 min-w-0 ${list.length ? 'border-emerald-500' : st.line}`}>
              <p className={`text-[12.5px] font-semibold ${st.text}`}>{slot.title}</p>
              <p className={`text-[11px] mb-2 ${st.muted}`}>{slot.tag} · {slot.hint}</p>
              <div className="mt-auto space-y-1.5">
                {list.length > 0 && (
                  <ul className="max-h-[66px] overflow-auto space-y-0.5">
                    {list.map((f, i) => (
                      <li key={`${f.name}-${f.size}`} className="flex items-center gap-1.5 min-w-0">
                        <span className={`min-w-0 text-[11.5px] [overflow-wrap:anywhere] ${st.text}`} title={f.name}>{f.name}</span>
                        <button type="button" className="ml-auto shrink-0" disabled={reading} onClick={() => put(slot.key, list.filter((_, k) => k !== i))} aria-label={`Remove ${f.name}`}><X className={`w-3.5 h-3.5 ${st.muted}`} /></button>
                      </li>
                    ))}
                  </ul>
                )}
                {list.length ? picker(slot.many ? 'Add more' : 'Change file', Plus, 'border') : picker(slot.many ? 'Choose files' : 'Choose file', Upload, 'text-white')}
              </div>
            </div>
          );
        })}
      </div>

      <table className={`w-full text-[12px] border ${st.line}`}>
        <thead className={st.soft}>
          <tr className={st.muted}>{['What gets picked up', 'Details', 'From'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr>
        </thead>
        <tbody>
          {PICKED.map(([a, b, c]) => (
            <tr key={a} className={`border-t ${st.line} ${st.text}`}><td className="px-2.5 py-1.5 font-semibold">{a}</td><td className="px-2.5 py-1.5">{b}</td><td className={`px-2.5 py-1.5 ${st.muted}`}>{c}</td></tr>
          ))}
        </tbody>
      </table>

      {!chosen && <p className={`text-[11.5px] ${st.muted}`}>Choose an LLP on the left first.</p>}
      {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <p className={`text-[11.5px] ${st.muted}`}>The server reads the files, then discards them. Copies of the LLP’s papers stay on this computer, for Rectification of documents.</p>
        <div className="flex flex-wrap items-center gap-2">
          {reading && <span className={`inline-flex items-center gap-1.5 text-[12px] ${st.muted}`} role="status"><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'} A long scan can take a few minutes.</span>}
          <button type="button" className={st.btn} disabled={!chosen || reading} onClick={onByHand}>Fill by hand instead</button>
          <button type="button" className={st.primary} style={{ background: NAVY }} disabled={!chosen || reading || !count(files)} onClick={onRead}>Read documents<ArrowRight className="w-3.5 h-3.5" /></button>
        </div>
      </div>
    </div>
  );
}
