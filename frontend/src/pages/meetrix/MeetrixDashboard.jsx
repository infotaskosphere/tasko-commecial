import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Loader2, Mic } from 'lucide-react';
import { Box, MeetrixBanner, NAVY, fmtDur, fmtWhen } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

const Tile = ({ label, value, color = NAVY }) => (
  <div className="bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 p-4"><p className="text-xs text-slate-500">{label}</p><p className="text-3xl font-bold" style={{ color }}>{value}</p></div>
);

export default function MeetrixDashboard() {
  const [d, setD] = useState(null); const [err, setErr] = useState('');
  const nav = useNavigate();
  useEffect(() => { meetrixApi.dashboard().then(setD).catch((e) => setErr(meetrixError(e))); }, []);
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner subtitle="Your meetings, tasks and leads at a glance" actions={
        <button type="button" onClick={() => nav('/meetrix/studio', { state: { autostart: true } })} className="inline-flex items-center gap-2 bg-white px-4 py-2 text-sm font-bold" style={{ color: NAVY }} data-testid="meetrix-record"><Mic className="h-4 w-4" style={{ color: '#dc2626' }} /> Record</button>
      } />
      {err && <p className="text-sm text-red-600">{err}</p>}
      {!d && !err && <div className="flex justify-center p-10"><Loader2 className="h-6 w-6 animate-spin" style={{ color: NAVY }} /></div>}
      {d && <>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <Tile label="Meetings this month" value={d.meetings_this_month} />
          <Tile label="Recorded time" value={`${d.recorded_hours} h`} />
          <Tile label="Action items open" value={d.open_action_items} color="#b45309" />
          <Tile label="Leads captured" value={d.leads_captured} color="#15803d" />
        </div>
        <div className="grid lg:grid-cols-3 gap-4">
          <Box title="Meetings per week" className="lg:col-span-2">
            <div className="h-[240px]"><ResponsiveContainer><BarChart data={d.weekly} margin={{ left: -20, right: 8, top: 8 }}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="week" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} /><Tooltip /><Bar dataKey="count" fill={NAVY} /></BarChart></ResponsiveContainer></div>
          </Box>
          <Box title="Meetrix learning">
            <dl className="text-sm space-y-2.5">
              <div className="flex justify-between"><dt className="text-slate-500">Names and terms known</dt><dd className="font-bold">{d.learning.terms}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Corrections learned</dt><dd className="font-bold">{d.learning.corrections}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Suggestions you accepted</dt><dd className="font-bold">{d.learning.accepted_pct == null ? '—' : `${d.learning.accepted_pct}%`}</dd></div>
            </dl>
          </Box>
        </div>
        <Box title="Recent">
          {d.recent.length ? d.recent.map((r) => (
            <button key={r.id} onClick={() => nav(`/meetrix/meetings?open=${r.id}`)} className="w-full flex items-center justify-between text-left text-sm py-2 border-b last:border-0 border-slate-100 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700/40 px-1">
              <span className="font-medium truncate">{r.title}</span>
              <span className="text-xs text-slate-500 flex-shrink-0 ml-3">{fmtWhen(r.created_at)} · {r.duration_sec ? fmtDur(r.duration_sec) : r.type} · {r.tasks} tasks, {r.leads} leads</span>
            </button>)) : <p className="text-sm text-slate-500">Nothing yet. Open Live Studio and press Start Recording.</p>}
        </Box>
      </>}
    </div>
  );
}
