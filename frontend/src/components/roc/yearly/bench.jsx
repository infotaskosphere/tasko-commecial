// The meeting documents of ROC Yearly Compliance, laid out as the annual filing papers are: the documents on the
// left, the page in the middle and the details that are printed on it on the right.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Loader2 } from 'lucide-react';
import api from '@/lib/api';
import PagePreview from '../PagePreview';
import { NAVY, styles } from '../pvt/ui';
import FormatForm, { FORMATS } from './FormatForm';
import './yearly.css';

/** A form reports what it would download: `payload` for the preview, `generate` for the Word button. */
export function useBenchDraft(report, path, payload, generate, busy) {
  const latest = useRef(generate);
  latest.current = generate;
  const key = JSON.stringify(payload);
  useEffect(() => {
    report?.({ path, key, busy, generate: () => latest.current() });
  }, [report, path, key, busy]);
}

const PAGE = { paper: 'A4', base_size: 12, base_font: 'Times New Roman' };

export default function MeetingWorkbench({ company, docs, tab, onTab, isDark, children }) {
  const s = styles(isDark);
  const [main, setMain] = useState(null);              // what the meeting document holds
  const [other, setOther] = useState(null);            // and the other paper, when one of those is open
  const [extra, setExtra] = useState('');
  const [page, setPage] = useState({ path: '', html: '', error: '' });
  const [loading, setLoading] = useState(false);
  const report = useCallback((d) => setMain(d), []);
  const reportOther = useCallback((d) => setOther(d), []);
  const llp = company.category === 'llp';
  const formats = FORMATS.filter((f) => !llp || f.llp);
  const spec = formats.find((f) => f.key === extra);
  const slug = spec ? spec.key : tab === 'resolution' ? 'board-resolution' : tab;
  const draft = spec ? other : main;
  const mine = draft?.path.endsWith(`/${slug}`) ? draft : null;

  useEffect(() => {
    if (!mine) return undefined;
    let on = true;
    setLoading(true);
    const wait = setTimeout(() => {
      api.post(mine.path, JSON.parse(mine.key), { params: { preview: true }, responseType: 'text', _silent: true, readOnly: true })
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
  const entry = (key, text, pick) => (
    <button key={key} type="button" onClick={pick} aria-current={active === key ? 'true' : undefined}
      className={`w-full text-left px-2.5 py-2 text-[12px] border-b border-l-4 ${s.line} ${s.text} ${active === key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
      style={active === key ? { borderLeftColor: NAVY } : undefined}>{text}</button>
  );

  // the list beside the page on a wide screen; on a laptop one box, so the page is not pushed down
  const choose = (key) => {
    if (docs.some((d) => d.key === key)) { setExtra(''); onTab(key); } else { setOther(null); setExtra(key); }
  };
  const groups = [...new Set(formats.map((f) => f.group))];

  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_300px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[200px_minmax(0,1fr)_340px] 2xl:grid-rows-[minmax(0,1fr)] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
      <label className={`flex items-center gap-2 p-2 border 2xl:hidden lg:col-span-2 ${s.card}`}>
        <span className={`text-[11.5px] shrink-0 ${s.muted}`}>Document</span>
        <select className={`flex-1 min-w-0 h-8 border px-2 text-[12.5px] ${s.line} ${s.text} bg-transparent`} value={active} onChange={(e) => choose(e.target.value)}>
          <optgroup label="Meeting documents">{docs.map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}</optgroup>
          {groups.map((g) => <optgroup key={g} label={g}>{formats.filter((f) => f.group === g).map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}</optgroup>)}
        </select>
      </label>
      <div className={`hidden 2xl:block min-h-0 overflow-auto border ${s.card}`} role="group" aria-label="Meeting documents">
        {docs.map((d) => entry(d.key, d.label, () => { setExtra(''); onTab(d.key); }))}
        {formats.map((f, i) => (
          <React.Fragment key={f.key}>
            {formats[i - 1]?.group !== f.group && <p className={`w-full px-2.5 pt-2 pb-1 text-[10px] uppercase tracking-wide ${s.muted}`}>{f.group}</p>}
            {entry(f.key, f.label, () => { setOther(null); setExtra(f.key); })}
          </React.Fragment>
        ))}
      </div>

      <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
        <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
          <span className={`text-[12.5px] font-semibold truncate min-w-0 mr-auto ${s.text}`}>{label}</span>
          {loading && <Loader2 className={`w-3.5 h-3.5 animate-spin ${s.muted}`} aria-label="Updating the page" />}
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!mine || mine.busy} onClick={() => mine.generate()}>
            {mine?.busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}{combined ? 'Word (with Minutes)' : 'Word'}
          </button>
        </div>
        {shown?.error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{shown.error}</div>}
        <div className="flex-1 min-h-0">
          {shown?.html ? <PagePreview html={shown.html} options={{ ...PAGE, margins: spec || tab === 'resolution' || tab === 'general-resolution' ? 'moderate' : 'normal' }} /> : (
            <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
          )}
        </div>
      </div>

      <div className={`min-h-0 overflow-auto border p-2 roc-compact roc-bench-form ${s.card}`}>
        <div className={spec ? 'hidden' : ''}>{children(report)}</div>
        {spec && <FormatForm key={spec.key} spec={spec} company={company} seed={main ? JSON.parse(main.key) : {}} report={reportOther} isDark={isDark} />}
      </div>
    </div>
  );
}
