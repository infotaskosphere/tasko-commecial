/**
 * Bulk GSTR-2B reconciliation: one month, many clients.
 *
 * Drop purchase registers and GSTR-2B files for all clients at once (or a ZIP with a folder per client).
 * Each file is matched to a client by the GSTIN in its folder / file name, by the GSTIN inside a 2B file,
 * or by the client name in the file name. A missing 2B can be taken from the portal inbox (files the
 * GST Sphere Connector captured) or fetched through a GSP. "Reconcile all" runs the same reconciliation
 * as a single session for every client and saves each one to History.
 */
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { saveAs } from 'file-saver';
import { toast } from 'sonner';
import {
  AlertTriangle, BookOpen, CheckCircle2, ChevronRight, FileSpreadsheet, Globe, Inbox, Loader2, Play, Plus, Search, Trash2,
  Upload, Users, X, Zap,
} from 'lucide-react';
import api from '@/lib/api';
import { unzip } from '@/lib/miniUnzip';
import { GspFetch } from './GSTPortalConnect.jsx';

const compact = { minHeight: 0, height: 30 };
const card = 'bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap';
const btnPrimary = `${btn} bg-indigo-600 hover:bg-indigo-700 text-white`;
const btnGhost = `${btn} border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`;
const th = 'px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500 text-left whitespace-nowrap';
const td = 'px-2.5 py-2 text-xs text-slate-700 dark:text-slate-200 whitespace-nowrap';
const GSTIN_IN = /(?<![0-9A-Z])([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])(?![0-9A-Z])/;
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const money = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
const err = (e, f) => { const d = e?.response?.data?.detail; return typeof d === 'string' ? d : d?.message || f; };

function lastMonth() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

