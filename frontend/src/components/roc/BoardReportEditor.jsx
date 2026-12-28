// The draft Board's report of the AOC-4 checks in the Word editor. Changes are kept while the app is open.
import React, { useRef, useState } from 'react';
import { Check, ChevronLeft, Download, Printer } from 'lucide-react';
import { toast } from 'sonner';
import WordEditor from '@/components/trademark/wordEditor/WordEditor';
import { PAGE_SETUP, downloadPage, printPage } from '@/lib/pageFiles';

const NOTE = { text: 'You edited this page by hand.', action: 'Start again from the draft' };
const EDITED = new Map();           // company id → { html, options }

export const editedReport = (companyId) => EDITED.get(companyId);
export const reportUrl = (companyId) => `/roc-sphere/companies/${companyId}/annual/board-report`;
export const reportFile = (company, page, format) =>
  downloadPage(reportUrl(company.id), page.html, page.options, format, `Board report draft - ${company.company_name}`);

export default function BoardReportEditor({ company, draft, onClose, line, text }) {
  const editor = useRef(null);
  const [kept] = useState(() => EDITED.get(company.id));
  const [options, setOptions] = useState(kept?.options || PAGE_SETUP);
  const now = () => editor.current?.getPages()[0]?.html || kept?.html || draft;
  // only a page that was changed is kept; the rest is made afresh from the latest figures
  const keep = (html, opts) => {
    if (html === undefined) EDITED.delete(company.id); else EDITED.set(company.id, { html, options: opts });
  };
  const close = () => {
    if (editor.current?.isEdited('report')) keep(now(), options);
    onClose();
  };
  const file = async (format) => {
    try { await reportFile(company, { html: now(), options }, format); } catch { toast.error('The file could not be made. Please try again.'); }
  };
  const btn = `inline-flex items-center gap-1.5 h-8 px-3 text-[12px] font-semibold border ${line} ${text}`;

  return (
    <div className="space-y-2 pb-6" data-testid="board-report-editor">
      <button type="button" className={btn} onClick={close}><ChevronLeft className="w-3.5 h-3.5" />Back to checks</button>
      <WordEditor ref={editor} docs={[{ key: 'report', title: "Board's report (draft)", html: draft }]} note={NOTE}
        initialEdited={kept ? { report: kept.html } : {}} onEditedChange={(m) => keep(m.report, options)}
        options={options} onOptions={setOptions}
        actions={<>
          <button type="button" className={`${btn} !text-white !border-transparent`} style={{ background: '#16a34a' }} onClick={() => { close(); toast.success('Your changes are kept while the app is open.'); }}><Check className="w-3.5 h-3.5" />Save and continue</button>
          <button type="button" className={btn} onClick={() => printPage(now(), options, `Board report - ${company.company_name}`)}><Printer className="w-3.5 h-3.5" />Print</button>
          <button type="button" className={btn} onClick={() => file('pdf')}><Download className="w-3.5 h-3.5" />PDF</button>
          <button type="button" className={btn} onClick={() => file('docx')}><Download className="w-3.5 h-3.5" />Word</button>
        </>} />
    </div>
  );
}
