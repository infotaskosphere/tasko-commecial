/**
 * Portal Connect — how GST Sphere gets returns straight from the GST portal.
 *
 *  • Browser extension (free): the user downloads returns on gst.gov.in as usual; the GST Sphere
 *    Connector sends each GSTR-1 / 3B / 2B file to the company's portal inbox.
 *  • GSP (paid, automatic): OTP once per GSTIN, then whole years are fetched through the GSTN API.
 *  • Inbox: everything received, by GSTIN and month; files are also filed into matching GSTR-9 workspaces.
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
  CheckCircle2, ChevronRight, Chrome, Copy, Download, Eye, EyeOff, Globe, Inbox, KeyRound, Loader2, Lock, PlugZap, RefreshCw, Vault,
  Search, ShieldCheck, Trash2, X, Zap,
} from 'lucide-react';
import api from '@/lib/api';

const compact = { minHeight: 0, height: 30 };
const card = 'bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700';
const btn = 'inline-flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
const btnPrimary = `${btn} bg-indigo-600 hover:bg-indigo-700 text-white`;
const btnGhost = `${btn} border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`;
const input = 'w-full px-3 text-sm rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40';
const th = 'px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500 text-left whitespace-nowrap';
const td = 'px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200 whitespace-nowrap';
const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const per = (p) => (p && p.length === 6 ? `${p.slice(0, 2)}/${p.slice(2)}` : p);
const when = (iso) => { try { return new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }); } catch { return iso || ''; } };
const err = (e, f) => { const d = e?.response?.data?.detail; return typeof d === 'string' ? d : d?.message || f; };

export function apiBase() {
  const b = api.defaults?.baseURL || '/api';
  return new URL(b, window.location.origin).toString().replace(/\/+$/, '');
}

export function connectorCode(key) {
  const json = JSON.stringify({ u: apiBase(), k: key });
  const b64 = btoa(unescape(encodeURIComponent(json))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `GSC1.${b64}`;
}

export function useGspStatus() {
  const [st, setSt] = useState(null);
  const load = useCallback(() => api.get('/gst-annual/gsp/status').then((r) => setSt(r.data)).catch(() => setSt({ configured: false, missing: [], sessions: [] })), []);
  useEffect(() => { load(); }, [load]);
  return [st, load];
}

/* ── GSP: OTP login + fetch for one GSTIN ─────────────────────────────── */

/* ── GST portal login kept in the Password Vault ───────────────────────── */

