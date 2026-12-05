// Users page → Import users from Excel / CSV. Identical in tasko-commecial and Final-Taskosphere-3.
// Upload → preview (server dry run, nothing saved) → Import → results (with any temporary passwords, once).
import React, { useCallback, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, Loader2, RefreshCw, Upload } from 'lucide-react';
import api from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const ACTION = {
  create: { label: 'Create', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  update: { label: 'Update', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  unchanged: { label: 'No change', cls: 'bg-slate-50 text-slate-500 border-slate-200' },
  error: { label: 'Error', cls: 'bg-red-50 text-red-700 border-red-200' },
};
const RESULT = {
  created: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  'created & activated': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  updated: 'bg-blue-50 text-blue-700 border-blue-200',
  skipped: 'bg-slate-50 text-slate-500 border-slate-200',
  failed: 'bg-red-50 text-red-700 border-red-200',
};
const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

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

export default function UserImportDialog({ open, onOpenChange, onDone, isDark = false }) {
  const inputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [activate, setActivate] = useState(false);
  const [busy, setBusy] = useState('');            // '' | 'template' | 'preview' | 'import'
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [onlyIssues, setOnlyIssues] = useState(false);

  const reset = useCallback(() => {
    setFile(null); setPreview(null); setResult(null); setOnlyIssues(false); setBusy('');
    if (inputRef.current) inputRef.current.value = '';
  }, []);

  const close = useCallback((next) => {
    if (busy === 'import') return;
    if (!next) { if (result) onDone?.(); reset(); }
    onOpenChange(next);
  }, [busy, result, onDone, reset, onOpenChange]);

  const downloadTemplate = useCallback(async () => {
    setBusy('template');
    try {
      const resp = await api.get('/users/import-template', { responseType: 'blob' });
      saveBlob(new Blob([resp.data], { type: XLSX_MIME }), 'Users_import_template.xlsx');
    } catch (err) { toast.error(await errorText(err, 'Could not download the template')); }
    finally { setBusy(''); }
  }, []);

  const send = useCallback(async (f, dryRun, act) => {
    const body = new FormData();
    body.append('file', f);
    body.append('dry_run', dryRun ? 'true' : 'false');
    body.append('activate', act ? 'true' : 'false');
    const { data } = await api.post('/users/import', body, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 });
    return data;
  }, []);

  const choose = useCallback(async (f, act = activate) => {
    if (!f) return;
    if (!/\.(xlsx|csv)$/i.test(f.name)) { toast.error('Choose an .xlsx or .csv file'); return; }
    if (f.size > 5 * 1024 * 1024) { toast.error('The file is larger than 5 MB'); return; }
    setFile(f); setPreview(null); setResult(null); setBusy('preview');
    try { setPreview(await send(f, true, act)); }
    catch (err) { toast.error(await errorText(err, 'Could not read the file')); setFile(null); if (inputRef.current) inputRef.current.value = ''; }
    finally { setBusy(''); }
  }, [send, activate]);

  const runImport = useCallback(async () => {
    if (!file) return;
    setBusy('import');
    try {
      const data = await send(file, false, activate);
      setResult(data);
      const s = data.summary || {};
      const hasPw = (data.rows || []).some(r => r.temporary_password);
      if (hasPw && data.result_file) {
        // the only copy of the temporary passwords: save it straight away
        saveBlob(new Blob([Uint8Array.from(atob(data.result_file), c => c.charCodeAt(0))], { type: XLSX_MIME }),
          `User_import_results_${new Date().toISOString().slice(0, 10)}.xlsx`);
      }
      toast.success(`Imported: ${s.created || 0} created, ${s.updated || 0} updated${s.failed ? `, ${s.failed} not imported` : ''}`);
    } catch (err) { toast.error(await errorText(err, 'Import failed')); }
    finally { setBusy(''); }
  }, [file, activate, send]);

  const downloadResults = useCallback(() => {
    if (!result?.result_file) return;
    saveBlob(new Blob([Uint8Array.from(atob(result.result_file), c => c.charCodeAt(0))], { type: XLSX_MIME }),
      `User_import_results_${new Date().toISOString().slice(0, 10)}.xlsx`);
  }, [result]);

  const rows = useMemo(() => {
    const list = (result || preview)?.rows || [];
    return onlyIssues ? list.filter(r => r.action === 'error' || (r.errors || []).length || (r.warnings || []).length) : list;
  }, [preview, result, onlyIssues]);
  const s = preview?.summary || {};
  const toApply = (s.create || 0) + (s.update || 0);
  const card = isDark ? 'border-slate-700 bg-slate-800/60' : 'border-slate-200 bg-white';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-4xl rounded-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Upload className="h-4 w-4" /> Import users</DialogTitle>
          <DialogDescription>Add or update team members from Excel or CSV. You see a preview before anything is saved.</DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-1 min-w-0">
          {!result && (
            <div className="grid gap-3 tablet:grid-cols-[1fr_auto] items-start">
              <div className={`rounded-xl border p-3 text-xs leading-relaxed ${card}`}>
                <p className="font-semibold text-sm mb-1">1. Fill the template</p>
                <p className={muted}>One user per row. A matching email updates that user (blank cells change nothing); a new email
                  creates one. You can also upload a Users export after editing it. Optional <b>Permissions</b> sheet: ✓ grants, blank removes.</p>
              </div>
              <Button type="button" variant="outline" onClick={downloadTemplate} disabled={!!busy} className="h-10 rounded-xl gap-2">
                {busy === 'template' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />} Template
              </Button>
            </div>
          )}

          {!result && (
            <div
              onDragOver={e => { e.preventDefault(); }}
              onDrop={e => { e.preventDefault(); choose(e.dataTransfer.files?.[0]); }}
              onClick={() => !busy && inputRef.current?.click()}
              className={`rounded-xl border-2 border-dashed p-5 text-center cursor-pointer transition-colors ${isDark ? 'border-slate-600 hover:border-slate-400' : 'border-slate-300 hover:border-blue-400 hover:bg-blue-50/40'}`}>
              <input ref={inputRef} type="file" accept=".xlsx,.csv" className="hidden" onChange={e => choose(e.target.files?.[0])} />
              {busy === 'preview' ? (
                <p className="text-sm flex items-center justify-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Checking {file?.name}…</p>
              ) : file ? (
                <p className="text-sm flex items-center justify-center gap-2"><FileSpreadsheet className="h-4 w-4 text-emerald-600" /> {file.name}
                  <span className={`text-xs ${muted}`}>· click to choose another file</span></p>
              ) : (
                <p className="text-sm"><b>2. Drop the filled file here</b> <span className={muted}>or click to choose (.xlsx or .csv, up to 1,000 users)</span></p>
              )}
            </div>
          )}

          {!result && (
            <label className="flex items-start gap-2 text-sm cursor-pointer select-none">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-blue-600" checked={activate}
                onChange={e => { const v = e.target.checked; setActivate(v); if (file) choose(file, v); }} disabled={!!busy} />
              <span>Approve &amp; activate new users <span className={`block text-xs ${muted}`}>Otherwise they wait for approval, like Add New Member.</span></span>
            </label>
          )}

          {(preview || result) && (
            <div className="space-y-2 min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                {result ? (
                  <>
                    <span className="inline-flex items-center gap-1 font-semibold text-emerald-700"><CheckCircle2 className="h-4 w-4" /> Import finished</span>
                    {['created', 'activated', 'updated', 'unchanged', 'failed'].map(k => (
                      <span key={k} className={`px-2 py-0.5 rounded-full border ${k === 'failed' ? ACTION.error.cls : k === 'updated' ? ACTION.update.cls : k === 'unchanged' ? ACTION.unchanged.cls : ACTION.create.cls}`}>
                        {k === 'unchanged' ? 'no change' : k === 'failed' ? 'not imported' : k} {result.summary?.[k] || 0}
                      </span>
                    ))}
                  </>
                ) : (
                  Object.entries(ACTION).map(([k, v]) => (
                    <span key={k} className={`px-2 py-0.5 rounded-full border ${v.cls}`}>{v.label} {s[k] || 0}</span>
                  ))
                )}
                <label className="ml-auto flex items-center gap-1 cursor-pointer">
                  <input type="checkbox" className="h-3.5 w-3.5" checked={onlyIssues} onChange={e => setOnlyIssues(e.target.checked)} /> Only rows with issues
                </label>
              </div>
              {!!(preview?.ignored_columns || []).length && !result && (
                <p className={`text-[11px] ${muted}`}>Not imported (read-only columns): {preview.ignored_columns.join(', ')}</p>
              )}
              {!!(preview?.unknown_permission_columns || []).length && !result && (
                <p className="text-[11px] text-amber-700 flex items-center gap-1"><AlertTriangle className="h-3 w-3" />
                  Permissions sheet columns not recognised: {preview.unknown_permission_columns.join(', ')}</p>
              )}
              <div className={`rounded-xl border overflow-auto max-h-[45vh] ${card}`}>
                <table className="w-full text-xs">
                  <thead className={`sticky top-0 ${isDark ? 'bg-slate-800' : 'bg-slate-50'}`}>
                    <tr className="text-left">
                      <th className="px-2 py-2 w-10">Row</th><th className="px-2 py-2">Name</th><th className="px-2 py-2">Email</th>
                      <th className="px-2 py-2 w-28">{result ? 'Result' : 'Action'}</th><th className="px-2 py-2">Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map(r => {
                      const badge = result ? (RESULT[r.action === 'error' ? 'failed' : r.result] || RESULT.skipped) : ACTION[r.action]?.cls;
                      const text = result ? (r.action === 'error' ? 'not imported' : r.result) : ACTION[r.action]?.label;
                      return (
                        <tr key={r.row} className={`border-t ${isDark ? 'border-slate-700' : 'border-slate-100'} align-top`}>
                          <td className={`px-2 py-1.5 ${muted}`}>{r.row}</td>
                          <td className="px-2 py-1.5 break-words">{r.name || '—'}</td>
                          <td className="px-2 py-1.5 break-all">{r.email || '—'}</td>
                          <td className="px-2 py-1.5"><span className={`px-2 py-0.5 rounded-full border whitespace-nowrap ${badge}`}>{text}</span></td>
                          <td className="px-2 py-1.5">
                            {!!(r.changes || []).length && r.action !== 'error' && <div>{r.changes.join(', ')}</div>}
                            {(r.errors || []).map((e, i) => <div key={`e${i}`} className="text-red-600">{e}</div>)}
                            {(r.warnings || []).map((w, i) => <div key={`w${i}`} className="text-amber-700">{w}</div>)}
                            {r.temporary_password && <div className={muted}>Temporary password in the results file</div>}
                          </td>
                        </tr>
                      );
                    })}
                    {!rows.length && <tr><td colSpan={5} className={`px-2 py-4 text-center ${muted}`}>Nothing to show</td></tr>}
                  </tbody>
                </table>
              </div>
              {result && (result.rows || []).some(r => r.temporary_password) && (
                <p className="text-xs text-amber-700 flex items-start gap-1"><AlertTriangle className="h-3.5 w-3.5 mt-0.5 flex-shrink-0" />
                  The results file (already downloaded) holds the temporary passwords — it is the only copy. Share them privately.</p>
              )}
            </div>
          )}
        </div>

        <DialogFooter className="gap-2">
          {result ? (
            <>
              <Button type="button" variant="outline" onClick={downloadResults} className="rounded-xl gap-2"><Download className="h-4 w-4" /> Results file</Button>
              <Button type="button" variant="outline" onClick={reset} className="rounded-xl gap-2"><RefreshCw className="h-4 w-4" /> Import another file</Button>
              <Button type="button" onClick={() => close(false)} className="rounded-xl">Done</Button>
            </>
          ) : (
            <>
              <Button type="button" variant="outline" onClick={() => close(false)} disabled={busy === 'import'} className="rounded-xl">Cancel</Button>
              <Button type="button" onClick={runImport} disabled={!preview || !toApply || !!busy} className="rounded-xl gap-2">
                {busy === 'import' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                {toApply ? `Import ${toApply} user${toApply === 1 ? '' : 's'}` : 'Import'}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
