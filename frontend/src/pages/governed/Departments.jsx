// Admin → Departments: the single department list used by staff, tasks, to-dos, due
// dates, the password vault, the helpdesk directory, recruitment and the client portal.
import React, { useMemo, useState } from 'react';
import {
  Archive, ArchiveRestore, ArrowDown, ArrowUp, Building2, Check, Layers, Loader2, Pencil,
  Plus, Sparkles, Trash2, X,
} from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { setDepartmentsCache, useDepartments, refreshDepartments } from '@/lib/departments';
import { PageShell, PageBanner, StatRow, GuidanceNote, EmptyState } from '@/components/ui/PageKit';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import useDark from '@/hooks/useDark'
import { useAuth } from '@/contexts/AuthContext.jsx'
import { hasAdminPageTick } from '@/lib/adminPageTick';

const SWATCHES = [
  ['#1E3A8A', '#EFF6FF'], ['#065F46', '#ECFDF5'], ['#7C2D12', '#FFF7ED'], ['#0F766E', '#F0FDFA'],
  ['#92400E', '#FFFBEB'], ['#BE185D', '#FDF2F8'], ['#0369A1', '#F0F9FF'], ['#7C3AED', '#F5F3FF'],
  ['#4338CA', '#EEF2FF'], ['#9F1239', '#FFF1F2'], ['#4D7C0F', '#F7FEE7'], ['#334155', '#F8FAFC'],
];

const errText = (err, fallback) => {
  const d = err?.response?.data?.detail;
  return typeof d === 'string' ? d : fallback;
};

function Chip({ dept, small }) {
  return (
    <span
      className={`inline-flex items-center font-bold tracking-wide border ${small ? 'px-2 py-0.5 text-[10px]' : 'px-3 py-1.5 text-xs'} rounded-md`}
      style={{ background: dept.bg, color: dept.color, borderColor: `${dept.color}35` }}
    >
      {dept.name}
    </span>
  );
}

// Local card (no <header> element: the app shell styles `#root header + div` as its top bar).
function Card({ icon: Icon, title, badge, description, actions, color = '#1F6FB2', isDark, children }) {
  return (
    <div className={`rounded-2xl border ${isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200 shadow-sm'}`}>
      <div className={`flex flex-wrap items-start justify-between gap-3 px-5 py-4 border-b ${isDark ? 'border-slate-700/80' : 'border-slate-100'}`}>
        <div className="flex items-start gap-3 min-w-0">
          {Icon && <div className="p-2 rounded-xl shrink-0" style={{ background: `${color}18` }}><Icon className="h-5 w-5" style={{ color }} /></div>}
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className={`text-sm font-bold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{title}</h2>
              {badge !== undefined && <span className="text-[10px] font-extrabold px-2 py-0.5 rounded-full" style={{ background: `${color}18`, color }}>{badge}</span>}
            </div>
            {description && <p className={`text-xs mt-1 max-w-2xl ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>{description}</p>}
          </div>
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
      <div className="p-5">{children}</div>
    </div>
  );
}

function SwatchPicker({ value, onChange }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {SWATCHES.map(([color, bg]) => {
        const on = value?.color?.toLowerCase() === color.toLowerCase();
        return (
          <button
            key={color}
            type="button"
            title={color}
            onClick={() => onChange({ color, bg })}
            className={`h-7 w-7 rounded-md border-2 flex items-center justify-center transition ${on ? 'scale-110' : 'hover:scale-105'}`}
            style={{ background: bg, borderColor: on ? color : `${color}40` }}
          >
            <span className="h-3 w-3 rounded-sm" style={{ background: color }} />
          </button>
        );
      })}
    </div>
  );
}

