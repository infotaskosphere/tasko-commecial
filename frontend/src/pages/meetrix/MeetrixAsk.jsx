import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2, Mic, Send } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Box, MeetrixBanner, NAVY } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';
import { speechSupported } from '@/lib/meetrixSpeech';

export default function MeetrixAsk() {
  const nav = useNavigate(); const [q, setQ] = useState(''); const [log, setLog] = useState([]); const [busy, setBusy] = useState(false); const [listening, setListening] = useState(false);
  const end = useRef(null); useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }); }, [log]);
  const ask = async (question) => {
    const text = (question ?? q).trim(); if (text.length < 2 || busy) return;
    setQ(''); setBusy(true); setLog((l) => [...l, { role: 'me', text }]);
    try { const r = await meetrixApi.ask(text); setLog((l) => [...l, { role: 'ai', text: r.answer, sources: r.sources, engine: r.engine }]); }
    catch (e) { setLog((l) => [...l, { role: 'ai', text: meetrixError(e), error: true }]); } finally { setBusy(false); }
  };
  const listen = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition; if (!SR) return;
    const r = new SR(); r.lang = 'en-IN'; r.interimResults = false; r.onresult = (ev) => { const t = ev.results[0][0].transcript; setQ(t); ask(t); };
    r.onend = () => setListening(false); r.onerror = () => setListening(false); setListening(true); r.start();
  };
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Ask Meetrix" subtitle="Ask about your recorded meetings, decisions and next steps" />
      <Box>
        <div className="min-h-[300px] max-h-[460px] overflow-y-auto space-y-3 mb-3">
          {!log.length && <p className="text-sm text-slate-500">Try: “What did we decide about the NCLT order?” or “What tasks came out of the board call?”</p>}
          {log.map((m, i) => (
            <div key={i} className={m.role === 'me' ? 'text-right' : ''}>
              <div className={`inline-block max-w-[85%] text-left text-sm px-3 py-2 border ${m.role === 'me' ? 'text-white' : m.error ? 'border-red-300 bg-red-50 text-red-700' : 'bg-slate-50 dark:bg-slate-900 border-slate-200 dark:border-slate-700'}`} style={m.role === 'me' ? { background: NAVY, borderColor: NAVY } : undefined}>
                <p className="whitespace-pre-wrap">{m.text}</p>
                {m.sources?.length > 0 && <p className="mt-2 text-[11px] text-slate-500">From: {m.sources.map((s) => <button key={s.id} onClick={() => nav(`/meetrix/meetings?open=${s.id}`)} className="underline mr-2" style={{ color: NAVY }}>{s.title}</button>)}</p>}
              </div></div>))}
          {busy && <Loader2 className="h-4 w-4 animate-spin" style={{ color: NAVY }} />}<div ref={end} />
        </div>
        <div className="flex gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && ask()} placeholder="Type or speak your question…" className="flex-1 border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-3 py-2 text-sm rounded-none" />
          {speechSupported() && <Button variant="outline" onClick={listen} disabled={listening} className="rounded-none"><Mic className={`h-4 w-4 ${listening ? 'animate-pulse text-red-600' : ''}`} /></Button>}
          <Button onClick={() => ask()} disabled={busy} className="rounded-none text-white" style={{ background: NAVY }}><Send className="h-4 w-4 mr-1.5" />Ask</Button>
        </div>
        <p className="text-[11px] text-slate-500 mt-2">Answers use only your own recorded meetings. For legal matters, confirm with your counsel.</p>
      </Box>
    </div>
  );
}
