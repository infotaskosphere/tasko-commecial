// Step 3: the papers of each form on its own tab. Left: the papers. Centre: the page. Right: what is still to fill.
import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeft, FileArchive, FileText, Loader2, Pencil, Plus, Printer, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import WordEditor, { DEFAULT_FONT, printPages } from '@/components/trademark/wordEditor/WordEditor';
import ROCAnnualTab from '../ROCAnnualTab.jsx';
import PagePreview from '../PagePreview';
import { FIGURE_LABELS, blobError, errMsg } from '../AnnualDocsTab';
import { NAVY, styles } from './ui';

const BASE = '/roc-sphere/compliance';
const TABS = [
  { id: 'adt', label: 'ADT documents', docs: ['consent_request', 'auditor_consent', 'auditor_certificate', 'resolution', 'intimation', 'adt1_sheet'] },
  { id: 'aoc4', label: 'AOC-4 documents', docs: ['directors_report', 'bm_attendance', 'aoc4_sheet'] },
  { id: 'mgt', label: 'MGT-7 / MGT-7A documents', docs: ['list_shareholders', 'list_directors', 'agm_attendance', 'bm_attendance', 'return_sheet'] },
];
const ATTACH = ['Financial statements', 'Audit report', 'Signed directors’ report', 'AOC-2, if there are related party contracts'];
const CRORE = 10000000;

