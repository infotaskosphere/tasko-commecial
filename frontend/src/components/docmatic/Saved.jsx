// What has been made with DocMatic, read from the super admin's computer (Documents\OneNexa DocMatic).
import React, { useCallback, useEffect, useState } from 'react';
import { Download, HardDrive, Loader2, RefreshCw, Search } from 'lucide-react';
import { toast } from 'sonner';
import { savedFile, savedList, size, why } from './client';
import { TOOLS } from './tools';

const when = (at) => (at ? new Date(at).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');

export default function Saved({ s }) {
  const [state, setState] = useState({ files: null, error: '' });
  const [find, setFind] = useState('');
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    setState({ files: null, error: '' });
    try { setState({ files: await savedList(), error: '' }); } catch (e) { setState({ files: [], error: await why(e) }); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const get = async (f) => {
    setBusy(f.id);
    try { await savedFile(f); } catch (e) { toast.error(await why(e)); }
    setBusy('');
  };

  const shown = (state.files || []).filter((f) => `${f.name} ${f.user_name}`.toLowerCase().includes(find.trim().toLowerCase()));
  return (
    <div className={`border mb-8 ${s.card}`}>
      <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line}`}>
        <HardDrive className="w-4 h-4" />
        <span className={`text-[13px] font-bold mr-auto ${s.text}`}>Saved files on the super admin’s computer</span>
        <span className="relative">
          <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-slate-400" />
          <input className={`${s.input} !w-56 !pl-7`} placeholder="Search by name" value={find} onChange={(e) => setFind(e.target.value)} />
        </span>
        <button type="button" className={s.btn} onClick={load} disabled={state.files === null}><RefreshCw className="w-3.5 h-3.5" />Refresh</button>
      </div>
      {state.files === null && <p className={`p-4 inline-flex items-center gap-1.5 text-[12px] ${s.muted}`}><Loader2 className="w-4 h-4 animate-spin" />Asking the super admin’s computer…</p>}
      {state.error && <p className="p-4 text-[12.5px] font-semibold text-red-600">{state.error}</p>}
      {state.files && !state.error && !shown.length && <p className={`p-4 text-[12.5px] ${s.muted}`}>Nothing here yet.</p>}
      {!!shown.length && (
        <div className="overflow-x-auto max-h-[560px]">
          <table className="w-full border-collapse">
            <thead>
              <tr className={`border-b ${s.line} ${s.soft}`}>
                {['File', 'Tool', 'Made by', 'When', 'Size', ''].map((h, i) => <th key={i} className={`px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase ${s.muted}`}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {shown.map((f) => (
                <tr key={f.id} className={`border-b ${s.line} text-[12.5px] ${s.text}`}>
                  <td className="px-2.5 py-1.5 font-semibold w-full [overflow-wrap:anywhere]">{f.name}</td>
                  <td className="px-2.5 py-1.5 whitespace-nowrap">{TOOLS.find((t) => t.key === f.tool)?.name || f.tool}</td>
                  <td className="px-2.5 py-1.5 whitespace-nowrap">{f.user_name}</td>
                  <td className={`px-2.5 py-1.5 whitespace-nowrap ${s.muted}`}>{when(f.at)}</td>
                  <td className={`px-2.5 py-1.5 whitespace-nowrap ${s.muted}`}>{size(f.size)}</td>
                  <td className="px-2.5 py-1.5 text-right">
                    <button type="button" className={s.btn} disabled={busy === f.id} onClick={() => get(f)}>
                      {busy === f.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}Download
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
