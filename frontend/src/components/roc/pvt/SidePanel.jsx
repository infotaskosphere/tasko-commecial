// Right of the preview: every detail that is printed on the papers of the open tab, each in a section that folds away.
import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { FIGURE_LABELS } from '../AnnualDocsTab';
import DateFields from './DateFields';
import { NAVY, styles, money } from './ui';

const ATTACH = ['Financial statements', 'Audit report', 'Signed directors’ report', 'AOC-2, if there are related party contracts'];
// boxes of the ADT-1 draft; a box with choices is a list, and an empty one keeps what the app worked out (highlighted yellow)
const ADT_BOXES = [
  ['Appointment', [['appointment_nature', 'Nature of appointment', ['Appointment of Auditors in AGM', 'Re-appointment of Auditors in AGM', 'First auditor appointed by the Board', 'First auditor appointed by members', 'Appointment to fill a casual vacancy']],
    ['auditor_category', 'Category of auditor', ['Auditor\u2019s firm', 'Individual']], ['previous_years', 'Years this auditor has already audited'], ['audit_committee', 'Audit Committee’s recommendation considered', ['Not Applicable', 'Yes', 'No']],
    ['class_139_2', 'Class of company under section 139(2)', ['No', 'Yes']], ['joint_auditors', 'Joint auditors', ['No', 'Yes']], ['auditor_count', 'Number of auditors'], ['within_20', 'Within the limit of twenty companies', ['Yes', 'No']]]],
  ['Auditor’s PAN and address', [['auditor_pan', 'PAN of auditor or firm'], ['auditor_area', 'Area / locality'], ['auditor_city', 'City'], ['auditor_district', 'District'], ['auditor_state', 'State'], ['auditor_email', 'Email']]],
  ['Signing the e-form', [['resolution_no', 'Board resolution no.'], ['resolution_date', 'Resolution dated']]],
];
// boxes of the MGT-7A draft that none of the uploaded papers answer
const MGT_BOXES = [
  ['Office and contact', [['latitude', 'Latitude of registered office'], ['longitude', 'Longitude'], ['telephone', 'Telephone with STD code'], ['website', 'Website']]],
  ['Business activity', [['activity_group', 'Main activity group code'], ['activity_group_desc', 'Description of that group'], ['activity_code', 'Business activity code'], ['activity_desc', 'Description of the business'], ['activity_turnover', '% of turnover'], ['company_category', 'Category of the company'], ['company_subcategory', 'Sub-category'], ['rta', 'Number of registrar and transfer agents']]],
  ['Company secretary’s certificate', [['certify_mgt7', 'Certified by a company secretary (MGT-8)', ['Yes']]]],
  ['Members and capital', [['public_holders', 'Shareholders who are not promoters (names, with commas)'], ['female_members', 'Shareholders who are women'], ['associates', 'Associate companies and joint ventures'], ['transfers', 'Share transfers in the year', ['Nil', 'Attached']], ['debentures_nc', 'Classes of debentures'], ['previous_agm_date', 'Last year’s AGM date']]],
  ['Other answers', [['filing_type', 'Type of filing', ['Original', 'Revised']], ['remuneration', 'Remuneration of directors'], ['compliances', 'All compliances made', ['Yes', 'No']], ['penalties', 'Penalties'], ['compounding', 'Compounding of offences']]],
  ['Signing the e-form', [['resolution_no', 'Board resolution no.'], ['resolution_date', 'Resolution dated']]],
];
// and those only MGT-7 asks
const MGT7_BOXES = [
  ['MGT-7 only', [['demat_shares', 'Shares held in demat form'], ['isin', 'ISIN of the equity shares'], ['committee_meetings', 'Committee meetings held'],
    ['holding_cin', 'CIN of the holding company']]],
];
// MGT-8: what is typed replaces the sentence the app worked out for that point
const MGT8_BOXES = [
  ['MGT-8: replace a point', [['m8_class', 'Kind of company'], ['m8_registers', 'Registers and records'], ['m8_filings', 'Forms and returns filed'], ['m8_meetings', 'Meetings and minutes'],
    ['m8_abeyance', 'Rights held in abeyance'], ['m8_signing', 'Signing of accounts and Board’s report'], ['m8_auditor', 'Appointment of auditor'], ['m8_members_register', 'Closure of the register of members'], ['m8_loans185', 'Loans to directors (section 185)'],
    ['m8_related', 'Related party contracts (section 188)'], ['m8_shares', 'Issue, buy-back or reduction of shares'], ['m8_dividend', 'Dividend'], ['m8_approvals', 'Approvals from authorities'],
    ['m8_borrowings', 'Borrowings and charges'], ['m8_loans186', 'Loans and investments (section 186)'], ['m8_moa', 'Changes to MoA / AoA'], ['m8_csr', 'CSR (section 135)'],
    ['m8_observation', 'Observation or qualification'], ['m8_udin', 'UDIN']]],
];
// boxes of the AOC-4 drafts that none of the uploaded papers answer
const AOC_BOXES = [
  ['E-form details', [['adt1_srn', 'SRN of Form ADT-1'], ['auditor_pan', 'PAN of auditor or firm'], ['auditor_city', 'Auditor’s city'], ['auditor_state', 'Auditor’s state'], ['server_address', 'Where the books’ server is']]],
  ['Signing the e-forms', [['resolution_no', 'Board resolution no.'], ['resolution_date', 'Resolution dated']]],
  ['Books and cost records', [['books_electronic', 'Books kept in electronic form (Yes / No)'], ['service_provider', 'Service provider of the books'], ['cloud', 'Books on cloud (Yes / No)'], ['cost_records', 'Cost records mandated (Yes / No)'], ['cost_audit', 'Cost audit mandated (Yes / No)']]],
  ['Principal product or service', [['product_code', 'NPCS / ITC code (4 digit)'], ['product_desc', 'Description'], ['product_code8', 'NPCS / ITC code (8 digit)'], ['product_desc8', 'Description of that code']]],
  ['Board’s report extract', [['web_address', 'Web address of annual return'], ['employees_female', 'Female employees'], ['employees_male', 'Male employees'], ['employees_transgender', 'Transgender employees']]],
];
const REPORT_PARTS = [['opinion', 'Opinion'], ['qualified_basis', 'Basis for qualified opinion'], ['basis', 'Basis of opinion'], ['uncertainty', 'Material uncertainty'], ['emphasis', 'Emphasis of matter'],
  ['kam', 'Key audit matters'], ['other_info', 'Other information'], ['management', 'Management’s responsibility'], ['auditor_resp', 'Auditor’s responsibility'], ['rule11', 'Rule 11 matters'],
  ['other_matter', 'Other matters'], ['legal', 'Legal and regulatory requirements'], ['ifc', 'Internal financial controls']];

