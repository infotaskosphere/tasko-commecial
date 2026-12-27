// ROC Sphere → Pvt | Public Ltd and Section 8 Annual Compliance (shared helpers) / LLP Compliance. Choose a company (filled from Clients), add the few things
// that change each year, and the papers appear in the firm's wording, editable like Word, then Word / PDF / print.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CalendarCheck, ChevronLeft, ChevronRight, FileArchive, FilePen, FileText, Loader2, Pencil, Plus, Printer, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import PagePreview from './PagePreview';
import NewClientButton from './NewClientButton';
import EntityFrame from './EntityFrame';
import LlpUpload, { useLlpRead } from './llp/LlpUpload';
import LlpForms from './llp/LlpForms';
import DownloadAll from './pvt/DownloadAll';
import { interestsFrom } from './pvt/SidePanel';

const BASE = '/roc-sphere/compliance';
const NAVY = 'var(--onx-shade, #0D3B66)';
import ProofPopup from './pvt/ProofPopup';
import useRocDraft, { DraftNote } from './useRocDraft';
import { mayRoc } from './parts';
import { useAuth } from '@/contexts/AuthContext';

export const AUDITOR = { name: '', title: 'CHARTERED ACCOUNTANT', mem_no: '', address: '', proceedings: '' };
export const FIGURES = { revenue: '', other_income: '', total_expenses: '', prior_period: '', exceptional: '', current_tax: '', deferred_tax: '', earlier_tax: '' };
export const FIGURE_LABELS = [['revenue', 'Revenue from operations'], ['other_income', 'Other income'], ['total_expenses', 'Total expenses'],
  ['prior_period', 'Prior period expense'], ['exceptional', 'Exceptional items'], ['current_tax', 'Current tax'], ['deferred_tax', 'Deferred tax'], ['earlier_tax', 'Tax of earlier years']];

const DEED = { deed_date: '', original_date: '', form: 'full', business: '', changes: '', interest_rate: '12', city: '' };
// what each choice on the LLP tab makes; "annual" is the ticked list
const DEED_PAPERS = { deed: ['llp_deed'], supplementary: ['llp_supplementary'] };
const FORM_PAPERS = ['llp_form8', 'llp_form11'];        // step 4: what is filled in on the MCA portal
const PAPERS = [['annual', 'Annual papers'], ['deed', 'LLP deed'], ['supplementary', 'Supplementary deed']];

/** The year that has just ended: FY 2025-26 from April 2026 to March 2027. */
export const lastFyStart = () => { const d = new Date(); return d.getMonth() >= 3 ? d.getFullYear() - 1 : d.getFullYear() - 2; };

export const emptyForm = (entity) => ({
  entity, name: '', cin: '', office: '', email: '', fy_start: lastFyStart(), place: '', report_date: '', request_date: '', consent_date: '',
  agm_date: '', agm_time: '11:00', meeting_time: '11:00', disclosure_date: '', disclosure_place: '', posh_received: '0', posh_disposed: '0', posh_pending: '0', maternity: true, auditor_bm_date: '', meeting_dates: ['', '', '', ''], meeting_date: '', face_value: '10',
  people: [], members: [], signer1: 0, signer2: 1, auditor: { ...AUDITOR }, figures: { ...FIGURES }, documents: null,
  paper: 'annual', deed: { ...DEED },
});

// Kept outside the component so moving to another tab and back loses nothing.
const DRAFTS = {};

// What actually went wrong, in words: the server's own message, the box it refused, or why nothing came back.
export const errMsg = (e, fallback) => {
  const detail = e?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  const what = fallback.replace(/ Please try again\.$/, '');
  if (Array.isArray(detail) && detail.length) {
    const d = detail[0];
    return `${what} Reason: ${(d.loc || []).filter((x) => x !== 'body').join(' → ')}: ${d.msg}`;
  }
  const code = e?.response?.status;
  if (code) return `${what} Reason: the server answered with error ${code}${code >= 502 ? ' (it may be restarting; try again in a minute)' : ''}.`;
  if (e?.code === 'ECONNABORTED') return `${what} Reason: the server took too long to answer.`;
  if (e?.request) return `${what} Reason: the server could not be reached. Check your internet connection.`;
  return e?.message ? `${what} Reason: ${e.message}` : fallback;
};
export async function blobError(e, fallback) {
  const d = e?.response?.data;
  if (d instanceof Blob) {
    let data = {};
    try { data = JSON.parse(await d.text()); } catch { /* not JSON */ }
    return errMsg({ response: { ...e.response, data } }, fallback);
  }
  return errMsg(e, fallback);
}

