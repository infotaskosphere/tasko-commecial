import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Calendar, CheckCircle2, ChevronLeft, ChevronRight, Loader2, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import api from '@/lib/api';
import { STATE, daysTo, stateOf, whenText } from '@/lib/complianceBoard';

/**
 * The month calendar beside the compliance board, with what is coming up under it.
 *   items      every compliance this person sees; shown = the ones on the board now (the calendar follows its filters)
 *   extras     also show stored due dates that have no compliance (off while the board is filtered)
 *   date       the picked day ("2027-01-31"), which the board follows
 */
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const CATEGORIES = ['GST', 'Income Tax', 'TDS', 'ROC', 'Audit', 'Trademark', 'RERA', 'FEMA', 'Other'];
const DEPARTMENT_OF = { GST: 'GST', 'Income Tax': 'IT', TDS: 'TDS', ROC: 'ROC', Audit: 'ACC', Trademark: 'TM', FEMA: 'FEMA' };
const pad = (n) => String(n).padStart(2, '0');
const shortDay = (key) => `${Number(key.slice(8))} ${MONTHS[Number(key.slice(5, 7)) - 1].slice(0, 3)}`;
const EMPTY = { title: '', due_date: '', category: 'Other', description: '' };

export default function CalendarRail({ items, shown, extras, changed, date, onDate, onOpen, canMarkDone, showAdd, setShowAdd }) {
  const now = new Date();
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState({ y: now.getFullYear(), m: now.getMonth() });
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try { const r = await api.get('/duedates?include_compliance=true&tracker=true'); setRows(Array.isArray(r.data) ? r.data : []); }
    catch { /* the board still shows every due date */ }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load, changed]);
  useEffect(() => { if (showAdd) setForm(f => ({ ...EMPTY, ...(f.title ? f : {}), due_date: date || f.due_date || '' })); }, [showAdd]); // eslint-disable-line react-hooks/exhaustive-deps

  const events = useMemo(() => {
    const byId = new Map(items.map(i => [`compliance:${i.id}`, i]));
    items.forEach(i => i.calendar_due_date_id && byId.set(i.calendar_due_date_id, i));
    const same = new Map(items.map(i => [`${String(i.name).trim().toLowerCase()}|${String(i.due_date).slice(0, 10)}`, i]));
    const visible = new Set(shown.map(i => i.id));
    const list = shown.filter(i => i.due_date).map(item => ({ id: item.id, item, title: item.name, day: String(item.due_date).slice(0, 10), st: stateOf(item) }));
    if (extras) rows.forEach(r => {
      const day = String(r.due_date || '').slice(0, 10);
      if (!day || byId.has(r.id) || same.has(`${String(r.title).trim().toLowerCase()}|${day}`) || String(r.id).startsWith('compliance:')) return;
      const days = daysTo(day);
      const key = r.status === 'closed' ? 'closed' : r.status === 'completed' ? 'done' : days < 0 ? 'late' : days <= 30 ? 'soon' : 'later';
      if (key !== 'closed') list.push({ id: r.id, row: r, title: r.title, day, st: { key, days } });
    });
    return list.filter(e => e.row || visible.has(e.id)).sort((a, b) => a.day.localeCompare(b.day) || a.title.localeCompare(b.title));
  }, [items, shown, rows, extras]);
  const byDay = useMemo(() => events.reduce((m, e) => { (m[e.day] = m[e.day] || []).push(e); return m; }, {}), [events]);

  const month = `${view.y}-${pad(view.m + 1)}`;
  const isNow = today.startsWith(month);
  const coming = events.filter(e => !['done', 'closed'].includes(e.st.key));
  const list = date ? byDay[date] || [] : isNow ? coming.filter(e => e.day >= today).slice(0, 9) : events.filter(e => e.day.startsWith(month));
  const title = date ? shortDay(date) : isNow ? 'Coming up' : `${MONTHS[view.m]} ${view.y}`;

  const step = (n) => { const d = new Date(view.y, view.m + n, 1); setView({ y: d.getFullYear(), m: d.getMonth() }); onDate(null); };
  const first = new Date(view.y, view.m, 1).getDay();
  const count = new Date(view.y, view.m + 1, 0).getDate();
  const cells = [...Array(first).fill(null), ...Array.from({ length: count }, (_, i) => i + 1)];
  while (cells.length % 7) cells.push(null);

  const save = async () => {
    if (!form.title.trim() || !form.due_date) { toast.error('Title and due date are needed'); return; }
    setSaving(true);
    try {
      await api.post('/duedates', { ...form, title: form.title.trim(), department: DEPARTMENT_OF[form.category] || 'OTHER', status: 'pending', due_date: new Date(form.due_date).toISOString(), reminder_days: 30 });
      toast.success('Due date added');
      setShowAdd(false); setForm(EMPTY); load();
    } catch { toast.error('The due date could not be saved'); }
    finally { setSaving(false); }
  };
  const markDone = async (row) => {
    try { await api.put(`/duedates/${row.id}`, { ...row, status: 'completed', due_date: new Date(row.due_date).toISOString() }); load(); toast.success('Marked as completed'); }
    catch { toast.error('It could not be updated'); }
  };

  const nav = 'flex h-7 w-7 items-center justify-center border border-slate-200 bg-white text-slate-600 hover:border-blue-400 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300';
  const panel = 'border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900';
  const field = 'block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1';
  return (
    <div role="region" className="min-w-0 space-y-2.5" data-testid="compliance-calendar" aria-label="Compliance calendar">
      <div className={panel}>
        <div className="flex items-center gap-1.5 border-b border-slate-200 px-3 py-2 dark:border-slate-700">
          <h2 className="flex-1 text-sm font-bold text-slate-900 dark:text-slate-100">{MONTHS[view.m]} {view.y}</h2>
          {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-400" />}
          <button type="button" onClick={() => { setView({ y: now.getFullYear(), m: now.getMonth() }); onDate(null); }} className="h-7 border border-slate-200 bg-white px-2 text-xs font-bold text-[#1F6FB2] hover:border-blue-400 dark:border-slate-600 dark:bg-slate-800">Today</button>
          <button type="button" onClick={() => step(-1)} aria-label="Previous month" className={nav}><ChevronLeft className="h-4 w-4" /></button>
          <button type="button" onClick={() => step(1)} aria-label="Next month" className={nav}><ChevronRight className="h-4 w-4" /></button>
        </div>
        <div className="grid grid-cols-7">
          {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map(d => <div key={d} className="border-b border-slate-200 bg-slate-50 py-1.5 text-center text-[10px] font-bold uppercase text-slate-500 dark:border-slate-700 dark:bg-slate-800">{d}</div>)}
          {cells.map((n, i) => {
            if (!n) return <div key={`x${i}`} className="h-[41px] border-b border-r border-slate-100 dark:border-slate-800" />;
            const key = `${month}-${pad(n)}`;
            const on = byDay[key] || [];
            return (
              <button key={key} type="button" onClick={() => onDate(date === key ? null : key)} aria-pressed={date === key} title={on.length ? on.map(e => e.title).join('\n') : undefined}
                aria-label={`${shortDay(key)}, ${on.length} due`}
                className="flex h-[41px] flex-col items-center border-b border-r border-slate-100 pt-1 hover:bg-blue-50 dark:border-slate-800 dark:hover:bg-slate-800"
                style={date === key ? { boxShadow: 'inset 0 0 0 2px #1F6FB2', backgroundColor: 'rgba(31,111,178,.14)' } : undefined}>
                <span className={`px-1.5 text-xs font-bold ${key === today ? 'bg-[#1F6FB2] text-white' : 'text-slate-700 dark:text-slate-200'}`}>{n}</span>
                <span className="mt-1 flex gap-[3px]">{on.slice(0, 4).map(e => <span key={e.id} className="h-[7px] w-[7px]" style={{ backgroundColor: STATE[e.st.key].color }} />)}</span>
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1 px-3 py-1.5">
          {['late', 'soon', 'later', 'done'].map(k => <span key={k} className="flex items-center gap-1 text-[10px] font-semibold text-slate-500 dark:text-slate-400"><span className="h-2 w-2" style={{ backgroundColor: STATE[k].color }} />{STATE[k].label}</span>)}
        </div>
      </div>

      <div className={panel}>
        <div className="flex items-center gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-700">
          <h3 className="flex-1 text-sm font-bold text-slate-900 dark:text-slate-100">{title}{list.length > 0 && <span className="ml-1.5 text-xs font-semibold text-slate-400">{list.length}</span>}</h3>
          {date && <button type="button" onClick={() => onDate(null)} className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-500 hover:text-slate-800"><X className="h-3 w-3" />Clear date</button>}
        </div>
        {list.map(e => (
          <div key={e.id} className="flex items-center border-b border-slate-100 last:border-b-0 dark:border-slate-800">
            <button type="button" disabled={!e.item} onClick={() => onOpen(e.item)} className="flex min-w-0 flex-1 items-center gap-2 px-3 py-[5px] text-left enabled:hover:bg-blue-50 dark:enabled:hover:bg-slate-800">
              <span className="h-2 w-2 flex-shrink-0" style={{ backgroundColor: STATE[e.st.key].color }} />
              <span className="min-w-0 flex-1 truncate text-[12.5px] font-semibold text-slate-800 dark:text-slate-200">{e.title}</span>
              <span className="flex-shrink-0 text-[11px] text-slate-500 dark:text-slate-400">{shortDay(e.day)}</span>
              <span className="w-[74px] flex-shrink-0 whitespace-nowrap text-right text-[11px] font-bold" style={{ color: STATE[e.st.key].text }}>{whenText(e.st)}</span>
            </button>
            {e.row && canMarkDone && e.st.key !== 'done' && <button type="button" onClick={() => markDone(e.row)} title="Mark as done" aria-label={`Mark ${e.title} as done`} className="px-2 text-slate-300 hover:text-emerald-600"><CheckCircle2 className="h-4 w-4" /></button>}
          </div>
        ))}
        {!list.length && <p className="px-3 py-4 text-center text-xs text-slate-500">{date ? 'Nothing is due on this day.' : 'Nothing is due.'}</p>}
        {date && <button type="button" onClick={() => setShowAdd(true)} className="flex w-full items-center justify-center gap-1.5 border-t border-slate-200 py-2 text-xs font-bold text-[#1F6FB2] hover:bg-blue-50 dark:border-slate-700 dark:hover:bg-slate-800"><Plus className="h-3.5 w-3.5" />Add a due date on {shortDay(date)}</button>}
      </div>

      <Dialog open={showAdd} onOpenChange={setShowAdd}>
        <DialogContent className="max-w-md p-0">
          <DialogHeader icon={Calendar} eyebrow="Compliance calendar"><DialogTitle>Add New Due Date</DialogTitle><DialogDescription>It is added to the calendar and to the Compliance Tracker.</DialogDescription></DialogHeader>
          <div className="space-y-3 px-6 pb-6">
            <div><label className={field} htmlFor="due-title">Title *</label><Input id="due-title" autoFocus value={form.title} onChange={e => setForm(f => ({ ...f, title: e.target.value }))} onKeyDown={e => e.key === 'Enter' && save()} placeholder="e.g. GST Return Q4" /></div>
            <div className="grid grid-cols-2 gap-3">
              <div><label className={field} htmlFor="due-date">Due Date *</label><Input id="due-date" type="date" value={form.due_date} onChange={e => setForm(f => ({ ...f, due_date: e.target.value }))} /></div>
              <div><label className={field} htmlFor="due-cat">Category</label>
                <select id="due-cat" value={form.category} onChange={e => setForm(f => ({ ...f, category: e.target.value }))} className="h-10 w-full border border-slate-300 bg-white px-3 text-sm dark:border-slate-600 dark:bg-slate-900">{CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></div>
            </div>
            <div><label className={field} htmlFor="due-note">Notes</label><Textarea id="due-note" rows={2} value={form.description} onChange={e => setForm(f => ({ ...f, description: e.target.value }))} placeholder="Optional notes…" /></div>
            <div className="flex justify-end gap-2 pt-1">
              <Button variant="outline" size="sm" onClick={() => setShowAdd(false)}>Cancel</Button>
              <Button size="sm" onClick={save} disabled={saving || !form.title.trim() || !form.due_date} style={{ background: 'linear-gradient(135deg,#0D3B66,#1F6FB2)', color: '#fff' }}>{saving ? 'Saving…' : 'Add Due Date'}</Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
