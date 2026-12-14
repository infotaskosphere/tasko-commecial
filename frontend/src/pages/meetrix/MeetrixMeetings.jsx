import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Loader2, Search } from 'lucide-react';
import { Box, MeetrixBanner, NAVY, SessionPanel, fmtDur, fmtWhen } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

export default function MeetrixMeetings() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(''); const [rows, setRows] = useState([]); const [loading, setLoading] = useState(true); const [err, setErr] = useState('');
  const [open, setOpen] = useState(null); const openId = params.get('open');
  const load = useCallback(() => { setLoading(true); meetrixApi.sessions({ type: 'meeting', q, limit: 100 }).then((r) => setRows(r.items)).catch((e) => setErr(meetrixError(e))).finally(() => setLoading(false)); }, [q]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => { if (openId) meetrixApi.session(openId).then(setOpen).catch((e) => setErr(meetrixError(e))); else setOpen(null); }, [openId]);
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Meetings & Minutes" subtitle="Open a meeting to edit the transcript, prepare minutes and add tasks and leads" />
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="grid lg:grid-cols-[320px_1fr] gap-4 items-start">
        <Box title="Meetings">
          <div className="relative mb-3"><Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search meetings…" className="w-full border border-slate-300 dark:border-slate-600 dark:bg-slate-900 pl-8 pr-2 py-2 text-sm rounded-none" /></div>
          {loading ? <div className="flex justify-center p-6"><Loader2 className="h-5 w-5 animate-spin" style={{ color: NAVY }} /></div> : rows.length ? (
            <div className="max-h-[560px] overflow-y-auto">{rows.map((r) => (
              <button key={r.id} onClick={() => setParams({ open: r.id })} className={`w-full text-left px-2 py-2.5 border-b border-slate-100 dark:border-slate-700 text-sm hover:bg-slate-50 dark:hover:bg-slate-700/40 ${openId === r.id ? 'bg-slate-100 dark:bg-slate-700' : ''}`}>
                <p className="font-semibold truncate">{r.title}</p><p className="text-[11px] text-slate-500">{fmtWhen(r.created_at)} · {fmtDur(r.duration_sec)} · {r.minutes ? 'Minutes ready' : 'No minutes'}</p></button>))}</div>
          ) : <p className="text-sm text-slate-500">No meetings found.</p>}
        </Box>
        <div>{open ? <SessionPanel key={open.id} session={open} /> : <Box><p className="text-sm text-slate-500">Select a meeting on the left.</p></Box>}</div>
      </div>
    </div>
  );
}