export default function BulkReco({ clients = [], engine, onOpenResult, onOpenConnect }) {
  const [month, setMonth] = useState(lastMonth);
  const [rows, setRows] = useState({});            // gstin → row
  const [unassigned, setUnassigned] = useState([]);  // files we could not place
  const [busy, setBusy] = useState('');
  const [progress, setProgress] = useState(null);
  const [gspFor, setGspFor] = useState(null);
  const [picker, setPicker] = useState(false);
  const [q, setQ] = useState('');
  const results = useRef({});                        // gstin → full reconciliation (kept in memory to open)
  const fileRef = useRef(null);

  const [yy, mm] = month.split('-');
  const periodCode = `${mm}${yy}`;
  const periodLabel = `${MONTHS[Number(mm) - 1]} ${yy}`;
  const byGstin = useMemo(() => Object.fromEntries(clients.filter((c) => c.gstin).map((c) => [String(c.gstin).toUpperCase(), c])), [clients]);

  const upsert = useCallback((gstin, patch) => setRows((r) => {
    const c = byGstin[gstin];
    const base = r[gstin] || { gstin, name: c?.company_name || '', client_id: c?.id || null, portal: null, books: null, status: 'waiting' };
    const name = base.name || patch.name || '';
    return { ...r, [gstin]: { ...base, ...patch, name, status: patch.status || (base.status === 'done' ? 'changed' : base.status) } };
  }), [byGstin]);

  const addClients = (list) => list.forEach((c) => upsert(String(c.gstin).toUpperCase(), {}));

  // ── reading what was dropped ──
  const classify = async (path, bytes) => {
    const name = path.split('/').pop();
    const lower = path.toLowerCase();
    const pathGstin = (path.toUpperCase().match(GSTIN_IN) || [])[1];
    // "24AAACX1234B1Z2 Alpha Textiles/…" → client name "Alpha Textiles" when the client master has no such GSTIN
    const folder = path.includes('/') ? path.split('/').slice(-2, -1)[0] : '';
    const folderName = pathGstin && folder.toUpperCase().includes(pathGstin) ? folder.replace(new RegExp(pathGstin, 'i'), '').replace(/[-_]+/g, ' ').trim() : '';
    if (lower.endsWith('.json')) {
      try {
        const obj = JSON.parse(new TextDecoder().decode(bytes));
        const data = obj?.data && typeof obj.data === 'object' ? obj.data : obj;
        if (data?.docdata) {
          const g = String(data.gstin || pathGstin || '').toUpperCase();
          return { kind: 'portal', gstin: g, folderName, source: { type: 'json', name, obj }, period: data.rtnprd };
        }
      } catch { /* not JSON */ }
      return { kind: 'unknown', name };
    }
    if (!/\.(xlsx|xls|xlsm|csv)$/.test(lower)) return { kind: 'unknown', name };
    const file = new File([bytes], name.split('/').pop());
    let wb;
    try { wb = await engine.readWorkbook(file); } catch { return { kind: 'unknown', name }; }
    const sheets = wb.SheetNames.map((s) => s.trim().toUpperCase());
    const meta = engine.extractPortalMetadata(wb) || {};
    const looks2B = sheets.includes('B2B') && (!!meta.gstin || /2b|gstr-?2b/.test(lower)) && !/purchase|books|register/.test(lower);
    if (looks2B) return { kind: 'portal', gstin: String(meta.gstin || pathGstin || '').toUpperCase(), folderName, source: { type: 'excel', name, file } };
    let g = pathGstin;
    if (!g) {
      const n = norm(name);
      const hit = clients.find((c) => c.gstin && norm(c.company_name).length > 3 && n.includes(norm(c.company_name)));
      g = hit ? String(hit.gstin).toUpperCase() : '';
    }
    return { kind: 'books', gstin: g, folderName, source: { name, file } };
  };

  const ingest = async (fileList) => {
    setBusy('read');
    const items = [];
    try {
      for (const f of fileList) {
        const buf = new Uint8Array(await f.arrayBuffer());
        if (/\.zip$/i.test(f.name)) {
          try { (await unzip(buf)).forEach((e) => items.push(e)); } catch { toast.error(`${f.name}: could not open the ZIP`); }
        } else items.push({ name: f.name, bytes: buf });
      }
      const lost = [];
      let placed = 0;
      for (const it of items) {
        const c = await classify(it.name, it.bytes);
        if (c.kind === 'unknown') { lost.push({ name: it.name, reason: 'Not a 2B or a purchase register' }); continue; }
        if (!c.gstin) { lost.push({ name: it.name, reason: c.kind === 'books' ? 'Purchase register — which client?' : 'GSTR-2B without a GSTIN', item: c }); continue; }
        if (c.kind === 'portal' && c.period && c.period !== periodCode) { lost.push({ name: it.name, reason: `GSTR-2B is for ${c.period.slice(0, 2)}/${c.period.slice(2)}, not ${periodLabel}` }); continue; }
        upsert(c.gstin, { ...(c.kind === 'portal' ? { portal: c.source } : { books: c.source }), name: c.folderName || c.source.obj?.data?.trdnm || '' });
        placed += 1;
      }
      setUnassigned((u) => [...u, ...lost]);
      toast.success(`${placed} file(s) matched to clients${lost.length ? ` · ${lost.length} need attention` : ''}`);
    } finally { setBusy(''); if (fileRef.current) fileRef.current.value = ''; }
  };

  const assign = (idx, gstin) => {
    const it = unassigned[idx];
    if (!it?.item || !gstin) return;
    upsert(gstin, it.item.kind === 'portal' ? { portal: it.item.source } : { books: it.item.source });
    setUnassigned((u) => u.filter((_, i) => i !== idx));
  };

  // ── portal inbox / GSP ──
  const fromInbox = async (gstins) => {
    setBusy('inbox');
    let got = 0;
    try {
      const { data } = await api.get('/gst-annual/inbox', { params: { gstin: gstins.join(','), period: periodCode, doc_type: 'GSTR2B_JSON,GSTR2B_EXCEL', limit: 500 } });
      const newest = {};
      data.forEach((d) => { if (!newest[d.gstin]) newest[d.gstin] = d; });
      for (const g of gstins) {
        const it = newest[g];
        if (!it) continue;
        const res = await api.get(`/gst-annual/inbox/${it.id}/content`, { responseType: 'arraybuffer' });
        const bytes = new Uint8Array(res.data);
        if (it.filename.toLowerCase().endsWith('.json')) {
          const obj = JSON.parse(new TextDecoder().decode(bytes));
          upsert(g, { portal: { type: 'json', name: `${it.filename} (portal inbox)`, obj } });
        } else {
          upsert(g, { portal: { type: 'excel', name: `${it.filename} (portal inbox)`, file: new File([bytes], it.filename) } });
        }
        got += 1;
      }
      toast[got ? 'success' : 'info'](got ? `GSTR-2B for ${got} client(s) taken from the portal inbox` : `No GSTR-2B for ${periodLabel} in the portal inbox yet`);
    } catch (e) { toast.error(err(e, 'Could not read the inbox')); } finally { setBusy(''); }
  };

  // ── reconcile ──
  const parsePortal = async (src) => (src.type === 'json' ? engine.parse2BJson(src.obj) : engine.parseGSTPortalFile(await engine.readWorkbook(src.file)));
  const reconcileAll = async (only) => {
    const list = Object.values(rows).filter((r) => r.portal && r.books && (!only || only.includes(r.gstin)));
    if (!list.length) { toast.error('No client has both a GSTR-2B and a purchase register yet.'); return; }
    setBusy('run');
    setProgress({ done: 0, total: list.length });
    for (const [i, r] of list.entries()) {
      upsert(r.gstin, { status: 'running' });
      try {
        const portalData = await parsePortal(r.portal);
        const booksData = engine.parseBooksFile(await engine.readWorkbook(r.books.file), r.books.name);
        if (!portalData.length && !booksData.length) throw new Error('No invoices could be read from these files');
        const res = engine.reconcile(portalData, booksData);
        const summary = engine.summarise(res, portalData, booksData);
        const company = { name: r.name, gstin: r.gstin, fy: '' };
        const { data } = await api.post('/gst-reconciliation/save-session', {
          period: periodLabel, client_id: r.client_id, client_name: r.name || null, client_gstin: r.gstin,
          portal_filename: r.portal.name, books_filename: r.books.name, summary, full_result: res, company,
        });
        results.current[r.gstin] = { result: res, company, period: periodLabel, sessionId: data?.session_id, portalFilename: r.portal.name, booksFilename: r.books.name };
        upsert(r.gstin, { status: 'done', summary, session_id: data?.session_id, error: null });
      } catch (e) {
        upsert(r.gstin, { status: 'error', error: e?.response?.data?.detail || e.message });
      }
      setProgress({ done: i + 1, total: list.length });
    }
    setBusy('');
    toast.success('Bulk reconciliation finished — every client is saved in History');
  };

  const exportBoard = async () => {
    const XLSX = await engine.getXLSX();
    const head = ['Client', 'GSTIN', 'Period', 'GSTR-2B file', 'Books file', 'Status', 'Matched', 'Mismatch', 'Portal only', 'Books only', 'ITC matched', 'ITC to book (portal only)', 'ITC at risk (books only)', 'Error'];
    const data = Object.values(rows).map((r) => [r.name, r.gstin, periodLabel, r.portal?.name || '', r.books?.name || '', r.status,
      r.summary?.matched_count ?? '', r.summary?.mismatch_count ?? '', r.summary?.portal_only_count ?? '', r.summary?.books_only_count ?? '',
      r.summary?.matched_tax ?? '', r.summary?.portal_only_tax ?? '', r.summary?.books_only_tax ?? '', r.error || '']);
    const ws = XLSX.utils.aoa_to_sheet([head, ...data]);
    ws['!cols'] = head.map((h) => ({ wch: Math.max(12, h.length + 2) }));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Bulk 2B reconciliation');
    const out = XLSX.write(wb, { type: 'array', bookType: 'xlsx' });
    saveAs(new Blob([out]), `Bulk_2B_Reconciliation_${periodCode}.xlsx`);
  };

  const list = Object.values(rows).filter((r) => !q.trim() || `${r.name} ${r.gstin}`.toLowerCase().includes(q.toLowerCase()));
  const ready = Object.values(rows).filter((r) => r.portal && r.books).length;
  const missing2b = Object.values(rows).filter((r) => !r.portal).map((r) => r.gstin);
  const done = Object.values(rows).filter((r) => r.status === 'done');
  const totals = done.reduce((a, r) => ({ itc: a.itc + (r.summary?.matched_tax || 0), book: a.book + (r.summary?.portal_only_tax || 0), risk: a.risk + (r.summary?.books_only_tax || 0) }), { itc: 0, book: 0, risk: 0 });

  return (
    <div className="space-y-4">
      <div className={`${card} p-5`}>
        <div className="flex flex-wrap items-start gap-4">
          <div className="flex-1 min-w-[240px]">
            <h3 className="text-[15px] font-semibold text-slate-900 dark:text-white flex items-center gap-2"><Users className="h-4 w-4 text-indigo-500" />Bulk 2B reconciliation</h3>
            <p className="text-xs text-slate-500 mt-1 max-w-3xl">One month, many clients. Drop every client's purchase register and GSTR-2B together — or one ZIP with a folder per client named with its GSTIN. Missing 2Bs come from the portal inbox or a GSP. Each client is reconciled exactly like a single session and saved to History.</p>
          </div>
          <label className="block">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Return period</span>
            <input type="month" style={compact} className="mt-1 block px-3 text-sm rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-100" value={month}
              onChange={(e) => { setMonth(e.target.value); setRows((r) => Object.fromEntries(Object.entries(r).map(([g, x]) => [g, { ...x, portal: null, status: 'waiting', summary: null }]))); }} />
          </label>
        </div>
        <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); ingest([...e.dataTransfer.files]); }} onClick={() => fileRef.current?.click()}
          className="mt-4 border-2 border-dashed border-slate-200 dark:border-slate-600 rounded-xl p-6 text-center cursor-pointer hover:border-indigo-300 hover:bg-indigo-50/30 dark:hover:bg-slate-700/30 transition-colors">
          {busy === 'read' ? <Loader2 className="h-7 w-7 mx-auto animate-spin text-indigo-500" /> : <Upload className="h-7 w-7 mx-auto text-indigo-400" />}
          <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">Drop purchase registers and GSTR-2B files for all clients, or a ZIP</p>
          <p className="text-xs text-slate-400 mt-1">GSTR-2B Excel or JSON · purchase registers in any supported format · each file is matched to its client automatically</p>
          <input ref={fileRef} type="file" multiple className="hidden" accept=".zip,.json,.xlsx,.xls,.xlsm,.csv" onChange={(e) => ingest([...e.target.files])} />
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button className={btnGhost} onClick={() => setPicker(true)}><Plus className="h-3.5 w-3.5" />Add clients</button>
          <button className={btnGhost} disabled={!missing2b.length || !!busy} onClick={() => fromInbox(missing2b)}>{busy === 'inbox' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Inbox className="h-3.5 w-3.5" />}Fill missing 2B from portal inbox ({missing2b.length})</button>
          {onOpenConnect && <button className={btnGhost} onClick={onOpenConnect}><Globe className="h-3.5 w-3.5" />Portal Connect</button>}
          <div className="ml-auto flex gap-2">
            <button className={btnGhost} disabled={!done.length} onClick={exportBoard}><FileSpreadsheet className="h-3.5 w-3.5" />Excel</button>
            <button className={btnPrimary} disabled={!ready || !!busy} onClick={() => reconcileAll()}>{busy === 'run' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}Reconcile all ({ready})</button>
          </div>
        </div>
        {progress && busy === 'run' && (
          <div className="mt-3"><div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden"><div className="h-full bg-indigo-500 transition-all" style={{ width: `${(progress.done / progress.total) * 100}%` }} /></div>
            <p className="text-[11px] text-slate-500 mt-1">{progress.done} of {progress.total} clients reconciled</p></div>
        )}
      </div>

      {done.length > 0 && (
        <div className="grid grid-cols-2 tablet-md:grid-cols-4 gap-3">
          {[['Clients reconciled', `${done.length}/${Object.keys(rows).length}`, 'text-slate-900 dark:text-white'], ['ITC matched', money(totals.itc), 'text-emerald-600'],
            ['ITC to book (in 2B only)', money(totals.book), 'text-sky-600'], ['ITC at risk (books only)', money(totals.risk), 'text-rose-600']].map(([l, v, c]) => (
            <div key={l} className={`${card} px-4 py-3`}><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{l}</p><p className={`text-lg font-bold tabular-nums mt-0.5 ${c}`}>{v}</p></div>
          ))}
        </div>
      )}

      {unassigned.length > 0 && (
        <div className={`${card} p-4`}>
          <div className="flex items-center mb-2"><AlertTriangle className="h-4 w-4 text-amber-500 mr-2" /><h4 className="text-sm font-semibold">Files that need a client</h4>
            <button className="ml-auto text-[11px] text-slate-500 hover:text-slate-700" onClick={() => setUnassigned([])}>Dismiss all</button></div>
          <ul className="divide-y divide-slate-100 dark:divide-slate-700">{unassigned.map((u, i) => (
            <li key={`${u.name}-${i}`} className="py-2 flex flex-wrap items-center gap-2 text-xs">
              <span className="font-medium truncate max-w-[280px]">{u.name}</span><span className="text-slate-500">{u.reason}</span>
              {u.item && (
                <select style={{ minHeight: 0, height: 26 }} className="ml-auto text-xs rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 px-1" defaultValue="" onChange={(e) => assign(i, e.target.value)}>
                  <option value="" disabled>Assign to client…</option>
                  {[...new Map([...Object.values(rows).map((r) => [r.gstin, r.name]), ...clients.filter((c) => c.gstin).map((c) => [String(c.gstin).toUpperCase(), c.company_name])]).entries()]
                    .map(([g, n]) => <option key={g} value={g}>{n || g} · {g}</option>)}
                </select>
              )}
              <button onClick={() => setUnassigned((x) => x.filter((_, j) => j !== i))}><X className="h-3.5 w-3.5 text-slate-400" /></button>
            </li>
          ))}</ul>
        </div>
      )}

      <div className={`${card} overflow-hidden`}>
        <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-semibold">Clients · {periodLabel}</h4>
          <div className="relative ml-auto"><Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input style={compact} className="pl-8 pr-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-52" placeholder="Client or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>
        {list.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">Drop files above or add clients to begin.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50/80 dark:bg-slate-900/40"><tr>
                <th className={th}>Client</th><th className={th}>GSTR-2B</th><th className={th}>Purchase register</th><th className={th}>Status</th>
                <th className={`${th} text-right`}>Matched</th><th className={`${th} text-right`}>Mismatch</th><th className={`${th} text-right`}>2B only</th><th className={`${th} text-right`}>Books only</th>
                <th className={`${th} text-right`}>ITC at risk</th><th className={th} />
              </tr></thead>
              <tbody>{list.map((r) => (
                <tr key={r.gstin} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className={td}><span className="block font-semibold">{r.name || '—'}</span><span className="block font-mono text-[10px] text-slate-400">{r.gstin}</span></td>
                  <td className={td}>{r.portal ? <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 max-w-[200px]"><CheckCircle2 className="h-3.5 w-3.5 flex-shrink-0" /><span className="truncate">{r.portal.name}</span></span> : (
                    <span className="flex gap-1">
                      <button className={btnGhost} style={{ minHeight: 0, height: 26 }} disabled={!!busy} onClick={() => fromInbox([r.gstin])}><Inbox className="h-3 w-3" />Inbox</button>
                      <button className={btnGhost} style={{ minHeight: 0, height: 26 }} onClick={() => setGspFor(r.gstin)}><Zap className="h-3 w-3" />GSP</button>
                    </span>)}</td>
                  <td className={td}>{r.books ? <span className="inline-flex items-center gap-1 text-violet-700 dark:text-violet-300 max-w-[200px]"><BookOpen className="h-3.5 w-3.5 flex-shrink-0" /><span className="truncate">{r.books.name}</span></span> : <span className="text-slate-400">Missing</span>}</td>
                  <td className={td}>{{
                    waiting: <span className="text-slate-400">{r.portal && r.books ? 'Ready' : 'Waiting for files'}</span>, changed: <span className="text-amber-600">Files changed</span>,
                    running: <span className="inline-flex items-center gap-1 text-indigo-600"><Loader2 className="h-3 w-3 animate-spin" />Reconciling</span>,
                    done: <span className="text-emerald-600 font-semibold">Saved to History</span>, error: <span className="text-rose-600" title={r.error}>Error — {String(r.error).slice(0, 40)}</span>,
                  }[r.status]}</td>
                  <td className={`${td} text-right tabular-nums`}>{r.summary?.matched_count ?? '—'}</td>
                  <td className={`${td} text-right tabular-nums`}>{r.summary?.mismatch_count ?? '—'}</td>
                  <td className={`${td} text-right tabular-nums`}>{r.summary?.portal_only_count ?? '—'}</td>
                  <td className={`${td} text-right tabular-nums`}>{r.summary?.books_only_count ?? '—'}</td>
                  <td className={`${td} text-right tabular-nums text-rose-600`}>{r.summary ? money(r.summary.books_only_tax) : '—'}</td>
                  <td className={td}>
                    <div className="flex gap-1 justify-end">
                      {r.status === 'done' && results.current[r.gstin] && <button className={btnGhost} style={{ minHeight: 0, height: 26 }} onClick={() => onOpenResult(results.current[r.gstin])}>Open<ChevronRight className="h-3 w-3" /></button>}
                      {(r.status === 'changed' || r.status === 'error') && r.portal && r.books && <button className={btnGhost} style={{ minHeight: 0, height: 26 }} disabled={!!busy} onClick={() => reconcileAll([r.gstin])}>Run</button>}
                      <button title="Remove" onClick={() => setRows((x) => { const y = { ...x }; delete y[r.gstin]; return y; })} className="p-1 rounded hover:bg-rose-50"><Trash2 className="h-3.5 w-3.5 text-rose-400" /></button>
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>

      {picker && <ClientPicker clients={clients} onClose={() => setPicker(false)} onPick={(list2) => { addClients(list2); setPicker(false); }} />}
      {gspFor && (
        <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={() => setGspFor(null)}>
          <div className={`${card} w-full max-w-lg p-5`} onMouseDown={(e) => e.stopPropagation()}>
            <div className="flex items-center mb-3"><h3 className="text-sm font-semibold">Fetch GSTR-2B {periodLabel} · <span className="font-mono">{gspFor}</span></h3><button className="ml-auto" onClick={() => setGspFor(null)}><X className="h-4 w-4 text-slate-400" /></button></div>
            <GspFetch gstin={gspFor} periods={[periodCode]} returns={['GSTR2B']} compactMode onDone={() => { const g = gspFor; setGspFor(null); fromInbox([g]); }} />
          </div>
        </div>
      )}
    </div>
  );
}

function ClientPicker({ clients, onClose, onPick }) {
  const [q, setQ] = useState('');
  const [sel, setSel] = useState({});
  const list = clients.filter((c) => c.gstin && (!q.trim() || `${c.company_name} ${c.gstin}`.toLowerCase().includes(q.toLowerCase())));
  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={onClose}>
      <div className={`${card} w-full max-w-lg max-h-[80vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center gap-2">
          <h3 className="text-sm font-semibold">Add clients</h3>
          <input style={{ minHeight: 0, height: 28 }} className="ml-auto px-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 w-44" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="text-[11px] font-semibold text-indigo-600" onClick={() => setSel(Object.fromEntries(list.map((c) => [c.id, true])))}>All</button>
        </div>
        <div className="overflow-auto divide-y divide-slate-100 dark:divide-slate-700">
          {list.length === 0 ? <p className="p-5 text-xs text-slate-500">No clients with a GSTIN.</p> : list.map((c) => (
            <label key={c.id} className="flex items-center gap-2 px-5 py-2 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-700/40">
              <input type="checkbox" checked={!!sel[c.id]} onChange={(e) => setSel((s) => ({ ...s, [c.id]: e.target.checked }))} />
              <span className="font-medium">{c.company_name}</span><span className="ml-auto font-mono text-[10px] text-slate-400">{c.gstin}</span>
            </label>
          ))}
        </div>
        <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-700 flex justify-end gap-2">
          <button className={btnGhost} onClick={onClose}>Cancel</button>
          <button className={btnPrimary} onClick={() => onPick(clients.filter((c) => sel[c.id]))}>Add {Object.values(sel).filter(Boolean).length}</button>
        </div>
      </div>
    </div>
  );
}
