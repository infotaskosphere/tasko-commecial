// The dates the annual papers need that no upload states for certain: meeting, AGM and signing dates.
// Used right after the scan (Check the details) and again beside the AOC-4 and MGT-7 / MGT-7A papers.
import React from 'react';
import { Trash2 } from 'lucide-react';
import { styles } from './ui';

export const NO_DATES = { agm_date: '', meeting_dates: [], meeting_absent: [], auditor_bm_date: '', report_date: '', linked_meetings: {}, linked_agm: '', egm_dates: [], linked_egms: [] };

const shown = (iso) => iso.split('-').reverse().join('/');

/** '05/09/2026' -> '2026-09-05', the form a date box takes. */
export const toIso = (text) => {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(String(text || '').trim());
  return m ? `${m[3]}-${m[2]}-${m[1]}` : '';
};

/** An audit report signed after 4 September of the year the accounts close leaves too little time for a full
 * notice of the AGM, so a shorter notice is prepared too. */
export const signedLate = (text, fy) => {
  const t = String(text || '').trim();
  const typed = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(t);
  const iso = typed ? `${typed[3]}-${typed[2].padStart(2, '0')}-${typed[1].padStart(2, '0')}` : /^\d{4}-\d{2}-\d{2}$/.test(t) ? t : '';
  return !!iso && iso > `${fy ? Number(fy) + 1 : iso.slice(0, 4)}-09-04`;
};

