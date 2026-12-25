import React, { useEffect, useRef, useState } from 'react';

/**
 * Revenue Trend drawn with straight lines and square points (or square bars), so nothing dips below zero between months.
 * `data`: [{ month, label, revenue, collected, count, serviceRevenue }]. `previous` (same order) and `showServices`
 * add the Compare and By Service series.
 */
const BLUE = '#1F5FBF', GREEN = '#12925A', PURPLE = '#7C3AED', ORANGE = '#D97706';
const HEIGHT = 300, LEFT = 46, RIGHT = 12, TOP = 26, BOTTOM = 30;

const short = (v) => (v >= 1e7 ? `${(v / 1e7).toFixed(1)}Cr` : v >= 1e5 ? `${(v / 1e5).toFixed(1)}L` : v >= 1e3 ? `${Math.round(v / 1e3)}k` : String(Math.round(v)));

/** A round top value for the axis, so the five grid lines read 0, 3L, 6L and not 0, 2.56L, 5.12L. */
function axisTop(max) {
  const step = max / 5 || 1;
  const power = 10 ** Math.floor(Math.log10(step));
  const nice = [1, 2, 2.5, 3, 4, 5, 10].find((n) => n * power >= step);
  return nice * power * 5;
}

export default function RevenueLineChart({ data, previous = [], showServices = false, type = 'line', selected, onSelect, formatAmount, isDark }) {
  const box = useRef(null);
  const [measured, setMeasured] = useState(900);
  useEffect(() => {
    if (!box.current || typeof ResizeObserver === 'undefined') return undefined;
    const watch = new ResizeObserver(([entry]) => setMeasured(entry.contentRect.width));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const width = Math.max(measured, data.length * 46 + LEFT);
  const step = (width - LEFT - RIGHT) / Math.max(data.length, 1);
  const x = (i) => LEFT + step * i + step / 2;
  const series = [
    { key: 'revenue', name: 'Turnover', color: BLUE, values: data.map((d) => d.revenue || 0), width: 2.5 },
    { key: 'collected', name: 'Collected', color: GREEN, values: data.map((d) => d.collected || 0), width: 2, dash: '7 5' },
    ...(previous.length ? [{ key: 'previous', name: 'Previous period', color: PURPLE, values: data.map((_, i) => previous[i]?.revenue || 0), width: 2, dash: '3 4' }] : []),
    ...(showServices ? [{ key: 'services', name: 'Selected services', color: ORANGE, values: data.map((d) => d.serviceRevenue || 0), width: 2 }] : []),
  ];
  const top = axisTop(Math.max(1, ...series.flatMap((s) => s.values)));
  const y = (v) => HEIGHT - BOTTOM - (Math.max(0, v) / top) * (HEIGHT - BOTTOM - TOP);

  const index = selected ?? data.length - 1;
  const chosen = data[index];
  const line = isDark ? '#334155' : '#DCE3EC';
  const ink = isDark ? '#e2e8f0' : '#14233B';
  const muted = '#7C8AA0';
  const pending = chosen ? Math.max(0, (chosen.revenue || 0) - (chosen.collected || 0)) : 0;
  const facts = chosen ? [
    ['Selected period', chosen.label, ink],
    ['Turnover', formatAmount(chosen.revenue), isDark ? '#93c5fd' : BLUE],
    ['Collected', formatAmount(chosen.collected), GREEN],
    ['Pending', formatAmount(pending), '#B45309'],
    ['Collection rate', chosen.revenue > 0 ? `${Math.round((chosen.collected / chosen.revenue) * 100)}%` : '—', ink],
    ['Invoices', chosen.count, ink],
  ] : [];
  const barWidth = Math.min(28, (step * 0.7) / series.length);

  return (
    <div data-testid="revenue-trend-chart">
      <div ref={box} className="overflow-x-auto">
        <svg width={width} height={HEIGHT} viewBox={`0 0 ${width} ${HEIGHT}`} style={{ display: 'block' }}>
          {chosen && <rect x={x(index) - step / 2} y={TOP - 14} width={step} height={HEIGHT - BOTTOM - TOP + 14} fill={isDark ? 'rgba(59,130,246,0.14)' : '#EEF3FB'} />}
          {[0, 1, 2, 3, 4, 5].map((n) => (
            <g key={n}>
              <line x1={LEFT} x2={width - RIGHT} y1={y((top / 5) * n)} y2={y((top / 5) * n)} stroke={line} />
              <text x={LEFT - 8} y={y((top / 5) * n) + 4} textAnchor="end" fontSize="11" fill={muted}>{short((top / 5) * n)}</text>
            </g>
          ))}
          {type === 'bar'
            ? series.map((s, k) => s.values.map((v, i) => (
              <rect key={`${s.key}-${data[i].month}`} x={x(i) - (barWidth * series.length) / 2 + barWidth * k} y={y(v)}
                width={Math.max(2, barWidth - 2)} height={HEIGHT - BOTTOM - y(v)} fill={s.color} />
            )))
            : [...series].reverse().map((s) => (
              <g key={s.key}>
                <polyline points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke={s.color}
                  strokeWidth={s.width} strokeDasharray={s.dash} strokeLinejoin="miter" />
                {s.values.map((v, i) => {
                  const size = i === index ? 12 : 8;
                  return <rect key={data[i].month} x={x(i) - size / 2} y={y(v) - size / 2} width={size} height={size}
                    fill={i === index ? s.color : isDark ? '#1e293b' : '#fff'} stroke={s.color} strokeWidth="2" />;
                })}
              </g>
            ))}
          {data.map((d, i) => (
            <g key={d.month}>
              {d.revenue > 0 && <text x={x(i)} y={y(Math.max(...series.map((s) => s.values[i]))) - 11} textAnchor="middle" fontSize="11" fontWeight="700" fill={ink}>{short(d.revenue)}</text>}
              <text x={x(i)} y={HEIGHT - 9} textAnchor="middle" fontSize="11" fontWeight={i === index ? 700 : 500} fill={i === index ? ink : muted}>{d.label}</text>
              <rect x={x(i) - step / 2} y={0} width={step} height={HEIGHT} fill="transparent" role="button" tabIndex={0}
                aria-label={`${d.label}: turnover ${formatAmount(d.revenue)}`} style={{ cursor: 'pointer' }}
                onClick={() => onSelect(i)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(i); } }} />
            </g>
          ))}
        </svg>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 mt-2" style={{ borderTop: `1px solid ${line}`, borderLeft: `1px solid ${line}` }}>
        {facts.map(([label, value, color]) => (
          <div key={label} className="px-3 py-2" style={{ borderRight: `1px solid ${line}`, borderBottom: `1px solid ${line}` }}>
            <p className="text-[9px] uppercase tracking-wider font-bold text-slate-400">{label}</p>
            <p className="text-base font-bold" style={{ color }}>{value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-4 text-[10px] mt-2 text-slate-400">
        {series.map((s) => (
          <span key={s.key} className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 inline-block" style={{ background: s.color }} />{s.name}</span>
        ))}
      </div>
    </div>
  );
}
