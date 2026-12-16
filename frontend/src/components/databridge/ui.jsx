// Databridge: the few building blocks every screen uses. Square boxes, navy, ticks and square switches.
import React from 'react';
import { Check, Loader2 } from 'lucide-react';

export const cx = (...a) => a.filter(Boolean).join(' ');

// Base look without a width or height, so small inputs can set their own without fighting `w-full` / `h-9`.
export const inputBase =
  'min-w-0 border border-slate-300 bg-white px-2.5 text-sm text-slate-800 outline-none focus:border-[#1F6FB2] focus:ring-1 focus:ring-[#1F6FB2] disabled:bg-slate-50 disabled:text-slate-400 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100';
export const inputCls = `h-9 w-full ${inputBase}`;
export const monoCls = 'font-mono text-[12.5px]';

const BTN = {
  navy: 'bg-[#0D3B66] text-white hover:bg-[#0a2f52] border border-[#0D3B66]',
  green: 'bg-[#16A34A] text-white hover:bg-[#15803d] border border-[#16A34A]',
  ghost: 'bg-white text-[#0D3B66] hover:bg-slate-50 border border-[#0D3B66] dark:bg-slate-900 dark:text-slate-100 dark:border-slate-500',
  white: 'bg-white text-[#0D3B66] hover:bg-slate-100 border border-white',
  danger: 'bg-white text-red-700 hover:bg-red-50 border border-red-300',
};

export function Btn({ kind = 'ghost', icon: Icon, busy, small, className, children, disabled, ...rest }) {
  return (
    <button
      type="button"
      data-no-save="1"
      disabled={disabled || busy}
      className={cx(
        'inline-flex items-center justify-center gap-1.5 font-semibold whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        small ? 'h-8 px-3 text-xs' : 'h-9 px-4 text-[13px]', BTN[kind], className,
      )}
      {...rest}
    >
      {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : Icon ? <Icon className="h-3.5 w-3.5" /> : null}
      {children}
    </button>
  );
}

export function Tick({ checked, onChange, disabled, label, className }) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      checked={!!checked}
      disabled={disabled}
      onChange={(e) => onChange && onChange(e.target.checked)}
      className={cx('h-4 w-4 shrink-0 cursor-pointer rounded-none accent-[#0D3B66] disabled:cursor-not-allowed', className)}
    />
  );
}

export function SquareSwitch({ on, onChange, label, hint, disabled }) {
  return (
    <span className="inline-flex items-center gap-2 text-[13px] text-slate-700 dark:text-slate-200">
      <button
        type="button"
        role="switch"
        aria-checked={!!on}
        aria-label={label}
        data-no-save="1"
        disabled={disabled}
        onClick={() => onChange(!on)}
        className={cx('relative h-[18px] w-9 shrink-0 border transition-colors disabled:opacity-50', on ? 'border-[#16A34A] bg-[#16A34A]' : 'border-slate-300 bg-slate-200')}
      >
        <span className={cx('absolute top-[1px] h-[14px] w-[14px] bg-white shadow-sm transition-all', on ? 'left-[19px]' : 'left-[1px]')} />
      </button>
      <span className="font-semibold">{label}</span>
      {hint && <span className="text-xs font-normal text-slate-500">{hint}</span>}
    </span>
  );
}

// Choose-one buttons side by side (not role="tablist": the app stacks those vertically).
export function Seg({ options, value, onChange, small, label }) {
  return (
    <span role="group" aria-label={label} className="inline-flex border border-slate-300 dark:border-slate-600">
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            data-no-save="1"
            aria-pressed={on}
            disabled={o.disabled}
            onClick={() => onChange(o.value)}
            className={cx(
              'whitespace-nowrap font-semibold transition-colors disabled:opacity-40', small ? 'h-7 px-3 text-xs' : 'h-8 px-4 text-[13px]',
              on ? 'bg-[#0D3B66] text-white' : 'bg-white text-slate-700 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-200',
            )}
          >
            {o.label}{o.count !== undefined && <span className={cx('ml-1.5', on ? 'text-white/70' : 'text-slate-400')}>{o.count}</span>}
          </button>
        );
      })}
    </span>
  );
}

