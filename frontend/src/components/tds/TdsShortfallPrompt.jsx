import React, { useEffect, useRef, useState } from 'react';
import { Check } from 'lucide-react';
import api from '@/lib/api';

const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const pct = (v) => `${+Number(v).toFixed(2)}%`;

/**
 * "Less than the invoice. Is it TDS?" Asked only when what is being paid or received is short of what is due
 * by an amount that matches a TDS rate on the taxable value. Nothing is booked from here: it reports the
 * user's choice to the parent through `onChange({ apply, section, amount })`; the parent sends it with the payment.
 *
 *   side: 'sale' (customer paid less, TDS receivable) | 'purchase' (we paid less, TDS payable)
 */
export default function TdsShortfallPrompt({ side, invoiceId, amount, date, onChange, onDetect, compact = false }) {
  const [info, setInfo] = useState(null);
  const [apply, setApply] = useState(true);
  const [section, setSection] = useState('');
  const seq = useRef(0);

  useEffect(() => {
    const amt = parseFloat(amount);
    if (!invoiceId || !amt || amt <= 0) { setInfo(null); return undefined; }
    const my = ++seq.current;
    const t = setTimeout(() => {
      api.post('/tds/shortfall-check', { side, invoice_id: invoiceId, amount: amt, payment_date: date || '' })
        .then(({ data }) => {
          if (my !== seq.current) return;
          const hit = data?.matches?.length ? data : null;
          setInfo(hit);
          setSection(hit ? hit.matches[0].section : '');
          setApply(true);
        })
        .catch(() => { if (my === seq.current) setInfo(null); });
    }, 350);
    return () => clearTimeout(t);
  }, [side, invoiceId, amount, date]);

  const pick = info?.matches?.find((m) => m.section === section) || info?.matches?.[0];
  const tdsAmount = info ? info.shortfall : 0;
  const active = !!(info && pick && apply);

  useEffect(() => { onChange?.(active ? { apply: true, section: pick.section, amount: tdsAmount } : { apply: false }); },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [active, pick?.section, tdsAmount]);
  useEffect(() => { onDetect?.(!!info); }, [info]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!info || !pick) return null;
  const sale = side === 'sale';
  const bankIn = info.amount;
  const Opt = ({ on, onClick, title, children }) => (
    <div role="radio" aria-checked={on} tabIndex={0} onClick={onClick}
      onKeyDown={(e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); onClick(); } }}
      className={`w-full text-left flex gap-2.5 px-3 py-2 mx-0 border cursor-pointer ${on ? 'border-2 border-[#0d3b66] bg-blue-50 dark:bg-slate-800' : 'border-slate-300 bg-white dark:bg-slate-900 dark:border-slate-600'}`}>
      <span className={`mt-0.5 h-4 w-4 flex-shrink-0 border-2 flex items-center justify-center ${on ? 'bg-[#0d3b66] border-[#0d3b66]' : 'border-slate-500'}`}>
        {on && <Check className="h-3 w-3 text-white" strokeWidth={4} />}
      </span>
      <span className="text-xs text-slate-800 dark:text-slate-100"><b className="text-[13px]">{title}</b>{children}</span>
    </div>
  );

  return (
    <div className="border border-amber-600 bg-amber-50 dark:bg-amber-950/30" data-testid="tds-shortfall-prompt">
      <div className="bg-[#0d3b66] text-white text-[13px] font-bold px-3 py-2">
        Short by {inr(info.shortfall)} · looks like TDS under {pick.section} ({pct(pick.rate)} of taxable {inr(info.taxable)})
      </div>
      <div className="px-3 pt-2.5 pb-3 space-y-2">
        <p className="text-xs text-amber-900 dark:text-amber-200 leading-relaxed">
          {sale ? 'Your customer may have deducted TDS.' : 'Did you deduct TDS from this payment?'} Should the balance be treated as TDS?
        </p>
        <Opt on={apply} onClick={() => setApply(true)} title={<>Yes, {inr(tdsAmount)} is TDS</>}>
          {info.matches.length > 1 ? (
            <select value={pick.section} onClick={(e) => e.stopPropagation()} onChange={(e) => { setSection(e.target.value); setApply(true); }}
              className="ml-2 inline-block w-auto max-w-full border border-slate-400 bg-white dark:bg-slate-800 text-[11.5px] px-1.5 py-0.5 font-medium">
              {info.matches.map((m) => <option key={m.section} value={m.section}>{m.section} · {pct(m.rate)} · {m.label}</option>)}
            </select>
          ) : <span className="ml-2 border border-slate-400 bg-white dark:bg-slate-800 text-[11.5px] px-1.5 py-0.5">{pick.section} · {pct(pick.rate)}</span>}
          <span className="block text-[11px] text-slate-600 dark:text-slate-300 mt-0.5">
            {sale ? `Invoice becomes fully paid. ${inr(tdsAmount)} goes to TDS Receivable.`
              : `Bill becomes fully paid. ${inr(tdsAmount)} stays in TDS Payable until you deposit it (by the 7th of next month).`}
          </span>
        </Opt>
        <Opt on={!apply} onClick={() => setApply(false)} title="No, it is a part payment">
          <span className="block text-[11px] text-slate-600 dark:text-slate-300 mt-0.5">{inr(info.shortfall)} stays due {sale ? 'on the invoice' : 'to the supplier'}.</span>
        </Opt>
        {apply && !compact && (
          <div className="border border-slate-300 bg-white dark:bg-slate-900 text-[11px]">
            <div className="bg-slate-100 dark:bg-slate-800 px-2.5 py-1 font-bold text-[9.5px] uppercase tracking-wider text-slate-600 dark:text-slate-300">What will be booked</div>
            <table className="w-full"><tbody>
              {(sale ? [
                ['Dr Bank', bankIn], ['Dr TDS Receivable', tdsAmount], ['    Cr Accounts Receivable', bankIn + tdsAmount],
              ] : [
                ['Dr Accounts Payable', bankIn + tdsAmount], ['    Cr Bank Accounts', bankIn], [`    Cr TDS Payable (${pick.section})`, tdsAmount],
              ]).map(([l, v]) => (
                <tr key={l} className="border-t border-slate-200 dark:border-slate-700">
                  <td className="px-2.5 py-0.5 whitespace-pre text-slate-700 dark:text-slate-200">{l}</td>
                  <td className="px-2.5 py-0.5 text-right tabular-nums text-slate-700 dark:text-slate-200">{Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td>
                </tr>
              ))}
            </tbody></table>
          </div>
        )}
      </div>
    </div>
  );
}
