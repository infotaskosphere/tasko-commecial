// TaxCheckPanel.jsx — what Finix read from the bill about tax: HSN/SAC, GST rate, and the TDS to consider.
// Display only: nothing here changes the bill or posts anything. TDS is a suggestion for the person paying
// the supplier (deduct it from the payment and deposit it with the government).
import React from 'react';
import { CheckCircle2, AlertTriangle, Info } from 'lucide-react';

const money = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const SOURCE_TEXT = { amounts: 'worked out from the amounts', printed: 'as printed on the bill', mixed: 'more than one rate on this bill' };

function Tile({ label, value, sub, tone = '' }) {
  return (
    <div className="border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 p-2.5 min-w-0">
      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-500">{label}</p>
      <p className={`text-lg font-bold mt-0.5 truncate ${tone}`}>{value}</p>
      {sub ? <p className="text-[11px] text-slate-500 mt-0.5 leading-snug">{sub}</p> : null}
    </div>
  );
}

function Tag({ tone, children }) {
  const tones = {
    ok: 'text-emerald-700 border-emerald-300 bg-emerald-50',
    warn: 'text-amber-700 border-amber-300 bg-amber-50',
    info: 'text-blue-700 border-blue-200 bg-blue-50',
  };
  return <span className={`inline-flex items-center gap-1 border px-2 py-0.5 text-[11px] font-bold ${tones[tone] || tones.info}`}>{children}</span>;
}

export default function TaxCheckPanel({ intel }) {
  if (!intel) return null;
  const codes = intel.hsn_sac || [];
  const primary = codes[0];
  const tds = intel.tds || null;
  const items = intel.line_items || [];
  const rate = intel.gst_rate;
  const mixed = !!intel.mixed_rate;
  if (!primary && rate == null && !mixed && !tds) return null;

  const rateValue = mixed ? 'Mixed' : (rate == null ? '—' : `${rate}%`);
  const tdsApplies = !!(tds && tds.applicable);
  return (
    <div className="border border-slate-300 dark:border-slate-600" data-testid="tax-check">
      <div className="px-3 py-2 text-[13px] font-bold text-white" style={{ background: '#0D3B66' }}>Tax check · read from the bill</div>
      <div className="p-3 space-y-3 bg-slate-50 dark:bg-slate-800/40">
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-2">
          <Tile label="HSN / SAC" value={primary ? primary.code : 'Not found'}
            sub={primary ? `${primary.kind}${codes.length > 1 ? ` · +${codes.length - 1} more on the bill` : ''}` : 'Add it if the bill shows one'} />
          <Tile label="GST rate" value={rateValue} sub={SOURCE_TEXT[intel.rate_source] || (rate == null ? 'Could not be told from the amounts' : '')} />
          {tds ? (
            <Tile label="TDS to deduct" value={tdsApplies ? money(tds.amount) : 'None yet'}
              tone={tdsApplies ? 'text-amber-700' : ''}
              sub={`${tds.label}${tdsApplies && tds.rate != null ? ` · ${+(Number(tds.rate) * 100).toFixed(2)}% of the taxable value` : ''}`} />
          ) : (
            <Tile label="TDS" value="Not expected" sub="No TDS section fits this bill" />
          )}
          {tds && tds.paid_earlier_this_year != null ? (
            <Tile label="Billed by this supplier this year" value={money(tds.paid_earlier_this_year)}
              sub={tds.deductee_type && tds.deductee_type !== 'unknown' ? `Supplier type: ${tds.deductee_type}` : 'Supplier type unknown'} />
          ) : <Tile label="Items" value={items.length || '—'} sub={items.length ? 'read from the item table' : 'item lines not read'} />}
        </div>

        <div className="flex flex-wrap gap-1.5">
          {primary ? <Tag tone="ok"><CheckCircle2 className="h-3 w-3" /> HSN/SAC found</Tag> : <Tag tone="info"><Info className="h-3 w-3" /> No HSN/SAC on the bill</Tag>}
          {mixed ? <Tag tone="warn"><AlertTriangle className="h-3 w-3" /> Several GST rates</Tag>
            : rate != null ? <Tag tone="ok"><CheckCircle2 className="h-3 w-3" /> Rate is a valid GST slab</Tag> : null}
          {tdsApplies ? <Tag tone="warn"><AlertTriangle className="h-3 w-3" /> TDS applies — deduct when paying</Tag> : null}
          {tds && tds.requires_review ? <Tag tone="info"><Info className="h-3 w-3" /> TDS needs your check</Tag> : null}
        </div>

        {tds ? (
          <p className="text-xs text-slate-600 dark:text-slate-300 leading-snug">
            {tds.reason}{tds.engine_reason ? ` ${tds.engine_reason}` : ''}{tds.note ? ` ${tds.note}` : ''}
            {tdsApplies ? ' Pay the supplier the bill value less this TDS and deposit the TDS with the government by the 7th of next month.' : ''}
          </p>
        ) : null}

        {items.length > 0 ? (
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="bg-slate-100 dark:bg-slate-800 text-[10px] uppercase tracking-wider text-slate-500">
                <th className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-left">Item</th>
                <th className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-left">HSN/SAC</th>
                <th className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-right">Taxable</th>
                <th className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-right">GST</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, i) => (
                <tr key={i}>
                  <td className="border border-slate-200 dark:border-slate-700 px-2 py-1">{it.description || '—'}</td>
                  <td className="border border-slate-200 dark:border-slate-700 px-2 py-1 font-mono">{it.hsn_sac || '—'}</td>
                  <td className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-right font-mono">{money(it.taxable_amount)}</td>
                  <td className="border border-slate-200 dark:border-slate-700 px-2 py-1 text-right">{it.gst_rate == null ? '—' : `${it.gst_rate}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </div>
  );
}
