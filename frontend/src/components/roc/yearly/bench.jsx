// The meeting documents of ROC Yearly Compliance, laid out as the annual filing papers are: the kinds of paper on top,
// the papers under them, then the page (Edit, Print, PDF, Word) with the details printed on it beside it.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Check, ChevronLeft, FileArchive, FileText, Loader2, Pencil, Printer, Save } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import PagePreview from '../PagePreview';
import { blobError } from '../AnnualDocsTab';
import { NAVY, styles } from '../pvt/ui';
import FormatForm, { FORMATS } from './FormatForm';
import DownloadAll from '../pvt/DownloadAll';
import { keepDraft, paperOf, saveDraft } from './session';
import './yearly.css';

/** A form reports what it would download: `payload` for the preview, `generate` for the Word button and, when there
 *  is a paper that follows, `next` ({ label, go }) for the button under the page. */
export function useBenchDraft(report, path, payload, generate, busy, next) {
  const latest = useRef(generate);
  latest.current = generate;
  const after = useRef(next);
  after.current = next;
  const key = JSON.stringify(payload);
  const label = next?.label || '';
  useEffect(() => {
    report?.({ path, key, busy, label, generate: (extra) => latest.current(extra), next: () => after.current?.go() });
  }, [report, path, key, busy, label]);
  useEffect(() => () => report?.({ path, gone: true }), [report, path]);
}

// pages changed by hand, kept while the app is open so that moving to another tab does not lose them
const EDITED = new Map();
const MEETING = 'Meeting documents';
const TYPED = { paper: 'A4', landscape: false, page_numbers: false, base_font: 'Times New Roman', base_size: 12 };
// the resolutions are laid out as those of the annual filing papers are; the other papers keep their typed format
const pageOf = (slug, isFormat) => (slug === 'board-resolution' || slug === 'general-resolution'
  ? { ...TYPED, margins: 'normal', base_font: DEFAULT_FONT, base_size: 11 }
  : { ...TYPED, margins: isFormat ? 'moderate' : 'normal' });
const slugOf = (key) => (key === 'resolution' ? 'board-resolution' : key);
const sheetId = (r) => (r ? r.path + r.key : '');
const PREVIEW = { params: { preview: true }, responseType: 'text', _silent: true, readOnly: true };
// details asked for in the "Still needed" line, where the paper takes them
const NEEDED = { meeting_date: 'meeting date', meeting_time: 'time', venue: 'venue', chairman: 'chairman' };

