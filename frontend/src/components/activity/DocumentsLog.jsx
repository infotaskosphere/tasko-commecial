// Activity Tracker → Documents: pick a person on the left, see what they downloaded or printed, and for whom.
import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import api from '@/lib/api';
import { useDark } from '@/hooks/useDark';
import { styles } from '@/components/roc/pvt/ui';

const NAVY = '#0D3B66';
const IN_INDIA = { timeZone: 'Asia/Kolkata' };
const day = (at) => new Date(at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', ...IN_INDIA });
const time = (at) => new Date(at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true, ...IN_INDIA });

export default function DocumentsLog() {
  const s = styles(useDark());
  const [userId, setUserId] = useState('');
  const [days, setDays] = useState(30);
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    setError('');
    api.get('/document-log', { params: { user_id: userId || undefined, days, page }, _silent: true, cache: false })
      .then(({ data: d }) => { if (live) setData(d); })
      .catch(() => { if (live) setError('The list could not be loaded just now. Please try again.'); });
    return () => { live = false; };
  }, [userId, days, page]);

  const pick = (id) => { setUserId(id); setPage(1); };
  const all = data?.people.reduce((n, p) => n + p.documents, 0) || 0;
  const person = (id, label, count) => (
    <button key={id || 'all'} type="button" aria-pressed={userId === id} onClick={() => pick(id)}
      className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 text-[12.5px] text-left border-b border-l-4 ${s.line} ${s.text} ${userId === id ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
      style={userId === id ? { borderLeftColor: NAVY } : undefined}>
      <span className="truncate">{label}</span><span className={s.muted}>{count}</span>
    </button>
  );

  return (
    <div className="grid gap-2 lg:grid-cols-[230px_minmax(0,1fr)]">
      <div className={`border self-start ${s.card}`}>
        {person('', 'Everyone', all)}
        {data?.people.map((p) => person(p.user_id, p.name, p.documents))}
      </div>
      <div className={`border min-w-0 ${s.card}`}>
        <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line}`}>
          <span className={`text-[12.5px] font-semibold mr-auto ${s.text}`}>Documents made in the app</span>
          <select className={`${s.input} !w-40`} value={days} aria-label="Period" onChange={(e) => { setDays(Number(e.target.value)); setPage(1); }}>
            <option value={1}>Last 24 hours</option><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={365}>Last year</option>
          </select>
        </div>
        {error && <p role="alert" className="px-3 py-2 text-[12px] text-red-700">{error}</p>}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] table-fixed text-[12px]">
            <colgroup>{['13%', '14%', '19%', '13%', '31%', '10%'].map((width, i) => <col key={i} style={{ width }} />)}</colgroup>
            <thead className={s.soft}><tr className={s.muted}>{['Date', 'Employee', 'Company / client', 'Module', 'Documents', 'As'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr></thead>
            <tbody>
              {data?.rows.map((r) => (
                <tr key={r.id} className={`border-t align-top ${s.line} ${s.text}`}>
                  <td className="px-2.5 py-1.5">{day(r.at)}<span className={`block ${s.muted}`}>{time(r.at)}</span></td>
                  <td className="px-2.5 py-1.5 break-words">{r.user_name}</td>
                  <td className="px-2.5 py-1.5">{r.company || '–'}</td>
                  <td className="px-2.5 py-1.5 break-words">{r.module}</td>
                  <td className="px-2.5 py-1.5">{r.documents.join(', ')}</td>
                  <td className="px-2.5 py-1.5 break-words">{r.how}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data && !data.rows.length && <p className={`px-3 py-6 text-center text-[12.5px] ${s.muted}`}>No documents downloaded or printed in this period.</p>}
        {data?.pages > 1 && (
          <div className={`flex items-center justify-end gap-2 p-2 border-t ${s.line}`}>
            <button type="button" className={s.btn} disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Newer"><ChevronLeft className="w-3.5 h-3.5" /></button>
            <span className={`text-[11.5px] ${s.muted}`}>Page {data.page} of {data.pages}</span>
            <button type="button" className={s.btn} disabled={page >= data.pages} onClick={() => setPage(page + 1)} aria-label="Older"><ChevronRight className="w-3.5 h-3.5" /></button>
          </div>
        )}
      </div>
    </div>
  );
}