export function VaultLogin({ gstin, actionLabel, onAction, busy, compactMode, hint }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [vault, setVault] = useState(null);
  const [saveToVault, setSaveToVault] = useState(true);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    setVault(null);
    setUsername('');
    if (!GSTIN_RE.test(gstin || '')) return;
    api.get(`/gst-annual/credentials/${gstin}`).then((r) => {
      setVault(r.data);
      if (r.data.found && r.data.username) setUsername(r.data.username);
      setSaveToVault(!!r.data.can_save);
    }).catch(() => setVault(null));
  }, [gstin]);
  const unchanged = vault?.found && vault.username === username.trim() && !password;
  const remember = async (quiet) => {
    if (!vault?.can_save || unchanged || !username.trim()) return;
    setSaving(true);
    try {
      const { data } = await api.post('/gst-annual/credentials', { gstin, username: username.trim(), password: password || undefined });
      setVault((v) => ({ ...(v || {}), ...data, found: true }));
      setPassword('');
      toast.success(data.created ? 'GST portal login saved in the Password Vault' : 'Password Vault entry updated');
    } catch (e) { if (!quiet) toast.error(err(e, 'Could not save to the Password Vault')); } finally { setSaving(false); }
  };
  const run = async () => {
    if (onAction) {
      const ok = await onAction(username.trim());
      if (ok !== false && saveToVault) remember(true);
    } else remember(false);
  };
  return (
    <div className="space-y-2">
      <div className={`flex ${compactMode ? 'flex-wrap' : 'flex-col tablet:flex-row'} gap-2`}>
        <input className={`${input} flex-1 min-w-[160px]`} style={compact} autoComplete="off" placeholder="GST portal username" value={username} onChange={(e) => setUsername(e.target.value)} />
        <div className="relative flex-1 min-w-[160px]">
          <input className={`${input} pr-8`} style={compact} type={showPw ? 'text' : 'password'} autoComplete="new-password"
            placeholder={vault?.has_password ? 'Password saved in vault' : 'Password (saved to vault)'} value={password} onChange={(e) => setPassword(e.target.value)} />
          <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400" onClick={() => setShowPw((v) => !v)}>{showPw ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}</button>
        </div>
        <button className={btnPrimary} disabled={!GSTIN_RE.test(gstin || '') || !username.trim() || busy || saving || (!onAction && (unchanged || !vault?.can_save))} onClick={run}>
          {(busy || saving) && <Loader2 className="h-3.5 w-3.5 animate-spin" />}{onAction ? actionLabel : (vault?.found ? 'Update vault' : 'Save to Password Vault')}
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        {vault?.found && (
          <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 font-semibold"><Vault className="h-3.5 w-3.5" />Filled from Password Vault{vault.has_password ? ' · password saved' : ''}</span>
        )}
        {onAction && vault?.can_save && (
          <label className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300 cursor-pointer">
            <input type="checkbox" checked={saveToVault} onChange={(e) => setSaveToVault(e.target.checked)} />
            {vault?.found ? 'Update the Password Vault with these details' : 'Save this login in the Password Vault for next time'}
          </label>
        )}
        {vault && !vault.can_view && <span className="text-slate-400">Your role cannot use the Password Vault.</span>}
        {vault?.can_view && !vault.can_save && <span className="text-slate-400">Your role cannot save to the Password Vault.</span>}
      </div>
      {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
    </div>
  );
}

/* ── GSP: OTP login + fetch for one GSTIN ─────────────────────────────── */