export default function DateFields({ value, onChange, people = [], auditor, auditSigned, fy, firstAgm, wide, isDark }) {
  const s = styles(isDark);
  const meetings = value.meeting_dates || [];
  const absent = value.meeting_absent || [];
  const setMeetings = (list) => onChange({ meeting_dates: list });
  // one row per meeting held, so the number and the rows never disagree
  const setCount = (text) => {
    const n = Math.min(20, Math.max(0, parseInt(text, 10) || 0));
    onChange({ meeting_dates: Array.from({ length: n }, (_, i) => meetings[i] || ''), meeting_absent: absent.slice(0, n) });
  };
  const remove = (i) => onChange({ meeting_dates: meetings.filter((_, n) => n !== i), meeting_absent: meetings.map((_, n) => absent[n] || []).filter((_, n) => n !== i) });
  const names = people.map((p) => String(p.name || '').trim()).filter(Boolean);
  const away = (i, name) => (absent[i] || []).includes(name);
  const attend = (i, name, came) => onChange({
    meeting_absent: meetings.map((_, n) => (n !== i ? absent[n] || [] : came ? (absent[n] || []).filter((x) => x !== name) : [...(absent[n] || []), name])),
  });
  const egms = value.egm_dates || [];
  const setEgms = (list) => onChange({ egm_dates: list });
  const signed = toIso(auditSigned);

  const date = (label, key) => (
    <label className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input type="date" className={s.input} value={value[key] || ''} onChange={(e) => onChange({ [key]: e.target.value })} />
    </label>
  );

  // the accounts are usually approved and signed the day the auditor signs, but only the person knows
  const useSigned = () => {
    const free = meetings.indexOf('');
    setMeetings(free < 0 ? [...meetings, signed] : meetings.map((d, i) => (i === free ? signed : d)));
  };

  const fromYearly = meetings.filter((d) => d && d in (value.linked_meetings || {}));
  const agmFromYearly = value.agm_date && value.agm_date === value.linked_agm;
  const egmsFromYearly = egms.filter((d) => d && (value.linked_egms || []).includes(d));
  const brought = [
    fromYearly.length > 0 && `board meeting${fromYearly.length > 1 ? 's' : ''} ${fromYearly.map(shown).join(', ')}`,
    egmsFromYearly.length > 0 && `EGM ${egmsFromYearly.map(shown).join(', ')}`,
    agmFromYearly && `AGM ${shown(value.agm_date)}`,
  ].filter(Boolean);

  return (
    <div className="space-y-2">
      {brought.length > 0 && (
        <p className={`text-[11px] border px-2 py-1 ${s.line} ${s.muted}`} role="status">From the meeting records: {brought.join('; ')}</p>
      )}
      <div className={`grid gap-2 ${wide ? 'sm:grid-cols-3' : 'grid-cols-2'}`}>
        <div className="min-w-0">
          {date('AGM date', 'agm_date')}
          {fy && !value.agm_date && (
            <button type="button" className={`text-[11px] underline ${s.muted}`} onClick={() => onChange({ agm_date: `${fy + 1}-09-30` })}>Use 30/09/{fy + 1}</button>
          )}
          {fy && firstAgm && !value.agm_date && (
            <button type="button" className={`text-[11px] underline ml-2 ${s.muted}`} onClick={() => onChange({ agm_date: `${fy + 1}-12-31` })}>Use 31/12/{fy + 1}</button>
          )}
          {firstAgm && <p className={`text-[11px] ${s.muted}`}>First AGM: any date up to 31/12/{fy + 1}.</p>}
        </div>
        {auditor && date('Board appointed auditor on', 'auditor_bm_date')}
        {date('Signing date', 'report_date')}
      </div>
      <div>
        <label className="flex items-center gap-2 mb-1">
          <span className={`text-[11px] font-semibold ${s.muted}`}>Number of board meetings held</span>
          <input type="number" min="0" max="20" inputMode="numeric" className={`${s.input} !w-20`} value={meetings.length || ''} onChange={(e) => setCount(e.target.value)} />
        </label>
        <div className={`grid gap-1 ${wide ? 'sm:grid-cols-2' : ''}`}>
          {meetings.map((d, i) => (
            <div key={i} className="flex gap-1">
              <input type="date" className={s.input} value={d} aria-label={`Board meeting ${i + 1} date`}
                onChange={(e) => setMeetings(meetings.map((x, n) => (n === i ? e.target.value : x)))} />
              <button type="button" className={`${s.btn} !px-1.5`} onClick={() => remove(i)} aria-label={`Remove meeting ${i + 1}`}><Trash2 className="w-3.5 h-3.5" /></button>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-1 mt-1">
          {signed && !meetings.includes(signed) && (
            <button type="button" className={s.btn} onClick={useSigned} title="The date the auditor signed the report">Add audit report date ({auditSigned})</button>
          )}
        </div>
      </div>
      <div>
        <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>Extra-ordinary general meetings (EGM) held</span>
        <div className={`grid gap-1 ${wide ? 'sm:grid-cols-2' : ''}`}>
          {egms.map((d, i) => (
            <div key={i} className="flex gap-1">
              <input type="date" className={s.input} value={d} aria-label={`EGM ${i + 1} date`} onChange={(e) => setEgms(egms.map((x, n) => (n === i ? e.target.value : x)))} />
              <button type="button" className={`${s.btn} !px-1.5`} onClick={() => setEgms(egms.filter((_, n) => n !== i))} aria-label={`Remove EGM ${i + 1}`}><Trash2 className="w-3.5 h-3.5" /></button>
            </div>
          ))}
        </div>
        <button type="button" className={`${s.btn} mt-1`} disabled={egms.length >= 20} onClick={() => setEgms([...egms, ''])}>Add EGM date</button>
      </div>
      {meetings.length > 0 && names.length > 0 && (
        <div>
          <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>Attendance (untick who was absent)</span>
          <div className={`border ${s.line}`}>
            {names.map((name, k) => (
              <div key={name} className={`px-1.5 py-1 ${k ? `border-t ${s.line}` : ''}`}>
                <div className={`flex items-baseline justify-between gap-2 text-[11.5px] ${s.text}`}>
                  <span className="font-semibold min-w-0 break-words">{name}</span>
                  <span className={`whitespace-nowrap ${s.muted}`}>{meetings.filter((_, i) => !away(i, name)).length} of {meetings.length}</span>
                </div>
                <div className="flex flex-wrap gap-x-3 gap-y-1 mt-0.5">
                  {meetings.map((_, i) => (
                    <label key={i} className={`inline-flex items-center gap-1 text-[11px] ${s.muted}`} title={`Board meeting ${i + 1}`}>
                      <input type="checkbox" checked={!away(i, name)} aria-label={`${name} attended meeting ${i + 1}`} onChange={(e) => attend(i, name, e.target.checked)} />M{i + 1}
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