const CHIP = {
  green: 'border-green-300 bg-green-50 text-green-700',
  amber: 'border-amber-300 bg-amber-50 text-amber-700',
  red: 'border-red-300 bg-red-50 text-red-700',
  blue: 'border-blue-300 bg-blue-50 text-blue-700',
  grey: 'border-slate-300 bg-slate-50 text-slate-600',
  navy: 'border-[#0D3B66] bg-[#0D3B66] text-white',
};
export function Chip({ tone = 'grey', children, title, className }) {
  return (
    <span title={title} className={cx('inline-flex items-center gap-1 whitespace-nowrap border px-1.5 py-0.5 text-[11px] font-bold leading-4', CHIP[tone], className)}>
      {children}
    </span>
  );
}

export function Card({ title, right, children, padded = true, className, id }) {
  return (
    <section id={id} className={cx('min-w-0 border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900', className)}>
      {(title || right) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-700">
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">{title}</h2>
          {right && <div className="flex min-w-0 flex-wrap items-center gap-3 text-xs text-slate-500">{right}</div>}
        </div>
      )}
      <div className={padded ? 'p-4' : ''}>{children}</div>
    </section>
  );
}

const TOP = { blue: 'border-t-[#1F6FB2]', amber: 'border-t-amber-500', green: 'border-t-green-600', navy: 'border-t-[#0D3B66]', red: 'border-t-red-600' };
export function Stat({ value, label, tone = 'blue', onClick, active }) {
  const Tag = onClick ? 'button' : 'div';
  return (
    <Tag
      type={onClick ? 'button' : undefined}
      data-no-save={onClick ? '1' : undefined}
      onClick={onClick}
      className={cx(
        'min-w-0 border border-t-[3px] border-slate-200 bg-white px-4 py-3 text-left shadow-sm dark:border-slate-700 dark:bg-slate-900', TOP[tone],
        onClick && 'cursor-pointer hover:bg-slate-50', active && 'ring-1 ring-[#1F6FB2]',
      )}
    >
      <div className="text-2xl font-extrabold leading-none tabular-nums text-slate-900 dark:text-slate-100">{value}</div>
      <div className="mt-1.5 text-xs font-medium text-slate-500">{label}</div>
    </Tag>
  );
}

export function Field({ label, children, className }) {
  return (
    <label className={cx('block min-w-0', className)}>
      <span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">{label}</span>
      {children}
    </label>
  );
}

export function Th({ children, right, className }) {
  return (
    <th className={cx('px-3 py-2 text-[10.5px] font-bold uppercase tracking-wider text-slate-500', right ? 'text-right' : 'text-left', className)}>{children}</th>
  );
}

export function Note({ tone = 'green', children, className }) {
  const t = {
    green: 'border-green-200 bg-green-50 text-green-800',
    amber: 'border-amber-200 bg-amber-50 text-amber-800',
    red: 'border-red-200 bg-red-50 text-red-800',
    blue: 'border-blue-200 bg-blue-50 text-blue-800',
  }[tone];
  return <div className={cx('flex items-start gap-2 border px-3 py-2 text-[13px] font-medium', t, className)}>{children}</div>;
}

export function Tick2({ ok }) {
  return ok ? <Check className="h-4 w-4 text-green-600" aria-label="ok" /> : null;
}

export function Spin({ label }) {
  return <span className="inline-flex items-center gap-2 text-xs text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />{label}</span>;
}

export function Empty({ title, hint }) {
  return (
    <div className="px-4 py-10 text-center">
      <p className="text-sm font-bold text-slate-700 dark:text-slate-200">{title}</p>
      {hint && <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
