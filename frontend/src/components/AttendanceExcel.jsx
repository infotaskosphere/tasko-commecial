// Attendance → "Excel ▾" button: export every attendance detail to Excel, import it back (add or update).
// Identical in tasko-commecial and Final-Taskosphere-3; backend: backend/attendance_excel.py (same workbook in both apps).
// The button is a direct child of the Attendance action bar (it renders a fragment); the menu, the export
// panel and the import dialog are portals.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';
import { AlertTriangle, CheckCircle2, ChevronDown, Download, FileSpreadsheet, Loader2, RefreshCw, Upload } from 'lucide-react';
import api from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const NAVY = '#0D3B66';
const MAX_BYTES = 15 * 1024 * 1024;
const SHOW_ROWS = 300;

const RESULT = {
  create: { label: '✓ New', cls: 'bg-emerald-50 text-emerald-700 border-emerald-300' },
  update: { label: '✎ Update', cls: 'bg-blue-50 text-blue-700 border-blue-300' },
  unchanged: { label: '＝ Same', cls: 'bg-slate-100 text-slate-600 border-slate-300' },
  skip: { label: '– Skipped', cls: 'bg-slate-100 text-slate-500 border-slate-300' },
  error: { label: '✕ Fix', cls: 'bg-red-50 text-red-700 border-red-300' },
};
const TILES = [
  { key: 'create', label: 'New records to add', color: '#15803d' },
  { key: 'update', label: 'Existing records to update', color: '#1d4ed8' },
  { key: 'unchanged', label: 'Already the same', color: '#64748b' },
  { key: 'error', label: 'Rows to fix (skipped)', color: '#b91c1c' },
];

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

async function errorText(err, fallback) {
  const data = err?.response?.data;
  try {
    if (data instanceof Blob) { const t = await data.text(); return JSON.parse(t).detail || fallback; }
  } catch { /* fall through */ }
  const d = data?.detail;
  return typeof d === 'string' ? d : fallback;
}

