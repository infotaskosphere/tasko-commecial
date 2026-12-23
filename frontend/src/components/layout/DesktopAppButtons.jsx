import React, { useState } from 'react';
import { RotateCw, ZoomIn, ZoomOut, CloudUpload, HardDrive, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

/**
 * Buttons that appear in the header only inside the OneNexa computer software (onenexa_offline-software), which gives
 * the page `window.onenexaDesktop`. In a normal browser nothing is shown and nothing changes.
 */
export default function DesktopAppButtons({ isDark }) {
  const desk = typeof window !== 'undefined' ? window.onenexaDesktop : null;
  const [syncing, setSyncing] = useState(false);
  if (!desk || typeof desk.action !== 'function') return null;

  const cls = `p-2 rounded-lg border flex items-center justify-center transition-all cursor-pointer ${isDark ? 'border-slate-600 hover:border-slate-500 hover:bg-slate-800 text-slate-300' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-100 text-slate-600'}`;
  const run = (name) => desk.action(name).catch(() => {});
  const sync = async () => {
    setSyncing(true);
    try {
      const r = await desk.action('sync');
      if (r && r.online === false) toast.info('You are offline. Changes will be sent when the internet is back.');
      else if (r && r.waiting) toast.info(`${r.waiting} change${r.waiting === 1 ? '' : 's'} still waiting to sync.`);
      else toast.success('Everything is synced.');
    } catch {
      toast.error('Could not sync just now.');
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="hidden sm:flex items-center gap-1.5" data-desktop-buttons>
      <button type="button" onClick={() => run('reload')} className={cls} title="Refresh this page" aria-label="Refresh this page"><RotateCw className="h-4 w-4" /></button>
      <button type="button" onClick={() => run('zoomOut')} className={cls} title="Make the screen smaller" aria-label="Zoom out"><ZoomOut className="h-4 w-4" /></button>
      <button type="button" onClick={() => run('zoomIn')} className={cls} title="Make the screen bigger" aria-label="Zoom in"><ZoomIn className="h-4 w-4" /></button>
      <button type="button" onClick={sync} disabled={syncing} className={cls} title="Sync now: send changes made on this computer" aria-label="Sync now">{syncing ? <Loader2 className="h-4 w-4 animate-spin" /> : <CloudUpload className="h-4 w-4" />}</button>
      <button type="button" onClick={() => run('offline')} className={cls} title="Open the offline copy kept on this computer" aria-label="Open offline copy"><HardDrive className="h-4 w-4" /></button>
    </div>
  );
}
