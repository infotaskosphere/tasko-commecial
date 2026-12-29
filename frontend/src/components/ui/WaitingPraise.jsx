import React, { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';

// Shown while something takes longer than usual: what OneNexa does, one line at a time, instead of talking about the
// server.
export const OFFICE_PRAISE = [
  'Tasks, due dates and reminders for the whole office, in one place.',
  'ROC Sphere reads your audit report and drafts the annual filing documents.',
  'Trademark Sphere checks a brand name and builds a report you can edit and download.',
  'The DSC Register warns you before a signature certificate expires.',
  'DocMatic merges, converts and tidies your PDFs without leaving OneNexa.',
  'Finix keeps invoices, bank accounts and accounting reports together.',
  'LexDraft drafts agreements with your client\u2019s details already filled in.',
  'You decide what each person can see and do, page by page.',
];

export const CLIENT_PRAISE = [
  'Your documents, shared securely by your consultant, in one place.',
  'See what is due and what is done, without having to ask.',
  'Send a message to the right person straight from your portal.',
  'Keep an eye on the expiry of your signature certificate.',
];

export default function WaitingPraise({ title = 'Signing you in', messages = OFFICE_PRAISE, every = 3500, className = '' }) {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setIndex((value) => (value + 1) % messages.length), every);
    return () => clearInterval(timer);
  }, [messages, every]);
  return (
    <div className={`flex items-start gap-3 border border-blue-200 bg-blue-50 px-4 py-3 text-left dark:border-blue-800 dark:bg-blue-950/40 ${className}`} role="status" aria-live="polite">
      <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-[#1769ff]" aria-hidden="true" />
      <div className="min-w-0">
        <p className="text-xs font-bold text-[#102f62] dark:text-blue-200">{title}…</p>
        <p key={index} className="mt-0.5 text-xs font-medium leading-5 text-slate-600 animate-in fade-in duration-500 dark:text-slate-300">{messages[index]}</p>
      </div>
    </div>
  );
}