export default function Departments() {
  const isDark = useDark();
  // Administrators can do everything; a staff member only what is ticked for them in the Permission Matrix.
  const { user } = useAuth() || {};
  const [canCreate, canEdit, canDelete] = ['create', 'edit', 'delete'].map((a) => hasAdminPageTick(user, 'can_view_departments', a));
  const { all, loaded } = useDepartments();
  const [busy, setBusy] = useState('');
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ name: '', full_name: '', color: SWATCHES[5][0], bg: SWATCHES[5][1] });
  const [editing, setEditing] = useState(null); // { code, name, full_name, color, bg }

  const active = useMemo(() => all.filter((d) => d.is_active !== false), [all]);
  const archived = useMemo(() => all.filter((d) => d.is_active === false), [all]);
  const customCount = all.filter((d) => !d.builtin).length;

  const reload = async () => {
    const res = await api.get('/departments', { params: { include_archived: true } });
    setDepartmentsCache(res.data.departments || []);
  };

  const run = async (key, fn, success) => {
    setBusy(key);
    try {
      await fn();
      await reload();
      if (success) toast.success(success);
      return true;
    } catch (err) {
      toast.error(errText(err, 'Could not save the change.'));
      return false;
    } finally {
      setBusy('');
    }
  };

  const create = async (e) => {
    e?.preventDefault();
    if (!draft.name.trim()) { toast.error('Give the department a short name.'); return; }
    const ok = await run('create', () => api.post('/departments', {
      name: draft.name.trim(), full_name: draft.full_name.trim() || undefined, color: draft.color, bg: draft.bg,
    }), `${draft.name.trim()} added — it now appears in every department list.`);
    if (ok) { setDraft({ name: '', full_name: '', color: SWATCHES[(customCount + 6) % SWATCHES.length][0], bg: SWATCHES[(customCount + 6) % SWATCHES.length][1] }); setAdding(false); }
  };

  const saveEdit = async () => {
    if (!editing?.name?.trim()) { toast.error('Name cannot be empty.'); return; }
    const ok = await run(`edit:${editing.code}`, () => api.patch(`/departments/${encodeURIComponent(editing.code)}`, {
      name: editing.name.trim(), full_name: editing.full_name.trim() || editing.name.trim(), color: editing.color, bg: editing.bg,
    }), 'Department updated everywhere.');
    if (ok) setEditing(null);
  };

  const setActive = (d, isActive) => run(
    `active:${d.code}`,
    () => api.patch(`/departments/${encodeURIComponent(d.code)}`, { is_active: isActive }),
    isActive ? `${d.name} restored.` : `${d.name} archived — hidden from pickers, existing records keep it.`,
  );

  const move = (index, delta) => {
    const target = index + delta;
    if (target < 0 || target >= active.length) return;
    const order = active.map((d) => d.code);
    [order[index], order[target]] = [order[target], order[index]];
    run('order', async () => {
      // Re-number only what changed position.
      await Promise.all(order.map((code, i) => (active[i]?.code !== code || Number(active[i]?.sort_order) !== i)
        ? api.patch(`/departments/${encodeURIComponent(code)}`, { sort_order: i })
        : null));
    });
  };

  const remove = async (d) => {
    try {
      const { data } = await api.get(`/departments/${encodeURIComponent(d.code)}/usage`);
      const usage = Object.entries(data?.usage || {});
      if (usage.length) {
        toast.error(`${d.name} is still used by ${usage.map(([k, n]) => `${n} ${k}`).join(', ')}. Archive it instead.`);
        return;
      }
    } catch { /* the delete call re-checks */ }
    if (!window.confirm(`Delete the ${d.name} department permanently? This cannot be undone.`)) return;
    run(`delete:${d.code}`, () => api.delete(`/departments/${encodeURIComponent(d.code)}`), `${d.name} deleted.`);
  };

  const card = isDark ? 'border-slate-700 bg-slate-800/40' : 'border-slate-200 bg-white';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';

  // A plain render function (not a component) so inputs keep focus while typing.
  const renderRow = (d, index, archivedRow = false) => {
    const isEditing = editing?.code === d.code;
    const rowBusy = busy.endsWith(`:${d.code}`);
    if (isEditing) {
      return (
        <div className={`border rounded-xl p-4 space-y-3 ${card}`} style={{ borderColor: `${editing.color}55` }}>
          <div className="grid gap-3 sm:grid-cols-[160px_minmax(0,1fr)]">
            <label className="space-y-1"><span className={`text-[10px] font-bold uppercase tracking-wider ${muted}`}>Short name</span>
              <Input value={editing.name} maxLength={24} onChange={(e) => setEditing((p) => ({ ...p, name: e.target.value }))} className="h-9" /></label>
            <label className="space-y-1"><span className={`text-[10px] font-bold uppercase tracking-wider ${muted}`}>Full name</span>
              <Input value={editing.full_name} maxLength={80} onChange={(e) => setEditing((p) => ({ ...p, full_name: e.target.value }))} className="h-9" /></label>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <SwatchPicker value={editing} onChange={(c) => setEditing((p) => ({ ...p, ...c }))} />
            <div className="flex items-center gap-2">
              <Chip dept={editing} small />
              <Button size="sm" variant="outline" onClick={() => setEditing(null)}><X className="h-3.5 w-3.5 mr-1" />Cancel</Button>
              <Button size="sm" onClick={saveEdit} disabled={rowBusy}>{rowBusy ? <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" /> : <Check className="h-3.5 w-3.5 mr-1" />}Save</Button>
            </div>
          </div>
        </div>
      );
    }
    return (
      <div className={`group flex flex-wrap items-center gap-3 border rounded-xl px-4 py-3 transition ${card} ${archivedRow ? 'opacity-75' : 'hover:shadow-sm'}`}>
        {!archivedRow && canEdit && (
          <div className="flex flex-col -my-1">
            <button type="button" aria-label={`Move ${d.name} up`} disabled={index === 0 || !!busy} onClick={() => move(index, -1)} className={`p-0.5 rounded ${muted} hover:text-slate-900 disabled:opacity-25`}><ArrowUp className="h-3.5 w-3.5" /></button>
            <button type="button" aria-label={`Move ${d.name} down`} disabled={index === active.length - 1 || !!busy} onClick={() => move(index, 1)} className={`p-0.5 rounded ${muted} hover:text-slate-900 disabled:opacity-25`}><ArrowDown className="h-3.5 w-3.5" /></button>
          </div>
        )}
        <Chip dept={d} />
        <div className="min-w-0 flex-1">
          <div className={`text-sm font-semibold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{d.full_name || d.name}</div>
          <div className={`text-[11px] ${muted}`}>
            <span className={`mr-2 inline-flex items-center rounded px-1.5 py-px text-[10px] font-bold ${d.builtin ? 'bg-slate-100 text-slate-600' : 'bg-violet-50 text-violet-700'}`}>{d.builtin ? 'Built-in' : 'Custom'}</span>
            code <code className="font-mono">{d.code}</code> · task key <code className="font-mono">{d.task_key}</code>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          {!canEdit ? null : archivedRow ? (
            <Button size="sm" variant="outline" disabled={rowBusy} onClick={() => setActive(d, true)} className="h-8"><ArchiveRestore className="h-3.5 w-3.5 mr-1" />Restore</Button>
          ) : (
            <>
              <Button size="sm" variant="ghost" className="h-8" onClick={() => setEditing({ code: d.code, name: d.name || '', full_name: d.full_name || '', color: d.color, bg: d.bg })}><Pencil className="h-3.5 w-3.5 mr-1" />Edit</Button>
              <Button size="sm" variant="ghost" className="h-8 text-amber-700 hover:bg-amber-50" disabled={rowBusy || active.length <= 1} onClick={() => setActive(d, false)} title="Hide from every department list; existing records keep it"><Archive className="h-3.5 w-3.5 mr-1" />Archive</Button>
            </>
          )}
          {canDelete && !d.builtin && (
            <Button size="sm" variant="ghost" className="h-8 text-red-600 hover:bg-red-50" disabled={rowBusy} onClick={() => remove(d)} title="Delete (only when nothing uses it)"><Trash2 className="h-3.5 w-3.5" /></Button>
          )}
          {rowBusy && <Loader2 className={`h-4 w-4 animate-spin ${muted}`} />}
        </div>
      </div>
    );
  };

  return (
    <PageShell>
      <PageBanner
        icon={Layers}
        eyebrow="Admin"
        title="Departments"
        subtitle="One list for staff, tasks, to-dos, due dates, the password vault, contact details and the client portal. Changes apply everywhere at once."
      />

      <StatRow columns={3} items={[
        { icon: Layers, label: 'Active departments', value: active.length, color: '#1F6FB2' },
        { icon: Sparkles, label: 'Custom departments', value: customCount, color: '#7C3AED' },
        { icon: Archive, label: 'Archived', value: archived.length, color: '#B45309' },
      ]} />

      <Card
        isDark={isDark}
        icon={Building2}
        title="Active departments"
        badge={active.length}
        description="These appear, in this order, wherever a department is picked. Use the arrows to re-order."
        actions={canCreate && !adding && <Button onClick={() => setAdding(true)} className="h-9"><Plus className="h-4 w-4 mr-1.5" />Add department</Button>}
      >
        {adding && (
          <form onSubmit={create} className={`mb-4 border rounded-xl p-4 space-y-3 ${isDark ? 'border-blue-900 bg-blue-950/30' : 'border-blue-200 bg-blue-50/50'}`}>
            <div className="grid gap-3 sm:grid-cols-[180px_minmax(0,1fr)]">
              <label className="space-y-1"><span className={`text-[10px] font-bold uppercase tracking-wider ${muted}`}>Short name *</span>
                <Input autoFocus value={draft.name} maxLength={24} placeholder="e.g. LEGAL" onChange={(e) => setDraft((p) => ({ ...p, name: e.target.value }))} className="h-9 bg-white" /></label>
              <label className="space-y-1"><span className={`text-[10px] font-bold uppercase tracking-wider ${muted}`}>Full name</span>
                <Input value={draft.full_name} maxLength={80} placeholder="e.g. Legal & Secretarial" onChange={(e) => setDraft((p) => ({ ...p, full_name: e.target.value }))} className="h-9 bg-white" /></label>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <SwatchPicker value={draft} onChange={(c) => setDraft((p) => ({ ...p, ...c }))} />
                {draft.name.trim() && <Chip dept={{ ...draft, name: draft.name.trim() }} small />}
              </div>
              <div className="flex gap-2">
                <Button type="button" variant="outline" size="sm" onClick={() => setAdding(false)}>Cancel</Button>
                <Button type="submit" size="sm" disabled={busy === 'create'}>{busy === 'create' ? <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" /> : <Plus className="h-3.5 w-3.5 mr-1" />}Add</Button>
              </div>
            </div>
          </form>
        )}
        {!loaded && !all.length ? (
          <div className="py-10 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
        ) : (
          <div className="space-y-2">
            {active.map((d, i) => <React.Fragment key={d.code}>{renderRow(d, i)}</React.Fragment>)}
          </div>
        )}
      </Card>

      <Card isDark={isDark} icon={Archive} title="Archived" badge={archived.length} color="#B45309"
        description="Archived departments are hidden from every picker. Staff, tasks and other records that already use them keep the value and still show its name. Restore one at any time.">
        {archived.length ? (
          <div className="space-y-2">{archived.map((d, i) => <React.Fragment key={d.code}>{renderRow(d, i, true)}</React.Fragment>)}</div>
        ) : (
          <EmptyState icon={Archive} title="Nothing archived" hint="Archive a department you don't use and it disappears from all department lists." />
        )}
      </Card>

      <GuidanceNote icon={Layers}>
        Built-in departments can be renamed, recoloured, re-ordered and archived. Custom departments can also be deleted while
        no staff member, task, to-do, due date or vault entry uses them.
        {' '}<button type="button" className="underline" onClick={() => refreshDepartments({ force: true })}>Refresh</button>
      </GuidanceNote>
    </PageShell>
  );
}
