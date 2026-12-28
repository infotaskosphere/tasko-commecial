// Trademark Document → "Fill from documents": KYC, GST and other certificates, any other paper, or files from the
// client's Documents Depot folder. The server reads them (nothing is stored) and the details are put into the form,
// where each one can be unticked.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FolderOpen, Loader2, Plus, Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import api, { upload } from '@/lib/api';

const BASE = '/trademark-sphere/documents/papers';
const BLUE = 'var(--onx-shade-mid, #1d4ed8)';
const ACCEPT = '.pdf,.jpg,.jpeg,.png';
const MAX_FILES = 12;
const MAX_FILE = 15 * 1024 * 1024;
const SLOTS = [
  ['kyc', 'KYC of the person signing', 'PAN and Aadhaar · photo or PDF'],
  ['gst', 'GST certificate', 'PDF or photo'],
  ['certificate', 'Other certificate', 'Udyam, Startup India, incorporation'],
  ['other', 'Other documents', 'ITR, bills, letterhead, anything'],
];
const TYPE_LABELS = { company: 'Company', llp: 'LLP', firm: 'Partnership firm', proprietor: 'Individual / Proprietor' };

// Kept outside the component, so moving to another section and back loses nothing.
const KEPT = { files: {}, picked: [], pickedFor: '', jobId: '', result: null, ticks: {}, choice: {}, before: {} };

const errText = (e, fallback) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : fallback);
const shown = (key, value) => (key === 'applicant_type' ? TYPE_LABELS[value] || value : value);
const day = (iso) => iso.split('-').reverse().join('-');
const total = (files, picked) => Object.values(files).reduce((n, f) => n + f.length, 0) + picked.length;

