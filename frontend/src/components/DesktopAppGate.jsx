// First sign-in on a Windows computer: "To continue, please download". Built from the app's standard pop-up (navy
// header band, plain body, light footer), with no close button and no way round it: Escape and clicks outside do
// nothing. Nothing opens on the desktop: once the app is installed, this pop-up connects it to the person's account
// by itself (it asks the app on this computer for a code and approves it with this sign-in), then shows the next step
// for the person's role, here in the pop-up:
//   Super Admin: connect a drive for Documents Depot (or skip it), complete your details, Finish.
//   Admin:       the same; the drive only while no Super Admin has shared one.
//   User:        Finish.
// "Welcome back!" (held back at sign-in) shows when the pop-up closes. Phones, Macs and Linux are never asked; an
// Admin can switch the pop-up off or exempt a person in Settings > Desktop Agent.
// Inside the OneNexa software the desktop agent is built in, so there is never anything to download there: a Super
// Admin or Admin who has not chosen a drive on that computer is asked for it once, after sign-in.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle2, Download, FolderOpen, HardDrive, Loader2, Monitor } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import api, { getErrorMessage } from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext';
import { AGENT_DOWNLOAD_URL, agentEnabledInThisBrowser, agentWeb, autoConnectThisComputer, getAgentHealth, localAccessBlocked, setAgentEnabledInThisBrowser } from '@/lib/desktopAgent';

export const WELCOME_AFTER_GATE_KEY = 'ts_welcome_after_desktop_app';

export function isWindowsDesktop() {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : '';
  return /Windows NT/i.test(ua) && !/Mobile|Android|iPhone|iPad|Windows Phone/i.test(ua);
}

/** True inside the OneNexa software (it gives OneNexa's own pages this bridge). The desktop agent is built into it. */
export function insideOneNexaSoftware() {
  return typeof window !== 'undefined' && !!window.onenexaDesktop;
}

const driveAskedKey = (uid) => `onenexa_drive_setup_done:${uid}`;
const driveAsked = (uid) => { try { return localStorage.getItem(driveAskedKey(uid)) === '1'; } catch { return false; } };
const setDriveAsked = (uid) => { try { localStorage.setItem(driveAskedKey(uid), '1'); } catch { /* private mode */ } };

