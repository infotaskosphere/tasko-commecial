// Live progress of a sending campaign + the "mailbox disconnected" recovery card.
import { leaveApp } from '@/lib/windows/pane';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Clock, Loader2, MailWarning, Moon, Play, RefreshCw, Send, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { engagexApi, engagexError } from '@/lib/engagexApi';
import { fmtDateTime, fmtNumber, usePolling } from './shared';

const SENDER_ERROR = /revoked or expired|ended this app's access|did not grant permission to send|Reconnect this (Gmail|Outlook)/i;

export function isSenderDisconnected(campaign) {
  if (!campaign || campaign.status !== 'paused') return false;
  return campaign.pause_code === 'sender_disconnected' || SENDER_ERROR.test(campaign.last_error || '');
}

function senderEmail(campaign) {
  const direct = campaign?.sender_problem?.from_email;
  if (direct) return direct;
  const m = String(campaign?.sender_from || '').match(/[\w.+-]+@[\w-]+\.[\w.-]+/);
  return m ? m[0] : '';
}

function providerOf(campaign, email) {
  const kind = campaign?.sender_problem?.kind;
  if (kind === 'google' || kind === 'microsoft') return kind;
  if (/outlook|hotmail|live\.com|msn\.com/i.test(email)) return 'microsoft';
  if (/gmail\.com|googlemail/i.test(email) || /Google/i.test(campaign?.last_error || '')) return 'google';
  return /Outlook|Microsoft/i.test(campaign?.last_error || '') ? 'microsoft' : 'google';
}

