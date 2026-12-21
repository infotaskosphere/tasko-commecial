// First sign-in on a Windows computer: "To continue, please download". The pop-up can't be closed until this person
// has the Taskosphere desktop app signed in (the server says so: /api/desktop/gate). After Download it waits and
// closes by itself as soon as the person signs in on the app's own window. Phones, Macs and Linux are never asked;
// Admins can switch the pop-up off or exempt someone in Settings > Desktop Agent. The Super Admin can skip it for
// today, so the firm can never be locked out.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext';
import { AGENT_DOWNLOAD_URL, setAgentEnabledInThisBrowser } from '@/lib/desktopAgent';

const LOGO = '/taskosphere-app.png';

function isWindowsDesktop() {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : '';
  return /Windows NT/i.test(ua) && !/Mobile|Android|iPhone|iPad|Windows Phone/i.test(ua);
}

const skipKey = (uid) => `ts_desktop_app_skip_${uid}`;
const today = () => new Date().toISOString().slice(0, 10);

export default function DesktopAppGate() {
  const { user, logout } = useAuth();
  const [gate, setGate] = useState(null);          // server answer
  const [phase, setPhase] = useState('ask');       // ask | waiting
  const timer = useRef(null);
  const uid = user?.id;

  const check = useCallback(async () => {
    try {
      const { data } = await api.get('/desktop/gate', { _silent: true, timeout: 20000 });
      setGate(data);
      return data;
    } catch {
      return null;                                   // never block anyone because the check itself failed
    }
  }, []);

  useEffect(() => {
    if (!uid || !isWindowsDesktop()) return undefined;
    let live = true;
    let skipped = false;
    try { skipped = localStorage.getItem(skipKey(uid)) === today(); } catch { /* private mode */ }
    if (skipped) return undefined;
    check().then((g) => {
      if (!live || !g || !g.required || g.connected) return;
      timer.current = setInterval(async () => {
        const n = await check();
        if (n && (n.connected || !n.required)) {
          clearInterval(timer.current);
          if (n.connected) {
            setAgentEnabledInThisBrowser(true);
            toast.success(`This computer is connected${n.machine_name ? ` (${n.machine_name})` : ''}. You won't be asked again here.`);
          }
        }
      }, 3000);
    });
    return () => { live = false; clearInterval(timer.current); };
  }, [uid, check]);

  if (!gate || !gate.required || gate.connected || !isWindowsDesktop()) return null;

  const download = () => {
    setPhase('waiting');
    const a = document.createElement('a');
    a.href = gate.download_url || AGENT_DOWNLOAD_URL;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };
  const skipToday = () => {
    try { localStorage.setItem(skipKey(uid), today()); } catch { /* private mode */ }
    clearInterval(timer.current);
    setGate({ ...gate, required: false });
  };

  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-[rgba(11,42,74,0.6)] p-4 backdrop-blur-sm" role="presentation">
      <div role="dialog" aria-modal="true" aria-labelledby="desktop-gate-title" className="w-full max-w-[520px] overflow-hidden rounded-2xl bg-white shadow-2xl dark:bg-slate-900">
        <div className="flex flex-col items-center gap-4 px-8 pb-7 pt-9 text-center">
          <div className="flex h-[76px] w-[76px] items-center justify-center rounded-[20px] bg-blue-50 dark:bg-slate-800">
            <img src={LOGO} alt="Taskosphere" className="h-[54px] w-[54px] object-contain" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
          </div>
          {phase === 'ask' ? (
            <>
              <h1 id="desktop-gate-title" className="m-0 text-[26px] font-extrabold text-slate-900 dark:text-white">To continue, please download</h1>
              <p className="m-0 text-[15px] leading-relaxed text-slate-600 dark:text-slate-300">
                Your firm needs the Taskosphere desktop app on this computer. It installs and opens by itself, then you sign in with your OneNexa e-mail and password.
              </p>
              <button type="button" onClick={download} className="mt-1 inline-flex h-[52px] w-full items-center justify-center gap-2.5 rounded-xl bg-blue-700 text-base font-bold text-white hover:bg-blue-800">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3v12M7 10l5 5 5-5M5 21h14" /></svg>
                Download Taskosphere for Windows
              </button>
              <p className="m-0 text-[12.5px] text-slate-500 dark:text-slate-400">Windows 10 or 11 · no administrator rights needed · once per computer</p>
            </>
          ) : (
            <>
              <div className="h-9 w-9 animate-spin rounded-full border-4 border-blue-100 border-t-blue-700 motion-reduce:animate-none" role="status" aria-label="Waiting" />
              <h1 id="desktop-gate-title" className="m-0 text-[24px] font-extrabold text-slate-900 dark:text-white">Open the downloaded file</h1>
              <ol className="m-0 w-full list-none space-y-2.5 p-0 text-left text-[14px] text-slate-700 dark:text-slate-200">
                <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-emerald-100 text-xs font-bold text-emerald-700">✓</span>Downloaded: <b>TaskosphereAgentSetup.exe</b></li>
                <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-blue-100 text-xs font-bold text-blue-700">2</span><span>Click it in your browser's downloads (top-right, or bottom of the window). It installs by itself.</span></li>
                <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-slate-100 text-xs font-bold text-slate-600">3</span><span>Sign in on the Taskosphere window that opens. This page then opens by itself.</span></li>
              </ol>
              <div className="w-full rounded-xl border border-dashed border-amber-400 bg-amber-50 px-4 py-3 text-left text-[13px] leading-relaxed text-amber-900">
                <b>"Windows protected your PC"?</b> Click <b>More info</b>, then <b>Run anyway</b>.
              </div>
              <button type="button" onClick={download} className="text-[13px] font-semibold text-blue-700 underline">Download again</button>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-8 py-3.5 text-[12.5px] text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
          <span>Can't install here? Ask your Admin to exempt you.</span>
          <span className="flex gap-3">
            {gate.can_skip_today ? <button type="button" onClick={skipToday} className="font-semibold text-blue-700 underline">Skip for today</button> : null}
            <button type="button" onClick={() => logout()} className="font-semibold text-slate-700 underline dark:text-slate-200">Sign out</button>
          </span>
        </div>
      </div>
    </div>
  );
}
