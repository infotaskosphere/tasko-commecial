// LLP Compliance → 4. Forms: what Form 8 and Form 11 need that the other steps do not ask. The figures are typed for
// both years; the server works out the totals on the form, and refuses a statement that does not tally.
import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';

export const BALANCE = [
  ['Contribution and liabilities', [['contribution', 'Contribution received'], ['reserves', 'Reserves and surplus'], ['secured_loans', 'Secured loans'], ['unsecured_loans', 'Unsecured loans'],
    ['short_borrowings', 'Short term borrowings'], ['creditors', 'Creditors / advances from customers'], ['other_liabilities', 'Other liabilities'], ['prov_tax', 'Provision for taxation'],
    ['prov_contingencies', 'Provision for contingencies'], ['prov_insurance', 'Provision for insurance'], ['prov_other', 'Other provisions']]],
  ['Assets', [['gross_fixed', 'Gross fixed assets'], ['depreciation', 'Less: depreciation'], ['investments', 'Investments'], ['loans_advances', 'Loans and advances'], ['inventories', 'Inventories'],
    ['debtors', 'Debtors'], ['cash', 'Cash and cash equivalents'], ['other_assets', 'Other assets']]],
];
export const INCOME = [
  ['Income', [['gross_turnover', 'Gross turnover (blank: added up)'], ['excise', 'Less: excise / service tax'], ['dom_manufactured', 'Domestic: goods manufactured'], ['dom_traded', 'Domestic: goods traded'],
    ['dom_services', 'Domestic: services'], ['exp_manufactured', 'Export: goods manufactured'], ['exp_traded', 'Export: goods traded'], ['exp_services', 'Export: services'],
    ['other_income', 'Other income'], ['stock_change', 'Increase / (decrease) in stock']]],
  ['Expenses and profit', [['raw_material', 'Raw material consumed'], ['purchases', 'Purchases for re-sale'], ['stores', 'Stores and spare parts'], ['power', 'Power and fuel'], ['personnel', 'Personnel'],
    ['admin', 'Administrative'], ['auditors', 'Payment to auditors'], ['selling', 'Selling'], ['insurance', 'Insurance'], ['depreciation_exp', 'Depreciation'], ['interest', 'Interest'], ['other_expenses', 'Other expenses'],
    ['tax_provision', 'Provision for tax'], ['to_partners', 'Transferred to partners (blank: the rest)'], ['to_reserves', 'Transferred to reserves']]],
];
export const BOXES = [
  ['LLP details', [['police_station', 'Police station of the registered office'], ['other_address', 'Other address for notices, if any'], ['other_police_station', 'Its police station'],
    ['classification', 'Business classification (Business, Profession, Service…)'], ['activity_code', 'Business activity code'], ['contribution_received', 'Total contribution received (Rs.)']]],
  ['Statement of account', [['charges_filed', 'Charges filed till this year'], ['contingent_desc', 'Contingent liability, if any'], ['contingent_amount', 'Its amount'],
    ['other_liabilities_name', 'What “other liabilities” are'], ['other_assets_name', 'What “other assets” are'], ['certificate_by', 'Certificate by (partner / representative / auditor)']]],
  ['Penalties', [['penalties', 'Penalties imposed'], ['compounding', 'Compounding of offences']]],
];

const num = (v) => { const n = Number(String(v ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };
const sum = (accounts, keys, year) => keys.reduce((t, [k]) => t + num(accounts[k]?.[year]), 0);
const money = (n) => (Math.round(n * 100) / 100).toLocaleString('en-IN');

export default function LlpForms({ form, onChange, styles: s }) {
  const [open, setOpen] = useState('balance');
  const accounts = form.accounts || {};
  const put = (key, year, value) => onChange((f) => {
    const row = [...(f.accounts?.[key] || ['', ''])];
    row[year] = value;
    return { ...f, accounts: { ...(f.accounts || {}), [key]: row } };
  });
  const typed = (key, value) => onChange((f) => ({ ...f, aoc: { ...(f.aoc || {}), [key]: value } }));

  const section = (id, title, children) => (
    <section className={`border ${s.line}`}>
      <button type="button" aria-expanded={open === id} onClick={() => setOpen(open === id ? '' : id)} className="w-full flex items-center gap-1.5 px-2 py-1.5 text-left">
        {open === id ? <ChevronDown className="w-3.5 h-3.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0" />}
        <span className={`text-[12px] font-semibold ${s.text}`}>{title}</span>
      </button>
      {open === id && <div className="p-2 space-y-2">{children}</div>}
    </section>
  );
  const figures = (groups) => groups.map(([title, rows]) => (
    <div key={title} className="grid grid-cols-[minmax(0,1fr)_72px_72px] 2xl:grid-cols-[minmax(0,1fr)_96px_96px] gap-1 items-center">
      <span className={`text-[11px] font-bold ${s.text}`}>{title}</span>
      <span className={`text-[10.5px] font-semibold text-right ${s.muted}`}>This year</span>
      <span className={`text-[10.5px] font-semibold text-right ${s.muted}`}>Last year</span>
      {rows.map(([k, label]) => (
        <React.Fragment key={k}>
          <span className={`text-[11px] leading-tight ${s.muted}`}>{label}</span>
          {[0, 1].map((year) => (
            <input key={year} className={`${s.input} !h-7 !px-1.5 text-right`} inputMode="decimal" value={accounts[k]?.[year] ?? ''}
              aria-label={`${label}, ${year ? 'last' : 'this'} year`} onChange={(e) => put(k, year, e.target.value)} />
          ))}
        </React.Fragment>
      ))}
    </div>
  ));
  const tally = [0, 1].map((year) => {
    const owed = sum(accounts, BALANCE[0][1], year);
    const own = sum(accounts, BALANCE[1][1], year) - 2 * num(accounts.depreciation?.[year]);
    return { owed, own, used: Object.values(accounts).some((r) => String(r?.[year] ?? '').trim() !== '') };
  });

  return (
    <>
      <p className={`text-[11px] ${s.muted}`}>In rupees, from the LLP’s accounts. Totals and profit on the form are worked out for you.</p>
      {section('balance', 'Form 8: assets and liabilities', (
        <>
          {figures(BALANCE)}
          {tally.map((t, year) => t.used && (
            <p key={year} className={`text-[11px] font-semibold ${Math.abs(t.owed - t.own) > 0.5 ? 'text-red-600' : 'text-emerald-700'}`}>
              {year ? 'Last year' : 'This year'}: liabilities {money(t.owed)}, assets {money(t.own)}{Math.abs(t.owed - t.own) > 0.5 ? ' (does not tally)' : ''}
            </p>
          ))}
        </>
      ))}
      {section('income', 'Form 8: income and expenditure', figures(INCOME))}
      {section('boxes', 'Other boxes of Form 8 and Form 11', BOXES.map(([title, rows]) => (
        <div key={title} className="space-y-1">
          <p className={`text-[11px] font-semibold ${s.text}`}>{title}</p>
          {rows.map(([k, label]) => (
            <label key={k} className="block min-w-0">
              <span className={`block text-[11px] ${s.muted}`}>{label}</span>
              <input className={s.input} value={form.aoc?.[k] || ''} onChange={(e) => typed(k, e.target.value)} />
            </label>
          ))}
        </div>
      )))}
    </>
  );
}
