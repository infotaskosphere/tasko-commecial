// Shared building blocks of the Commercial (Master) Console: the navy banner, the figure strip and panels.
// Square boxes, navy #0D3B66 banner, same look as the rest of the app.
import React from "react";

export const NAVY = "#0D3B66";
export const BLUE = "#1F6FB2";

export function ConsoleBanner({ crumb, title, subtitle, pill, children }) {
  return (
    <section
      // The gradient is a class, not an inline style, so the app-wide banner rules for inline-gradient headers leave it alone.
      className="relative overflow-hidden bg-[linear-gradient(100deg,#0D3B66_0%,#114B82_55%,#1F6FB2_100%)] px-6 py-5 md:px-8 text-white"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute right-0 top-0 bottom-0 w-[30%] opacity-[0.12]"
        style={{ backgroundImage: "radial-gradient(#fff 1px, transparent 1px)", backgroundSize: "16px 16px" }}
      />
      <div className="relative flex flex-col items-start gap-4 min-[1500px]:flex-row min-[1500px]:items-center min-[1500px]:justify-between min-[1500px]:gap-x-6">
        <div className="min-w-0 min-[1500px]:flex-1">
          {pill && (
            <div className="mb-2 inline-flex items-center gap-1.5 bg-white/15 px-2.5 py-0.5 text-[11px] font-bold">{pill}</div>
          )}
          {crumb && <div className="mb-1.5 text-[10px] font-extrabold uppercase tracking-[0.16em] text-blue-200">{crumb}</div>}
          <h1 className="text-2xl font-black leading-tight tracking-tight">{title}</h1>
          {subtitle && <p className="mt-1 max-w-2xl text-[12.5px] leading-snug text-blue-100">{subtitle}</p>}
        </div>
        {children && <div className="relative z-10 flex flex-wrap items-center gap-2">{children}</div>}
      </div>
    </section>
  );
}

export const bannerButton =
  "inline-flex items-center gap-1.5 whitespace-nowrap border border-white/40 px-3.5 py-2 text-xs font-bold text-white transition hover:bg-white/15 disabled:opacity-60";
export const bannerButtonSolid =
  "inline-flex items-center gap-1.5 whitespace-nowrap border border-white bg-white px-3.5 py-2 text-xs font-bold text-[#0D3B66] transition hover:bg-blue-50 disabled:opacity-60";

export function KpiStrip({ items }) {
  // The console sits beside two sidebars, so its room is about 500px narrower than the screen: five across only from 1500px.
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 min-[1500px]:grid-cols-5">
      {items.map((k) => {
        const Icon = k.icon;
        const Tag = k.onClick ? "button" : "div";
        return (
          <Tag
            key={k.label}
            type={k.onClick ? "button" : undefined}
            onClick={k.onClick}
            className={`min-w-0 border border-slate-200 bg-white p-3.5 text-left ${k.onClick ? "transition hover:border-[#1F6FB2] hover:shadow-md" : ""}`}
            style={{ borderTop: `3px solid ${k.color}` }}
          >
            <span className="flex items-center justify-between gap-2">
              <b className="min-w-0 truncate text-[22px] font-black leading-tight text-slate-900" title={String(k.value)}>{k.value}</b>
              <span className="flex h-8 w-8 flex-none items-center justify-center" style={{ background: k.tint, color: k.color }}>
                {Icon && <Icon size={16} />}
              </span>
            </span>
            <span className="mt-1 block truncate text-[11px] font-bold text-slate-600">{k.label}</span>
            {k.sub && <span className="mt-1 block text-[10.5px] font-semibold leading-snug" style={{ color: k.color }}>{k.sub}</span>}
          </Tag>
        );
      })}
    </div>
  );
}

export function Panel({ title, subtitle, action, children, className = "" }) {
  return (
    <div className={`border border-slate-200 bg-white ${className}`}>
      {(title || action) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-[18px] py-3.5">
          <div>
            <h2 className="text-sm font-extrabold text-slate-900">{title}</h2>
            {subtitle && <p className="mt-0.5 text-[11px] text-slate-500">{subtitle}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </div>
  );
}
