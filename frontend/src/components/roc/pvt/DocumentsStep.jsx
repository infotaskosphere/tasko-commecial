// Steps 3 and 4: the papers of each form on its own tab. “Documents” are signed and kept or attached; “Forms” are the
// drafts of what is filled in on the MCA portal. Top: the papers. Below: the page and what is still to fill; then the buttons.
import React, { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, CheckCircle2, ChevronLeft, FileArchive, FileText, Loader2, Pencil, Printer } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import ROCAnnualTab from '../ROCAnnualTab.jsx';
import PagePreview from '../PagePreview';
import SidePanel from './SidePanel';
import ProofPopup from './ProofPopup';
import { applyFix, retype, wrongOn, yellow } from './proofFix';
import RelatedPopup from './RelatedPopup';
import DownloadAll from './DownloadAll';
import { agmYear, auditorDue, firstYear, needsMgt8, signedLate, smallCompany } from './applies';
import { blobError, errMsg } from '../AnnualDocsTab';
import { NAVY, styles } from './ui';
import { mayRoc } from '../parts';
import { useAuth } from '@/contexts/AuthContext';

const BASE = '/roc-sphere/compliance';
const TABS = [
  { id: 'adt', label: 'ADT documents', docs: ['consent_request', 'auditor_consent', 'auditor_certificate', 'resolution', 'intimation', 'adt1_form'] },
  { id: 'aoc4', label: 'AOC-4 documents', docs: ['directors_report', 'aoc2', 'aoc4_form', 'aoc2_form', 'audit_extract', 'board_extract'] },
  { id: 'mgt', label: 'MGT-7 / MGT-7A documents', docs: ['list_shareholders', 'list_directors', 'agm_attendance', 'bm_attendance', 'mgt7a_form', 'mgt7_form', 'mgt8_form'] },
  { id: 'disclosures', label: 'MBP-1 / Director interests', docs: ['mbp1', 'interest_list'] },
];
// Forms are what gets filled in on the MCA portal (the drafts of the e-forms). Everything else is a
// document: it is downloaded, signed and kept or attached. The two are listed and downloaded apart.
const DRAFTS = { adt1_form: 'ADT-1', mgt7a_form: 'MGT-7A', mgt7_form: 'MGT-7', mgt8_form: 'MGT-8', aoc4_form: 'AOC-4', aoc2_form: 'AOC-2', audit_extract: 'Auditor’s report extract', board_extract: 'Board’s report extract' };
const isForm = (key) => key in DRAFTS;

