// Step 3: the papers of each form on its own tab. Left: the papers. Centre: the page. Right: what is still to fill.
import React, { useEffect, useRef, useState } from 'react';
import { Check, CheckCircle2, ChevronLeft, FileArchive, FileText, Loader2, Pencil, Printer } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import ROCAnnualTab from '../ROCAnnualTab.jsx';
import PagePreview from '../PagePreview';
import SidePanel from './SidePanel';
import ProofPopup from './ProofPopup';
import RelatedPopup from './RelatedPopup';
import DownloadAll from './DownloadAll';
import { signedLate } from './DateFields';
import { blobError, errMsg } from '../AnnualDocsTab';
import { NAVY, styles } from './ui';
import { mayRoc } from '../parts';
import { useAuth } from '@/contexts/AuthContext';

const BASE = '/roc-sphere/compliance';
const TABS = [
  { id: 'adt', label: 'ADT documents', docs: ['consent_request', 'auditor_consent', 'auditor_certificate', 'resolution', 'intimation', 'adt1_sheet'] },
  { id: 'aoc4', label: 'AOC-4 documents', docs: ['directors_report', 'aoc2', 'aoc4_sheet'] },
  { id: 'mgt', label: 'MGT-7 / MGT-7A documents', docs: ['list_shareholders', 'list_directors', 'agm_attendance', 'bm_attendance', 'return_sheet'] },
  { id: 'disclosures', label: 'MBP-1 / Director interests', docs: ['mbp1', 'interest_list'] },
];
const CRORE = 10000000;

