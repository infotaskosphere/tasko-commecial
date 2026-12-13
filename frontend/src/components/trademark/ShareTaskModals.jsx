/* Trademark Sphere: share one mark's status (branded PDF, download or WhatsApp) and create a Taskosphere task.
   Square boxes, navy banner, ticks for actions. */
import React, { useCallback, useEffect, useState } from 'react';
import { CheckSquare, Download, ListChecks, Loader2, MessageCircle, Send, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';

const NAVY = '#0D3B66';
const SHARE = '/trademark-sphere/share';
const TASKS = '/trademark-sphere/tasks';
const err = (e, f) => e?.response?.data?.detail || f;
const input = 'w-full h-9 px-3 text-[13px] border border-slate-300 bg-white text-slate-800 outline-none';
const lab = 'text-[11px] font-semibold text-slate-500';

/* Fixed-width square icon buttons so a row of them never overlaps and always lines up. */
export function IconBtn({ title, onClick, href, disabled, tone = 'muted', testId, children }) {
  const look = {
    green: 'text-emerald-700 border-emerald-600 bg-emerald-50 hover:bg-emerald-100',
    blue: 'text-sky-700 border-sky-600 bg-sky-50 hover:bg-sky-100',
    amber: 'text-amber-700 border-amber-500 bg-amber-50 hover:bg-amber-100',
    navy: 'text-[#0D3B66] border-[#0D3B66] bg-slate-50 hover:bg-slate-100',
    teal: 'text-teal-700 border-teal-600 bg-teal-50 hover:bg-teal-100',
    red: 'text-red-600 border-red-500 bg-red-50 hover:bg-red-100',
    muted: 'text-slate-500 border-slate-300 hover:bg-slate-50',
  }[tone] || '';
  const cls = `inline-flex items-center justify-center w-7 h-7 shrink-0 border ${look} disabled:opacity-50`;
  if (href) return <a href={href} target="_blank" rel="noopener noreferrer" title={title} aria-label={title} className={cls}>{children}</a>;
  return <button type="button" title={title} aria-label={title} onClick={onClick} disabled={disabled} className={cls} data-testid={testId}>{children}</button>;
}

/* Is the "create task" feature on for this licence, and which marks already have tasks? */
export function useTaskGate(rows) {
  const [enabled, setEnabled] = useState(false);
  const [links, setLinks] = useState({});
  useEffect(() => { api.get(`${TASKS}/enabled`).then(({ data }) => setEnabled(!!data.enabled)).catch(() => setEnabled(false)); }, []);
  const key = (rows || []).map((r) => r.id || r.tm_id).filter(Boolean).join(',');
  const reload = useCallback(() => {
    if (!enabled || !key) { setLinks({}); return; }
    api.get(`${TASKS}/links`, { params: { tm_ids: key } }).then(({ data }) => setLinks(data.links || {})).catch(() => {});
  }, [enabled, key]);
  useEffect(() => { reload(); }, [reload]);
  return { enabled, links, reload };
}

function Shell({ title, onClose, children, foot }) {
  return (
    <div className="fixed inset-0 z-50 bg-black/40 grid place-items-center p-4" role="dialog" aria-modal="true">
      <div className="bg-white w-full max-w-[860px] max-h-[92vh] flex flex-col border border-slate-300">
        <div className="flex items-center justify-between px-4 h-11 text-white shrink-0" style={{ background: NAVY }}>
          <div className="text-[13px] font-bold truncate">{title}</div>
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="p-4 overflow-auto">{children}</div>
        {foot && <div className="px-4 py-3 border-t border-slate-200 flex justify-end gap-2 shrink-0">{foot}</div>}
      </div>
    </div>
  );
}

export function ShareModal({ mark, onClose }) {
  const [info, setInfo] = useState(null);
  const [pdf, setPdf] = useState('');
  const [to, setTo] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState('');
  const [bad, setBad] = useState('');
  useEffect(() => {
    let url = '';
    let dead = false;
    (async () => {
      try {
        const { data } = await api.get(`${SHARE}/${mark.id}`);
        if (dead) return;
        setInfo(data); setTo(data.phone || ''); setMsg(data.message || '');
        const r = await api.get(`${SHARE}/${mark.id}/pdf`, { responseType: 'blob' });
        if (!dead) { url = URL.createObjectURL(r.data); setPdf(url); }
      } catch (e) { if (!dead) setBad(err(e, 'Could not prepare the status report.')); }
    })();
    return () => { dead = true; if (url) URL.revokeObjectURL(url); };
  }, [mark.id]);
  const name = mark.word_mark || mark.application_number;
  const download = async () => {
    setBusy('dl');
    try {
      const r = await api.get(`${SHARE}/${mark.id}/pdf`, { responseType: 'blob' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(r.data); a.download = `${name} status.pdf`; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (e) { toast.error(err(e, 'Download failed.')); } finally { setBusy(''); }
  };
  const send = async () => {
    setBusy('wa');
    try { await api.post(`${SHARE}/${mark.id}/whatsapp`, { to, message: msg }); toast.success('Status report sent on WhatsApp'); onClose(); }
    catch (e) { toast.error(err(e, 'Could not send on WhatsApp.')); } finally { setBusy(''); }
  };
  const wa = info?.whatsapp;
  const canSend = !!wa?.connected && to.replace(/\D/g, '').length >= 10 && !busy;
  return (
    <Shell title={`Share status · ${name}`} onClose={onClose} foot={(
      <>
        <button type="button" onClick={download} disabled={!info || !!busy} className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border border-slate-300 disabled:opacity-50" data-testid="share-download">
          {busy === 'dl' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}Download PDF
        </button>
        <button type="button" onClick={send} disabled={!canSend} className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: '#128C7E' }} data-testid="share-send">
          {busy === 'wa' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}Send on WhatsApp
        </button>
      </>
    )}>
      {bad ? <div className="text-[12px] text-red-600">{bad}</div> : !info ? <div className="py-10 grid place-items-center"><Loader2 className="w-5 h-5 animate-spin" /></div> : (
        <div className="grid md:grid-cols-2 gap-4">
          <div className="border border-slate-300 bg-slate-50 min-h-[320px]">
            {pdf ? <iframe title="Status report preview" src={pdf} className="w-full h-[400px]" /> : <div className="h-[320px] grid place-items-center"><Loader2 className="w-5 h-5 animate-spin" /></div>}
            {pdf && <a href={pdf} target="_blank" rel="noopener noreferrer" className="block px-3 py-1.5 text-[12px] font-semibold border-t border-slate-300 text-sky-700" data-testid="open-pdf">Open full PDF</a>}
          </div>
          <div className="space-y-3">
            <div data-testid="wa-chip" className={`flex items-start gap-2 px-3 py-2 text-[12px] border ${wa?.connected ? 'bg-emerald-50 border-emerald-300 text-emerald-800' : 'bg-amber-50 border-amber-300 text-amber-800'}`}>
              <MessageCircle className="w-4 h-4 shrink-0 mt-px" />
              <span>{wa?.connected ? 'WhatsApp is connected. The report goes from your firm number.' : `${wa?.reason || 'WhatsApp is not connected.'} Sending is held back until it is; you can still download the PDF.`}</span>
            </div>
            <div><div className={lab}>Client</div><div className="text-[13px] font-semibold text-slate-800">{info.mark.client || info.mark.proprietor || '—'}</div></div>
            <div><div className={lab}>WhatsApp number</div><input className={input} value={to} onChange={(e) => setTo(e.target.value)} placeholder="98765 43210" inputMode="tel" data-testid="share-phone" /></div>
            <div><div className={lab}>Message</div><textarea className={`${input} h-40 py-2 resize-none`} value={msg} onChange={(e) => setMsg(e.target.value)} maxLength={1500} data-testid="share-message" /></div>
          </div>
        </div>
      )}
    </Shell>
  );
}

const KIND_TITLE = { reply: 'File reply to examination report', hearing: 'Attend hearing', renewal: 'Renew trade mark', other: 'Trademark task' };
const addDays = (iso, n) => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const localToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

/* seed: { tm_id, kind, date, word_mark, application_number }. kind falls back to 'other' for custom deadline types. */
export function TaskModal({ seed, onClose, onCreated }) {
  const fixed = !!seed.date;                       // from the calendar: kind and date are known
  const [kind, setKind] = useState(['reply', 'hearing', 'renewal'].includes(seed.kind) ? seed.kind : 'other');
  const [when, setWhen] = useState(seed.date || '');
  const today = localToday();
  const suggest = (k, d) => { if (!d) return today; const lead = k === 'reply' ? 7 : k === 'renewal' ? 30 : 0; const x = lead ? addDays(d, -lead) : d; return x < today ? today : x; };
  const ref = `${seed.word_mark || 'Application'} (App ${seed.application_number || ''})`;
  const [title, setTitle] = useState(`${KIND_TITLE[kind]}: ${ref}`);
  const [due, setDue] = useState(suggest(kind, seed.date));
  const change = (k, d) => { setKind(k); setWhen(d); setTitle(`${KIND_TITLE[k]}: ${ref}`); setDue(suggest(k, d)); };
  const [users, setUsers] = useState([]);
  const [who, setWho] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get('/users').then(({ data }) => setUsers(Array.isArray(data) ? data : data?.users || [])).catch(() => {}); }, []);
  const save = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(TASKS, { tm_id: seed.tm_id, kind, date: when || undefined, title, due_date: due, assigned_to: who || undefined });
      toast.success(data.created ? 'Task created in Taskosphere' : 'A task for this date already exists');
      onCreated?.(); onClose();
    } catch (e) { toast.error(err(e, 'Could not create the task.')); } finally { setBusy(false); }
  };
  return (
    <Shell title="Create task in Taskosphere" onClose={onClose} foot={(
      <>
        <button type="button" onClick={onClose} className="h-9 px-3 text-[12px] font-semibold border border-slate-300">Cancel</button>
        <button type="button" onClick={save} disabled={busy || !title.trim() || !due} className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }} data-testid="task-save">
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckSquare className="w-3.5 h-3.5" />}Create task
        </button>
      </>
    )}>
      <div className="max-w-[520px] space-y-3">
        {!fixed && (
          <div className="grid grid-cols-2 gap-3">
            <div><div className={lab}>What for</div>
              <select className={input} value={kind} onChange={(e) => change(e.target.value, when)} data-testid="task-kind">
                <option value="reply">File reply to examination report</option>
                <option value="hearing">Attend hearing</option>
                <option value="renewal">Renewal</option>
              </select></div>
            <div><div className={lab}>Deadline / hearing date</div><input type="date" className={input} value={when} onChange={(e) => change(kind, e.target.value)} data-testid="task-date" /></div>
          </div>
        )}
        <div><div className={lab}>Task</div><input className={input} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} data-testid="task-title" /></div>
        <div className="grid grid-cols-2 gap-3">
          <div><div className={lab}>Due date</div><input type="date" className={input} value={due} onChange={(e) => setDue(e.target.value)} data-testid="task-due" /></div>
          <div><div className={lab}>Assign to</div>
            <select className={input} value={who} onChange={(e) => setWho(e.target.value)} data-testid="task-assignee">
              <option value="">Me</option>
              {users.map((u) => <option key={u.id} value={u.id}>{u.full_name || u.name || u.email}</option>)}
            </select></div>
        </div>
        {when && <div className="text-[11px] text-slate-500">{kind === 'hearing' ? 'Hearing' : 'Deadline'} on {when}. The task is linked to this application.</div>}
      </div>
    </Shell>
  );
}

export const TaskIcon = ListChecks;