const NO_INTEREST = { cin: '', name: '', nature: 'Director', shareholding: '', since: '' };

/** The other companies and LLPs of the client directory in which a director's DIN appears. */
export const interestsFrom = (companies, company, din) => {
  const id = String(din || '').trim();
  if (!id) return [];
  const has = (list) => (list || []).some((p) => String(p.din || '').trim() === id && !p.date_of_cessation);
  return (companies || []).filter((c) => String(c.id) !== String(company?.id) && (has(c.directors) || has(c.designated_partners)))
    .map((c) => ({ ...NO_INTEREST, cin: c.cin || c.llpin || '', name: c.company_name || '', nature: c.llpin && !c.cin ? 'Designated partner' : 'Director' }));
};

function Section({ id, title, note, open, onToggle, s, children }) {
  return (
    <section data-section={id} className={`border ${s.line}`}>
      <button type="button" aria-expanded={open} onClick={onToggle} className={`w-full flex items-center gap-1.5 px-2 py-1.5 text-left ${s.soft}`}>
        {open ? <ChevronDown className="w-3.5 h-3.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0" />}
        <span className={`text-[11.5px] font-semibold mr-auto ${s.text}`}>{title}</span>
        {note ? <span className={`text-[11px] ${s.muted}`}>{note}</span> : null}
      </button>
      {open && <div className="p-2 space-y-2">{children}</div>}
    </section>
  );
}