/** Files already in Documents Depot for one client. */
function FolderPicker({ look, client, picked, room, onAdd, onClose, ClientSearch, onClient }) {
  const [q, setQ] = useState('');
  const [data, setData] = useState(null);
  const [ticked, setTicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const line = look.dark ? 'border-slate-700' : 'border-slate-200';

  useEffect(() => { setTicked([]); }, [client?.id]);
  useEffect(() => {
    if (!client?.id) { setData(null); return undefined; }
    let live = true;
    setBusy(true);
    const id = setTimeout(async () => {
      try {
        const res = await api.get(`${BASE}/client-files`, { params: { client_id: client.id, q: q.trim() }, _silent: true, timeout: 60000 });
        if (live) setData(res.data);
      } catch (e) {
        if (live) setData({ files: [], total: 0, note: errText(e, 'The folder could not be opened just now.') });
      } finally { if (live) setBusy(false); }
    }, 250);
    return () => { live = false; clearTimeout(id); };
  }, [client?.id, q]);

  const have = new Set(picked.map((p) => p.id));
  const toggle = (f) => setTicked((t) => (t.some((x) => x.id === f.id) ? t.filter((x) => x.id !== f.id) : [...t, f]));

  return (
    <div className={`border ${line}`}>
      <div className={`px-3 py-1.5 border-b flex items-center gap-2 ${line}`}>
        <p className={`text-[12px] font-bold min-w-0 ${look.text}`}>Client’s folder{client?.name ? ` · ${client.name}` : ''}</p>
        <button type="button" onClick={onClose} aria-label="Close the folder" className={`ml-auto p-1 ${look.muted}`}><X className="w-4 h-4" /></button>
      </div>
      <div className="p-2.5 grid gap-2">
        <div className="grid gap-2 md:grid-cols-2">
          <ClientSearch look={look} onPick={onClient} placeholder={client?.id ? 'Change client' : 'Search your clients'} />
          {client?.id && <input className={look.input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search file or folder name" aria-label="Search the client's files" />}
        </div>
        {!client?.id && <p className={`text-[12px] ${look.muted}`}>Choose the client first.</p>}
        {client?.id && busy && <p className={`text-[12px] inline-flex items-center gap-1.5 ${look.muted}`}><Loader2 className="w-3.5 h-3.5 animate-spin" />Looking in the folder…</p>}
        {client?.id && data?.note && <p className="text-[12px] text-amber-700">{data.note}</p>}
        {client?.id && data && !busy && !data.note && data.files.length === 0 && <p className={`text-[12px] ${look.muted}`}>No PDF or photo found.</p>}
        {client?.id && data?.files?.length > 0 && (
          <>
            <div className={`max-h-56 overflow-auto border ${line}`}>
              {data.files.map((f) => {
                const added = have.has(f.id);
                return (
                  <label key={f.id} className={`flex items-start gap-2 px-2.5 py-1 border-b text-[12.5px] min-w-0 ${look.dark ? 'border-slate-800' : 'border-slate-100'} ${look.text}`}>
                    <input type="checkbox" className="mt-0.5" disabled={added || f.too_big} checked={added || ticked.some((x) => x.id === f.id)} onChange={() => toggle(f)} />
                    <span className="min-w-0 break-words">
                      {f.name}
                      <span className={`block text-[11px] ${look.muted}`}>{[f.folder, f.too_big ? 'larger than 15 MB' : '', added ? 'already added' : ''].filter(Boolean).join(' · ')}</span>
                    </span>
                  </label>
                );
              })}
            </div>
            {data.total > data.files.length && <p className={`text-[11px] ${look.muted}`}>Showing the newest {data.files.length} of {data.total}. Search to find others.</p>}
            <div className="flex justify-end">
              <button type="button" className={look.primary} style={{ background: BLUE }} disabled={!ticked.length || ticked.length > room} onClick={() => onAdd(ticked)}>
                {ticked.length > room ? `At most ${MAX_FILES} files in one reading` : `Add ${ticked.length || ''} ${ticked.length === 1 ? 'file' : 'files'}`}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export default function UploadCard({ look, form, onFill, client, onClient, ClientSearch }) {
  const [files, setFiles] = useState(KEPT.files);
  const [picked, setPicked] = useState(KEPT.picked);
  const [jobId, setJobId] = useState(KEPT.jobId);
  const [result, setResult] = useState(KEPT.result);
  const [ticks, setTicks] = useState(KEPT.ticks);
  const [choice, setChoice] = useState(KEPT.choice);
  const [progress, setProgress] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [folderOpen, setFolderOpen] = useState(false);
  const before = useRef(KEPT.before);
  const formRef = useRef(form);
  formRef.current = form;
  const reading = sending || !!jobId;
  const count = total(files, picked);

  useEffect(() => { Object.assign(KEPT, { files, picked, jobId, result, ticks, choice }); }, [files, picked, jobId, result, ticks, choice]);

  // files picked from one client's folder do not carry over to another client
  useEffect(() => {
    if (client?.id && KEPT.pickedFor && KEPT.pickedFor !== client.id) { setPicked([]); KEPT.pickedFor = ''; }
  }, [client?.id]);

  const addFiles = (slot, list) => {
    const fresh = Array.from(list || []);
    const big = fresh.find((f) => f.size > MAX_FILE);
    if (big) toast.error(`${big.name} is larger than 15 MB.`);
    const wrong = fresh.find((f) => !/\.(pdf|jpe?g|png)$/i.test(f.name));
    if (wrong) toast.error(`${wrong.name}: use PDF, JPG or PNG.`);
    const had = files[slot] || [];
    const good = fresh.filter((f) => f !== wrong && f.size <= MAX_FILE && !had.some((x) => x.name === f.name && x.size === f.size));
    if (count + good.length > MAX_FILES) { toast.error(`Read at most ${MAX_FILES} files at a time.`); return; }
    setFiles({ ...files, [slot]: [...had, ...good] });
    setError('');
  };
  const dropFile = (slot, i) => setFiles({ ...files, [slot]: files[slot].filter((_, k) => k !== i) });

  // the details go into the form; what was there is remembered, so that unticking puts it back
  const apply = useCallback((found) => {
    const patch = {};
    const kept = {};
    found.fields.forEach((f) => {
      const now = formRef.current[f.key] ?? '';
      const old = before.current[f.key];
      kept[f.key] = old && old.put === now ? { was: old.was, put: f.value } : { was: now, put: f.value };
      patch[f.key] = f.value;
    });
    before.current = kept;
    KEPT.before = kept;
    setResult(found);
    setTicks(Object.fromEntries(found.fields.map((f) => [f.key, true])));
    setChoice(Object.fromEntries(found.fields.map((f) => [f.key, f.value])));
    onFill(patch);
  }, [onFill]);

  // wait for the reading
  useEffect(() => {
    if (!jobId) return undefined;
    let live = true;
    let timer = 0;
    let missed = 0;
    const ask = async () => {
      try {
        const { data } = await api.get(`${BASE}/read/${jobId}`, { _silent: true });
        if (!live) return;
        missed = 0;
        if (data.status === 'done') { setJobId(''); setProgress(''); apply(data.result); return; }
        if (data.status === 'failed') { setJobId(''); setProgress(''); setError(data.error); return; }
        setProgress(data.progress || 'Reading…');
      } catch (e) {
        if (!live) return;
        missed += 1;
        if (e?.response?.status === 404 || missed > 5) { setJobId(''); setProgress(''); setError(errText(e, 'The connection was lost. Press Read documents again.')); return; }
      }
      timer = setTimeout(ask, 2000);
    };
    ask();
    return () => { live = false; clearTimeout(timer); };
  }, [jobId, apply]);

  const read = async () => {
    const data = new FormData();
    Object.values(files).forEach((list) => list.forEach((f) => data.append('files', f)));
    data.append('picked', JSON.stringify(picked.map((p) => p.id)));
    data.append('client_id', picked.length ? KEPT.pickedFor : '');
    setSending(true); setError(''); setResult(null); setProgress('Sending the files…');
    try {
      const res = await upload(`${BASE}/read`, data, { timeout: 180000, _silent: true });
      setJobId(res.data.job_id);
    } catch (e) {
      setProgress('');
      setError(errText(e, 'The files could not be sent. Check your connection and try again.'));
    } finally { setSending(false); }
  };

  const tick = (key, on) => {
    setTicks({ ...ticks, [key]: on });
    onFill({ [key]: on ? choice[key] : before.current[key]?.was ?? '' });
  };
  const choose = (key, value) => {
    setChoice({ ...choice, [key]: value });
    setTicks({ ...ticks, [key]: true });
    if (before.current[key]) before.current[key].put = value;
    onFill({ [key]: value });
  };

  const line = look.dark ? 'border-slate-700' : 'border-slate-300';
  const soft = look.dark ? 'border-slate-700' : 'border-slate-200';
  const conflicts = result?.fields.filter((f) => f.choices.length > 1) || [];
  const unread = result?.files.filter((f) => f.note) || [];
  const fromOf = (f) => (f.choices.find((c) => c.value === choice[f.key]) || f).from.join(', ');

  const box = (title, hint, has, children) => (
    <div key={title} className={`flex flex-col border border-dashed p-2.5 min-w-0 ${has ? 'border-emerald-500' : line}`}>
      <p className={`text-[12.5px] font-semibold ${look.text}`}>{title}</p>
      <p className={`text-[11px] mb-2 ${look.muted}`}>{hint}</p>
      <div className="mt-auto space-y-1.5">{children}</div>
    </div>
  );
  const chip = (key, name, onRemove) => (
    <div key={key} className={`flex items-center gap-1.5 text-[11.5px] min-w-0 ${look.text}`}>
      <span className="truncate" title={name}>{name}</span>
      <button type="button" aria-label={`Remove ${name}`} disabled={reading} onClick={onRemove} className={`ml-auto shrink-0 ${look.muted}`}><X className="w-3.5 h-3.5" /></button>
    </div>
  );
  const button = 'h-8 w-full inline-flex items-center justify-center gap-1.5 text-[12px] font-semibold cursor-pointer';
  const look_ = (has) => (has ? { style: { borderColor: BLUE, color: BLUE }, className: `${button} border` } : { style: { background: BLUE }, className: `${button} text-white` });

  return (
    <section className={`border ${look.card}`}>
      <div className={`px-3 py-2 border-b ${soft}`}>
        <h3 className={`text-[13px] font-bold ${look.text}`}>Fill from documents</h3>
        <p className={`text-[11.5px] ${look.muted}`}>Upload the papers and the details below are filled in for you. Read on OneNexa’s server and not kept. Card numbers are not stored.</p>
      </div>
      <div className="p-3 grid gap-3">
        <div className="grid gap-2 sm:grid-cols-3 xl:grid-cols-5">
          {SLOTS.map(([slot, title, hint]) => {
            const list = files[slot] || [];
            return box(title, hint, list.length > 0, (
              <>
                {list.map((f, i) => chip(`${f.name}-${f.size}`, f.name, () => dropFile(slot, i)))}
                <label {...look_(list.length > 0)}>
                  {list.length ? <><Plus className="w-3.5 h-3.5" />Add more</> : <><Upload className="w-3.5 h-3.5" />Choose files</>}
                  <input type="file" multiple accept={ACCEPT} className="sr-only" disabled={reading} aria-label={`Choose files: ${title}`}
                    onChange={(e) => { addFiles(slot, e.target.files); e.target.value = ''; }} />
                </label>
              </>
            ));
          })}
          {box('Client’s folder', 'Files already in Documents Depot', picked.length > 0, (
            <>
              {picked.map((p) => chip(p.id, p.name, () => setPicked(picked.filter((x) => x.id !== p.id))))}
              <button type="button" disabled={reading} onClick={() => setFolderOpen((v) => !v)} {...look_(picked.length > 0)}>
                <FolderOpen className="w-3.5 h-3.5" />{picked.length ? 'Pick more' : 'Pick files'}
              </button>
            </>
          ))}
        </div>

        {folderOpen && (
          <FolderPicker look={look} client={client} picked={picked} room={MAX_FILES - count} ClientSearch={ClientSearch} onClient={onClient}
            onClose={() => setFolderOpen(false)}
            onAdd={(more) => { KEPT.pickedFor = client.id; setPicked([...picked, ...more.map((f) => ({ id: f.id, name: f.name }))]); setFolderOpen(false); setError(''); }} />
        )}

        {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
        <div className="flex flex-wrap items-center justify-end gap-2">
          {reading && <span role="status" className={`inline-flex items-center gap-1.5 text-[12px] ${look.muted}`}><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'}</span>}
          <button type="button" className={look.primary} style={{ background: BLUE }} disabled={!count || reading} onClick={read}>{result ? 'Read again' : 'Read documents'}</button>
        </div>

        {result && (
          <div className={`border ${soft}`}>
            <div className={`px-3 py-1.5 text-[12px] font-bold border-b flex items-center gap-1.5 ${look.dark ? 'border-slate-700' : 'border-slate-200 bg-slate-50'} ${look.text}`}>
              {result.fields.length
                ? <><CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />{result.fields.length} {result.fields.length === 1 ? 'detail' : 'details'} filled in below. Untick any you do not want.</>
                : <><AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />No details could be read from these files. A sharper photo or the original PDF usually works.</>}
            </div>
            <div className="grid lg:grid-cols-2">
              {result.fields.map((f) => (
                <label key={f.key} className={`flex items-start gap-2 px-3 py-1.5 border-b text-[12.5px] min-w-0 ${look.dark ? 'border-slate-800' : 'border-slate-100'} ${look.text}`}>
                  <input type="checkbox" checked={!!ticks[f.key]} onChange={(e) => tick(f.key, e.target.checked)} className="mt-0.5" />
                  <span className="min-w-0 break-words">
                    <span className={`block text-[11px] ${look.muted}`}>{f.label} · from {fromOf(f)}</span>
                    <span className="font-semibold">{shown(f.key, choice[f.key])}</span>
                  </span>
                </label>
              ))}
            </div>
            {conflicts.map((f) => (
              <div key={f.key} role="group" aria-label={`Choose: ${f.label}`} className="px-3 py-2 bg-amber-50 text-amber-900 text-[12.5px] border-b border-amber-200">
                <p className="font-semibold flex items-center gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0" />Please choose: the documents differ on “{f.label.toLowerCase()}”</p>
                {f.choices.map((c) => (
                  <label key={c.value} className="flex items-start gap-2 mt-1 min-w-0">
                    <input type="radio" className="mt-0.5" name={`tm-${f.key}`} checked={choice[f.key] === c.value} onChange={() => choose(f.key, c.value)} />
                    <span className="min-w-0 break-words">{shown(f.key, c.value)} ({c.from.join(', ')})</span>
                  </label>
                ))}
              </div>
            ))}
            {unread.map((f) => <p key={`${f.file}-${f.note}`} className={`px-3 py-1.5 text-[12px] border-b break-words ${soft} text-amber-700`}>{f.file}: {f.note}</p>)}
            <p className={`px-3 py-2 text-[12px] ${look.muted}`}>
              Date of first use is not filled from documents, because it goes into the affidavit.
              {result.oldest ? ` The oldest paper seen is the ${result.oldest.document} (${day(result.oldest.date)}); please enter the date yourself.` : ' Please enter the date yourself.'}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
