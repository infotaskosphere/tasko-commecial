// Full Excel export / import for a module's records (clients, tasks, leads, ...).
// The workbook carries every field (nested lists on their own sheets) and
// re-imports unchanged, in this app or the other Taskosphere app.
// Backend: backend/module_data_excel.py. Identical in both apps.
import React, { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, Upload, Loader2, FileSpreadsheet, CheckCircle2, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import api from '@/lib/api';

async function blobError(err, fallback) {
  try {
    const text = await err?.response?.data?.text?.();
    if (text) return JSON.parse(text).detail || fallback;
  } catch { /* keep fallback */ }
  return err?.response?.data?.detail || err?.message || fallback;
}

export async function exportModuleData(module, label, ids) {
  const tid = toast.loading(`Exporting ${label}…`);
  try {
    const resp = await api.post(`/data-export/${module}/export`, ids?.length ? { ids } : {},
      { responseType: 'blob', timeout: 300_000 });
    const url = URL.createObjectURL(new Blob([resp.data], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }));
    const a = document.createElement('a');
    const stamp = new Date().toISOString().slice(0, 10);
    a.href = url;
    a.download = `${label.replace(/[^A-Za-z0-9]+/g, '_')}_Full_Export_${stamp}.xlsx`;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    toast.success(`${label} exported with every field`, { id: tid });
  } catch (err) {
    toast.error(`Export failed: ${await blobError(err, 'please try again')}`, { id: tid });
  }
}

