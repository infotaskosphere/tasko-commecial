// Shared Meetrix pieces: banner with logo, prefs hook, date parsing, minutes panel (edit, learn, add tasks/leads, export).
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Check, Download, FileText, Loader2, Pencil, Sparkles, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import api from '@/lib/api';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';
import MinutesEditor, { minutesFile, minutesPage } from './MinutesEditor';
import { PAGE_SETUP, printPage } from '@/lib/pageFiles';

export const NAVY = '#0D3B66';

export function MeetrixBanner({ title, subtitle, actions }) {
  return (
    <div className="flex items-center gap-4 px-6 py-4 text-white" style={{ background: NAVY }}>
      <img src="/meetrix/meetrix-logo-light.webp" alt="Meetrix" width="960" height="320" className="h-12 w-auto flex-shrink-0" />
      <div className="min-w-0 flex-1">
        {title && <h1 className="text-xl font-bold leading-tight truncate">{title}</h1>}
        {subtitle && <p className="text-xs opacity-80 truncate">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2 flex-shrink-0">{actions}</div>}
    </div>
  );
}

// ── Companies (ClientSync) and meeting types, used to file every meeting in a folder ─────────────────
export const MEETING_TYPES = ['Board Meeting', 'AGM', 'Audit Committee', 'Client Meeting', 'Other'];
export const meetingTitle = (type, company) => (company ? `${type || 'Meeting'} of ${company}` : '');

let clientCache = null;
export function useClients() {
  const [clients, setClients] = useState(clientCache || []);
  useEffect(() => {
    if (clientCache) return undefined;
    let live = true;
    (async () => {
      const all = [];
      try {
        const d = (await api.get('/clients')).data; const batch = Array.isArray(d) ? d : (d?.clients || d?.data || []);
        all.push(...batch.map((c) => ({ id: String(c.id || c._id || ''), name: String(c.company_name || c.name || '').trim() })).filter((c) => c.name));
      } catch { /* the picker still accepts a typed name */ }
      clientCache = all.sort((a, b) => a.name.localeCompare(b.name));
      if (live) setClients(clientCache);
    })();
    return () => { live = false; };
  }, []);
  return clients;
}

/** Square searchable company box: pick from ClientSync, or type a name that is not there yet. */
export function CompanyPicker({ value, onChange, disabled, placeholder = 'Company (from ClientSync)', className = '' }) {
  const clients = useClients();
  const [text, setText] = useState(value?.name || '');
  const [open, setOpen] = useState(false);
  useEffect(() => { setText(value?.name || ''); }, [value?.name]);
  const q = text.trim().toLowerCase();
  const hits = useMemo(() => (q ? clients.filter((c) => c.name.toLowerCase().includes(q)) : clients).slice(0, 8), [clients, q]);
  return (
    <div className={`relative ${className}`}>
      <input value={text} disabled={disabled} placeholder={placeholder} data-testid="company-picker"
        onChange={(e) => { setText(e.target.value); setOpen(true); onChange({ id: '', name: e.target.value.trim() }); }}
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        className="w-full border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-3 py-2 text-sm rounded-none" />
      {open && hits.length > 0 && !disabled && (
        <div className="absolute z-30 left-0 right-0 mt-0.5 max-h-56 overflow-y-auto bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg">
          {hits.map((c) => (
            <button type="button" key={c.id || c.name} onMouseDown={(e) => e.preventDefault()} onClick={() => { setText(c.name); onChange({ id: c.id, name: c.name }); setOpen(false); }}
              className="block w-full text-left px-3 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800">{c.name}</button>
          ))}
        </div>
      )}
    </div>
  );
}

export const Box = ({ title, children, right, className = '' }) => (
  <div className={`bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 ${className}`}>
    {(title || right) && (
      <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100 dark:border-slate-700">
        <h2 className="text-sm font-bold" style={{ color: NAVY }}>{title}</h2>{right}
      </div>
    )}
    <div className="p-4">{children}</div>
  </div>
);

export function useMeetrixPrefs() {
  const [prefs, setPrefs] = useState(null);
  const reload = useCallback(() => meetrixApi.prefs().then(setPrefs).catch(() => setPrefs(null)), []);
  useEffect(() => { reload(); }, [reload]);
  const save = useCallback(async (changes) => { const next = await meetrixApi.savePrefs(changes); setPrefs(next); return next; }, []);
  return { prefs, save, reload };
}

export const fmtDur = (s) => { s = Math.max(0, Math.round(s || 0)); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return h ? `${h} h ${m} min` : m ? `${m} min` : `${s} s`; };
export const fmtWhen = (iso) => { try { return new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }); } catch { return ''; } };

const DAYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];
/** Turn "Friday", "tomorrow", "18/12", "18 Dec" into an ISO date (YYYY-MM-DD) or null. Never guesses a date. */
export function parseDue(text, now = new Date()) {
  const t = String(text || '').trim().toLowerCase(); if (!t) return null;
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  if (t === 'today') return iso(now);
  if (t === 'tomorrow') { const d = new Date(now); d.setDate(d.getDate() + 1); return iso(d); }
  const wd = DAYS.findIndex((x) => t.replace(/^next\s+/, '').startsWith(x));
  if (wd >= 0) { const d = new Date(now); let add = (wd - d.getDay() + 7) % 7; if (add === 0 || t.startsWith('next')) add += add === 0 ? 7 : 0; d.setDate(d.getDate() + add); return iso(d); }
  let m = t.match(/^(\d{1,2})[/\-. ](\d{1,2})(?:[/\-. ](\d{2,4}))?$/);
  if (m) { const y = m[3] ? (m[3].length === 2 ? 2000 + +m[3] : +m[3]) : now.getFullYear(); const d = new Date(y, +m[2] - 1, +m[1]); return Number.isNaN(+d) ? null : iso(d); }
  m = t.match(/^(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})$/);
  if (m) { const mi = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'].indexOf(m[2].slice(0, 3)); if (mi >= 0) return iso(new Date(now.getFullYear(), mi, +m[1])); }
  return null;
}

