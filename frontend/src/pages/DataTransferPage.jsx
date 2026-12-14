import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Download, FileSpreadsheet, Loader2, RefreshCw, Search } from 'lucide-react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { PageBanner, GuidanceNote } from '@/components/ui/PageKit';
import ModuleDataTransfer, { exportModuleData } from '@/components/ModuleDataTransfer';
import api, { getErrorMessage } from '@/lib/api';

// One place to export (and import back) the complete data of every page and module.
// Backend: backend/module_data_excel.py (/data-export/overview).
export default function DataTransferPage() {
  const [rows, setRows] = useState(null);
  const [query, setQuery] = useState('');
  const [busyKey, setBusyKey] = useState('');

  const load = useCallback(async () => {
    setRows(null);
    try {
      const res = await api.get('/data-export/overview');
      setRows(Array.isArray(res.data) ? res.data : []);
    } catch (e) {
      toast.error(getErrorMessage(e));
      setRows([]);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const map = new Map();
    (rows || []).filter((r) => !q || r.label.toLowerCase().includes(q) || r.group.toLowerCase().includes(q) || r.key.includes(q))
      .forEach((r) => { if (!map.has(r.group)) map.set(r.group, []); map.get(r.group).push(r); });
    return [...map.entries()];
  }, [rows, query]);

  const exportOne = async (r) => {
    setBusyKey(r.key);
    try { await exportModuleData(r.key, r.label); } finally { setBusyKey(''); }
  };

  return (
    <div className="w-full min-w-0 space-y-5 text-slate-800 dark:text-slate-100">
      <PageBanner
        icon={FileSpreadsheet}
        eyebrow="Settings"
        title="Data Export & Import"
        subtitle="Download the complete data of any page or module as an Excel file, with every field, and load it back here or into Onenexa."
      />
      <GuidanceNote icon={FileSpreadsheet}>
        Every column of every record is included, and an untouched file imports back exactly. Passwords and keys are never written to Excel.
        Accounting ledgers and audit logs are export-only; to move a whole company, including those, use the{' '}
        <Link to="/admin/backup-restore" className="font-semibold underline">full backup</Link>.
      </GuidanceNote>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search a page or module"
            className="h-9 w-full border border-slate-300 bg-white pl-8 pr-2 text-sm dark:border-slate-600 dark:bg-slate-900" />
        </div>
        <button type="button" onClick={load} className="inline-flex h-9 items-center gap-1.5 border border-slate-300 bg-white px-3 text-sm dark:border-slate-600 dark:bg-slate-900">
          <RefreshCw className="h-4 w-4" />Refresh
        </button>
      </div>

      {rows === null ? (
        <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>
      ) : groups.length === 0 ? (
        <p className="text-sm text-slate-500">Nothing matches.</p>
      ) : groups.map(([group, items]) => (
        <div key={group} className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
          <div className="bg-[#0D3B66] px-4 py-2.5 text-sm font-semibold text-white">{group} <span className="font-normal opacity-80">· {items.length}</span></div>
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {items.map((r) => (
              <li key={r.key} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
                <div className="min-w-0">
                  <p className="break-words text-sm font-semibold">{r.label}</p>
                  <p className="text-xs text-slate-500">
                    {r.records.toLocaleString()} {r.records === 1 ? 'record' : 'records'}
                    {r.export_only ? ' · export only' : ''}
                    {r.note ? ` · ${r.note}` : ''}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" disabled={busyKey === r.key} onClick={() => exportOne(r)}
                    className="inline-flex h-9 items-center gap-1.5 border border-[#0D3B66] bg-[#0D3B66] px-3 text-sm font-medium text-white disabled:opacity-60">
                    {busyKey === r.key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}Export
                  </button>
                  {r.can_import ? <ModuleDataTransfer module={r.key} label={r.label} showExport={false} onImported={load} /> : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
