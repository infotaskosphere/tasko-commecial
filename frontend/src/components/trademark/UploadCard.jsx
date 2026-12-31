// Trademark Document, step 1 "Upload documents": KYC, GST and other certificates, any other paper, or files from the
// client's Documents Depot folder. The server reads them (nothing is stored), the details go into the form, and
// step 2 says which document each one came from.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, ArrowRight, CheckCircle2, FolderOpen, Loader2, Plus, Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import api, { upload } from '@/lib/api';
import { WAIT_FOR_SERVER, awayText, sendWhenBack, serverIsAway } from '@/lib/serverWait';
import { TYPE_LABELS } from './applicants';
import { update } from './drafts';

const BASE = '/trademark-sphere/documents/papers';
const BLUE = 'var(--onx-shade-mid, #1d4ed8)';
const NAVY = 'var(--onx-shade, #0D3B66)';
const ACCEPT = '.pdf,.jpg,.jpeg,.png';
const MAX_FILES = 12;
const MAX_FILE = 15 * 1024 * 1024;
const SLOTS = [
  ['kyc', 'KYC of the person signing', 'Needed · PAN and Aadhaar'],
  ['gst', 'GST certificate', 'Recommended · PDF or photo'],
  ['certificate', 'Other certificate', 'Optional · Udyam, Startup India'],
  ['other', 'Other documents', 'Optional · ITR, TM-1, anything'],
];
const PICKED_UP = [
  ['Applicant', 'Applicant type, name or trade name, registered office or place of business', 'GST, incorporation, Udyam, Startup India'],
  ['Person signing', 'Name and residential address. Card numbers are not kept', 'PAN, Aadhaar, ITR'],
  ['Business', 'Nature of business and place', 'Udyam, Startup India, GST'],
  ['Trademark', 'Mark, class and date of first use', 'TM-1 or TM-A already filed'],
];

const errText = (e, fallback) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : fallback);
const shown = (key, value) => (key === 'applicant_type' ? TYPE_LABELS[value] || value : value);
const day = (iso) => iso.split('-').reverse().join('-');
const total = (files, picked) => Object.values(files).reduce((n, f) => n + f.length, 0) + picked.length;
export const hasPapers = (draft) => !!draft.result || !!draft.jobId || draft.sending || total(draft.files, draft.picked) > 0;

