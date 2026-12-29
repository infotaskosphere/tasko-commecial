// Step 1: the year's papers. They are read on the server and discarded; nothing is saved at this step.
import React from 'react';
import { ArrowRight, Loader2, Plus, Upload, X } from 'lucide-react';
import { NAVY, styles } from './ui';
import AiReading from './AiReading';

const BLUE = 'var(--onx-shade-mid, #1d4ed8)';

export const SLOTS = [
  { key: 'master', title: 'MCA master data', tag: 'Needed', accept: '.pdf,.xlsx,.xlsm', hint: 'PDF or Excel' },
  { key: 'certificate', title: 'Certificate of incorporation', tag: 'Recommended', accept: '.pdf', hint: 'PDF' },
  { key: 'audit', title: 'Independent audit report', tag: 'Needed', accept: '.pdf', hint: 'Financials in the same file? Upload it here only' },
  { key: 'financials', title: 'Financial statements', tag: 'Only if a separate file', accept: '.pdf', hint: 'PDF' },
  { key: 'shareholders', title: 'List of shareholders', tag: 'Optional', accept: '.docx,.xlsx,.xlsm', hint: 'Word or Excel' },
  { key: 'kyc', title: 'Director and shareholder KYC', tag: 'For MBP-1 and addresses', accept: '.pdf,.jpg,.jpeg,.png', hint: 'PAN and Aadhaar of each' },
  { key: 'other', title: 'Other documents', tag: 'Optional', accept: '.pdf,.docx,.jpg,.jpeg,.png', hint: 'Resolutions, minutes, notices, old forms, KYC · PDF, Word or photo' },
];

const PICKED = [
  ['Company', 'Name, CIN, PAN, TAN, incorporation date, registered office, email, capital', 'Master data, certificate'],
  ['People', 'Directors with DIN, shareholders and their shares', 'Master data, shareholder list'],
  ['Auditor', 'Name, firm, FRN, membership number, UDIN, signing date, opinion', 'Audit report'],
  ['Director and shareholder KYC', 'Parent or spouse name and home address. Card numbers are not kept', 'PAN and Aadhaar cards'],
  ['Figures', 'Balance sheet and profit and loss, this year and last', 'Financial statements'],
  ['Boxes of the forms', 'Location, website, business activity, product codes, auditor’s PAN and city, ADT-1 SRN, last AGM date', 'Last year’s AOC-4, MGT-7, ADT-1'],
];

const listed = (f) => [].concat(f || []);
const same = (a) => (b) => a.name === b.name && a.size === b.size;

/** `saved`: details for this company are already on file, so KYC cards can be read without the other papers.
 *  Other documents can always be read on their own. */
export default function UploadStep({ files, onFile, onRead, onByHand, reading, progress, error, disabled, saved, isDark }) {
  const s = styles(isDark);
  const main = listed(files.master).length || listed(files.audit).length;
  const kyc = listed(files.kyc).length > 0;
  const sideOnly = !main && (kyc || listed(files.other).length > 0) && (!kyc || saved)
    && ['certificate', 'financials', 'shareholders'].every((k) => !listed(files[k]).length);
  const ready = main || sideOnly;
  // files can be added again and again; the same file twice is taken once
  const add = (key, more) => {
    const had = listed(files[key]);
    onFile(key, [...had, ...more.filter((f) => !had.some(same(f)))]);
  };
  return (
    <div className={`border ${s.card} p-3 space-y-3`}>
      <div className="grid gap-2 sm:grid-cols-4 2xl:grid-cols-7">
        {SLOTS.map((slot) => {
          const chosen = listed(files[slot.key]);
          const picker = (label, Icon, look) => (
            <label className={`h-8 w-full shrink-0 inline-flex items-center justify-center gap-1.5 text-[12px] font-semibold cursor-pointer ${look} ${disabled || reading ? 'opacity-50 pointer-events-none' : ''}`}
              style={look.includes('text-white') ? { background: BLUE } : { borderColor: BLUE, color: BLUE }}>
              <Icon className="w-3.5 h-3.5" />{label}
              <input type="file" className="hidden" multiple accept={slot.accept} aria-label={slot.title} disabled={disabled || reading}
                onChange={(e) => { add(slot.key, Array.from(e.target.files || [])); e.target.value = ''; }} />
            </label>
          );
          return (
            <div key={slot.key} className={`flex flex-col border border-dashed p-2.5 min-w-0 ${chosen.length ? 'border-emerald-500' : s.line}`}>
              <p className={`text-[12.5px] font-semibold ${s.text}`}>{slot.title}</p>
              <p className={`text-[11px] mb-2 ${s.muted}`}>{slot.tag} · {slot.hint}</p>
              <div className="mt-auto space-y-1.5">
                {chosen.length > 0 && (
                  <ul className="max-h-[66px] overflow-auto space-y-0.5">
                    {chosen.map((f, i) => (
                      <li key={`${f.name}-${f.size}`} className="flex items-center gap-1.5 min-w-0">
                        <span className={`min-w-0 text-[11.5px] [overflow-wrap:anywhere] ${s.text}`} title={f.name}>{f.name}</span>
                        <button type="button" className="ml-auto shrink-0" disabled={reading} onClick={() => onFile(slot.key, chosen.filter((_, k) => k !== i))} aria-label={`Remove ${f.name}`}><X className={`w-3.5 h-3.5 ${s.muted}`} /></button>
                      </li>
                    ))}
                  </ul>
                )}
                {chosen.length ? picker('Add more', Plus, 'border') : picker('Choose files', Upload, 'text-white')}
              </div>
            </div>
          );
        })}
      </div>

      <table className={`w-full text-[12px] border ${s.line}`}>
        <thead className={s.soft}>
          <tr className={s.muted}>{['What gets picked up', 'Details', 'From'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr>
        </thead>
        <tbody>
          {PICKED.map(([a, b, c]) => (
            <tr key={a} className={`border-t ${s.line} ${s.text}`}><td className="px-2.5 py-1.5 font-semibold">{a}</td><td className="px-2.5 py-1.5">{b}</td><td className={`px-2.5 py-1.5 ${s.muted}`}>{c}</td></tr>
          ))}
        </tbody>
      </table>

      <AiReading disabled={reading} isDark={isDark} />
      {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <p className={`text-[11.5px] ${s.muted}`}>The server reads the files, then discards them. Copies of the company papers stay on this computer, for Rectification of documents.</p>
        <div className="flex flex-wrap items-center gap-2">
          {reading && <span className={`inline-flex items-center gap-1.5 text-[12px] ${s.muted}`} role="status"><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'} A long scanned report can take several minutes.</span>}
          <button type="button" className={s.btn} disabled={disabled || reading} onClick={onByHand}>Fill by hand instead</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={disabled || reading || !ready} onClick={onRead}>Read documents<ArrowRight className="w-3.5 h-3.5" /></button>
        </div>
      </div>
    </div>
  );
}
