// CashForecastWeekly.jsx — the 13-week cash forecast: when cash is lowest, when it first runs short,
// what is expected to come in and go out each week, and every assumption behind the numbers.
import React, { useState } from 'react';
import {
  ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine,
} from 'recharts';
import { AlertTriangle } from 'lucide-react';

const fmtD = (iso) => {
  try { return new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }); } catch { return iso; }
};
const shortMoney = (v) => {
  const n = Number(v || 0); const a = Math.abs(n);
  const s = a >= 1e7 ? `${(a / 1e7).toFixed(2)} Cr` : a >= 1e5 ? `${(a / 1e5).toFixed(2)} L` : a >= 1e3 ? `${(a / 1e3).toFixed(1)}K` : `${a.toFixed(0)}`;
  return `${n < 0 ? '-' : ''}₹${s}`;
};

function Tile({ label, value, sub, tone = '', isDark }) {
  return (
    <div className={`border p-3 min-w-0 ${isDark ? 'border-slate-600 bg-slate-900/60' : 'border-slate-300 bg-white'}`}>
      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-500">{label}</p>
      <p className={`text-lg font-bold mt-0.5 font-mono truncate ${tone}`}>{value}</p>
      {sub ? <p className="text-[11px] text-slate-500 mt-0.5 leading-snug">{sub}</p> : null}
    </div>
  );
}

