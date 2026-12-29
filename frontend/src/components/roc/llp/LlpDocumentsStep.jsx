// LLP Compliance → 3. Documents and 4. Forms, laid out as the company tabs: the sets of papers on top, the papers of
// the chosen set, then the page with what can still be changed beside it, and the buttons below.
import React, { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, FileArchive, FileText, Loader2, Pencil, Printer } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import PagePreview from '../PagePreview';
import ProofPopup from '../pvt/ProofPopup';
import { wrongOn, yellow } from '../pvt/proofFix';
import DownloadAll from '../pvt/DownloadAll';
import { NAVY, styles } from '../pvt/ui';
import { blobError, errMsg } from '../AnnualDocsTab';
import { mayRoc } from '../parts';
import { useAuth } from '@/contexts/AuthContext';
import LlpForms from './LlpForms';
import { LlpDeed, LlpDetails, LlpMeeting, LlpPartners } from './LlpBoxes';

const BASE = '/roc-sphere/compliance';
const DEED_PAPERS = { deed: ['llp_deed'], supplementary: ['llp_supplementary'] };
const FORM_PAPERS = ['llp_form8', 'llp_form11'];        // what is filled in on the MCA portal
const SHORT = { llp_form8: 'Form 8', llp_form11: 'Form 11' };
const TABS = {
  documents: [['annual', 'Annual documents'], ['deed', 'LLP deed'], ['supplementary', 'Supplementary deed']],
  forms: [['llp_form8', 'Form 8 forms'], ['llp_form11', 'Form 11 forms']],
};

function Section({ title, open, onToggle, s, children }) {
  return (
    <section className={`border ${s.line}`}>
      <button type="button" aria-expanded={open} onClick={onToggle} className={`w-full flex items-center gap-1.5 px-2 py-1.5 text-left ${s.soft}`}>
        {open ? <ChevronDown className="w-3.5 h-3.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0" />}
        <span className={`text-[11.5px] font-semibold ${s.text}`}>{title}</span>
      </button>
      {open && <div className="p-2 space-y-2">{children}</div>}
    </section>
  );
}

