import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Camera, Check, Download, Loader2, Lock, RefreshCw, RotateCcw, Trash2, Zap } from 'lucide-react';
import { toast } from 'sonner';
import api, { getErrorMessage } from '@/lib/api';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const REPORTS = [
  ['activity', 'Applications used'],
  ['browser', 'Websites'],
  ['productivity', 'Productivity'],
  ['dsc', 'DSC tokens'],
  ['usb', 'USB devices'],
  ['agents', 'Computers'],
  ['commands', 'Remote commands'],
  ['consents', 'Staff consent'],
];

const field = 'h-9 w-full border border-slate-300 bg-white px-2 text-sm dark:border-slate-600 dark:bg-slate-900';
const btn = 'inline-flex h-9 items-center gap-1.5 border px-3 text-sm font-medium disabled:opacity-50';
const primary = `${btn} border-[#0D3B66] bg-[#0D3B66] text-white hover:bg-[#0a2f52]`;
const outline = `${btn} border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100`;

function Tick({ checked, onChange, label, hint }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-sm">
      <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[#0D3B66]" checked={!!checked} onChange={(e) => onChange(e.target.checked)} />
      <span>{label}{hint ? <span className="block text-xs text-slate-500">{hint}</span> : null}</span>
    </label>
  );
}

function NewTag() {
  return <span className="ml-1.5 bg-amber-100 px-1.5 py-px text-[10px] font-extrabold text-amber-800">NEW</span>;
}

function Card({ title, right, children }) {
  return (
    <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2 bg-[#0D3B66] px-4 py-2.5 text-white">
        <p className="text-sm font-semibold">{title}</p>
        {right}
      </div>
      <div className="p-4">{children}</div>
    </div>
  );
}

const toList = (text) => String(text || '').split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

/** Firm-wide rules, with an override per employee. */
function RulesEditor({ people }) {
  const [scope, setScope] = useState('default');
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.get('/desktop/policies');
      setData(res.data);
    } catch (e) { toast.error(getErrorMessage(e)); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const overrides = useMemo(() => {
    const out = {};
    (data?.users || []).forEach((u) => { out[u.user_id] = u.values; });
    return out;
  }, [data]);

  useEffect(() => {
    if (!data) return;
    const base = { ...data.defaults, ...(data.company || {}) };
    const merged = scope === 'default' ? base : { ...base, ...(overrides[scope] || {}) };
    setForm({ ...merged, productive_apps: (merged.productive_apps || []).join(', '), unproductive_apps: (merged.unproductive_apps || []).join(', ') });
  }, [data, scope, overrides]);

  if (!form) return <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />Loading rules…</p>;
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const num = (k) => (e) => set(k, e.target.value === '' ? '' : Number(e.target.value));

  const save = async () => {
    setSaving(true);
    try {
      const body = { ...form, productive_apps: toList(form.productive_apps), unproductive_apps: toList(form.unproductive_apps) };
      Object.keys(body).forEach((k) => { if (body[k] === '') delete body[k]; });
      if (scope !== 'default') {
        // Only what differs from the firm rules becomes this employee's own rule, so later firm changes still apply to the rest.
        const base = { ...data.defaults, ...(data.company || {}) };
        Object.keys(body).forEach((k) => { if (JSON.stringify(body[k]) === JSON.stringify(base[k])) delete body[k]; });
      }
      await api.put(`/desktop/policies/${encodeURIComponent(scope)}`, body);
      toast.success(scope === 'default' ? 'Rules saved for everyone without their own rules.' : 'Rules saved for this employee.');
      load();
    } catch (e) { toast.error(getErrorMessage(e)); } finally { setSaving(false); }
  };
  const reset = async () => {
    try { await api.delete(`/desktop/policies/${encodeURIComponent(scope)}`); toast.success('This employee now follows the firm rules.'); load(); }
    catch (e) { toast.error(getErrorMessage(e)); }
  };
  const toggleDay = (i) => set('work_days', form.work_days.includes(i) ? form.work_days.filter((d) => d !== i) : [...form.work_days, i].sort());

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-[220px] text-sm">
          <span className="mb-1 block text-xs font-medium text-slate-500">Rules for</span>
          <select className={field} value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="default">Everyone (firm default)</option>
            {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}{overrides[p.user_id] ? ' (own rules)' : ''}</option>)}
          </select>
        </label>
        {scope !== 'default' && overrides[scope] ? (
          <button type="button" className={outline} onClick={reset}><RotateCcw className="h-4 w-4" />Use firm rules</button>
        ) : null}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">What to track</p>
          <Tick checked={form.track_activity} onChange={(v) => set('track_activity', v)} label="Applications used and idle time" />
          <Tick checked={form.track_browser} onChange={(v) => set('track_browser', v)} label="Websites visited" />
          <Tick checked={form.track_usb} onChange={(v) => set('track_usb', v)} label="USB, DSC and smart-card devices" />
          <Tick checked={form.track_files} onChange={(v) => set('track_files', v)} label={<>Folders and files <NewTag /></>}
            hint="Created, changed, deleted, copied to a USB drive or a cloud folder. Names and places only, never what is inside a file." />
          <Tick checked={form.track_security} onChange={(v) => set('track_security', v)} label={<>Printing, antivirus, VPN and new software <NewTag /></>}
            hint="Print jobs, antivirus switched off, a VPN connected, programs installed." />
          <Tick checked={form.track_titles} onChange={(v) => set('track_titles', v)} label={<>Window titles <NewTag /></>}
            hint={'Shows which document or Tally company was open (for example "Tally Prime - Sharma Traders"). Leave off to record only the program name.'} />
          <Tick checked={form.allow_remote_lock} onChange={(v) => set('allow_remote_lock', v)} label="Allow remote lock of this computer" />
          <label className="block text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">Count as idle after (seconds)</span>
            <input type="number" min={15} max={3600} className={field} value={form.idle_threshold_sec} onChange={num('idle_threshold_sec')} />
          </label>
        </div>

        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Work hours</p>
          <Tick checked={form.work_hours_only} onChange={(v) => set('work_hours_only', v)} label="Track only during work hours" hint="Outside these hours nothing is recorded." />
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">From</span>
              <input type="time" className={field} value={form.work_start} onChange={(e) => set('work_start', e.target.value)} /></label>
            <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">To</span>
              <input type="time" className={field} value={form.work_end} onChange={(e) => set('work_end', e.target.value)} /></label>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {DAYS.map((d, i) => (
              <button key={d} type="button" onClick={() => toggleDay(i)}
                className={`h-8 w-11 border text-xs font-medium ${form.work_days.includes(i) ? 'border-[#0D3B66] bg-[#0D3B66] text-white' : 'border-slate-300 bg-white text-slate-600 dark:border-slate-600 dark:bg-slate-900'}`}>{d}</button>
            ))}
          </div>
        </div>

        <div className="space-y-3 md:col-span-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Screenshots (needs the employee's consent)</p>
          <Tick checked={form.screenshots_enabled} onChange={(v) => set('screenshots_enabled', v)}
            label="Take screenshots" hint="The employee sees a consent page first, and a notice every time a screenshot is taken. Nothing is taken while the computer is idle." />
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">Every (minutes)</span>
              <input type="number" min={5} max={240} className={field} value={form.screenshot_interval_min} onChange={num('screenshot_interval_min')} /></label>
            <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">Keep for (days)</span>
              <input type="number" min={1} max={365} className={field} value={form.retention_days} onChange={num('retention_days')} /></label>
          </div>
        </div>

        <div className="grid gap-3 md:col-span-2 sm:grid-cols-2">
          <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">Productive applications (comma separated)</span>
            <textarea rows={2} className={`${field} h-auto py-1.5`} value={form.productive_apps} onChange={(e) => set('productive_apps', e.target.value)} placeholder="tally, excel, outlook" /></label>
          <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">Unproductive applications (comma separated)</span>
            <textarea rows={2} className={`${field} h-auto py-1.5`} value={form.unproductive_apps} onChange={(e) => set('unproductive_apps', e.target.value)} placeholder="netflix, steam" /></label>
        </div>
      </div>

      <button type="button" className={primary} onClick={save} disabled={saving}>
        {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}Save rules
      </button>
    </div>
  );
}