/** Login: does this sign-in have to set up the desktop app first? (Then "Welcome back!" waits for it.) */
export async function desktopAppNeeded() {
  if (!isWindowsDesktop() || insideOneNexaSoftware()) return false;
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
const gb = (n) => `${Math.round((Number(n) || 0) / 1073741824)} GB`;
const split = (v) => String(v || '').split(',').map((x) => x.trim()).filter(Boolean);

// ── The step after connecting, by role ─────────────────────────────────────
function SetupStep({ onFinish }) {
  const navigate = useNavigate();
  const [s, setS] = useState(null);
  const [local, setLocal] = useState(null);
  const [folder, setFolder] = useState('');
  const [driveMsg, setDriveMsg] = useState('');
  const [driveDone, setDriveDone] = useState('');
  const [step, setStep] = useState('drive');          // drive | details
  const [details, setDetails] = useState({ phone: '', departments: '', dsc: '' });
  const [busy, setBusy] = useState('');

  useEffect(() => {
    api.get('/desktop/setup', { _silent: true }).then((r) => {
      setS(r.data);
      const d = r.data?.details || {};
      setDetails({ phone: d.phone || '', departments: (d.departments || []).join(', '), dsc: (d.dsc_held || []).join(', ') });
      if (r.data?.offer_drive) {
        agentWeb('/web/setup').then((l) => { setLocal(l); setFolder(l.folder || ''); if (l.folder) setDriveDone(l.folder); })
          .catch(() => setLocal({ drives: [], unreachable: true }));
      }
    }).catch(() => setS({ role: 'user', role_label: 'User', offer_drive: false, offer_details: false }));
  }, []);

  if (!s) return <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;

  const browse = async () => {
    setBusy('browse');
    try { const r = await agentWeb('/web/pick-folder', { start: folder }); if (r.folder) setFolder(r.folder); }
    catch (e) { setDriveMsg(e.message); } finally { setBusy(''); }
  };
  const finish = async () => {
    if (s.offer_details && (details.phone || details.departments || details.dsc)) {
      setBusy('finish');
      try {
        await api.post('/desktop/setup/details', { phone: details.phone, departments: split(details.departments), dsc_held: split(details.dsc) });
      } catch (e) { setBusy(''); toast.error(getErrorMessage(e)); return; }
    }
    onFinish();
  };

  const onDrive = s.offer_drive && step === 'drive';
  const afterDrive = () => { setDriveMsg(''); if (s.offer_details) setStep('details'); else onFinish(); };
  // "Next": share the chosen folder (unless it is the one already shared), then go on.
  const next = async () => {
    if (!local?.unreachable && folder.trim() && folder.trim() !== driveDone) {
      setBusy('share'); setDriveMsg('');
      try {
        const r = await agentWeb('/web/depot-folder', { folder: folder.trim() });
        setDriveDone(r.folder);
        toast.success('Shared. Documents Depot is reading the file list.');
      } catch (e) { setDriveMsg(e.message); setBusy(''); return; }
      setBusy('');
    }
    afterDrive();
  };

  return (
    <>
      <div className="grid gap-4">
        {s.role === 'admin' && s.drive?.shared_by_super_admin ? (
          <p className="m-0 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[13px] text-emerald-900 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200">
            Your Super Admin has already connected a drive ({s.drive.super_admin_computer || 'their computer'}) for Documents Depot.
          </p>
        ) : null}

        {onDrive ? (
          <section className="grid gap-2.5">
            <p className="m-0 flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-slate-500"><HardDrive className="h-3.5 w-3.5" />Select the drive for Documents Depot</p>
            {driveDone ? (
              <p className="m-0 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[13px] text-emerald-900 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200">
                <CheckCircle2 className="mt-0.5 h-4 w-4 flex-none" />Shared: <b className="break-all">{driveDone}</b>
              </p>
            ) : <p className="m-0 text-[13px] text-slate-600 dark:text-slate-300">Pick the folder that holds your client folders. Documents Depot sends client files from it on WhatsApp.</p>}
            {local?.unreachable ? (
              <p className="m-0 text-[13px] text-amber-800 dark:text-amber-200">The app on this computer did not answer. You can connect the drive later from Settings › Desktop Agent.</p>
            ) : (
              <>
                {(local?.drives || []).length ? (
                  <div className="grid gap-2 sm:grid-cols-2">
                    {local.drives.map((d) => (
                      <button key={d.letter} type="button" onClick={() => { if (!folder.toUpperCase().startsWith(d.letter.toUpperCase())) setFolder(`${d.letter}\\`); }}
                        className={`rounded-lg border px-3 py-2 text-left text-sm ${folder.toUpperCase().startsWith(d.letter.toUpperCase()) ? 'border-blue-600 bg-blue-50 dark:bg-blue-950/30' : 'border-slate-200 dark:border-slate-700'}`}>
                        <span className="block font-semibold">{d.letter} {d.label || 'Local disk'}</span>
                        <span className="block text-xs text-slate-500">{gb(d.free)} free of {gb(d.size)}</span>
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="flex gap-2">
                  <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="D:\Clients" aria-label="Clients folder" />
                  <Button type="button" variant="outline" onClick={browse} disabled={!!busy}><FolderOpen className="mr-1.5 h-4 w-4" />Browse</Button>
                </div>
                {driveMsg ? <p className="m-0 text-[13px] text-rose-600" role="alert">{driveMsg}</p> : null}
              </>
            )}
          </section>
        ) : null}

        {s.offer_details && !onDrive ? (
          <section className="grid gap-2.5">
            <p className="m-0 text-xs font-bold uppercase tracking-wide text-slate-500">Complete your details</p>
            <label className="grid gap-1 text-sm font-medium">Mobile number<Input value={details.phone} onChange={(e) => setDetails({ ...details, phone: e.target.value })} placeholder="98250 12345" inputMode="tel" /></label>
            <label className="grid gap-1 text-sm font-medium">Department(s)<Input value={details.departments} onChange={(e) => setDetails({ ...details, departments: e.target.value })} placeholder="GST, Audit" /></label>
            <label className="grid gap-1 text-sm font-medium">DSCs you hold<Input value={details.dsc} onChange={(e) => setDetails({ ...details, dsc: e.target.value })} placeholder="Names on the certificates" /></label>
          </section>
        ) : null}

        {!s.offer_drive && !s.offer_details ? (
          <p className="m-0 flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200"><CheckCircle2 className="h-5 w-5 text-emerald-600" />OneNexa is set up on this computer.</p>
        ) : null}
      </div>
      <DialogFooter className="sm:justify-between">
        {onDrive
          ? <Button type="button" variant="ghost" onClick={afterDrive} disabled={!!busy}>Skip for now</Button>
          : s.role === 'super_admin'
            ? <Button variant="ghost" onClick={() => { onFinish(); navigate('/settings/desktop-agent'); }}>Team computers</Button>
            : <span />}
        {onDrive ? (
          <Button onClick={next} disabled={!!busy || (!local?.unreachable && !folder.trim())} className="bg-blue-700 text-white hover:bg-blue-800">{busy === 'share' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : null}Next</Button>
        ) : (
          <Button onClick={finish} disabled={!!busy} className="bg-blue-700 text-white hover:bg-blue-800">{busy === 'finish' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : null}Finish</Button>
        )}
      </DialogFooter>
    </>
  );
}

// ── The pop-up ──────────────────────────────────────────────────────────────
export default function DesktopAppGate() {
  const { user, logout } = useAuth();
  const [gate, setGate] = useState(null);
  const [phase, setPhase] = useState('ask');          // ask | waiting | setup
  const [setupFor, setSetupFor] = useState(null);     // machine name once connected here
  const [blocked, setBlocked] = useState(false);      // the browser refuses to let OneNexa reach the app
  const [notYet, setNotYet] = useState(false);        // "Next" clicked before the software was installed
  const [checking, setChecking] = useState(false);
  const [older, setOlder] = useState(false);          // this computer already has an earlier agent or OneNexa
  const timer = useRef(null);
  const uid = user?.id;
  const software = insideOneNexaSoftware();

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
    if (software) {
      // The agent is built in: nothing to download. Ask a Super Admin / Admin for the drive, once per computer.
      welcomeIfHeld();
      if (driveAsked(uid)) return undefined;
      api.get('/desktop/setup', { _silent: true, timeout: 20000 }).then(({ data }) => {
        if (!live || !data?.offer_drive) return;
        let tries = 0;
        const look = async () => {
          await autoConnectThisComputer(api, { force: true }).catch(() => {});
          const l = await agentWeb('/web/setup').catch(() => null);
          if (!live) return;
          if (l?.connected) {
            clearInterval(timer.current);
            if (l.folder) { setDriveAsked(uid); return; }
            setAgentEnabledInThisBrowser(true);
            setSetupFor(l.machine_name || 'This computer');
            setPhase('setup');
          } else if ((tries += 1) >= 40) {
            clearInterval(timer.current);             // the agent never answered: ask again next sign-in
          }
        };
        timer.current = setInterval(look, 3000);
        look();
      }).catch(() => {});
      return () => { live = false; clearInterval(timer.current); };
    }
    // Looked at once, before anything is installed now: this browser had an agent here, or one answers now.
    if (agentEnabledInThisBrowser()) setOlder(true);
    check().then((g) => {
      if (!live) return;
      if (!g || !g.required || g.connected) { welcomeIfHeld(); return; }
      getAgentHealth().then((h) => { if (live && h) setOlder(true); });
      timer.current = setInterval(async () => {
        // The app may have just been installed: connect it to this account (no sign-in on the desktop needed).
        autoConnectThisComputer(api, { force: true }).catch(() => {});
        localAccessBlocked().then(setBlocked).catch(() => {});
        const n = await check();
        if (n && (n.connected || !n.required)) {
          clearInterval(timer.current);
          if (n.connected) {
            setAgentEnabledInThisBrowser(true);
            setSetupFor(n.machine_name || 'This computer');
            setPhase('setup');
          } else {
            welcomeIfHeld();
          }
        }
      }, 3000);
    });
    return () => { live = false; clearInterval(timer.current); };
  }, [uid, check, software]);

  const needsApp = !software && !!(gate && gate.required && !gate.connected && isWindowsDesktop());
  const open = needsApp || phase === 'setup';

  const download = () => {
    setPhase('waiting');
    const a = document.createElement('a');
    a.href = gate?.download_url || AGENT_DOWNLOAD_URL;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };
  const next = async () => {
    setChecking(true); setNotYet(false);
    autoConnectThisComputer(api, { force: true }).catch(() => {});
    const n = await check();
    setChecking(false);
    if (n?.connected) {
      clearInterval(timer.current);
      setAgentEnabledInThisBrowser(true);
      setSetupFor(n.machine_name || 'This computer');
      setPhase('setup');
    } else {
      setNotYet(true);
    }
  };
  const finish = () => {
    if (uid) setDriveAsked(uid);
    setPhase('done');
    welcomeIfHeld();
  };

  const title = phase === 'setup' ? 'This computer is connected' : phase === 'waiting' ? 'Open the downloaded file' : older ? 'To continue, please update' : 'To continue, please download';
  const text = phase === 'setup'
    ? `${setupFor} is connected to your account. One last step.`
    : phase === 'waiting'
      ? `${older ? 'The OneNexa software update' : 'OneNexa'} is downloading. Install it, sign in to it, then click Next.`
      : older
        ? 'This computer has an older version. Download the OneNexa software update and open the file: it installs over the old one, with nothing to uninstall.'
        : 'Your firm needs the OneNexa software on this computer. One installation gives you the software and the desktop agent.';

  return (
    <Dialog open={open} onOpenChange={() => {}}>
      <DialogContent hideClose className="max-w-lg" onEscapeKeyDown={stop} onPointerDownOutside={stop} onInteractOutside={stop}>
        <DialogHeader icon={phase === 'setup' ? CheckCircle2 : Monitor} eyebrow="One-time setup on this computer">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{text}</DialogDescription>
        </DialogHeader>

        {phase === 'setup' ? <SetupStep onFinish={finish} /> : (
          <>
            {phase === 'ask' ? (
              <div className="flex items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/60">
                <img src="/taskosphere-app.png" alt="" className="h-12 w-12 flex-none object-contain" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                <div className="min-w-0 text-sm">
                  <p className="font-semibold text-slate-900 dark:text-white">{older ? 'OneNexa software update for Windows' : 'OneNexa software for Windows (desktop agent included)'}</p>
                  <p className="text-slate-500 dark:text-slate-400">Windows 10 or 11 · no administrator rights needed · once per computer</p>
                </div>
              </div>
            ) : (
              <div className="grid gap-3">
                <ol className="m-0 grid list-none gap-2.5 p-0 text-sm text-slate-700 dark:text-slate-200">
                  <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-emerald-100 text-xs font-bold text-emerald-700">1</span><span>Downloaded: <b>OneNexaSetup.exe</b> (the OneNexa software, with the desktop agent built in)</span></li>
                  <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-blue-100 text-xs font-bold text-blue-700">2</span><span>Click it in your browser's downloads. It installs by itself in about 10 seconds.</span></li>
                  <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-blue-100 text-xs font-bold text-blue-700">3</span><span>OneNexa opens. <b>Sign in</b> there, then come back and click <b>Next</b>.</span></li>
                  <li className="flex gap-3"><span className="flex h-6 w-6 flex-none items-center justify-center rounded-full bg-slate-100 text-xs font-bold text-slate-600 dark:bg-slate-700 dark:text-slate-200">4</span><span>If the browser asks to let this site reach this device, choose <b>Allow</b>.</span></li>
                </ol>
                {blocked ? (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-[13px] leading-relaxed text-rose-900 dark:border-rose-900/50 dark:bg-rose-950/30 dark:text-rose-200" role="alert">
                    <b>Your browser is blocking OneNexa from reaching the app on this computer.</b>
                    <ol className="m-0 mt-1.5 list-decimal pl-5">
                      <li>Click the icon at the left of the address bar (next to onenexa.in), then <b>Site settings</b>.</li>
                      <li>Set <b>Local network access</b> (or <b>Apps on device</b>) to <b>Allow</b>.</li>
                      <li>Come back to this tab and reload it.</li>
                    </ol>
                  </div>
                ) : null}
                <p className="m-0 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-[13px] leading-relaxed text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                  <b>"Windows protected your PC"?</b> Click <b>More info</b>, then <b>Run anyway</b>.
                </p>
                {notYet ? (
                  <p className="m-0 text-[13px] text-rose-600" role="alert">OneNexa is not connected on this computer yet. Open OneNexaSetup.exe, sign in to OneNexa, then click Next again.</p>
                ) : null}
              </div>
            )}
            <DialogFooter className="sm:justify-between">
              <Button variant="ghost" onClick={() => logout()}>Sign out</Button>
              {phase === 'ask' ? (
                <Button onClick={download} className="bg-blue-700 text-white hover:bg-blue-800"><Download className="mr-2 h-4 w-4" />{older ? 'Update OneNexa Agent' : 'Download OneNexa'}</Button>
              ) : (
                <div className="flex flex-wrap justify-end gap-2">
                  <Button type="button" variant="outline" onClick={download}><Download className="mr-2 h-4 w-4" />Download again</Button>
                  <Button onClick={next} disabled={checking} className="bg-blue-700 text-white hover:bg-blue-800">{checking ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : null}Next</Button>
                </div>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
