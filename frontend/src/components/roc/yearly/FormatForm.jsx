// The details of the other meeting papers. They start from what is already typed on the meeting document.
import React, { useState } from 'react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { styles } from '../pvt/ui';
import { useBenchDraft } from './bench';

const GENERAL = [['agm', 'Annual General Meeting'], ['egm', 'Extra-Ordinary General Meeting']];
const ANY = [['board', 'Board Meeting'], ...GENERAL];

/** `meeting`: the kinds of meeting it is for (none: not about a meeting); `llp`: fits an LLP too. */
export const FORMATS = [
  { group: 'Papers for the meeting', key: 'attendance-sheet', label: 'Attendance sheet', meeting: ANY, llp: true },
  { group: 'Papers for the meeting', key: 'shorter-notice', label: 'Consent to shorter notice', meeting: ANY },
  { group: 'Papers for the meeting', key: 'leave-of-absence', label: 'Leave of absence', meeting: [['board', 'Board Meeting']], director: true, llp: true },
  { group: 'General meeting', key: 'explanatory-statement', label: 'Explanatory statement', meeting: GENERAL, items: true },
  { group: 'General meeting', key: 'proxy-form', label: 'Proxy form (MGT-11)', meeting: GENERAL, items: true },
  { group: 'General meeting', key: 'attendance-slip', label: 'Attendance slip', meeting: GENERAL },
  { group: 'Directors', key: 'dir-2', label: 'Consent to act (DIR-2)', director: true },
  { group: 'Directors', key: 'dir-8', label: 'Intimation (DIR-8)', director: true },
  { group: 'Company Secretary', key: 'cs-consent', label: 'Consent to act as CS', person: true },
];

const save = (blob, name) => {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
};

export default function FormatForm({ spec, company, seed, report, isDark }) {
  const s = styles(isDark);
  const kinds = spec.meeting?.map(([k]) => k) || [];
  const [v, setV] = useState(() => ({
    meeting_type: kinds.includes(seed.meeting_type) ? seed.meeting_type : kinds[0] || 'board',
    meeting_date: seed.meeting_date || '', meeting_time: seed.meeting_time || '11:00 AM',
    venue: seed.venue || 'Registered Office of the Company', director: '', meeting_number: '', person: '',
    lines: (seed.resolutions || seed.special_business || []).map((r) => r.particulars).filter(Boolean).join('\n'),
  }));
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setV((x) => ({ ...x, [k]: e.target.value }));
  const path = `/roc-sphere/meeting-forms/${company.id}/${spec.key}`;
  const { lines, ...rest } = v;
  const payload = { ...rest, resolutions: lines.split('\n').map((t) => t.trim()).filter(Boolean) };

  const generate = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(path, payload, { responseType: 'blob' });
      save(data, `${spec.label.replace(/[^A-Za-z0-9]+/g, '_')}_${company.company_name.replace(/\s+/g, '_')}.docx`);
      toast.success('Downloaded.');
    } catch { toast.error('The file could not be made. Please try again.'); }
    setBusy(false);
  };
  useBenchDraft(report, path, payload, generate, busy);

  const field = (label, control) => <label className="block"><span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>{control}</label>;
  return (
    <div className="space-y-2">
      {spec.meeting && (
        <>
          {spec.meeting.length > 1 && field('Meeting', <select className={s.input} value={v.meeting_type} onChange={set('meeting_type')}>{spec.meeting.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>)}
          {field('Meeting date', <input type="date" className={s.input} value={v.meeting_date} onChange={set('meeting_date')} />)}
          {field('Time', <input className={s.input} value={v.meeting_time} onChange={set('meeting_time')} />)}
          {field('Venue', <input className={s.input} value={v.venue} onChange={set('venue')} />)}
          {spec.key === 'attendance-sheet' && field('Meeting No.', <input className={s.input} value={v.meeting_number} onChange={set('meeting_number')} />)}
        </>
      )}
      {spec.director && field('Director', (
        <select className={s.input} value={v.director} onChange={set('director')}>
          <option value="">Every director, one page each</option>
          {(company.directors || company.designated_partners || []).map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}
        </select>
      ))}
      {spec.person && field('Name of the Company Secretary', <input className={s.input} value={v.person} onChange={set('person')} />)}
      {spec.items && field('Resolutions, one per line', <textarea rows={5} className={`${s.input} !h-auto`} value={v.lines} onChange={set('lines')} />)}
      <p className={`text-[11px] ${s.muted}`}>Anything left empty stays as a blank line on the paper, to be written on.</p>
    </div>
  );
}