function ComputerCommands({ devices }) {
  const [busy, setBusy] = useState('');
  const send = async (device, type, doneText) => {
    setBusy(`${device.id}:${type}`);
    try {
      await api.post('/desktop/commands', { agent_id: device.agent_id, type });
      toast.success(`${doneText} The computer picks it up within about 15 seconds.`);
    } catch (e) { toast.error(getErrorMessage(e)); } finally { setBusy(''); }
  };
  if (!devices.length) return <p className="text-sm text-slate-500">No connected computer yet.</p>;
  return (
    <ul className="divide-y divide-slate-100 dark:divide-slate-800">
      {devices.map((d) => (
        <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
          <div className="min-w-0">
            <p className="break-words text-sm font-semibold">{d.machine_name}</p>
            <p className="text-xs text-slate-500">{d.user_name || ''}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={outline} disabled={!d.agent_id || !!busy} onClick={() => send(d, 'sync_now', 'Sync requested.')}>
              {busy === `${d.id}:sync_now` ? <Loader2 className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}Sync now
            </button>
            <button type="button" className={outline} disabled={!d.agent_id || !!busy} onClick={() => send(d, 'screenshot_now', 'Screenshot requested.')}>
              <Camera className="h-4 w-4" />Screenshot now
            </button>
            <button type="button" className={`${outline} border-rose-200 text-rose-700`} disabled={!d.agent_id || !!busy}
              onClick={() => { if (window.confirm(`Lock ${d.machine_name} now? ${d.user_name || 'The user'} will need to sign in again.`)) send(d, 'lock', 'Lock requested.'); }}>
              <Lock className="h-4 w-4" />Lock
            </button>
          </div>
        </li>
      ))}
    </ul>
  );
}

