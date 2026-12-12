// Sales audit: lines the Sales page total up with Accounting Reports income, step by step, and
// names every invoice whose books entry is wrong. Opened from the Sales & Revenue card (as a
// "Books health" chip), the Sales page, and the Sales / Fee Income row of Accounting Reports.
import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, AlertTriangle, Loader2, Scale } from 'lucide-react';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import api from '@/lib/api';
import { Dialog, DialogContent, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';

const inr = (v) => `₹${Math.abs(Number(v) || 0).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 0 })}`;
const signed = (v) => `${Number(v) < 0 ? '− ' : Number(v) > 0 ? '+ ' : ''}${inr(v)}`;
const fmtD = (d) => { if (!d) return ''; const [y, m, dd] = String(d).slice(0, 10).split('-'); return `${dd}-${m}-${y}`; };

const REASON = {
  posted_twice: 'Posted twice',
  not_in_books: 'Not in the books',
  amount_differs: 'Invoice edited after posting',
  should_not_be_in_books: 'Cancelled or quotation, still in the books',
  dated_in_another_period: 'Booked on another date',
  invoice_deleted: 'Invoice deleted, entry left behind',
};

export function useSalesAudit(companyId, dateFrom, dateTo, enabled = true) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    if (!companyId || companyId === 'all' || !enabled) return;
    setLoading(true);
    try {
      const res = await api.get('/reports/sales-audit', { params: { company_id: companyId, date_from: dateFrom, date_to: dateTo }, cache: false, _silent: true });
      setData(res.data);
    } catch { setData(null); } finally { setLoading(false); }
  }, [companyId, dateFrom, dateTo, enabled]);
  useEffect(() => { setData(null); load(); }, [load]);
  return { data, loading, reload: load };
}

