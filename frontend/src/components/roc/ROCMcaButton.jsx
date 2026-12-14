/* ROC Sphere: "Fetch from MCA". Step 1 searches the company name, the user picks the match, step 2 fills the record.
   Each step is one paid lookup at the provider, so nothing runs without a click and the price is shown first. */
import React, { useEffect, useState } from 'react';
import { CheckSquare, Database, Loader2, Search, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';

const NAVY = '#0D3B66';
const err = (e, f) => e?.response?.data?.detail || f;

export default function ROCMcaButton({ company, onApplied }) {
  const [open, setOpen] = useState(false);
  const [st, setSt] = useState(null);
  const [q, setQ] = useState('');
  const [cands, setCands] = useState(null);
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  useEffect(() => { api.get('/roc-sphere/mca/status').then(({ data }) => setSt(data)).catch(() => setSt({ configured: false })); }, []);
  const price = st?.price_per_call_rs ?? 5;
  const show = () => { setQ(company.company_name || ''); setCands(null); setNote(''); setOpen(true); };
  const search = async () => {
    setBusy('s'); setNote('');
    try {
      const { data } = await api.post(`/roc-sphere/companies/${company.id}/mca/search`, { query: q });
      setCands(data.candidates || []);
      if (!data.candidates?.length) setNote(data.hint || 'No match found. Try the exact registered name.');
    } catch (e) { toast.error(err(e, 'Search failed.')); } finally { setBusy(''); }
  };
  const apply = async (cin) => {
    setBusy(cin);
    try {
      const { data } = await api.post(`/roc-sphere/companies/${company.id}/mca/apply`, { cin });
      toast.success(`Updated from MCA: ${data.filled.length} field${data.filled.length === 1 ? '' : 's'} filled${data.kept_existing?.length ? `, ${data.kept_existing.length} of yours kept` : ''}`);
      setOpen(false); onApplied?.();
    } catch (e) { toast.error(err(e, 'Could not fetch the company.')); } finally { setBusy(''); }
  };
  return (
    <>
      <button type="button" onClick={show} className="px-3 py-2 text-xs font-semibold border border-slate-300 flex items-center gap-1.5 text-slate-700 dark:text-slate-200" title="Fill CIN, address, directors and capital from the MCA register" data-testid="mca-open">
        <Database size={14} /> Fetch from MCA
      </button>
      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 grid place-items-center p-4" role="dialog" aria-modal="true">
          <div className="bg-white dark:bg-slate-900 w-full max-w-[640px] max-h-[90vh] flex flex-col border border-slate-300">
            <div className="flex items-center justify-between px-4 h-11 text-white shrink-0" style={{ background: NAVY }}>
              <div className="text-[13px] font-bold">Fetch from MCA · {company.company_name}</div>
              <button type="button" onClick={() => setOpen(false)} aria-label="Close"><X className="w-4 h-4" /></button>
            </div>
            <div className="p-4 overflow-auto space-y-3 text-[13px]">
              {!st?.configured ? (
                <div className="px-3 py-2 border border-amber-300 bg-amber-50 text-amber-800 text-[12px]" data-testid="mca-off">MCA lookup is not connected yet. Your admin needs to add the FileSure key on the server (FILESURE_API_KEY).</div>
              ) : (
                <>
                  {st.test_key && <div className="px-3 py-2 border border-amber-300 bg-amber-50 text-amber-800 text-[12px]">A FileSure test key is set. It only finds a fixed list of sample companies, not your clients.</div>}
                  <div className="text-[12px] text-slate-500">Each search and each fetch is one paid lookup at the provider (about ₹{price} each). Nothing is saved until you pick a match. Your own entries are kept.</div>
                  <div className="flex gap-2">
                    <input className="flex-1 h-9 px-3 border border-slate-300 bg-white text-slate-800 outline-none" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Registered company name" data-testid="mca-q" />
                    <button type="button" onClick={search} disabled={busy || q.trim().length < 3} className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }} data-testid="mca-search">
                      {busy === 's' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Search className="w-3.5 h-3.5" />}Search (₹{price})
                    </button>
                  </div>
                  {note && <div className="text-[12px] text-slate-500">{note}</div>}
                  {cands?.map((c) => (
                    <div key={c.cin} className="flex items-center gap-3 border border-slate-300 px-3 py-2" data-testid="mca-cand">
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-slate-800 dark:text-slate-100 truncate">{c.company}</div>
                        <div className="text-[11px] text-slate-500">{c.cin}{c.companyStatus ? ` · ${c.companyStatus}` : ''}</div>
                      </div>
                      <button type="button" onClick={() => apply(c.cin)} disabled={!!busy} className="inline-flex items-center gap-1.5 h-8 px-3 text-[12px] font-semibold text-white disabled:opacity-50 shrink-0" style={{ background: '#128C7E' }} data-testid="mca-use">
                        {busy === c.cin ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckSquare className="w-3.5 h-3.5" />}Use this (₹{price})
                      </button>
                    </div>
                  ))}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
