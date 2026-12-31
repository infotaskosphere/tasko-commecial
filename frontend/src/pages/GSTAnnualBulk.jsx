/**
 * Bulk GSTR-9 / 9C for CA firms: batches of client returns for one FY, one ZIP routed by GSTIN,
 * background processing and a status board with coverage, figures, risk, status and assignee.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { saveAs } from 'file-saver';
import { toast } from 'sonner';
import {
  AlertTriangle, ArrowLeft, Briefcase, CheckCircle2, ChevronRight, FileSpreadsheet, FolderInput, Globe, Loader2, Play,
  Plus, Search, Trash2, Users, X,
} from 'lucide-react';
import api from '@/lib/api';
import { oneByOne, whatFailed } from '@/lib/oneByOne';
import { sendWhenBack } from '@/lib/serverWait';

const compact = { minHeight: 0, height: 30 };
const card = 'bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap';
const btnPrimary = `${btn} bg-indigo-600 hover:bg-indigo-700 text-white`;
const btnGhost = `${btn} border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`;
const th = 'px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500 text-left whitespace-nowrap';
const td = 'px-2.5 py-2 text-xs text-slate-700 dark:text-slate-200 whitespace-nowrap';
const inp = 'w-full px-3 text-sm rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40';
const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const crore = (v) => { const n = Number(v || 0); const a = Math.abs(n); const s = n < -0.5 ? '−' : ''; return a >= 1e7 ? `${s}₹${(a / 1e7).toFixed(2)} Cr` : a >= 1e5 ? `${s}₹${(a / 1e5).toFixed(2)} L` : `${s}₹${a.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`; };
/** What each file of an upload brought, as one summary. */
const together = (parts) => {
  const routed = new Map();
  parts.flatMap((p) => p.routed || []).forEach((r) => {
    const had = routed.get(r.return_id);
    routed.set(r.return_id, had ? { ...had, ...Object.fromEntries(['files', 'added', 'duplicates', 'rejected', 'unknown'].map((k) => [k, (had[k] || 0) + (r[k] || 0)])) } : r);
  });
  return { routed: [...routed.values()], unmatched: parts.flatMap((p) => p.unmatched || []), unmatched_count: parts.reduce((n, p) => n + (p.unmatched_count || 0), 0) };
};
const err = (e, f) => { const d = e?.response?.data?.detail; return typeof d === 'string' ? d : d?.message || f; };
const SEV = { High: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300', Medium: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300', Low: 'bg-sky-50 text-sky-700 dark:bg-sky-500/10 dark:text-sky-300' };
const fyOptions = () => { const d = new Date(); const end = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1; return [0, 1, 2, 3, 4].map((i) => `${end - i - 1}-${String(end - i).slice(2)}`); };

function Bar({ n, label }) {
  const pct = (n / 12) * 100;
  return (
    <div className="flex items-center gap-1.5" title={`${label}: ${n} of 12 months`}>
      <span className="w-11 flex-shrink-0 text-[9px] font-semibold text-slate-400">{label}</span>
      <span className="w-14 h-1.5 rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden"><span className={`block h-full ${n >= 12 ? 'bg-emerald-500' : n ? 'bg-amber-400' : ''}`} style={{ width: `${pct}%` }} /></span>
      <span className="text-[9px] tabular-nums text-slate-500">{n}</span>
    </div>
  );
}