export const belongs = (entity, c) => {
  const llp = c.category === 'llp' || (!!c.llpin && !c.cin);
  if (entity === 'llp') return llp;
  return !llp && (c.category === 'section_8') === (entity === 's8');
};

export const fromCompany = (entity, c) => {
  let list = entity === 'llp' ? (c.designated_partners?.length ? c.designated_partners : c.directors) : c.directors;
  if (entity === 'llp') {
    const key = (p) => String(p.din || p.name || '').trim().toLowerCase();
    const have = new Set((list || []).map(key));
    list = [...(list || []), ...(c.partners || []).filter((p) => !have.has(key(p))).map((p) => ({ ...p, designated: false }))];
  }
  return {
    name: c.company_name || '', cin: c.cin || c.llpin || '', office: c.registered_office_address || '', email: c.email || '',
    ...(entity === 'llp' && c.date_of_incorporation ? { details: { date_of_incorporation: String(c.date_of_incorporation).slice(0, 10) } } : {}),
    people: (list || []).filter((p) => !p.date_of_cessation).map((p) => ({ name: p.name || '', din: p.din || '', appointed: p.date_of_appointment || '', contribution: '', ...(entity !== 'llp' && p.designation ? { designation: p.designation } : {}), ...(p.designated === false ? { designated: false } : {}) })),
    members: (c.shareholders || []).map((m) => ({ name: m.name || '', address: m.address || m.details || '', folio: m.folio_no || '', shares: String(m.shares_held || m.shares || '') })),
    signer1: 0, signer2: 1,
  };
};

const Field = ({ label, hint, children, className = '', muted }) => (
  <label className={`block min-w-0 ${className}`}>
    <span className={`block text-[11.5px] font-semibold mb-1 ${muted}`}>{label}</span>
    {children}
    {hint ? <span className={`block text-[11px] mt-0.5 ${muted}`}>{hint}</span> : null}
  </label>
);

