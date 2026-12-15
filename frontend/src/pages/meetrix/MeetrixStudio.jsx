import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { Check, Mic, Square } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { CompanyPicker, MEETING_TYPES, meetingTitle, Box, MeetrixBanner, NAVY, SessionPanel, fmtDur, useMeetrixPrefs } from '@/components/meetrix/MeetrixCommon';
import { SpeechSession } from '@/lib/meetrixSpeech';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

export default function MeetrixStudio() {
  const { prefs } = useMeetrixPrefs();
  const location = useLocation(); const navigate = useNavigate(); const autoStarted = useRef(false);
  const [title, setTitle] = useState('');
  const readLast = () => { try { return JSON.parse(localStorage.getItem('meetrix_last_filing') || '{}'); } catch { return {}; } };
  const [company, setCompany] = useState(() => ({ id: readLast().id || '', name: readLast().name || '' }));
  const [mtype, setMtype] = useState(() => readLast().type || 'Board Meeting');
  const titleTouched = useRef(false);
  useEffect(() => { if (!titleTouched.current) setTitle(meetingTitle(mtype, company.name)); }, [company.name, mtype]);
  const [informed, setInformed] = useState(false);
  const [language, setLanguage] = useState('auto');
  const [recording, setRecording] = useState(false);
  const [segments, setSegments] = useState([]);
  const [interim, setInterim] = useState('');
  const [status, setStatus] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const [finished, setFinished] = useState(null);
  const eng = useRef(null); const sid = useRef(null); const saveTimer = useRef(null); const tick = useRef(null);
  useEffect(() => { if (prefs?.language) setLanguage(prefs.language); }, [prefs?.language]);
  useEffect(() => {
    if (!location.state?.autostart || autoStarted.current || !prefs) return;
    autoStarted.current = true;
    navigate(location.pathname, { replace: true, state: null });
    setInformed(!!prefs.informed_participants);
    start(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefs]);
  useEffect(() => () => { clearInterval(saveTimer.current); clearInterval(tick.current); eng.current?.stop?.(); }, []);

  const autosave = useCallback(async () => {
    if (!sid.current || !eng.current) return;
    try { await meetrixApi.saveSession(sid.current, { segments: eng.current.segments, duration_sec: Math.round((Date.now() - eng.current.startedAt) / 1000) }); } catch { /* retried next tick */ }
  }, []);

  const start = async (direct = false) => {
    if (!prefs?.accepted || !prefs.mic) { toast.error('Allow the microphone in the Meetrix permissions first (Meetrix Settings).'); return; }
    // The Record button on the dashboard starts straight away when the user has already confirmed,
    // in Meetrix permissions, that participants are told about recordings.
    const isInformed = informed || (direct === true && !!prefs.informed_participants);
    if (!isInformed) { toast.error('Tick "Participants informed" before recording a meeting.'); return; }
    try {
      const s = await meetrixApi.createSession({ type: 'meeting', title: title.trim(), language, participants_informed: true, client_id: company.id, client_name: company.name, meeting_type: company.name ? mtype : '' });
      try { localStorage.setItem('meetrix_last_filing', JSON.stringify({ id: company.id, name: company.name, type: mtype })); } catch { /* optional convenience */ }
      sid.current = s.id; setSegments([]); setFinished(null);
      eng.current = new SpeechSession({ mode: prefs.engine_mode, language, threshold: prefs.confidence_threshold, windowMs: language === 'mixed' ? 6000 : 10000, onInterim: setInterim, onSegments: setSegments, onStatus: setStatus, onError: (m) => toast.error(m) });
      await eng.current.start();
      setRecording(true); setElapsed(0);
      tick.current = setInterval(() => setElapsed((e) => e + 1), 1000);
      saveTimer.current = setInterval(autosave, 15000);
    } catch (e) { toast.error(e?.message && !e?.response ? e.message : meetrixError(e)); eng.current = null; }
  };
  const stop = async () => {
    clearInterval(saveTimer.current); clearInterval(tick.current); setRecording(false); setInterim('');
    try {
      const out = await eng.current.stop(); setSegments(out.segments);
      const saved = await meetrixApi.saveSession(sid.current, { segments: out.segments, duration_sec: out.durationSec, status: 'done' });
      setFinished(saved); toast.success('Meeting saved');
    } catch (e) { toast.error(meetrixError(e)); }
    eng.current = null;
  };

  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Live Studio" subtitle="Speak, and Meetrix writes minutes, tasks and leads for you" />
      <Box>
        <div className="flex flex-wrap items-center gap-3 mb-3">
          <span className="text-xs font-bold tracking-wide" style={{ color: NAVY }}>FILE UNDER</span>
          <CompanyPicker value={company} onChange={setCompany} disabled={recording} className="w-[300px] max-w-full" />
          <select value={mtype} onChange={(e) => setMtype(e.target.value)} disabled={recording} data-testid="meeting-type" className="border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-2 py-2 text-sm rounded-none">
            {MEETING_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          {!company.name && <span className="text-[11px] text-slate-500">Optional. Meetings with no company go to "No company chosen".</span>}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {!recording
            ? <Button onClick={() => start()} className="rounded-none text-white" style={{ background: NAVY }}><Check className="h-4 w-4 mr-1.5" />Start Recording</Button>
            : <Button onClick={stop} className="rounded-none text-white bg-red-600 hover:bg-red-700"><Square className="h-4 w-4 mr-1.5" />Stop &amp; Save</Button>}
          <input value={title} onChange={(e) => { titleTouched.current = !!e.target.value; setTitle(e.target.value); }} disabled={recording} placeholder="Meeting title" className="border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-3 py-2 text-sm rounded-none flex-1 min-w-[220px]" />
          <select value={language} onChange={(e) => setLanguage(e.target.value)} disabled={recording} className="border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-2 py-2 text-sm rounded-none">
            <option value="auto">English (auto)</option><option value="hi-IN">Hindi</option><option value="mixed">Hindi + English (mixed)</option><option value="gu-IN">Gujarati</option>
          </select>
          {recording && <span className="text-xs font-semibold text-red-600 flex items-center gap-1"><Mic className="h-3.5 w-3.5 animate-pulse" />REC {fmtDur(elapsed)}</span>}
        </div>
        <label className="flex items-center gap-2 mt-3 text-sm cursor-pointer w-fit"><Checkbox checked={informed} onCheckedChange={(v) => setInformed(!!v)} disabled={recording} />Participants have been informed that this meeting is being recorded</label>
        {prefs && <p className="text-[11px] text-slate-500 mt-2">Engine: {prefs.engine_mode === 'gemini_only' ? 'Gemini only (confidential)' : prefs.engine_mode === 'free_only' ? 'Free browser engine only' : 'Free browser engine first, Gemini for hard-to-read parts'}.</p>}
        {status && <p className="text-xs text-amber-700 mt-1">{status}</p>}
      </Box>
      {(recording || (segments.length > 0 && !finished)) && (
        <Box title="Live transcript">
          <div className="text-sm leading-relaxed space-y-1 max-h-[360px] overflow-y-auto">
            {segments.map((g, i) => <p key={i} className={g.needs_review ? 'text-amber-700' : ''}>{g.text}{g.engine === 'gemini' && <span className="ml-1 text-[10px] text-indigo-600 font-semibold">[Gemini]</span>}{g.needs_review && <span className="ml-1 text-[10px]">[needs review]</span>}</p>)}
            {interim && <p className="text-slate-400">{interim}…</p>}
            {!segments.length && !interim && <p className="text-slate-400">Listening…</p>}
          </div>
        </Box>)}
      {finished && <SessionPanel session={finished} />}
    </div>
  );
}