/** Files already in Documents Depot for one client. */
function FolderPicker({ look, client, picked, room, onAdd, onClose }) {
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
        {client?.id && <input className={look.input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search file or folder name" aria-label="Search the client's files" />}
        {!client?.id && <p className={`text-[12px] ${look.muted}`}>Choose the client in the list on the left first.</p>}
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

/** The class rows an earlier application gives: one row for each class, with the date of first use. */
const classRows = (fields) => {
  const value = (key) => fields.find((f) => f.key === key)?.value || '';
  return value('class_no').split(',').map((n) => n.trim()).filter(Boolean)
    .map((n) => ({ class: n, use: 'used', since: value('used_since') }));
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Sends the files, waits for the reading, and puts what was found into the draft's form. */
export function useReading(draft) {
  const { uid, jobId } = draft;
  const again = useRef(null);           // sends the same files once more
  const resent = useRef(0);

  // the details go into the form; what was there is remembered, so that "Put back" returns it
  const apply = useCallback((found) => update(uid, (d) => {
    const patch = {};
    const kept = {};
    const put = (key, value) => {
      const now = d.form[key] ?? '';
      const old = d.before[key];
      kept[key] = old && same(old.put, now) ? { was: old.was, put: value } : { was: now, put: value };
      patch[key] = value;
    };
    found.fields.filter((f) => f.key !== 'class_no' && f.key !== 'used_since').forEach((f) => put(f.key, f.value));
    // classes typed by hand stay as they are
    const rows = classRows(found.fields);
    if (rows.length && (!d.form.classes.some((c) => c.class) || same(d.before.classes?.put, d.form.classes))) put('classes', rows);
    return {
      jobId: '', progress: '', result: found, before: kept, form: { ...d.form, ...patch },
      choice: Object.fromEntries(found.fields.map((f) => [f.key, f.value])),
      step: d.step === 1 && found.fields.length ? 2 : d.step,
    };
  }), [uid]);

  // wait for the reading
  useEffect(() => {
    if (!jobId) return undefined;
    let live = true;
    let timer = 0;
    let lastAnswer = Date.now();
    const ask = async () => {
      try {
        const { data } = await api.get(`${BASE}/read/${jobId}`, { _silent: true });
        if (!live) return;
        lastAnswer = Date.now();
        if (data.status === 'done') { apply(data.result); return; }
        if (data.status === 'failed') { update(uid, { jobId: '', progress: '', error: data.error }); return; }
        update(uid, { progress: data.progress || 'Reading…' });
      } catch (e) {
        if (!live) return;
        const code = e?.response?.status;
        // the server restarted and forgot the reading: the files are still here, so they are sent again
        if (code === 404 && again.current && resent.current < 1) { resent.current += 1; again.current(); return; }
        if ((code >= 400 && code < 500) || Date.now() - lastAnswer > WAIT_FOR_SERVER) {
          update(uid, { jobId: '', progress: '', error: errText(e, 'OneNexa’s server did not come back in time. Your files are still here: press Read documents again in a few minutes.') });
          return;
        }
        if (serverIsAway(e)) update(uid, { progress: awayText() });
      }
      timer = setTimeout(ask, 2000);
    };
    ask();
    return () => { live = false; clearTimeout(timer); };
  }, [jobId, uid, apply]);

  return async (clientId) => {
    const data = new FormData();
    Object.values(draft.files).forEach((list) => list.forEach((f) => data.append('files', f)));
    data.append('picked', JSON.stringify(draft.picked.map((p) => p.id)));
    data.append('client_id', draft.picked.length ? clientId : '');
    const send = async () => {
      update(uid, { sending: true, jobId: '', error: '', result: null, progress: 'Sending the files…' });
      try {
        const res = await sendWhenBack(() => upload(`${BASE}/read`, data, { timeout: 180000, _silent: true }),
          { onWait: (progress) => update(uid, { progress }) });
        update(uid, { sending: false, jobId: res.data.job_id });
      } catch (e) {
        update(uid, { sending: false, progress: '', error: errText(e, serverIsAway(e)
          ? 'OneNexa’s server is not answering. Your files are still here: press Read documents again in a few minutes.'
          : 'The files took too long to send. Your connection may be slow: try again, or send fewer files.') });
      }
    };
    again.current = send;
    resent.current = 0;
    await send();
  };
}

const NOTHING = 'No details could be read from these files. A sharper photo or the original PDF usually works.';

const Unread = ({ result, line }) => result.files.filter((f) => f.note).map((f) => (
  <p key={`${f.file}-${f.note}`} className={`px-3 py-1.5 text-[12px] border break-words ${line} text-amber-700`}>{f.file}: {f.note}</p>
));

/** Step 1: the five boxes, what gets picked up, and the button that reads. */
export default function UploadStep({ look, draft, client, onRead, onByHand }) {
  const { uid, files, picked, sending, jobId, progress, error, result } = draft;
  const [folderOpen, setFolderOpen] = useState(false);
  const reading = sending || !!jobId;
  const count = total(files, picked);
  useEffect(() => { setFolderOpen(false); }, [uid, client?.id]);

  const addFiles = (slot, list) => {
    const fresh = Array.from(list || []);
    const big = fresh.find((f) => f.size > MAX_FILE);
    if (big) toast.error(`${big.name} is larger than 15 MB.`);
    const wrong = fresh.find((f) => !/\.(pdf|jpe?g|png)$/i.test(f.name));
    if (wrong) toast.error(`${wrong.name}: use PDF, JPG or PNG.`);
    const had = files[slot] || [];
    const good = fresh.filter((f) => f !== wrong && f.size <= MAX_FILE && !had.some((x) => x.name === f.name && x.size === f.size));
    if (count + good.length > MAX_FILES) { toast.error(`Read at most ${MAX_FILES} files at a time.`); return; }
    update(uid, { files: { ...files, [slot]: [...had, ...good] }, error: '' });
  };
  const dropFile = (slot, i) => update(uid, { files: { ...files, [slot]: files[slot].filter((_, k) => k !== i) } });

  const line = look.dark ? 'border-slate-700' : 'border-slate-300';
  const soft = look.dark ? 'border-slate-700' : 'border-slate-200';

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
  const looks = (has) => (has ? { style: { borderColor: BLUE, color: BLUE }, className: `${button} border` } : { style: { background: BLUE }, className: `${button} text-white` });

  return (
    <section className={`border p-3 grid gap-3 ${look.card}`} data-testid="tm-upload">
      <div className="grid gap-2 sm:grid-cols-3 xl:grid-cols-5">
        {SLOTS.map(([slot, title, hint]) => {
          const list = files[slot] || [];
          return box(title, hint, list.length > 0, (
            <>
              {list.map((f, i) => chip(`${f.name}-${f.size}`, f.name, () => dropFile(slot, i)))}
              <label {...looks(list.length > 0)}>
                {list.length ? <><Plus className="w-3.5 h-3.5" />Add more</> : <><Upload className="w-3.5 h-3.5" />Choose files</>}
                <input type="file" multiple accept={ACCEPT} className="sr-only" disabled={reading} aria-label={`Choose files: ${title}`}
                  onChange={(e) => { addFiles(slot, e.target.files); e.target.value = ''; }} />
              </label>
            </>
          ));
        })}
        {box('Client’s folder', 'Optional · Documents Depot', picked.length > 0, (
          <>
            {picked.map((p) => chip(p.id, p.name, () => update(uid, { picked: picked.filter((x) => x.id !== p.id) })))}
            <button type="button" disabled={reading} onClick={() => setFolderOpen((v) => !v)} {...looks(picked.length > 0)}>
              <FolderOpen className="w-3.5 h-3.5" />{picked.length ? 'Pick more' : 'Pick files'}
            </button>
          </>
        ))}
      </div>

      {folderOpen && (
        <FolderPicker look={look} client={client} picked={picked} room={MAX_FILES - count} onClose={() => setFolderOpen(false)}
          onAdd={(more) => { update(uid, { picked: [...picked, ...more.map((f) => ({ id: f.id, name: f.name }))], error: '' }); setFolderOpen(false); }} />
      )}

      <div className={`border overflow-x-auto ${soft}`}>
        <table className="w-full text-[12px]">
          <thead className={look.soft}><tr className={look.muted}>{['What gets picked up', 'Details', 'From'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr></thead>
          <tbody>{PICKED_UP.map(([what, details, from]) => (
            <tr key={what} className={`border-t ${soft} ${look.text}`}>
              <td className="px-2.5 py-1.5 font-semibold">{what}</td><td className="px-2.5 py-1.5">{details}</td><td className={`px-2.5 py-1.5 ${look.muted}`}>{from}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>

      {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
      {result && !result.fields.length && (
        <>
          <p role="status" className="border border-amber-400 bg-amber-50 text-amber-900 px-3 py-2 text-[12px] flex items-center gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0" />{NOTHING}</p>
          <Unread result={result} line={soft} />
        </>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <p className={`text-[11.5px] mr-auto ${look.muted}`}>The files are read on OneNexa’s server, then discarded. Card numbers are not stored.</p>
        {reading && <span role="status" className={`inline-flex items-center gap-1.5 text-[12px] ${look.muted}`}><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'}</span>}
        <button type="button" className={look.btn} onClick={onByHand}>Fill by hand instead</button>
        <button type="button" className={look.primary} style={{ background: NAVY }} disabled={!count || reading} onClick={onRead}>{result ? 'Read again' : 'Read documents'}<ArrowRight className="w-3.5 h-3.5" /></button>
      </div>
    </section>
  );
}

/** Step 2, above the fields: how many details were read, the ones the documents disagree on, and files that gave nothing. */
export function ReadNotes({ look, draft }) {
  const { uid, result, choice, before } = draft;
  if (!result) return null;
  const soft = look.dark ? 'border-slate-700' : 'border-slate-200';
  const conflicts = result.fields.filter((f) => f.choices.length > 1);

  const choose = (key, value) => update(uid, (d) => {
    const choice = { ...d.choice, [key]: value };
    const inClasses = key === 'class_no' || key === 'used_since';
    const field = inClasses ? 'classes' : key;
    const put = inClasses ? classRows(Object.entries(choice).map(([k, v]) => ({ key: k, value: v }))) : value;
    return {
      choice, form: { ...d.form, [field]: put },
      before: d.before[field] ? { ...d.before, [field]: { ...d.before[field], put } } : d.before,
    };
  });
  const putBack = () => update(uid, (d) => ({
    form: { ...d.form, ...Object.fromEntries(Object.entries(before).map(([k, v]) => [k, v.was])) }, result: null, before: {}, choice: {},
  }));

  return (
    <div className="space-y-2">
      {result.fields.length > 0 ? (
        <div role="status" className="border border-green-600 bg-green-50 text-green-900 px-2.5 py-1.5 text-[12px] flex flex-wrap items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span className="mr-auto">{result.fields.length} {result.fields.length === 1 ? 'detail' : 'details'} read from your documents. Change anything that is not right.</span>
          <button type="button" className="font-semibold underline" onClick={putBack} title="Return these fields to what they held before the reading">Put back what was there</button>
        </div>
      ) : <p role="status" className="border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]">{NOTHING}</p>}
      {conflicts.map((f) => (
        <div key={f.key} role="group" aria-label={`Choose: ${f.label}`} className="border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-2 text-[12px]">
          <p className="font-semibold flex items-center gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0" />Please choose: the documents differ on “{f.label.toLowerCase()}”</p>
          {f.choices.map((c) => (
            <label key={c.value} className="flex items-start gap-2 mt-1 min-w-0">
              <input type="radio" className="mt-0.5" name={`tm-${f.key}`} checked={choice[f.key] === c.value} onChange={() => choose(f.key, c.value)} />
              <span className="min-w-0 break-words">{shown(f.key, c.value)} ({c.from.join(', ')})</span>
            </label>
          ))}
        </div>
      ))}
      <Unread result={result} line={soft} />
    </div>
  );
}

/** "from GST certificate" beside a field, for as long as it still holds what the documents gave. */
export const sourceOf = (draft, key) => {
  const f = draft.result?.fields.find((x) => x.key === key);
  if (!f || draft.form[key] !== draft.choice[key]) return '';
  return (f.choices.find((c) => c.value === draft.choice[key]) || f).from.join(', ');
};

export const oldestPaper = (draft) => (draft.result?.oldest ? `The oldest paper seen is the ${draft.result.oldest.document} (${day(draft.result.oldest.date)}).` : '');
