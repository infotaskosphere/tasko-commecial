// Which departments' compliances a person sees in the Compliance Tracker. Their own are always on; the others are
// ticked here (view_compliance_departments) and can be looked at, not changed. The server applies the same rule.
import React from 'react';
import { Check, Lock } from 'lucide-react';
import { DEPARTMENTS } from '@/lib/complianceBoard';

// the same map as DEPT_CATEGORY_MAP in backend/compliance.py
const OWN = {
  gst: ['GST'], it: ['ITR'], income_tax: ['ITR'], tds: ['TDS'], roc: ['ROC'], acc: ['AUDIT', 'PF_ESIC', 'PT'], accounts: ['AUDIT', 'PF_ESIC', 'PT'],
  msme: ['OTHER'], msme_smadhan: ['OTHER'], fema: ['OTHER'], tm: ['OTHER'], trademark: ['OTHER'], dsc: ['OTHER'], other: ['OTHER'],
};
export const ownCompliance = (departments) => new Set((departments || []).flatMap((d) => {
  const code = String(d).trim().toLowerCase();
  return OWN[code] || DEPARTMENTS.map(([k]) => k).filter((k) => k.toLowerCase() === code);
}));

export default function ComplianceDepartmentsPicker({ value, onChange, departments, name = 'This person', disabled = false }) {
  const list = Array.isArray(value) ? value : [];
  const own = ownCompliance(departments);
  const rest = DEPARTMENTS.filter(([k]) => !own.has(k)).map(([k]) => k);
  const all = rest.length > 0 && rest.every((k) => list.includes(k));
  const box = 'inline-flex min-h-[36px] items-center gap-2 border px-3 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed';
  return (
    <div data-testid="compliance-departments">
      <div className="flex flex-wrap gap-2">
        {DEPARTMENTS.map(([key, label]) => {
          if (own.has(key)) return <span key={key} className={`${box} border-[#0D3B66] bg-[#0D3B66] text-white`}><Lock className="h-3 w-3" />{label}<span className="font-medium text-white/70">own department</span></span>;
          const on = list.includes(key);
          return (
            <button key={key} type="button" disabled={disabled} aria-pressed={on} onClick={() => onChange(on ? list.filter((k) => k !== key) : [...list, key])}
              className={`${box} ${on ? 'border-[#1F6FB2] bg-blue-50 text-[#0D3B66] dark:bg-blue-950/40 dark:text-blue-200' : 'border-slate-300 bg-white text-slate-600 hover:border-[#1F6FB2] dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300'} ${disabled ? 'opacity-60' : ''}`}>
              <span className={`flex h-4 w-4 items-center justify-center border ${on ? 'border-[#1F6FB2] bg-[#1F6FB2] text-white' : 'border-slate-400'}`}>{on && <Check className="h-3 w-3" />}</span>{label}
            </button>
          );
        })}
        {rest.length > 1 && !disabled && <button type="button" onClick={() => onChange(all ? [] : rest)} className={`${box} border-transparent text-[#1F6FB2] underline`}>{all ? 'Clear all' : 'Tick all'}</button>}
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {own.size ? `${name} always sees and works on their own department.` : `${name} has no department, so only the ticked ones are seen.`} A ticked department can be looked at, not changed.
      </p>
    </div>
  );
}
