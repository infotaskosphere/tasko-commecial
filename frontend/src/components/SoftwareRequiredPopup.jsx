// "Update the OneNexa software to continue": shown when the server says this computer's software is older than the
// latest release. Before punch-in it has no close button and no "Later"; someone already punched in may put it off.
// "Welcome back!" and the punch-in pop-ups wait for the update (lib/softwareGate.js).
import React, { useState } from 'react';
import { Download, Loader2, Monitor } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/contexts/AuthContext';
import { AGENT_DOWNLOAD_URL } from '@/lib/desktopAgent';
import { checkSoftware } from '@/lib/softwareGate';

const stop = (e) => e.preventDefault();

export default function SoftwareRequiredPopup({ info, onLater }) {
  const { logout } = useAuth();
  const [busy, setBusy] = useState('');                 // '' | install | check
  const [note, setNote] = useState('');                 // '' | downloaded | ready | still
  const inside = typeof window !== 'undefined' && !!window.onenexaDesktop;
  const must = !info.punched_in_today;
  const mac = /Macintosh/i.test(navigator.userAgent || '');
  const file = mac ? 'OneNexa-mac.dmg' : 'OneNexaSetup.exe';

  const download = () => {
    const a = document.createElement('a');
    a.href = info.download_url || AGENT_DOWNLOAD_URL;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setNote('downloaded');
  };
  // Inside the software it downloads and installs itself (its own pop-up asks). Anything else gets the installer.
  const install = async () => {
    if (!inside) { download(); return; }
    setBusy('install'); setNote('');
    let result = null;
    try { result = await window.onenexaDesktop.action('update'); } catch { /* older software */ }
    setBusy('');
    if (result === 'installed' || result === 'skip') setNote('ready');
    else if (result === 'download') setNote('downloaded');     // the Mac software fetched the installer itself
    else if (result !== 'later') download();
  };
  const again = async () => {
    setBusy('check'); setNote('');
    const s = await checkSoftware();
    setBusy('');
    if (s.status === 'blocked') setNote('still');
  };

  const computer = info.machine_name ? ` on ${info.machine_name}` : ' on this computer';
  const help = note === 'ready'
    ? 'The update is downloaded. Right-click the OneNexa icon near the clock, choose Quit, then open OneNexa again.'
    : note === 'downloaded'
      ? mac
        ? `Quit OneNexa, open the downloaded ${file} and drag OneNexa into Applications, replacing the old one. If the Mac blocks it, choose Open Anyway in System Settings > Privacy & Security.`
        : `Open the downloaded ${file}. It installs over the old version. Then open OneNexa, sign in and click Check again.`
      : note === 'still'
        ? `OneNexa${computer} is still the old version. Finish the installation, open OneNexa, then check again.`
        : 'Your sign-in and settings stay. There is nothing to uninstall.';

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !must) onLater(); }}>
      <DialogContent hideClose={must} className="max-w-lg" {...(must ? { onEscapeKeyDown: stop, onPointerDownOutside: stop, onInteractOutside: stop } : {})}>
        <DialogHeader icon={Monitor} eyebrow="Update required">
          <DialogTitle>{must ? 'Update the OneNexa software to punch in' : 'Update the OneNexa software'}</DialogTitle>
          <DialogDescription>
            Version {info.required_version} is released{info.current_version ? `; you have ${info.current_version}` : ''}.
            {must ? ' Punch-in opens as soon as it is installed.' : ' You will need it for your next punch-in.'}
          </DialogDescription>
        </DialogHeader>
        <p className="m-0 text-sm text-slate-700 dark:text-slate-200" role="status">{help}</p>
        <DialogFooter className="sm:justify-between">
          {must
            ? <Button variant="ghost" onClick={() => logout()}>Sign out</Button>
            : <Button variant="ghost" onClick={onLater}>Later</Button>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={again} disabled={!!busy}>{busy === 'check' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : null}Check again</Button>
            <Button onClick={install} disabled={!!busy} className="bg-blue-700 text-white hover:bg-blue-800">
              {busy === 'install' ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Download className="mr-2 h-4 w-4" />}
              {busy === 'install' ? 'Updating…' : 'Download and Install'}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