export default function DocumentsStep({ company, form, setForm, catalog, edited, isDark }) {
  const s = styles(isDark);
  const [tab, setTab] = useState('adt');
  const [appointing, setAppointing] = useState(true);
  const [kind, setKind] = useState('');                  // '' = chosen from the company's size
  const [checks, setChecks] = useState(false);
  const [options, setOptions] = useState({ paper: 'A4', landscape: false, margins: 'normal', page_numbers: false, base_font: DEFAULT_FONT, base_size: 11 });
  const [docs, setDocs] = useState([]);
  const [missing, setMissing] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [shown, setShown] = useState('');
  const [editing, setEditing] = useState(false);
  const editor = useRef(null);
  const seq = useRef(0);

  const capital = Number(form.details?.paid_up_capital || company.paid_up_capital || 0);
  const turnover = Number(form.figures.revenue || company.last_year_turnover || 0);
  const small = capital <= 10 * CRORE && turnover <= 100 * CRORE;
  const annual = kind || (small ? 'MGT-7A' : 'MGT-7');
  const spec = TABS.find((t) => t.id === tab);
  const wanted = tab === 'adt' && !appointing ? [] : spec.docs;

  useEffect(() => {
    const n = ++seq.current;
    if (!wanted.length) { setDocs([]); setMissing([]); setLoading(false); return undefined; }
    setLoading(true);
    const id = setTimeout(async () => {
      try {
        const body = { ...form, documents: wanted, details: { ...form.details, form: annual } };
        const { data } = await api.post(`${BASE}/preview`, body, { _silent: true });
        if (n !== seq.current) return;
        // in the order listed on the left
        const order = (d) => wanted.indexOf(d.key.replace(/_\d+$/, ''));
        setDocs([...(data.documents || [])].sort((a, b) => order(a) - order(b))); setMissing(data.missing || []); setError('');
      } catch (e) {
        if (n === seq.current) setError(errMsg(e, 'The preview could not be made just now. Check your connection and try again.'));
      } finally { if (n === seq.current) setLoading(false); }
    }, 400);
    return () => clearTimeout(id);
  }, [form, tab, appointing, annual]); // eslint-disable-line react-hooks/exhaustive-deps

  const name = (d) => d.title.replace(/^\d+\.\s*/, '');
  const current = docs.find((d) => d.key === shown) || docs[0];
  const pagesOf = (list) => {
    const live = editing && editor.current ? editor.current.getPages() : [];
    return list.map((d) => ({ key: d.key, title: name(d), html: live.find((p) => p.key === d.key)?.html ?? edited.current[d.key] ?? d.html }));
  };
  const title = `${spec.label} - ${form.name || 'Company'}`;

  const exportAs = async (format, list) => {
    if (!list.length) return;
    if (missing.length) toast.warning(`Still needed, so check the blanks: ${missing.join('; ')}.`, { duration: 9000 });
    setBusy(format);
    try {
      const { data, headers } = await api.post(`${BASE}/download`, { pages: pagesOf(list), options, name: `${form.name} ${list.length === 1 ? name(list[0]) : spec.id.toUpperCase()}` },
        { params: { format }, responseType: 'blob', timeout: 120000, _silent: true });
      downloadBlob(data, filenameFromDisposition(headers?.['content-disposition'], `${title}.${format}`));
      toast.success('Downloaded.');
    } catch (e) { toast.error(await blobError(e, 'The file could not be made. Please try again.')); }
    setBusy('');
  };
  const print = (list) => printPages(pagesOf(list).map((p) => p.html), options, title);

  const set = (p) => setForm((f) => ({ ...f, ...p }));
  const field = (label, value, onChange, extra = {}) => (
    <label className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input className={s.input} value={value ?? ''} onChange={(e) => onChange(e.target.value)} {...extra} />
    </label>
  );
  const of = (key, label, extra) => field(label, form[key], (v) => set({ [key]: v }), extra);
  const auditor = (key, label, extra) => field(label, form.auditor[key], (v) => set({ auditor: { ...form.auditor, [key]: v } }), extra);
  const rows = (key, cols, blank, addLabel) => (
    <div className="space-y-1">
      {form[key].map((r, i) => (
        <div key={i} className="flex gap-1">
          {cols.map(([k, ph, cls]) => (
            <input key={k} className={`${s.input} ${cls || ''}`} value={k ? r[k] : r} placeholder={ph} aria-label={`${ph} ${i + 1}`} type={ph === 'Meeting date' ? 'date' : 'text'}
              onChange={(e) => set({ [key]: form[key].map((x, n) => (n === i ? (k ? { ...x, [k]: e.target.value } : e.target.value) : x)) })} />
          ))}
          <button type="button" className={`${s.btn} !px-1.5`} onClick={() => set({ [key]: form[key].filter((_, n) => n !== i) })} aria-label={`Remove ${addLabel} ${i + 1}`}><Trash2 className="w-3.5 h-3.5" /></button>
        </div>
      ))}
      <button type="button" className={s.btn} onClick={() => set({ [key]: [...form[key], blank] })}><Plus className="w-3.5 h-3.5" />Add {addLabel}</button>
    </div>
  );
  const head = (t) => <p className={`text-[11.5px] font-semibold pt-1 ${s.text}`}>{t}</p>;
  const signers = (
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
  );
  const signing = <div className="grid grid-cols-2 gap-2">{of('place', 'Place of signing')}{of('report_date', 'Signing date', { type: 'date' })}</div>;
  const meetings = <>{head('Board meetings held in the year')}{rows('meeting_dates', [['', 'Meeting date']], '', 'meeting')}</>;

  const note = (tone, t) => <div className={`border px-2.5 py-1.5 text-[11.5px] ${tone === 'green' ? 'border-emerald-300 bg-emerald-50 text-emerald-900' : 'border-amber-300 bg-amber-50 text-amber-900'}`}>{t}</div>;
  const fyNow = form.fy_start === 2025;

  const side = {
    adt: (
      <>
        <div className="flex gap-1" role="group" aria-label="Auditor appointment">
          {[[true, 'Appointed this AGM'], [false, 'Not this year']].map(([v, label]) => (
            <button key={label} type="button" aria-pressed={appointing === v} onClick={() => setAppointing(v)}
              className={`flex-1 h-7 text-[11.5px] font-semibold border ${appointing === v ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`} style={appointing === v ? { background: NAVY } : undefined}>{label}</button>
          ))}
        </div>
        {appointing ? (
          <>
            {note('amber', 'ADT-1 is due within 15 days of the AGM.')}
            <div className="grid grid-cols-2 gap-2">{of('agm_date', 'AGM date', { type: 'date' })}{of('agm_time', 'AGM time', { type: 'time' })}</div>
            {auditor('name', "Auditor's name")}
            <div className="grid grid-cols-2 gap-2">{auditor('mem_no', 'Membership no.')}{auditor('proceedings', 'Pending proceedings', { placeholder: 'NIL' })}</div>
            {auditor('address', "Auditor's address")}
            <div className="grid grid-cols-2 gap-2">{of('request_date', 'Consent request date', { type: 'date' })}{of('consent_date', 'Consent date', { type: 'date' })}</div>
            {of('auditor_bm_date', 'Board appointed auditor on', { type: 'date' })}
            {signers}{signing}
          </>
        ) : note('green', 'No ADT-1 and no appointment papers this year.')}
      </>
    ),
    aoc4: (
      <>
        {fyNow && note('green', 'FY 2025-26: no additional fee up to 31 Dec 2026 (MCA General Circular 05/2026).')}
        <div className={`border ${s.line} p-2`}>
          <p className={`text-[11.5px] font-semibold mb-1 ${s.text}`}>Attach to the form</p>
          {ATTACH.map((a) => <label key={a} className={`flex gap-1.5 items-start text-[11.5px] ${s.text}`}><input type="checkbox" className="mt-0.5" />{a}</label>)}
        </div>
        <button type="button" className={`${s.btn} w-full`} onClick={() => setChecks(true)}>Schedule III and report checks</button>
        {of('agm_date', 'AGM date', { type: 'date' })}
        {auditor('name', "Auditor's name")}
        <div className="grid grid-cols-2 gap-2">{auditor('mem_no', 'Membership no.')}{of('auditor_bm_date', 'Board appointed auditor on', { type: 'date' })}</div>
        {signers}{signing}{meetings}
        {head('Figures, in rupees')}
        <div className="grid grid-cols-2 gap-2">
          {FIGURE_LABELS.map(([k, label]) => <React.Fragment key={k}>{field(label, form.figures[k], (v) => set({ figures: { ...form.figures, [k]: v } }), { inputMode: 'decimal' })}</React.Fragment>)}
        </div>
      </>
    ),
    mgt: (
      <>
        <div className="flex gap-1" role="group" aria-label="Annual return form">
          {['MGT-7', 'MGT-7A'].map((v) => (
            <button key={v} type="button" aria-pressed={annual === v} onClick={() => setKind(v)}
              className={`flex-1 h-7 text-[11.5px] font-semibold border ${annual === v ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`} style={annual === v ? { background: NAVY } : undefined}>{v}</button>
          ))}
        </div>
        <p className={`text-[11px] ${s.muted}`}>{small ? 'A small company (capital up to ₹10 crore and turnover up to ₹100 crore) files MGT-7A.' : 'Above the small company limits, so MGT-7.'} A holding or subsidiary company is never small.</p>
        {fyNow && note('green', 'FY 2025-26: no additional fee up to 31 Jan 2027.')}
        {of('agm_date', 'AGM date', { type: 'date' })}
        {of('office', 'Registered office')}{of('email', 'Email')}
        {head('Directors')}{rows('people', [['name', 'Name'], ['din', 'DIN', '!w-28 !px-1.5']], { name: '', din: '', appointed: '', contribution: '' }, 'director')}
        {head('Shareholders')}{rows('members', [['name', 'Name'], ['shares', 'Shares', '!w-20']], { name: '', folio: '', shares: '' }, 'shareholder')}
        {of('face_value', 'Amount per share (Rs.)')}
        {signers}{signing}{meetings}
      </>
    ),
  };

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
        <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to {spec.label}</button>
        <WordEditor ref={editor} docs={docs} initialEdited={edited.current} onEditedChange={(m) => { edited.current = { ...edited.current, ...m }; }} options={options} onOptions={setOptions}
          actions={<>
            <button type="button" className={s.btn} onClick={() => print(docs)}><Printer className="w-3.5 h-3.5" />Print all</button>
            <button type="button" className={s.btn} disabled={!!busy} onClick={() => exportAs('pdf', docs)}><FileText className="w-3.5 h-3.5" />PDF</button>
            <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!!busy} onClick={() => exportAs('docx', docs)}><FileText className="w-3.5 h-3.5" />Word</button>
          </>} />
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className={`flex flex-wrap gap-1 border p-1.5 ${s.card}`} role="tablist" aria-label="Forms">
        {TABS.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} onClick={() => { setTab(t.id); setShown(''); setDocs([]); }}
            className={`flex-1 h-8 px-2 text-[12px] font-semibold border ${tab === t.id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
            style={tab === t.id ? { background: NAVY } : undefined}>{t.label}</button>
        ))}
      </div>
      <div className="grid gap-2 lg:grid-cols-[210px_minmax(0,1fr)_290px] lg:h-[calc(100vh-300px)] lg:min-h-[440px]">
        <div className={`flex flex-col min-h-0 border ${s.card}`}>
          <div className="flex-1 min-h-0 overflow-auto">
            {docs.map((d) => (
              <button key={d.key} type="button" onClick={() => setShown(d.key)} aria-current={current?.key === d.key ? 'true' : undefined}
                className={`w-full text-left px-2.5 py-2 text-[12px] border-b border-l-4 ${s.line} ${s.text} ${current?.key === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
                style={current?.key === d.key ? { borderLeftColor: NAVY } : undefined}>{name(d)}</button>
            ))}
            {!docs.length && <p className={`p-2.5 text-[12px] ${s.muted}`}>{loading ? 'Preparing…' : 'No papers for this year.'}</p>}
          </div>
          <div className="p-2">
            <button type="button" className={`${s.btn} w-full`} disabled={!!busy || !docs.length} onClick={() => exportAs('zip', docs)}>
              {busy === 'zip' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileArchive className="w-3.5 h-3.5" />}Download all (Word, zip)
            </button>
          </div>
        </div>

        <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
          <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
            <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{current ? name(current) : ''}</span>
            <button type="button" className={s.btn} disabled={!current} onClick={() => setEditing(true)}><Pencil className="w-3.5 h-3.5" />Edit</button>
            <button type="button" className={s.btn} disabled={!current} onClick={() => print([current])}><Printer className="w-3.5 h-3.5" />Print</button>
            <button type="button" className={s.btn} disabled={!!busy || !current} onClick={() => exportAs('pdf', [current])}>{busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}PDF</button>
            <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!!busy || !current} onClick={() => exportAs('docx', [current])}>{busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Word</button>
          </div>
          {error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{error}</div>}
          <div className="flex-1 min-h-0">
            {current ? <PagePreview html={edited.current[current.key] ?? current.html} options={options} /> : (
              <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
            )}
          </div>
        </div>

        <div className={`min-h-0 overflow-auto border p-2 space-y-2 ${s.card}`}>
          {missing.length > 0 && note('amber', `Still needed: ${missing.join('; ')}.`)}
          {side[tab]}
        </div>
      </div>
    </div>
  );
}
