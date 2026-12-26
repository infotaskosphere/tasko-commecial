// Step 1: the year's papers. They are read on the server and discarded; nothing is saved at this step.
import React from 'react';
import { ArrowRight, CheckCircle2, Loader2, Upload, X } from 'lucide-react';
import { NAVY, styles } from './ui';

const BLUE = 'var(--onx-shade-mid, #1d4ed8)';

export const SLOTS = [
  { key: 'master', title: 'MCA master data', tag: 'Needed', accept: '.pdf,.xlsx,.xlsm', hint: 'PDF or Excel' },
  { key: 'certificate', title: 'Certificate of incorporation', tag: 'Recommended', accept: '.pdf', hint: 'PDF' },
  { key: 'audit', title: 'Independent audit report', tag: 'Needed', accept: '.pdf', hint: 'Financials in the same file? Upload it here only' },
  { key: 'financials', title: 'Financial statements', tag: 'Only if a separate file', accept: '.pdf', hint: 'PDF' },
  { key: 'shareholders', title: 'List of shareholders', tag: 'Optional', accept: '.docx,.xlsx,.xlsm', hint: 'Word or Excel' },
  { key: 'kyc', title: "Directors' KYC", tag: 'For MBP-1', accept: '.pdf,.jpg,.jpeg,.png', hint: 'PAN and Aadhaar of each director', many: true },
];

const PICKED = [
  ['Company', 'Name, CIN, PAN, TAN, incorporation date, registered office, email, capital', 'Master data, certificate'],
  ['People', 'Directors with DIN, shareholders and their shares', 'Master data, shareholder list'],
  ['Auditor', 'Name, firm, FRN, membership number, UDIN, signing date, opinion', 'Audit report'],
  ['Director KYC', 'Parent or spouse name and home address. Card numbers are not kept', 'PAN and Aadhaar cards'],
  ['Figures', 'Balance sheet and profit and loss, this year and last', 'Financial statements'],
];

export default function UploadStep({ files, onFile, onRead, onByHand, reading, progress, error, disabled, isDark }) {
  const s = styles(isDark);
  const ready = files.master || files.audit;
  return (
    <div className={`border ${s.card} p-3 space-y-3`}>
      <div className="grid gap-2 sm:grid-cols-3 2xl:grid-cols-6">
        {SLOTS.map((slot) => {
          const many = slot.many ? files[slot.key] || [] : null;
          const file = many ? (many.length ? { name: many.map((f) => f.name).join(', ') } : null) : files[slot.key];
          return (
            <div key={slot.key} className={`flex flex-col border border-dashed p-2.5 min-w-0 ${file ? 'border-emerald-500' : s.line}`}>
              <p className={`text-[12.5px] font-semibold ${s.text}`}>{slot.title}</p>
              <p className={`text-[11px] mb-2 ${s.muted}`}>{slot.tag} · {slot.hint}</p>
              {file ? (
                <div className="mt-auto h-8 flex items-center gap-1.5 min-w-0">
                  <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                  <span className={`text-[11.5px] truncate ${s.text}`} title={file.name}>{many && many.length > 1 ? `${many.length} files` : file.name}</span>
                  <button type="button" className="ml-auto shrink-0" disabled={reading} onClick={() => onFile(slot.key, null)} aria-label={`Remove ${slot.title}`}><X className={`w-3.5 h-3.5 ${s.muted}`} /></button>
                </div>
              ) : (
                <label className={`mt-auto h-8 w-full inline-flex items-center justify-center gap-1.5 text-[12px] font-semibold text-white cursor-pointer ${disabled ? 'opacity-50 pointer-events-none' : ''}`} style={{ background: BLUE }}>
                  <Upload className="w-3.5 h-3.5" />{many ? 'Choose files' : 'Choose file'}
                  <input type="file" className="hidden" multiple={!!slot.many} accept={slot.accept} aria-label={slot.title} disabled={disabled}
                    onChange={(e) => { onFile(slot.key, slot.many ? Array.from(e.target.files || []) : e.target.files?.[0] || null); e.target.value = ''; }} />
                </label>
              )}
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

      {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <p className={`text-[11.5px] ${s.muted}`}>The files are read, then discarded. Only the details you approve are saved.</p>
        <div className="flex flex-wrap items-center gap-2">
          {reading && <span className={`inline-flex items-center gap-1.5 text-[12px] ${s.muted}`} role="status"><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'} A long scanned report can take several minutes.</span>}
          <button type="button" className={s.btn} disabled={disabled || reading} onClick={onByHand}>Fill by hand instead</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={disabled || reading || !ready} onClick={onRead}>Read documents<ArrowRight className="w-3.5 h-3.5" /></button>
        </div>
      </div>
    </div>
  );
}
