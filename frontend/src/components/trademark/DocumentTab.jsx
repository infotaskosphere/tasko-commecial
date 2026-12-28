// Trademark Sphere → Trademark Document. A few details in, the firm's own Affidavit (one per class) and General Power of
// Attorney out — shown on pages that can be edited like Word, then downloaded as Word or PDF. Nothing is highlighted.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Loader2, Pencil, Plus, Printer, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import { useAuth } from '@/contexts/AuthContext';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import UploadCard from './UploadCard';
import WordEditor, { DEFAULT_FONT } from './wordEditor/WordEditor';
import { firstFamily } from './wordEditor/fonts';

const BASE = '/trademark-sphere/documents';
const NAVY = '#0D3B66';
const BLANK = '__________';
// fonts a PDF can carry as they are (everything else is drawn in the nearest standard font)
const PDF_FONTS = ['times new roman', 'times', 'arial', 'helvetica', 'courier new', 'courier', 'liberation serif', 'liberation sans', 'liberation mono'];

const EMPTY_FORM = {
  applicant_type: 'company', applicant_name: '', registered_office: '', signatory_name: '', designation: '', signatory_address: '',
  mark: '', business: '', classes: [{ class: '', use: 'used', since: '' }], affidavit_date: '', place: '', poa_date: '', agent_code: '',
  include_affidavits: true, include_poa: true,
};
const EMPTY_OPTIONS = { paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 };

// The draft lives here, outside the component, so moving to another section and back loses nothing.
const DRAFT = { form: null, options: null, edited: {}, docs: [], missing: [], config: null, client: null };

const remember = (k, v) => { try { window.localStorage.setItem(`tmdoc.${k}`, v); } catch { /* storage can be blocked */ } };
const recall = (k) => { try { return window.localStorage.getItem(`tmdoc.${k}`) || ''; } catch { return ''; } };
const errMsg = (e, fallback) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : fallback);

async function blobError(e, fallback) {
  const d = e?.response?.data;
  if (d instanceof Blob) {
    try { const j = JSON.parse(await d.text()); if (typeof j.detail === 'string') return j.detail; } catch { /* not JSON */ }
    return fallback;
  }
  return errMsg(e, fallback);
}