export default function ModuleDataTransfer({ module, label, onImported, ids, compact = false, showExport = true, exportDisabled = false, exportDisabledHint = '' }) {
  const inputRef = useRef(null);
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);
  const [companies, setCompanies] = useState([]);
  const [companyMap, setCompanyMap] = useState({});
  const [result, setResult] = useState(null);

  const reset = () => { setFile(null); setPreview(null); setResult(null); setCompanyMap({}); setBusy(false); };

  const pick = async (e) => {
    const f = e.target.files?.[0];
    if (inputRef.current) inputRef.current.value = '';
    if (!f) return;
    reset(); setOpen(true); setFile(f); setBusy(true);
    try {
      const fd = new FormData(); fd.append('file', f);
      const [{ data }, comps] = await Promise.all([
        api.post('/data-export/import/preview', fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 }),
        api.get('/companies').then(r => r.data || []).catch(() => []),
      ]);
      if (data.module !== module) {
        toast.message(`This file holds ${data.label}; it will be imported there.`);
      }
      setCompanies(Array.isArray(comps) ? comps : []);
      const map = {};
      (data.companies || []).forEach(c => { map[c.label] = c.suggested_company_id || ''; });
      setCompanyMap(map);
      setPreview(data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Could not read this file');
      setOpen(false);
    } finally { setBusy(false); }
  };

  const runImport = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('company_map', JSON.stringify(Object.fromEntries(Object.entries(companyMap).filter(([, v]) => v))));
      const { data } = await api.post('/data-export/import', fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 600_000 });
      setResult(data);
      if (data.imported) toast.success(`Imported ${data.imported} ${data.label.toLowerCase()}`);
      onImported?.(data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Import failed');
    } finally { setBusy(false); }
  };

  const btn = compact ? 'h-8 px-3 text-xs rounded-xl gap-1.5' : 'h-9 px-3 text-sm rounded-xl gap-1.5';
  return (
    <>
      {showExport && (
        <Button type="button" variant="outline" size="sm" className={btn} onClick={() => exportModuleData(module, label, ids)}
          disabled={exportDisabled}
          title={exportDisabled && exportDisabledHint ? exportDisabledHint : `Export every field of ${label.toLowerCase()} to Excel (re-importable)`}>
          <Download className="h-3.5 w-3.5" /> Export File
        </Button>
      )}
      <Button type="button" variant="outline" size="sm" className={btn} onClick={() => inputRef.current?.click()}
        title={`Import a full ${label.toLowerCase()} export (.xlsx) from either Taskosphere app`}>
        <Upload className="h-3.5 w-3.5" /> Import File
      </Button>
      {/* Rendered outside the page header so header styles can never show it. */}
      {typeof document !== 'undefined' && createPortal(
        <input ref={inputRef} type="file" accept=".xlsx" hidden style={{ display: 'none' }} onChange={pick} />,
        document.body,
      )}

      <Dialog open={open} onOpenChange={(v) => { if (!busy) { setOpen(v); if (!v) reset(); } }}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><FileSpreadsheet className="h-5 w-5 text-emerald-600" /> Import {preview?.label || label}</DialogTitle>
            <DialogDescription>{file?.name}</DialogDescription>
          </DialogHeader>

          {busy && !preview && !result && (
            <div className="flex items-center gap-2 text-sm text-slate-500 py-6 justify-center"><Loader2 className="h-4 w-4 animate-spin" /> Reading the file…</div>
          )}

          {preview && !result && (
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-2 text-center">
                {[['Records', preview.records], ['New', preview.new], ['Already here', preview.duplicates]].map(([k, v]) => (
                  <div key={k} className="rounded-xl border p-2"><div className="text-lg font-bold">{v}</div><div className="text-[11px] text-slate-500">{k}</div></div>
                ))}
              </div>
              {Object.keys(preview.child_rows || {}).length > 0 && (
                <p className="text-xs text-slate-500">Includes {Object.entries(preview.child_rows).map(([k, v]) => `${v} × ${k}`).join(', ')}.</p>
              )}
              {(preview.companies || []).length > 0 && (
                <div className="rounded-xl border p-3 space-y-2">
                  <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Company for the records of each company in the file</p>
                  {preview.companies.map(c => (
                    <div key={c.label} className="flex items-center gap-2">
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-semibold truncate">{c.label}</p>
                        <p className="text-[10px] text-slate-400">{c.count} records{c.gstin ? ` · ${c.gstin}` : ''}</p>
                      </div>
                      <div className="w-56 flex-shrink-0">
                        <Select value={companyMap[c.label] || '__current__'} onValueChange={v => setCompanyMap(m => ({ ...m, [c.label]: v === '__current__' ? '' : v }))}>
                          <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            <SelectItem value="__current__">My current company</SelectItem>
                            {companies.map(co => <SelectItem key={co.id} value={co.id}>{co.name}</SelectItem>)}
                          </SelectContent>
                        </Select>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {(preview.unmatched_people || []).length > 0 && (
                <p className="text-xs text-amber-600 flex gap-1.5"><AlertTriangle className="h-3.5 w-3.5 flex-shrink-0 mt-0.5" />
                  No user here has the email of {preview.unmatched_people.map(p => p.name || p.email).join(', ')}. Their assignments will be given to you. Add those users first if you want them kept.</p>
              )}
              <Button className="w-full rounded-xl" disabled={busy || !preview.new} onClick={runImport}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : <Upload className="h-4 w-4 mr-2" />}
                {preview.new ? `Import ${preview.new} ${preview.label.toLowerCase()}` : 'Nothing new to import'}
              </Button>
            </div>
          )}

          {result && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-emerald-700 font-semibold"><CheckCircle2 className="h-5 w-5" /> Import finished</div>
              <div className="grid grid-cols-2 gap-2 text-center">
                <div className="rounded-xl border p-2"><div className="text-lg font-bold">{result.imported}</div><div className="text-[11px] text-slate-500">Imported</div></div>
                <div className="rounded-xl border p-2"><div className="text-lg font-bold">{result.skipped_duplicates}</div><div className="text-[11px] text-slate-500">Skipped (already here)</div></div>
              </div>
              {(result.errors || []).length > 0 && (
                <div className="text-xs text-red-600 max-h-32 overflow-auto">{result.errors.map(e => <div key={e}>{e}</div>)}</div>
              )}
              <Button variant="outline" className="w-full rounded-xl" onClick={() => { setOpen(false); reset(); }}>Close</Button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
