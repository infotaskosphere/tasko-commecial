// "A new version is released": shown on Windows when this person's computer runs an older desktop agent.
// The server says which computer and version (/desktop/gate). "Later" brings it back after four hours.
import React, { useCallback, useEffect, useState } from 'react';
import { Download, Monitor } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import api from '@/lib/api';
import { AGENT_DOWNLOAD_URL, agentEnabledInThisBrowser, getAgentHealth } from '@/lib/desktopAgent';
import { useAuth } from '@/contexts/AuthContext';
import { isWindowsDesktop } from '@/components/DesktopAppGate';

const LATER_MS = 4 * 60 * 60 * 1000;
const EVERY_MS = 15 * 60 * 1000;
const KEY = 'onenexa_agent_update_later';
const snoozed = () => { try { return Date.now() < Number(localStorage.getItem(KEY) || 0); } catch { return false; } };

export default function AgentUpdatePopup() {
  const { user } = useAuth();
  const [update, setUpdate] = useState(null);
  const [downloaded, setDownloaded] = useState(false);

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

  if (!update) return null;
  return (
    <Dialog open onOpenChange={(open) => { if (!open) later(); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader icon={Monitor} eyebrow="Update available">
          <DialogTitle>A new OneNexa release is ready</DialogTitle>
          <DialogDescription>
            {update.machine_name} runs desktop agent {update.version}. The latest is {update.latest}.
          </DialogDescription>
        </DialogHeader>
        <p className="m-0 text-sm text-slate-700 dark:text-slate-200">
          {downloaded
            ? 'Open the downloaded OneNexaSetup.exe on that computer. It installs over the old version; then sign in.'
            : 'Download it and open the file on that computer. There is nothing to uninstall.'}
        </p>
        <DialogFooter className="sm:justify-between">
          <Button variant="ghost" onClick={later}>Later</Button>
          <Button onClick={download} className="bg-blue-700 text-white hover:bg-blue-800"><Download className="mr-2 h-4 w-4" />{downloaded ? 'Download again' : 'Download and Install'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