export default function SidePanel({ tab, form, setForm, company, companies, annual, small, setKind, appointing, setAppointing, since, setSince, agmYear, firstYear, unasked, why, mgt8, onChecks, onAsk, isDark, companyType, certifier, onCertifier, forms, jump }) {
  const s = styles(isDark);
  // each step remembers its own open section; on the Forms step the boxes of the form are open first
  const [opened, setOpened] = useState({ adt: 'appoint', aoc4: 'dates', mgt: 'dates', disclosures: 'interests', adt_forms: 'boxes', aoc4_forms: 'boxes', mgt_forms: 'boxes' });
  const at = forms ? `${tab}_forms` : tab;
  const section = (id, title, children, note) => (
    <Section key={id} id={id} s={s} title={title} note={note} open={opened[at] === id} onToggle={() => setOpened((o) => ({ ...o, [at]: o[at] === id ? '' : id }))}>{children}</Section>
  );

  // a proofreading point opens the section it is about
  useEffect(() => {
    if (!jump) return undefined;
    setOpened((o) => ({ ...o, [forms ? `${jump.tab}_forms` : jump.tab]: jump.section }));
    const id = setTimeout(() => document.querySelector(`[data-section="${jump.section}"]`)?.scrollIntoView({ block: 'nearest' }), 80);
    return () => clearTimeout(id);
  }, [jump]); // eslint-disable-line react-hooks/exhaustive-deps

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
          {small_(p.designation, 'Designation', (v) => person(i, { designation: v }))}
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
      <DateFields value={form} onChange={set} people={form.people} auditor={withAuditor} auditSigned={form.details?.signed_on} fy={form.fy_start} firstAgm={firstYear} isDark={isDark} />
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

  const choice = (label, value, onChange, options) => (
    <label className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <select className={s.input} value={value || ''} onChange={(e) => onChange(e.target.value)}>
        <option value="">As worked out by the app</option>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  );
  const boxes = (groups, extra) => section('boxes', 'Boxes of this form', (
    <>
      <p className={`text-[11px] ${s.muted}`}>Yellow on the page is worked out or assumed; a yellow line is still blank. What you type here shows without yellow.</p>
      {extra}
      {groups.map(([title, rows]) => (
        <div key={title} className="space-y-1">
          <p className={`text-[11px] font-semibold ${s.text}`}>{title}</p>
          {rows.map(([k, label, options]) => {
            const put = (v) => set({ aoc: { ...form.aoc, [k]: v } });
            return <React.Fragment key={k}>{options ? choice(label, form.aoc?.[k], put, options) : field(label, form.aoc?.[k], put, k.endsWith('_date') ? { type: 'date' } : {})}</React.Fragment>;
          })}
        </div>
      ))}
    </>
  ));

  if (tab === 'adt') {
    return (
      <>
        {firstYear ? <p className={`text-[11px] ${s.muted}`}>The company’s first AGM: the auditor is appointed now, so ADT-1 is due.</p> : (
          <label className="block min-w-0">
            <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>Present auditor was appointed at the AGM of</span>
            <select className={s.input} value={since || ''} onChange={(e) => setSince(e.target.value)}>
              <option value="">Choose the year</option>
              <option value={agmYear}>{agmYear}: this AGM (new auditor)</option>
              {[1, 2, 3, 4].map((k) => <option key={k} value={agmYear - k}>{agmYear - k}: 5 years not over</option>)}
              <option value={agmYear - 5}>{agmYear - 5} or earlier: 5 years over</option>
              {since && since < agmYear - 5 ? <option value={since}>{since}: 5 years over</option> : null}
            </select>
          </label>
        )}
        {unasked && note('Year not chosen: ADT-1 is taken as due. Choose the year to be sure.')}
        {toggle([[true, 'Appointed this AGM'], [false, 'Not this year']], appointing, setAppointing, 'Auditor appointment')}
        {!appointing ? note('No ADT-1 and no appointment papers this year.') : (
          <>
            {forms && boxes(ADT_BOXES)}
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
        {section('report', 'Auditor’s report, as read', (
          <>
            {!form.report?.opinion && !form.report?.legal && <p className={`text-[11px] ${s.muted}`}>Not read yet. Upload the signed audit report in step 1, or type the sections here.</p>}
            {REPORT_PARTS.filter(([k]) => form.report?.[k] !== undefined || ['opinion', 'basis', 'management', 'auditor_resp', 'rule11', 'legal', 'ifc'].includes(k)).map(([k, label]) => (
              <label key={k} className="block min-w-0">
                <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}{form.report_unsure?.[k]?.length ? <span className="bg-yellow-200 text-slate-900 px-1"> check the yellow words</span> : null}</span>
                <textarea rows={3} className={`${s.input} !h-auto resize-y`} value={form.report?.[k] || ''} onChange={(e) => set({ report: { ...form.report, [k]: e.target.value } })} />
              </label>
            ))}
          </>
        ), form.report?.opinion || form.report?.legal ? 'read' : 'to fill')}
        {forms && section('boxes', 'Other boxes of the e-forms', (
          AOC_BOXES.map(([title, boxes]) => (
            <div key={title} className="space-y-1">
              <p className={`text-[11px] font-semibold ${s.text}`}>{title}</p>
              {boxes.map(([k, label]) => <React.Fragment key={k}>{field(label, form.aoc?.[k], (v) => set({ aoc: { ...form.aoc, [k]: v } }))}</React.Fragment>)}
            </div>
          ))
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
                  {r.unsure && <p className="text-[11px] font-semibold text-red-600">Check this amount against the page: the scan was not clear.</p>}
                  {r.include === false && (
                    <p className={`text-[11px] ${s.muted}`}>{[r.party, r.nature, r.amount && `Rs. ${money(r.amount)}`].filter(Boolean).join(' · ')}{r.why ? `. Left out: section 188 does not cover ${r.why}.` : ''}</p>
                  )}
                  {r.include !== false && (
                    <>
                      {two(cell('party', 'Related party'), cell('relation', 'Relationship'))}
                      {two(cell('nature', 'Transaction'), cell('amount', 'Amount (Rs.)', { inputMode: 'decimal' }))}
                      {two(cell('duration', 'Duration'), cell('advance', 'Advance, if any'))}
                      {cell('cin', 'CIN / LLPIN / PAN of the party')}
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
            <p className={`text-[11px] ${s.muted}`}>{why}{small ? ' If it has a subsidiary (a holding company), choose MGT-7.' : ''}</p>
          </>
        ) : <p className={`text-[11px] ${s.muted}`}>{why}</p>}
        {fyNow && note('FY 2025-26: no additional fee up to 31 Jan 2027.')}
        {forms && boxes([...MGT_BOXES, ...(annual === 'MGT-7' ? MGT7_BOXES : []), ...(mgt8 ? MGT8_BOXES : [])], two(detail('pan', 'Company PAN'), detail('date_of_incorporation', 'Incorporated on')))}
        {mgt8 && <p className={`text-[11px] ${s.muted}`}>MGT-8 applies: a practising company secretary certifies the annual return (capital ₹10 crore or turnover ₹50 crore and above).</p>}
        <p className={`text-[11px] ${s.muted}`}>The annual return is due within 60 days of the AGM.{annual === 'MGT-7' ? ' A company secretary signs it with a director: one in practice where the company has none.' : ''}</p>
        {(companyType === 'section_8' || annual === 'MGT-7' || mgt8) && section('certifier', companyType === 'section_8' ? 'Declaration signed by' : 'Company secretary who signs', (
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
