import React, { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Check, Copy, Mic, Square } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Box, MeetrixBanner, NAVY, useMeetrixPrefs } from '@/components/meetrix/MeetrixCommon';
import { SpeechSession } from '@/lib/meetrixSpeech';
import { smartClean } from '@/lib/meetrixText';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

export default function MeetrixDictation() {
  const { prefs } = useMeetrixPrefs();
  const [on, setOn] = useState(false); const [text, setText] = useState(''); const [interim, setInterim] = useState(''); const [status, setStatus] = useState('');
  const [level, setLevel] = useState(0); const [reps, setReps] = useState([]); const eng = useRef(null); const base = useRef('');
  useEffect(() => { meetrixApi.vocab().then((v) => setReps(v.replacements)).catch(() => {}); return () => eng.current?.stop?.(); }, []);
  const start = async () => {
    if (!prefs?.accepted || !prefs.mic) { toast.error('Allow the microphone in the Meetrix permissions first.'); return; }
    base.current = text ? `${text.trim()}\n` : '';
    try {
      eng.current = new SpeechSession({ mode: prefs.engine_mode, language: prefs.language, threshold: prefs.confidence_threshold, windowMs: 5000, onLevel: setLevel, onInterim: setInterim,
        onSegments: (segs) => setText(smartClean(`${base.current}${segs.map((g) => g.text).join(' ')}`, reps)), onStatus: setStatus, onError: (m) => toast.error(m) });
      await eng.current.start(); setOn(true);
    } catch (e) { toast.error(e?.message || meetrixError(e)); }
  };
  const stop = async () => {
    setOn(false); setInterim(''); setLevel(0);
    const out = await eng.current.stop(); eng.current = null;
    const raw = smartClean(`${base.current}${out.segments.map((g) => g.text).join(' ')}`, reps);
    setText(raw);
    if (raw.trim().length < 12) return;
    setStatus('Polishing…');
    try { const r = await meetrixApi.polish(raw); if (r?.polished && r.text) setText(r.text); setStatus(''); } catch { setStatus(''); }   // the tidy-up is a bonus: keep the plain text if it fails
  };
  const save = async () => { try { const s = await meetrixApi.createSession({ type: 'dictation', title: text.slice(0, 40) || 'Dictation' }); await meetrixApi.saveSession(s.id, { segments: text.split('\n').filter(Boolean).map((t) => ({ text: t, engine: 'browser' })), status: 'done' }); toast.success('Saved to History'); } catch (e) { toast.error(meetrixError(e)); } };
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Voice Notes & Dictation" subtitle="Speak and it types. Say “new line”, “full stop”, or “delete that”" />
      <Box>
        <div className="flex flex-wrap items-center gap-3">
          {!on ? <Button onClick={start} className="rounded-none text-white" style={{ background: NAVY }}><Mic className="h-4 w-4 mr-1.5" />Start dictating</Button>
            : <Button onClick={stop} className="rounded-none text-white bg-red-600 hover:bg-red-700"><Square className="h-4 w-4 mr-1.5" />Stop</Button>}
          <Button variant="outline" className="rounded-none" disabled={!text} onClick={() => { navigator.clipboard.writeText(text); toast.success('Copied'); }}><Copy className="h-4 w-4 mr-1.5" />Copy</Button>
          <Button variant="outline" className="rounded-none" disabled={!text} onClick={save}><Check className="h-4 w-4 mr-1.5" />Save to History</Button>
          <span className="text-[11px] text-slate-500">Tip: press Ctrl+Shift+Space on any text box in the app to dictate into it.</span>
        </div>
        {on && (
          <div className="mt-3 flex items-center gap-3" data-testid="dictation-level">
            <span className="text-xs font-semibold text-red-600 flex items-center gap-1"><Mic className="h-3.5 w-3.5 animate-pulse" />Listening… speak now</span>
            <div className="h-2 w-48 bg-slate-200 dark:bg-slate-700"><div className="h-2 transition-all" style={{ width: `${Math.min(100, Math.round(level * 1600))}%`, background: level > 0.015 ? '#16a34a' : '#94a3b8' }} /></div>
            <span className="text-[11px] text-slate-500">{level > 0.015 ? 'Microphone hears you' : 'Microphone is quiet'}</span>
          </div>
        )}
        {status && <p className="text-xs text-amber-700 mt-2">{status}</p>}
        <textarea value={interim ? `${text}${text ? ' ' : ''}${interim}` : text} onChange={(e) => setText(e.target.value)} rows={14} placeholder="Your words appear here…" className="w-full mt-3 border border-slate-300 dark:border-slate-600 dark:bg-slate-900 p-3 text-sm rounded-none" />
      </Box>
    </div>
  );
}
