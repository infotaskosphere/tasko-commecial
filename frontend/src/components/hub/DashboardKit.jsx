// DashboardKit — the building blocks of a section dashboard (ClientSync first):
// KPI tiles, list panels, the donut chart, empty states and the module strip.
// No <header> elements: the app shell styles `#root header` (and the div after it) as its top bar.
import React from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, CheckCircle2 } from 'lucide-react';
import './dashboard-kit.css';

const cx = (...a) => a.filter(Boolean).join(' ');

export function DashSection({ label, children, className = '' }) {
  return (
    <section className={cx('dk-section', className)}>
      {label && (
        <h2 className="mb-3 flex items-center gap-3 text-[11px] font-extrabold uppercase tracking-[0.14em] text-slate-500 dark:text-slate-400">
          <span className="dk-nowrap">{label}</span>
          <span aria-hidden="true" className="h-px flex-1 bg-slate-200 dark:bg-slate-700" />
        </h2>
      )}
      {children}
    </section>
  );
}

/** One figure: tinted icon, label, big number, one line of context. Clickable when `to` is given. */
export function KpiTile({ icon: Icon, label, value, hint, color, to, loading, accent = false, calmWhenZero = false }) {
  const navigate = useNavigate();
  const isZero = !loading && Number(value) === 0;
  const calm = calmWhenZero && isZero;
  const tone = calm ? '#16A34A' : color;
  const body = (
    <>
      <span className="flex h-11 w-11 shrink-0 items-center justify-center" style={{ background: `${tone}18` }} aria-hidden="true">
        <Icon className="h-5 w-5" style={{ color: tone }} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-xs font-semibold leading-snug text-slate-500 dark:text-slate-400">{label}</span>
        <span className="block text-2xl font-extrabold leading-tight tabular-nums text-slate-900 dark:text-slate-100">
          {loading ? <span className="dk-skel inline-block w-10 align-middle" /> : (value ?? '—')}
        </span>
        {hint && (
          <span className={cx('block text-[11px] leading-snug', calm ? 'font-semibold text-emerald-600' : 'text-slate-400')}>
            {calm ? '✓ All clear' : hint}
          </span>
        )}
      </span>
      {to && <ArrowRight className="h-4 w-4 shrink-0 text-slate-300 dark:text-slate-600" aria-hidden="true" />}
    </>
  );
  const common = { className: 'dk-tile', 'data-accent': accent ? '1' : '0', 'data-link': to ? '1' : '0', style: accent ? { borderLeftColor: tone } : undefined };
  return to
    ? <button type="button" data-no-save="1" onClick={() => navigate(to)} aria-label={`${label}: ${loading ? 'loading' : (value ?? 'none')}. Open`} {...common}>{body}</button>
    : <div {...common}>{body}</div>;
}

/** White panel: icon + title + subtitle, optional link at the top right, body, optional footer. */
export function DashPanel({ title, subtitle, icon: Icon, color, action, to, footer, pad = false, align, children }) {
  const navigate = useNavigate();
  return (
    <section className="dk-panel">
      <div className="dk-panel-head">
        {Icon && (
          <span className="flex h-8 w-8 shrink-0 items-center justify-center" style={{ background: `${color}18` }} aria-hidden="true">
            <Icon className="h-4 w-4" style={{ color }} />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <h3 className="text-[13px] font-bold leading-snug text-slate-900 dark:text-slate-100">{title}</h3>
          {subtitle && <p className="mt-0.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">{subtitle}</p>}
        </div>
        {action && to && (
          <button type="button" data-no-save="1" className="dk-link" onClick={() => navigate(to)}>
            {action} <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </button>
        )}
      </div>
      <div className={cx('dk-panel-body', pad && 'dk-panel-pad')} data-align={align}>{children}</div>
      {footer}
    </section>
  );
}

export function PanelFoot({ left, action, to }) {
  const navigate = useNavigate();
  return (
    <div className="dk-panel-foot">
      <span className="min-w-0">{left}</span>
      {action && to && (
        <button type="button" data-no-save="1" className="dk-link" onClick={() => navigate(to)}>{action} <ArrowRight className="h-3 w-3" aria-hidden="true" /></button>
      )}
    </div>
  );
}

/** A list row: lead mark, two lines of text, and a status chip on the right. Clickable when `to` is given. */
export function DashRow({ lead, title, meta, chip, chipColor, chipClass = '', to }) {
  const navigate = useNavigate();
  const inner = (
    <>
      {lead}
      <span className="block min-w-0 flex-1">
        <span className="dk-wrap text-[13px] font-bold leading-snug text-slate-800 dark:text-slate-100" title={title}>{title}</span>
        {meta ? <span className="dk-wrap mt-0.5 text-xs font-normal leading-snug text-slate-500 dark:text-slate-400" title={meta}>{meta}</span> : null}
      </span>
      {chip ? <span className={cx('dk-chip', chipClass)} style={chipColor ? { background: `${chipColor}18`, color: chipColor } : undefined}>{chip}</span> : null}
    </>
  );
  return to
    ? <button type="button" data-no-save="1" className="dk-row dk-row-link" onClick={() => navigate(to)}>{inner}</button>
    : <div className="dk-row">{inner}</div>;
}

export function LeadIcon({ icon: Icon, color }) {
  return (
    <span className="flex h-8 w-8 shrink-0 items-center justify-center" style={{ background: `${color}18` }} aria-hidden="true">
      <Icon className="h-4 w-4" style={{ color }} />
    </span>
  );
}

export function EmptyState({ icon: Icon = CheckCircle2, text, tone = '#94A3B8' }) {
  return (
    <div className="flex min-h-[120px] flex-col items-center justify-center gap-2 px-2 py-6 text-center">
      <Icon className="h-6 w-6" style={{ color: tone }} aria-hidden="true" />
      <p className="text-xs text-slate-500 dark:text-slate-400">{text}</p>
    </div>
  );
}

export function SkeletonRows({ n = 3 }) {
  return (
    <div className="space-y-4 py-4" aria-busy="true" aria-label="Loading">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="flex items-center gap-3">
          <span className="dk-skel h-8 w-8 shrink-0" />
          <div className="flex-1 space-y-2"><span className="dk-skel block w-2/3" /><span className="dk-skel block w-1/3" /></div>
        </div>
      ))}
    </div>
  );
}

