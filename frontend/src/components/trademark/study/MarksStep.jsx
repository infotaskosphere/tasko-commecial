// Step 3: what was found. Untick what should not be in the report, change a risk or add a note.
import React, { useState } from 'react';
import { ChevronDown, ChevronLeft, ExternalLink, FileText, Loader2 } from 'lucide-react';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { RISK_CLS, VERDICT } from './api';
import CloseButton from './CloseButton';

const COLS = [48, null, 130, 104, 96, 112, 36];
const HEADS = ['Use', 'Mark and proprietor', 'Match and class', 'Status', 'Filed', 'Risk', ''];
const PAGE = 50;

/** What the person has chosen for a mark, else what was found. */
export const chosen = (choices, studyId, m) => {
  const c = choices[studyId]?.[m.application_id] || {};
  return { use: c.use ?? m.use, risk: c.risk || m.risk, note: c.note ?? m.note ?? '' };
};

// the registers write dates day first (01-04-2019 is 1 April), which the browser would read the other way round
const filed = (v) => {
  const day = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(String(v || '').trim());
  const d = day ? new Date(Number(day[3]), Number(day[2]) - 1, Number(day[1])) : new Date(v);
  return v && !Number.isNaN(d.getTime()) ? d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : v || '—';
};

export default function MarksStep({ isDark, studies, choices, setChoices, busy, onBack, onNext, onClose }) {
  const s = styles(isDark);
  const [at, setAt] = useState(0);
  const [only, setOnly] = useState('all');
  const [open, setOpen] = useState('');
  const [shown, setShown] = useState(PAGE);
  const study = studies[Math.min(at, studies.length - 1)];
  if (!study) return null;

  const change = (m, patch) => setChoices((all) => {
    const mine = all[study.id] || {};
    return { ...all, [study.id]: { ...mine, [m.application_id]: { ...chosen(all, study.id, m), ...mine[m.application_id], ...patch } } };
  });

  const marks = study.marks.filter((m) => only === 'all' || m.type === only || (only === 'similar' && m.type === 'weak'));
  const used = study.marks.filter((m) => chosen(choices, study.id, m).use).length;
  const c = study.counts;
  const filters = [['all', 'All found', c.all], ['exact', 'Same name', c.exact], ['sound', 'Sounds alike', c.sound], ['spelling', 'Spelling variant', c.spelling], ['containing', 'Contains', c.containing]];
  const unread = study.unread?.length ? study.unread.join(', ') : '';

  return (
    <div className="space-y-3">
      {studies.length > 1 && (
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Names">
          {studies.map((x, i) => (
            <button key={x.id} type="button" role="tab" aria-selected={i === at} onClick={() => { setAt(i); setOpen(''); setShown(PAGE); setOnly('all'); }}
              className={`flex items-center gap-2 h-9 px-3 border text-[12.5px] font-semibold ${i === at ? 'text-white border-transparent' : `${s.card} ${s.text}`}`}
              style={i === at ? { background: NAVY } : undefined}>
              <span>Name {i + 1}: {x.name}</span>
              <span className={`border px-1.5 text-[10.5px] ${VERDICT[x.verdict]?.cls}`}>{x.counts.all} found</span>
            </button>
          ))}
        </div>
      )}

      <section className={`border rounded-xl p-3 ${s.card}`}>
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <h3 className={`text-[15px] font-bold ${s.text}`}>{study.name}</h3>
          <span className={`border px-2 py-0.5 text-[11.5px] font-semibold ${VERDICT[study.verdict]?.cls}`}>{VERDICT[study.verdict]?.label}</span>
          <span className={`text-[12px] ${s.muted}`}>{study.classes.length ? `Class ${study.classes.join(', ')}` : 'All classes'} · {used} of {study.marks.length} marks in the report</span>
        </div>
        {(study.nothing_read || unread || study.truncated) && (
          <p role="alert" className="mb-2 px-3 py-1.5 text-[12px] border border-amber-300 bg-amber-50 text-amber-900">
            {study.nothing_read ? 'The register could not be read, so this name is not checked. Go back and search again after a little while.'
              : [unread && `Not read this time: ${unread}. Search again for a full check.`, study.truncated && 'Only the first 100 matches of a search are listed by the source.'].filter(Boolean).join(' ')}
          </p>
        )}
        <div className="flex flex-wrap gap-2 mb-2" role="group" aria-label="Show">
          {filters.map(([id, text, n]) => (
            <button key={id} type="button" aria-pressed={only === id} onClick={() => { setOnly(id); setShown(PAGE); }}
              className={`min-w-[104px] border px-3 py-1 text-left ${only === id ? 'border-transparent text-white' : `${s.line} ${s.text}`}`} style={only === id ? { background: NAVY } : undefined}>
              <span className="block text-[17px] font-bold leading-tight">{n}</span>
              <span className={`block text-[10.5px] font-semibold uppercase tracking-wide ${only === id ? 'text-white/80' : s.muted}`}>{text}</span>
            </button>
          ))}
        </div>

        <div className="overflow-x-auto">
          <table className={`w-full table-fixed text-[12.5px] border ${s.line} ${s.text}`} style={{ minWidth: 720 }}>
            <colgroup>{COLS.map((w, i) => <col key={i} style={w ? { width: w } : undefined} />)}</colgroup>
            <thead>
              <tr className={s.head}>{HEADS.map((h, i) => <th key={i} className={`border-b px-2 py-1.5 text-left text-[11px] uppercase tracking-wide ${s.line}`}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {marks.slice(0, shown).map((m) => {
                const mine = chosen(choices, study.id, m);
                const isOpen = open === m.application_id;
                const td = `border-b px-2 py-1.5 align-top ${s.line}`;
                return (
                  <React.Fragment key={m.application_id}>
                    <tr className={mine.use ? '' : 'opacity-50'}>
                      <td className={td}><input type="checkbox" aria-label={`Use ${m.name} ${m.application_id} in the report`} checked={mine.use} onChange={(e) => change(m, { use: e.target.checked })} /></td>
                      <td className={td}>
                        <span className="block font-semibold break-words">{m.name}</span>
                        <span className={`block text-[11.5px] break-words ${s.muted}`}>{m.applicant || 'Proprietor not shown'} · No. {m.application_id}</span>
                        {mine.note && !isOpen && <span className="block text-[11.5px] italic break-words">{mine.note}</span>}
                      </td>
                      <td className={td}>
                        <span className="block">{m.type_label}</span>
                        <span className={`block text-[11.5px] ${m.in_class ? 'font-semibold' : s.muted}`}>{m.class ? `Class ${m.class}` : 'Class not shown'}</span>
                      </td>
                      <td className={`${td} break-words`}>{m.status || 'Not shown'}</td>
                      <td className={td}>{filed(m.filing_date)}</td>
                      <td className={td}>
                        <select aria-label={`Risk of ${m.name} ${m.application_id}`} value={mine.risk} onChange={(e) => change(m, { risk: e.target.value })}
                          className={`w-full h-7 px-1 border text-[12px] font-semibold ${RISK_CLS[mine.risk]}`}>
                          <option>High</option><option>Medium</option><option>Low</option>
                        </select>
                      </td>
                      <td className={td}>
                        <button type="button" aria-label={`Details of ${m.name} ${m.application_id}`} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? '' : m.application_id)} className="p-1">
                          <ChevronDown className={`w-4 h-4 ${isOpen ? 'rotate-180' : ''}`} />
                        </button>
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className={s.head}>
                        <td />
                        <td colSpan={6} className={`border-b px-2 py-2 ${s.line}`}>
                          <Details m={m} s={s} />
                          <label className="block mt-2"><span className={`block text-[11px] font-semibold uppercase tracking-wide mb-1 ${s.muted}`}>Your note (printed in the report)</span>
                            <input className={s.input} maxLength={500} value={mine.note} onChange={(e) => change(m, { note: e.target.value })} />
                          </label>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
              {!marks.length && <tr><td colSpan={7} className={`px-3 py-6 text-center ${s.muted}`}>{study.nothing_read ? 'Nothing was read.' : 'Nothing found under this heading.'}</td></tr>}
            </tbody>
          </table>
        </div>
        {marks.length > shown && <button type="button" className={`${s.btn} mt-2`} onClick={() => setShown((n) => n + PAGE)}>Show {Math.min(PAGE, marks.length - shown)} more of {marks.length - shown}</button>}
        {study.marks_total > study.marks.length && <p className={`mt-2 text-[11.5px] ${s.muted}`}>The {study.marks.length} closest of {study.marks_total} marks are listed; the rest are distant matches.</p>}
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={s.btn} disabled={!!busy} onClick={onBack}><ChevronLeft className="w-3.5 h-3.5" />Back to brand and classes</button>
        <span role="status" className={`text-[12.5px] ml-auto ${s.muted}`}>{busy}</span>
        <button type="button" data-testid="study-make" className={`${s.primary} !h-9 !px-4`} style={{ background: NAVY }} disabled={!!busy} onClick={onNext}>
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Prepare the report
        </button>
        <CloseButton className={`${s.btn} !h-9`} disabled={!!busy} onClick={onClose} />
      </div>
    </div>
  );
}

function Details({ m, s }) {
  const d = m.detail || {};
  const rows = [['Goods or services', d.goods_and_services || m.description], ['Used since', d.used_since], ['Valid up to', d.valid_upto],
    ['Proprietor’s address', d.address], ['Kind of mark', d.mark_type || m.mark_type], ['Agent', d.attorney], ['Trade Marks office', d.ip_office],
    ['Alike in letters', m.similarity != null ? `${m.similarity}%` : ''], ['Found by searching', (m.found_by || []).join(', ')]]
    .filter(([, v]) => v);
  return (
    <div className="space-y-1">
      {rows.map(([k, v]) => (
        <div key={k} className="grid sm:grid-cols-[170px_minmax(0,1fr)] gap-x-2"><span className={`text-[11.5px] font-semibold ${s.muted}`}>{k}</span><span className="break-words">{String(v)}</span></div>
      ))}
      {/^https:\/\//.test(m.detail_url || '') && (
        <a href={m.detail_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] font-semibold text-blue-700 dark:text-blue-400 underline">Open the record<ExternalLink className="w-3 h-3" /></a>
      )}
    </div>
  );
}
