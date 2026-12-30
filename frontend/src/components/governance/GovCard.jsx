// GovCard — the plain card chrome used by the person permission editor.
import React from 'react';
import useDark from '@/hooks/useDark';
import { HUB_COLORS } from '@/components/ui/PageKit';

// Inline so it beats the global `#root p/span/label/button { overflow-wrap:anywhere }`.
// `break-word` only splits a word when it genuinely cannot fit on its own line.
const TXT = { overflowWrap: 'break-word', wordBreak: 'normal' };

/**
 * GovCard — the card chrome used on the Permission Matrix screen.
 * Plain <div>s only (see LAYOUT NOTES above). Exported so the page can reuse
 * the exact same card look for the Users list.
 */
export function GovCard({
  icon: Icon, title, badge, color = HUB_COLORS.mediumBlue, actions,
  children, className = '', bodyClassName = '',
}) {
  const isDark = useDark();
  return (
    <div
      className={`min-w-0 max-w-full border rounded-2xl ${
        isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200 shadow-sm'
      } ${className}`}
    >
      {(title || actions) && (
        <div
          className={`flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 border-b ${
            isDark ? 'border-slate-700/80' : 'border-slate-100'
          }`}
        >
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            {Icon && (
              <span
                className="flex items-center justify-center w-8 h-8 shrink-0"
                style={{ background: `${color}18` }}
              >
                <Icon className="w-4 h-4" style={{ color }} />
              </span>
            )}
            <span
              style={TXT}
              className={`text-sm font-bold min-w-0 ${isDark ? 'text-slate-100' : 'text-slate-800'}`}
            >
              {title}
            </span>
            {badge !== undefined && badge !== null && (
              <span
                className="text-[10px] font-extrabold px-2 py-0.5 shrink-0"
                style={{ background: `${color}18`, color }}
              >
                {badge}
              </span>
            )}
          </div>
          {actions}
        </div>
      )}
      <div className={`min-w-0 max-w-full ${bodyClassName}`}>{children}</div>
    </div>
  );
}