/** Shown when sending stopped because Google/Microsoft ended the mailbox's sign-in. */
export function SenderDisconnectedCard({ campaign, channel, onResumed, justReconnected }) {
  const [busy, setBusy] = useState('');
  const email = senderEmail(campaign);
  const provider = providerOf(campaign, email);
  const name = provider === 'microsoft' ? 'Outlook' : 'Gmail';
  const failed = campaign?.stats?.failed || 0;

  const reconnect = async () => {
    setBusy('reconnect');
    try {
      const back = `/engagex/mailmaster?campaign=${encodeURIComponent(campaign.id)}`;
      const { auth_url: url } = provider === 'microsoft'
        ? await engagexApi.startMicrosoftSender(back, email || null)
        : await engagexApi.startGoogleSender(back, email || null);
      leaveApp(url);
    } catch (error) {
      toast.error(engagexError(error));
      setBusy('');
    }
  };
  const resume = async () => {
    setBusy('resume');
    try {
      const res = await engagexApi.campaignAction(channel, campaign.id, 'resume');
      toast.success(res?.requeued ? `Resumed · ${res.requeued} recipients put back in the queue` : 'Campaign resumed');
      onResumed?.();
    } catch (error) {
      toast.error(engagexError(error));
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="overflow-hidden rounded-xl border border-rose-200 dark:border-rose-500/30">
      <div className="flex items-start gap-3 bg-gradient-to-r from-rose-50 to-amber-50 px-4 py-3 dark:from-rose-500/10 dark:to-amber-500/10">
        <div className="rounded-lg bg-white p-2 text-rose-600 shadow-sm dark:bg-slate-900"><MailWarning className="h-5 w-5" /></div>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold text-rose-800 dark:text-rose-200">{justReconnected ? `${name} reconnected — press Resume to continue` : `${name} disconnected — sending stopped`}</p>
          <p className="mt-0.5 text-xs text-rose-700/90 dark:text-rose-200/80">
            {justReconnected
              ? 'The campaign continues from where it stopped. Recipients that failed only because of the disconnect are sent again; no one gets a second copy.'
              : <>{provider === 'microsoft' ? 'Microsoft' : 'Google'} ended this app's access to <b>{email || 'the sending mailbox'}</b>. Nothing was sent during the outage, and no one received a duplicate.</>}
          </p>
        </div>
      </div>
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={reconnect} disabled={!!busy} variant={justReconnected ? 'outline' : 'default'}>
            {busy === 'reconnect' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <RefreshCw className="mr-1.5 h-4 w-4" />}
            Reconnect {email || name}
          </Button>
          <Button size="sm" variant={justReconnected ? 'default' : 'outline'} onClick={resume} disabled={!!busy}>
            {busy === 'resume' ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Play className="mr-1.5 h-4 w-4" />}
            Resume{failed ? ' & resend affected' : ''}
          </Button>
        </div>
        {!justReconnected && (
          <details className="text-[11px] text-slate-500">
            <summary className="cursor-pointer font-semibold text-slate-600 dark:text-slate-300">Why does this happen, and how do I stop it recurring?</summary>
            <ul className="mt-1.5 list-disc space-y-1 pl-4">
              {provider === 'google' ? (
                <>
                  <li><b>Most common:</b> the Google Cloud OAuth app is still in <b>Testing</b>. Google then expires every sign-in after <b>7 days</b>. Fix once: Google Cloud Console → APIs &amp; Services → OAuth consent screen → <b>Publish app</b> (status “In production”).</li>
                  <li>The Google account's password was changed — that ends Gmail sign-ins for all apps.</li>
                  <li>Access was removed in Google Account → Security → Third-party apps, or the account was reconnected too many times elsewhere.</li>
                </>
              ) : (
                <>
                  <li>The Microsoft account's password was changed, or access was removed in account.microsoft.com → Privacy → Apps.</li>
                  <li>Your organisation's admin policy ended the sign-in.</li>
                </>
              )}
              <li>After reconnecting, press Resume. The worker now pauses at the first sign of this, so recipients are never marked failed because of it.</li>
            </ul>
          </details>
        )}
      </div>
    </div>
  );
}

const STATE_TEXT = {
  sending: { icon: Send, tone: 'text-emerald-600 dark:text-emerald-300', label: 'Sending now' },
  waiting: { icon: Clock, tone: 'text-sky-600 dark:text-sky-300', label: 'Short break' },
  daily_limit: { icon: Clock, tone: 'text-amber-600 dark:text-amber-300', label: "Today's limit reached" },
  outside_hours: { icon: Moon, tone: 'text-violet-600 dark:text-violet-300', label: 'Outside sending hours' },
  queued: { icon: Loader2, tone: 'text-slate-500', label: 'Starting…' },
  scheduled: { icon: Clock, tone: 'text-violet-600 dark:text-violet-300', label: 'Scheduled' },
};

function useNow(active) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return undefined;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return now;
}

function ago(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  return `${Math.floor(s / 3600)}h ago`;
}

function inTime(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

/** Real-time sending view: polls a light endpoint every few seconds while the campaign is active. */
export function LiveProgress({ channel, campaignId, active, onProgress }) {
  const [p, setP] = useState(null);
  const [fresh, setFresh] = useState(new Set());
  const seen = useRef(new Set());
  const skew = useRef(0);
  const lastSent = useRef(null);

  const load = useCallback(async () => {
    try {
      const res = await engagexApi.campaignProgress(channel, campaignId);
      if (res.server_time) skew.current = Date.now() - new Date(res.server_time).getTime();
      const keys = (res.recent || []).map((r) => `${r.email || r.phone}|${r.updated_at}`);
      const firstLoad = seen.current.size === 0;
      const added = new Set(firstLoad ? [] : keys.filter((k) => !seen.current.has(k)));
      keys.forEach((k) => seen.current.add(k));
      setFresh(added);
      setP(res);
      if (lastSent.current !== null && res.stats?.sent !== lastSent.current) onProgress?.(res);
      lastSent.current = res.stats?.sent ?? null;
      if (!['running', 'queued', 'scheduled'].includes(res.status) && active) onProgress?.(res);
    } catch {
      /* the main view still shows the last known numbers */
    }
  }, [channel, campaignId, active, onProgress]);

  useEffect(() => { seen.current = new Set(); lastSent.current = null; setP(null); load(); }, [campaignId]); // eslint-disable-line react-hooks/exhaustive-deps
  usePolling(load, 4000, active);
  const now = useNow(active) - skew.current;

  if (!p) return null;
  const st = p.stats || {};
  const total = st.total || 0;
  const done = (st.sent || 0) + (st.failed || 0) + (st.skipped || 0);
  const pct = total ? Math.min(100, (done / total) * 100) : 0;
  const state = STATE_TEXT[p.state] || null;
  const StateIcon = state?.icon;
  const nextIn = p.next_at ? new Date(p.next_at).getTime() - now : null;
  const lastAgo = p.last_sent_at ? now - new Date(p.last_sent_at).getTime() : null;
  const todayPct = p.per_day ? Math.min(100, ((p.sent_today || 0) / p.per_day) * 100) : 0;
  const key = channel === 'whatsapp' ? 'phone' : 'email';

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
      <div className="bg-gradient-to-br from-indigo-50 via-white to-emerald-50 p-4 dark:from-indigo-500/10 dark:via-slate-900 dark:to-emerald-500/10">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide text-slate-500">
              {active && <span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" /><span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" /></span>}
              {active ? 'Live' : 'Progress'}
            </p>
            <p className="mt-1 text-3xl font-black tabular-nums text-slate-900 dark:text-white">{fmtNumber(st.sent || 0)}<span className="text-base font-semibold text-slate-400"> / {fmtNumber(total)} sent</span></p>
          </div>
          <p className="text-2xl font-extrabold tabular-nums text-indigo-600 dark:text-indigo-300">{pct.toFixed(pct < 10 ? 1 : 0)}%</p>
        </div>
        <div className="mt-3 h-3 overflow-hidden rounded-full bg-slate-200/80 dark:bg-slate-800">
          <div className="flex h-full transition-all duration-700 ease-out" style={{ width: `${pct}%` }}>
            <div className="h-full bg-gradient-to-r from-indigo-500 to-emerald-500" style={{ width: `${done ? ((st.sent || 0) / done) * 100 : 0}%` }} />
            <div className="h-full bg-rose-400" style={{ width: `${done ? ((st.failed || 0) / done) * 100 : 0}%` }} />
            <div className="h-full bg-slate-400" style={{ width: `${done ? ((st.skipped || 0) / done) * 100 : 0}%` }} />
          </div>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          {[['Pending', st.pending, 'text-slate-700 dark:text-slate-200'], ['Failed', st.failed, 'text-rose-600'], channel === 'email' ? ['Opened', st.opened, 'text-emerald-600'] : ['Skipped', st.skipped, 'text-slate-500'], ['Sent today', p.per_day ? `${fmtNumber(p.sent_today)} / ${fmtNumber(p.per_day)}` : fmtNumber(p.sent_today), 'text-indigo-600 dark:text-indigo-300']].map(([label, value, tone]) => (
            <div key={label} className="rounded-lg bg-white/80 px-2.5 py-1.5 ring-1 ring-slate-200/70 dark:bg-slate-900/60 dark:ring-slate-700">
              <p className="text-[10px] font-semibold text-slate-500">{label}</p>
              <p className={`text-sm font-extrabold tabular-nums ${tone}`}>{typeof value === 'string' ? value : fmtNumber(value || 0)}</p>
            </div>
          ))}
        </div>
        {p.per_day ? (
          <div className="mt-2 h-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800" title="Today's sends against the safe daily limit">
            <div className="h-full bg-indigo-400 transition-all duration-700" style={{ width: `${todayPct}%` }} />
          </div>
        ) : null}
        {state && (
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            <span className={`flex items-center gap-1.5 font-semibold ${state.tone}`}><StateIcon className={`h-3.5 w-3.5 ${p.state === 'queued' ? 'animate-spin' : ''}`} />{state.label}</span>
            {p.state === 'sending' && nextIn !== null && <span className="text-slate-500">next in <b className="tabular-nums text-slate-700 dark:text-slate-200">{nextIn > 1000 ? inTime(nextIn) : 'a moment'}</b></span>}
            {p.state !== 'sending' && p.next_at && <span className="text-slate-500">continues {fmtDateTime(p.next_at)} <span className="tabular-nums">({inTime(nextIn)})</span></span>}
            {lastAgo !== null && <span className="text-slate-500">last sent <b className="tabular-nums text-slate-700 dark:text-slate-200">{ago(lastAgo)}</b></span>}
            {p.finish_estimate && p.remaining > 0 && <span className="text-slate-500">finishes ≈ {fmtDateTime(p.finish_estimate)}</span>}
          </div>
        )}
      </div>
      {(p.recent || []).length > 0 && (
        <div className="border-t border-slate-200 dark:border-slate-700">
          <p className="px-4 pt-2.5 text-[11px] font-bold uppercase tracking-wide text-slate-500">Latest deliveries</p>
          <ul className="max-h-64 overflow-y-auto px-2 pb-2 pt-1">
            {p.recent.map((r) => {
              const k = `${r[key]}|${r.updated_at}`;
              const isNew = fresh.has(k);
              const when = r.sent_at || r.updated_at;
              return (
                <li key={k} className={`flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs transition-colors duration-1000 ${isNew ? 'bg-emerald-50 dark:bg-emerald-500/10' : ''}`}>
                  {r.status === 'sent' ? <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" /> : r.status === 'failed' ? <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-500" /> : <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-500" />}
                  <span className="min-w-0 flex-1 truncate">
                    <span className="font-medium text-slate-800 dark:text-slate-100">{r.name || r[key]}</span>
                    {r.name && <span className="ml-1.5 font-mono text-[10px] text-slate-400">{r[key]}</span>}
                    {r.status === 'failed' && r.error && <span className="ml-1.5 text-[10px] text-rose-500" title={r.error}>· {r.error.slice(0, 60)}</span>}
                  </span>
                  {r.opened_at && <span className="rounded bg-emerald-100 px-1 text-[9px] font-bold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">OPENED</span>}
                  <span className="shrink-0 tabular-nums text-[10px] text-slate-400">{when ? ago(now - new Date(when).getTime()) : ''}</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