export default function DocumentsStep({ what = 'documents', section, company, companies, form, setForm, catalog, edited, onTouch, isDark, savedCertifier, onCertifier, done, onDone, onNext }) {
  const s = styles(isDark);
  const { user } = useAuth();
  const canPrint = mayRoc(user, section, 'print');
  const [picked, setTab] = useState('adt');
  const [kind, setKind] = useState('');                  // '' = chosen from the company's size
  const [checks, setChecks] = useState(false);
  const [options, setOptions] = useState({ paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 });
  const [docs, setDocs] = useState([]);
  const [marks, setMarks] = useState([]);                // wrong entries on the pages, highlighted yellow
  const [missing, setMissing] = useState([]);
  const [warnings, setWarnings] = useState([]);
  const [, redraw] = useState(0);
  const [proof, setProof] = useState(null);              // { findings, pages, job: { action, list, go, documents }, checking }
  const [recheck, setRecheck] = useState(null);          // the job to proofread again once a correction is in
  const [mark, setMark] = useState(null);                // words to show on a page: { doc, find }
  const [jump, setJump] = useState(null);                // a section to open on the right: { tab, section }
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

  const companyType = section === 's8' ? 'section_8' : company.category === 'public' ? 'public' : 'private';
  const first = firstYear(form.details?.date_of_incorporation || company.date_of_incorporation, form.fy_start);
  const { small, why } = smallCompany({ companyType, name: form.name, first, members: form.members,
    capital: form.details?.paid_up_capital || company.paid_up_capital, turnoverBefore: form.previous?.revenue,
    turnover: form.figures.revenue || company.last_year_turnover });
  const annual = companyType !== 'private' ? 'MGT-7' : kind || (small ? 'MGT-7A' : 'MGT-7');
  const mgt8 = needsMgt8({ capital: form.details?.paid_up_capital || company.paid_up_capital, turnover: form.figures.revenue || company.last_year_turnover, asked: form.aoc?.certify_mgt7 });
  // ADT-1 and its papers: only when an auditor is appointed at this AGM
  const year = agmYear(form.agm_date, form.fy_start);
  const since = Number(form.auditor_since || company.auditor_since || 0);
  const appointing = auditorDue({ since, year, first, override: form.appointing });
  const unasked = !first && !since && form.appointing === undefined;
  const setAppointing = (v) => { onTouch(); setForm((f) => ({ ...f, appointing: v })); };
  const setSince = (v) => {
    onTouch();
    setForm((f) => ({ ...f, auditor_since: v, appointing: undefined }));
    if (v) api.put(`${BASE}/companies/${company.id}/auditor-since`, { year: Number(v) }, { _silent: true })
      .catch(() => toast.error('The year could not be remembered for next time.'));
  };
  const notDue = `ADT-1 is not due this year: the present auditor${since ? `, appointed at the AGM of ${since},` : ''} continues${since ? ` till the AGM of ${since + 5}` : ''}.`;
  // a Section 8 company also files the shorter AGM notice (with AOC-4) and a professional's declaration (with MGT-7);
  // any company whose audit report is signed late needs the shorter notice too (a first AGM has till 31 December)
  const late = signedLate(form.details?.signed_on, form.fy_start, first);
  const extra = { aoc4: companyType === 'section_8' || late ? 'agm_notice' : '', mgt: companyType === 'section_8' ? 's8_declaration' : '' };
  const tabs = TABS.map((t) => (extra[t.id] ? { ...t, docs: [...t.docs.slice(0, 1), extra[t.id], ...t.docs.slice(1)] } : t))
    .map((t) => (companyType !== 'private' && t.id === 'mgt' ? { ...t, label: 'MGT-7 documents' } : t));
  // this step's kind only, and of the two annual returns the one this company files
  const ofStep = (key) => isForm(key) === (what === 'forms') && (key !== 'mgt7a_form' || annual === 'MGT-7A') && (key !== 'mgt7_form' || annual === 'MGT-7') && (key !== 'mgt8_form' || mgt8);
  const here = tabs.filter((t) => t.docs.some(ofStep));
  const tab = here.some((t) => t.id === picked) ? picked : 'adt';
  const spec = tabs.find((t) => t.id === tab);
  const wanted = tab === 'adt' && !appointing ? [] : spec.docs.filter(ofStep);
  const label = (t) => (what === 'forms' ? t.label.replace(/ documents$/, ' forms').replace(/^ADT forms$/, 'ADT-1 forms') : t.label);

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
        setDocs([...(data.documents || [])].sort((a, b) => order(a) - order(b))); setMissing(data.missing || []); setWarnings(data.warnings || []); setMarks(data.marks || []); setError('');
      } catch (e) {
        if (n === seq.current) setError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 400);
    return () => clearTimeout(id);
  }, [form, tab, what, appointing, unasked, annual, savedCertifier, late]); // eslint-disable-line react-hooks/exhaustive-deps

  // on reaching the AOC-4 papers, ask about each related party transaction not yet answered
  useEffect(() => {
    const first = (form.related || []).findIndex((r) => r.answered === false);
    if (tab === 'aoc4' && first >= 0 && !asked.current) { asked.current = true; setAsking(first); }
  }, [tab, form.related]);

  const name = (d) => d.title.replace(/^\d+\.\s*/, '');
  const listed = docs.filter((d) => wanted.includes(d.key.replace(/_\d+$/, '')));      // never the other step's, while it loads
  const current = listed.find((d) => d.key === shown) || listed[0];
  const pagesOf = (list) => {
    const live = editing && editor.current ? editor.current.getPages() : [];
    return list.map((d) => ({ key: d.key, title: name(d), html: live.find((p) => p.key === d.key)?.html ?? edited.current[d.key] ?? d.html,
      ...(d.options ? { options: d.options } : {}),           // a draft MCA form brings its own page set-up
      ...(d.folder ? { folder: d.folder } : {}) }));
  };
  const title = `${label(spec)} - ${form.name || 'Company'}`;

  // typed once for the firm; papers saved before it was typed take it from there
  const certifier = form.certifier?.typed || form.certifier?.name ? form.certifier : savedCertifier || form.certifier || {};
  const details = (documents = wanted) => ({ ...form, certifier, documents, meeting_count: (form.meeting_dates || []).length, details: { ...form.details, form: annual, company_type: companyType },
    appointing, auditor_since: since ? String(since) : '', auditor_unasked: unasked });
  // every way out (PDF, Word, zip, print) is proofread first; a clean set goes straight on
  const read = async (body, pages) => (await api.post(`${BASE}/proofread`, { data: body, pages }, { _silent: true })).data.findings;
  const unread = (e) => toast.error(errMsg(e, 'The papers could not be proofread, so nothing was made. Please try again.'));
  const proofThen = async (action, list, go, documents = wanted) => {
    if (!list.length || busy) return;
    setBusy('proof');
    const pages = pagesOf(list);
    let findings = null;
    try { findings = await read(details(documents), pages); } catch (e) { unread(e); }
    setBusy('');
    if (!findings) return;                                   // nothing leaves unread
    if (findings.length) { setProof({ findings, pages, job: { action, list, go, documents } }); return; }
    toast.success('Proofread: nothing to correct.');
    go(pages);
  };
  // a correction made in the pop-up: the pages are written again from it and proofread again
  const correct = (finding, values) => {
    const next = applyFix(form, finding.fix, values);
    if (finding.fix.kind === 'figures') edited.current = retype(edited.current, finding.fix, next);
    onTouch();
    setForm((f) => applyFix(f, finding.fix, values));
    setEditing(false);
    setProof((p) => p && { ...p, checking: true });
    setRecheck(proof.job);
  };
  useEffect(() => {
    if (!recheck) return;
    const job = recheck;
    setRecheck(null);
    (async () => {
      try {
        const body = details(job.documents);
        const { data } = await api.post(`${BASE}/preview`, body, { _silent: true });
        const list = job.list.map((d) => ({ ...(data.documents.find((x) => x.key === d.key) || d), folder: d.folder }));
        const pages = pagesOf(list);
        const findings = await read(body, pages);
        setProof((p) => p && { findings, pages, job: { ...job, list } });
      } catch (e) { unread(e); setProof(null); }
    })();
  }, [recheck]); // eslint-disable-line react-hooks/exhaustive-deps
  // a point that is settled on the screen behind: go to its page, its section or its questions
  const goTo = (finding) => {
    setProof(null); setEditing(false);
    const open = (id) => { if (id !== tab) { setTab(id); setShown(''); setDocs([]); } };
    if (finding.fix?.kind === 'related') { open('aoc4'); setAsking(Math.max(0, (form.related || []).findIndex((r) => r.answered === false))); return; }
    if (finding.fix?.kind === 'section') { open(finding.fix.tab); setJump({ ...finding.fix }); return; }
    const at = tabs.find((t) => t.docs.includes(String(finding.doc).replace(/_\d+$/, '')));
    if (at) open(at.id);
    setShown(finding.doc);
    setMark({ doc: finding.doc, find: finding.find });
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
  const exportAs = (format, list) => proofThen('downloading', list, (pages) => download(format, list, pages));
  const print = (list) => proofThen('printing', list, (pages) => {
    api.post('/document-log/printed', { module: 'ROC Sphere', company: form.name || '', documents: pages.map((p) => p.title) }, { _silent: true }).catch(() => {});
    printPages(pages.map((p) => (p.options ? { html: yellow(p.html), options: p.options } : yellow(p.html))), options, title);
  });
  // every form together: the ticked papers in one ZIP, a folder for each form
  const everything = () => tabs.filter((t) => t.id !== 'adt' || appointing).flatMap((t) => t.docs).filter(ofStep);
  const folders = { adt: 'ADT-1', aoc4: 'AOC-4', mgt: annual, disclosures: 'MBP-1' };
  const openAll = async () => {                          // the documents, or the forms: whichever step is open
    const n = {};
    setAll({ loading: true, docs: [], missing: [], n });
    try {
      const { data } = await api.post(`${BASE}/preview`, details(everything()), { _silent: true });
      setAll((x) => (x?.n === n ? { ...x, loading: false, docs: data.documents || [], missing: data.missing || [] } : x));
    } catch (e) {
      setAll(null);
      toast.error(errMsg(e, 'The documents could not be prepared just now. Please try again.'));
    }
  };
  const groups = here.map((t) => ({ label: what === 'forms' ? `${folders[t.id]} forms` : t.label, folder: folders[t.id],
    docs: (all?.docs || []).filter((d) => t.docs.includes(d.key.replace(/_\d+$/, '')))
      .sort((a, b) => t.docs.indexOf(a.key.replace(/_\d+$/, '')) - t.docs.indexOf(b.key.replace(/_\d+$/, ''))) })).filter((g) => g.docs.length);
  const downloadAll = (list, files) => {
    setAll(null);
    // proofread for the papers chosen, not for those left out
    proofThen('downloading', list, (pages) => download('zip', list, pages, `${form.name} ${what === 'forms' ? 'MCA forms' : 'documents'}`, files), [...new Set(list.map((d) => d.key.replace(/_\d+$/, '')))]);
  };
  const popup = proof && (
    <ProofPopup findings={proof.findings} action={proof.job.action} form={form} checking={!!proof.checking} isDark={isDark} onFix={() => setProof(null)}
      onApply={correct} onShow={goTo} onContinue={() => {
        const { job, pages, findings } = proof;
        setProof(null);
        // going ahead with points open: the wrong entries leave highlighted yellow
        job.go(findings.length ? pages.map((p) => ({ ...p, html: yellow(p.html, wrongOn(findings, p.key)) })) : pages);
      }} />
  );

  const note = (t) => <div className="border px-2.5 py-1.5 text-[11.5px] border-amber-300 bg-amber-50 text-amber-900">{t}</div>;

  if (checks) {
    return (
      <div className="space-y-2">
        <button type="button" className={s.btn} onClick={() => setChecks(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to AOC-4 {what}</button>
        <ROCAnnualTab company={company} isDark={isDark} text={s.text} muted={s.muted} />
      </div>
    );
  }
  if (editing) {
    return (
      <div className="space-y-2 pb-6">
        {popup}
        <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to {label(spec)}</button>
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
        <DownloadAll what={what} groups={groups} skipped={skipped || []} setSkipped={setSkipped} missing={all.missing} loading={all.loading} busy={busy}
          onClose={() => setAll(null)} onDownload={downloadAll} isDark={isDark} />
      )}
      {asking !== null && (
        <RelatedPopup rows={form.related || []} start={asking} approval={form.related_approval} isDark={isDark}
          onSave={(related) => { onTouch(); setForm((f) => ({ ...f, related })); }} onClose={() => setAsking(null)} />
      )}
      <div className={`flex flex-wrap gap-1 border p-1.5 ${s.card}`} role="tablist" aria-label="Forms">
        {here.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} onClick={() => { setTab(t.id); setShown(''); setDocs([]); }}
            className={`flex-1 h-8 px-2 text-[12px] font-semibold border ${tab === t.id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
            style={tab === t.id ? { background: NAVY } : undefined}>{label(t)}</button>
        ))}
      </div>
      <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_260px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[minmax(0,1fr)_320px] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
        <div className={`min-w-0 lg:col-span-2 flex flex-wrap items-center border ${s.card}`}>
          {listed.map((d) => (
            <button key={d.key} type="button" onClick={() => setShown(d.key)} aria-current={current?.key === d.key ? 'true' : undefined}
              className={`text-left px-2.5 py-2 text-[12px] border-l-4 ${s.text} ${current?.key === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
              style={current?.key === d.key ? { borderLeftColor: NAVY } : undefined}>{DRAFTS[d.key] || name(d)}</button>
          ))}
          {!listed.length && <p className={`p-2.5 text-[12px] ${s.muted}`}>{tab === 'adt' && !appointing ? notDue : loading ? 'Preparing…' : `No ${what} for this year.`}</p>}
        </div>

        <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
          <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
            <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{current ? (DRAFTS[current.key] ? `${DRAFTS[current.key]} · draft` : name(current)) : ''}</span>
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
            {current ? <PagePreview html={edited.current[current.key] ?? current.html} options={current.options || options} mark={mark?.doc === current.key ? mark : null} wrong={wrongOn(marks, current.key)} /> : (
              <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : tab === 'adt' && !appointing ? 'No ADT-1 this year.' : 'Nothing to show.'}</div>
            )}
          </div>
        </div>

        <div className={`min-h-0 overflow-auto border p-2 space-y-2 ${s.card}`}>
          {what !== 'forms' && tab === 'aoc4' && late && note(`The audit report is dated after ${first ? '5 December' : '4 September'}, so a shorter notice of AGM is prepared with these papers.`)}
          {missing.length > 0 && note(`Still needed: ${missing.join('; ')}.`)}
          {warnings.map((w) => <React.Fragment key={w}>{note(w)}</React.Fragment>)}
          <SidePanel forms={what === 'forms'} tab={tab} form={form} setForm={(f) => { onTouch(); setForm(f); }} company={company} companies={companies} annual={annual} small={small} companyType={companyType} setKind={setKind}
            certifier={certifier} onCertifier={onCertifier} jump={jump}
            appointing={appointing} setAppointing={setAppointing} since={since} setSince={setSince} agmYear={year} firstYear={first} unasked={unasked} why={why} mgt8={mgt8} onChecks={() => setChecks(true)} onAsk={setAsking} isDark={isDark} />
        </div>
      </div>
      <div className={`grid gap-2 border p-2 sm:grid-flow-col sm:auto-cols-fr ${s.card}`}>
        <button type="button" className={`${s.primary} !h-9`} style={{ background: NAVY }} disabled={!!busy || !!all} onClick={openAll}>
          <FileArchive className="w-3.5 h-3.5" />{what === 'forms' ? 'Download Forms' : 'Download Documents'}
        </button>
        {what !== 'forms' && (
          <button type="button" className={`${s.btn} !h-9 justify-center`} style={{ borderColor: NAVY }} disabled={!!busy || !!all} onClick={onNext}>
            Next: Forms<ArrowRight className="w-3.5 h-3.5" />
          </button>
        )}
        {!done && (
          <button type="button" className={`${s.primary} !h-9`} style={{ background: '#15803d' }} disabled={!!busy} onClick={() => onDone(missing)} title="Mark this company as done and close it">
            <CheckCircle2 className="w-3.5 h-3.5" />Close
          </button>
        )}
      </div>
    </div>
  );
}