const pad = (n) => String(n).padStart(2, '0');
const monthKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function niceDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  return m ? `${m[3]}-${MONTHS[Number(m[2]) - 1]}-${m[1]}` : (iso || '—');
}
function monthSpan(key) {
  const [y, m] = key.split('-').map(Number);
  const last = new Date(y, m, 0).getDate();
  return `${pad(1)}-${MONTHS[m - 1]}-${y} to ${pad(last)}-${MONTHS[m - 1]}-${y}`;
}
function fileNameFrom(resp, fallback) {
  const cd = resp?.headers?.['content-disposition'] || '';
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return m ? decodeURIComponent(m[1]) : fallback;
}
function fmt(v) {
  if (v === null || v === undefined || v === '') return '—';
  if (v === true) return 'Yes';
  if (v === false) return 'No';
  return String(v);
}
function csvCell(v) {
  const s = String(v ?? '');
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

// buttonClassName / buttonStyle: only for pages whose action bar does not style its direct-child buttons itself.
export default function AttendanceExcel({ employees = [], canImport = false, defaultEmployee = '', onImported, isDark = false, buttonClassName, buttonStyle }) {
  const btnRef = useRef(null);
  const fileRef = useRef(null);
  const [menu, setMenu] = useState(false);
  const [panel, setPanel] = useState(false);
  const [anchor, setAnchor] = useState({ left: 0, top: 0 });
  const [dlg, setDlg] = useState(false);

  // ── export panel state ────────────────────────────────────────────────────
  const [emp, setEmp] = useState('');
  const [period, setPeriod] = useState('this');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [summary, setSummary] = useState(true);
  const [exporting, setExporting] = useState(false);

  // ── import state ──────────────────────────────────────────────────────────
  const [file, setFile] = useState(null);
  const [existing, setExisting] = useState('update');
  const [busy, setBusy] = useState('');             // '' | 'template' | 'preview' | 'import'
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [filter, setFilter] = useState('all');

  const now = useMemo(() => new Date(), []);
  const thisMonth = monthKey(now);
  const lastMonth = monthKey(new Date(now.getFullYear(), now.getMonth() - 1, 1));
  const firstEmp = employees[0]?.id || '';
  const panelEmp = emp || defaultEmployee || firstEmp;

  const place = useCallback((width) => {
    const r = btnRef.current?.getBoundingClientRect();
    if (!r) return;
    setAnchor({ left: Math.max(8, Math.min(r.right - width, window.innerWidth - width - 8)), top: r.bottom + 6 });
  }, []);

  useEffect(() => {
    if (!menu && !panel) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') { setMenu(false); setPanel(false); } };
    const onDown = (e) => {
      if (e.target.closest?.('[data-att-excel-pop]') || btnRef.current?.contains(e.target)) return;
      setMenu(false); setPanel(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('mousedown', onDown); };
  }, [menu, panel]);

  // ── export ────────────────────────────────────────────────────────────────
  const runExport = useCallback(async () => {
    const body = { include_summary: summary };
    if (period === 'custom') {
      if (!from || !to) { toast.error('Choose both dates'); return; }
      if (from > to) { toast.error('The first date is after the second date'); return; }
      body.from_date = from; body.to_date = to;
    } else body.month = period === 'last' ? lastMonth : thisMonth;
    if (panelEmp === '__all__') body.everyone = true; else body.user_ids = [panelEmp];
    setExporting(true);
    const tid = toast.loading('Preparing the Excel file…');
    try {
      const resp = await api.post('/attendance/export-excel', body, { responseType: 'blob', timeout: 300000 });
      saveBlob(new Blob([resp.data], { type: XLSX_MIME }), fileNameFrom(resp, `Attendance_${body.month || `${from}_to_${to}`}.xlsx`));
      toast.success('Attendance exported with every detail', { id: tid });
      setPanel(false);
    } catch (err) { toast.error(await errorText(err, 'Export failed, please try again'), { id: tid }); }
    finally { setExporting(false); }
  }, [summary, period, from, to, lastMonth, thisMonth, panelEmp]);

  // ── import ────────────────────────────────────────────────────────────────
  const resetImport = useCallback(() => {
    setFile(null); setPreview(null); setResult(null); setFilter('all'); setBusy(''); setExisting('update');
    if (fileRef.current) fileRef.current.value = '';
  }, []);

  const closeDialog = useCallback((open) => {
    if (busy === 'import') return;
    if (!open) { if (result) onImported?.(); resetImport(); }
    setDlg(open);
  }, [busy, result, onImported, resetImport]);

  const send = useCallback(async (f, dryRun, mode) => {
    const body = new FormData();
    body.append('file', f);
    body.append('dry_run', dryRun ? 'true' : 'false');
    body.append('existing', mode);
    const { data } = await api.post('/attendance/import', body, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 });
    return data;
  }, []);

  const choose = useCallback(async (f, mode = existing) => {
    if (!f) return;
    if (!/\.(xlsx|xlsm|csv)$/i.test(f.name)) { toast.error('Choose an .xlsx or .csv file'); return; }
    if (f.size > MAX_BYTES) { toast.error('The file is larger than 15 MB. Split it into months.'); return; }
    setFile(f); setPreview(null); setResult(null); setFilter('all'); setBusy('preview');
    try { setPreview(await send(f, true, mode)); }
    catch (err) { toast.error(await errorText(err, 'Could not read the file')); setFile(null); if (fileRef.current) fileRef.current.value = ''; }
    finally { setBusy(''); }
  }, [send, existing]);

  const runImport = useCallback(async () => {
    if (!file) return;
    setBusy('import');
    try {
      const data = await send(file, false, existing);
      setResult(data);
      const a = data.applied || {};
      toast.success(`Imported: ${a.create || 0} added, ${a.update || 0} updated${a.failed ? `, ${a.failed} not saved` : ''}`);
    } catch (err) { toast.error(await errorText(err, 'Import failed')); }
    finally { setBusy(''); }
  }, [file, existing, send]);

  const downloadTemplate = useCallback(async () => {
    setBusy('template');
    try {
      const resp = await api.get('/attendance/import-template', { responseType: 'blob' });
      saveBlob(new Blob([resp.data], { type: XLSX_MIME }), 'Attendance_Import_Template.xlsx');
    } catch (err) { toast.error(await errorText(err, 'Could not download the template')); }
    finally { setBusy(''); }
  }, []);

  const data = result || preview;
  const counts = data?.counts || {};
  const toApply = (counts.create || 0) + (counts.update || 0);
  const rows = useMemo(() => {
    const list = data?.items || [];
    return filter === 'all' ? list : list.filter((r) => r.action === filter);
  }, [data, filter]);

  const downloadIssues = useCallback(() => {
    const bad = (data?.items || []).filter((r) => r.action === 'error' || (r.errors || []).length);
    if (!bad.length) return;
    const lines = [['Row', 'Employee', 'Email', 'Date', 'Problem'].join(',')].concat(
      bad.map((r) => [r.row, r.employee, r.email, r.date, (r.errors || []).join('; ')].map(csvCell).join(',')));
    saveBlob(new Blob([lines.join('\n')], { type: 'text/csv' }), 'Attendance_import_rows_to_fix.csv');
  }, [data]);

  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const card = isDark ? 'border-slate-700 bg-slate-800/60' : 'border-slate-200 bg-white';
  const pop = isDark ? 'bg-slate-900 border-slate-600 text-slate-100' : 'bg-white border-slate-300 text-slate-900';
  const field = isDark ? 'bg-slate-800 border-slate-600 text-slate-100' : 'bg-white border-slate-400 text-slate-900';
  const seg = (on) => `flex-1 py-1.5 px-1 text-xs font-semibold border-r last:border-r-0 ${on ? 'text-white' : (isDark ? 'text-slate-200' : 'text-slate-700')}`;

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        data-att-excel
        className={buttonClassName}
        style={buttonStyle}
        aria-haspopup="menu"
        aria-expanded={menu || panel}
        onClick={() => { place(290); setPanel(false); setMenu((v) => !v); }}
      >
        <FileSpreadsheet className="w-3.5 h-3.5" />
        Excel
        <ChevronDown className="w-3 h-3" />
      </button>

      {menu && createPortal(
        <div data-att-excel-pop role="menu" className={`fixed z-[9999] w-[290px] border shadow-xl ${pop}`}
          style={{ left: anchor.left, top: anchor.top }}>
          <button type="button" role="menuitem" className={`block w-full text-left px-4 py-2.5 border-b ${isDark ? 'border-slate-700 hover:bg-slate-800' : 'border-slate-200 hover:bg-slate-50'}`}
            onClick={() => { place(360); setMenu(false); setPanel(true); }}>
            <span className="block text-sm font-bold">Export to Excel…</span>
            <span className={`block text-[11.5px] ${muted}`}>Every detail, any employee and period</span>
          </button>
          {canImport && (
            <button type="button" role="menuitem" className={`block w-full text-left px-4 py-2.5 border-b ${isDark ? 'border-slate-700 hover:bg-slate-800' : 'border-slate-200 hover:bg-slate-50'}`}
              onClick={() => { setMenu(false); resetImport(); setDlg(true); }}>
              <span className="block text-sm font-bold">Import from Excel…</span>
              <span className={`block text-[11.5px] ${muted}`}>Add or update records · admins only</span>
            </button>
          )}
          {canImport && (
            <button type="button" role="menuitem" disabled={busy === 'template'} className={`block w-full text-left px-4 py-2.5 ${isDark ? 'hover:bg-slate-800' : 'hover:bg-slate-50'}`}
              onClick={() => { setMenu(false); downloadTemplate(); }}>
              <span className="block text-sm font-bold">Download blank template</span>
              <span className={`block text-[11.5px] ${muted}`}>With example rows and fill-in tips</span>
            </button>
          )}
        </div>, document.body)}

      {panel && createPortal(
        <div data-att-excel-pop className={`fixed z-[9999] w-[360px] border shadow-2xl ${pop}`} style={{ left: anchor.left, top: anchor.top }}>
          <div className="px-4 py-2.5 text-[13px] font-bold text-white" style={{ background: NAVY }}>Export attendance to Excel</div>
          <div className="p-4 space-y-3 text-sm">
            <div>
              <label className={`block text-[11px] font-bold uppercase tracking-wide mb-1 ${muted}`} htmlFor="att-xl-emp">Employee</label>
              <select id="att-xl-emp" value={panelEmp} onChange={(e) => setEmp(e.target.value)} className={`w-full border px-2.5 py-2 text-sm ${field}`}>
                {employees.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
              </select>
            </div>
            <div>
              <span className={`block text-[11px] font-bold uppercase tracking-wide mb-1 ${muted}`}>Period</span>
              <div className={`flex border ${isDark ? 'border-slate-500' : 'border-slate-400'}`}>
                {[['this', 'This month'], ['last', 'Last month'], ['custom', 'Custom']].map(([k, l]) => (
                  <button key={k} type="button" data-no-save="1" onClick={() => setPeriod(k)} className={seg(period === k)}
                    style={period === k ? { background: NAVY } : undefined}>{l}</button>
                ))}
              </div>
              {period === 'custom' ? (
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} className={`border px-2 py-1.5 text-xs ${field}`} aria-label="From date" />
                  <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} className={`border px-2 py-1.5 text-xs ${field}`} aria-label="To date" />
                </div>
              ) : <p className={`mt-1.5 text-[11.5px] ${muted}`}>{monthSpan(period === 'last' ? lastMonth : thisMonth)}</p>}
            </div>
            <label className="flex items-start gap-2 cursor-pointer select-none">
              <input type="checkbox" className="mt-0.5 h-4 w-4" style={{ accentColor: NAVY }} checked={summary} onChange={(e) => setSummary(e.target.checked)} />
              <span><b>Add the monthly Summary sheet</b>
                <span className={`block text-[11.5px] ${muted}`}>Present, half days, absent, late, Sundays / holidays, deduction days. No salary figures.</span></span>
            </label>
            <p className={`text-[11.5px] leading-snug ${muted}`}>Every detail is exported: punch in / out, late, early out, half day, leave, location, auto-marked,
              admin note, who edited. The same file can be imported back here or into the other Taskosphere app.</p>
            <button type="button" onClick={runExport} disabled={exporting}
              className="w-full py-2.5 text-[13px] font-bold text-white flex items-center justify-center gap-2 disabled:opacity-60" style={{ background: NAVY }}>
              {exporting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Download Excel
            </button>
          </div>
        </div>, document.body)}

      <Dialog open={dlg} onOpenChange={closeDialog}>
        <DialogContent className="sm:max-w-5xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Upload className="h-4 w-4" /> Import attendance from Excel</DialogTitle>
            <DialogDescription>Check what will change first. Nothing is saved until you press Import.</DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-1 min-w-0">
            {!result && (
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); choose(e.dataTransfer.files?.[0]); }}
                className={`flex items-center gap-3 border p-3 text-sm ${card}`}>
                <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" onChange={(e) => choose(e.target.files?.[0])} />
                <FileSpreadsheet className="h-5 w-5 text-emerald-700 flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  {busy === 'preview' ? <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Checking {file?.name}…</span>
                    : file ? (<>
                      <div className="font-bold break-all">{file.name}</div>
                      <div className={`text-xs ${muted}`}>{preview ? `Sheet “${preview.sheet}” · ${preview.total} rows · employees matched by Email` : ''}</div>
                    </>) : (<>
                      <div className="font-bold">Drop the Excel file here, or choose it</div>
                      <div className={`text-xs ${muted}`}>.xlsx or .csv, up to 15 MB. Use a file exported from this page, or the blank template.</div>
                    </>)}
                </div>
                <Button type="button" variant="outline" onClick={() => fileRef.current?.click()} disabled={!!busy} className="h-9">
                  {file ? 'Choose another file' : 'Choose file'}
                </Button>
              </div>
            )}

            {data && (
              <>
                {result ? (
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="inline-flex items-center gap-1.5 font-bold text-emerald-700"><CheckCircle2 className="h-4 w-4" /> Import finished</span>
                    <span className="px-2 py-0.5 border text-xs bg-emerald-50 text-emerald-700 border-emerald-300">added {result.applied?.create || 0}</span>
                    <span className="px-2 py-0.5 border text-xs bg-blue-50 text-blue-700 border-blue-300">updated {result.applied?.update || 0}</span>
                    {!!result.applied?.failed && <span className="px-2 py-0.5 border text-xs bg-red-50 text-red-700 border-red-300">not saved {result.applied.failed}</span>}
                    <span className="px-2 py-0.5 border text-xs bg-slate-100 text-slate-600 border-slate-300">skipped {(counts.error || 0) + (counts.skip || 0)}</span>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                    {TILES.map((t) => (
                      <button key={t.key} type="button" onClick={() => setFilter(filter === t.key ? 'all' : t.key)}
                        className={`text-left border p-2.5 ${card} ${filter === t.key ? 'ring-2' : ''}`}
                        style={{ borderTop: `3px solid ${t.color}`, ...(filter === t.key ? { '--tw-ring-color': t.color } : {}) }}>
                        <b className="block text-2xl leading-tight" style={{ color: t.color }}>{counts[t.key] || 0}</b>
                        <span className={`text-[11.5px] font-semibold ${muted}`}>{t.label}</span>
                      </button>
                    ))}
                  </div>
                )}

                {!result && (
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
                    <span className="font-bold">When a date already has a record:</span>
                    <div className={`flex w-[300px] border ${isDark ? 'border-slate-500' : 'border-slate-400'}`}>
                      {[['update', 'Update it'], ['skip', 'Leave it as it is']].map(([k, l]) => (
                        <button key={k} type="button" data-no-save="1" disabled={!!busy}
                          onClick={() => { if (existing !== k) { setExisting(k); choose(file, k); } }}
                          className={seg(existing === k)} style={existing === k ? { background: NAVY } : undefined}>{l}</button>
                      ))}
                    </div>
                    <span className={`text-xs ${muted}`}>Blank cells never erase existing details.</span>
                    {!!counts.skip && <span className={`text-xs ${muted}`}>{counts.skip} skipped</span>}
                  </div>
                )}
                {!!(data.ignored_columns || []).length && !result && (
                  <p className={`text-[11px] ${muted}`}>Columns not imported (not attendance fields): {data.ignored_columns.join(', ')}</p>
                )}

                <div className={`border overflow-auto max-h-[42vh] ${card}`}>
                  <table className="w-full text-xs">
                    <thead className={`sticky top-0 ${isDark ? 'bg-slate-800' : 'bg-slate-100'}`}>
                      <tr className="text-left uppercase tracking-wide text-[10.5px]" style={{ color: isDark ? undefined : NAVY }}>
                        <th className="px-2.5 py-2 w-10">Row</th><th className="px-2.5 py-2">Employee</th><th className="px-2.5 py-2">Date</th>
                        <th className="px-2.5 py-2">Status</th><th className="px-2.5 py-2">Punch in – out</th><th className="px-2.5 py-2">Result</th>
                        <th className="px-2.5 py-2">What changes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.slice(0, SHOW_ROWS).map((r) => (
                        <tr key={r.row} className={`border-t align-top ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
                          <td className={`px-2.5 py-1.5 ${muted}`}>{r.row}</td>
                          <td className="px-2.5 py-1.5 font-semibold">{r.employee || '—'}</td>
                          <td className="px-2.5 py-1.5 whitespace-nowrap">{niceDate(r.date)}</td>
                          <td className="px-2.5 py-1.5 whitespace-nowrap">{r.status || '—'}</td>
                          <td className="px-2.5 py-1.5 whitespace-nowrap">{r.punch_in || r.punch_out ? `${(r.punch_in || '—').split(' ').slice(1).join(' ')} – ${(r.punch_out || '—').split(' ').slice(1).join(' ')}` : '—'}</td>
                          <td className="px-2.5 py-1.5"><span className={`px-2 py-0.5 border font-bold whitespace-nowrap ${(RESULT[r.action] || RESULT.skip).cls}`}>{(RESULT[r.action] || RESULT.skip).label}</span></td>
                          <td className="px-2.5 py-1.5">
                            {r.action === 'create' && !(r.errors || []).length && <div>Add new record</div>}
                            {r.action === 'unchanged' && <div className={muted}>Already the same · nothing to change</div>}
                            {r.action === 'skip' && <div className={muted}>{r.note || 'Skipped'}</div>}
                            {r.action === 'update' && (r.changes || []).map((c, i) => (
                              <span key={i}>{i > 0 && ' · '}{c.field} <s className="opacity-60">{fmt(c.old)}</s> → <b>{fmt(c.new)}</b></span>
                            ))}
                            {(r.errors || []).map((e, i) => <div key={`e${i}`} className="text-red-600">{e}</div>)}
                            {(r.warnings || []).map((w, i) => <div key={`w${i}`} className="text-amber-700">{w}</div>)}
                          </td>
                        </tr>
                      ))}
                      {!rows.length && <tr><td colSpan={7} className={`px-2 py-4 text-center ${muted}`}>Nothing to show</td></tr>}
                    </tbody>
                  </table>
                  <div className={`px-2.5 py-2 text-[11.5px] border-t ${muted} ${isDark ? 'border-slate-700' : 'border-slate-200 bg-slate-50'}`}>
                    Showing {Math.min(rows.length, SHOW_ROWS)} of {rows.length} rows · click a box above to filter
                  </div>
                </div>
                {(counts.error || 0) > 0 && (
                  <p className="text-xs text-amber-700 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5" /> Rows marked “Fix” are skipped; the rest are still imported.
                    <button type="button" className="underline font-semibold" onClick={downloadIssues}>Download the rows to fix</button>
                  </p>
                )}
              </>
            )}
          </div>

          <DialogFooter className="gap-2 sm:justify-between">
            <button type="button" className={`text-xs underline text-left ${muted}`} onClick={downloadTemplate} disabled={!!busy}>Download blank template</button>
            <div className="flex gap-2">
              {result ? (
                <>
                  <Button type="button" variant="outline" onClick={resetImport} className="gap-2"><RefreshCw className="h-4 w-4" /> Import another file</Button>
                  <Button type="button" onClick={() => closeDialog(false)}>Done</Button>
                </>
              ) : (
                <>
                  <Button type="button" variant="outline" onClick={() => closeDialog(false)} disabled={busy === 'import'}>Cancel</Button>
                  <Button type="button" onClick={runImport} disabled={!preview || !toApply || !!busy} className="gap-2">
                    {busy === 'import' ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
                    {toApply ? `Import ${toApply} record${toApply === 1 ? '' : 's'}` : 'Import'}
                  </Button>
                </>
              )}
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
