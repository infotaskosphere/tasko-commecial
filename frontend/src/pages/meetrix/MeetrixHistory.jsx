import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { Loader2, Search, Trash2 } from 'lucide-react';
import { Box, MeetrixBanner, NAVY, fmtDur, fmtWhen } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

const LABEL = { meeting: 'Meeting', dictation: 'Dictation', ask: 'Ask Meetrix' };
const sel = 'border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-2 py-2 text-sm rounded-none';

export default function MeetrixHistory() {
  const nav = useNavigate();
  const [q, setQ] = useState(''); const [type, setType] = useState(''); const [from, setFrom] = useState(''); const [to, setTo] = useState('');
  const [data, setData] = useState({ items: [], total: 0 }); const [loading, setLoading] = useState(true); const [confirm, setConfirm] = useState('');
  const load = useCallback(() => { setLoading(true); meetrixApi.sessions({ q, type, date_from: from, date_to: to, limit: 100, all: true }).then(setData).catch((e) => toast.error(meetrixError(e))).finally(() => setLoading(false)); }, [q, type, from, to]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  const del = async (id) => { if (confirm !== id) { setConfirm(id); return; } try { await meetrixApi.deleteSession(id); setConfirm(''); toast.success('Deleted'); load(); } catch (e) { toast.error(meetrixError(e)); } };
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="History" subtitle="Every meeting, dictation and question, searchable" />
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[240px]"><Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search title, transcript, decision, task…" className={`${sel} w-full pl-8`} /></div>
        <select value={type} onChange={(e) => setType(e.target.value)} className={sel}><option value="">All types</option><option value="meeting">Meetings</option><option value="dictation">Dictations</option><option value="ask">Questions</option></select>
        <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className={sel} title="From" /><input type="date" value={to} onChange={(e) => setTo(e.target.value)} className={sel} title="To" />
      </div>
      <Box className="p-0">
        {loading ? <div className="flex justify-center p-8"><Loader2 className="h-5 w-5 animate-spin" style={{ color: NAVY }} /></div> : (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr className="text-left text-[11px] uppercase text-slate-500 border-b border-slate-200 dark:border-slate-700">{['Date', 'Title', 'Type', 'Length', 'Minutes', 'Tasks · Leads', 'Actions'].map((h) => <th key={h} className="p-3 font-semibold">{h}</th>)}</tr></thead>
            <tbody>{data.items.map((r) => (
              <tr key={r.id} className="border-b border-slate-100 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700/30">
                <td className="p-3 whitespace-nowrap">{fmtWhen(r.created_at)}</td><td className="p-3 font-medium">{r.title}</td><td className="p-3">{LABEL[r.type] || r.type}</td>
                <td className="p-3">{r.duration_sec ? fmtDur(r.duration_sec) : '—'}</td><td className="p-3">{r.minutes ? 'Ready' : r.type === 'meeting' ? 'Not prepared' : '—'}</td>
                <td className="p-3">{(r.applied?.tasks || []).length} · {(r.applied?.leads || []).length}</td>
                <td className="p-3 whitespace-nowrap"><button onClick={() => nav(`/meetrix/meetings?open=${r.id}`)} className="font-semibold mr-3" style={{ color: NAVY }}>Open</button>
                  <button onClick={() => del(r.id)} className={confirm === r.id ? 'font-semibold text-red-600' : 'text-slate-500 hover:text-red-600'}>{confirm === r.id ? 'Confirm delete?' : <Trash2 className="h-4 w-4 inline" />}</button></td></tr>))}
              {!data.items.length && <tr><td colSpan={7} className="p-8 text-center text-slate-500">Nothing found.</td></tr>}</tbody></table></div>)}
      </Box>
      <p className="text-xs text-slate-500">Audio is not kept; transcripts and minutes are. Delete removes everything for that entry. {data.total ? `${data.total} entries.` : ''}</p>
    </div>
  );
}
