// Trademark Sphere — Renewals & calendar. Renewals, IP India hearings, examination-report reply dates and the
// firm's own deadlines (opposition windows, filings, anything else) in one month view, with 30/15/7/1-day reminders.
import React, { useCallback, useEffect, useState } from 'react';
import { ListChecks, CheckSquare, Check, ChevronLeft, ChevronRight, Loader2, Pencil, Plus, Trash2, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import { IconBtn, TaskModal, useTaskGate } from './ShareTaskModals';

const BASE = '/trademark-sphere/portfolio';
const NAVY = '#0D3B66';
const KINDS = {
  hearing: { label: 'Hearing', bg: '#dc2626' },
  renewal: { label: 'Renewal', bg: '#d97706' },
  opposition_window: { label: 'Opposition window', bg: '#16a34a' },
  reply: { label: 'Examination reply', bg: '#7c3aed' },
  filing: { label: 'Filing / reply deadline', bg: NAVY },
  other: { label: 'Other', bg: '#64748b' },
};
const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const err = (e, f) => e?.response?.data?.detail || f;
const ym = (y, m) => `${y}-${String(m + 1).padStart(2, '0')}`;
const when = (n) => (n < 0 ? `${-n} day${n === -1 ? '' : 's'} overdue` : n === 0 ? 'today' : n === 1 ? 'tomorrow' : `in ${n} days`);

function Chip({ kind, children }) {
  return <span className="inline-block px-1.5 py-0.5 text-[10px] font-bold text-white whitespace-nowrap" style={{ background: (KINDS[kind] || KINDS.other).bg }}>{children}</span>;
}

function DeadlineForm({ initial, onSave, onClose, dark }) {
  const [f, setF] = useState(initial || { title: '', date: '', kind: 'opposition_window', note: '' });
  const [busy, setBusy] = useState(false);
  const input = `h-9 px-3 text-[13px] border outline-none w-full ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`;
  const save = async () => {
    if (!f.title.trim() || !f.date) { toast.error('Add a title and a date.'); return; }
    setBusy(true);
    try { await onSave(f); onClose(); } catch (e) { toast.error(err(e, 'Could not save the deadline.')); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" role="dialog" aria-label="Deadline">
      <div className={`w-full max-w-md border ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`}>
        <div className="flex items-center justify-between px-4 py-3 text-white font-bold text-sm" style={{ background: NAVY }}>
          {initial ? 'Edit deadline' : 'Add deadline'}
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="p-4 space-y-3">
          <label className="block text-[12px] font-semibold">Title
            <input className={`${input} mt-1`} value={f.title} maxLength={120} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="e.g. Opposition window — NOVA" data-testid="deadline-title" />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-[12px] font-semibold">Date
              <input type="date" className={`${input} mt-1`} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} data-testid="deadline-date" />
            </label>
            <label className="block text-[12px] font-semibold">Type
              <select className={`${input} mt-1`} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                <option value="opposition_window">Opposition window</option>
                <option value="filing">Filing / reply deadline</option>
                <option value="other">Other</option>
              </select>
            </label>
          </div>
          <label className="block text-[12px] font-semibold">Note (optional)
            <input className={`${input} mt-1`} value={f.note || ''} maxLength={400} onChange={(e) => setF({ ...f, note: e.target.value })} />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose} className="h-9 px-3 text-[12px] font-semibold border border-slate-300">Cancel</button>
            <button type="button" disabled={busy} onClick={save} className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }} data-testid="deadline-save">
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />} Save
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function CalendarTab({ reloadKey = 0 }) {
  const dark = useDark();
  const now = new Date();
  const [cur, setCur] = useState({ y: now.getFullYear(), m: now.getMonth() });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(null);       // null | {} (new) | event (edit)
  const [taskSeed, setTaskSeed] = useState(null);
  const [picked, setPicked] = useState(null);   // a day (YYYY-MM-DD) whose events are listed below the grid

  const load = useCallback(async () => {
    setLoading(true);
    try { const { data: d } = await api.get(`${BASE}/calendar`, { params: { month: ym(cur.y, cur.m) } }); setData(d); }
    catch (e) { toast.error(err(e, 'Could not load the calendar.')); }
    finally { setLoading(false); }
  }, [cur]);
  useEffect(() => { load(); }, [load, reloadKey]);
  const gate = useTaskGate((data?.events || []).map((e) => ({ id: e.tm_id })));

  const card = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const text = dark ? 'text-slate-100' : 'text-slate-800';

  const step = (d) => setCur(({ y, m }) => { const n = m + d; return { y: y + Math.floor(n / 12), m: ((n % 12) + 12) % 12 }; });
  const first = new Date(cur.y, cur.m, 1);
  const lead = (first.getDay() + 6) % 7;                       // Monday first
  const days = new Date(cur.y, cur.m + 1, 0).getDate();
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];
  while (cells.length % 7) cells.push(null);
  const iso = (d) => `${ym(cur.y, cur.m)}-${String(d).padStart(2, '0')}`;
  const byDay = {};
  (data?.events || []).forEach((e) => { (byDay[e.date] = byDay[e.date] || []).push(e); });

  const save = async (f) => {
    const body = { title: f.title, date: f.date, kind: f.kind, note: f.note || '' };
    if (f.id) await api.put(`${BASE}/deadlines/${f.id}`, body); else await api.post(`${BASE}/deadlines`, body);
    toast.success('Deadline saved'); load();
  };
  const finish = async (e) => { try { await api.post(`${BASE}/deadlines/${e.id.split(':')[1]}/done`); toast.success('Marked done'); load(); } catch (x) { toast.error(err(x, 'Could not update.')); } };
  const remove = async (e) => { try { await api.delete(`${BASE}/deadlines/${e.id.split(':')[1]}`); toast.success('Deleted'); load(); } catch (x) { toast.error(err(x, 'Could not delete.')); } };

  const Row = ({ e }) => {
    const done = (gate.links[e.tm_id] || []).some((l) => l.date === e.date);
    return (
    <div className={`flex items-center gap-2 px-3 py-2 border-t first:border-t-0 ${line}`}>
      <div className="min-w-0 flex-1">
        <div className={`text-[13px] font-bold truncate ${text}`} title={e.title}>{e.title}</div>
        <div className={`text-[11px] truncate ${muted}`}>{(KINDS[e.kind] || KINDS.other).label}{e.sub ? ` · ${e.sub}` : ''} · {e.date}</div>
      </div>
      <Chip kind={e.kind}>{when(e.days_left)}</Chip>
      {gate.enabled && e.tm_id && (done
        ? <span className="inline-flex items-center justify-center w-7 h-7 shrink-0 text-sky-700" title="Task created" data-testid="task-done"><CheckSquare className="w-4 h-4" /></span>
        : <IconBtn title="Create task" tone="blue" testId="cal-task-btn" onClick={() => setTaskSeed({ tm_id: e.tm_id, kind: e.kind, date: e.date, word_mark: e.title, application_number: e.application_number })}><ListChecks className="w-4 h-4" /></IconBtn>)}
      {e.custom && (
        <>
          <button type="button" title="Edit" onClick={() => setForm({ id: e.id.split(':')[1], title: e.title, date: e.date, kind: e.kind, note: e.sub })} className={muted}><Pencil className="w-3.5 h-3.5" /></button>
          <button type="button" title="Mark done" onClick={() => finish(e)} className="text-emerald-600"><Check className="w-4 h-4" /></button>
          <button type="button" title="Delete" onClick={() => remove(e)} className="text-red-600"><Trash2 className="w-3.5 h-3.5" /></button>
        </>
      )}
    </div>
    );
  };

  const todayIso = data?.today;
  const shown = picked ? (byDay[picked] || []) : [];
  return (
    <div className="space-y-3" data-testid="calendar-tab">
      <div className="grid grid-cols-3 gap-3">
        {[['Due in 30 days', data?.counts?.due_30, NAVY], ['Hearings (30 days)', data?.counts?.hearings, '#dc2626'], ['Overdue', data?.counts?.overdue, '#b91c1c']].map(([l, v, c]) => (
          <div key={l} className={`border border-l-4 px-4 py-2 ${card}`} style={{ borderLeftColor: c }}>
            <div className="text-2xl font-extrabold font-mono" style={{ color: c }}>{v ?? '—'}</div>
            <div className={`text-[10px] font-semibold tracking-widest uppercase ${muted}`}>{l}</div>
          </div>
        ))}
      </div>

      <div className="grid gap-3 lg:grid-cols-[2fr_1fr]">
        <div className={`border ${card}`}>
          <div className={`flex items-center justify-between px-4 h-12 border-b ${line} ${dark ? 'bg-slate-800' : 'bg-slate-50'}`}>
            <div className="font-bold" style={{ color: dark ? '#e2e8f0' : NAVY }}>{MONTHS[cur.m]} {cur.y} {loading && <Loader2 className="inline w-4 h-4 animate-spin ml-1" />}</div>
            <div className="flex items-center gap-1.5">
              <button type="button" aria-label="Previous month" onClick={() => step(-1)} className="h-8 w-8 border border-slate-300 grid place-items-center"><ChevronLeft className="w-4 h-4" /></button>
              <button type="button" onClick={() => { setCur({ y: now.getFullYear(), m: now.getMonth() }); }} className="h-8 px-3 text-[12px] font-semibold border border-slate-300">Today</button>
              <button type="button" aria-label="Next month" onClick={() => step(1)} className="h-8 w-8 border border-slate-300 grid place-items-center"><ChevronRight className="w-4 h-4" /></button>
              <button type="button" onClick={() => setForm({})} className="inline-flex items-center gap-1.5 h-8 px-3 text-[12px] font-semibold text-white" style={{ background: NAVY }} data-testid="add-deadline"><Plus className="w-4 h-4" />Add deadline</button>
            </div>
          </div>
          <div className="p-3 overflow-x-auto">
            <div className="grid grid-cols-7 min-w-[560px]">
              {DOW.map((d) => <div key={d} className={`text-center text-[11px] font-bold py-1.5 border ${line} ${dark ? 'bg-slate-800 text-slate-300' : 'bg-slate-100 text-slate-500'}`}>{d}</div>)}
              {cells.map((d, i) => {
                const evs = d ? byDay[iso(d)] || [] : [];
                const isToday = d && iso(d) === todayIso;
                return (
                  <button key={i} type="button" disabled={!d} onClick={() => d && setPicked(iso(d) === picked ? null : iso(d))}
                    className={`min-h-[78px] p-1 text-left align-top border ${line} ${isToday ? 'outline outline-2 -outline-offset-2' : ''} ${picked && d && iso(d) === picked ? (dark ? 'bg-slate-800' : 'bg-blue-50') : ''}`}
                    style={isToday ? { outlineColor: '#1d5fa0' } : undefined} data-testid={d ? `day-${iso(d)}` : undefined}>
                    <div className={`text-[11px] ${muted}`}>{d}</div>
                    {evs.slice(0, 2).map((e) => <div key={e.id} className="mt-0.5 px-1 py-0.5 text-[10px] font-semibold text-white truncate" style={{ background: (KINDS[e.kind] || KINDS.other).bg }} title={`${(KINDS[e.kind] || KINDS.other).label} · ${e.title}`}>{e.title}</div>)}
                    {evs.length > 2 && <div className={`text-[10px] font-semibold mt-0.5 ${muted}`}>+{evs.length - 2} more</div>}
                  </button>
                );
              })}
            </div>
            <div className="flex flex-wrap gap-2 mt-3">{Object.entries(KINDS).map(([k, v]) => <Chip key={k} kind={k}>{v.label}</Chip>)}</div>
          </div>
          {picked && (
            <div className={`border-t ${line}`}>
              <div className={`px-3 py-2 text-[12px] font-bold ${dark ? 'bg-slate-800' : 'bg-slate-50'}`}>{picked}</div>
              {shown.length ? shown.map((e) => <Row key={e.id} e={e} />) : <div className={`px-3 py-3 text-[12px] ${muted}`}>Nothing on this day.</div>}
            </div>
          )}
        </div>

        <div className="space-y-3">
          <div className={`border ${card}`}>
            <div className={`flex justify-between px-4 h-11 items-center border-b font-bold ${line} ${dark ? 'bg-slate-800' : 'bg-slate-50'}`} style={{ color: dark ? '#e2e8f0' : NAVY }}>Upcoming <span className={`text-[11px] font-medium ${muted}`}>next 30 days</span></div>
            <div className="max-h-[300px] overflow-auto" data-testid="upcoming">
              {(data?.upcoming || []).length ? data.upcoming.map((e) => <Row key={e.id} e={e} />) : <div className={`px-4 py-4 text-[12px] ${muted}`}>Nothing due in the next 30 days.</div>}
            </div>
          </div>
          {(data?.overdue || []).length > 0 && (
            <div className="border border-red-300 bg-white">
              <div className="px-4 h-10 flex items-center font-bold text-red-700 bg-red-50 border-b border-red-200">Overdue</div>
              <div className="max-h-[200px] overflow-auto" data-testid="overdue">{data.overdue.map((e) => <Row key={e.id} e={e} />)}</div>
            </div>
          )}
          <div className={`border ${card}`}>
            <div className={`px-4 h-11 flex items-center border-b font-bold ${line} ${dark ? 'bg-slate-800' : 'bg-slate-50'}`} style={{ color: dark ? '#e2e8f0' : NAVY }}>Reminders</div>
            <div className="p-4">
              <div className="flex gap-1.5">{(data?.reminder_days || [30, 15, 7, 1]).map((n) => <span key={n} className="px-2 py-0.5 text-[11px] font-bold text-white" style={{ background: NAVY }}>{n} day{n > 1 ? 's' : ''}</span>)}</div>
              <p className={`text-[12px] mt-2 leading-relaxed ${muted}`}>Everyone with Trademark Sphere gets an in-app notification at each of these points before a renewal, hearing, reply or deadline. The daily check sends them.</p>
            </div>
          </div>
        </div>
      </div>
      {taskSeed && <TaskModal seed={taskSeed} onClose={() => setTaskSeed(null)} onCreated={gate.reload} />}
      {form && <DeadlineForm initial={form.id ? form : null} dark={dark} onSave={save} onClose={() => setForm(null)} />}
    </div>
  );
}