export function SalesAuditDialog({ open, onOpenChange, companyId, dateFrom, dateTo, onFixed }) {
  const { data, loading, reload } = useSalesAudit(companyId, dateFrom, dateTo, open);
  const [fixing, setFixing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const navigate = useNavigate();
  const removeLeftover = async () => {
    if (!data?.leftover_count) return;
    if (!window.confirm(`Remove ${data.leftover_count} leftover reversal entr${data.leftover_count === 1 ? 'y' : 'ies'} (${inr(data.leftover_total)})? Each one cancels an entry that no longer exists. This is recorded in the audit trail.`)) return;
    setRemoving(true);
    try {
      const { data: res } = await api.post('/reports/sales-audit/remove-leftover', { company_id: companyId, date_from: dateFrom, date_to: dateTo });
      if (res.refused?.length) toast.error(`${res.removed} removed, ${res.refused.length} refused: ${res.refused[0].reason}`);
      else toast.success(`${res.removed} leftover entr${res.removed === 1 ? 'y' : 'ies'} removed`);
      await reload();
      onFixed?.();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Could not remove them — nothing was changed'); } finally { setRemoving(false); }
  };
  const fix = async () => {
    setFixing(true);
    try {
      await api.post('/finix/ai/resync', null, { params: { company_id: companyId } });
      toast.success('Books re-posted from the invoices');
      await reload();
      onFixed?.();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Re-post failed — nothing was changed'); } finally { setFixing(false); }
  };
  const reimb = (data?.other_income_heads || []).filter((h) => /reimb/i.test(h.name || ''));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl rounded-none sm:rounded-none p-0 overflow-hidden !flex flex-col max-h-[92dvh] gap-0" data-testid="sales-audit-dialog">
        <DialogTitle className="sr-only">Why the Sales page and Accounting Reports differ</DialogTitle>
        <DialogDescription className="sr-only">Step by step from the Sales page total to the income in Accounting Reports.</DialogDescription>
        <div className="bg-[#0d3b66] text-white px-5 py-4 shrink-0 pr-14">
          <p className="text-[10px] uppercase tracking-widest text-white/60">Finix · Audit{data ? ` · ${fmtD(data.date_from)} → ${fmtD(data.date_to)}` : ''}</p>
          <h2 className="font-bold text-lg">Why the Sales page and Accounting Reports differ</h2>
        </div>
        <div className="p-5 space-y-4 text-sm overflow-y-auto min-h-0 flex-1">
          {!data ? (
            <p className="flex items-center gap-2 text-slate-500">{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Scale className="w-4 h-4" />}{loading ? 'Comparing the invoices with the books…' : 'The audit is not available for this selection. Choose one company and try again.'}</p>
          ) : (
            <>
              <table className="w-full border-collapse"><tbody>
                {data.steps.map((s) => (
                  <tr key={s.key} className={s.key === 'total_income' ? 'bg-[#0d3b66] text-white font-bold' : s.subtotal ? 'bg-slate-100 font-bold' : ''}>
                    <td className={`px-3 py-2 ${s.key === 'total_income' ? '' : 'border border-slate-200'} ${!s.subtotal && s.key !== 'sales_page' ? 'text-slate-600' : ''}`}>{s.label}
                      {s.key === 'posting' && data.findings_total > 0 && <span className="text-amber-700"> ({data.findings_total} listed below)</span>}
                      {s.key === 'leftover' && data.leftover_count > 0 && <span className="text-rose-700"> ({data.leftover_count} listed below)</span>}</td>
                    <td className={`px-3 py-2 text-right font-mono whitespace-nowrap ${s.key === 'total_income' ? '' : 'border border-slate-200'} ${(s.key === 'posting' || s.key === 'leftover') && s.amount ? (s.key === 'leftover' ? 'text-rose-700' : 'text-amber-700') : ''}`}>
                      {s.subtotal || s.key === 'sales_page' ? inr(s.amount) : (Math.abs(s.amount) < 0.005 ? '—' : signed(s.amount))}</td>
                  </tr>
                ))}
              </tbody></table>
              <p className="text-[12px] text-slate-500">Invoices in this period: {data.counts.regular} regular, {data.counts.credit_note} credit note, {data.counts.cancelled} cancelled ({inr(data.excluded.cancelled)}), {data.counts.quotation} proforma/estimate ({inr(data.excluded.quotations)}). Cancelled invoices and quotations never reach the books.</p>
              {data.leftover_count > 0 && (
                <div className="border border-rose-300 bg-rose-50 px-3 py-3 text-[12.5px] leading-relaxed" data-testid="sales-audit-leftover">
                  <p className="font-bold text-rose-800">{data.leftover_count} leftover reversal entr{data.leftover_count === 1 ? 'y' : 'ies'} pulling Sales down by {inr(data.leftover_total)}</p>
                  <p className="text-rose-900 mt-0.5">Each one cancels an entry that was deleted earlier, so nothing is left for it to cancel. This is why the Sales line in Accounting Reports is lower than your invoices. Remove them and Sales goes back to the invoice figure.</p>
                  <ul className="mt-2 space-y-1">
                    {data.leftover.slice(0, 8).map((x) => (
                      <li key={x.entry_id} className="flex justify-between gap-3 text-[11.5px]"><span className="truncate">{fmtD(x.date)} · {x.narration}</span><b className="font-mono shrink-0">{inr(x.amount)}</b></li>
                    ))}
                  </ul>
                  {data.leftover_count > 8 && <p className="text-[11px] text-rose-800 mt-1">Showing 8 of {data.leftover_count}.</p>}
                  <div className="flex flex-wrap gap-2 mt-3">
                    <button type="button" disabled={removing} onClick={removeLeftover} data-testid="sales-audit-remove-leftover"
                      className="px-3 py-1.5 text-xs font-bold text-white bg-rose-700 hover:bg-rose-800 disabled:opacity-50">{removing ? 'Removing…' : `✓ Remove ${data.leftover_count} leftover entr${data.leftover_count === 1 ? 'y' : 'ies'}`}</button>
                    <button type="button" onClick={() => navigate(`/journal-entries?ids=${data.leftover.map((x) => x.entry_id).join(',')}`)} data-testid="sales-audit-open-leftover"
                      className="px-3 py-1.5 text-xs font-bold border border-rose-700 text-rose-800 hover:bg-rose-100">Open them in Journal Entries</button>
                  </div>
                </div>
              )}
              {data.findings.length === 0 ? (
                <div className="border border-emerald-200 bg-emerald-50 text-emerald-800 px-3 py-2.5 text-[13px] flex gap-2"><CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />Every invoice in this period is in the books exactly once, at the right amount. The remaining difference is GST, credit notes and income that is not from sales.</div>
              ) : (
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-widest text-slate-500 mb-2">Invoices to fix</p>
                  <div className="overflow-x-auto"><table className="w-full border-collapse text-[12px]">
                    <thead><tr className="bg-slate-50 font-semibold text-left">
                      {['Invoice', 'What is wrong', 'Should be', 'In books'].map((h, i) => <th key={h} className={`border border-slate-200 px-2 py-1.5 ${i > 1 ? 'text-right' : ''}`}>{h}</th>)}</tr></thead>
                    <tbody>{data.findings.slice(0, 60).map((f) => (
                      <tr key={`${f.invoice_id}-${f.reason}`}>
                        <td className="border border-slate-200 px-2 py-1.5 font-mono">{f.invoice_no || '—'}<span className="block text-[10px] text-slate-400 font-sans truncate max-w-[180px]">{f.client}</span></td>
                        <td className="border border-slate-200 px-2 py-1.5 text-amber-700">{REASON[f.reason] || f.reason}</td>
                        <td className="border border-slate-200 px-2 py-1.5 text-right font-mono">{inr(f.should_be_in_books)}</td>
                        <td className="border border-slate-200 px-2 py-1.5 text-right font-mono">{inr(f.in_books)}</td>
                      </tr>))}</tbody></table></div>
                  {data.findings_total > 60 && <p className="text-[11px] text-slate-500 mt-1">Showing the first 60 of {data.findings_total}.</p>}
                </div>
              )}
              {reimb.length > 0 && (
                <div className="border border-amber-200 bg-amber-50 text-amber-800 px-3 py-2.5 text-[12.5px] leading-relaxed flex gap-2">
                  <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                  <span><b>Check these heads:</b> {reimb.map((h) => `${h.name} (${inr(h.amount)})`).join(', ')}. If this is money you paid for clients and got back, it is normally not income. Moving it to a client-advance head stops profit from being overstated.</span>
                </div>
              )}
            </>
          )}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t border-slate-200 bg-slate-50 shrink-0">
          <Button type="button" variant="outline" className="rounded-none" onClick={() => onOpenChange(false)}>Close</Button>
          {data && data.findings.length > 0 && (
            <Button type="button" className="rounded-none text-white bg-[#0d3b66] hover:bg-[#0a2f52]" disabled={fixing} onClick={fix} data-testid="sales-audit-fix">
              {fixing ? <Loader2 className="w-4 h-4 animate-spin" /> : `✓ Re-post ${data.findings_total} from invoices`}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** variant: "chip" (status on the Sales & Revenue card), "button" (Sales page) or "link" (Accounting Reports row). */
export default function SalesAudit({ companyId, dateFrom, dateTo, variant = 'button', onFixed }) {
  const [open, setOpen] = useState(false);
  const status = useSalesAudit(companyId, dateFrom, dateTo, variant === 'chip');
  if (!companyId || companyId === 'all') return null;
  let trigger;
  if (variant === 'chip') {
    const bad = status.data && !status.data.clean;
    trigger = (
      <button type="button" onClick={() => setOpen(true)} data-testid="books-health-chip" title="Check the sales figures against the invoices"
        className={`inline-flex items-center gap-1 border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${!status.data ? 'border-slate-300 text-slate-500' : bad ? 'border-amber-400 text-amber-700 bg-amber-50' : 'border-emerald-400 text-emerald-700 bg-emerald-50'}`}>
        {!status.data ? <Loader2 className={`w-3 h-3 ${status.loading ? 'animate-spin' : ''}`} /> : bad ? <AlertTriangle className="w-3 h-3" /> : <CheckCircle2 className="w-3 h-3" />}
        Books health{status.data && bad ? ` · ${(status.data.findings_total || 0) + (status.data.leftover_count || 0)} to fix` : ''}
      </button>
    );
  } else if (variant === 'link') {
    trigger = <button type="button" onClick={() => setOpen(true)} data-testid="sales-audit-link" className="ml-2 border border-[#0d3b66] px-1.5 py-0.5 text-[11px] font-bold text-[#0d3b66] hover:bg-blue-50"><Scale className="inline w-3 h-3 mr-1" />Audit</button>;
  } else {
    trigger = <button type="button" onClick={() => setOpen(true)} data-testid="sales-audit-button" className="inline-flex items-center gap-1.5 border border-[#0d3b66] px-3 py-1.5 text-xs font-bold text-[#0d3b66] hover:bg-blue-50"><Scale className="w-3.5 h-3.5" />Audit: Sales vs books</button>;
  }
  return (<>{trigger}{open && <SalesAuditDialog open={open} onOpenChange={setOpen} companyId={companyId} dateFrom={dateFrom} dateTo={dateTo} onFixed={onFixed} />}</>);
}
