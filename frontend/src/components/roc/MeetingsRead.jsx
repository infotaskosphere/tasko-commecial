// What the uploaded papers gave: each meeting date, the file it came from, and where it went.
import React from 'react';
import { X } from 'lucide-react';
import { styles } from './pvt/ui';

const KIND = { board: 'Board meeting', egm: 'Extra-ordinary general meeting', agm: 'Annual general meeting', partner: 'Partners’ meeting' };
const shown = (iso) => iso.split('-').reverse().join('/');

/** As the server sorts them: meetings of the year, and the AGM held for it (April to December after it). */
const inYear = (m, fy) => (m.kind === 'agm' ? m.date >= `${fy + 1}-04-01` && m.date <= `${fy + 1}-12-31` : m.date >= `${fy}-04-01` && m.date <= `${fy + 1}-03-31`);

export default function MeetingsRead({ found = [], elsewhere = [], fy, onClose, isDark }) {
  const s = styles(isDark);
  if (!found.length && !elsewhere.length) return null;
  const year = `FY ${fy}-${String((fy + 1) % 100).padStart(2, '0')}`;
  return (
    <section className={`border ${s.card}`} data-testid="meetings-read" role="status">
      <header className={`flex items-center gap-2 px-2.5 py-1.5 border-b ${s.line}`}>
        <h4 className={`text-[12.5px] font-semibold mr-auto ${s.text}`}>
          Meeting dates read from your documents <span className={`font-normal ${s.muted}`}>saved to the meeting records</span>
        </h4>
        <button type="button" className={`${s.btn} !px-1.5`} onClick={onClose} aria-label="Hide the dates read"><X className="w-3.5 h-3.5" /></button>
      </header>
      {found.length > 0 && (
        <table className={`w-full table-fixed text-[12px] ${s.text}`}>
          <colgroup><col className="w-24" /><col className="w-52" /><col /></colgroup>
          <tbody>
            {found.map((m) => (
              <tr key={`${m.kind}-${m.date}`} className={`border-b last:border-0 align-top ${s.line}`}>
                <td className="px-2.5 py-1 font-semibold whitespace-nowrap">{shown(m.date)}</td>
                <td className="px-2.5 py-1">{KIND[m.kind]}</td>
                <td className={`px-2.5 py-1 break-words ${s.muted}`}>
                  {m.files.join(', ')}{!inYear(m, fy) && ` · not of ${year}, so kept in the records only`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {elsewhere.length > 0 && (
        <p className={`px-2.5 py-1 text-[11.5px] border-t ${s.line} ${s.muted}`}>Dates not taken, as these do not name this company: {elsewhere.join(', ')}</p>
      )}
    </section>
  );
}
