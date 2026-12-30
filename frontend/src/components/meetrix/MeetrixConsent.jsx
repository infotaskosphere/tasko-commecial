// First-login permission pop-up (only when the company has Meetrix), the "record this meeting?" prompt, and the
// Ctrl+Shift+Space dictation hotkey. Mounted once in the app layout; renders nothing for users without Meetrix.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Check } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { useAuth } from '@/contexts/AuthContext';
import { hasModuleAccess } from '@/lib/commercialPermissionMatrix';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';
import { SpeechSession } from '@/lib/meetrixSpeech';
import { smartClean } from '@/lib/meetrixText';

const NAVY = '#0D3B66';
const SNOOZE = 'meetrix_consent_later';

function Opt({ checked, onChange, title, hint }) {
  return <label className="flex items-start gap-3 border border-slate-200 p-3 mb-2 cursor-pointer"><Checkbox checked={!!checked} onCheckedChange={(v) => onChange(!!v)} className="mt-0.5" /><span className="text-sm"><b>{title}</b><span className="block text-xs text-slate-500">{hint}</span></span></label>;
}

export default function MeetrixConsent() {
  const { user, isPlatformOwner } = useAuth();
  const nav = useNavigate();
  const allowed = !!user && (isPlatformOwner || hasModuleAccess(user, 'meetrix'));
  const [prefs, setPrefs] = useState(null); const [form, setForm] = useState(null); const [saving, setSaving] = useState(false);
  const [detected, setDetected] = useState(null);
  const hot = useRef(null);

  useEffect(() => { if (allowed) meetrixApi.prefs().then((p) => { setPrefs(p); setForm({ ...p, informed_participants: true }); }).catch(() => {}); }, [allowed]);
  const show = allowed && prefs && !prefs.accepted && !sessionStorage.getItem(SNOOZE);

  // Other sources (e.g. the desktop agent) can announce a meeting: window.dispatchEvent(new CustomEvent('meetrix:meeting-detected', { detail: { app: 'Google Meet' } }))
  useEffect(() => {
    if (!allowed) return undefined;
    const on = (e) => { if (prefs?.accepted && prefs.ask_before_recording && !sessionStorage.getItem(`meetrix_never_${e.detail?.app}`)) setDetected(e.detail || {}); };
    window.addEventListener('meetrix:meeting-detected', on); return () => window.removeEventListener('meetrix:meeting-detected', on);
  }, [allowed, prefs]);

  // Dictate into whichever text box is focused: Ctrl+Shift+Space to start, again to stop.
  const toggleDictation = useCallback(async () => {
    if (hot.current) { const { eng, el, base } = hot.current; hot.current = null; toast.dismiss('mx-dict'); const out = await eng.stop(); const raw = smartClean(out.segments.map((g) => g.text).join(' ')); put(el, base, raw);
      if (raw.length >= 12) { try { const r = await meetrixApi.polish(raw); if (r?.polished && r.text && (el.isContentEditable ? el.textContent : el.value).includes(raw)) put(el, base, r.text); } catch { /* keep plain text */ } }
      return; }
    const el = document.activeElement;
    if (!el || !(el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && /^(text|search|)$/.test(el.type)) || el.isContentEditable)) { toast.info('Click a text box first, then press Ctrl+Shift+Space.'); return; }
    const base = el.isContentEditable ? el.textContent : el.value;
    const eng = new SpeechSession({ mode: prefs.engine_mode, language: prefs.language, threshold: prefs.confidence_threshold, onSegments: (s) => put(el, base, smartClean(s.map((g) => g.text).join(' '))), onError: (m) => toast.error(m) });
    try { await eng.start(); hot.current = { eng, el, base }; toast.message('Meetrix is listening… press Ctrl+Shift+Space to stop', { id: 'mx-dict', duration: Infinity }); } catch (e) { toast.error(e?.message || meetrixError(e)); }
  }, [prefs]);
  useEffect(() => {
    if (!allowed || !prefs?.accepted || !prefs.mic) return undefined;
    const k = (e) => { if (e.ctrlKey && e.shiftKey && e.code === 'Space') { e.preventDefault(); toggleDictation(); } };
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k);
  }, [allowed, prefs, toggleDictation]);

  const save = async () => {
    setSaving(true);
    try { const next = await meetrixApi.savePrefs({ accepted: true, mic: form.mic, ask_before_recording: form.ask_before_recording, agent_dictation: form.agent_dictation, learn: form.learn, informed_participants: form.informed_participants }); setPrefs(next); toast.success('Meetrix permissions saved'); }
    catch (e) { toast.error(meetrixError(e)); } finally { setSaving(false); }
  };

  if (show && form) {
    return (
      <div className="fixed inset-0 z-[100] bg-slate-900/55 flex items-center justify-center p-4">
        <div className="bg-white w-full max-w-[560px] border-2" style={{ borderColor: NAVY }}>
          <div className="flex items-center gap-3 px-5 py-3 text-white" style={{ background: NAVY }}><img src="/meetrix/meetrix-logo-light.webp" alt="Meetrix" width="960" height="320" className="h-8 w-auto" /><b>Welcome to Meetrix — your permissions</b></div>
          <div className="p-5">
            <p className="text-sm text-slate-600 mb-3">Your company has Meetrix. Choose what it may do. You can change this any time in Meetrix Settings.</p>
            <Opt checked={form.mic} onChange={(v) => setForm({ ...form, mic: v })} title="Microphone" hint="Only while you press Start or use the dictation key." />
            <Opt checked={form.ask_before_recording} onChange={(v) => setForm({ ...form, ask_before_recording: v })} title="Ask me before recording" hint="A pop-up when a meeting is detected. It never records without your Yes." />
            <Opt checked={form.agent_dictation} onChange={(v) => setForm({ ...form, agent_dictation: v })} title="Desktop agent dictation" hint="Type into any Windows app (needs the Taskosphere agent)." />
            <Opt checked={form.learn} onChange={(v) => setForm({ ...form, learn: v })} title="Learn from my corrections" hint="Your names and terms, kept private to you." />
            <Opt checked={form.informed_participants} onChange={(v) => setForm({ ...form, informed_participants: v })} title="I will inform participants before recording a meeting" hint="Required to continue." />
            <div className="flex gap-2 mt-4">
              <Button onClick={save} disabled={saving || !form.informed_participants} className="rounded-none text-white" style={{ background: NAVY }}><Check className="h-4 w-4 mr-1.5" />Save and continue</Button>
              <Button variant="outline" className="rounded-none" onClick={() => { sessionStorage.setItem(SNOOZE, '1'); setPrefs({ ...prefs }); }}>Decide later</Button>
            </div>
          </div>
        </div>
      </div>
    );
  }
  if (detected) {
    return (
      <div className="fixed bottom-6 right-6 z-[90] w-[340px] bg-white border-2 shadow-xl p-4" style={{ borderColor: NAVY }}>
        <p className="font-bold text-sm" style={{ color: NAVY }}>Meetrix noticed a meeting</p>
        <p className="text-xs text-slate-600 my-2">{detected.app ? `${detected.app} has started. ` : ''}Record it for minutes? Nothing is recorded unless you say yes.</p>
        <div className="flex items-center gap-2">
          <Button size="sm" className="rounded-none text-white" style={{ background: NAVY }} onClick={() => { setDetected(null); nav('/meetrix/studio'); }}><Check className="h-3.5 w-3.5 mr-1" />Record</Button>
          <Button size="sm" variant="outline" className="rounded-none" onClick={() => setDetected(null)}>Not now</Button>
          <button className="text-[11px] text-slate-500 underline" onClick={() => { sessionStorage.setItem(`meetrix_never_${detected.app}`, '1'); setDetected(null); }}>Never for this app</button>
        </div>
      </div>
    );
  }
  return null;
}

function put(el, base, spoken) {
  const next = `${base}${base && spoken && !/\s$/.test(base) ? ' ' : ''}${spoken}`;
  if (el.isContentEditable) { el.textContent = next; el.dispatchEvent(new Event('input', { bubbles: true })); return; }
  const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, next);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}