/** One row of figures in a single card, divided by hairlines. Cells are links when `to` is given. */
export function StatStrip({ items }) {
  const navigate = useNavigate();
  return (
    <div className="dk-strip" data-n={items.length}>
      {items.map(({ icon: Icon, label, value, color, to, title }) => {
        const body = (
          <>
            <span className="flex h-9 w-9 shrink-0 items-center justify-center" style={{ background: `${color}18` }} aria-hidden="true">
              <Icon className="h-[18px] w-[18px]" style={{ color }} />
            </span>
            <span className="block min-w-0 flex-1">
              <span className="block text-xs font-semibold leading-snug text-slate-500 dark:text-slate-400">{label}</span>
              <span className="block text-lg font-extrabold leading-tight tabular-nums text-slate-900 dark:text-slate-100">{value}</span>
            </span>
            {to && <ArrowRight className="h-4 w-4 shrink-0 text-slate-300 dark:text-slate-600" aria-hidden="true" />}
          </>
        );
        return to
          ? <button key={label} type="button" data-no-save="1" className="dk-strip-cell dk-strip-link" title={title} onClick={() => navigate(to)}>{body}</button>
          : <div key={label} className="dk-strip-cell" title={title}>{body}</div>;
      })}
    </div>
  );
}

/** Round gauge split into parts, total in the middle, a legend beside (or under) it. */
export function DonutChart({ parts, total, centerLabel, ariaLabel }) {
  const R = 52; const C = 2 * Math.PI * R;
  const shown = parts.filter((p) => p.value > 0);
  const gap = shown.length > 1 ? 2 : 0;
  let start = 0;
  return (
    <div className="dk-donut-wrap">
      <div className="dk-donut" role="img" aria-label={ariaLabel}>
        <svg viewBox="0 0 140 140" width="100%" height="100%" aria-hidden="true">
          <circle cx="70" cy="70" r={R} fill="none" strokeWidth="18" className="dk-donut-track" />
          {total > 0 && shown.map((p) => {
            const len = Math.max(0, (p.value / total) * C - gap);
            const el = (
              <circle key={p.label} cx="70" cy="70" r={R} fill="none" stroke={p.color} strokeWidth="18"
                strokeDasharray={`${len} ${C - len}`} strokeDashoffset={-start} transform="rotate(-90 70 70)">
                <title>{`${p.label}: ${p.value}`}</title>
              </circle>
            );
            start += (p.value / total) * C;
            return el;
          })}
        </svg>
        <div className="dk-donut-center">
          <span className="text-[26px] font-extrabold leading-none tabular-nums text-slate-900 dark:text-slate-100">{total}</span>
          <span className="mt-1 text-[11px] font-semibold leading-none text-slate-500 dark:text-slate-400">{centerLabel}</span>
        </div>
      </div>
      <ul className="dk-legend">
        {parts.map((p) => (
          <li key={p.label} className="dk-legend-row">
            <span className="h-2.5 w-2.5 shrink-0" style={{ background: p.color }} aria-hidden="true" />
            <span className="min-w-0 flex-1 text-xs font-semibold leading-snug text-slate-700 dark:text-slate-200">{p.label}</span>
            <span className="dk-nowrap shrink-0 text-xs tabular-nums">
              <b className="font-extrabold text-slate-900 dark:text-slate-100">{p.value}</b>
              <span className="text-slate-400"> · {total > 0 ? Math.round((p.value / total) * 100) : 0}%</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