export default function LlpDocumentsStep({ what, form, change, catalog, edited, onTouch, isDark, done, onDone, onNext }) {
  const s = styles(isDark);
  const { user } = useAuth();
  const canPrint = mayRoc(user, 'llp', 'print');
  const forms = what === 'forms';
  const [picked, setTab] = useState('');
  const [open, setOpen] = useState('');
  const [options, setOptions] = useState({ paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 });
  const [docs, setDocs] = useState([]);
  const [marks, setMarks] = useState([]);                // wrong entries on the pages, highlighted yellow
  const [missing, setMissing] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [shown, setShown] = useState('');
  const [editing, setEditing] = useState(false);
  const [proof, setProof] = useState(null);              // { findings, action, go, pages }
  const [mark, setMark] = useState(null);                // words to show on a page: { doc, find }
  const [all, setAll] = useState(null);                  // the download list, while it is open
  const [skipped, setSkipped] = useState([]);
  const [, redraw] = useState(0);
  const editor = useRef(null);
  const seq = useRef(0);

  const tabs = TABS[what];
  const tab = tabs.some(([id]) => id === picked) ? picked : tabs[0][0];
  const tabLabel = tabs.find(([id]) => id === tab)[1];
  const annual = catalog.filter((d) => d.group !== 'deed' && d.group !== 'form').map((d) => d.key);
  const wanted = forms ? [tab] : DEED_PAPERS[tab] || annual;
  const paper = forms ? 'annual' : tab;                  // which deed boxes are asked
  const body = (documents) => ({ ...form, paper, documents });

  useEffect(() => {
    const n = ++seq.current;
    if (!wanted.length) return undefined;
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const { data } = await api.post(`${BASE}/preview`, body(wanted), { _silent: true });
        if (n !== seq.current) return;
        setDocs(data.documents || []); setMissing(data.missing || []); setMarks(data.marks || []); setError('');
      } catch (e) {
        if (n === seq.current) setError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 400);
    return () => clearTimeout(id);
  }, [form, tab, what, catalog]); // eslint-disable-line react-hooks/exhaustive-deps

  const name = (d) => d.title.replace(/^\d+\.\s*/, '');
  const kindOf = (d) => d.key.replace(/_\d+$/, '');
  const listed = docs.filter((d) => wanted.includes(kindOf(d)));       // never another set's, while it loads
  const current = listed.find((d) => d.key === shown) || listed[0];
  const pagesOf = (list) => {
    const live = editing && editor.current ? editor.current.getPages() : [];
    return list.map((d) => ({ key: d.key, title: name(d), html: live.find((p) => p.key === d.key)?.html ?? edited.current[d.key] ?? d.html }));
  };
  const heading = forms ? `LLP ${SHORT[tab]}` : tab === 'deed' ? 'LLP Agreement' : tab === 'supplementary' ? 'Supplementary LLP Agreement' : 'LLP Compliance';
  const title = `${heading} - ${form.name || 'LLP'}`;

  // every way out (PDF, Word, zip, print) is proofread first; a clean set goes straight on
  const proofThen = async (action, list, go) => {
    if (!list.length || busy) return;
    setBusy('proof');
    let findings = null;
    const pages = pagesOf(list);
    try {
      const { data } = await api.post(`${BASE}/proofread`, { data: body([...new Set(list.map(kindOf))]), pages }, { _silent: true });
      findings = data.findings;
    } catch (e) { toast.error(errMsg(e, 'The papers could not be proofread, so nothing was made. Please try again.')); }
    setBusy('');
    if (!findings) return;                                   // nothing leaves unread
    if (findings.length) { setProof({ findings, action, go, pages }); return; }
    toast.success('Proofread: nothing to correct.');
    go(pages);
  };
  // a point of the proofreading that names a page: open it there
  const goTo = (finding) => {
    if (!finding.doc) return;
    setProof(null); setEditing(false);
    const kind = finding.doc.replace(/_\d+$/, '');
    if (forms && tabs.some(([id]) => id === kind) && kind !== tab) { setTab(kind); setDocs([]); setOpen(''); }
    setShown(finding.doc);
    setMark({ doc: finding.doc, find: finding.find });
  };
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
  const exportAs = (format, list) => proofThen('downloading', list, (pages) => download(format, pages, `${form.name} ${list.length === 1 ? name(list[0]) : tabLabel}`));
  const print = (list) => proofThen('printing', list, (pages) => {
    api.post('/document-log/printed', { module: 'ROC Sphere', company: form.name || '', documents: pages.map((p) => p.title) }, { _silent: true }).catch(() => {});
    printPages(pages.map((p) => yellow(p.html)), options, title);
  });

  // Forms: both e-forms together. Documents: every paper of the set on screen.
  const folder = forms ? 'LLP forms' : tab === 'annual' ? 'LLP documents' : 'LLP agreement';
  const everything = forms ? FORM_PAPERS : wanted;
  const openAll = async () => {
    const n = {};
    setAll({ loading: true, docs: [], missing: [], n });
    try {
      const { data } = await api.post(`${BASE}/preview`, body(everything), { _silent: true });
      setAll((x) => (x?.n === n ? { ...x, loading: false, docs: data.documents || [], missing: data.missing || [] } : x));
    } catch (e) {
      setAll(null);
      toast.error(errMsg(e, 'The documents could not be prepared just now. Please try again.'));
    }
  };
  const downloadAll = (list, files) => {
    setAll(null);
    proofThen('downloading', list, (pages) => download('zip', pages.map((p) => ({ ...p, folder })), `${form.name} ${forms ? 'MCA forms' : 'documents'}`, files));
  };
  const popup = proof && (
    <ProofPopup findings={proof.findings} action={proof.action} isDark={isDark} onFix={() => setProof(null)} onShow={goTo}
      onContinue={() => {
        const { go, pages, findings } = proof;
        setProof(null);
        // going ahead with points open: the wrong entries leave highlighted yellow
        go(pages.map((p) => ({ ...p, html: yellow(p.html, wrongOn(findings, p.key)) })));
      }} />
  );
  const section = (id, label, children) => (
    <Section s={s} title={label} open={open === id} onToggle={() => setOpen(open === id ? '' : id)}>{children}</Section>
  );

  if (editing) {
    return (
      <div className="space-y-2 pb-6">
        {popup}
        <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to {tabLabel}</button>
        <WordEditor ref={editor} docs={listed} initialEdited={edited.current} onEditedChange={(m) => {
          const changed = Object.entries(m).some(([k, v]) => edited.current[k] !== v);
          edited.current = { ...edited.current, ...m };
          if (changed) onTouch();
        }} options={options} onOptions={setOptions}
          actions={<>
            <button type="button" className={s.primary} style={{ background: '#16a34a' }} onClick={() => { setEditing(false); toast.success('Your changes are saved.'); }}><Check className="w-3.5 h-3.5" />Save and continue</button>
            {canPrint && <button type="button" className={s.btn} onClick={() => print(listed)}><Printer className="w-3.5 h-3.5" />Print all</button>}
            <button type="button" className={s.btn} disabled={!!busy} onClick={() => exportAs('pdf', listed)}><FileText className="w-3.5 h-3.5" />PDF</button>
            <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!!busy} onClick={() => exportAs('docx', listed)}><FileText className="w-3.5 h-3.5" />Word</button>
          </>} />
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {popup}
      {all && (
        <DownloadAll what={what} groups={[{ label: folder, folder, docs: all.docs }].filter((g) => g.docs.length)} skipped={skipped} setSkipped={setSkipped}
          missing={all.missing} loading={all.loading} busy={busy} onClose={() => setAll(null)} onDownload={downloadAll} isDark={isDark} />
      )}
      <div className={`flex flex-wrap gap-1 border p-1.5 ${s.card}`} role="tablist" aria-label="Forms">
        {tabs.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => { setTab(id); setShown(''); setDocs([]); setOpen(''); }}
            className={`flex-1 h-8 px-2 text-[12px] font-semibold border ${tab === id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
            style={tab === id ? { background: NAVY } : undefined}>{label}</button>
        ))}
      </div>
      <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_260px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[minmax(0,1fr)_320px] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
        <div className={`min-w-0 lg:col-span-2 flex flex-wrap items-center border ${s.card}`}>
          {listed.map((d) => (
            <button key={d.key} type="button" onClick={() => setShown(d.key)} aria-current={current?.key === d.key ? 'true' : undefined}
              className={`text-left px-2.5 py-2 text-[12px] border-l-4 ${s.text} ${current?.key === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
              style={current?.key === d.key ? { borderLeftColor: NAVY } : undefined}>{SHORT[kindOf(d)] || name(d)}</button>
          ))}
          {!listed.length && <p className={`p-2.5 text-[12px] ${s.muted}`}>{loading ? 'Preparing…' : 'Nothing to show.'}</p>}
        </div>

        <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
          <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
            <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{current ? (SHORT[kindOf(current)] ? `${SHORT[kindOf(current)]} · draft` : name(current)) : ''}</span>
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
            {current ? <PagePreview html={edited.current[current.key] ?? current.html} options={options} mark={mark?.doc === current.key ? mark : null} wrong={wrongOn(marks, current.key)} /> : (
              <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
            )}
          </div>
        </div>

        <div className={`min-h-0 overflow-auto border p-2 space-y-2 ${s.card}`}>
          {missing.length > 0 && <div className="border px-2.5 py-1.5 text-[11.5px] border-amber-300 bg-amber-50 text-amber-900">Still needed: {missing.join('; ')}.</div>}
          {forms && <LlpForms form={form} onChange={change} styles={s} />}
          {DEED_PAPERS[tab] && section('deed', 'Deed details', <LlpDeed form={form} change={change} s={s} paper={tab} />)}
          {section('llp', 'LLP details', <LlpDetails form={form} change={change} s={s} />)}
          {section('partners', `Partners (${form.people.length})`, <LlpPartners form={form} change={change} s={s} />)}
          {!DEED_PAPERS[tab] && section('meeting', 'Meeting and signing', <LlpMeeting form={form} change={change} s={s} />)}
        </div>
      </div>
      <div className={`grid gap-2 border p-2 sm:grid-flow-col sm:auto-cols-fr ${s.card}`}>
        <button type="button" className={`${s.primary} !h-9`} style={{ background: NAVY }} disabled={!!busy || !!all} onClick={openAll}>
          <FileArchive className="w-3.5 h-3.5" />{forms ? 'Download Forms' : 'Download Documents'}
        </button>
        {!forms && (
          <button type="button" className={`${s.btn} !h-9 justify-center`} style={{ borderColor: NAVY }} disabled={!!busy || !!all} onClick={onNext}>
            Next: Forms<ArrowRight className="w-3.5 h-3.5" />
          </button>
        )}
        {!done && (
          <button type="button" className={`${s.primary} !h-9`} style={{ background: '#15803d' }} disabled={!!busy} onClick={() => onDone(missing)} title="Mark this LLP as done and close it">
            <CheckCircle2 className="w-3.5 h-3.5" />Close
          </button>
        )}
      </div>
    </div>
  );
}
