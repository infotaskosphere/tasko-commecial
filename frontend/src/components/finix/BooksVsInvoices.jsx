// "Books vs Invoices": the dashboard figures (from the ledger) next to the Sales register, on the
// same company and period, with every invoice whose books entry is missing or different.
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, Info, Loader2, RefreshCw, Scale } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';

const inr = (v) => (v == null ? '—' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 0 })}`);
const fmtD = (d) => {
  if (!d) return '';
  const [y, m, dd] = String(d).slice(0, 10).split('-');
  return `${dd}-${m}-${y}`;
};

const KIND = {
  not_posted: 'Not in the books',
  amount_differs: 'Amount differs',
  date_differs: 'Booked on another date',
  duplicate: 'Posted twice',
  paid_plus_due: 'Received + due ≠ total',
};

export default function BooksVsInvoices({ companyId, dateFrom, dateTo, isDark, onFixed }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [fixing, setFixing] = useState(false);
  const [open, setOpen] = useState(false);

  const load = useCallback(async () => {
    if (!companyId) return;
    setLoading(true);
    try {
      const res = await api.get('/reports/books-vs-invoices', {
        params: { company_id: companyId, date_from: dateFrom, date_to: dateTo }, cache: false, _silent: true,
      });
      setData(res.data);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [companyId, dateFrom, dateTo]);

  useEffect(() => { setData(null); load(); }, [load]);

  const fix = async () => {
    setFixing(true);
    try {
      await api.post('/finix/ai/resync', null, { params: { company_id: companyId } });
      toast.success('Books re-posted from the invoices');
      await load();
      onFixed?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Re-sync failed.');
    } finally {
      setFixing(false);
    }
  };

  if (!companyId) return null;
  const card = `rounded-2xl border shadow-sm ${isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200'}`;
  if (!data || !Array.isArray(data.rows)) {
    return (
      <div className={`${card} p-4 text-xs text-slate-500 flex items-center gap-2`}>
        {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Scale className="w-4 h-4" />}
        {loading ? 'Comparing the books with the invoices…' : 'Books vs invoices check is not available.'}
      </div>
    );
  }

  const fixable = (data.issue_counts?.not_posted || 0) + (data.issue_counts?.amount_differs || 0)
    + (data.issue_counts?.date_differs || 0) + (data.issue_counts?.duplicate || 0) + (data.orphan_entries || 0);
  const sr = data.cash_bank?.system_receipts || {};

  return (
    <div className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4">
        <div className="flex items-center gap-2">
          {data.all_clear ? <CheckCircle2 className="w-5 h-5 text-emerald-500" /> : <AlertTriangle className="w-5 h-5 text-amber-500" />}
          <div>
            <p className="text-sm font-bold">Books vs Invoices — {fmtD(data.date_from)} to {fmtD(data.date_to)}</p>
            <p className="text-[11px] text-slate-500">The cards above come from the books. This compares them with the Sales register for the same company and period.</p>
          </div>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={load} disabled={loading} className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-slate-600 dark:hover:bg-slate-700">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />Check again
          </button>
          {fixable > 0 && (
            <button type="button" onClick={fix} disabled={fixing} className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60">
              {fixing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}Re-post {fixable} from invoices
            </button>
          )}
        </div>
      </div>

      <div className="overflow-x-auto px-5 pt-3">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-[10px] uppercase tracking-wide text-slate-500">
              <th className="py-1.5 pr-3">Figure</th>
              <th className="py-1.5 pr-3 text-right">Invoices (Sales register)</th>
              <th className="py-1.5 pr-3 text-right">Books (dashboard)</th>
              <th className="py-1.5 pr-3 text-right">Difference</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.key} className="border-t border-slate-100 dark:border-slate-700/70" title={r.note}>
                <td className="py-2 pr-3 font-medium">{r.label}<p className="text-[10px] font-normal text-slate-400">{r.note}</p></td>
                <td className="py-2 pr-3 text-right font-mono">{inr(r.invoices)}</td>
                <td className="py-2 pr-3 text-right font-mono">{inr(r.books)}</td>
                <td className={`py-2 pr-3 text-right font-mono font-bold ${r.matches ? 'text-emerald-600' : 'text-rose-600'}`}>
                  {r.matches ? 'Matches' : inr(r.difference)}
                </td>
              </tr>
            ))}
            <tr className="border-t border-slate-100 dark:border-slate-700/70">
              <td className="py-2 pr-3 font-medium">Cash &amp; bank as on {fmtD(data.date_to)}<p className="text-[10px] font-normal text-slate-400">Books vs the balances of your uploaded bank statements.</p></td>
              <td className="py-2 pr-3 text-right font-mono">{data.cash_bank?.bank_statements == null ? '—' : inr(data.cash_bank.bank_statements)}</td>
              <td className="py-2 pr-3 text-right font-mono">{inr(data.cash_bank?.books)}</td>
              <td className="py-2 pr-3 text-right font-mono text-slate-500">{data.cash_bank?.bank_statements == null ? '—' : inr((data.cash_bank.books || 0) - (data.cash_bank.bank_statements || 0))}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="space-y-1.5 px-5 py-3 text-[11px] text-slate-600 dark:text-slate-300">
        <p className="flex gap-1.5"><Info className="w-3.5 h-3.5 shrink-0 mt-0.5 text-sky-500" />
          <span>Invoices in this period: <b>{data.register.count}</b>, total incl. GST <b>{inr(data.register.gross)}</b> = {inr(data.register.taxable)} before GST + {inr(data.register.gst)} GST.
            {data.outside_period?.count > 0 && <> Not counted here: <b>{data.outside_period.count}</b> invoice(s) dated outside this period ({inr(data.outside_period.gross)}).</>}
            {data.other_companies?.count > 0 && <> The Sales page also adds <b>{data.other_companies.count}</b> invoice(s) of your other companies ({inr(data.other_companies.gross)}).</>}
          </span>
        </p>
        {Math.abs(data.sales_not_from_invoices || 0) > 0.5 && (
          <p className="flex gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-500" />
            <span><b>{inr(data.sales_not_from_invoices)}</b> of the books' Sales was posted by journal entries / Finix AI, not by an invoice. Check <Link to="/journal-entries" className="underline">Journal Entries</Link> for account 4000.</span>
          </p>
        )}
        {sr.count > 0 && (
          <p className="flex gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-500" />
            <span><b>{sr.count}</b> receipt(s) worth <b>{inr(sr.amount)}</b> were created by the system because invoices were marked paid without a receipt (mostly imported invoices). They are dated on the invoice date and credited to the general Bank account, so Cash &amp; Bank may not match your bank statement.</span>
          </p>
        )}
        {data.orphan_entries > 0 && (
          <p className="flex gap-1.5"><AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-500" />
            <span><b>{data.orphan_entries}</b> sales entr{data.orphan_entries === 1 ? 'y' : 'ies'} in the books belong to invoices that no longer exist. Re-post removes them.</span>
          </p>
        )}
      </div>

      {data.issues_total > 0 && (
        <div className="border-t border-slate-100 px-5 py-3 dark:border-slate-700/70">
          <button type="button" onClick={() => setOpen((v) => !v)} className="flex w-full items-center justify-between text-xs font-semibold">
            <span>{data.issues_total} invoice(s) to look at: {Object.entries(data.issue_counts).map(([k, n]) => `${n} ${KIND[k] || k}`).join(' · ')}</span>
            {open ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </button>
          {open && (
            <div className="mt-2 max-h-80 overflow-y-auto">
              <table className="w-full text-[11px]">
                <thead><tr className="text-left text-[10px] uppercase text-slate-500">
                  <th className="py-1 pr-2">Invoice</th><th className="py-1 pr-2">Client</th><th className="py-1 pr-2">Date</th>
                  <th className="py-1 pr-2 text-right">Invoice</th><th className="py-1 pr-2 text-right">Books</th><th className="py-1">Issue</th>
                </tr></thead>
                <tbody>
                  {data.issues.map((i, n) => (
                    <tr key={`${i.invoice_id}-${i.kind}-${n}`} className="border-t border-slate-100 dark:border-slate-700/60">
                      <td className="py-1 pr-2 font-mono">{i.invoice_no || '—'}</td>
                      <td className="py-1 pr-2 truncate max-w-[180px]">{i.client_name}</td>
                      <td className="py-1 pr-2">{fmtD(i.invoice_date)}</td>
                      <td className="py-1 pr-2 text-right font-mono">{inr(i.invoice_amount)}</td>
                      <td className="py-1 pr-2 text-right font-mono">{i.books_amount == null ? '—' : inr(i.books_amount)}</td>
                      <td className="py-1"><span className="font-semibold text-rose-600">{KIND[i.kind] || i.kind}</span> <span className="text-slate-500">{i.detail}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.issues_total > data.issues.length && <p className="pt-1 text-[10px] text-slate-500">Showing the first {data.issues.length}.</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