export default function CashForecastWeekly({ forecast, isDark, fmtC }) {
  const [showAll, setShowAll] = useState(false);
  const [showWhy, setShowWhy] = useState(false);
  const weeks = forecast?.weeks || forecast?.weekly || [];
  if (!weeks.length) return null;
  const low = forecast.lowest_point;
  const short = forecast.shortfall?.expected;
  const shortLow = forecast.shortfall?.low_case;
  const last = weeks[weeks.length - 1];
  const rows = showAll ? weeks : weeks.slice(0, 8);
  const data = [{ period: 'Today', cash: forecast.current_cash, low: forecast.current_cash, high: forecast.current_cash },
    ...weeks.map((w) => ({ period: fmtD(w.end), cash: w.closing, low: w.closing_low, high: w.closing_high }))];
  const grid = isDark ? '#334155' : '#E2E8F0';
  const axis = isDark ? '#94A3B8' : '#64748B';
  const border = isDark ? 'border-slate-600' : 'border-slate-200';

  return (
    <div className="space-y-4" data-testid="cash-forecast-weekly">
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-2">
        <Tile isDark={isDark} label="Cash today" value={fmtC(forecast.current_cash)} sub="Bank + cash in your books" />
        <Tile isDark={isDark} label="Lowest point" value={fmtC(low?.cash)} tone={low?.cash < 0 ? 'text-red-600' : ''}
          sub={low ? `week of ${fmtD(low.start)}` : ''} />
        <Tile isDark={isDark} label="Runs short from" value={short ? `Week ${short.week}` : 'Not in 13 weeks'}
          tone={short ? 'text-red-600' : 'text-emerald-600'}
          sub={short ? `by ${fmtC(short.shortfall)} · ${fmtD(short.start)}` : (shortLow ? `worst case: week ${shortLow.week}` : 'also holds in the low case')} />
        <Tile isDark={isDark} label="In 13 weeks" value={fmtC(last.closing)}
          sub={`low ${shortMoney(last.closing_low)} · high ${shortMoney(last.closing_high)}`} />
      </div>

      {short ? (
        <div className="flex items-start gap-2 border border-red-300 bg-red-50 dark:bg-red-950/20 text-red-800 dark:text-red-300 px-3 py-2 text-xs">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-px" />
          <span>Cash is expected to run short in week {short.week} (from {fmtD(short.start)}). Chase overdue invoices, delay non-urgent bills or arrange funds before then.</span>
        </div>
      ) : null}

      <div className="h-60 w-full font-mono text-xs">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="cashExpected" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#0ea5e9" stopOpacity={0.3} />
                <stop offset="95%" stopColor="#0ea5e9" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke={grid} />
            <XAxis dataKey="period" stroke={axis} interval={1} />
            <YAxis stroke={axis} tickFormatter={shortMoney} width={70} />
            <Tooltip contentStyle={{ backgroundColor: isDark ? '#1E293B' : '#FFFFFF', border: '1px solid #CBD5E1' }} formatter={(v) => fmtC(v)} />
            <ReferenceLine y={0} stroke="#ef4444" strokeDasharray="4 4" />
            <Area type="monotone" dataKey="cash" name="Expected cash" stroke="#0D3B66" strokeWidth={2.5} fill="url(#cashExpected)" />
            <Line type="monotone" dataKey="low" name="If customers pay late" stroke="#f59e0b" strokeDasharray="5 4" dot={false} strokeWidth={1.5} />
            <Line type="monotone" dataKey="high" name="If customers pay on time" stroke="#10b981" strokeDasharray="5 4" dot={false} strokeWidth={1.5} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs border-collapse">
          <thead>
            <tr className={`text-[10px] uppercase tracking-wider text-slate-500 ${isDark ? 'bg-slate-800' : 'bg-slate-50'}`}>
              {['Week', 'Money in', 'Bills', 'Rent / salary / EMI', 'GST · TDS · PF', 'Other spend', 'Cash at end'].map((h, i) => (
                <th key={h} className={`border ${border} px-2 py-1.5 ${i === 0 ? 'text-left' : 'text-right'}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((w) => (
              <tr key={w.week}>
                <td className={`border ${border} px-2 py-1 whitespace-nowrap`}>{fmtD(w.start)} – {fmtD(w.end)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono`}>{fmtC(w.inflow.total)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono`}>{fmtC(w.outflow.bills)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono`}>{fmtC(w.outflow.recurring)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono`}>{fmtC(w.outflow.statutory)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono`}>{fmtC(w.outflow.other_spend)}</td>
                <td className={`border ${border} px-2 py-1 text-right font-mono font-bold ${w.closing < 0 ? 'text-red-600' : ''}`}>{fmtC(w.closing)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {weeks.length > 8 ? (
          <button type="button" onClick={() => setShowAll((v) => !v)} className="mt-2 text-xs font-semibold text-blue-600 hover:underline">
            {showAll ? 'Show fewer weeks' : `Show all ${weeks.length} weeks`}
          </button>
        ) : null}
      </div>

      {(forecast.statutory_dues || []).length > 0 ? (
        <div className="flex flex-wrap gap-2 text-[11px]">
          {forecast.statutory_dues.slice(0, 6).map((s, i) => (
            <span key={i} className={`border px-2 py-1 font-semibold ${s.overdue ? 'border-red-300 bg-red-50 text-red-700' : 'border-amber-300 bg-amber-50 text-amber-800'}`}>
              {s.name} {fmtC(s.amount)} · {s.overdue ? 'overdue, paid now' : `due ${fmtD(s.due_date)}`}
            </span>
          ))}
        </div>
      ) : null}

      <div>
        <button type="button" onClick={() => setShowWhy((v) => !v)} className="text-xs font-semibold text-blue-600 hover:underline">
          {showWhy ? 'Hide how this is calculated' : 'How is this calculated?'}
        </button>
        {showWhy ? (
          <ul className="mt-2 list-disc pl-5 space-y-1 text-xs text-slate-600 dark:text-slate-300">
            {(forecast.weekly_assumptions || []).map((a, i) => <li key={i}>{a}</li>)}
            {forecast.collection ? (
              <li>Payment history used: {forecast.collection.customers_with_history} customer(s) with their own record; company median {forecast.collection.median_days_late} days late; about {forecast.collection.avg_days_to_collect} days from invoice to cash.</li>
            ) : null}
            <li>An estimate, not a promise. GST on sales you have not raised yet and one-off purchases are only counted at the recent average.</li>
          </ul>
        ) : null}
      </div>
    </div>
  );
}