function fontsInPages(pages, baseFont) {
  const names = new Set([baseFont]);
  try {
    const parser = new DOMParser();
    pages.forEach((p) => {
      const doc = parser.parseFromString(p.html, 'text/html');
      doc.querySelectorAll('[style*="font-family"], font[face]').forEach((el) => {
        const f = el.tagName === 'FONT' ? el.getAttribute('face') : firstFamily(el.style.fontFamily);
        if (f) names.add(f.split(',')[0].replace(/["']/g, '').trim());
      });
    });
  } catch { /* the note is only a courtesy */ }
  return [...names].filter((n) => n && !PDF_FONTS.includes(n.toLowerCase()));
}

const plain = (html) => String(html || '').replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ');

// client types on the Clients page: proprietor, pvt_ltd, public_ltd, section_8, llp, partnership, huf, trust, other
function guessType(clientType) {
  const t = String(clientType || '').toLowerCase();
  if (/llp/.test(t)) return 'llp';
  if (/partner|firm/.test(t)) return 'firm';
  if (/propri|individual|person/.test(t)) return 'proprietor';          // an individual and a proprietor are one choice
  if (/compan|pvt|private|limited|ltd|public|section/.test(t)) return 'company';
  return '';                                              // HUF, trust, other: the person chooses
}

function joinAddress(c) {
  const main = String(c.address || '').trim();
  const [base, ...rest] = main
    ? [main, c.city, c.state, c.pincode]
    : [String(c.gst_address || '').trim(), c.gst_city, c.gst_state, c.gst_pin];
  const extra = rest.map((x) => String(x || '').trim()).filter((x) => x && !base.toLowerCase().includes(x.toLowerCase()));
  return [base, ...extra].filter(Boolean).join(', ');
}

/* ── small form pieces ─────────────────────────────────────────────────────── */

function useLook() {
  const dark = useDark();
  return {
    dark,
    card: dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200',
    text: dark ? 'text-slate-100' : 'text-slate-800',
    muted: dark ? 'text-slate-400' : 'text-slate-500',
    input: `w-full h-9 px-2.5 text-[13px] border outline-none focus:border-[#1F6FB2] ${dark ? 'bg-slate-950 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`,
    area: `w-full px-2.5 py-1.5 text-[13px] border outline-none focus:border-[#1F6FB2] resize-y ${dark ? 'bg-slate-950 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`,
    btn: `inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-9 px-3 text-[12.5px] font-semibold border transition-colors disabled:opacity-50 ${dark ? 'border-slate-600 text-slate-200 hover:bg-slate-800' : 'border-slate-300 text-slate-700 hover:bg-slate-50'}`,
    primary: 'inline-flex items-center justify-center gap-1.5 shrink-0 whitespace-nowrap h-9 px-3 text-[12.5px] font-semibold text-white disabled:opacity-50',
  };
}

const Field = ({ label, hint, children, className = '', look }) => (
  <label className={`block min-w-0 ${className}`}>
    <span className={`block text-[11.5px] font-semibold mb-1 ${look.dark ? 'text-slate-300' : 'text-slate-600'}`}>{label}</span>
    {children}
    {hint ? <span className={`block text-[11px] mt-0.5 ${look.muted}`}>{hint}</span> : null}
  </label>
);

function Section({ title, note, children, look }) {
  return (
    <section className={`border ${look.card}`}>
      {/* a plain div, not <header>: the app's top-bar CSS pins "header + div" to 40px */}
      <div className={`px-3 py-2 border-b ${look.dark ? 'border-slate-700' : 'border-slate-200'}`}>
        <h3 className={`text-[13px] font-bold ${look.text}`}>{title}</h3>
        {note ? <p className={`text-[11.5px] ${look.muted}`}>{note}</p> : null}
      </div>
      <div className="p-3 grid gap-3">{children}</div>
    </section>
  );
}

/** Pick one of the firm's clients: fills the applicant's name and address. */
function ClientPicker({ look, onPick, placeholder = 'Pick one of your clients to fill the name and address (optional)' }) {
  const [q, setQ] = useState('');
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);
  const seq = useRef(0);

  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, []);
  useEffect(() => {
    if (!open) return undefined;
    const n = ++seq.current;
    const id = setTimeout(async () => {
      try { const { data } = await api.get('/clients/search', { params: { q: q.trim(), limit: 8 }, _silent: true }); if (n === seq.current) setRows(Array.isArray(data) ? data : []); }
      catch { if (n === seq.current) setRows(null); }
    }, 250);
    return () => clearTimeout(id);
  }, [q, open]);

  const choose = async (c) => {
    setOpen(false); setQ(''); setBusy(true);
    let full = c;
    try { const { data } = await api.get(`/clients/${c.id}`, { _silent: true }); full = { ...c, ...data }; } catch { /* the name alone still helps */ }
    setBusy(false);
    onPick(full);
  };

  return (
    <div ref={ref} className="relative">
      <div className="relative">
        <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
        <input value={q} onFocus={() => setOpen(true)} onChange={(e) => { setQ(e.target.value); setOpen(true); }} placeholder={placeholder}
          aria-label="Search your clients" className={`${look.input} pl-8`} />
        {busy && <Loader2 className="w-3.5 h-3.5 absolute right-2.5 top-1/2 -translate-y-1/2 animate-spin text-slate-400" />}
      </div>
      {open && (
        <div className={`absolute z-30 left-0 right-0 top-full mt-0.5 max-h-60 overflow-auto border shadow-lg ${look.card}`}>
          {rows === null && <div className={`px-3 py-2 text-[12px] ${look.muted}`}>The client list is not available for your login. Type the details below instead.</div>}
          {rows?.length === 0 && <div className={`px-3 py-2 text-[12px] ${look.muted}`}>No client found.</div>}
          {rows?.map((c) => (
            <button key={c.id} type="button" onClick={() => choose(c)} className={`block w-full text-left px-3 py-2 text-[13px] hover:bg-slate-100 dark:hover:bg-slate-800 ${look.text}`}>
              <span className="font-semibold">{c.company_name}</span>
              <span className={`ml-2 text-[11.5px] ${look.muted}`}>{[c.client_type, c.phone].filter(Boolean).join(' · ')}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/* ── the tab ───────────────────────────────────────────────────────────────── */

export default function DocumentTab() {
  const look = useLook();
  // What this person may do here, from the "Trademark Document" row of the Permission Matrix (an admin may do everything;
  // a person with no custom row may too). The server checks the same actions, so these only hide buttons that would be refused.
  const { user } = useAuth();
  const rowActions = user?.permissions?.governance_matrix?.['compliance.can_view_trademark_document'];
  const may = (action) => String(user?.role || '').toLowerCase() === 'admin' || !Array.isArray(rowActions) || rowActions.includes(action);
  const canExport = may('export'); const canPrint = may('print'); const canEditAgent = may('edit');
  const editorRef = useRef(null);
  const [form, setForm] = useState(() => DRAFT.form || { ...EMPTY_FORM, place: recall('place'), agent_code: recall('agent') });
  const [options, setOptions] = useState(() => DRAFT.options || EMPTY_OPTIONS);
  const [config, setConfig] = useState(DRAFT.config);
  const [docs, setDocs] = useState(DRAFT.docs);
  const [missing, setMissing] = useState(DRAFT.missing);
  const [loading, setLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [busy, setBusy] = useState('');
  const [editAgent, setEditAgent] = useState(false);
  const [agentDraft, setAgentDraft] = useState({ name: '', residence: '', office: '' });
  const [otherCode, setOtherCode] = useState(false);
  const [client, setClient] = useState(DRAFT.client);      // the client picked from the list, for its folder
  const seq = useRef(0);

  useEffect(() => { DRAFT.form = form; }, [form]);
  useEffect(() => { DRAFT.options = options; }, [options]);
  useEffect(() => { DRAFT.docs = docs; DRAFT.missing = missing; }, [docs, missing]);

  const loadConfig = useCallback(async () => {
    try {
      const { data } = await api.get(`${BASE}/config`, { _silent: true });
      DRAFT.config = data;
      setConfig(data);
      return data;
    } catch (e) {
      toast.error(errMsg(e, 'Could not load the Trademark Document settings.'));
      return null;
    }
  }, []);

  // first visit: today's dates, and the firm's only agent code if there is just one
  useEffect(() => {
    let live = true;
    loadConfig().then((c) => {
      if (!live || !c) return;
      setForm((f) => {
        const next = { ...f };
        if (!next.affidavit_date) next.affidavit_date = c.today;
        if (!next.poa_date) next.poa_date = c.today;
        if (!next.agent_code && c.agents.length === 1) next.agent_code = c.agents[0].code;
        return next;
      });
    });
    return () => { live = false; };
  }, [loadConfig]);

  // live preview: the server builds the firm's wording from the details
  useEffect(() => {
    const n = ++seq.current;
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const { data } = await api.post(`${BASE}/preview`, form, { _silent: true });
        if (n !== seq.current) return;
        setDocs(data.documents || []); setMissing(data.missing || []); setPreviewError('');
      } catch (e) {
        if (n === seq.current) setPreviewError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 350);
    return () => clearTimeout(id);
  }, [form]);

  const set = useCallback((patch) => setForm((f) => ({ ...f, ...patch })), []);
  const rememberClient = (c) => { DRAFT.client = { id: c.id, name: c.company_name || '' }; setClient(DRAFT.client); };
  const setClass = (i, patch) => setForm((f) => ({ ...f, classes: f.classes.map((c, k) => (k === i ? { ...c, ...patch } : c)) }));
  const addClass = () => setForm((f) => ({ ...f, classes: [...f.classes, { class: '', use: f.classes.at(-1)?.use || 'used', since: f.classes.at(-1)?.since || '' }] }));
  const removeClass = (i) => setForm((f) => ({ ...f, classes: f.classes.length > 1 ? f.classes.filter((_, k) => k !== i) : f.classes }));

  const type = form.applicant_type === 'individual' ? 'proprietor' : form.applicant_type;      // older drafts said "individual"
  const types = config?.applicant_types || [];
  const typeInfo = types.find((x) => x.id === type);
  const isProprietor = type === 'proprietor';
  const plain = isProprietor && !form.applicant_name.trim();              // an individual with no trade name
  const wording = {
    company: ['Company name', 'Registered office'], llp: ['LLP name', 'Registered office'],
    firm: ['Firm name', 'Principal place of business'], proprietor: ['Trade name of the business (optional)', 'Principal place of business'],
  }[type] || ['Name', 'Address'];

  const pickClient = (c) => {
    rememberClient(c);
    const guess = guessType(c.client_type);
    const patch = { applicant_name: c.company_name || '' };
    const addr = joinAddress(c);
    if (addr) patch.registered_office = addr;
    if (guess) patch.applicant_type = guess;
    if ((guess === 'proprietor' || guess === 'individual') && c.proprietor_name && !form.signatory_name) patch.signatory_name = c.proprietor_name;
    set(patch);
    toast.success(`Filled from ${c.company_name}. Please check the details.`);
  };

  // agent block
  const agents = config?.agents || [];
  const agent = agents.find((a) => a.code === form.agent_code);
  const showAgentForm = form.include_poa && form.agent_code && (editAgent || (agent && !agent.complete) || (!agent && form.agent_code));
  useEffect(() => { setAgentDraft({ name: agent?.name || '', residence: agent?.residence || '', office: agent?.office || '' }); }, [agent?.code, agent?.name, agent?.residence, agent?.office]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveAgent = async () => {
    try {
      await api.put(`${BASE}/agents/${encodeURIComponent(form.agent_code.trim())}`, agentDraft, { _silent: true });
      remember('agent', form.agent_code.trim());
      await loadConfig();
      setEditAgent(false); setOtherCode(false);
      setForm((f) => ({ ...f }));                       // refresh the preview with the saved details
      toast.success('Agent details saved. They will be filled in next time.');
    } catch (e) { toast.error(errMsg(e, 'Could not save the agent details.')); }
  };

  // the names, for Activity Tracker → Documents
  const titled = (pages) => pages.map((p) => ({ ...p, title: docs.find((d) => d.key === p.key)?.title || p.key }));

  // download
  const exportAs = async (format) => {
    const pages = editorRef.current?.getPages() || [];
    if (!pages.length) { toast.error('Fill in the details first, then download.'); return; }
    // A missing detail leaves a blank (__________, or __ for a class number). Blocked only while the server still lists
    // something missing and a blank is still on a page, so blanks filled in by hand, or underscores typed on purpose, do not stop a download.
    if (missing.length && pages.some((p) => /_{2,}/.test(plain(p.html)))) {
      toast.error(`Still needed: ${missing.join('; ')}.`);
      return;
    }
    setBusy(format);
    try {
      const { data, headers } = await api.post(`${BASE}/download`, { pages: titled(pages), options, mark: form.mark }, { params: { format }, responseType: 'blob', timeout: 120000, _silent: true });
      const mark = String(form.mark || '').replace(/[^A-Za-z0-9 ._-]+/g, '').trim() || 'Documents';
      downloadBlob(data, filenameFromDisposition(headers?.['content-disposition'], `TM Documents - ${mark}.${format}`));
      toast.success(format === 'pdf' ? 'PDF downloaded.' : 'Word file downloaded.');
      if (format === 'pdf') {
        const swapped = fontsInPages(pages, options.base_font);
        if (swapped.length) toast.info(`The PDF uses standard fonts in place of ${swapped.slice(0, 4).join(', ')}${swapped.length > 4 ? '…' : ''}. For the exact fonts, download Word or use Print → Save as PDF.`, { duration: 9000 });
      }
    } catch (e) { toast.error(await blobError(e, 'The file could not be made. Please try again.')); }
    setBusy('');
  };
  const printNow = () => {
    const pages = editorRef.current?.getPages() || [];
    if (!pages.length) { toast.error('Fill in the details first.'); return; }
    api.post('/document-log/printed', { module: 'Trademark Sphere', company: form.mark || '', documents: titled(pages).map((p) => p.title) }, { _silent: true }).catch(() => {});
    editorRef.current.print(`TM Documents - ${String(form.mark || '').replace(/[^A-Za-z0-9 ._-]+/g, '').trim() || 'Documents'}`);
  };

  const actions = (
    <>
      {canPrint && <button type="button" onClick={printNow} className={look.btn} style={{ height: 32 }}><Printer className="w-3.5 h-3.5" />Print</button>}
      {canExport && <button type="button" disabled={!!busy || !docs.length} onClick={() => exportAs('pdf')} className={look.btn} style={{ height: 32 }}>
        {busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Download PDF
      </button>}
      {canExport && <button type="button" disabled={!!busy || !docs.length} onClick={() => exportAs('docx')} className={look.primary} style={{ background: NAVY, height: 32 }}>
        {busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Download Word
      </button>}
    </>
  );

  return (
    <div className="space-y-3" data-testid="tm-document-tab">
      <div className={`border px-3 py-2 text-[12.5px] ${look.card} ${look.muted}`}>
        Fill in the details. The Affidavit (one for each class) and the Power of Attorney appear below in the firm's wording. You can still change anything on the pages like in Word, then download Word or PDF.
      </div>

      <UploadCard look={look} form={form} onFill={set} client={client} onClient={rememberClient} ClientSearch={ClientPicker} />

      <div className="grid gap-3 lg:grid-cols-2">
        <Section look={look} title="1 · Applicant" note="The owner of the trademark.">
          <div role="group" aria-label="Applicant type" className="onx-tabs onx-tabs-compact">
            {(types.length ? types : [{ id: 'company', label: 'Company' }, { id: 'llp', label: 'LLP' }, { id: 'firm', label: 'Partnership firm' }, { id: 'proprietor', label: 'Individual / Proprietor' }]).map((x) => (
              <button key={x.id} type="button" aria-pressed={type === x.id} onClick={() => set({ applicant_type: x.id })}>{x.label}</button>
            ))}
          </div>
          <ClientPicker look={look} onPick={pickClient} />
          <Field look={look} label={wording[0]} hint={isProprietor ? 'Leave empty if the applicant is an individual with no trade name.' : undefined}>
            <input className={look.input} value={form.applicant_name} onChange={(e) => set({ applicant_name: e.target.value })} />
          </Field>
          {!plain && (
            <Field look={look} label={wording[1]}><textarea rows={2} className={look.area} value={form.registered_office} onChange={(e) => set({ registered_office: e.target.value })} /></Field>
          )}
        </Section>

        <Section look={look} title="2 · Person who signs" note={isProprietor ? 'The individual or proprietor, who signs the affidavit and the power of attorney.' : 'The director / partner who signs the affidavit and the power of attorney.'}>
          <div className="grid sm:grid-cols-2 gap-3">
            <Field look={look} label={isProprietor ? 'Full name of the individual / proprietor' : 'Name of the person signing'}><input className={look.input} value={form.signatory_name} onChange={(e) => set({ signatory_name: e.target.value })} /></Field>
            {!isProprietor && (
              <Field look={look} label="Designation" hint={typeInfo?.designation ? `Leave empty for ${typeInfo.designation}.` : undefined}>
                <input className={look.input} list="tm-designations" value={form.designation} onChange={(e) => set({ designation: e.target.value })} placeholder={typeInfo?.designation || ''} />
                <datalist id="tm-designations">{(config?.designations || []).map((d) => <option key={d} value={d} />)}</datalist>
              </Field>
            )}
          </div>
          <Field look={look} label="Residential address of the person signing"><textarea rows={2} className={look.area} value={form.signatory_address} onChange={(e) => set({ signatory_address: e.target.value })} /></Field>
        </Section>

        <Section look={look} title="3 · Trademark and classes" note="One affidavit is made for each class.">
          <div className="grid sm:grid-cols-2 gap-3">
            <Field look={look} label="Trademark"><input className={look.input} value={form.mark} onChange={(e) => set({ mark: e.target.value })} /></Field>
            <Field look={look} label="Nature of business (optional)" hint="Used in “for the said …”. Empty gives “BUSINESS”."><input className={look.input} value={form.business} onChange={(e) => set({ business: e.target.value })} /></Field>
          </div>
          <div className="grid gap-2">
            {form.classes.map((c, i) => (
              <div key={i} className="grid grid-cols-[72px_minmax(0,1fr)_auto] sm:grid-cols-[72px_190px_minmax(0,1fr)_auto] gap-2 items-end">
                <Field look={look} label={i === 0 ? 'Class' : <span className="sr-only">Class</span>}>
                  <input className={look.input} inputMode="numeric" maxLength={2} value={c.class} placeholder="1–45" aria-label={`Class number ${i + 1}`}
                    onChange={(e) => setClass(i, { class: e.target.value.replace(/\D/g, '') })} />
                </Field>
                <Field look={look} label={i === 0 ? 'Use of the mark' : <span className="sr-only">Use of the mark</span>}>
                  <select className={look.input} value={c.use} aria-label={`Use of the mark, class ${c.class || i + 1}`} onChange={(e) => setClass(i, { use: e.target.value })}>
                    <option value="used">Used since a date</option>
                    <option value="proposed">Proposed to be used</option>
                  </select>
                </Field>
                {c.use === 'used'
                  ? (
                    <Field look={look} className="col-span-2 sm:col-span-1 order-last sm:order-none" label={i === 0 ? 'Date of first use' : <span className="sr-only">Date of first use</span>}>
                      <input type="date" className={look.input} value={c.since} aria-label={`Date of first use, class ${c.class || i + 1}`} onChange={(e) => setClass(i, { since: e.target.value })} />
                    </Field>
                  )
                  : <div className="hidden sm:block" />}
                <button type="button" onClick={() => removeClass(i)} disabled={form.classes.length < 2} aria-label={`Remove class row ${i + 1}`} title="Remove this class"
                  className={`${look.btn} !px-2`}><Trash2 className="w-3.5 h-3.5" /></button>
              </div>
            ))}
            <div><button type="button" onClick={addClass} className={look.btn}><Plus className="w-3.5 h-3.5" />Add another class</button></div>
          </div>
        </Section>

        <Section look={look} title="4 · Dates, place and agent">
          <div className="grid sm:grid-cols-3 gap-3">
            <Field look={look} label="Affidavit date"><input type="date" className={look.input} value={form.affidavit_date} onChange={(e) => set({ affidavit_date: e.target.value })} /></Field>
            <Field look={look} label="Place"><input className={look.input} value={form.place} onChange={(e) => { set({ place: e.target.value }); remember('place', e.target.value); }} placeholder="e.g. Surat" /></Field>
            <Field look={look} label="Power of Attorney date"><input type="date" className={look.input} value={form.poa_date} onChange={(e) => set({ poa_date: e.target.value })} /></Field>
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            <label className={`inline-flex items-center gap-2 text-[12.5px] ${look.text}`}><input type="checkbox" checked={form.include_affidavits} onChange={(e) => set({ include_affidavits: e.target.checked })} />Affidavit (one per class)</label>
            <label className={`inline-flex items-center gap-2 text-[12.5px] ${look.text}`}><input type="checkbox" checked={form.include_poa} onChange={(e) => set({ include_poa: e.target.checked })} />Power of Attorney</label>
          </div>
          {form.include_poa && (
            <div className="grid gap-2">
              <Field look={look} label="Trademark agent (for the Power of Attorney)">
                <div className="flex gap-2">
                  <select className={look.input} value={otherCode || (form.agent_code && !agent) ? '__new' : form.agent_code}
                    onChange={(e) => { if (e.target.value === '__new') { setOtherCode(true); set({ agent_code: '' }); } else { setOtherCode(false); setEditAgent(false); set({ agent_code: e.target.value }); remember('agent', e.target.value); } }}>
                    <option value="">Choose the agent code…</option>
                    {agents.map((a) => <option key={a.code} value={a.code}>{a.code}{a.name ? ` — ${a.name}` : ''}</option>)}
                    <option value="__new">Another agent code…</option>
                  </select>
                  {agent?.complete && !editAgent && canEditAgent && <button type="button" className={look.btn} onClick={() => setEditAgent(true)}><Pencil className="w-3.5 h-3.5" />Edit</button>}
                </div>
              </Field>
              {(otherCode || (form.agent_code && !agent)) && (
                <Field look={look} label="Agent code"><input className={look.input} value={form.agent_code} onChange={(e) => set({ agent_code: e.target.value.trim() })} placeholder="As on the Trade Marks Registry" /></Field>
              )}
              {showAgentForm && form.agent_code.trim() && (
                <div className={`grid gap-2 p-2.5 border ${look.dark ? 'border-slate-700' : 'border-slate-200 bg-slate-50'}`}>
                  <p className={`text-[11.5px] ${look.muted}`}>{agent?.complete ? 'Agent details (printed on the Power of Attorney).' : 'These details are printed on the Power of Attorney. Enter them once; they are saved for next time.'}</p>
                  <Field look={look} label="Agent's name"><input className={look.input} value={agentDraft.name} onChange={(e) => setAgentDraft({ ...agentDraft, name: e.target.value })} placeholder="e.g. Mr. Manthan Desai" /></Field>
                  <Field look={look} label="Residence address"><textarea rows={2} className={look.area} value={agentDraft.residence} onChange={(e) => setAgentDraft({ ...agentDraft, residence: e.target.value })} /></Field>
                  <Field look={look} label="Office address"><textarea rows={2} className={look.area} value={agentDraft.office} onChange={(e) => setAgentDraft({ ...agentDraft, office: e.target.value })} /></Field>
                  <div className="flex gap-2">
                    <button type="button" className={look.primary} style={{ background: NAVY }} onClick={saveAgent} disabled={!agentDraft.name.trim()}>Save agent details</button>
                    {editAgent && <button type="button" className={look.btn} onClick={() => setEditAgent(false)}>Cancel</button>}
                  </div>
                </div>
              )}
            </div>
          )}
        </Section>
      </div>

      {missing.length > 0 && (
        <div role="status" className="border border-amber-300 bg-amber-50 text-amber-900 px-3 py-2 text-[12.5px]" data-testid="tm-doc-missing">
          <strong>Still needed:</strong> {missing.join('; ')}. Until then the pages show a blank line (<span className="font-bold">{BLANK}</span>) where it goes.
        </div>
      )}
      {previewError && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12.5px]">{previewError}</div>}

      {docs.length > 0 ? (
        <WordEditor ref={editorRef} docs={docs} initialEdited={DRAFT.edited} onEditedChange={(m) => { DRAFT.edited = m; }}
          options={options} onOptions={setOptions} actions={actions} />
      ) : (
        <div className={`border px-4 py-10 text-center text-[13px] ${look.card} ${look.muted}`}>
          {loading ? <span className="inline-flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />Preparing the pages…</span>
            : form.include_affidavits || form.include_poa ? 'The pages appear here as soon as the preview is ready.' : 'Tick Affidavit and/or Power of Attorney above to see the pages.'}
        </div>
      )}
    </div>
  );
}
