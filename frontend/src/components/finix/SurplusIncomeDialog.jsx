// Surplus income: every credit to an income head that is NOT a sales invoice (bank interest, other income,
// bank receipts posted to income, manual journals). Bank lines can be moved to the right head from here.
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Search, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import HeadPicker from '@/components/finix/HeadPicker.jsx';
import { currentFinancialYearRange } from '@/lib/financialYear';

const APP_FONT = { fontFamily: 'inherit' };
const inr = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const SOURCE = { bank: ['Bank', '#e0f2fe', '#075985'], manual: ['Journal', '#f1f5f9', '#475569'], reversal: ['Reversal', '#fee2e2', '#991b1b'] };
const PAGE = 50;

export default function SurplusIncomeDialog({ open, onOpenChange, companies = [], companyId, isDark, onChanged }) {
  const [cid, setCid] = useState(companyId || '');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [ledgers, setLedgers] = useState([]);
  const [picks, setPicks] = useState({});
  const [busy, setBusy] = useState('');
  const [q, setQ] = useState('');
  const [shown, setShown] = useState(PAGE);

  useEffect(() => { if (open) setCid(companyId || companies[0]?.id || ''); }, [open, companyId, companies]);

  const load = useCallback(async () => {
    if (!cid) return;
    setLoading(true);
    try {
      const { from, to } = currentFinancialYearRange(new Date());
      const [split, coa] = await Promise.all([
        api.get('/reports/income-split', { params: { company_id: cid, date_from: from, date_to: to, detail: true }, cache: false }),
        api.get('/chart-of-accounts', { params: { company_id: cid } }).catch(() => ({ data: [] })),
      ]);
      setData(split.data);
      setLedgers(Array.isArray(coa.data) ? coa.data : (coa.data?.accounts || []));
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not load the surplus income list');
    } finally { setLoading(false); }
  }, [cid]);
  useEffect(() => { if (open) { setPicks({}); setQ(''); setShown(PAGE); load(); } }, [open, load]);

  // Sales heads are not offered: a receipt must settle its invoice, not be counted as sales again.
  const heads = useMemo(() => {
    const by = {};
    (ledgers || []).filter((a) => a && a.id && a.is_active !== false && a.type !== 'suspense'
      && !['9998', '1010', '1000'].includes(String(a.code))
      && !(a.type === 'income' && (String(a.code) === '4000' || a.sub_type === 'operating_income'))).forEach((a) => { (by[a.type] = by[a.type] || []).push(a); });
    Object.values(by).forEach((l) => l.sort((x, y) => String(x.name).localeCompare(String(y.name))));
    return by;
  }, [ledgers]);

  const items = useMemo(() => {
    const t = q.trim().toLowerCase();
    const list = data?.items || [];
    return t ? list.filter((i) => `${i.narration} ${i.bank_description || ''} ${i.account} ${i.code} ${i.date}`.toLowerCase().includes(t)) : list;
  }, [data, q]);

  const move = async (it, body, label) => {
    setBusy(it.entry_id + it.account_id);
    try {
      await api.post(`/bank-transactions/${it.bank_txn_id}/reclassify`, body);
      toast.success(label);
      await load();
      onChanged?.();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not move that line');
    } finally { setBusy(''); }
  };

  const th = `p-3 text-[10px] uppercase tracking-widest font-bold ${isDark ? 'text-slate-400' : 'text-slate-500'}`;
  const movable = (it) => it.source === 'bank' && it.bank_txn_id && !['sale', 'purchase', 'zte_sale', 'zte_purchase'].includes(it.matched_type);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-6xl max-h-[88vh] overflow-hidden flex flex-col" style={APP_FONT}>
        <DialogHeader>
          <DialogTitle style={APP_FONT}>Surplus income</DialogTitle>
          <DialogDescription>
            Income that did not come from a sales invoice. Move a bank line to the right head, or send it to Suspense so Re-match can settle it against its invoice.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-3">
          {companies.length > 1 && (
            <select value={cid} onChange={(e) => setCid(e.target.value)} style={{ ...APP_FONT, height: 36, padding: '0 10px', border: '1px solid #cbd5e1', borderRadius: 0, background: isDark ? '#0f172a' : '#fff', color: 'inherit', fontSize: 13 }}>
              {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
          <div className="relative flex-1 min-w-[200px]">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE); }} placeholder="Search narration or head"
              style={{ ...APP_FONT, width: '100%', height: 36, paddingLeft: 32, border: '1px solid #cbd5e1', borderRadius: 0, background: 'transparent', fontSize: 13 }} />
          </div>
          <div style={{ fontSize: 13 }}>
            <span className="text-slate-500">Surplus </span><b style={{ color: '#0e7490' }}>{inr(data?.surplus)}</b>
            <span className="text-slate-400"> · Sales book </span><b>{inr(data?.sales)}</b>
          </div>
        </div>

        {!!data?.by_head?.length && (
          <div className="flex flex-wrap gap-2">
            {data.by_head.map((h) => (
              <button key={h.account_id} type="button" onClick={() => setQ(h.name)} title="Show only this head"
                style={{ ...APP_FONT, border: 0, borderRadius: 0, background: '#ecfeff', color: '#0e7490', fontSize: 11, fontWeight: 700, padding: '4px 9px' }}>
                {h.name} · {inr(h.amount)}
              </button>
            ))}
          </div>
        )}

        <div className="overflow-auto flex-1 border" style={{ borderColor: isDark ? '#334155' : '#e2e8f0' }}>
          <table className="w-full text-sm" style={APP_FONT}>
            <thead className={isDark ? 'bg-slate-800' : 'bg-slate-50'}>
              <tr className="text-left">
                <th className={th}>Date</th><th className={th}>Narration</th><th className={th}>Head</th>
                <th className={`${th} text-right`}>Amount</th><th className={th} style={{ width: 380, minWidth: 380 }}>Reclassify</th>
              </tr>
            </thead>
            <tbody>
              {loading && <tr><td colSpan={5} className="p-8 text-center text-slate-400">Loading…</td></tr>}
              {!loading && !items.length && <tr><td colSpan={5} className="p-8 text-center text-slate-400">{data ? 'No surplus income in this period. Everything is from sales invoices.' : ''}</td></tr>}
              {!loading && items.slice(0, shown).map((it) => {
                const key = it.entry_id + it.account_id;
                const [label, bg, fg] = SOURCE[it.source] || [it.source, '#f1f5f9', '#475569'];
                const pick = picks[key];
                return (
                  <tr key={key} className={`border-t ${isDark ? 'border-slate-700' : 'border-slate-100'}`}>
                    <td className="p-3 whitespace-nowrap text-slate-500">{it.date}</td>
                    <td className="p-3 min-w-0">
                      <p className="font-medium truncate" style={{ maxWidth: 300 }} title={it.bank_description || it.narration}>{it.bank_description || it.narration}</p>
                      <span style={{ fontSize: 10, fontWeight: 700, padding: '1px 6px', background: bg, color: fg }}>{label}</span>
                      {it.note && <span className="text-xs text-amber-700 ml-2">{it.note}</span>}
                    </td>
                    <td className="p-3 whitespace-nowrap">{it.account}</td>
                    <td className="p-3 text-right font-bold whitespace-nowrap" style={{ color: it.amount >= 0 ? '#059669' : '#e11d48' }}>{inr(it.amount)}</td>
                    <td className="p-3">
                      {movable(it) ? (
                        <div className="flex items-center gap-2 flex-nowrap">
                          <HeadPicker heads={heads} width={180} value={pick || ''} ariaLabel="New head for this line" direction="credit"
                            onChange={(id) => setPicks((p) => ({ ...p, [key]: id }))} />
                          <button type="button" disabled={!pick || busy === key} title="Move to the chosen head"
                            onClick={() => move(it, { coa_account_id: pick }, 'Moved to the new head')}
                            style={{ ...APP_FONT, width: 36, height: 36, border: 0, borderRadius: 0, background: pick ? '#0e7490' : '#cbd5e1', color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', cursor: pick ? 'pointer' : 'not-allowed' }}>
                            <Check size={16} />
                          </button>
                          <button type="button" disabled={busy === key} title="Send to Suspense so Re-match can settle it against its invoice"
                            onClick={() => move(it, { to_suspense: true }, 'Sent to Suspense. Use Re-match parked lines on the Bank Accounts page to settle it.')}
                            style={{ ...APP_FONT, height: 36, padding: '0 10px', border: '1px solid #cbd5e1', borderRadius: 0, background: 'transparent', color: 'inherit', fontSize: 12, fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: 5, cursor: 'pointer' }}>
                            <Undo2 size={13} /> Suspense
                          </button>
                        </div>
                      ) : it.source === 'manual' ? (
                        <Link to="/journal-entries" className="text-xs underline text-sky-700">Open Journal Entries</Link>
                      ) : (
                        <span className="text-xs text-slate-400">Change it where it was entered</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {items.length > shown && (
            <div className="p-3 text-center">
              <button type="button" onClick={() => setShown((n) => n + PAGE)} style={{ ...APP_FONT, border: '1px solid #cbd5e1', borderRadius: 0, background: 'transparent', height: 34, padding: '0 14px', fontSize: 12, fontWeight: 600 }}>
                Show more ({items.length - shown} left)
              </button>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
