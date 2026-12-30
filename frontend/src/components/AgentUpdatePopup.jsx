// "Update the OneNexa software": shown on Windows when this person's computer runs older software than is released.
// The server notices it by the version of the desktop agent built into the software (/desktop/gate), but the person
// only ever hears about the software: every agent change is released as a new version of the software. Inside the
// software the button starts its own updater; in a browser it downloads the installer. "Later" brings it back after
// four hours.
// When the software is older than the latest release the server holds punch-in back, and SoftwareRequiredPopup is
// shown instead.
import React, { useCallback, useEffect, useState } from 'react';
import { Download, Monitor } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import api from '@/lib/api';
import { AGENT_DOWNLOAD_URL, agentEnabledInThisBrowser, getAgentHealth } from '@/lib/desktopAgent';
import { useAuth } from '@/contexts/AuthContext';
import { isWindowsDesktop } from '@/components/DesktopAppGate';
import SoftwareRequiredPopup from '@/components/SoftwareRequiredPopup';
import { checkSoftware, softwareGateFor, useSoftwareGate, welcomeAfterUpdate } from '@/lib/softwareGate';

const LATER_MS = 4 * 60 * 60 * 1000;
const EVERY_MS = 15 * 60 * 1000;
const KEY = 'onenexa_agent_update_later';
const snoozed = () => { try { return Date.now() < Number(localStorage.getItem(KEY) || 0); } catch { return false; } };

export default function AgentUpdatePopup() {
  const { user } = useAuth();
  const [update, setUpdate] = useState(null);
  const [downloaded, setDownloaded] = useState(false);
  const [notYet, setNotYet] = useState(false);            // the software's updater found nothing newer to install

  const software = useSoftwareGate();
  const [, setPutOff] = useState(0);                      // redraws after "Later"

  // asked at once, every 15 minutes and when the window is looked at again
  useEffect(() => {
    if (!user?.id) return undefined;
    softwareGateFor(user.id);
    checkSoftware();
    const again = setInterval(checkSoftware, EVERY_MS);
    window.addEventListener('focus', checkSoftware);
    return () => { clearInterval(again); window.removeEventListener('focus', checkSoftware); };
  }, [user?.id]);
  useEffect(() => { if (software.status === 'ok') welcomeAfterUpdate(); }, [software.status]);

  const check = useCallback(async () => {
    if (snoozed()) return;
    try {
      const { data } = await api.get('/desktop/gate', { _silent: true, timeout: 20000 });
      let found = data?.update || null;
      // someone with two computers: stay quiet on the one that is already up to date
      if (found && agentEnabledInThisBrowser()) {
        const here = await getAgentHealth();
        if (here && here.version === found.latest) found = null;
      }
      setUpdate(found && { ...found, url: data.download_url });
    } catch { /* never in the way if the check fails */ }
  }, []);

  useEffect(() => {
    if (!user?.id || !isWindowsDesktop()) return undefined;
    const first = setTimeout(check, 5000);
    const again = setInterval(check, EVERY_MS);
    return () => { clearTimeout(first); clearInterval(again); };
  }, [user?.id, check]);

  const later = () => {
    try { localStorage.setItem(KEY, String(Date.now() + LATER_MS)); } catch { /* private mode */ }
    setUpdate(null);
    setDownloaded(false);
    setNotYet(false);
  };
  const download = () => {
    const a = document.createElement('a');
    a.href = update.url || AGENT_DOWNLOAD_URL;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setDownloaded(true);
  };

  // inside the software: it downloads and installs itself. Software too old to have this falls back to the download.
  const install = async () => {
    let result = null;
    try { result = await window.onenexaDesktop?.action('update'); } catch { /* older software */ }
    if (result === null || result === undefined || result === 'error') { download(); return; }
    if (result === 'none') setNotYet(true); else later();   // its own pop-up has taken over
  };
  const inside = typeof window !== 'undefined' && !!window.onenexaDesktop;

  if (software.status === 'blocked') {
    const info = software.info;
    if (info.punched_in_today && snoozed()) return null;
    return <SoftwareRequiredPopup info={info} onLater={() => { later(); setPutOff((n) => n + 1); }} />;
  }
  if (!update) return null;
  return (
    <Dialog open onOpenChange={(open) => { if (!open) later(); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader icon={Monitor} eyebrow="Update available">
          <DialogTitle>Update the OneNexa software</DialogTitle>
          <DialogDescription>
            A newer version of the OneNexa software is ready for {update.machine_name}.
          </DialogDescription>
        </DialogHeader>
        <p className="m-0 text-sm text-slate-700 dark:text-slate-200">
          {downloaded
            ? 'Open the downloaded OneNexaSetup.exe on that computer. It installs over the old version; then sign in.'
            : notYet ? 'The new version is not published for download yet. OneNexa will offer it as soon as it is.'
              : inside ? 'It installs over this version; your sign-in and settings stay. There is nothing to uninstall.'
                : 'Download it and open the file on that computer. There is nothing to uninstall.'}
        </p>
        <DialogFooter className="sm:justify-between">
          <Button variant="ghost" onClick={later}>Later</Button>
          {!notYet && <Button onClick={inside && !downloaded ? install : download} className="bg-blue-700 text-white hover:bg-blue-800"><Download className="mr-2 h-4 w-4" />{downloaded ? 'Download again' : inside ? 'Update software' : 'Download and Install'}</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