export default function DocumentsStep({ section, company, companies, form, setForm, catalog, edited, onTouch, isDark, savedCertifier, onCertifier, done, onDone }) {
  const s = styles(isDark);
  const { user } = useAuth();
  const canPrint = mayRoc(user, section, 'print');
  const [tab, setTab] = useState('adt');
  const [appointing, setAppointing] = useState(true);
  const [kind, setKind] = useState('');                  // '' = chosen from the company's size
  const [checks, setChecks] = useState(false);
  const [options, setOptions] = useState({ paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 });
  const [docs, setDocs] = useState([]);
  const [missing, setMissing] = useState([]);
  const [warnings, setWarnings] = useState([]);
  const [, redraw] = useState(0);
  const [proof, setProof] = useState(null);              // { findings, action, go }
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [shown, setShown] = useState('');
  const [editing, setEditing] = useState(false);
  const [asking, setAsking] = useState(null);          // which related party transaction is being asked about
  const [all, setAll] = useState(null);                // the “Download all” list, while it is open
  const [skipped, setSkipped] = useState(null);        // papers unticked there, remembered until the company changes
  const asked = useRef(false);
  const editor = useRef(null);
  const seq = useRef(0);

  const capital = Number(form.details?.paid_up_capital || company.paid_up_capital || 0);
  const turnover = Number(form.figures.revenue || company.last_year_turnover || 0);
  const companyType = section === 's8' ? 'section_8' : company.category === 'public' ? 'public' : 'private';
  // neither a Section 8 nor a public company is ever a small company
  const small = companyType === 'private' && capital <= 10 * CRORE && turnover <= 100 * CRORE;
  const annual = companyType !== 'private' ? 'MGT-7' : kind || (small ? 'MGT-7A' : 'MGT-7');
  // a Section 8 company also files the shorter AGM notice (with AOC-4) and a professional's declaration (with MGT-7);
  // any company whose audit report is signed after 4 September needs the shorter notice too
  const late = signedLate(form.details?.signed_on, form.fy_start);
  const extra = { aoc4: companyType === 'section_8' || late ? 'agm_notice' : '', mgt: companyType === 'section_8' ? 's8_declaration' : '' };
  const tabs = TABS.map((t) => (extra[t.id] ? { ...t, docs: [...t.docs.slice(0, 1), extra[t.id], ...t.docs.slice(1)] } : t))
    .map((t) => (companyType !== 'private' && t.id === 'mgt' ? { ...t, label: 'MGT-7 documents' } : t));
  const spec = tabs.find((t) => t.id === tab);
  const wanted = tab === 'adt' && !appointing ? [] : spec.docs;

  useEffect(() => {
    const n = ++seq.current;
    if (!wanted.length) { setDocs([]); setMissing([]); setWarnings([]); setLoading(false); return undefined; }
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const body = details();
        const { data } = await api.post(`${BASE}/preview`, body, { _silent: true });
        if (n !== seq.current) return;
        // in the order listed on the left
        const order = (d) => wanted.indexOf(d.key.replace(/_\d+$/, ''));
        setDocs([...(data.documents || [])].sort((a, b) => order(a) - order(b))); setMissing(data.missing || []); setWarnings(data.warnings || []); setError('');
      } catch (e) {
        if (n === seq.current) setError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 400);
    return () => clearTimeout(id);
  }, [form, tab, appointing, annual, savedCertifier, late]); // eslint-disable-line react-hooks/exhaustive-deps

  // on reaching the AOC-4 papers, ask about each related party transaction not yet answered
  useEffect(() => {
    const first = (form.related || []).findIndex((r) => r.answered === false);
    if (tab === 'aoc4' && first >= 0 && !asked.current) { asked.current = true; setAsking(first); }
  }, [tab, form.related]);

  const name = (d) => d.title.replace(/^\d+\.\s*/, '');
  const current = docs.find((d) => d.key === shown) || docs[0];
  const pagesOf = (list) => {
    const live = editing && editor.current ? editor.current.getPages() : [];
    return list.map((d) => ({ key: d.key, title: name(d), html: live.find((p) => p.key === d.key)?.html ?? edited.current[d.key] ?? d.html }));
  };
  const title = `${spec.label} - ${form.name || 'Company'}`;

  // typed once for the firm; papers saved before it was typed take it from there
  const certifier = form.certifier?.typed || form.certifier?.name ? form.certifier : savedCertifier || form.certifier || {};
  const details = (documents = wanted) => ({ ...form, certifier, documents, meeting_count: (form.meeting_dates || []).length, details: { ...form.details, form: annual, company_type: companyType } });
  // every way out (PDF, Word, zip, print) is proofread first; a clean set goes straight on
  const proofThen = async (action, list, go, documents) => {
    if (!list.length || busy) return;
    setBusy('proof');
    let findings = null;
    try {
      const { data } = await api.post(`${BASE}/proofread`, { data: details(documents), pages: pagesOf(list) }, { _silent: true });
      findings = data.findings;
    } catch (e) { toast.error(errMsg(e, 'The papers could not be proofread, so nothing was made. Please try again.')); }
    setBusy('');
    if (!findings) return;                                   // nothing leaves unread
    if (findings.length) { setProof({ findings, action, go }); return; }
    toast.success('Proofread: nothing to correct.');
    go();
  };
  const download = async (format, list, pages, fileName, files) => {
    setBusy(format);
    try {
      const { data, headers } = await api.post(`${BASE}/download`, { pages, options, part: section, company: form.name, name: fileName || `${form.name} ${list.length === 1 ? name(list[0]) : spec.id.toUpperCase()}` },
        { params: files ? { format, files } : { format }, responseType: 'blob', timeout: files && files !== 'word' ? 300000 : 120000, _silent: true });
      downloadBlob(data, filenameFromDisposition(headers?.['content-disposition'], `${title}.${format}`));
      toast.success('Downloaded.');
    } catch (e) { toast.error(await blobError(e, 'The file could not be made. Please try again.')); }
    setBusy('');
  };
  const exportAs = (format, list) => { const pages = pagesOf(list); return proofThen('downloading', list, () => download(format, list, pages)); };
  const print = (list) => { const pages = pagesOf(list); return proofThen('printing', list, () => {
    api.post('/document-log/printed', { module: 'ROC Sphere', company: form.name || '', documents: pages.map((p) => p.title) }, { _silent: true }).catch(() => {});
    printPages(pages.map((p) => p.html), options, title);
  }); };
  // every form together: the ticked papers in one ZIP, a folder for each form
  const everything = () => tabs.flatMap((t) => t.docs);
  const folders = { adt: 'ADT-1', aoc4: 'AOC-4', mgt: annual, disclosures: 'MBP-1' };
  const openAll = async () => {
    const n = {};
    setAll({ loading: true, docs: [], missing: [], n });
    try {
      const { data } = await api.post(`${BASE}/preview`, details(everything()), { _silent: true });
      // no auditor appointment this year: the ADT papers start unticked
      if (!skipped) setSkipped(appointing ? [] : (data.documents || []).filter((d) => TABS[0].docs.includes(d.key)).map((d) => d.key));
      setAll((x) => (x?.n === n ? { ...x, loading: false, docs: data.documents || [], missing: data.missing || [] } : x));
    } catch (e) {
      setAll(null);
      toast.error(errMsg(e, 'The documents could not be prepared just now. Please try again.'));
    }
  };
  const groups = tabs.map((t) => ({ label: t.label, folder: folders[t.id],
    docs: (all?.docs || []).filter((d) => t.docs.includes(d.key.replace(/_\d+$/, '')))
      .sort((a, b) => t.docs.indexOf(a.key.replace(/_\d+$/, '')) - t.docs.indexOf(b.key.replace(/_\d+$/, ''))) })).filter((g) => g.docs.length);
  const downloadAll = (list, files) => {
    const pages = pagesOf(list).map((p, i) => ({ ...p, folder: list[i].folder }));
    setAll(null);
    // proofread for the papers chosen, not for those left out
    proofThen('downloading', list, () => download('zip', list, pages, `${form.name} all forms`, files), [...new Set(list.map((d) => d.key.replace(/_\d+$/, '')))]);
  };
  const popup = proof && (
    <ProofPopup findings={proof.findings} action={proof.action} isDark={isDark} onFix={() => setProof(null)}
      onContinue={() => { const { go } = proof; setProof(null); go(); }} />
  );

  const note = (t) => <div className="border px-2.5 py-1.5 text-[11.5px] border-amber-300 bg-amber-50 text-amber-900">{t}</div>;

  if (checks) {
    return (
      <div className="space-y-2">
        <button type="button" className={s.btn} onClick={() => setChecks(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to AOC-4 documents</button>
        <ROCAnnualTab company={company} isDark={isDark} text={s.text} muted={s.muted} />
      </div>
    );
  }
  if (editing) {
    return (
      <div className="space-y-2 pb-6">
        {popup}
        <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to {spec.label}</button>
        <WordEditor ref={editor} docs={docs} initialEdited={edited.current} onEditedChange={(m) => {
          const changed = Object.entries(m).some(([k, v]) => edited.current[k] !== v);
          edited.current = { ...edited.current, ...m };
          if (changed) onTouch();
        }} options={options} onOptions={setOptions}
          actions={<>
            <button type="button" className={s.primary} style={{ background: '#16a34a' }} onClick={() => { setEditing(false); toast.success('Your changes are saved.'); }}><Check className="w-3.5 h-3.5" />Save and continue</button>
            {canPrint && <button type="button" className={s.btn} onClick={() => print(docs)}><Printer className="w-3.5 h-3.5" />Print all</button>}
            <button type="button" className={s.btn} disabled={!!busy} onClick={() => exportAs('pdf', docs)}><FileText className="w-3.5 h-3.5" />PDF</button>
            <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!!busy} onClick={() => exportAs('docx', docs)}><FileText className="w-3.5 h-3.5" />Word</button>
          </>} />
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {popup}
      {all && (
        <DownloadAll groups={groups} skipped={skipped || []} setSkipped={setSkipped} missing={all.missing} loading={all.loading} busy={busy}
          onClose={() => setAll(null)} onDownload={downloadAll} isDark={isDark} />
      )}
      {asking !== null && (
        <RelatedPopup rows={form.related || []} start={asking} approval={form.related_approval} isDark={isDark}
          onSave={(related) => { onTouch(); setForm((f) => ({ ...f, related })); }} onClose={() => setAsking(null)} />
      )}
      <div className={`flex flex-wrap gap-1 border p-1.5 ${s.card}`} role="tablist" aria-label="Forms">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} onClick={() => { setTab(t.id); setShown(''); setDocs([]); }}
            className={`flex-1 h-8 px-2 text-[12px] font-semibold border ${tab === t.id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
            style={tab === t.id ? { background: NAVY } : undefined}>{t.label}</button>
        ))}
      </div>
      <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_260px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[200px_minmax(0,1fr)_320px] 2xl:grid-rows-[minmax(0,1fr)] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
        <div className={`flex flex-col lg:flex-row lg:items-start 2xl:flex-col 2xl:items-stretch lg:col-span-2 2xl:col-span-1 min-h-0 border ${s.card}`}>
          <div className="flex-1 min-h-0 min-w-0 overflow-auto lg:flex lg:flex-wrap 2xl:block">
            {docs.map((d) => (
              <button key={d.key} type="button" onClick={() => setShown(d.key)} aria-current={current?.key === d.key ? 'true' : undefined}
                className={`w-full lg:w-auto 2xl:w-full text-left px-2.5 py-2 text-[12px] border-b border-l-4 ${s.line} ${s.text} ${current?.key === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
                style={current?.key === d.key ? { borderLeftColor: NAVY } : undefined}>{name(d)}</button>
            ))}
            {!docs.length && <p className={`p-2.5 text-[12px] ${s.muted}`}>{loading ? 'Preparing…' : 'No papers for this year.'}</p>}
          </div>
          <div className="p-2 lg:p-1 2xl:p-2 shrink-0 space-y-1.5">
            <button type="button" className={`${s.primary} w-full`} style={{ background: NAVY }} disabled={!!busy || !!all} onClick={openAll}>
              {busy === 'zip' || busy === 'proof' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileArchive className="w-3.5 h-3.5" />}Download all forms
            </button>
            {!done && (
              <button type="button" className={`${s.primary} w-full`} style={{ background: '#15803d' }} disabled={!!busy} onClick={() => onDone(missing)}>
                <CheckCircle2 className="w-3.5 h-3.5" />Done, close company
              </button>
            )}
          </div>
        </div>

        <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
          <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
            <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{current ? name(current) : ''}</span>
            <button type="button" className={s.btn} disabled={!current} onClick={() => setEditing(true)}><Pencil className="w-3.5 h-3.5" />Edit</button>
            {canPrint && <button type="button" className={s.btn} disabled={!current} onClick={() => print([current])}><Printer className="w-3.5 h-3.5" />Print</button>}
            <button type="button" className={s.btn} disabled={!!busy || !current} onClick={() => exportAs('pdf', [current])}>{busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}PDF</button>
            <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!!busy || !current} onClick={() => exportAs('docx', [current])}>{busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Word</button>
          </div>
          {current && edited.current[current.key] !== undefined && (
            <div className="flex flex-wrap items-center gap-2 border-b border-amber-300 bg-amber-50 text-amber-900 px-3 py-1.5 text-[12px]">
              <span className="mr-auto">You edited this page by hand, so changes on the right don’t show on it.</span>
              <button type="button" className="font-semibold underline" onClick={() => { delete edited.current[current.key]; redraw((n) => n + 1); onTouch(); }}>Use the details again</button>
            </div>
          )}
          {error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{error}</div>}
          <div className="flex-1 min-h-0">
            {current ? <PagePreview html={edited.current[current.key] ?? current.html} options={options} /> : (
              <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
            )}
          </div>
        </div>

        <div className={`min-h-0 overflow-auto border p-2 space-y-2 ${s.card}`}>
          {tab === 'aoc4' && late && note('The audit report is dated after 4 September, so a shorter notice of AGM is prepared with these papers.')}
          {missing.length > 0 && note(`Still needed: ${missing.join('; ')}.`)}
          {warnings.map((w) => <React.Fragment key={w}>{note(w)}</React.Fragment>)}
          <SidePanel tab={tab} form={form} setForm={(f) => { onTouch(); setForm(f); }} company={company} companies={companies} annual={annual} small={small} companyType={companyType} setKind={setKind}
            certifier={certifier} onCertifier={onCertifier}
            appointing={appointing} setAppointing={setAppointing} onChecks={() => setChecks(true)} onAsk={setAsking} isDark={isDark} />
        </div>
      </div>
    </div>
  );
}