function NewBatch({ clients, onClose, onCreated }) {
  const fys = useMemo(fyOptions, []);
  const [fy, setFy] = useState(fys[0]);
  const [name, setName] = useState('');
  const [q, setQ] = useState('');
  const [picked, setPicked] = useState({});
  const [extra, setExtra] = useState('');
  const [busy, setBusy] = useState(false);
  const withGstin = clients.filter((c) => GSTIN_RE.test(String(c.gstin || '').toUpperCase()));
  const shown = withGstin.filter((c) => !q.trim() || `${c.company_name} ${c.gstin}`.toLowerCase().includes(q.toLowerCase()));
  const manual = extra.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const [g, ...rest] = l.split(/[,\t]/);
    return { gstin: (g || '').trim().toUpperCase(), legal_name: rest.join(',').trim() };
  });
  const chosen = [...withGstin.filter((c) => picked[c.id]).map((c) => ({ gstin: c.gstin.toUpperCase(), legal_name: c.company_name, client_id: c.id })), ...manual];
  const create = async () => {
    setBusy(true);
    try {
      const { data } = await api.post('/gst-annual/batches', { name, fy, clients: chosen });
      toast.success(`${data.created} new and ${data.reused} existing returns in the batch${data.errors.length ? ` · ${data.errors.length} skipped` : ''}`);
      onCreated(data.id);
    } catch (e) { toast.error(err(e, 'Could not create the batch')); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={onClose}>
      <div className={`${card} w-full max-w-2xl max-h-[88vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center"><h3 className="text-sm font-semibold">New bulk batch</h3><button className="ml-auto p-1" onClick={onClose}><X className="h-4 w-4 text-slate-400" /></button></div>
        <div className="p-5 overflow-auto space-y-4">
          <div className="grid tablet:grid-cols-2 gap-3">
            <label className="block"><span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Batch name</span><input style={compact} className={`${inp} mt-1`} placeholder={`GSTR-9 FY ${fy}`} value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="block"><span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Financial year</span>
              <select style={compact} className={`${inp} mt-1`} value={fy} onChange={(e) => setFy(e.target.value)}>{fys.map((f) => <option key={f} value={f}>FY {f}</option>)}</select></label>
          </div>
          <div>
            <div className="flex items-center gap-2 mb-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Clients with a GSTIN ({withGstin.length})</span>
              <div className="relative ml-auto"><Search className="h-3.5 w-3.5 absolute left-2.5 top-2 text-slate-400" />
                <input style={{ minHeight: 0, height: 28 }} className="pl-8 pr-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 w-48" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} /></div>
              <button className="text-[11px] font-semibold text-indigo-600" onClick={() => setPicked(Object.fromEntries(shown.map((c) => [c.id, true])))}>Select all</button>
            </div>
            <div className="max-h-56 overflow-auto border border-slate-200 dark:border-slate-700 rounded-lg divide-y divide-slate-100 dark:divide-slate-700">
              {shown.length === 0 ? <p className="p-4 text-xs text-slate-500">No clients with a GSTIN. Add them below instead.</p> : shown.map((c) => (
                <label key={c.id} className="flex items-center gap-2 px-3 py-2 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-700/40">
                  <input type="checkbox" checked={!!picked[c.id]} onChange={(e) => setPicked((p) => ({ ...p, [c.id]: e.target.checked }))} />
                  <span className="font-medium">{c.company_name}</span><span className="ml-auto font-mono text-[10px] text-slate-400">{c.gstin}</span>
                </label>
              ))}
            </div>
          </div>
          <label className="block"><span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Or paste GSTINs — one per line, optionally “GSTIN, Name”</span>
            <textarea rows={3} style={{ minHeight: 0 }} className={`${inp} mt-1 py-2 font-mono text-xs`} value={extra} onChange={(e) => setExtra(e.target.value)} placeholder={'24AAACX1234B1Z2, Alpha Textiles\n27AAACY5678C1Z3'} /></label>
        </div>
        <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-700 flex items-center gap-2">
          <span className="text-xs text-slate-500">{chosen.length} client(s)</span>
          <button className={`${btnGhost} ml-auto`} onClick={onClose}>Cancel</button>
          <button className={btnPrimary} disabled={!chosen.length || busy} onClick={create}>{busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Create batch</button>
        </div>
      </div>
    </div>
  );
}

function Board({ bid, onBack, onOpen, onOpenConnect }) {
  const [d, setD] = useState(null);
  const [users, setUsers] = useState([]);
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState('');
  const [upload, setUpload] = useState(null);
  const fileRef = useRef(null);
  const load = useCallback(() => api.get(`/gst-annual/batches/${bid}`).then((r) => setD(r.data)).catch((e) => { toast.error(err(e, 'Could not load the batch')); onBack(); }), [bid, onBack]);
  useEffect(() => { load(); api.get('/users').then((r) => setUsers(Array.isArray(r.data) ? r.data : r.data?.users || [])).catch(() => {}); }, [load]);
  const job = d?.batch?.job;
  useEffect(() => {
    if (job?.state !== 'running') return undefined;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [job?.state, load]);

  if (!d) return <div className={`${card} p-12 flex justify-center`}><Loader2 className="h-5 w-5 animate-spin text-indigo-500" /></div>;
  const rows = d.rows.filter((r) => (!status || r.status === status) && (!q.trim() || `${r.legal_name} ${r.gstin} ${r.assignee_name || ''}`.toLowerCase().includes(q.toLowerCase())));
  const complete = d.rows.filter((r) => r.coverage.gstr1 >= 12 && r.coverage.gstr3b >= 12).length;
  const kpis = [['Clients', d.rows.length, Users], ['Returns complete', `${complete}/${d.rows.length}`, CheckCircle2], ['Computed', d.rows.filter((r) => r.snapshot).length, Play],
    ['High risk', d.rows.filter((r) => r.snapshot?.risk_level === 'High').length, AlertTriangle], ['Filed', d.rows.filter((r) => r.status === 'Filed').length, Briefcase]];

  const doUpload = async (files) => {
    if (!files?.length) return;
    setBusy('upload');
    try {
      const { results, failed } = await oneByOne(files, async (f) => {
        const fd = new FormData();
        fd.append('files', f);
        return (await sendWhenBack(() => api.post(`/gst-annual/batches/${bid}/upload`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 900000 }))).data;
      });
      setUpload(together(results));
      if (failed.length) toast.error(whatFailed(failed, (e) => err(e, 'upload failed')), { duration: 10000 });
      load();
    } catch (e) { toast.error(err(e, 'Upload failed')); } finally { setBusy(''); if (fileRef.current) fileRef.current.value = ''; }
  };
  const process = async () => {
    setBusy('process');
    try { await api.post(`/gst-annual/batches/${bid}/process`, { draft_reasons: true }); toast.success('Processing started — you can keep working'); setTimeout(load, 800); } catch (e) { toast.error(err(e, 'Could not start')); } finally { setBusy(''); }
  };
  const exportXlsx = async () => {
    setBusy('export');
    try { const r = await api.get(`/gst-annual/batches/${bid}/export.xlsx`, { responseType: 'blob' }); saveAs(r.data, `${d.batch.name.replace(/\W+/g, '_')}_board.xlsx`); } finally { setBusy(''); }
  };
  const patch = async (rid, body) => { await api.patch(`/gst-annual/returns/${rid}`, body); load(); };

  return (
    <div className="space-y-4">
      <div className={`${card} p-4 flex flex-wrap items-center gap-3`}>
        <button className={btnGhost} onClick={onBack}><ArrowLeft className="h-3.5 w-3.5" />Batches</button>
        <div className="min-w-0"><h3 className="text-[15px] font-semibold text-slate-900 dark:text-white truncate">{d.batch.name}</h3><p className="text-[11px] text-slate-500">FY {d.batch.fy} · {d.rows.length} clients</p></div>
        <div className="ml-auto flex flex-wrap gap-2">
          <input ref={fileRef} type="file" multiple accept=".zip,.rar,.7z,.json,.xlsx,.xls,.xlsm,.csv,.pdf" className="hidden" onChange={(e) => doUpload(e.target.files)} />
          <button className={btnGhost} disabled={!!busy} onClick={() => fileRef.current?.click()}>{busy === 'upload' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FolderInput className="h-3.5 w-3.5" />}Upload ZIP / RAR</button>
          {onOpenConnect && <button className={btnGhost} onClick={onOpenConnect}><Globe className="h-3.5 w-3.5" />Portal Connect</button>}
          <button className={btnGhost} disabled={!!busy} onClick={exportXlsx}>{busy === 'export' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileSpreadsheet className="h-3.5 w-3.5" />}Excel</button>
          <button className={btnPrimary} disabled={!!busy || job?.state === 'running'} onClick={process}>{job?.state === 'running' || busy === 'process' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}Process all</button>
        </div>
      </div>

      {job && (
        <div className={`${card} px-4 py-3`}>
          <div className="flex items-center justify-between text-xs mb-1.5">
            <span className="font-semibold">{job.state === 'running' ? `Processing ${job.current || '…'}` : `Last run finished ${new Date(job.finished_at).toLocaleString('en-IN')}`}</span>
            <span className="tabular-nums text-slate-500">{job.done}/{job.total}{job.errors?.length ? ` · ${job.errors.length} skipped` : ''}</span>
          </div>
          <div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden"><div className="h-full bg-indigo-500 transition-all" style={{ width: `${(job.done / Math.max(1, job.total)) * 100}%` }} /></div>
          {job.state !== 'running' && job.errors?.length > 0 && <p className="text-[11px] text-slate-500 mt-1.5">{job.errors.slice(0, 3).map((e) => `${e.name}: ${e.error}`).join(' · ')}</p>}
        </div>
      )}

      <div className="grid grid-cols-2 tablet-md:grid-cols-5 gap-3">
        {kpis.map(([l, v, Icon]) => (
          <div key={l} className={`${card} px-4 py-3`}><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 flex items-center gap-1"><Icon className="h-3 w-3" />{l}</p><p className="text-lg font-bold mt-0.5 tabular-nums text-slate-900 dark:text-white">{v}</p></div>
        ))}
      </div>

      <div className={`${card} overflow-hidden`}>
        <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-2">
          <div className="relative"><Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input style={compact} className="pl-8 pr-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-56" placeholder="Client, GSTIN or assignee" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          {['', 'Draft', 'In review', 'Reviewed', 'Filed'].map((s) => (
            <button key={s} onClick={() => setStatus(s)} className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${status === s ? 'bg-slate-900 border-slate-900 text-white dark:bg-white dark:text-slate-900' : 'border-slate-200 dark:border-slate-600 text-slate-500'}`}>{s || 'All'}</button>
          ))}
          <span className="ml-auto text-[11px] text-slate-400">ZIP / RAR tip: one folder per client named with its GSTIN — portal JSON, PDF and 2B Excel are also routed by the GSTIN inside them.</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-slate-50/80 dark:bg-slate-900/40"><tr>
              <th className={th}>Client</th><th className={th}>Portal returns</th><th className={th}>Books &amp; FS</th>
              <th className={`${th} text-right`}>Turnover</th><th className={`${th} text-right`}>Tax</th><th className={`${th} text-right`}>5R gap</th>
              <th className={th}>Risk</th><th className={th}>Open items</th><th className={th}>Status</th><th className={th}>Assignee</th><th className={th} />
            </tr></thead>
            <tbody>
              {rows.map((r) => {
                const s = r.snapshot || {};
                const c = r.coverage;
                return (
                  <tr key={r.id} className="border-t border-slate-100 dark:border-slate-700/60 hover:bg-slate-50/60 dark:hover:bg-slate-700/20">
                    <td className={`${td} min-w-[190px]`}><span className="block font-semibold whitespace-normal">{r.legal_name || '—'}</span><span className="block font-mono text-[10px] text-slate-400">{r.gstin}</span><span className="block text-[10px] text-slate-400">{r.state}</span></td>
                    <td className={`${td} min-w-[150px]`}><div className="space-y-0.5"><Bar n={c.gstr1} label="GSTR-1" /><Bar n={c.gstr3b} label="3B" /><Bar n={c.gstr2b} label="2B" /></div></td>
                    <td className={td}><div className="flex flex-wrap gap-1 max-w-[150px]">{[['sales', 'Sales'], ['purchases', 'Purch.'], ['tb', 'TB'], ['far', 'FAR'], ['fs', 'FS']].map(([k, l]) => (
                      <span key={k} className={`px-1.5 py-0.5 rounded text-[9px] font-semibold ${c[k] ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' : 'bg-slate-100 text-slate-400 dark:bg-slate-700'}`}>{l}</span>))}</div></td>
                    <td className={`${td} text-right tabular-nums`}>{s.turnover != null ? crore(s.turnover) : '—'}</td>
                    <td className={`${td} text-right tabular-nums`}>{s.tax_payable != null ? crore(s.tax_payable) : '—'}</td>
                    <td className={`${td} text-right tabular-nums ${Math.abs(s.unreconciled_turnover || 0) >= 1 ? 'text-amber-600 font-semibold' : ''}`}>{s.unreconciled_turnover != null ? crore(s.unreconciled_turnover) : '—'}</td>
                    <td className={td}>{s.risk_level ? <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${SEV[s.risk_level]}`}>{s.risk_level} · {s.risk_score}</span> : <span className="text-slate-300">—</span>}</td>
                    <td className={`${td} text-[11px] text-slate-500 whitespace-normal min-w-[150px]`}>{s.computed_at ? <>
                      {(s.reasons_pending || []).length ? <div className="text-amber-600">Reasons: T{s.reasons_pending.join(', T')}</div> : <div className="text-emerald-600">Reasons done</div>}
                      {s.suppliers_to_chase ? <div>{s.suppliers_to_chase} supplier(s) to chase</div> : null}
                      {s.errors ? <div className="text-rose-600">{s.errors} validation error(s)</div> : null}</> : 'Not computed'}</td>
                    <td className={td}>
                      <select style={{ minHeight: 0, height: 26 }} className="text-[11px] rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 px-1" value={r.status} onChange={(e) => patch(r.id, { status: e.target.value })}>
                        {['Draft', 'In review', 'Reviewed', 'Filed'].map((x) => <option key={x}>{x}</option>)}
                      </select>
                    </td>
                    <td className={td}>
                      <select style={{ minHeight: 0, height: 26 }} className="text-[11px] rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 px-1 max-w-[130px]" value={r.assignee_id || ''}
                        onChange={(e) => { const u = users.find((x) => String(x.id) === e.target.value); patch(r.id, { assignee_id: e.target.value || null, assignee_name: u?.full_name || u?.name || u?.email || '' }); }}>
                        <option value="">Unassigned</option>
                        {users.map((u) => <option key={u.id} value={u.id}>{u.full_name || u.name || u.email}</option>)}
                      </select>
                    </td>
                    <td className={td}><button className={btnGhost} onClick={() => onOpen(r.id)}>Open<ChevronRight className="h-3.5 w-3.5" /></button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {upload && (
        <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={() => setUpload(null)}>
          <div className={`${card} w-full max-w-lg p-5 max-h-[80vh] overflow-auto`} onMouseDown={(e) => e.stopPropagation()}>
            <h3 className="text-sm font-semibold mb-3">Files sorted to clients</h3>
            <ul className="space-y-1.5 text-xs">{upload.routed.map((r) => (
              <li key={r.return_id} className="flex gap-2"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 mt-px" /><span className="flex-1 font-medium">{r.name}</span>
                <span className="text-slate-500">{r.added} added{r.duplicates ? ` · ${r.duplicates} already there` : ''}{r.rejected ? ` · ${r.rejected} other GSTIN` : ''}{r.unknown ? ` · ${r.unknown} unreadable` : ''}</span></li>
            ))}</ul>
            {upload.unmatched_count > 0 && (
              <div className="mt-3 p-3 rounded-lg bg-amber-50 dark:bg-amber-500/10 text-xs text-amber-800 dark:text-amber-200">
                <p className="font-semibold">{upload.unmatched_count} file(s) could not be matched to a client</p>
                <p className="mt-1 font-mono text-[10px] break-all">{upload.unmatched.slice(0, 8).join(' · ')}</p>
                <p className="mt-1">Put each client's files in a folder named with its GSTIN, or upload them inside that client's return.</p>
              </div>
            )}
            <div className="mt-4 flex justify-end"><button className={btnPrimary} onClick={() => setUpload(null)}>Done</button></div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function AnnualBulk({ clients = [], onOpenReturn, onOpenConnect }) {
  const [list, setList] = useState(null);
  const [bid, setBid] = useState(null);
  const [creating, setCreating] = useState(false);
  const load = useCallback(() => api.get('/gst-annual/batches').then((r) => setList(r.data)).catch(() => setList([])), []);
  useEffect(() => { load(); }, [load]);
  const back = useCallback(() => { setBid(null); load(); }, [load]);
  if (bid) return <Board bid={bid} onBack={back} onOpen={onOpenReturn} onOpenConnect={onOpenConnect} />;
  const remove = async (id) => { await api.delete(`/gst-annual/batches/${id}`); toast.success('Batch removed — the returns are kept'); load(); };
  return (
    <div className="space-y-4">
      <div className={`${card} p-5 flex flex-wrap items-start gap-4`}>
        <div className="flex-1 min-w-[240px]">
          <h3 className="text-[15px] font-semibold text-slate-900 dark:text-white flex items-center gap-2"><Briefcase className="h-4 w-4 text-indigo-500" />Bulk preparation for your clients</h3>
          <p className="text-xs text-slate-500 mt-1 max-w-3xl">Set up GSTR-9 and 9C for many clients at once. Upload one ZIP with a folder per client GSTIN (or let the browser connector / GSP fill the portal returns), process all in the background, then work through the board by status and assignee.</p>
        </div>
        <button className={btnPrimary} onClick={() => setCreating(true)}><Plus className="h-3.5 w-3.5" />New batch</button>
      </div>
      {list === null ? <div className={`${card} p-10 flex justify-center`}><Loader2 className="h-5 w-5 animate-spin text-slate-400" /></div> : list.length === 0 ? (
        <div className={`${card} p-12 text-center`}>
          <div className="mx-auto h-12 w-12 rounded-2xl bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center mb-3"><Users className="h-6 w-6 text-indigo-500" /></div>
          <p className="text-sm font-medium">No batches yet</p>
          <p className="text-xs text-slate-500 mt-1">Pick clients from the client master, choose the year, and every return is set up in one go.</p>
          <button className={`${btnPrimary} mt-4`} onClick={() => setCreating(true)}><Plus className="h-3.5 w-3.5" />Create a batch</button>
        </div>
      ) : (
        <div className="grid tablet-md:grid-cols-2 xl:grid-cols-3 gap-3">
          {list.map((b) => (
            <div key={b.id} className={`${card} p-4 hover:shadow-md transition-shadow cursor-pointer`} onClick={() => setBid(b.id)}>
              <div className="flex items-start gap-2">
                <div className="flex-1 min-w-0"><p className="text-sm font-semibold truncate">{b.name}</p><p className="text-[11px] text-slate-500">FY {b.fy} · {b.count} clients</p></div>
                <button title="Remove batch" className="p-1 rounded hover:bg-rose-50" onClick={(e) => { e.stopPropagation(); remove(b.id); }}><Trash2 className="h-3.5 w-3.5 text-rose-400" /></button>
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                {[['Computed', b.computed], ['High risk', b.high_risk], ['Filed', b.filed]].map(([l, v]) => (
                  <div key={l} className="rounded-lg bg-slate-50 dark:bg-slate-900/40 py-2"><p className="text-base font-bold tabular-nums">{v}</p><p className="text-[10px] text-slate-500">{l}</p></div>
                ))}
              </div>
              <div className="mt-3 h-1.5 rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden"><div className="h-full bg-emerald-500" style={{ width: `${(b.filed / Math.max(1, b.count)) * 100}%` }} /></div>
              {b.job?.state === 'running' && <p className="text-[11px] text-indigo-600 mt-2 flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" />Processing {b.job.done}/{b.job.total}</p>}
            </div>
          ))}
        </div>
      )}
      {creating && <NewBatch clients={clients} onClose={() => setCreating(false)} onCreated={(id) => { setCreating(false); setBid(id); }} />}
    </div>
  );
}

