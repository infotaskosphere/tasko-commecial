// LLP Compliance → Upload: the LLP's papers are read on the server and discarded. A person ticks what goes into the form.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2, Plus, Upload, X } from 'lucide-react';
import api, { upload } from '@/lib/api';
import { BALANCE, INCOME } from './LlpForms';

const READER = '/roc-sphere/reader';
const BLUE = 'var(--onx-shade-mid, #1d4ed8)';
const SLOTS = [
  { key: 'master', title: 'LLP master data', hint: 'MCA · PDF or Excel', accept: '.pdf,.xlsx,.xlsm' },
  { key: 'certificate', title: 'Incorporation certificate', hint: 'PDF', accept: '.pdf' },
  { key: 'deed', title: 'LLP agreement in force', hint: 'PDF or Word', accept: '.pdf,.docx' },
  { key: 'accounts', title: 'Balance sheet and P&L', hint: 'PDF, Word or Excel', accept: '.pdf,.doc,.docx,.xlsx,.xlsm' },
  { key: 'kyc', title: "Partners' KYC", hint: 'PAN and Aadhaar', accept: '.pdf,.jpg,.jpeg,.png', many: true },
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

  const read = async (names) => {
    const data = new FormData();
    Object.entries(files).forEach(([k, f]) => [].concat(f || []).forEach((one) => data.append(k, one)));
    data.append('names', JSON.stringify(names));
    const n = ++poll.current;
    setReading(true); setError(''); setResult(null); setProgress('Sending the files…');
    try {
      const send = async () => (await upload(`${READER}/companies/${companyId}/llp-jobs`, data, { timeout: 180000, _silent: true })).data.job_id;
      let jobId = await send();
      let missed = 0;
      let resent = 0;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (n !== poll.current) return;
        let now;
        try {
          if (!jobId) jobId = await send();
          ({ data: now } = await api.get(`${READER}/jobs/${jobId}`, { _silent: true }));
          missed = 0;
        } catch (e) {
          const code = e?.response?.status;
          if (code === 404 && jobId && resent < 2) { resent += 1; jobId = ''; continue; }      // the server restarted: send again
          if ((code >= 400 && code < 500) || (missed += 1) >= 20) throw e;
          continue;
        }
        if (n !== poll.current) return;
        if (now.status === 'failed') throw Object.assign(new Error(), { response: { data: { detail: now.error } } });
        if (now.status === 'done') { setResult(now.result); break; }
        setProgress(now.progress);
      }
    } catch (e) {
      if (n === poll.current) setError(errMsg(e, 'The documents could not be read just now. Check your connection and try again.'));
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

/** What could go into the form: each item with what is there now. */
function choices(result, form) {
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
  return out;
}

export default function LlpUpload({ reader, form, chosen, onApply, styles: s }) {
  const { files, setFiles, reading, progress, error, result, setResult, read } = reader;
  const [ticks, setTicks] = useState({});
  useEffect(() => { setTicks({}); }, [result]);
  const items = choices(result, form);
  const ticked = (it) => ticks[it.key] ?? !String(it.now || '').trim();       // a different value changes only when ticked

  return (
    <>
      <div className="grid grid-cols-2 gap-2">
        {SLOTS.map((slot) => {
          const list = [].concat(files[slot.key] || []);
          const name = list.map((f) => f.name).join(', ');
          return (
            <div key={slot.key} className={`flex flex-col border border-dashed p-2 min-w-0 ${list.length ? 'border-emerald-500' : s.line}`}>
              <p className={`text-[12px] font-semibold ${s.text}`}>{slot.title}</p>
              <p className={`text-[10.5px] mb-1.5 ${s.muted}`}>{slot.hint}</p>
              {list.length ? (
                <div className="mt-auto h-8 flex items-center gap-1.5 min-w-0">
                  <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                  <span className={`text-[11.5px] truncate ${s.text}`} title={name}>{list.length > 1 ? `${list.length} files` : name}</span>
                  {slot.many && (
                    <label className={`ml-auto shrink-0 inline-flex items-center gap-1 text-[11.5px] font-semibold cursor-pointer ${reading ? 'opacity-50 pointer-events-none' : ''}`} style={{ color: BLUE }}>
                      <Plus className="w-3.5 h-3.5" />Add more
                      <input type="file" className="hidden" multiple accept={slot.accept} aria-label={`Add more ${slot.title}`} disabled={reading}
                        onChange={(e) => {
                          const more = Array.from(e.target.files || []).filter((f) => !list.some((o) => o.name === f.name && o.size === f.size));
                          setFiles((f) => ({ ...f, [slot.key]: [...list, ...more] })); setResult(null); e.target.value = '';
                        }} />
                    </label>
                  )}
                  <button type="button" className={`${slot.many ? '' : 'ml-auto'} shrink-0`} disabled={reading} aria-label={`Remove ${slot.title}`}
                    onClick={() => { setFiles((f) => ({ ...f, [slot.key]: null })); setResult(null); }}><X className={`w-3.5 h-3.5 ${s.muted}`} /></button>
                </div>
              ) : (
                <label className={`mt-auto h-8 w-full inline-flex items-center justify-center gap-1.5 text-[12px] font-semibold text-white cursor-pointer ${chosen ? '' : 'opacity-50 pointer-events-none'}`} style={{ background: BLUE }}>
                  <Upload className="w-3.5 h-3.5" />{slot.many ? 'Choose files' : 'Choose file'}
                  <input type="file" className="hidden" multiple={!!slot.many} accept={slot.accept} aria-label={slot.title} disabled={!chosen}
                    onChange={(e) => { const picked = slot.many ? Array.from(e.target.files || []) : e.target.files?.[0] || null; setFiles((f) => ({ ...f, [slot.key]: picked })); setResult(null); e.target.value = ''; }} />
                </label>
              )}
            </div>
          );
        })}
      </div>
      {!chosen && <p className={`text-[11.5px] ${s.muted}`}>Choose an LLP above first.</p>}
      <button type="button" className={`${s.primary} w-full`} style={{ background: BLUE }} disabled={!chosen || reading || !count(files)}
        onClick={() => read(form.people.map((p) => p.name).filter(Boolean))}>
        {reading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}Read documents
      </button>
      {reading && <p role="status" className={`text-[11.5px] ${s.muted}`}>{progress || 'Reading…'} A long scan can take a few minutes.</p>}
      {error && <p role="alert" className="border border-red-300 bg-red-50 text-red-800 px-2.5 py-1.5 text-[12px]">{error}</p>}
      {result && (
        <div className={`border ${s.line}`}>
          <p className={`px-2.5 py-1.5 text-[12px] font-semibold border-b ${s.line} ${s.text}`}>{items.length ? 'Tick what should go into the form' : 'Nothing new was found: the form already has what could be read.'}</p>
          {items.map((it) => (
            <label key={it.key} className={`flex gap-2 px-2.5 py-1.5 border-b text-[12px] ${s.line} ${s.text}`}>
              <input type="checkbox" className="mt-0.5" checked={ticked(it)} onChange={(e) => setTicks((t) => ({ ...t, [it.key]: e.target.checked }))} />
              <span className="min-w-0 break-words">
                <b>{it.label}</b><br />{it.read.length > 160 && it.key !== 'accounts' ? `${it.read.slice(0, 160)}…` : it.read}
                {it.now ? <span className={`block text-[11px] ${s.muted}`}>Now: {it.now.length > 80 ? `${it.now.slice(0, 80)}…` : it.now}</span> : null}
              </span>
            </label>
          ))}
          {result.notes.map((n) => <p key={n} className="px-2.5 py-1 text-[11.5px] text-amber-700">{n}</p>)}
          {result.accounts_llp && form.name && !bare(result.accounts_llp).includes(bare(form.name).slice(0, 12)) && (
            <p className="px-2.5 py-1 text-[11.5px] font-semibold text-red-700">The accounts name “{result.accounts_llp}”, not the LLP chosen. Check the file.</p>
          )}
          {result.accounts_year && result.accounts_year !== form.fy_start + 1 ? (
            <p className="px-2.5 py-1 text-[11.5px] font-semibold text-red-700">The accounts are as on 31 March {result.accounts_year}, but FY {form.fy_start}-{String((form.fy_start + 1) % 100).padStart(2, '0')} is chosen.</p>
          ) : null}
          {items.length > 0 && (
            <div className="p-2">
              <button type="button" className={`${s.btn} w-full`} disabled={!items.some(ticked)}
                onClick={() => { const use = items.filter(ticked); onApply(use); setResult(null); }}>Fill these in</button>
            </div>
          )}
        </div>
      )}
      <p className={`text-[11px] ${s.muted}`}>The files are read, then discarded.</p>
    </>
  );
}
