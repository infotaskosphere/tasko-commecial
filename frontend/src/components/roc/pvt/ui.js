// Square-cornered controls shared by the Pvt Annual Compliance screens.
export const NAVY = 'var(--onx-shade, #0D3B66)';   // each ROC Sphere page sets its own shade

export const styles = (isDark) => {
  const line = isDark ? 'border-slate-700' : 'border-slate-200';
  return {
    line,
    card: isDark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200',
    soft: isDark ? 'bg-slate-800' : 'bg-slate-50',
    text: isDark ? 'text-slate-100' : 'text-slate-800',
    muted: isDark ? 'text-slate-400' : 'text-slate-500',
    input: `w-full h-8 px-2 text-[12.5px] border outline-none focus:border-[#1F6FB2] ${isDark ? 'bg-slate-950 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`,
    btn: `inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-8 px-2.5 text-[12px] font-semibold border disabled:opacity-50 ${isDark ? 'border-slate-600 text-slate-200 hover:bg-slate-800' : 'border-slate-300 text-slate-700 hover:bg-slate-50'}`,
    primary: 'inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-8 px-3 text-[12px] font-semibold text-white disabled:opacity-50',
  };
};

export const money = (v) => {
  if (v === null || v === undefined || v === '') return '';
  const n = Number(String(v).replace(/,/g, ''));
  return Number.isFinite(n) ? n.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : String(v);
};

// inputs inside a table row: the app's own field height is too tall for a list this long
export const ROW_INPUT = { height: 28, minHeight: 28, boxShadow: 'none' };

// a figure as a person types it: commas, Rs., ₹, brackets for a loss, a dash or NIL for nothing
export const isFigure = (v) => {
  const x = String(v ?? '').replace(/rs\.?|inr|₹|\/-|,|\s/gi, '');
  return x === '' || /^(-|–|—|nil)$/i.test(x) || /^(\(\d+(\.\d+)?\)|-?(\d+(\.\d*)?|\.\d+))$/.test(x);
};
