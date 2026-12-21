// First sign-in on a Windows computer: "To continue, please download". Built from the app's standard pop-up (navy
// header band, plain body, light footer), with no close button and no way round it: Escape and clicks outside do
// nothing. It stays until this person's Taskosphere desktop app is signed in and running (the server says so:
// /api/desktop/gate), then closes by itself and shows "Welcome back!" (held back at sign-in until then).
// Phones, Macs and Linux are never asked; an Admin can switch it off or exempt a person in Settings > Desktop Agent.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Monitor } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import api from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext';
import { AGENT_DOWNLOAD_URL, setAgentEnabledInThisBrowser } from '@/lib/desktopAgent';

export const WELCOME_AFTER_GATE_KEY = 'ts_welcome_after_desktop_app';

export function isWindowsDesktop() {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : '';
  return /Windows NT/i.test(ua) && !/Mobile|Android|iPhone|iPad|Windows Phone/i.test(ua);
}

/** Login: does this sign-in have to set up the desktop app first? (Then "Welcome back!" waits for it.) */
export async function desktopAppNeeded() {
  if (!isWindowsDesktop()) return false;
  try {
    const { data } = await api.get('/desktop/gate', { _silent: true, timeout: 15000 });
    return !!(data && data.required && !data.connected);
  } catch {
    return false;
  }
}

function welcomeIfHeld() {
  try {
    if (sessionStorage.getItem(WELCOME_AFTER_GATE_KEY) === '1') {
      sessionStorage.removeItem(WELCOME_AFTER_GATE_KEY);
      toast.success('Welcome back!');
    }
  } catch { /* private mode */ }
}

const stop = (e) => e.preventDefault();

export default function DesktopAppGate() {
  const { user, logout } = useAuth();
  const [gate, setGate] = useState(null);
  const [phase, setPhase] = useState('ask');          // ask | waiting
  const timer = useRef(null);
  const uid = user?.id;

  const check = useCallback(async () => {
    try {
      const { data } = await api.get('/desktop/gate', { _silent: true, timeout: 20000 });
      setGate(data);
      return data;
    } catch {
      return null;                                      // never block anyone because the check itself failed
    }
  }, []);

  useEffect(() => {
    if (!uid) return undefined;
    if (!isWindowsDesktop()) { welcomeIfHeld(); return undefined; }
    let live = true;
    check().then((g) => {
      if (!live) return;
      if (!g || !g.required || g.connected) { welcomeIfHeld(); return; }
      timer.current = setInterval(async () => {
        const n = await check();
        if (n && (n.connected || !n.required)) {
          clearInterval(timer.current);
          if (n.connected) {
            setAgentEnabledInThisBrowser(true);
            toast.success(`This computer is connected${n.machine_name ? ` (${n.machine_name})` : ''}.`);
          }
          welcomeIfHeld();
        }
      }, 3000);
    });
    return () => { live = false; clearInterval(timer.current); };
  }, [uid, check]);

  const open = !!(gate && gate.required && !gate.connected && isWindowsDesktop());

  const download = () => {
    setPhase('waiting');
    const a = document.createElement('a');
    a.href = gate?.download_url || AGENT_DOWNLOAD_URL;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  return (
    <Dialog open={open} onOpenChange={() => {}}>
      <DialogContent hideClose className="max-w-lg" onEscapeKeyDown={stop} onPointerDownOutside={stop} onInteractOutside={stop}>
        <DialogHeader icon={Monitor} eyebrow="One-time setup on this computer">
          <DialogTitle>{phase === 'ask' ? 'To continue, please download' : 'Open the downloaded file'}</DialogTitle>
          <DialogDescription>
            {phase === 'ask'
              ? 'Your firm needs the Taskosphere desktop app on this computer. It installs and opens by itself, then you sign in with your OneNexa e-mail and password.'
              : 'Taskosphere is downloading. This window closes by itself as soon as you sign in on the desktop app.'}
          </DialogDescription>
        </DialogHeader>

        {phase === 'ask' ? (
          <div className="flex items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/60">
            <img src="/taskosphere-app.png" alt="" className="h-12 w-12 flex-none object-contain" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
            <div className="min-w-0 text-sm">
              <p className="font-semibold text-slate-900 dark:text-white">Taskosphere for Windows</p>
              <p className="text-slate-500 dark:text-slate-400">Windows 10 or 11 · no administrator rights needed · once per computer</p>
            </div>
          </div>
        ) : (
          <div className="grid gap-3">
            <ol className="m-0 grid list-none gap-2.5 p-0 text-sm text-slate-700 dark:text-slate-200">
              <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-emerald-100 text-xs font-bold text-emerald-700">1</span><span>Downloaded: <b>TaskosphereAgentSetup.exe</b></span></li>
              <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-blue-100 text-xs font-bold text-blue-700">2</span><span>Click it in your browser's downloads. It installs by itself in about 10 seconds.</span></li>
              <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-slate-100 text-xs font-bold text-slate-600 dark:bg-slate-700 dark:text-slate-200">3</span><span>Sign in on the Taskosphere window that opens.</span></li>
            </ol>
            <p className="m-0 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-[13px] leading-relaxed text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
              <b>"Windows protected your PC"?</b> Click <b>More info</b>, then <b>Run anyway</b>.
            </p>
            <p className="m-0 flex items-center gap-2 text-xs text-slate-500" role="status">
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-blue-200 border-t-blue-700 motion-reduce:animate-none" aria-hidden="true" />
              Waiting for the desktop app…
            </p>
          </div>
        )}

        <DialogFooter className="sm:justify-between">
          <Button variant="ghost" onClick={() => logout()}>Sign out</Button>
          <Button onClick={download} className="bg-blue-700 text-white hover:bg-blue-800">
            <Download className="mr-2 h-4 w-4" />{phase === 'ask' ? 'Download Taskosphere' : 'Download again'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
