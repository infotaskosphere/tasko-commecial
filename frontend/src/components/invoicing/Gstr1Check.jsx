import React from 'react';
import { CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';

const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

/**
 * "Check before filing" panel for the GSTR-1 tab. Reads GET /gst-returns/gstr1, which works the
 * return out from the books, so a person who does not know the rules still sees what to fix.
 */
export default function Gstr1Check({ data, error, loading }) {
  if (!data && !error && !loading) return null;
  const issues = data?.issues || [];
  const fixes = issues.filter((i) => i.severity === 'fix');
  const checks = issues.filter((i) => i.severity !== 'fix');
  const o = data?.totals?.outward || {};
  const tiles = data ? [
    { k: 'Outward taxable value', v: inr(o.taxable), s: 'invoices + debit notes − credit notes' },
    { k: 'Tax on outward supplies', v: inr(data.totals.tax), s: `IGST ${inr(o.igst)} · CGST ${inr(o.cgst)} · SGST ${inr(o.sgst)}` },
    { k: 'Nil-rated / exempt', v: inr(data.totals.nil_exempt?.taxable), s: 'tax invoices carrying no GST' },
    { k: 'Documents counted', v: data.counts.documents, s: `${data.counts.b2b} B2B · ${data.counts.b2cl} B2CL · ${data.counts.credit_debit_notes} notes` },
  ] : [];

  return (
    <div className="border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900" data-testid="gstr1-check">
      <div className="bg-[#0d3b66] text-white px-4 py-2.5 flex items-center justify-between gap-3 flex-wrap">
        <span className="text-sm font-bold">GSTR-1 check · from your books</span>
        {data && (
          data.ready_to_file
            ? <span className="inline-flex items-center gap-1.5 text-xs font-bold bg-emerald-600 px-2 py-1"><CheckCircle2 className="h-3.5 w-3.5" /> Ready to file</span>
            : <span className="inline-flex items-center gap-1.5 text-xs font-bold bg-rose-600 px-2 py-1"><XCircle className="h-3.5 w-3.5" /> {fixes.length} to fix before filing</span>
        )}
      </div>
      <div className="p-4 space-y-3">
        {loading && !data && <p className="text-xs text-slate-500">Checking your books…</p>}
        {error && <p className="text-xs text-rose-600">{error}</p>}
        {data && (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {tiles.map((t) => (
                <div key={t.k} className="border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{t.k}</p>
                  <p className="text-lg font-black text-slate-800 dark:text-slate-100 mt-0.5">{t.v}</p>
                  <p className="text-[10px] text-slate-500 mt-0.5">{t.s}</p>
                </div>
              ))}
            </div>
            {issues.length === 0 ? (
              <p className="text-xs text-emerald-700 dark:text-emerald-400 flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4" /> Every invoice has a valid GSTIN, the right tax type for the buyer's state, an HSN/SAC and a unique number.
              </p>
            ) : (
              <ul className="divide-y divide-slate-200 dark:divide-slate-700 border border-slate-200 dark:border-slate-700">
                {[...fixes, ...checks].map((i, n) => (
                  <li key={n} className="flex items-start gap-2 px-3 py-2 text-xs">
                    {i.severity === 'fix'
                      ? <XCircle className="h-4 w-4 text-rose-600 flex-shrink-0" />
                      : <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0" />}
                    <span className="text-slate-700 dark:text-slate-200">
                      {i.invoice_no && <b className="mr-1">{i.invoice_no}</b>}
                      {i.client && <span className="text-slate-500 mr-1">({i.client})</span>}
                      {i.message}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {(data.notes || []).map((n) => <p key={n} className="text-[10px] text-slate-500">{n}</p>)}
          </>
        )}
      </div>
    </div>
  );
}
