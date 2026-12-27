// The LLP's details as inputs: used on "Check the details" (wide) and again beside the papers (narrow).
import React from 'react';
import { Plus, Trash2 } from 'lucide-react';

export const DEED = { deed_date: '', original_date: '', form: 'full', business: '', changes: '', interest_rate: '12', city: '' };

/** One way of changing the form for every input here: `change` takes a function of the form and marks the draft. */
export const editors = (change) => ({
  set: (patch) => change((f) => ({ ...f, ...patch })),
  setRow: (i, patch) => change((f) => ({ ...f, people: f.people.map((p, k) => (k === i ? { ...p, ...patch } : p)) })),
  addRow: () => change((f) => ({ ...f, people: [...f.people, { name: '', din: '', appointed: '', contribution: '' }] })),
  dropRow: (i) => change((f) => ({ ...f, people: f.people.filter((_, k) => k !== i) })),
  setDeed: (key, value) => change((f) => ({ ...f, deed: { ...DEED, ...f.deed, [key]: value } })),
});

const Field = ({ label, children, s, className = '' }) => (
  <label className={`block min-w-0 ${className}`}>
    <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
    {children}
  </label>
);

export function LlpDetails({ form, change, s, wide }) {
  const { set } = editors(change);
  const input = (key, label, extra = {}, className = '') => (
    <Field s={s} label={label} className={className}><input className={s.input} value={form[key] || ''} onChange={(e) => set({ [key]: e.target.value })} {...extra} /></Field>
  );
  return (
    <div className={`grid gap-2 ${wide ? 'sm:grid-cols-2' : ''}`}>
      {input('name', 'LLP name')}
      {input('cin', 'LLPIN')}
      {input('office', 'Registered office address', {}, wide ? 'sm:col-span-2' : '')}
      {input('email', 'Email')}
      {input('place', 'Place of signing', { placeholder: 'e.g. Surat' })}
    </div>
  );
}

export function LlpMeeting({ form, change, s, wide }) {
  const { set } = editors(change);
  const date = (key, label) => <Field s={s} label={label}><input type="date" className={s.input} value={form[key] || ''} onChange={(e) => set({ [key]: e.target.value })} /></Field>;
  return (
    <div className={`grid gap-2 ${wide ? 'sm:grid-cols-2 max-w-[640px]' : 'grid-cols-2'}`}>
      {date('meeting_date', 'Partners’ meeting date')}
      {date('report_date', 'Signing date')}
    </div>
  );
}

export function LlpPartners({ form, change, s, wide }) {
  const { set, setRow, addRow, dropRow } = editors(change);
  const box = (p, i, key, label, extra = {}) => (
    <Field s={s} label={label}><input className={s.input} value={p[key] || ''} aria-label={`${label} ${i + 1}`} onChange={(e) => setRow(i, { [key]: e.target.value })} {...extra} /></Field>
  );
  const tick = (i, label, checked, onChange) => (
    <label className={`inline-flex items-center gap-1 text-[11.5px] ${s.muted}`}>
      <input type="checkbox" aria-label={`${label} ${i + 1}`} checked={checked} onChange={(e) => onChange(e.target.checked)} />{label}
    </label>
  );
  return (
    <div className="space-y-2">
      <p className={`text-[11px] ${s.muted}`}>The two ticked “Signs” sign the yearly papers. Every partner listed signs a deed, and the profit shares must add up to 100%.</p>
      {form.people.map((p, i) => (
        <div key={i} className={`border p-2 space-y-1.5 ${s.line}`}>
          <div className={`grid gap-1.5 ${wide ? 'grid-cols-[repeat(auto-fit,minmax(138px,1fr))]' : 'grid-cols-2'}`}>
            <Field s={s} label="Name" className={wide ? '' : 'col-span-2'}><input className={s.input} value={p.name || ''} aria-label={`Name ${i + 1}`} onChange={(e) => setRow(i, { name: e.target.value })} /></Field>
            {box(p, i, 'din', 'DPIN')}
            {box(p, i, 'appointed', 'Appointed', { type: 'date' })}
            {box(p, i, 'contribution', 'Contribution Rs.', { inputMode: 'decimal' })}
            {box(p, i, 'share', 'Profit share %', { inputMode: 'decimal' })}
          </div>
          <div className={`grid gap-1.5 ${wide ? 'sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]' : ''}`}>
            {box(p, i, 'relative', 'Parent or spouse name')}
            {box(p, i, 'address', 'Home address')}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {tick(i, 'Signs', form.signer1 === i || form.signer2 === i,
              (on) => set(on ? { signer1: form.signer2, signer2: i } : (form.signer1 === i ? { signer1: -1 } : { signer2: -1 })))}
            {tick(i, 'Designated partner', p.designated !== false, (on) => setRow(i, { designated: on }))}
            {tick(i, 'Joins by supplementary deed', !!p.joining, (on) => setRow(i, { joining: on }))}
            <button type="button" className={`${s.btn} !h-7 ml-auto`} onClick={() => dropRow(i)} aria-label={`Remove partner ${i + 1}`}><Trash2 className="w-3.5 h-3.5" />Remove</button>
          </div>
        </div>
      ))}
      <button type="button" className={s.btn} onClick={addRow}><Plus className="w-3.5 h-3.5" />Add partner</button>
    </div>
  );
}

export function LlpDeed({ form, change, s, paper }) {
  const { setDeed } = editors(change);
  const deed = { ...DEED, ...form.deed };
  const input = (key, label, extra = {}) => <Field s={s} label={label}><input className={s.input} value={deed[key]} onChange={(e) => setDeed(key, e.target.value)} {...extra} /></Field>;
  const text = (key, label, placeholder) => (
    <Field s={s} label={label}><textarea rows={4} className={`${s.input} !h-auto py-1.5 resize-y`} maxLength={4000} value={deed[key]} placeholder={placeholder} onChange={(e) => setDeed(key, e.target.value)} /></Field>
  );
  const whole = !(paper === 'supplementary' && deed.form === 'changes');
  return (
    <div className="space-y-2">
      {input('deed_date', 'Date of this agreement', { type: 'date' })}
      {paper === 'supplementary' && (
        <>
          {input('original_date', 'Original agreement date', { type: 'date' })}
          <Field s={s} label="This supplementary deed">
            <select className={s.input} value={deed.form} onChange={(e) => setDeed('form', e.target.value)}>
              <option value="full">Replaces the old agreement in full</option>
              <option value="changes">Records only the changes</option>
            </select>
          </Field>
          {text('changes', 'What changes (one on each line)', 'e.g. Registered office shifted to …')}
          <p className={`text-[11px] ${s.muted}`}>Partners ticked “Joins by supplementary deed” are written in for you.</p>
        </>
      )}
      {whole && text('business', 'Business of the LLP (one on each line)', 'e.g. To carry on the business of …')}
      {whole && input('interest_rate', 'Interest to partners, % a year', { inputMode: 'decimal' })}
      {whole && input('city', 'Arbitration and courts at', { placeholder: form.place || 'e.g. Surat' })}
      <p className={`text-[11px] ${s.muted}`}>Standard wording: read it and change what you need with “Edit”. File it in Form 3 within 30 days, on stamp paper of your State’s value.</p>
    </div>
  );
}