export default function MeetingWorkbench({ company, docs, tab, onTab, isDark, children }) {
  const s = styles(isDark);
  const [reports, setReports] = useState({});          // what each mounted form would download, paper by paper
  const [extra, setExtra] = useState('');
  const [page, setPage] = useState({ path: '', html: '', error: '' });
  const [sheets, setSheets] = useState({});            // the other papers, for the editor and Download Documents
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editKey, setEditKey] = useState('');          // the paper open in the editor
  const [picking, setPicking] = useState(false);       // the Download Documents list
  const [skipped, setSkipped] = useState([]);
  const [busy, setBusy] = useState('');
  const [chosen, setChosen] = useState({});            // page setup changed in the editor, paper by paper
  const [, redraw] = useState(0);
  const [stamp, setStamp] = useState(0);               // bumped to fill the meeting document again after a save
  const editor = useRef(null);
  const asked = useRef({});
  const report = useCallback((d) => setReports((all) => {
    const paper = d.path.split('/').pop();
    const next = { ...all };
    if (d.gone) delete next[paper]; else next[paper] = d;
    return next;
  }), []);
  const llp = company.category === 'llp';
  const formats = FORMATS.filter((f) => !llp || f.llp);
  const spec = formats.find((f) => f.key === extra);
  const isFormat = (paper) => formats.some((f) => f.key === paper);
  const slug = spec ? spec.key : slugOf(tab);
  const main = reports[slugOf(tab)];
  const mine = reports[slug];
  // what the other papers are first filled from (the board resolution names no meeting type: it is a board meeting)
  const seed = main ? { meeting_type: 'board', ...JSON.parse(main.key) } : {};
  const idOf = (paper) => `${company.id}/${paper}`;
  const optionsFor = (paper) => chosen[paper] || pageOf(paper, isFormat(paper));

  // what is typed stays on its paper while the app is open
  useEffect(() => {
    if (mine) keepDraft(company.id, paperOf(slug), JSON.parse(mine.key));
  }, [mine?.path, mine?.key]);

  useEffect(() => {
    if (!mine) return undefined;
    let on = true;
    setLoading(true);
    const wait = setTimeout(() => {
      api.post(mine.path, JSON.parse(mine.key), PREVIEW)
        .then(({ data }) => on && setPage({ path: mine.path, html: data, error: '' }))
        .catch(() => on && setPage({ path: mine.path, html: '', error: 'The page could not be shown just now. The Word button still works.' }))
        .finally(() => on && setLoading(false));
    }, 600);
    return () => { on = false; clearTimeout(wait); };
  }, [mine?.path, mine?.key]);

  const shown = page.path === mine?.path ? page : null;
  const label = spec?.label || docs.find((d) => d.key === tab)?.label || '';
  const active = spec ? spec.key : tab;
  const combined = !spec && tab === 'resolution';
  const byHand = EDITED.get(idOf(slug));
  const html = byHand ?? shown?.html ?? '';
  const options = optionsFor(slug);

  // the kinds of paper on top, and the papers of the kind that is open under them
  const groups = [MEETING, ...new Set(formats.map((f) => f.group))];
  const group = spec ? spec.group : MEETING;
  const papers = spec ? formats.filter((f) => f.group === group) : docs;
  const choose = (key) => {
    if (docs.some((d) => d.key === key)) { setExtra(''); onTab(key); } else setExtra(key);
  };
  const openGroup = (g) => { if (g !== group) choose(g === MEETING ? tab : formats.find((f) => f.group === g).key); };

  // every paper there is, by kind; the editor takes the open kind, Download Documents all of them
  const kinds = groups.map((g) => ({
    group: g,
    papers: (g === MEETING ? docs : formats.filter((f) => f.group === g)).map((d) => ({ key: d.key, slug: slugOf(d.key), label: d.label })),
  }));
  const kind = kinds.find((k) => k.group === group).papers;
  const need = picking ? kinds.flatMap((k) => k.papers) : editing ? kind : [];
  // their forms are filled out of sight (from what was saved and typed), so that their pages can be made
  const others = need.filter((p) => p.slug !== slugOf(tab) && p.slug !== spec?.key);

  useEffect(() => {
    if (!need.length) { asked.current = {}; return; }
    need.forEach(({ slug: paper }) => {
      const r = reports[paper];
      const id = sheetId(r);
      if (!r || paper === slug || asked.current[paper] === id) return;
      asked.current[paper] = id;
      const put = (text) => setSheets((all) => ({ ...all, [paper]: { id, html: text } }));
      api.post(r.path, JSON.parse(r.key), PREVIEW).then(({ data }) => put(data)).catch(() => put(''));
    });
  }, [need.map((p) => p.slug).join(), reports, slug]);

  const waiting = need.some((p) => (p.slug === slug ? !shown : !reports[p.slug] || sheets[p.slug]?.id !== sheetId(reports[p.slug])));
  const madeHtml = (paper) => (paper === slug ? shown?.html : sheets[paper]?.html) || '';
  const htmlOf = (paper) => EDITED.get(idOf(paper)) ?? madeHtml(paper);
  const edits = () => editing && editor.current;
  const pageNow = (paper) => (edits() && editor.current.getPages().find((p) => p.key === paper)?.html) || htmlOf(paper);
  const handMade = (paper) => EDITED.has(idOf(paper)) || !!(edits() && editor.current.isEdited(paper));

  const inEditor = kind.map((p) => ({ key: p.slug, title: p.label, html: madeHtml(p.slug) || EDITED.get(idOf(p.slug)) || '' })).filter((d) => d.html);
  const listed = useMemo(() => inEditor, [JSON.stringify(inEditor)]);
  const at = editing && editKey ? editKey : slug;

  // Save, Next and Download hand what is filled here to the other meeting papers
  const remember = (paper = slug) => {
    const r = reports[paper];
    if (!r) return;
    saveDraft(company.id, paperOf(paper), JSON.parse(r.key));
    if (isFormat(paper)) setStamp((n) => n + 1);
  };
  const save = () => { remember(); toast.success('Saved. The other meeting papers are filled with these details.'); };
  const openEditor = () => { remember(); setEditKey(slug); setEditing(true); };

  // Word goes through the meeting's own download, so the meeting is recorded and the paper filed; an edited page is
  // sent with it, and that is what gets written into the file
  const word = (paper) => {
    const r = reports[paper];
    if (!r || r.busy) return;
    remember(paper);
    const sent = (p) => ({ edited_html: pageNow(p), edited_options: optionsFor(p) });
    const own = handMade(paper) || chosen[paper] ? sent(paper) : {};
    r.generate(paper === 'board-resolution' && handMade('minutes') ? { ...own, minutes: sent('minutes') } : own);
  };
  const fetchFile = async (body, params, fallback) => {
    setBusy(params.format);
    try {
      const { data, headers } = await api.post('/roc-sphere/compliance/download', body, { params, responseType: 'blob', timeout: 300000, _silent: true });
      downloadBlob(data, filenameFromDisposition(headers?.['content-disposition'], fallback));
      toast.success('Downloaded.');
    } catch (e) { toast.error(await blobError(e, 'The file could not be made. Please try again.')); }
    setBusy('');
  };
  const sheetOf = (paper, title, more) => ({ key: `meeting_${paper}`, title, html: pageNow(paper), options: optionsFor(paper), ...more });
  const pdf = (list) => fetchFile({ pages: list.map((p) => sheetOf(p.key, p.title)), options: optionsFor(list[0].key), company: company.company_name, name: company.company_name },
    { format: 'pdf' }, `${list.length === 1 ? list[0].title : 'Meeting papers'}.pdf`);
  const print = (list) => {
    api.post('/document-log/printed', { module: 'ROC Sphere', company: company.company_name || '', documents: list.map((p) => p.title) }, { _silent: true }).catch(() => {});
    const pages = list.map((p) => { const o = optionsFor(p.key); return `<div style="font-family:'${o.base_font}',Caladea,serif;font-size:${o.base_size}pt">${pageNow(p.key)}</div>`; });
    printPages(pages, optionsFor(list[0].key), `${list.length === 1 ? list[0].title : group} - ${company.company_name || 'Company'}`);
  };
  const downloadAll = (list, files) => {
    const minutes = reports.minutes ? JSON.parse(reports.minutes.key) : {};
    const pages = list.map((d) => sheetOf(d.key, d.title, { folder: d.folder, ...(d.key === 'minutes' ? { first_page: Number(minutes.first_page) || 1 } : {}) }));
    setPicking(false);
    fetchFile({ pages, options: TYPED, company: company.company_name, name: company.company_name }, { format: 'zip', files }, 'Meeting papers.zip');
  };
  const dialogGroups = kinds.map((k) => ({ label: k.group, folder: k.group, docs: k.papers.filter((p) => htmlOf(p.slug)).map((p) => ({ key: p.slug, title: p.label })) }))
    .filter((g) => g.docs.length);

  // what is still to be filled, as on the annual filing papers
  const still = () => {
    if (!mine) return [];
    const typed = JSON.parse(mine.key);
    const names = spec && !spec.meeting ? [] : Object.entries(NEEDED).filter(([k]) => k in typed && !String(typed[k] || '').trim()).map(([, n]) => n);
    const blanks = (html.match(/(?<!_)_{10}(?!_)/g) || []).length;
    if (blanks) names.push(`${blanks} blank ${blanks === 1 ? 'place' : 'places'} on the page (highlighted yellow)`);
    return names;
  };
  const missing = still();

  const ready = !!html && !loading;
  const wordButton = (paper, text) => (
    <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!reports[paper] || reports[paper].busy} onClick={() => word(paper)}>
      {reports[paper]?.busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}{text}
    </button>
  );
  const printButton = (list, text, off) => <button type="button" className={s.btn} disabled={off} onClick={() => print(list)}><Printer className="w-3.5 h-3.5" />{text}</button>;
  const pdfButton = (list, text, off) => (
    <button type="button" className={s.btn} disabled={off || !!busy} onClick={() => pdf(list)}>
      {busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}{text}
    </button>
  );
  const open = [{ key: slug, title: label }];

  return (
    <>
      {editing && (
        <div className="space-y-2 pb-6">
          <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to {group}</button>
          <WordEditor ref={editor} docs={listed} initialActive={slug} onActive={setEditKey}
            initialEdited={Object.fromEntries(kind.filter((p) => EDITED.has(idOf(p.slug))).map((p) => [p.slug, EDITED.get(idOf(p.slug))]))}
            onEditedChange={(m) => {
              kind.forEach((p) => { if (m[p.slug] === undefined) EDITED.delete(idOf(p.slug)); else EDITED.set(idOf(p.slug), m[p.slug]); });
              redraw((n) => n + 1);
            }}
            options={optionsFor(at)} onOptions={(o) => setChosen((c) => ({ ...c, [at]: o }))}
            actions={<>
              <button type="button" className={s.primary} style={{ background: '#16a34a' }} onClick={() => { setEditing(false); toast.success('Your changes are saved.'); }}><Check className="w-3.5 h-3.5" />Save and continue</button>
              {waiting && <Loader2 className={`w-4 h-4 animate-spin ${s.muted}`} aria-label="Preparing the other papers" />}
              {printButton(listed, 'Print all', waiting || !listed.length)}
              {pdfButton(listed, 'PDF (all)', waiting || !listed.length)}
              {wordButton(at, at === 'board-resolution' ? 'Word (with Minutes)' : 'Word')}
            </>} />
        </div>
      )}

      {picking && (
        <DownloadAll what="documents" groups={dialogGroups} skipped={skipped} setSkipped={setSkipped} loading={waiting} busy={busy} isDark={isDark}
          folders="one folder for each kind of paper" note="The ZIP does not record the meeting. To record it, use Word on the resolution or the minutes."
          onClose={() => setPicking(false)} onDownload={downloadAll} />
      )}
      {others.map((p) => (
        <div key={p.slug} className="hidden" aria-hidden="true">
          {isFormat(p.slug)
            ? <FormatForm spec={formats.find((f) => f.key === p.slug)} company={company} seed={seed} report={report} isDark={isDark} />
            : children(report, p.key)}
        </div>
      ))}

      {/* kept in place while editing, so nothing typed on the right is lost */}
      <div className={editing ? 'hidden' : 'space-y-2'}>
        <div className={`flex flex-wrap gap-1 border p-1.5 ${s.card}`} role="tablist" aria-label="Kinds of paper">
          {groups.map((g) => (
            <button key={g} type="button" role="tab" aria-selected={group === g} onClick={() => openGroup(g)}
              className={`flex-1 whitespace-nowrap h-8 px-2 text-[12px] font-semibold border ${group === g ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
              style={group === g ? { background: NAVY } : undefined}>{g}</button>
          ))}
        </div>
        <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_260px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[minmax(0,1fr)_320px] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
          <div className={`min-w-0 lg:col-span-2 flex flex-wrap items-center border ${s.card}`} role="group" aria-label={group}>
            {papers.map((d) => (
              <button key={d.key} type="button" onClick={() => choose(d.key)} aria-current={active === d.key ? 'true' : undefined}
                className={`text-left px-2.5 py-2 text-[12px] border-l-4 ${s.text} ${active === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
                style={active === d.key ? { borderLeftColor: NAVY } : undefined}>{d.label}</button>
            ))}
          </div>

          <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
            <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
              <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{label}</span>
              {loading && <Loader2 className={`w-3.5 h-3.5 animate-spin ${s.muted}`} aria-label="Updating the page" />}
              <button type="button" className={s.btn} disabled={!ready} onClick={openEditor}><Pencil className="w-3.5 h-3.5" />Edit</button>
              {printButton(open, 'Print', !ready)}{pdfButton(open, 'PDF', !ready)}{wordButton(slug, combined ? 'Word (with Minutes)' : 'Word')}
            </div>
            {byHand !== undefined && (
              <div className="flex flex-wrap items-center gap-2 border-b border-amber-300 bg-amber-50 text-amber-900 px-3 py-1.5 text-[12px]">
                <span className="mr-auto">You edited this page by hand, so changes on the right don’t show on it.</span>
                <button type="button" className="font-semibold underline" onClick={() => { EDITED.delete(idOf(slug)); redraw((n) => n + 1); }}>Use the details again</button>
              </div>
            )}
            {shown?.error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{shown.error}</div>}
            <div className="flex-1 min-h-0">
              {html ? <PagePreview html={html} options={options} /> : (
                <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
              )}
            </div>
          </div>

          <div className={`min-h-0 overflow-auto border p-2 roc-compact roc-bench-form ${s.card}`}>
            <div className={`sticky top-0 z-10 -m-2 mb-2 p-2 border-b ${s.card} ${s.line}`}>
              <button type="button" className={`${s.primary} w-full !h-9 justify-center`} style={{ background: '#15803d' }} disabled={!mine} onClick={save}
                title="Keep these details and fill the other meeting papers with them">
                <Save className="w-3.5 h-3.5" />Save
              </button>
            </div>
            {missing.length > 0 && <div className="border px-2.5 py-1.5 mb-2 text-[11.5px] border-amber-300 bg-amber-50 text-amber-900">Still needed: {missing.join('; ')}.</div>}
            <div key={stamp} className={spec ? 'hidden' : ''}>{children(report, tab)}</div>
            {spec && <FormatForm key={spec.key} spec={spec} company={company} seed={seed} report={report} isDark={isDark} />}
          </div>
        </div>
        <div className={`grid gap-2 border p-2 sm:grid-flow-col sm:auto-cols-fr ${s.card}`}>
          <button type="button" className={`${s.primary} !h-9`} style={{ background: NAVY }} disabled={!ready || picking || !!busy} onClick={() => { remember(); setPicking(true); }}>
            {busy === 'zip' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileArchive className="w-3.5 h-3.5" />}Download Documents
          </button>
          {!spec && mine?.label && (
            <button type="button" className={`${s.btn} !h-9 justify-center`} style={{ borderColor: NAVY }} onClick={() => { remember(); mine.next(); }}>
              Next: {mine.label}<ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>
    </>
  );
}