function ReportExport() {
  const [type, setType] = useState('activity');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [busy, setBusy] = useState('');
  const download = async (format) => {
    setBusy(format);
    try {
      const res = await api.get(`/desktop/export/${type}`, { params: { format, from: from || undefined, to: to || undefined }, responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url; a.download = `agent-${type}.${format}`; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) { toast.error('Could not download the report.'); } finally { setBusy(''); }
  };
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="min-w-[200px] text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">Report</span>
        <select className={field} value={type} onChange={(e) => setType(e.target.value)}>{REPORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">From</span><input type="date" className={field} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
      <label className="text-sm"><span className="mb-1 block text-xs font-medium text-slate-500">To</span><input type="date" className={field} value={to} onChange={(e) => setTo(e.target.value)} /></label>
      <button type="button" className={primary} disabled={!!busy} onClick={() => download('xlsx')}>
        {busy === 'xlsx' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}Excel
      </button>
      <button type="button" className={outline} disabled={!!busy} onClick={() => download('csv')}><Download className="h-4 w-4" />CSV</button>
    </div>
  );
}

function Screenshots() {
  const [items, setItems] = useState(null);
  const [urls, setUrls] = useState({});
  const load = useCallback(async () => {
    try {
      const res = await api.get('/desktop/screenshots', { params: { limit: 24 } });
      const list = res.data?.screenshots || [];
      setItems(list);
      const next = {};
      await Promise.all(list.map(async (s) => {
        try { const r = await api.get(`/desktop/screenshots/${s.id}/image`, { responseType: 'blob' }); next[s.id] = URL.createObjectURL(r.data); } catch { /* skip */ }
      }));
      setUrls((old) => { Object.values(old).forEach((u) => URL.revokeObjectURL(u)); return next; });
    } catch (e) { setItems([]); }
  }, []);
  useEffect(() => { load(); return () => setUrls((old) => { Object.values(old).forEach((u) => URL.revokeObjectURL(u)); return {}; }); }, [load]);
  const remove = async (id) => {
    try { await api.delete(`/desktop/screenshots/${id}`); setItems((l) => l.filter((x) => x.id !== id)); } catch (e) { toast.error(getErrorMessage(e)); }
  };
  if (items === null) return <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;
  if (!items.length) return <p className="text-sm text-slate-500">No screenshots yet. They appear here once screenshots are switched on and the employee has accepted the consent notice.</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {items.map((s) => (
        <div key={s.id} className="border border-slate-200 dark:border-slate-700">
          {urls[s.id] ? <a href={urls[s.id]} target="_blank" rel="noreferrer"><img src={urls[s.id]} alt="" className="aspect-video w-full object-cover" /></a> : <div className="aspect-video bg-slate-100" />}
          <div className="flex items-center justify-between gap-2 px-2 py-1.5 text-xs">
            <span className="min-w-0 truncate" title={s.machine_name}>{s.machine_name} · {s.captured_at ? new Date(s.captured_at).toLocaleString() : ''}</span>
            <button type="button" aria-label="Delete screenshot" onClick={() => remove(s.id)} className="text-rose-600"><Trash2 className="h-4 w-4" /></button>
          </div>
        </div>
      ))}
    </div>
  );
}

function ConsentList() {
  const [rows, setRows] = useState(null);
  useEffect(() => { api.get('/desktop/consents').then((r) => setRows(r.data?.consents || [])).catch(() => setRows([])); }, []);
  if (rows === null) return null;
  if (!rows.length) return <p className="text-sm text-slate-500">Nobody has responded to the consent notice yet.</p>;
  return (
    <table className="w-full text-left text-sm">
      <thead><tr className="border-b text-xs text-slate-500"><th className="py-1.5">Employee</th><th>Computer</th><th>Accepted</th><th>Status</th></tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.id || c.user_id} className="border-b border-slate-100">
          <td className="py-1.5">{c.user_name || c.user_id}</td><td>{c.machine_name || '-'}</td>
          <td>{c.accepted_at ? new Date(c.accepted_at).toLocaleString() : '-'}</td>
          <td className={c.withdrawn_at ? 'text-rose-600' : 'text-emerald-700'}>{c.withdrawn_at ? 'Withdrawn' : 'Accepted'}</td>
        </tr>))}</tbody>
    </table>
  );
}

export default function AgentAdminPanel({ devices }) {
  const people = useMemo(() => {
    const seen = new Map();
    devices.forEach((d) => { if (d.user_id && !seen.has(d.user_id)) seen.set(d.user_id, { user_id: d.user_id, name: d.user_name || d.os_user || d.user_id }); });
    return [...seen.values()];
  }, [devices]);

  return (
    <div className="space-y-5">
      <Card title="Rules for each employee"><RulesEditor people={people} /></Card>
      <Card title="Computers: lock, sync, screenshot"><ComputerCommands devices={devices} /></Card>
      <Card title="Staff consent"><ConsentList /></Card>
      <Card title="Screenshots"><Screenshots /></Card>
      <Card title="Download agent reports"><ReportExport /></Card>
    </div>
  );
}