export default function AnnualDocsTab({ entity, companies, onReload, onSync, syncing, isDark }) {
  const { user } = useAuth();
  const llp = entity === 'llp';
  const [form, setForm] = useState(() => DRAFTS[entity]?.form || emptyForm(entity));
  const [companyId, setCompanyId] = useState(() => DRAFTS[entity]?.companyId || '');
  const [catalog, setCatalog] = useState([]);
  const [options, setOptions] = useState(() => DRAFTS[entity]?.options || { paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 });
  const [docs, setDocs] = useState([]);
  const [missing, setMissing] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [step, setStep] = useState(llp ? 'upload' : 'company');
  const [shown, setShown] = useState('');                 // which document the side preview shows
  const [editing, setEditing] = useState(false);
  const editorRef = useRef(null);
  const paper = llp ? form.paper || 'annual' : 'annual';
  const forms = llp && paper === 'annual' && step === 'forms';
  const wanted = (llp && DEED_PAPERS[paper]) || (forms ? FORM_PAPERS : (form.documents || []).filter((k) => !FORM_PAPERS.includes(k)));
  const payload = (f) => ({ ...f, documents: wanted });
  const [all, setAll] = useState(null);                  // the download list, while it is open
  const [skipped, setSkipped] = useState([]);
  const edited = useRef(DRAFTS[entity]?.edited || {});
  const seq = useRef(0);

  const reader = useLlpRead(companyId, DRAFTS[entity]?.files, errMsg);
  useEffect(() => { DRAFTS[entity] = { form, companyId, options, edited: edited.current, files: reader.files }; }, [entity, form, companyId, options, reader.files]);

  useEffect(() => {
    let live = true;
    api.get(`${BASE}/config`, { params: { entity }, _silent: true }).then(({ data }) => {
      if (!live) return;
      setCatalog(data.documents || []);
      setForm((f) => ({
        ...f,
        documents: f.documents || (data.documents || []).filter((d) => d.group !== 'deed' && d.group !== 'form').map((d) => d.key),
        auditor: f.auditor.name ? f.auditor : { ...AUDITOR, ...data.auditor },
        report_date: f.report_date || data.today,
      }));
    }).catch((e) => toast.error(errMsg(e, 'Could not load the annual compliance settings.')));
    return () => { live = false; };
  }, [entity]);

  useEffect(() => {
    if (!form.documents) return undefined;
    const n = ++seq.current;
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const { data } = await api.post(`${BASE}/preview`, payload(form), { _silent: true });
        if (n !== seq.current) return;
        setDocs(data.documents || []); setMissing(data.missing || []); setError('');
      } catch (e) {
        if (n === seq.current) setError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 400);
    return () => clearTimeout(id);
  }, [form, forms]); // eslint-disable-line react-hooks/exhaustive-deps

  const mine = useMemo(() => companies.filter((c) => belongs(entity, c)).sort((a, b) => String(a.company_name).localeCompare(String(b.company_name))), [companies, entity]);
  const draft = useRocDraft({
    entity, companyId, fy: form.fy_start, form, edited,
    onRestore: (d) => {
      edited.current = { ...d.edited };
      setForm((f) => ({ ...f, ...d.form, documents: d.form.documents?.length ? d.form.documents : f.documents }));
    },
  });
  // every change made by a person goes through these, so it is saved
  const change = (next) => { draft.touch(); setForm(next); };
  const set = (patch) => change((f) => ({ ...f, ...patch }));
  const setRow = (key, i, patch) => change((f) => ({ ...f, [key]: f[key].map((r, k) => (k === i ? (typeof r === 'string' ? patch : { ...r, ...patch }) : r)) }));
  const addRow = (key, row) => change((f) => ({ ...f, [key]: [...f[key], row] }));
  const dropRow = (key, i) => change((f) => ({ ...f, [key]: f[key].filter((_, k) => k !== i) }));

  const pick = async (id, added) => {
    setCompanyId(id);
    const c = added || companies.find((x) => String(x.id) === id);
    if (!c) return;
    // a new company: drop the pages edited for the previous one
    Object.keys(edited.current).forEach((k) => delete edited.current[k]);
    setDocs([]);
    const patch = fromCompany(entity, c);
    // Form 11 lists each partner's other companies and LLPs: taken from the client directory by DPIN
    if (llp) patch.people = patch.people.map((p) => ({ ...p, interests: interestsFrom(companies, c, p.din) }));
    // filled from Clients, nothing typed yet; nothing typed for the previous company is carried over
    setForm((f) => ({ ...emptyForm(entity), fy_start: f.fy_start, documents: f.documents, auditor: f.auditor, report_date: f.report_date, paper: f.paper, ...patch }));
    if (c.client_id && (!patch.email || !patch.office)) {
      try {
        const { data } = await api.get(`/clients/${c.client_id}`, { _silent: true });
        setForm((f) => ({ ...f, email: f.email || data.email || '', office: f.office || [data.address, data.city, data.state, data.pincode].filter(Boolean).join(', ') }));
      } catch { /* this login may not open Clients; the details can be typed */ }
    }
    toast.success(`Filled from ${c.company_name}. Please check the details.`);
  };

  const startAgain = async () => {
    if (!window.confirm('Remove the saved details for this company and year?')) return;
    try {
      await draft.startAgain();
      pick(companyId);
    } catch (e) { toast.error(errMsg(e, 'Could not remove the saved details.')); }
  };

  const saveAuditor = async () => {
    try { await api.put(`${BASE}/auditor`, form.auditor, { _silent: true }); toast.success('Auditor saved. It will be filled in next time.'); }
    catch (e) { toast.error(errMsg(e, 'Could not save the auditor.')); }
  };

  const listed = docs.filter((d) => wanted.includes(d.key.replace(/_\d+$/, '')));      // never the other step's, while it loads
  // the pages as they stand: from the editor when it is open, otherwise with any changes made in it earlier
  const pagesOf = (list) => {
    const live = editing && editorRef.current ? editorRef.current.getPages() : [];
    return list.map((d) => ({ key: d.key, title: d.title, html: live.find((p) => p.key === d.key)?.html ?? edited.current[d.key] ?? d.html }));
  };
  const [proof, setProof] = useState(null);
  // proofread before the papers leave; a clean set goes straight on
  const proofThen = async (action, list, go) => {
    let findings = null;
    try {
      const { data } = await api.post(`${BASE}/proofread`, { data: { ...form, documents: [...new Set(list.map((d) => d.key.replace(/_\d+$/, '')))] }, pages: pagesOf(list) }, { _silent: true });
      findings = data.findings;
    } catch (e) { toast.error(errMsg(e, 'The papers could not be proofread, so nothing was made. Please try again.')); }
    if (!findings) return;                                   // nothing leaves unread
    if (findings.length) { setProof({ findings, action, go }); return; }
    toast.success('Proofread: nothing to correct.');
    go();
  };
  const label = paper === 'deed' ? 'LLP Agreement' : paper === 'supplementary' ? 'Supplementary LLP Agreement' : llp ? 'LLP Compliance' : 'Annual Compliance';
  const title = `${label} - ${form.name || 'Company'}`;
  const download = async (format, pages, fileName, files) => {
    setBusy(format);
    try {
      const { data, headers } = await api.post(`${BASE}/download`, { pages, options, part: 'llp', company: form.name, name: fileName },
        { params: files ? { format, files } : { format }, responseType: 'blob', timeout: files && files !== 'word' ? 300000 : 120000, _silent: true });
      downloadBlob(data, filenameFromDisposition(headers?.['content-disposition'], `${title}.${format}`));
      toast.success('Downloaded.');
    } catch (e) { toast.error(await blobError(e, 'The file could not be made. Please try again.')); }
    setBusy('');
  };
  // one paper from the preview; every paper of the step from the editor
  const printList = (list) => { const pages = pagesOf(list); return proofThen('printing', list, () => {
    api.post('/document-log/printed', { module: 'ROC Sphere', company: form.name || '', documents: pages.map((p) => p.title) }, { _silent: true }).catch(() => {});
    printPages(pages.map((p) => p.html), options, title);
  }); };
  const exportAs = async (format, list) => {
    if (!list.length) { toast.error('Choose a company and at least one document first.'); return; }
    if (missing.length) toast.warning(`Still needed, so check the blanks: ${missing.join('; ')}.`, { duration: 9000 });
    const pages = pagesOf(list);
    await proofThen('downloading', list, () => download(format, pages, form.name));
  };
  const kind = forms ? 'forms' : 'documents';
  const folder = forms ? 'LLP forms' : paper === 'annual' ? 'LLP documents' : 'LLP agreement';
  const downloadAll = (list, files) => {
    const pages = pagesOf(list).map((p) => ({ ...p, folder }));
    setAll(null);
    proofThen('downloading', list, () => download('zip', pages, `${form.name} ${forms ? 'MCA forms' : 'documents'}`, files));
  };
  const popup = proof && (
    <ProofPopup findings={proof.findings} action={proof.action} isDark={isDark} onFix={() => setProof(null)}
      onContinue={() => { const { go } = proof; setProof(null); go(); }} />
  );

  const card = isDark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = isDark ? 'border-slate-700' : 'border-slate-200';
  const text = isDark ? 'text-slate-100' : 'text-slate-800';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const input = `w-full h-9 px-2.5 text-[13px] border outline-none focus:border-[#1F6FB2] ${isDark ? 'bg-slate-950 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`;
  const btn = `inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-8 px-2.5 text-[12px] font-semibold border disabled:opacity-50 ${isDark ? 'border-slate-600 text-slate-200 hover:bg-slate-800' : 'border-slate-300 text-slate-700 hover:bg-slate-50'}`;
  const primary = 'inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-8 px-2.5 text-[12px] font-semibold text-white disabled:opacity-50';

  const dateInput = (key, label) => (
    <Field muted={muted} label={label}><input type="date" className={input} value={form[key]} onChange={(e) => set({ [key]: e.target.value })} /></Field>
  );
  const textInput = (key, label, extra = {}) => (
    <Field muted={muted} label={label}><input className={input} value={form[key]} onChange={(e) => set({ [key]: e.target.value })} {...extra} /></Field>
  );
  const auditorInput = (key, label, extra = {}) => (
    <Field muted={muted} label={label}><input className={input} value={form.auditor[key]} onChange={(e) => set({ auditor: { ...form.auditor, [key]: e.target.value } })} {...extra} /></Field>
  );
  const remove = (key, i, label) => (
    <button type="button" className={`${btn} !h-9`} onClick={() => dropRow(key, i)} aria-label={`Remove ${label} ${i + 1}`} title="Remove"><Trash2 className="w-3.5 h-3.5" /></button>
  );
  const add = (key, row, label) => <div><button type="button" className={btn} onClick={() => addRow(key, row)}><Plus className="w-3.5 h-3.5" />{label}</button></div>;
  const note = (t) => <p className={`text-[11.5px] ${muted}`}>{t}</p>;

  const deed = { ...DEED, ...form.deed };
  const setDeed = (key, value) => change((f) => ({ ...f, deed: { ...DEED, ...f.deed, [key]: value } }));
  const deedInput = (key, label, extra = {}) => (
    <Field muted={muted} label={label}><input className={input} value={deed[key]} onChange={(e) => setDeed(key, e.target.value)} {...extra} /></Field>
  );
  const deedText = (key, label, placeholder) => (
    <Field muted={muted} label={label}><textarea className={`${input} !h-24 py-1.5 resize-y`} maxLength={4000} value={deed[key]} placeholder={placeholder} onChange={(e) => setDeed(key, e.target.value)} /></Field>
  );
  const tick = (i, key, label, checked) => (
    <label className={`inline-flex items-center gap-1 text-[11.5px] ${muted}`}>
      <input type="checkbox" aria-label={`${label} ${i + 1}`} checked={checked} onChange={(e) => setRow('people', i, { [key]: e.target.checked })} />{label}
    </label>
  );
  const personInput = (p, i, key, label, extra = {}) => (
    <input className={input} value={p[key] || ''} placeholder={label} aria-label={`${label} ${i + 1}`} onChange={(e) => setRow('people', i, { [key]: e.target.value })} {...extra} />
  );

  const people = (
    <>
      {note(paper === 'annual' ? 'The two ticked sign the papers.' : 'Every partner listed signs the agreement. Shares must add up to 100%.')}
      {form.people.map((p, i) => (
        <div key={i} className={`grid gap-1.5 pb-2 border-b ${line}`}>
          <div className="flex gap-2 items-center">
            <input className={input} value={p.name} placeholder="Name" aria-label={`Name ${i + 1}`} onChange={(e) => setRow('people', i, { name: e.target.value })} />
            {paper === 'annual' && (
              <label className={`inline-flex items-center gap-1 text-[11.5px] ${muted}`}>
                <input type="checkbox" aria-label={`Signs ${i + 1}`} checked={form.signer1 === i || form.signer2 === i}
                  onChange={(e) => set(e.target.checked ? { signer1: form.signer2, signer2: i } : (form.signer1 === i ? { signer1: -1 } : { signer2: -1 }))} />Signs
              </label>
            )}
            {remove('people', i, 'person')}
          </div>
          {paper === 'annual' ? (
          <div className={`grid gap-2 ${llp ? 'grid-cols-3' : 'grid-cols-2'}`}>
            <input className={input} value={p.din} placeholder={llp ? 'DPIN' : 'DIN'} aria-label={`DIN ${i + 1}`} onChange={(e) => setRow('people', i, { din: e.target.value })} />
            <input className={input} type="date" value={p.appointed} title="Date of appointment" aria-label={`Appointed ${i + 1}`} onChange={(e) => setRow('people', i, { appointed: e.target.value })} />
            {llp && <input className={input} value={p.contribution} placeholder="Contribution Rs." aria-label={`Contribution ${i + 1}`} onChange={(e) => setRow('people', i, { contribution: e.target.value })} />}
          </div>
          ) : (
            <>
              <div className="grid grid-cols-3 gap-2">
                <Field muted={muted} label="DPIN">{personInput(p, i, 'din', 'DPIN')}</Field>
                <Field muted={muted} label="Contribution Rs.">{personInput(p, i, 'contribution', 'Contribution Rs.', { inputMode: 'decimal' })}</Field>
                <Field muted={muted} label="Profit share %">{personInput(p, i, 'share', 'Profit share %', { inputMode: 'decimal' })}</Field>
              </div>
              {personInput(p, i, 'relative', 'Parent or spouse name')}
              {personInput(p, i, 'address', 'Home address')}
            </>
          )}
          {llp && (
            <div className="flex flex-wrap gap-3">
              {tick(i, 'designated', 'Designated partner', p.designated !== false)}
              {paper === 'supplementary' && tick(i, 'joining', 'Joins by this deed', !!p.joining)}
            </div>
          )}
        </div>
      ))}
      {add('people', { name: '', din: '', appointed: '', contribution: '' }, llp ? 'Add partner' : 'Add director')}
    </>
  );

  const company = (
    <>
      {textInput('name', llp ? 'LLP name' : 'Company name')}
      {textInput('cin', llp ? 'LLPIN' : 'CIN')}
      {textInput('office', 'Registered office address')}
      {paper === 'annual' && textInput('email', 'Email')}
      <div className="grid grid-cols-2 gap-3">{textInput('place', 'Place of signing', { placeholder: 'e.g. Surat' })}{paper === 'annual' && dateInput('report_date', 'Signing date')}</div>
    </>
  );

  const documents = (
    <>
      {note(llp ? 'Standard drafts: check the wording. Form 8 and Form 11 are on step 4.' : 'The audit report is not made here. The auditor’s consent and certificate are standard drafts.')}
      {catalog.filter((d) => d.group !== 'deed' && d.group !== 'form').map((d) => (
        <label key={d.key} className={`flex items-center gap-2 text-[12.5px] ${text}`}>
          <input type="checkbox" checked={!!form.documents?.includes(d.key)}
            onChange={(e) => set({ documents: e.target.checked ? [...form.documents, d.key] : form.documents.filter((k) => k !== d.key) })} />
          {d.title}
        </label>
      ))}
    </>
  );

  const deedStep = (
    <>
      <div className="grid grid-cols-2 gap-3">
        <Field muted={muted} label="Date of this agreement"><input type="date" className={input} value={deed.deed_date} onChange={(e) => setDeed('deed_date', e.target.value)} /></Field>
        {paper === 'supplementary' && <Field muted={muted} label="Original agreement date"><input type="date" className={input} value={deed.original_date} onChange={(e) => setDeed('original_date', e.target.value)} /></Field>}
      </div>
      {paper === 'supplementary' && (
        <>
          <Field muted={muted} label="This supplementary deed">
            <select className={input} value={deed.form} onChange={(e) => setDeed('form', e.target.value)}>
              <option value="full">Replaces the old agreement in full</option>
              <option value="changes">Records only the changes</option>
            </select>
          </Field>
          {deedText('changes', 'What changes (one on each line)', 'e.g. Registered office shifted to …')}
          {note('Partners ticked “Joins by this deed” are written in for you.')}
        </>
      )}
      {!(paper === 'supplementary' && deed.form === 'changes') && deedText('business', 'Business of the LLP (one on each line)', 'e.g. To carry on the business of …')}
      {!(paper === 'supplementary' && deed.form === 'changes') && (
        <div className="grid grid-cols-2 gap-3">
          {deedInput('interest_rate', 'Interest to partners, % a year', { inputMode: 'decimal' })}
          {deedInput('city', 'Arbitration and courts at', { placeholder: form.place || 'e.g. Surat' })}
        </div>
      )}
      {note('Standard wording: read it and change what you need with “Edit pages”. File it in Form 3 within 30 days, on stamp paper of your State’s value.')}
    </>
  );

  const applyRead = (items) => {
    change((f) => items.reduce((acc, it) => it.apply(acc), f));
    toast.success('Filled in. Please check the details.');
  };

  // one short step at a time; `need` marks the steps that still have something to fill
  const heading = (t) => <p className={`text-[12px] font-bold border-b pb-1 ${line} ${text}`}>{t}</p>;
  const meetingDate = dateInput('meeting_date', 'Partners’ meeting date');
  // LLP: the same four steps as the company tabs (a deed has no MCA form here, so three)
  const llpSteps = llp && [
    { id: 'upload', label: '1. Upload documents', need: /^$/, body: (
      <LlpUpload reader={reader} form={form} chosen={!!companyId} onApply={applyRead} styles={{ text, muted, line, btn, primary }} />
    ) },
    { id: 'check', label: '2. Check the details', need: /^(name|LLPIN|registered|email|place|partners$|partners’|DPIN|two designated|profit|contribution|every partner)|partners' meeting/, body: (
      <>
        {heading('LLP')}{company}
        {heading('Partners')}{people}
        {paper === 'annual' && <>{heading('Meeting')}{meetingDate}</>}
      </>
    ) },
    { id: 'documents', label: '3. Documents', need: /^(date of|what the|business)/, body: paper === 'annual' ? documents : deedStep },
    paper === 'annual' && { id: 'forms', label: '4. Forms', need: /^figures/, body: <LlpForms form={form} onChange={change} styles={{ text, muted, line, input }} /> },
  ].filter(Boolean);
  const steps = llp ? llpSteps : [
    { id: 'company', label: 'Company', need: /^(name|CIN|registered|email|place)/, body: company },
    { id: 'people', label: 'Directors', need: /^(directors|DIN)/, body: people },
    !llp && { id: 'members', label: 'Shareholders', need: /^shareholders/, body: (
      <>
        {form.members.map((m, i) => (
          <div key={i} className={`grid gap-1.5 pb-2 border-b ${line}`}>
            <div className="flex gap-2">
              <input className={input} value={m.name} placeholder="Name" aria-label={`Shareholder ${i + 1}`} onChange={(e) => setRow('members', i, { name: e.target.value })} />
              {remove('members', i, 'shareholder')}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input className={input} value={m.folio} placeholder="Folio no." aria-label={`Folio ${i + 1}`} onChange={(e) => setRow('members', i, { folio: e.target.value })} />
              <input className={input} inputMode="numeric" value={m.shares} placeholder="No. of shares" aria-label={`Shares ${i + 1}`} onChange={(e) => setRow('members', i, { shares: e.target.value })} />
            </div>
          </div>
        ))}
        {add('members', { name: '', folio: '', shares: '' }, 'Add shareholder')}
        {textInput('face_value', 'Amount per share (Rs.)')}
      </>
    ) },
    !llp && { id: 'auditor', label: 'Auditor & AGM', need: /^(auditor|AGM|date the auditor)/, body: (
      <>
        {auditorInput('name', "Auditor's name", { placeholder: 'CA …' })}
        {auditorInput('mem_no', 'Membership number')}
        {auditorInput('address', "Auditor's address")}
        {auditorInput('proceedings', 'Pending professional proceedings', { placeholder: 'NIL' })}
        <div><button type="button" className={btn} onClick={saveAuditor} disabled={!form.auditor.name.trim()}>Save auditor for your firm</button></div>
        <div className="grid grid-cols-2 gap-3">
          {dateInput('request_date', 'Consent request date')}
          {dateInput('consent_date', 'Consent date')}
          {dateInput('agm_date', 'AGM date')}
          {textInput('agm_time', 'AGM time', { type: 'time' })}
          {dateInput('auditor_bm_date', 'Board appointed auditor on')}
        </div>
      </>
    ) },
    { id: 'meetings', label: 'Meetings', need: /meeting/, body: (
      <>
        {note('Board meetings held in the year. One attendance sheet is made for each.')}
        {form.meeting_dates.map((m, i) => (
          <div key={i} className="flex gap-2">
            <input type="date" className={input} value={m} aria-label={`Board meeting ${i + 1}`} onChange={(e) => setRow('meeting_dates', i, e.target.value)} />
            {remove('meeting_dates', i, 'meeting')}
          </div>
        ))}
        {add('meeting_dates', '', 'Add meeting')}
      </>
    ) },
    !llp && { id: 'figures', label: 'Figures', need: /^revenue/, body: (
      <>
        {note('From the audited accounts, in rupees. Totals and profit are worked out for you.')}
        <div className="grid grid-cols-2 gap-3">
          {FIGURE_LABELS.map(([k, label]) => (
            <Field muted={muted} key={k} label={label}><input className={input} inputMode="decimal" value={form.figures[k]} onChange={(e) => set({ figures: { ...form.figures, [k]: e.target.value } })} /></Field>
          ))}
        </div>
      </>
    ) },
    { id: 'documents', label: 'Documents', need: /^$/, body: documents },
  ].filter(Boolean);
  const at = Math.max(0, steps.findIndex((x) => x.id === step));
  const pending = (s) => missing.some((m) => s.need.test(m));

  const current = listed.find((d) => d.key === shown) || listed[0];
  const docAt = listed.indexOf(current);
  const downloadStep = llp && (steps[at].id === 'documents' || steps[at].id === 'forms');

  const actions = (list) => (
    <>
      {mayRoc(user, 'llp', 'print') && <button type="button" onClick={() => printList(list)} disabled={!list.length} className={btn}><Printer className="w-3.5 h-3.5" />Print</button>}
      <button type="button" disabled={!!busy || !list.length} onClick={() => exportAs('pdf', list)} className={btn}>
        {busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}PDF
      </button>
      <button type="button" disabled={!!busy || !list.length} onClick={() => exportAs('docx', list)} className={primary} style={{ background: NAVY }}>
        {busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Word
      </button>
    </>
  );

  const years = paper !== 'annual' ? null : (
    <select className={`${input} !h-9 !w-32`} value={form.fy_start} onChange={(e) => set({ fy_start: Number(e.target.value) })} aria-label="Financial year">
      {[0, 1, 2, 3, 4].map((k) => { const y = lastFyStart() + 1 - k; return <option key={y} value={y}>FY {y}-{String((y + 1) % 100).padStart(2, '0')}</option>; })}
    </select>
  );
  const chosen = companies.find((c) => String(c.id) === companyId);
  const choosePaper = (id) => { if (id === paper) return; setDocs([]); setShown(''); set({ paper: id }); setStep('upload'); };

  if (editing) {
    return (
      <div className="space-y-2 pb-6" data-testid={`roc-annual-${entity}`}>
        {popup}
        <div><button type="button" className={btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to details and preview</button></div>
        <WordEditor ref={editorRef} docs={listed} initialEdited={edited.current} onEditedChange={(m) => {
            const changed = Object.entries(m).some(([k, v]) => edited.current[k] !== v);
            edited.current = { ...edited.current, ...m };
            if (changed) draft.touch();
          }}
          options={options} onOptions={setOptions} actions={actions(listed)} />
      </div>
    );
  }

  return (
    <div data-testid={`roc-annual-${entity}`}>
      {popup}
      <EntityFrame isDark={isDark} heading={llp ? 'LLPs' : 'Companies'} noun={llp ? 'LLP' : 'company'} note={llp ? 'LLPs from your Clients' : undefined}
        items={mine} selectedId={companyId} onSelect={(id) => pick(id)} company={chosen} right={years} onSync={onSync} syncing={syncing}
        addButton={<NewClientButton compact llp={llp} onReload={onReload} onAdded={(c) => pick(String(c.id), c)} isDark={isDark} />}
        before={companyId ? <DraftNote draft={draft} onStartAgain={startAgain} isDark={isDark} /> : null}
        tabs={llp ? PAPERS.map(([id, label]) => ({ id, label, icon: id === 'annual' ? CalendarCheck : id === 'deed' ? FileText : FilePen })) : []} tab={paper} onTab={choosePaper}
        subtabs={steps.map((x) => ({ id: x.id, label: x.label, dot: pending(x) }))} subtab={steps[at].id} onSubtab={setStep}>
      {all && (
        <DownloadAll what={kind} groups={[{ label: folder, folder, docs: all.docs }].filter((g) => g.docs.length)} skipped={skipped} setSkipped={setSkipped}
          missing={missing} loading={false} busy={busy} onClose={() => setAll(null)} onDownload={downloadAll} isDark={isDark} />
      )}
      <div className={`grid gap-2 lg:grid-cols-[320px_minmax(0,1fr)] 2xl:grid-cols-[400px_minmax(0,1fr)] lg:min-h-[480px] ${downloadStep ? 'lg:h-[calc(100vh-312px)]' : 'lg:h-[calc(100vh-256px)]'}`}>
        {/* details, one step at a time */}
        <div className={`flex flex-col min-h-0 border ${card}`}>
          <div className="flex-1 min-h-0 overflow-y-auto p-3 grid gap-3 content-start">{steps[at].body}</div>
          <div className={`flex items-center justify-between gap-2 p-2 border-t ${line}`}>
            <button type="button" className={btn} disabled={at === 0} onClick={() => setStep(steps[at - 1].id)}><ChevronLeft className="w-3.5 h-3.5" />Back</button>
            <span className={`text-[11px] truncate ${missing.length ? 'text-amber-600' : muted}`} title={missing.join('; ')}>
              {missing.length ? `${missing.length} detail${missing.length === 1 ? '' : 's'} still needed` : 'All details filled'}
            </span>
            <button type="button" className={btn} disabled={at === steps.length - 1} onClick={() => setStep(steps[at + 1].id)}>Next<ChevronRight className="w-3.5 h-3.5" /></button>
          </div>
        </div>

        {/* the paper, beside it */}
        <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${card}`}>
          <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${line}`}>
            <button type="button" className={btn} disabled={docAt <= 0} onClick={() => setShown(listed[docAt - 1].key)} aria-label="Previous document"><ChevronLeft className="w-3.5 h-3.5" /></button>
            <select className={`${input} !h-8 flex-1 !min-w-[200px]`} value={current?.key || ''} onChange={(e) => setShown(e.target.value)} aria-label="Document shown">
              {listed.map((d, i) => <option key={d.key} value={d.key}>{i + 1} of {listed.length} · {d.title.replace(/^\d+\.\s*/, '')}</option>)}
            </select>
            <button type="button" className={btn} disabled={docAt < 0 || docAt >= listed.length - 1} onClick={() => setShown(listed[docAt + 1].key)} aria-label="Next document"><ChevronRight className="w-3.5 h-3.5" /></button>
            <button type="button" className={btn} disabled={!listed.length} onClick={() => setEditing(true)}><Pencil className="w-3.5 h-3.5" />Edit pages</button>
            {actions(current ? [current] : [])}
          </div>
          {error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{error}</div>}
          <div className="flex-1 min-h-0">
            {current ? <PagePreview html={edited.current[current.key] ?? current.html} options={options} /> : (
              <div className={`h-full flex items-center justify-center text-[13px] ${muted}`}>
                {loading ? <span className="inline-flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />Preparing the pages…</span> : 'Tick at least one document to see the pages.'}
              </div>
            )}
          </div>
        </div>
      </div>
      {downloadStep && (
        <div className={`mt-2 border p-2 ${card}`}>
          <button type="button" className={`${primary} !h-9 w-full`} style={{ background: NAVY }} disabled={!!busy || loading || !listed.length} onClick={() => setAll({ docs: listed })}>
            <FileArchive className="w-3.5 h-3.5" />{forms ? 'Download Forms' : 'Download Documents'}
          </button>
        </div>
      )}
      </EntityFrame>
    </div>
  );
}