export function GspFetch({ gstin: initialGstin = '', fy, periods, returns = ['GSTR1', 'GSTR3B', 'GSTR2B'], onDone, compactMode }) {
  const [st, reload] = useGspStatus();
  const [gstin, setGstin] = useState(initialGstin);
  const [otp, setOtp] = useState('');
  const [stage, setStage] = useState('');
  const [busy, setBusy] = useState('');
  const [job, setJob] = useState(null);
  const [estimate, setEstimate] = useState(null);
  useEffect(() => setGstin(initialGstin), [initialGstin]);
  const session = st?.sessions?.find((s) => s.gstin === gstin && s.active);
  const body = useMemo(() => ({ gstin, fy: periods ? undefined : fy, periods, returns }), [gstin, fy, periods, returns]);

  useEffect(() => {
    if (!session || !GSTIN_RE.test(gstin)) return;
    api.post('/gst-annual/gsp/estimate', body).then((r) => setEstimate(r.data)).catch(() => {});
  }, [session, gstin, body]);

  useEffect(() => {
    if (!job || job.state !== 'running') return undefined;
    const t = setInterval(async () => {
      try {
        const { data } = await api.get(`/gst-annual/gsp/jobs/${job.id}`);
        setJob(data);
        if (data.state !== 'running') {
          clearInterval(t);
          toast.success(`Fetched ${data.files.length} return file(s) from GSTN`);
          onDone?.(data);
        }
      } catch { clearInterval(t); }
    }, 2000);
    return () => clearInterval(t);
  }, [job, onDone]);

  if (!st) return <Loader2 className="h-4 w-4 animate-spin text-slate-400" />;
  const gstinField = !initialGstin && (
    <input className={`${input} font-mono uppercase`} style={compact} placeholder="GSTIN" maxLength={15} value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase())} />
  );
  if (!st.configured) {
    return (
      <div className="space-y-3">
        {gstinField}
        <div className="rounded-lg border border-slate-200 dark:border-slate-700 p-3">
          <p className="text-xs font-semibold text-slate-700 dark:text-slate-200 mb-2 flex items-center gap-1.5"><Vault className="h-3.5 w-3.5 text-indigo-500" />GST portal login</p>
          <VaultLogin gstin={gstin} compactMode={compactMode}
            hint="Saved in the Password Vault. The GST Sphere Connector can fill it on the gst.gov.in login page, and the GSP fetch uses the username once a GSP is connected." />
        </div>
        <div className="text-xs text-slate-600 dark:text-slate-300 space-y-1.5">
          <p className="flex items-center gap-1.5 font-semibold text-amber-700 dark:text-amber-300"><Lock className="h-3.5 w-3.5" />Automatic fetching: GSP not connected yet</p>
          <p>It needs an account with a GST Suvidha Provider (pay-per-use). Once you have one, add these on the server (Render → Environment):</p>
          <ul className="font-mono text-[11px] bg-slate-50 dark:bg-slate-900/50 rounded-lg p-2 space-y-0.5">
            {(st.missing || []).map((m) => <li key={m}>{m}</li>)}
            <li className="text-slate-400">GSP_EXTRA_HEADERS, GSP_API_PATHS (only if your GSP needs them)</li>
          </ul>
          <p className="text-slate-500">Until then, use the free browser extension.</p>
        </div>
      </div>
    );
  }
  const requestOtp = async (username) => {
    setBusy('otp');
    try {
      await api.post('/gst-annual/gsp/otp', { gstin, username });
      setStage('otp');
      toast.success('OTP sent to the taxpayer\'s registered mobile and email');
      return true;
    } catch (e) { toast.error(err(e, 'OTP not sent')); return false; } finally { setBusy(''); }
  };
  const verify = async () => {
    setBusy('verify');
    try { await api.post('/gst-annual/gsp/verify', { gstin, otp }); setStage(''); setOtp(''); await reload(); toast.success('GSTN session active'); } catch (e) { toast.error(err(e, 'OTP not accepted')); } finally { setBusy(''); }
  };
  const fetchNow = async () => {
    setBusy('fetch');
    try { const { data } = await api.post('/gst-annual/gsp/fetch', body); setJob(data); } catch (e) { toast.error(err(e, 'Could not start')); } finally { setBusy(''); }
  };
  return (
    <div className="space-y-3">
      {gstinField}
      {session ? (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1 text-emerald-600 font-semibold"><CheckCircle2 className="h-3.5 w-3.5" />GSTN session active</span>
          <span className="text-slate-400">until {when(session.expires_at)}</span>
          {estimate && <span className="text-slate-500">· {estimate.returns} return-months · about {estimate.api_calls} GSP calls</span>}
          <button className={`${btnPrimary} ml-auto`} disabled={!!busy || job?.state === 'running'} onClick={fetchNow}>
            {busy === 'fetch' || job?.state === 'running' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Zap className="h-3.5 w-3.5" />}
            {periods ? `Fetch ${periods.map(per).join(', ')}` : `Fetch FY ${fy}`}
          </button>
        </div>
      ) : stage === 'otp' ? (
        <div className="flex flex-wrap items-center gap-2">
          <input className={`${input} w-36 font-mono tracking-widest`} style={compact} inputMode="numeric" maxLength={8} placeholder="OTP" value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))} />
          <button className={btnPrimary} disabled={otp.length < 6 || !!busy} onClick={verify}>{busy === 'verify' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Verify OTP</button>
          <button className={btnGhost} onClick={() => setStage('')}>Back</button>
        </div>
      ) : (
        <VaultLogin gstin={gstin} compactMode={compactMode} actionLabel="Send OTP" onAction={requestOtp} busy={busy === 'otp'}
          hint="The taxpayer must first enable API access on the GST portal (My Profile → Manage API Access, up to 30 days)." />
      )}
      {job && (
        <div className="rounded-lg bg-slate-50 dark:bg-slate-900/40 p-3 text-xs">
          <div className="flex items-center justify-between mb-1">
            <span className="font-semibold">{job.state === 'running' ? `Fetching ${job.current || '…'}` : job.state === 'failed' ? 'Fetch failed' : 'Fetch complete'}</span>
            <span className="tabular-nums text-slate-500">{job.done}/{job.total}</span>
          </div>
          <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden"><div className="h-full bg-indigo-500 transition-all" style={{ width: `${(job.done / Math.max(1, job.total)) * 100}%` }} /></div>
          {job.state !== 'running' && (
            <p className="mt-2 text-slate-600 dark:text-slate-300">{job.files.length} file(s) received{job.empty?.length ? ` · ${job.empty.length} with no data` : ''}{job.errors?.length ? ` · ${job.errors.length} error(s): ${job.errors[0].error}` : ''}{job.error ? ` · ${job.error}` : ''}</p>
          )}
        </div>
      )}
    </div>
  );
}

