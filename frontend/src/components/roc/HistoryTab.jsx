// ROC Sphere → History: the companies whose documents have been made, read from the super admin's computer.
import React, { useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, HardDrive, Loader2, RefreshCw, Search } from 'lucide-react';
import api from '@/lib/api';
import { styles } from './pvt/ui';

const when = (at) => {
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? at : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
};

export default function HistoryTab({ isDark }) {
  const s = styles(isDark);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState('');

  const load = useCallback(async () => {
    setBusy(true); setError('');
    try {
      const { data } = await api.get('/desktop/doc-history/list', { _silent: true, cache: false, timeout: 40000 });
      setRows(data.companies);
    } catch (e) {
      const detail = e?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'The history could not be loaded. Please try again.');
    }
    setBusy(false);
  }, []);
  useEffect(() => { load(); }, [load]);

  const shown = (rows || []).filter((r) => r.company.toLowerCase().includes(search.trim().toLowerCase()));
  const head = `px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase ${s.muted}`;
  const cell = `px-2.5 py-1.5 text-[12.5px] align-top ${s.text}`;

  return (
    <div className={`border mb-8 ${s.card}`} data-testid="roc-history">
      <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line}`}>
        <span className={`text-[13px] font-semibold ${s.text}`}>Documents made{rows ? ` · ${rows.length} ${rows.length === 1 ? 'company' : 'companies'}` : ''}</span>
        <span className={`inline-flex items-center gap-1 text-[11.5px] mr-auto ${s.muted}`}><HardDrive className="w-3.5 h-3.5" />Kept on the super admin’s computer</span>
        <span className="relative w-full sm:w-64">
          <Search className={`absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 ${s.muted}`} />
          <input className={`${s.input} !pl-7`} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search company" aria-label="Search company" />
        </span>
        <button type="button" className={s.btn} onClick={load} disabled={busy}>
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}Refresh
        </button>
      </div>

      {error && <p role="alert" className="m-2 border border-amber-300 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]">{error}</p>}
      {busy && !rows && <p className={`p-3 text-[12px] ${s.muted}`} role="status">Asking the super admin’s computer…</p>}
      {rows && !shown.length && <p className={`p-3 text-[12px] ${s.muted}`}>{rows.length ? 'No company matches the search.' : 'No ROC documents have been downloaded or printed yet.'}</p>}

      {!!shown.length && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse">
            <thead>
              <tr className={`border-b ${s.line} ${s.soft}`}><th className={head}>Company</th><th className={head}>Times</th><th className={head}>Last made</th><th className={head}>By</th></tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <React.Fragment key={r.company}>
                  <tr className={`border-b ${s.line}`}>
                    <td className={cell}>
                      <button type="button" aria-expanded={open === r.company} onClick={() => setOpen(open === r.company ? '' : r.company)} className="inline-flex items-start gap-1.5 text-left font-semibold">
                        {open === r.company ? <ChevronDown className="w-3.5 h-3.5 mt-0.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 mt-0.5 shrink-0" />}{r.company}
                      </button>
                    </td>
                    <td className={cell}>{r.times}</td>
                    <td className={`${cell} whitespace-nowrap`}>{when(r.last_at)}</td>
                    <td className={cell}>{r.entries[0]?.user_name || '—'}</td>
                  </tr>
                  {open === r.company && (
                    <tr className={`border-b ${s.line} ${s.soft}`}>
                      <td colSpan={4} className="px-7 py-1.5">
                        {r.entries.map((e, i) => (
                          <p key={i} className={`py-1 text-[12px] ${s.text}`}>
                            <span className={s.muted}>{when(e.at)} · {e.how}{e.user_name ? ` · ${e.user_name}` : ''}</span><br />{e.documents.join(', ')}
                          </p>
                        ))}
                        {r.times > r.entries.length && <p className={`py-1 text-[11.5px] ${s.muted}`}>The {r.entries.length} latest of {r.times} are shown here. All of them are in the file on that computer.</p>}
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
