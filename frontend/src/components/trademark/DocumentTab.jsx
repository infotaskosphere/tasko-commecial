// Trademark Sphere → Trademark Document, laid out like ROC Sphere's annual compliance: the applicants (the firm's clients)
// on the left; then the chosen one's header, figures and three steps — upload documents, check the details, documents.
// The Affidavit (one per class) and General Power of Attorney are in the firm's own wording, shown on pages that can be
// edited like Word, then downloaded as Word or PDF. Nothing is highlighted.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, CheckCircle2, ClipboardCheck, Download, FileText, Loader2, Pencil, Plus, Printer, Trash2, Upload, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import { useAuth } from '@/contexts/AuthContext';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import AddClient from '@/components/lexdraft/AddClient';
import EntityFrame from '@/components/roc/EntityFrame';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import UploadStep, { ReadNotes, hasPapers, oldestPaper, sourceOf, useReading } from './UploadCard';
import { TYPE_LABELS, guessType, joinAddress } from './applicants';
import { EMPTY_FORM, newDraft, update, useStore, write } from './drafts';
import WordEditor, { DEFAULT_FONT } from './wordEditor/WordEditor';
import { firstFamily } from './wordEditor/fonts';

const BASE = '/trademark-sphere/documents';
const BLANK = '__________';
// fonts a PDF can carry as they are (everything else is drawn in the nearest standard font)
const PDF_FONTS = ['times new roman', 'times', 'arial', 'helvetica', 'courier new', 'courier', 'liberation serif', 'liberation sans', 'liberation mono'];

const EMPTY_OPTIONS = { paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 };
// beside the client list the pages have less room: the toolbar goes onto a second row instead of squeezing its groups
const RIBBON_CSS = '.tm-doc .tmw-ribbon{flex-wrap:wrap;row-gap:6px;overflow-x:visible}.tm-doc .tmw-styles{flex:1 1 220px!important}';
const AREA = { height: 52, minHeight: 52 };      // two lines: the app's own text box is much taller than these need
const STEPS = [{ id: 1, label: '1. Upload documents', icon: Upload }, { id: 2, label: '2. Check the details', icon: ClipboardCheck }, { id: 3, label: '3. Documents', icon: FileText }];
const TYPES = [['company', 'Company'], ['llp', 'LLP'], ['firm', 'Partnership firm'], ['proprietor', 'Individual / Proprietor']];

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

/** What a draft holds that Close would clear. */
const asTyped = (d) => JSON.stringify([d.form, d.edited]);

/** What the client's own record says about an applicant. */
function fromClient(c) {
  if (!c) return {};
  const guess = guessType(c.client_type);
  const patch = { applicant_name: c.company_name || '' };
  const addr = joinAddress(c);
  if (addr) patch.registered_office = addr;
  if (guess) patch.applicant_type = guess;
  if (guess === 'proprietor' && c.proprietor_name) patch.signatory_name = c.proprietor_name;
  return patch;
}

// a draft nobody has put anything of their own into, so it may be replaced
const untouched = (d) => !d || (!hasPapers(d) && !d.form.mark && !d.form.signatory_address && !d.form.classes.some((c) => c.class) && !Object.keys(d.edited).length);
const sameName = (a, b) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();
// "Sample Traders Pvt. Ltd." and "SAMPLE TRADERS PRIVATE LIMITED" are one name
const bare = (v) => String(v || '').toLowerCase().replace(/\b(private|pvt|limited|ltd|llp|m\/s)\b|[^a-z0-9]+/g, '');
const alike = (a, b) => !bare(a) || !bare(b) || bare(a).includes(bare(b)) || bare(b).includes(bare(a));

const Field = ({ label, hint, from, children, className = '', s }) => (
  <label className={`block min-w-0 ${className}`}>
    <span className={`block text-[11.5px] font-semibold mb-1 ${s.muted}`}>{label}{from ? <span className="font-normal text-emerald-700"> · from {from}</span> : null}</span>
    {children}
    {hint ? <span className={`block text-[11px] mt-0.5 ${s.muted}`}>{hint}</span> : null}
  </label>
);

const Box = ({ title, children, s }) => (
  <section className={`border ${s.card}`}>
    {/* a plain div, not <header>: the app's top-bar CSS pins "header + div" to 40px */}
    <div className={`px-3 py-1.5 border-b ${s.line} ${s.soft}`}><h3 className={`text-[12px] font-bold ${s.text}`}>{title}</h3></div>
    <div className="p-3 grid gap-3">{children}</div>
  </section>
);