/* ── inbox table ─────────────────────────────────────────────────────── */

function InboxTable() {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState('');
  const load = useCallback(() => api.get('/gst-annual/inbox', { params: { limit: 500 } }).then((r) => setRows(r.data)).catch(() => setRows([])), []);
  useEffect(() => { load(); }, [load]);
  const shown = (rows || []).filter((r) => !q.trim() || `${r.gstin} ${r.filename} ${r.label}`.toLowerCase().includes(q.toLowerCase()));
  const del = async (id) => { await api.delete(`/gst-annual/inbox/${id}`); load(); };
  const clearOld = async () => { const { data } = await api.post('/gst-annual/inbox/clear', { older_than_days: 90 }); toast.success(`${data.deleted} old file(s) removed`); load(); };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
          <input style={compact} className="pl-8 pr-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-56" placeholder="GSTIN or file" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className={btnGhost} onClick={load}><RefreshCw className="h-3.5 w-3.5" />Refresh</button>
        <button className={`${btnGhost} ml-auto`} onClick={clearOld}><Trash2 className="h-3.5 w-3.5" />Remove files older than 90 days</button>
      </div>
      {rows === null ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : shown.length === 0 ? (
        <p className="text-sm text-slate-500 py-6 text-center">Nothing received yet. Files from the extension or a GSP fetch appear here.</p>
      ) : (
        <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-xl max-h-[55vh]">
          <table className="w-full">
            <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
              <th className={th}>Received</th><th className={th}>GSTIN</th><th className={th}>Return</th><th className={th}>Months</th><th className={th}>Source</th><th className={th}>Filed to</th><th className={th} />
            </tr></thead>
            <tbody>{shown.map((r) => (
              <tr key={r.id} className="border-t border-slate-100 dark:border-slate-700/60">
                <td className={`${td} text-slate-400`}>{when(r.received_at)}</td>
                <td className={`${td} font-mono`}>{r.gstin || '—'}</td>
                <td className={td}>{r.label}<div className="text-[10px] text-slate-400 max-w-[200px] truncate">{r.filename}</div></td>
                <td className={td}>{(r.periods || []).map(per).join(', ')}</td>
                <td className={td}><span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-700 text-[10px] font-semibold">{r.source === 'gsp' ? 'GSP' : r.source === 'extension' ? 'Extension' : r.source}</span></td>
                <td className={`${td} text-slate-500`}>{(r.filed_to || []).map((f) => `${f.name} · FY ${f.fy}`).join(', ') || 'Inbox only'}</td>
                <td className={td}><button onClick={() => del(r.id)} className="p-1 rounded hover:bg-rose-50"><Trash2 className="h-3.5 w-3.5 text-rose-500" /></button></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/* ── extension pairing ───────────────────────────────────────────────── */

function ExtensionTab() {
  const [keys, setKeys] = useState(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [allowVault, setAllowVault] = useState(false);
  const load = useCallback(() => api.get('/gst-annual/connector/keys').then((r) => setKeys(r.data)).catch(() => setKeys([])), []);
  useEffect(() => { load(); }, [load]);
  const make = async () => {
    setBusy(true);
    try { const { data } = await api.post('/gst-annual/connector/keys', { label: allowVault ? 'Browser connector · vault logins' : 'Browser connector', allow_credentials: allowVault }); setCode(connectorCode(data.key)); load(); } catch (e) { toast.error(err(e, 'Could not create a code')); } finally { setBusy(false); }
  };
  const revoke = async (id) => { await api.delete(`/gst-annual/connector/keys/${id}`); toast.success('Disconnected'); load(); };
  const steps = [
    ['Install', <>Download the extension, unzip it, open <span className="font-mono">chrome://extensions</span>, turn on <b>Developer mode</b> and choose <b>Load unpacked</b>.</>],
    ['Connect', 'Create a connector code below and paste it into the extension.'],
    ['Download as usual', 'Log in to gst.gov.in (you enter the captcha) and download GSTR-1, GSTR-3B and GSTR-2B for each month. Every file lands here automatically.'],
  ];
  return (
    <div className="space-y-4">
      <div className="grid tablet-md:grid-cols-3 gap-3">
        {steps.map(([t, d], i) => (
          <div key={t} className={`${card} p-4`}>
            <span className="h-6 w-6 rounded-full bg-slate-900 text-white dark:bg-white dark:text-slate-900 text-[11px] font-bold inline-flex items-center justify-center">{i + 1}</span>
            <p className="text-sm font-semibold mt-2 text-slate-800 dark:text-slate-100">{t}</p>
            <p className="text-xs text-slate-500 mt-1 leading-relaxed">{d}</p>
          </div>
        ))}
      </div>
      <label className="flex items-start gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
        <input type="checkbox" className="mt-0.5" checked={allowVault} onChange={(e) => setAllowVault(e.target.checked)} />
        <span><b>Fill GST portal logins from the Password Vault.</b> On the gst.gov.in login page the extension can fill the username and password of the
          client you pick (you still type the captcha). Uses your vault rights; every fill is recorded in the vault's access log.</span>
      </label>
      <div className="flex flex-wrap gap-2">
        <a className={btnPrimary} href="/downloads/gst-sphere-connector.zip" download><Download className="h-3.5 w-3.5" />Download extension (.zip)</a>
        <button className={btnGhost} disabled={busy} onClick={make}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <KeyRound className="h-3.5 w-3.5" />}Create connector code</button>
      </div>
      {code && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/60 dark:bg-indigo-500/10 dark:border-indigo-500/30 p-3">
          <p className="text-xs font-semibold text-indigo-800 dark:text-indigo-200 mb-1.5">Paste this into the extension — it is shown only once</p>
          <div className="flex gap-2">
            <code className="flex-1 text-[10px] break-all bg-white dark:bg-slate-900 rounded-lg p-2 border border-indigo-100 dark:border-slate-700 select-all">{code}</code>
            <button className={btnPrimary} onClick={() => { navigator.clipboard?.writeText(code); toast.success('Copied'); }}><Copy className="h-3.5 w-3.5" />Copy</button>
          </div>
        </div>
      )}
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-2">Connected browsers</p>
        {keys === null ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : keys.length === 0 ? <p className="text-xs text-slate-500">None yet.</p> : (
          <ul className="space-y-1.5">{keys.map((k) => (
            <li key={k.id} className="flex items-center gap-2 text-xs">
              <PlugZap className="h-3.5 w-3.5 text-emerald-500" /><span className="font-medium">{k.label}</span>
              <span className="text-slate-400">by {k.created_by_name} · …{k.hint} · last used {k.last_used_at ? when(k.last_used_at) : 'never'}</span>
              {k.allow_credentials && <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 text-[10px] font-semibold">vault logins</span>}
              <button className="ml-auto text-rose-600 font-semibold" onClick={() => revoke(k.id)}>Disconnect</button>
            </li>
          ))}</ul>
        )}
      </div>
      <p className="text-[11px] text-slate-500 flex items-start gap-1.5"><ShieldCheck className="h-3.5 w-3.5 text-emerald-500 flex-shrink-0 mt-px" />The extension never sees your portal password and calls no portal API itself. It only forwards GSTR-1, 3B and 2B files you download; PDFs, challans and other sites are ignored. Files of another GSTIN are kept in the inbox, not filed into a return.</p>
    </div>
  );
}

/* ── the panel ───────────────────────────────────────────────────────── */

export default function PortalConnect({ open, onClose, initialTab = 'extension' }) {
  const [tab, setTab] = useState(initialTab);
  useEffect(() => { if (open) setTab(initialTab); }, [open, initialTab]);
  useEffect(() => {
    if (!open) return undefined;
    const h = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [open, onClose]);
  if (!open) return null;
  const tabs = [['extension', 'Browser extension · free', Chrome], ['gsp', 'GSP · automatic', Zap], ['inbox', 'Portal inbox', Inbox]];
  return (
    <div className="fixed inset-0 z-[1000] flex justify-end bg-black/30" onMouseDown={onClose}>
      <div className="h-full w-full max-w-3xl bg-slate-50 dark:bg-slate-900 shadow-2xl flex flex-col" onMouseDown={(e) => e.stopPropagation()}>
        <div className="px-5 py-4 text-white bg-gradient-to-br from-[#07152f] via-[#0f2a5c] to-[#1d4ed8] flex items-start gap-3">
          <div className="h-10 w-10 rounded-xl bg-white/10 ring-1 ring-white/20 flex items-center justify-center"><Globe className="h-5 w-5" /></div>
          <div className="flex-1">
            <h3 className="text-base font-bold">Portal Connect</h3>
            <p className="text-xs text-white/70">Bring GSTR-1, GSTR-3B and GSTR-2B in from the GST portal — every file is sorted by GSTIN and month and filed into the right return.</p>
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-white/10"><X className="h-4 w-4" /></button>
        </div>
        <div className="px-4 pt-3">
          <div className="onx-tabs flex gap-1 overflow-x-auto no-scrollbar bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl p-1">
            {tabs.map(([id, label, Icon]) => (
              <button data-on={tab === id} key={id} onClick={() => setTab(id)} className={`flex-shrink-0 flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold whitespace-nowrap ${tab === id
                ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-700'}`}><Icon className="h-3.5 w-3.5" />{label}</button>
            ))}
          </div>
        </div>
        <div className="flex-1 overflow-auto p-4">
          {tab === 'extension' && <ExtensionTab />}
          {tab === 'gsp' && (
            <div className={`${card} p-4 space-y-3`}>
              <p className="text-sm font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-1.5"><Zap className="h-4 w-4 text-indigo-500" />Fetch a whole year through your GSP</p>
              <GspAnyGstin />
            </div>
          )}
          {tab === 'inbox' && <InboxTable />}
        </div>
      </div>
    </div>
  );
}

function GspAnyGstin() {
  const [gstin, setGstin] = useState('');
  const fys = useMemo(() => {
    const d = new Date();
    const end = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
    return [0, 1, 2, 3].map((i) => `${end - i}-${String(end - i + 1).slice(2)}`);
  }, []);
  const [fy, setFy] = useState(fys[1]);
  const ok = GSTIN_RE.test(gstin);
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input className={`${input} font-mono uppercase flex-1`} style={compact} placeholder="GSTIN" maxLength={15} value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase().trim())} />
        <select className={`${input} w-32`} style={compact} value={fy} onChange={(e) => setFy(e.target.value)}>{fys.map((f) => <option key={f} value={f}>FY {f}</option>)}</select>
      </div>
      {ok ? <GspFetch gstin={gstin} fy={fy} /> : <p className="text-xs text-slate-500 flex items-center gap-1"><ChevronRight className="h-3 w-3" />Enter a GSTIN to log in with OTP and fetch.</p>}
    </div>
  );
}
