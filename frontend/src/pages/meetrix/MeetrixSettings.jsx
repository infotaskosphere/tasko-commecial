import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Check } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Box, MeetrixBanner, NAVY, useMeetrixPrefs } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

const Row = ({ checked, onChange, title, hint }) => (
  <label className="flex items-start gap-3 py-2.5 cursor-pointer border-b last:border-0 border-slate-100 dark:border-slate-700"><Checkbox checked={!!checked} onCheckedChange={(v) => onChange(!!v)} className="mt-0.5" /><span><b className="text-sm">{title}</b><span className="block text-xs text-slate-500">{hint}</span></span></label>
);

export default function MeetrixSettings() {
  const { prefs, save } = useMeetrixPrefs(); const [p, setP] = useState(null); const [st, setSt] = useState(null);
  useEffect(() => { if (prefs) setP(prefs); }, [prefs]); useEffect(() => { meetrixApi.status().then(setSt).catch(() => {}); }, []);
  if (!p) return null;
  const set = (k) => (v) => setP((x) => ({ ...x, [k]: v }));
  const submit = async () => { try { await save({ accepted: true, mic: p.mic, ask_before_recording: p.ask_before_recording, agent_dictation: p.agent_dictation, learn: p.learn, informed_participants: true, engine_mode: p.engine_mode, confidence_threshold: Number(p.confidence_threshold), language: p.language }); toast.success('Settings saved'); } catch (e) { toast.error(meetrixError(e)); } };
  const sel = 'border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-2 py-2 text-sm rounded-none';
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Meetrix Settings" subtitle="Permissions, speech engine and language" />
      <Box title="Permissions">
        <Row checked={p.mic} onChange={set('mic')} title="Microphone" hint="Used only while you press Start or use the dictation key." />
        <Row checked={p.ask_before_recording} onChange={set('ask_before_recording')} title="Ask me before recording" hint="Shows a pop-up when a meeting is detected. It never records without your Yes." />
        <Row checked={p.agent_dictation} onChange={set('agent_dictation')} title="Desktop agent dictation" hint="Type into any Windows app. Needs the Taskosphere desktop agent." />
        <Row checked={p.learn} onChange={set('learn')} title="Learn from my corrections" hint="Your names and terms, private to you." />
      </Box>
      <Box title="Speech engine">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <select className={sel} value={p.engine_mode} onChange={(e) => set('engine_mode')(e.target.value)}>
            <option value="free_first">Free browser engine first, Gemini for hard parts (recommended)</option><option value="gemini_only">Gemini only (confidential meetings)</option><option value="free_only">Free browser engine only</option></select>
          <select className={sel} value={p.language} onChange={(e) => set('language')(e.target.value)}><option value="auto">English (auto)</option><option value="hi-IN">Hindi</option><option value="mixed">Hindi + English (mixed)</option><option value="gu-IN">Gujarati</option></select>
        </div>
        <label className="block text-sm mt-4">Send a part to Gemini when free-engine confidence is below <b>{Math.round(p.confidence_threshold * 100)}%</b>
          <input type="range" min="0.4" max="0.95" step="0.05" value={p.confidence_threshold} onChange={(e) => set('confidence_threshold')(e.target.value)} className="block w-64 mt-1" /></label>
        <p className="text-xs text-slate-500 mt-3">The free engine in Chrome and Edge sends audio to Google’s servers. For confidential meetings choose “Gemini only”, which sends audio only through your Meetrix server.</p>
        <p className="text-xs mt-2">Gemini: {st ? (st.gemini_configured ? <span className="text-green-700 font-semibold">connected ({st.model})</span> : <span className="text-amber-700 font-semibold">not set up. Your administrator adds MEETRIX_GEMINI_API_KEY on the server.</span>) : '…'}</p>
        <p className="text-xs mt-1">Backup speech engine (Groq Whisper): {st ? (st.groq_configured ? <span className="text-green-700 font-semibold">connected</span> : <span className="text-amber-700 font-semibold">not set up. Your administrator adds MEETRIX_GROQ_API_KEY on the server.</span>) : '…'}</p>
      </Box>
      <Button onClick={submit} className="rounded-none text-white" style={{ background: NAVY }}><Check className="h-4 w-4 mr-1.5" />Save settings</Button>
    </div>
  );
}
