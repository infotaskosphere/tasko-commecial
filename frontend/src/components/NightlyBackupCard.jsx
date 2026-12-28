/**
 * Backup & Restore → the nightly backup saved on the super admin's computer.
 *
 * The switch and the password live on that computer (dsc-agent/modules/nightlyBackup.js), so they are set from this
 * page opened there. From any other computer the card shows when the last one was saved.
 */
import React, { useCallback, useEffect, useState } from 'react';
import { CalendarClock, CheckCircle2, AlertTriangle, Play, Power } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { agentEnabledInThisBrowser, agentWeb } from '@/lib/desktopAgent';

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : null);
const size = (bytes) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);
const OLD_AFTER_MS = 3 * 24 * 3600 * 1000;

export default function NightlyBackupCard({ isDark, card, heading, muted, input }) {
  const [here, setHere] = useState(undefined);      // this computer's state; null = no OneNexa software answered
  const [last, setLast] = useState(null);           // the last one saved, as OneNexa's server noted it
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [keep, setKeep] = useState(7);
  const [busy, setBusy] = useState(false);
  const [changing, setChanging] = useState(false);

  const lookHere = useCallback(async () => {
    try {
      const state = await agentWeb('/web/backup');
      setHere(state);
      setKeep(state.keep || 7);
    } catch {
      setHere(null);
    }
  }, []);

  const lookServer = useCallback(async () => {
    try {
      const { data } = await api.get('/desktop/backup/status', { _silent: true });
      setLast(data?.last || null);
    } catch { /* the card still works without it */ }
  }, []);

  useEffect(() => {
    void lookServer();
    // Asking this computer makes Chrome ask for permission, so only do it where the software is known to be.
    if (window.onenexaDesktop || agentEnabledInThisBrowser()) void lookHere();
  }, [lookHere, lookServer]);

  useEffect(() => {
    if (!here?.running) return undefined;
    const timer = setInterval(() => { void lookHere(); void lookServer(); }, 5000);
    return () => clearInterval(timer);
  }, [here?.running, lookHere, lookServer]);

  const send = async (path, body, done) => {
    setBusy(true);
    try {
      const state = await agentWeb(path, body);
      setHere((current) => ({ ...current, ...state }));
      setPassword(''); setAgain(''); setChanging(false);
      toast.success(done);
    } catch (error) {
      toast.error(error.message);
    } finally {
      setBusy(false);
    }
  };

  const needPassword = !here?.enabled || changing;
  const turnOn = () => {
    if (needPassword && !(here?.has_password && !password)) {
      if (password.length < 8) return toast.error('Choose a backup password of at least 8 characters');
      if (password !== again) return toast.error('The two passwords do not match');
    }
    return send('/web/backup', { enabled: true, password, keep, run_now: true },
      'Nightly backup is on. The first copy is being made now.');
  };

  const stale = last?.at && Date.now() - new Date(last.at).getTime() > OLD_AFTER_MS;
  const button = 'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-sm font-bold disabled:opacity-50 ';
  const plain = button + 'border ' + (isDark ? 'border-slate-700 text-slate-200 hover:bg-slate-700' : 'border-slate-200 text-slate-700 hover:bg-slate-50');

  return (
    <div className={'rounded-2xl border p-5 ' + card}>
      <div className="flex items-start gap-3">
        <CalendarClock className="h-5 w-5 text-blue-500 mt-0.5 shrink-0" />
        <div className="flex-1 min-w-0">
          <h2 className={'font-bold ' + heading}>Automatic nightly backup</h2>
          <p className={'text-xs mt-1 ' + muted}>
            Saves a full backup on the super admin&apos;s computer every night after 9 pm, or when it is next switched on.
          </p>
        </div>
        {here?.enabled && <span className="shrink-0 text-xs font-bold text-emerald-600">On</span>}
      </div>

      <p className={'mt-4 text-xs flex items-start gap-2 ' + (stale ? 'text-amber-600' : heading)}>
        {stale || !last ? <AlertTriangle className="h-4 w-4 shrink-0 text-amber-500" /> : <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" />}
        <span>
          {last
            ? `Last saved ${when(last.at)} on ${last.machine_name || 'the office computer'} (${size(last.size_bytes || 0)}, ${Number(last.documents || 0).toLocaleString('en-IN')} records, ${last.files || 0} files).${stale ? ' That is more than 3 days old: check that the computer is being switched on.' : ''}`
            : 'No nightly backup has been saved yet.'}
        </span>
      </p>
      {here?.running && <p className={'mt-2 text-xs font-semibold ' + heading}>Making a backup now…</p>}
      {here?.last_error && !here.running && <p className="mt-2 text-xs font-semibold text-red-600">Last try did not work: {here.last_error}</p>}

      {here === undefined && (
        <button type="button" onClick={lookHere} className={plain + ' mt-4'}>Set up on this computer</button>
      )}
      {here === null && (
        <div className="mt-4">
          <p className={'text-xs ' + muted}>
            Open this page on the super admin&apos;s computer with the OneNexa software running (update it if it is old), then turn it on there.
          </p>
          <button type="button" onClick={lookHere} className={plain + ' mt-2'}>Check again</button>
        </div>
      )}

      {here && (
        <>
          <p className={'mt-3 text-xs break-all ' + muted}>This computer: {here.machine_name}. Backups are saved in {here.folder}</p>
          {needPassword && (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 mt-3">
              <div>
                <label className={'text-xs font-bold ' + heading}>Backup password</label>
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} className={input + ' mt-1.5'}
                  autoComplete="new-password" placeholder={here.has_password ? 'Leave empty to keep the old one' : 'At least 8 characters'} />
              </div>
              <div>
                <label className={'text-xs font-bold ' + heading}>Type it again</label>
                <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} className={input + ' mt-1.5'} autoComplete="new-password" />
              </div>
              <div>
                <label className={'text-xs font-bold ' + heading}>Copies to keep</label>
                <select value={keep} onChange={(e) => setKeep(Number(e.target.value))} className={input + ' mt-1.5'}>
                  {[3, 7, 14, 30].map((n) => <option key={n} value={n}>Last {n}</option>)}
                </select>
              </div>
            </div>
          )}
          <p className={'mt-3 text-[11px] leading-relaxed ' + muted}>
            Keep the password safe: without it a backup cannot be opened. If this computer breaks, the copies on it go too, so
            copy the newest file to a pen drive or Google Drive now and then. To restore one, use the Restore tab with the same password.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {needPassword ? (
              <button type="button" onClick={turnOn} disabled={busy} className={button + 'bg-blue-600 text-white hover:bg-blue-700'}>
                <Power className="h-4 w-4" />{here.enabled ? 'Save' : 'Turn on'}
              </button>
            ) : (
              <>
                <button type="button" onClick={() => send('/web/backup/run', {}, 'Backup started')} disabled={busy || here.running}
                  className={button + 'bg-blue-600 text-white hover:bg-blue-700'}>
                  <Play className="h-4 w-4" />Back up now
                </button>
                <button type="button" onClick={() => setChanging(true)} className={plain}>Change password or copies</button>
                <button type="button" onClick={() => send('/web/backup', { enabled: false, keep }, 'Nightly backup is off')} disabled={busy} className={plain}>Turn off</button>
              </>
            )}
            {changing && <button type="button" onClick={() => { setChanging(false); setPassword(''); setAgain(''); }} className={plain}>Cancel</button>}
          </div>
        </>
      )}
    </div>
  );
}