/** Transcript + minutes for one session. Nothing becomes a task or lead until the user ticks it. */
export function SessionPanel({ session, onChange }) {
  const [s, setS] = useState(session);
  const [text, setText] = useState(session.transcript || '');
  const [busy, setBusy] = useState('');
  const [users, setUsers] = useState([]);
  const [pick, setPick] = useState({});
  const [editing, setEditing] = useState(false);
  useEffect(() => { setS(session); setText(session.transcript || ''); setPick({}); setEditing(false); }, [session?.id]); // eslint-disable-line
  useEffect(() => { api.get('/users').then((r) => setUsers(Array.isArray(r.data) ? r.data : (r.data?.users || []))).catch(() => {}); }, []);
  const m = s.minutes; const applied = s.applied || { tasks: [], leads: [], dismissed: [] };
  const done = useCallback((kind, i) => (kind === 'task' ? applied.tasks.some((t) => t.index === i) : applied.leads.some((t) => t.index === i)) || applied.dismissed.includes(`${kind}:${i}`), [applied]);
  const refresh = (next) => { setS(next); onChange?.(next); };

  const saveText = async () => {
    setBusy('save');
    try {
      const lines = text.split('\n').filter(Boolean);
      const segs = lines.map((l, i) => ({ text: l, engine: s.segments?.[i]?.engine || 'browser', confidence: s.segments?.[i]?.confidence ?? null, needs_review: false }));
      const before = s.transcript || ''; const next = await meetrixApi.saveSession(s.id, { segments: segs });
      if (before && before !== text) meetrixApi.learn(before.replace(/\n/g, ' '), text.replace(/\n/g, ' ')).then((r) => r.learned && toast.success(`Meetrix learned ${r.learned} correction${r.learned > 1 ? 's' : ''}`)).catch(() => {});
      refresh(next); toast.success('Transcript saved');
    } catch (e) { toast.error(meetrixError(e)); } finally { setBusy(''); }
  };
  const makeMinutes = async () => {
    if (s.minutes_page && !window.confirm('Prepare the minutes again? The document you edited will be replaced.')) return;
    setBusy('minutes');
    try { const minutes = await meetrixApi.minutes(s.id); refresh({ ...s, minutes, minutes_page: '', applied: { tasks: [], leads: [], dismissed: [] } }); toast.success(minutes.source === 'rules' ? 'Minutes drafted (basic mode: Gemini key not set)' : 'Minutes drafted'); }
    catch (e) { toast.error(meetrixError(e)); } finally { setBusy(''); }
  };
  const addTask = async (a, i) => {
    setBusy(`t${i}`);
    try {
      const who = (a.assignee || '').toLowerCase().trim();
      const match = who ? users.find((u) => (u.full_name || u.name || '').toLowerCase().split(' ')[0] === who.split(' ')[0]) : null;
      const created = await api.post('/tasks', { title: a.text.slice(0, 200), description: `From meeting: ${s.title}\n${a.text}`, assigned_to: match?.id || undefined, due_date: parseDue(a.due) || undefined, priority: 'medium', status: 'pending', category: 'other' });
      const next = await meetrixApi.applied(s.id, { tasks: [{ index: i, task_id: created.data?.id }] }); refresh(next); toast.success('Task added');
    } catch (e) { toast.error(meetrixError(e)); } finally { setBusy(''); }
  };
  const addLead = async (l, i) => {
    setBusy(`l${i}`);
    try {
      const created = await api.post('/leads', { company_name: l.name || 'New lead', contact_name: l.name || undefined, phone: l.phone || undefined, email: l.email || undefined, notes: `From meeting: ${s.title}. ${l.interest}`, source: 'direct', status: 'new', services: [] });
      const next = await meetrixApi.applied(s.id, { leads: [{ index: i, lead_id: created.data?.id }] }); refresh(next); toast.success('Lead added to LeadSense');
    } catch (e) { toast.error(meetrixError(e)); } finally { setBusy(''); }
  };
  const dismiss = async (kind, i) => { try { refresh(await meetrixApi.applied(s.id, { dismissed: [`${kind}:${i}`] })); } catch (e) { toast.error(meetrixError(e)); } };
  const page = () => s.minutes_page || minutesPage(s, fmtWhen(s.created_at));
  const file = async (format) => {
    try { await minutesFile(s, page(), PAGE_SETUP, format); } catch { toast.error('The file could not be made. Please try again.'); }
  };
  const useList = async () => {
    try { refresh(await meetrixApi.saveSession(s.id, { minutes_page: '' })); } catch (e) { toast.error(meetrixError(e)); }
  };

  return (
    <div className="space-y-4">
      {editing && m && <MinutesEditor session={s} when={fmtWhen(s.created_at)} onSaved={refresh} onClose={() => setEditing(false)} />}
      <Box title="Transcript" right={<Button size="sm" onClick={saveText} disabled={busy === 'save' || text === (s.transcript || '')} className="rounded-none text-white" style={{ background: NAVY }}>{busy === 'save' ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <Check className="h-3.5 w-3.5 mr-1" />}Save corrections</Button>}>
        {(s.segments || []).some((g) => g.needs_review) && <p className="text-xs text-amber-700 mb-2">Some parts are marked for review: the free engine could not read them and Gemini was not available.</p>}
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={8} className="w-full border border-slate-200 dark:border-slate-600 dark:bg-slate-900 p-3 text-sm leading-relaxed rounded-none" placeholder="No transcript yet." />
        <p className="text-[11px] text-slate-500 mt-1">Fix any wrong name or term here and save: Meetrix learns it for your next meetings.</p>
      </Box>
      <Box title="Minutes" right={<div className="flex gap-2">
        <Button size="sm" onClick={makeMinutes} disabled={busy === 'minutes' || !(s.transcript || '').trim()} className="rounded-none text-white" style={{ background: NAVY }}>{busy === 'minutes' ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <Sparkles className="h-3.5 w-3.5 mr-1" />}{m ? 'Redo minutes' : 'Prepare minutes'}</Button></div>}>
        {m && (
          <div className="grid grid-cols-4 gap-2 mb-3">
            <Button size="sm" variant="outline" onClick={() => setEditing(true)} className="rounded-none"><Pencil className="h-3.5 w-3.5 mr-1" />Edit</Button>
            <Button size="sm" variant="outline" onClick={() => file('docx')} className="rounded-none"><Download className="h-3.5 w-3.5 mr-1" />Word</Button>
            <Button size="sm" variant="outline" onClick={() => file('pdf')} className="rounded-none"><Download className="h-3.5 w-3.5 mr-1" />PDF</Button>
            <Button size="sm" variant="outline" onClick={() => printPage(page(), PAGE_SETUP, `Minutes - ${s.title}`)} className="rounded-none"><FileText className="h-3.5 w-3.5 mr-1" />Print</Button>
          </div>
        )}
        {m && s.minutes_page && (
          <div className="flex flex-wrap items-center gap-2 border border-amber-300 bg-amber-50 text-amber-900 px-3 py-1.5 mb-3 text-xs">
            <span className="mr-auto">You edited the minutes document. Word, PDF and Print use your edited page, not the list below.</span>
            <button type="button" className="font-semibold underline" onClick={useList}>Use the list again</button>
          </div>
        )}
        {!m ? <p className="text-sm text-slate-500">Prepare minutes to see the summary, decisions, action items and leads.</p> : (
          <div className="space-y-4 text-sm">
            {m.source === 'rules' && <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 p-2">Basic mode: minutes were drafted by simple rules because the Gemini key is not set. Check every item before adding.</p>}
            <div><h3 className="font-bold text-xs uppercase text-slate-500 mb-1">Summary</h3><p>{m.summary || '—'}</p></div>
            <div><h3 className="font-bold text-xs uppercase text-slate-500 mb-1">Decisions</h3>{(m.decisions || []).length ? <ul className="list-disc pl-5 space-y-1">{m.decisions.map((d, i) => <li key={i}>{d}</li>)}</ul> : <p className="text-slate-500">None found.</p>}</div>
            <div><h3 className="font-bold text-xs uppercase text-slate-500 mb-1">Action items → Tasks</h3>
              {(m.action_items || []).length ? (m.action_items || []).map((a, i) => (
                <div key={i} className="flex items-start gap-2 border border-slate-200 dark:border-slate-600 p-2 mb-1.5">
                  <div className="flex-1 min-w-0"><p>{a.text}</p><p className="text-[11px] text-slate-500">Assign: {a.assignee || 'me'} · Due: {a.due || 'not set'}{parseDue(a.due) ? ` (${parseDue(a.due)})` : ''}</p></div>
                  {done('task', i) ? <span className="text-xs text-green-700 font-semibold">{applied.tasks.some((t) => t.index === i) ? '✓ Added' : 'Skipped'}</span> : <>
                    <Button size="sm" onClick={() => addTask(a, i)} disabled={busy === `t${i}`} className="rounded-none text-white h-7" style={{ background: NAVY }}>{busy === `t${i}` ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3.5 w-3.5 mr-1" />}Add</Button>
                    <button onClick={() => dismiss('task', i)} className="text-slate-400 hover:text-slate-700 p-1" title="Skip"><X className="h-4 w-4" /></button></>}
                </div>)) : <p className="text-slate-500">None found.</p>}</div>
            <div><h3 className="font-bold text-xs uppercase text-slate-500 mb-1">Leads → LeadSense</h3>
              {(m.leads || []).length ? m.leads.map((l, i) => (
                <div key={i} className="flex items-start gap-2 border border-slate-200 dark:border-slate-600 p-2 mb-1.5">
                  <div className="flex-1 min-w-0"><p className="font-semibold">{l.name || 'Unnamed lead'}</p><p className="text-[11px] text-slate-500">{l.interest}{l.phone ? ` · ${l.phone}` : ''}{l.email ? ` · ${l.email}` : ''}</p></div>
                  {done('lead', i) ? <span className="text-xs text-green-700 font-semibold">{applied.leads.some((t) => t.index === i) ? '✓ Added' : 'Skipped'}</span> : <>
                    <Button size="sm" onClick={() => addLead(l, i)} disabled={busy === `l${i}`} className="rounded-none text-white h-7" style={{ background: NAVY }}>{busy === `l${i}` ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3.5 w-3.5 mr-1" />}Add to LeadSense</Button>
                    <button onClick={() => dismiss('lead', i)} className="text-slate-400 hover:text-slate-700 p-1" title="Skip"><X className="h-4 w-4" /></button></>}
                </div>)) : <p className="text-slate-500">None found.</p>}</div>
            {m.next_meeting && <div><h3 className="font-bold text-xs uppercase text-slate-500 mb-1">Next meeting</h3><p>{m.next_meeting}</p></div>}
          </div>)}
      </Box>
    </div>
  );
}

export { Checkbox, Trash2 };
