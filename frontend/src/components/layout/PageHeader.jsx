/**
 * Shared page chrome — the app's standard look (same as Quotations / Lead
 * Management):
 *
 *   <PageHeader>     blue gradient card: icon tile, optional eyebrow, title,
 *                    subtitle on the left; action buttons as uniform square
 *                    tiles on the right. Nothing else goes inside the card —
 *                    stat counters and tabs belong BELOW it.
 *   <PageStatCards>  the white stat cards that sit directly under the header.
 *
 * Buttons passed as `actions` (or any component that renders <button>s, like
 * ModuleDataTransfer) are restyled as tiles automatically.
 */
import React from 'react';
import { useDark } from '@/hooks/useDark';

const GRADIENT = 'linear-gradient(135deg, #0D3B66 0%, #1F6FB2 60%, #1a8fcc 100%)';

export function PageHeader({ icon: Icon, eyebrow, title, subtitle, actions, children, className = '' }) {
  const count = React.Children.toArray(actions).filter(Boolean).length;
  // 1–3 tiles in one row; 4+ wrap into rows of three (same as Quotations).
  const cols = count <= 1 ? 'sm:grid-cols-1' : count === 2 ? 'sm:grid-cols-2' : 'sm:grid-cols-3';
  const width = count <= 1 ? 'sm:w-[220px]' : count === 2 ? 'sm:w-[440px]' : 'sm:w-[min(660px,100%)]';
  return (
    <div className={`app-page-header relative overflow-hidden rounded-none border border-slate-200/80 shadow-sm ${className}`}
      style={{ background: GRADIENT }}>
      <div className="absolute inset-0 opacity-10 pointer-events-none"
        style={{ backgroundImage: 'radial-gradient(circle at 80% 20%, white 0%, transparent 60%)' }} />
      <div className="relative flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 px-4 sm:px-6 pt-4 sm:pt-5 pb-4">
        <div className="flex items-center gap-3 min-w-0">
          {Icon && (
            <div className="w-10 h-10 rounded-none flex items-center justify-center bg-white/15 backdrop-blur-sm border border-white/20 flex-shrink-0">
              <Icon className="h-5 w-5 text-white" />
            </div>
          )}
          <div className="min-w-0">
            {eyebrow && <p className="text-[10px] font-semibold uppercase tracking-widest text-white/60 mb-0.5">{eyebrow}</p>}
            <h1 className="text-2xl font-bold text-white tracking-tight leading-tight">{title}</h1>
            {subtitle && <p className="text-sm text-blue-200 mt-0.5">{subtitle}</p>}
          </div>
        </div>
        {count > 0 && (
          <div className={`grid grid-cols-1 ${cols} gap-2 w-full ${width}
            [&>button]:h-[38px] [&>button]:w-full [&>button]:min-w-0 [&>button]:justify-center [&>button]:rounded-none
            [&>button]:bg-white/10 [&>button]:border [&>button]:border-white/25 [&>button]:text-white
            [&>button]:font-semibold [&>button]:text-sm [&>button]:px-3 [&>button]:shadow-none
            [&>button:hover]:bg-white/20 [&>button:hover]:text-white [&>button:disabled]:opacity-50`}>
            {actions}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}

/**
 * stats: [{ label, value, sub?, icon?, color?, onClick?, active? }]
 */
export function PageStatCards({ stats, columns, className = '' }) {
  const isDark = useDark();
  const n = columns || stats.length;
  const md = { 2: 'md:grid-cols-2', 3: 'md:grid-cols-3', 4: 'md:grid-cols-4', 5: 'md:grid-cols-5', 6: 'md:grid-cols-6' }[n] || 'md:grid-cols-4';
  return (
    <div className={`grid grid-cols-2 ${md} gap-3 ${className}`}>
      {stats.map(({ label, value, sub, icon: Icon, color = '#1F6FB2', onClick, active }) => (
        <div key={label} onClick={onClick}
          className={`rounded-none border shadow-sm transition-all ${onClick ? 'cursor-pointer hover:shadow-md' : ''} ${
            active ? 'ring-2 ring-blue-400 border-blue-300' : isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200/80'}`}>
          <div className="p-4 flex items-start justify-between min-h-[86px]">
            <div className="min-w-0 flex-1 mr-2">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</p>
              <p className="text-2xl font-bold mt-1 tracking-tight tabular-nums" style={{ color }}>{value}</p>
              {sub && <p className="text-[11px] font-medium text-slate-400 mt-0.5 truncate">{sub}</p>}
            </div>
            {Icon && (
              <div className="p-2 rounded-none flex-shrink-0" style={{ backgroundColor: `${color}14` }}>
                <Icon className="h-4 w-4" style={{ color }} />
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

export default PageHeader;