/* ── the tab ───────────────────────────────────────────────────────────────── */

export default function DocumentTab({ applicants }) {
  const isDark = useDark();
  const s = styles(isDark);
  const look = { ...s, dark: isDark, area: `${s.input} !h-auto py-1.5 resize-y` };
  // What this person may do here, from the "Trademark Document" row of the Permission Matrix (an admin may do everything;
  // a person with no custom row may too). The server checks the same actions, so these only hide buttons that would be refused.
  const { user } = useAuth();
  const rowActions = user?.permissions?.governance_matrix?.['compliance.can_view_trademark_document'];
  const may = (action) => String(user?.role || '').toLowerCase() === 'admin' || !Array.isArray(rowActions) || rowActions.includes(action);
  const canExport = may('export'); const canPrint = may('print'); const canEditAgent = may('edit');

  const { clients, loading: loadingClients, reload, add } = applicants;
  const startForm = useCallback((store, extra = {}) => {
    const c = store?.config;
    return {
      ...EMPTY_FORM, classes: [{ class: '', use: 'used', since: '' }], place: recall('place'),
      agent_code: recall('agent') || (c?.agents.length === 1 ? c.agents[0].code : ''),
      affidavit_date: c?.today || '', poa_date: c?.today || '', ...extra,
    };
  }, []);
  const { store, draft, key, setOptions } = useStore(user?.id || '', () => startForm(null));
  const { uid, rev, form, step, docs, missing, previewError } = draft;
  const options = store.options || EMPTY_OPTIONS;
  const config = store.config;

  const editorRef = useRef(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState('');
  const [editAgent, setEditAgent] = useState(false);
  const [agentDraft, setAgentDraft] = useState({ name: '', residence: '', office: '' });
  const [otherCode, setOtherCode] = useState(false);
  const [switching, setSwitching] = useState(null);       // the client picked while this one's documents are here
  const [closing, setClosing] = useState(false);          // asking before closing papers that were never saved
  const readDocuments = useReading(draft);

  const loadConfig = useCallback(async () => {
    try {
      const { data } = await api.get(`${BASE}/config`, { _silent: true });
      // today's dates, and the firm's only agent code if there is just one, go into the blanks
      write((st) => {
        st.config = data;
        Object.entries(st.drafts).forEach(([k, d]) => {
          const next = { ...d.form };
          if (!next.affidavit_date) next.affidavit_date = data.today;
          if (!next.poa_date) next.poa_date = data.today;
          if (!next.agent_code && data.agents.length === 1) next.agent_code = data.agents[0].code;
          st.drafts[k] = { ...d, form: next };
        });
      });
    } catch (e) { toast.error(errMsg(e, 'Could not load the Trademark Document settings.')); }
  }, []);
  useEffect(() => { loadConfig(); }, [loadConfig]);

  // live preview: the server builds the firm's wording from the details
  useEffect(() => {
    let live = true;
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const { data } = await api.post(`${BASE}/preview`, form, { _silent: true });
        if (live) update(uid, { docs: data.documents || [], missing: data.missing || [], previewError: '' });
      } catch (e) {
        if (live) update(uid, { previewError: errMsg(e, 'The preview could not be made just now. Check your connection and try again.') });
      } finally { if (live) setLoading(false); }
    }, 350);
    return () => { live = false; clearTimeout(id); };
  }, [uid, form]);

  const set = useCallback((patch) => update(uid, (d) => ({ form: { ...d.form, ...patch } })), [uid]);
  const setStep = (n) => update(uid, { step: n });
  const setClasses = (change) => update(uid, (d) => ({ form: { ...d.form, classes: change(d.form.classes) } }));
  const setClass = (i, patch) => setClasses((all) => all.map((c, k) => (k === i ? { ...c, ...patch } : c)));
  const addClass = () => setClasses((all) => [...all, { class: '', use: all.at(-1)?.use || 'used', since: all.at(-1)?.since || '' }]);
  const removeClass = (i) => setClasses((all) => (all.length > 1 ? all.filter((_, k) => k !== i) : all));

  /* ── whose papers these are ── */
  const people = useMemo(() => clients.map((c) => ({ id: String(c.id), company_name: c.company_name || '', category: guessType(c.client_type) || 'other', cin: c.cin || c.llpin || '', client: c }))
    .sort((a, b) => a.company_name.localeCompare(b.company_name)), [clients]);
  const person = people.find((c) => c.id === key);
  const types = people.some((p) => p.category === 'other') ? [...TYPES, ['other', 'Other']] : TYPES;

  const settle = () => { setSwitching(null); setClosing(false); setOtherCode(false); setEditAgent(false); };
  /** Show this client's own draft (or a new one), leaving the one on screen as it is. */
  const open = (id, record) => {
    write((st) => {
      if (!st.drafts[id]) st.drafts[id] = newDraft(startForm(st, fromClient(record)));
      st.current = id;
    });
    settle();
  };
  /** Keep the documents and what was typed; only whose they are changes. */
  const move = (id, record) => {
    const dropped = draft.picked.length;
    write((st) => {
      const d = st.drafts[key];
      const next = fromClient(record);
      const old = fromClient(person?.client);
      const form_ = { ...d.form };
      const fromPapers = (k) => !!sourceOf(d, k);
      // what came from the other client's record goes with that client
      ['registered_office', 'signatory_name'].forEach((k) => { if (old[k] && form_[k] === old[k] && !fromPapers(k)) form_[k] = ''; });
      Object.entries(next).forEach(([k, v]) => { if (!fromPapers(k)) form_[k] = v; });
      const before = Object.fromEntries(Object.entries(d.before).map(([k, v]) => [k, { put: v.put, was: next[k] ?? (v.was === old[k] ? '' : v.was) }]));
      // files picked from one client's folder do not carry over to another client
      st.drafts[id] = { ...d, rev: d.rev + 1, form: form_, before, picked: [], edited: {}, docs: [] };
      delete st.drafts[key];
      st.current = id;
    });
    if (dropped) toast.info('The files picked from the other client’s folder were left out.');
    settle();
  };
  const chooseClient = (record) => {
    const id = String(record.id);
    if (id === key) { setSwitching(null); return; }
    if (!untouched(store.drafts[id])) { open(id, record); return; }          // this client has work of its own: nothing is replaced
    // picked after starting without a client: it is the same applicant unless another name was typed
    if (!key && (!form.applicant_name.trim() || sameName(form.applicant_name, record.company_name))) { move(id, record); return; }
    if (hasPapers(draft)) { setSwitching(record); return; }
    open(id, record);
  };
  const choose = (id) => { const c = people.find((p) => p.id === id); if (c) chooseClient(c.client); };
  const newApplicant = () => open('');
  /** The documents are done: put this applicant's working copy away and start at the first step again. */
  const close = () => {
    const name = person?.company_name || form.applicant_name.trim();
    write((st) => {
      delete st.drafts[key];
      // a blank one made here, so it has today's dates and the agent; unfinished work for a new applicant stays
      if (untouched(st.drafts[''])) st.drafts[''] = newDraft(startForm(st));
      st.current = '';
    });
    settle();
    toast.success(name ? `Closed ${name}.` : 'Closed.');
  };

  const type = form.applicant_type === 'individual' ? 'proprietor' : form.applicant_type;      // older drafts said "individual"
  const typeOptions = config?.applicant_types?.length ? config.applicant_types : TYPES.map(([id, label]) => ({ id, label }));
  const typeInfo = typeOptions.find((x) => x.id === type);
  const isProprietor = type === 'proprietor';
  const noTradeName = isProprietor && !form.applicant_name.trim();          // an individual with no trade name
  const wording = {
    company: ['Company name', 'Registered office'], llp: ['LLP name', 'Registered office'],
    firm: ['Firm name', 'Principal place of business'], proprietor: ['Trade name of the business (optional)', 'Principal place of business'],
  }[type] || ['Name', 'Address'];
  const from = (k) => sourceOf(draft, k);
  const typeTabs = (
    <div role="group" aria-label="Applicant type" className="onx-tabs onx-tabs-compact">
      {typeOptions.map((x) => <button key={x.id} type="button" aria-pressed={type === x.id} onClick={() => set({ applicant_type: x.id })}>{x.label}</button>)}
    </div>
  );

  // agent block
  const agents = config?.agents || [];
  const agent = agents.find((a) => a.code === form.agent_code);
  const showAgentForm = form.include_poa && form.agent_code && (editAgent || (agent && !agent.complete) || (!agent && form.agent_code));
  useEffect(() => { setAgentDraft({ name: agent?.name || '', residence: agent?.residence || '', office: agent?.office || '' }); }, [agent?.code, agent?.name, agent?.residence, agent?.office]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveAgent = async () => {
    try {
      await api.put(`${BASE}/agents/${encodeURIComponent(form.agent_code.trim())}`, agentDraft, { _silent: true });
      remember('agent', form.agent_code.trim());
      await loadConfig();                                // the drafts are rewritten, which refreshes the preview
      setEditAgent(false); setOtherCode(false);
      toast.success('Agent details saved. They will be filled in next time.');
    } catch (e) { toast.error(errMsg(e, 'Could not save the agent details.')); }
  };

  // the names, for Activity Tracker → Documents
  const titled = (pages) => pages.map((p) => ({ ...p, title: docs.find((d) => d.key === p.key)?.title || p.key }));

  // what was last downloaded or printed, so Close asks first only when something would be lost
  const markSaved = () => { update(uid, (d) => ({ saved: asTyped(d) })); setClosing(false); };

  // download: PDF and Word hold every page in one file; "all" is each document as its own Word and PDF, in one ZIP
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
      markSaved();
      toast.success({ pdf: 'PDF downloaded.', docx: 'Word file downloaded.', zip: 'All documents downloaded.' }[format]);
      if (format !== 'docx') {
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
    markSaved();
  };

  const actions = (
    <>
      {canPrint && <button type="button" onClick={printNow} className={s.btn} style={{ height: 32 }}><Printer className="w-3.5 h-3.5" />Print</button>}
      {canExport && <button type="button" disabled={!!busy || !docs.length} onClick={() => exportAs('pdf')} className={s.btn} style={{ height: 32 }}>
        {busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Download PDF
      </button>}
      {canExport && <button type="button" disabled={!!busy || !docs.length} onClick={() => exportAs('docx')} className={s.primary} style={{ background: NAVY, height: 32 }}>
        {busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Download Word
      </button>}
      {canExport && <button type="button" disabled={!!busy || !docs.length} onClick={() => exportAs('zip')} title="Each document as its own Word and PDF file, in one ZIP" className={s.btn} style={{ height: 32 }}>
        {busy === 'zip' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}Download all
      </button>}
    </>
  );

  const classList = form.classes.map((c) => c.class).filter(Boolean).join(', ');
  const figures = [['Classes', classList || '—'], ['Person signing', form.signatory_name || '—'], ['Trademark', form.mark || '—'],
    ['Documents', form.mark && form.signatory_name ? docs.length : 0]];
  const header = { id: key, company_name: person?.company_name || form.applicant_name || 'New applicant', category: person ? person.category : type };
  const subline = person ? joinAddress(person.client) || 'No address saved' : 'Not picked from your clients';

  const stillNeeded = missing.length > 0 && (
    <div role="status" className="border border-amber-300 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]" data-testid="tm-doc-missing">
      <strong>Still needed:</strong> {missing.join('; ')}. Until then the pages show a blank line (<span className="font-bold">{BLANK}</span>) where it goes.
    </div>
  );
  // the documents win over the client's record, so say so when they name someone else (the wrong client may be chosen)
  const otherName = person && from('applicant_name') && !alike(form.applicant_name, person.company_name) && (
    <p role="status" className="border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]">
      The documents name <b>{form.applicant_name}</b>, but <b>{person.company_name}</b> is chosen. If that is wrong, pick the right client on the left and keep the documents.
    </p>
  );
  const include = (
    <div className={`flex flex-wrap gap-x-5 gap-y-1 text-[12px] ${s.text}`}>
      <label className="inline-flex items-center gap-2"><input type="checkbox" checked={form.include_affidavits} onChange={(e) => set({ include_affidavits: e.target.checked })} />Affidavit (one per class)</label>
      <label className="inline-flex items-center gap-2"><input type="checkbox" checked={form.include_poa} onChange={(e) => set({ include_poa: e.target.checked })} />Power of Attorney</label>
    </div>
  );
  const text = (k, label, extra = {}) => (
    <Field s={s} label={label} from={from(k)}><input className={s.input} value={form[k]} onChange={(e) => set({ [k]: e.target.value })} {...extra} /></Field>
  );
  const lines = (k, label) => (
    <Field s={s} label={label} from={from(k)}><textarea rows={2} className={look.area} style={AREA} value={form[k]} onChange={(e) => set({ [k]: e.target.value })} /></Field>
  );
  const place = <Field s={s} label="Place" from={from('place')}><input className={s.input} value={form.place} onChange={(e) => { set({ place: e.target.value }); remember('place', e.target.value); }} placeholder="e.g. Surat" /></Field>;

  return (
    <div data-testid="tm-document-tab" className="tm-doc">
      <style>{RIBBON_CSS}</style>
      <EntityFrame
        isDark={isDark} heading="Applicants" noun="client" note="Your clients. Pick the owner of the trademark."
        items={people} selectedId={key} onSelect={choose} types={types} labelOf={(c) => TYPE_LABELS[c.category] || 'Other'}
        placeholder="Search client…" emptyText={loadingClients ? 'Loading your clients…' : 'No clients to show. Type the applicant’s details in step 2.'}
        onSync={reload} syncing={loadingClients}
        addButton={<AddClient clients={clients} isDark={isDark} onAdded={(c) => { add(c); chooseClient(c); }} />}
        company={header} subline={subline} figures={figures} tabs={STEPS} tab={step} onTab={setStep}
        right={key ? <button type="button" className={s.btn} onClick={newApplicant} title="An applicant who is not in your clients"><UserPlus className="w-3.5 h-3.5" />New applicant</button> : null}
        before={switching && (
          <div role="alertdialog" aria-label="Change client" className="flex flex-wrap items-center gap-2 border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-2 text-[12px]">
            <span className="flex-1 min-w-[220px]">Change to <b>{switching.company_name}</b>. What about the documents already here?</span>
            <button type="button" className="h-8 px-3 font-semibold text-white" style={{ background: NAVY }} onClick={() => move(String(switching.id), switching)}>Keep the documents</button>
            <button type="button" className="h-8 px-3 font-semibold border border-amber-500" onClick={() => open(String(switching.id), switching)}>Start fresh</button>
            <button type="button" className="h-8 px-2 underline" onClick={() => setSwitching(null)}>Cancel</button>
          </div>
        )}>

        {step === 1 && (
          <div className="space-y-3">
            <div className={`border px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1 ${s.card}`}>
              <span className={`text-[12px] font-bold ${s.text}`}>Applicant type</span>
              {typeTabs}
            </div>
            <UploadStep look={look} draft={draft} client={person ? { id: person.id, name: person.company_name } : null}
              onRead={() => readDocuments(key)} onByHand={() => setStep(2)} />
          </div>
        )}

        {step === 2 && (
          <div className="space-y-3">
            <ReadNotes look={look} draft={draft} />
            {otherName}
            <Box s={s} title="Applicant">
              {typeTabs}
              <Field s={s} label={wording[0]} from={from('applicant_name')} hint={isProprietor ? 'Leave empty if the applicant is an individual with no trade name.' : undefined}>
                <input className={s.input} value={form.applicant_name} onChange={(e) => set({ applicant_name: e.target.value })} />
              </Field>
              {!noTradeName && lines('registered_office', wording[1])}
            </Box>

            <Box s={s} title="Person who signs">
              <div className="grid sm:grid-cols-2 gap-3">
                {text('signatory_name', isProprietor ? 'Full name of the individual / proprietor' : 'Name of the person signing')}
                {!isProprietor && (
                  <Field s={s} label="Designation" hint={typeInfo?.designation ? `Leave empty for ${typeInfo.designation}.` : undefined}>
                    <input className={s.input} list="tm-designations" value={form.designation} onChange={(e) => set({ designation: e.target.value })} placeholder={typeInfo?.designation || ''} />
                    <datalist id="tm-designations">{(config?.designations || []).map((d) => <option key={d} value={d} />)}</datalist>
                  </Field>
                )}
              </div>
              {lines('signatory_address', 'Residential address of the person signing')}
            </Box>

            <Box s={s} title="Trademark and classes">
              <div className="grid sm:grid-cols-2 gap-3">
                {text('mark', 'Trademark')}
                <Field s={s} label="Nature of business (optional)" from={from('business')} hint="Used in “for the said …”. Empty gives “BUSINESS”."><input className={s.input} value={form.business} onChange={(e) => set({ business: e.target.value })} /></Field>
              </div>
              <div className="grid gap-2">
                {form.classes.map((c, i) => (
                  <div key={i} className="grid grid-cols-[72px_minmax(0,1fr)_auto] sm:grid-cols-[72px_190px_minmax(0,1fr)_auto] gap-2 items-end">
                    <Field s={s} label={i === 0 ? 'Class' : <span className="sr-only">Class</span>}>
                      <input className={s.input} inputMode="numeric" maxLength={2} value={c.class} placeholder="1–45" aria-label={`Class number ${i + 1}`}
                        onChange={(e) => setClass(i, { class: e.target.value.replace(/\D/g, '') })} />
                    </Field>
                    <Field s={s} label={i === 0 ? 'Use of the mark' : <span className="sr-only">Use of the mark</span>}>
                      <select className={s.input} value={c.use} aria-label={`Use of the mark, class ${c.class || i + 1}`} onChange={(e) => setClass(i, { use: e.target.value })}>
                        <option value="used">Used since a date</option>
                        <option value="proposed">Proposed to be used</option>
                      </select>
                    </Field>
                    {c.use === 'used'
                      ? (
                        <Field s={s} className="col-span-2 sm:col-span-1 order-last sm:order-none" label={i === 0 ? 'Date of first use' : <span className="sr-only">Date of first use</span>}>
                          <input type="date" className={s.input} value={c.since} aria-label={`Date of first use, class ${c.class || i + 1}`} onChange={(e) => setClass(i, { since: e.target.value })} />
                        </Field>
                      )
                      : <div className="hidden sm:block" />}
                    <button type="button" onClick={() => removeClass(i)} disabled={form.classes.length < 2} aria-label={`Remove class row ${i + 1}`} title="Remove this class"
                      className={`${s.btn} !px-2`}><Trash2 className="w-3.5 h-3.5" /></button>
                  </div>
                ))}
                <div><button type="button" onClick={addClass} className={s.btn}><Plus className="w-3.5 h-3.5" />Add another class</button></div>
                {draft.result && <p className={`text-[11.5px] ${s.muted}`}>Date of first use is not filled from documents, because it goes into the affidavit. {oldestPaper(draft)}</p>}
              </div>
            </Box>

            <Box s={s} title="Dates, place and agent">
              <div className="grid sm:grid-cols-3 gap-3">
                {text('affidavit_date', 'Affidavit date', { type: 'date' })}
                {place}
                {text('poa_date', 'Power of Attorney date', { type: 'date' })}
              </div>
              {include}
              {form.include_poa && (
                <div className="grid gap-2">
                  <Field s={s} label="Trademark agent (for the Power of Attorney)">
                    <div className="flex gap-2">
                      <select className={s.input} value={otherCode || (form.agent_code && !agent) ? '__new' : form.agent_code}
                        onChange={(e) => { if (e.target.value === '__new') { setOtherCode(true); set({ agent_code: '' }); } else { setOtherCode(false); setEditAgent(false); set({ agent_code: e.target.value }); remember('agent', e.target.value); } }}>
                        <option value="">Choose the agent code…</option>
                        {agents.map((a) => <option key={a.code} value={a.code}>{a.code}{a.name ? ` — ${a.name}` : ''}</option>)}
                        <option value="__new">Another agent code…</option>
                      </select>
                      {agent?.complete && !editAgent && canEditAgent && <button type="button" className={s.btn} onClick={() => setEditAgent(true)}><Pencil className="w-3.5 h-3.5" />Edit</button>}
                    </div>
                  </Field>
                  {(otherCode || (form.agent_code && !agent)) && (
                    <Field s={s} label="Agent code"><input className={s.input} value={form.agent_code} onChange={(e) => set({ agent_code: e.target.value.trim() })} placeholder="As on the Trade Marks Registry" /></Field>
                  )}
                  {showAgentForm && form.agent_code.trim() && (
                    <div className={`grid gap-2 p-2.5 border ${s.line} ${s.soft}`}>
                      <p className={`text-[11.5px] ${s.muted}`}>{agent?.complete ? 'Agent details (printed on the Power of Attorney).' : 'These details are printed on the Power of Attorney. Enter them once; they are saved for next time.'}</p>
                      <Field s={s} label="Agent's name"><input className={s.input} value={agentDraft.name} onChange={(e) => setAgentDraft({ ...agentDraft, name: e.target.value })} placeholder="As registered" /></Field>
                      <Field s={s} label="Residence address"><textarea rows={2} className={look.area} style={AREA} value={agentDraft.residence} onChange={(e) => setAgentDraft({ ...agentDraft, residence: e.target.value })} /></Field>
                      <Field s={s} label="Office address"><textarea rows={2} className={look.area} style={AREA} value={agentDraft.office} onChange={(e) => setAgentDraft({ ...agentDraft, office: e.target.value })} /></Field>
                      <div className="flex gap-2">
                        <button type="button" className={s.primary} style={{ background: NAVY }} onClick={saveAgent} disabled={!agentDraft.name.trim()}>Save agent details</button>
                        {editAgent && <button type="button" className={s.btn} onClick={() => setEditAgent(false)}>Cancel</button>}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Box>

            {stillNeeded}
            {previewError && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{previewError}</div>}
            <div className="flex justify-between gap-2">
              <button type="button" className={s.btn} onClick={() => setStep(1)}>Back</button>
              <button type="button" className={s.primary} style={{ background: NAVY }} onClick={() => setStep(3)}>Prepare documents<ArrowRight className="w-3.5 h-3.5" /></button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-3">
            {otherName}
            {stillNeeded}
            {previewError && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{previewError}</div>}
            <div className="grid gap-3 2xl:grid-cols-[minmax(0,1fr)_270px]">
              <aside className={`border p-3 grid gap-2 self-start 2xl:order-last sm:grid-cols-4 2xl:grid-cols-1 ${s.card}`} aria-label="Change details here">
                <p className={`text-[12px] font-bold sm:col-span-4 2xl:col-span-1 ${s.text}`}>Change details here</p>
                {[['mark', 'Trademark'], ['affidavit_date', 'Affidavit date', 'date'], ['place', 'Place'], ['signatory_name', 'Person signing']].map(([k, label, kind]) => (
                  <Field key={k} s={s} label={label}>
                    <input className={s.input} type={kind || 'text'} value={form[k]} onChange={(e) => { set({ [k]: e.target.value }); if (k === 'place') remember('place', e.target.value); }} />
                  </Field>
                ))}
                <div className="sm:col-span-4 2xl:col-span-1">{include}</div>
              </aside>
              <div className="min-w-0">
                {docs.length > 0 ? (
                  <WordEditor key={`${uid}-${rev}`} ref={editorRef} docs={docs} initialEdited={draft.edited}
                    onEditedChange={(m) => update(uid, (d) => (d.rev === rev ? { edited: { ...m } } : {}))}
                    options={options} onOptions={setOptions} actions={actions} />
                ) : (
                  <div className={`border px-4 py-10 text-center text-[13px] ${s.card} ${s.muted}`}>
                    {loading ? <span className="inline-flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />Preparing the pages…</span>
                      : form.include_affidavits || form.include_poa ? 'The pages appear here as soon as the preview is ready.' : 'Tick Affidavit and/or Power of Attorney to see the pages.'}
                  </div>
                )}
              </div>
            </div>
            {closing && (
              <div role="alertdialog" aria-label="Close without saving" className="flex flex-wrap items-center gap-2 border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-2 text-[12px]">
                <span className="flex-1 min-w-[220px]">These documents have not been downloaded or printed{draft.saved ? ' since the last change' : ''}. Close anyway? What is typed here will be cleared.</span>
                <button type="button" className="h-8 px-3 font-semibold text-white" style={{ background: NAVY }} onClick={close}>Close anyway</button>
                <button type="button" className="h-8 px-2 underline" onClick={() => setClosing(false)}>Keep working</button>
              </div>
            )}
            <div className={`flex justify-between gap-2 border p-2 ${s.card}`}>
              <button type="button" className={s.btn} onClick={() => setStep(2)}>Back</button>
              <button type="button" className={`${s.primary} !h-9`} style={{ background: '#15803d' }} disabled={!!busy}
                onClick={() => (draft.saved === asTyped(draft) ? close() : setClosing(true))} title="Finished with these documents: close this applicant">
                <CheckCircle2 className="w-3.5 h-3.5" />Close
              </button>
            </div>
          </div>
        )}
      </EntityFrame>
    </div>
  );
}
