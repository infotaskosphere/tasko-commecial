// Right of the preview: every detail that is printed on the papers of the open tab, each in a section that folds away.
import React, { useState } from 'react';
import { ChevronDown, ChevronRight, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { FIGURE_LABELS } from '../AnnualDocsTab';
import DateFields from './DateFields';
import { NAVY, styles } from './ui';

const ATTACH = ['Financial statements', 'Audit report', 'Signed directors’ report', 'AOC-2, if there are related party contracts'];
const NO_INTEREST = { cin: '', name: '', nature: 'Director', shareholding: '', since: '' };

/** The other companies and LLPs of the client directory in which a director's DIN appears. */
export const interestsFrom = (companies, company, din) => {
  const id = String(din || '').trim();
  if (!id) return [];
  const has = (list) => (list || []).some((p) => String(p.din || '').trim() === id && !p.date_of_cessation);
  return (companies || []).filter((c) => String(c.id) !== String(company?.id) && (has(c.directors) || has(c.designated_partners)))
    .map((c) => ({ ...NO_INTEREST, cin: c.cin || c.llpin || '', name: c.company_name || '', nature: c.llpin && !c.cin ? 'Designated partner' : 'Director' }));
};

function Section({ title, note, open, onToggle, s, children }) {
  return (
    <section className={`border ${s.line}`}>
      <button type="button" aria-expanded={open} onClick={onToggle} className={`w-full flex items-center gap-1.5 px-2 py-1.5 text-left ${s.soft}`}>
        {open ? <ChevronDown className="w-3.5 h-3.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0" />}
        <span className={`text-[11.5px] font-semibold mr-auto ${s.text}`}>{title}</span>
        {note ? <span className={`text-[11px] ${s.muted}`}>{note}</span> : null}
      </button>
      {open && <div className="p-2 space-y-2">{children}</div>}
    </section>
  );
}

export default function SidePanel({ tab, form, setForm, company, companies, annual, small, setKind, appointing, setAppointing, onChecks, onAsk, isDark, companyType, certifier, onCertifier }) {
  const s = styles(isDark);
  const [opened, setOpened] = useState({ adt: 'appoint', aoc4: 'dates', mgt: 'dates', disclosures: 'interests' });
  const section = (id, title, children, note) => (
    <Section key={id} s={s} title={title} note={note} open={opened[tab] === id} onToggle={() => setOpened((o) => ({ ...o, [tab]: o[tab] === id ? '' : id }))}>{children}</Section>
  );

  const set = (p) => setForm((f) => ({ ...f, ...p }));
  const field = (label, value, onChange, extra = {}) => (
    <label className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input className={s.input} value={value ?? ''} onChange={(e) => onChange(e.target.value)} {...extra} />
    </label>
  );
  const of = (key, label, extra) => field(label, form[key], (v) => set({ [key]: v }), extra);
  const auditor = (key, label, extra) => field(label, form.auditor[key], (v) => set({ auditor: { ...form.auditor, [key]: v } }), extra);
  const signedBy = (key, label) => field(label, certifier?.[key], (v) => set({ certifier: { ...certifier, [key]: v, typed: true } }), {
    onBlur: () => {              // remembered for the firm's other Section 8 companies
      if (!certifier?.name) return;
      api.put('/roc-sphere/compliance/certifier', certifier, { _silent: true }).then(({ data }) => onCertifier(data))
        .catch(() => toast.error('The signatory could not be remembered for next time.'));
    },
  });
  const detail = (key, label) => field(label, form.details?.[key], (v) => set({ details: { ...form.details, [key]: v } }));
  const two = (a, b) => <div className="grid grid-cols-2 gap-2">{a}{b}</div>;
  const del = (label, onClick) => (
    <button type="button" className={`${s.btn} !px-1.5`} onClick={onClick} aria-label={label}><Trash2 className="w-3.5 h-3.5" /></button>
  );
  const add = (label, onClick) => <button type="button" className={s.btn} onClick={onClick}><Plus className="w-3.5 h-3.5" />{label}</button>;
  const small_ = (value, label, onChange, cls = '') => (
    <input className={`${s.input} ${cls}`} value={value ?? ''} placeholder={label} title={label} aria-label={label} onChange={(e) => onChange(e.target.value)} />
  );

  const person = (i, p) => {
    // attendance is kept by name, so a corrected name takes its ticks with it
    if (p.name === undefined) return set({ people: form.people.map((x, n) => (n === i ? { ...x, ...p } : x)) });
    const old = String(form.people[i].name || '').trim();
    return set({
      people: form.people.map((x, n) => (n === i ? { ...x, ...p } : x)),
      meeting_absent: (form.meeting_absent || []).map((away) => (away || []).map((x) => (x === old ? p.name.trim() : x))),
    });
  };
  const newPerson = () => set({ people: [...form.people, { name: '', din: '', appointed: '', contribution: '' }] });
  const block = (i, title, onRemove, children) => (
    <div key={i} className={`border ${s.line} p-1.5 space-y-1`}>
      <div className="flex items-center justify-between gap-2"><span className={`text-[11px] font-semibold ${s.muted}`}>{title}</span>{del(`Remove ${title}`, onRemove)}</div>
      {children}
    </div>
  );

  const directors = section('directors', 'Directors', (
    <>
      {form.people.map((p, i) => block(i, `Director ${i + 1}`, () => set({ people: form.people.filter((_, n) => n !== i) }), (
        <>
          {small_(p.name, 'Name', (v) => person(i, { name: v }))}
          {two(small_(p.din, 'DIN', (v) => person(i, { din: v })), small_(p.appointed, 'Begin date', (v) => person(i, { appointed: v })))}
        </>
      )))}
      {add('Add director', newPerson)}
    </>
  ), String(form.people.length));

  const fillOne = (i) => {
    const found = interestsFrom(companies, company, form.people[i].din);
    const have = form.people[i].interests || [];
    const fresh = found.filter((f) => !have.some((h) => h.name.trim().toUpperCase() === f.name.toUpperCase()));
    if (!fresh.length) { toast.info(found.length ? 'These are already listed.' : 'No other company or LLP in your client directory has this DIN.'); return; }
    person(i, { interests: [...have, ...fresh] });
    toast.success(`Added ${fresh.length} from your client directory.`);
  };
  const interests = section('interests', 'Directors and their other entities', (
    <>
      {form.people.map((p, i) => {
        const list = p.interests || [];
        const change = (k, patch) => person(i, { interests: list.map((x, n) => (n === k ? { ...x, ...patch } : x)) });
        return block(i, p.name || `Director ${i + 1}`, () => set({ people: form.people.filter((_, n) => n !== i) }), (
          <>
            {two(small_(p.name, 'Name', (v) => person(i, { name: v })), small_(p.din, 'DIN', (v) => person(i, { din: v })))}
            {small_(p.relative, 'Son / daughter / spouse of', (v) => person(i, { relative: v }))}
            {small_(p.address, 'Home address', (v) => person(i, { address: v }))}
            {list.map((x, k) => (
              <div key={k} className={`border-t ${s.line} pt-1 space-y-1`}>
                <div className="flex gap-1">{small_(x.name, 'Company / LLP / firm', (v) => change(k, { name: v }))}{del(`Remove entity ${k + 1}`, () => person(i, { interests: list.filter((_, n) => n !== k) }))}</div>
                {two(small_(x.cin, 'CIN / LLPIN', (v) => change(k, { cin: v })), small_(x.nature, 'Nature of interest', (v) => change(k, { nature: v })))}
                {two(small_(x.shareholding, 'Shareholding', (v) => change(k, { shareholding: v })), small_(x.since, 'Interest since (date)', (v) => change(k, { since: v })))}
              </div>
            ))}
            <div className="flex flex-wrap gap-1">
              {add('Add entity', () => person(i, { interests: [...list, { ...NO_INTEREST }] }))}
              <button type="button" className={s.btn} onClick={() => fillOne(i)}>Fill from client directory</button>
            </div>
          </>
        ));
      })}
      {add('Add director', newPerson)}
    </>
  ), String(form.people.length));

  const members = section('members', 'Shareholders', (
    <>
      {form.members.map((m, i) => {
        const change = (patch) => set({ members: form.members.map((x, n) => (n === i ? { ...x, ...patch } : x)) });
        return block(i, `Shareholder ${i + 1}`, () => set({ members: form.members.filter((_, n) => n !== i) }), (
          <>
            {small_(m.name, 'Name', (v) => change({ name: v }))}
            {small_(m.address, 'Address', (v) => change({ address: v }))}
            {two(small_(m.folio, 'Folio no.', (v) => change({ folio: v })), small_(m.shares, 'No. of shares', (v) => change({ shares: v })))}
          </>
        ));
      })}
      {add('Add shareholder', () => set({ members: [...form.members, { name: '', folio: '', shares: '', address: '' }] }))}
      {of('face_value', 'Amount per share (Rs.)')}
    </>
  ), String(form.members.length));

  const companyBox = section('company', 'Company', (
    <>
      {of('name', 'Name')}{of('cin', 'CIN')}{of('office', 'Registered office')}{of('email', 'Email')}
    </>
  ));
  const signing = section('signing', 'Signing', (
    <>
      <div className="grid grid-cols-2 gap-2">
        {['signer1', 'signer2'].map((k, i) => (
          <label key={k} className="block min-w-0">
            <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>Signing director {i + 1}</span>
            <select className={s.input} value={form[k]} onChange={(e) => set({ [k]: Number(e.target.value) })}>
              <option value={-1}>None</option>
              {form.people.map((p, n) => <option key={n} value={n}>{p.name || `Director ${n + 1}`}</option>)}
            </select>
          </label>
        ))}
      </div>
      {two(of('place', 'Place of signing'), of('report_date', 'Signing date', { type: 'date' }))}
    </>
  ));
  const dates = (withAuditor) => section('dates', 'Board meetings and dates', (
    <>
      <DateFields value={form} onChange={set} people={form.people} auditor={withAuditor} auditSigned={form.details?.signed_on} fy={form.fy_start} isDark={isDark} />
      {two(of('meeting_time', 'Meeting time', { type: 'time' }), of('agm_time', 'AGM time', { type: 'time' }))}
    </>
  ), form.meeting_dates?.length ? `${form.meeting_dates.length} meetings` : 'to fill');

  const toggle = (items, value, onPick, label) => (
    <div className="flex gap-1" role="group" aria-label={label}>
      {items.map(([v, text]) => (
        <button key={text} type="button" aria-pressed={value === v} onClick={() => onPick(v)}
          className={`flex-1 h-7 text-[11.5px] font-semibold border ${value === v ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`} style={value === v ? { background: NAVY } : undefined}>{text}</button>
      ))}
    </div>
  );
  const note = (t) => <div className="border px-2.5 py-1.5 text-[11.5px] border-emerald-300 bg-emerald-50 text-emerald-900">{t}</div>;
  const fyNow = form.fy_start === 2025;

  if (tab === 'adt') {
    return (
      <>
        {toggle([[true, 'Appointed this AGM'], [false, 'Not this year']], appointing, setAppointing, 'Auditor appointment')}
        {!appointing ? note('No ADT-1 and no appointment papers this year.') : (
          <>
            {section('appoint', 'Auditor and appointment', (
              <>
                <p className={`text-[11px] ${s.muted}`}>ADT-1 is due within 15 days of the AGM.</p>
                {two(of('agm_date', 'AGM date', { type: 'date' }), of('agm_time', 'AGM time', { type: 'time' }))}
                {auditor('name', "Auditor's name")}
                {two(auditor('mem_no', 'Membership no.'), auditor('title', 'Designation'))}
                {auditor('address', "Auditor's address")}
                {auditor('proceedings', 'Pending proceedings', { placeholder: 'NIL' })}
                {two(of('request_date', 'Consent request date', { type: 'date' }), of('consent_date', 'Consent date', { type: 'date' }))}
                {of('auditor_bm_date', 'Board appointed auditor on', { type: 'date' })}
                {two(detail('firm_name', 'Firm name'), detail('frn', 'Firm reg. no.'))}
              </>
            ))}
            {companyBox}{directors}{signing}
          </>
        )}
      </>
    );
  }
  if (tab === 'aoc4') {
    return (
      <>
        {fyNow && note('FY 2025-26: no additional fee up to 31 Dec 2026 (MCA General Circular 05/2026).')}
        {dates(true)}
        {companyBox}
        {directors}
        {signing}
        {section('auditor', 'Auditor and audit report', (
          <>
            {auditor('name', "Auditor's name")}
            {two(auditor('mem_no', 'Membership no.'), detail('frn', 'Firm reg. no.'))}
            {two(detail('udin', 'UDIN'), detail('signed_on', 'Report signed on'))}
            {detail('opinion', 'Opinion')}
            {two(detail('authorized_capital', 'Authorised capital'), detail('paid_up_capital', 'Paid-up capital'))}
          </>
        ))}
        {section('figures', 'Figures, in rupees', (
          <div className="space-y-1.5">
            {FIGURE_LABELS.map(([k, label]) => (
              <React.Fragment key={k}>{two(
                field(`${label}, this year`, form.figures[k], (v) => set({ figures: { ...form.figures, [k]: v } }), { inputMode: 'decimal' }),
                field('Previous year', form.previous?.[k], (v) => set({ previous: { ...form.previous, [k]: v } }), { inputMode: 'decimal', 'aria-label': `${label}, previous year` }),
              )}</React.Fragment>
            ))}
          </div>
        ))}
        {section('related', 'Related parties (AOC-2)', (
          <>
            <p className={`text-[11px] ${s.muted}`}>Read from the note to the accounts. Check each amount there, and untick what section 188 does not cover.</p>
            {form.related?.length > 0 && (
              <button type="button" className={`${s.btn} w-full`} onClick={() => onAsk(Math.max(0, form.related.findIndex((r) => r.answered === false)))}>
                {form.related.some((r) => r.answered === false) ? `Answer the questions (${form.related.filter((r) => r.answered === false).length} left)` : 'Go through the questions again'}
              </button>
            )}
            {field('Board approved these on', form.related_approval, (v) => set({ related_approval: v }), { type: 'date' })}
            {(form.related || []).map((r, i) => {
              const put = (p) => set({ related: form.related.map((x, k) => (k === i ? { ...x, ...p } : x)) });
              const cell = (key, label, extra) => field(label, r[key], (v) => put({ [key]: v }), extra);
              return (
                <div key={i} className={`border p-1.5 space-y-1 ${s.line}`}>
                  <div className="flex items-center gap-2">
                    <label className={`mr-auto flex items-center gap-1.5 text-[11.5px] font-semibold ${s.text}`}>
                      <input type="checkbox" checked={r.include !== false} onChange={(e) => put({ include: e.target.checked })} />Include in AOC-2
                    </label>
                    <button type="button" className={`${s.btn} !h-6 !px-1.5`} aria-label={`Remove transaction ${i + 1}`} onClick={() => set({ related: form.related.filter((_, k) => k !== i) })}><Trash2 className="w-3 h-3" /></button>
                  </div>
                  {r.include !== false && (
                    <>
                      {two(cell('party', 'Related party'), cell('relation', 'Relationship'))}
                      {two(cell('nature', 'Transaction'), cell('amount', 'Amount (Rs.)', { inputMode: 'decimal' }))}
                      {two(cell('duration', 'Duration'), cell('advance', 'Advance, if any'))}
                      <label className={`flex items-center gap-1.5 text-[11.5px] ${s.text}`}>
                        <input type="checkbox" checked={r.arms_length === false} onChange={(e) => put({ arms_length: !e.target.checked })} />Not at arm’s length
                      </label>
                      {r.arms_length === false && <>{cell('justification', 'Justification')}{cell('special_resolution', 'Special resolution passed on', { type: 'date' })}</>}
                    </>
                  )}
                </div>
              );
            })}
            <button type="button" className={`${s.btn} w-full`} onClick={() => set({ related: [...(form.related || []), { party: '', relation: '', nature: '', amount: '', include: true, arms_length: true }] })}><Plus className="w-3.5 h-3.5" />Add a transaction</button>
          </>
        ), form.related?.length ? `${form.related.filter((r) => r.include !== false).length} included` : '')}
        {form.statements?.length > 0 && section('statements', 'AOC-4 data sheet figures', (
          form.statements.map((row, i) => (
            <div key={i}>
              <span className={`block text-[11px] ${s.muted}`}>{row[0]}</span>
              <div className="flex gap-1">
                {[1, 2].map((c) => <React.Fragment key={c}>{small_(row[c], `${row[0]}, ${c === 1 ? 'this' : 'previous'} year`, (v) => set({ statements: form.statements.map((r, n) => (n === i ? r.map((x, k) => (k === c ? v : x)) : r)) }))}</React.Fragment>)}
              </div>
            </div>
          ))
        ))}
        {section('workplace', 'Workplace statements', (
          <>
            <p className={`text-[11px] ${s.muted}`}>Sexual harassment complaints in the year</p>
            <div className="grid grid-cols-3 gap-1">
              {of('posh_received', 'Received', { inputMode: 'numeric' })}{of('posh_disposed', 'Disposed', { inputMode: 'numeric' })}{of('posh_pending', 'Over 90 days', { inputMode: 'numeric' })}
            </div>
            <label className={`flex gap-1.5 items-start text-[11.5px] ${s.text}`}>
              <input type="checkbox" className="mt-0.5" checked={form.maternity !== false} onChange={(e) => set({ maternity: e.target.checked })} />
              The company has complied with the Maternity Benefit Act, 1961
            </label>
          </>
        ))}
        {section('attach', 'Attach to the form', (
          <>
            {ATTACH.map((a) => <label key={a} className={`flex gap-1.5 items-start text-[11.5px] ${s.text}`}><input type="checkbox" className="mt-0.5" />{a}</label>)}
            <button type="button" className={`${s.btn} w-full`} onClick={onChecks}>Schedule III and report checks</button>
          </>
        ))}
      </>
    );
  }
  if (tab === 'mgt') {
    return (
      <>
        {companyType === 'private' ? (
          <>
            {toggle([['MGT-7', 'MGT-7'], ['MGT-7A', 'MGT-7A']], annual, setKind, 'Annual return form')}
            <p className={`text-[11px] ${s.muted}`}>{small ? 'A small company (capital up to ₹10 crore and turnover up to ₹100 crore) files MGT-7A.' : 'Above the small company limits, so MGT-7.'} A holding or subsidiary company is never small.</p>
          </>
        ) : <p className={`text-[11px] ${s.muted}`}>{companyType === 'section_8' ? 'A Section 8 company' : 'A public company'} is never a small company, so it files MGT-7.</p>}
        {fyNow && note('FY 2025-26: no additional fee up to 31 Jan 2027.')}
        {companyType === 'section_8' && section('certifier', 'Declaration signed by', (
          <>
            {signedBy('name', 'Professional’s name')}
            {two(signedBy('cp_no', 'CP no.'), signedBy('mem_no', 'Membership no.'))}
            {signedBy('title', 'Designation')}
          </>
        ), certifier?.name ? '' : 'to fill')}
        {dates(false)}{companyBox}{directors}{members}{signing}
      </>
    );
  }
  return (
    <>
      <p className={`text-[11px] ${s.muted}`}>MBP-1 is given at the first board meeting of each financial year, and again when an interest changes.</p>
      {interests}
      {section('signed', 'Signed on', (
        <>
          {two(of('disclosure_date', 'Date', { type: 'date' }), of('disclosure_place', 'Place', { placeholder: form.place }))}
          <p className={`text-[11px] ${s.muted}`}>Left empty, the date of the first board meeting and the place of signing are used.</p>
        </>
      ))}
      {companyBox}
    </>
  );
}
