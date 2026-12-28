// Trademark Sphere workspace, in three parts: Trademark Agent (the firm's TM agent portfolio, look-alike marks, journal watch
// and every other service), Trademark Search & Report (the existing name search and reports tool, passed in as children)
// and Trademark Document (Affidavit and Power of Attorney, prepared from a few details).
//
// Agent codes are firm-wide. Anyone with Trademark Sphere sees everything here; adding codes, syncing,
// uploading lists and running checks needs "Trademark Sphere — Agent codes and syncs" (can_manage_tm_agents).
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BadgeCheck, BarChart3, Briefcase, Check, KanbanSquare, CalendarDays, CheckCircle2, Copy as CopyIcon, ExternalLink, Eye, EyeOff, FileSpreadsheet, Gavel, IdCard, KeyRound, Loader2, Newspaper,
  FileText, Pencil, Plus, RefreshCw, Share2, ListChecks, CheckSquare, Search, ShieldAlert, Sparkles, Trash2, Upload, Users, Wrench, X,
} from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import CalendarTab from './CalendarTab';
import DraftingTab from './DraftingTab';
import AnalyticsTab from './AnalyticsTab';
import BoardTab from './BoardTab';
import ClientsTab from './ClientsTab';
import ToolsTab from './ToolsTab';
import DocumentTab from './DocumentTab';
import { IconBtn, ShareModal, TaskModal, useTaskGate } from './ShareTaskModals';
import { PageStatCards } from '@/components/layout/PageHeader';
import { extractApplicationNumbers, parseApplicationSheet, statusTone } from '@/lib/trademarkPortfolio';

const BLUE = '#1F6FB2';
const BASE = '/trademark-sphere/portfolio';
const err = (e, fallback) => e?.response?.data?.detail || fallback;

/** The three parts of the page. Every service of the agent portfolio lives under "agent"; "search" and "document" are their own parts. */
export const TM_SECTIONS = [
  { id: 'agent', label: 'Trademark Agent', icon: IdCard },
  { id: 'search', label: 'Trademark Search & Report', icon: Search },
  { id: 'document', label: 'Trademark Document', icon: FileText },
];
export const sectionOf = (tab) => (tab === 'search' ? 'search' : tab === 'document' ? 'document' : 'agent');

/** The services inside Trademark Agent (the open one is the page's ?tab=). */
export const TM_TABS = [
  { id: 'portfolio', label: 'My portfolio', icon: Briefcase },
  { id: 'lookalikes', label: 'Look-alike marks', icon: CopyIcon },
  { id: 'journal', label: 'Journal watch', icon: Newspaper },
  { id: 'hearings', label: 'Hearings & oppositions', icon: Gavel },
  { id: 'drafting', label: 'AI drafting', icon: Sparkles },
  { id: 'calendar', label: 'Renewals & calendar', icon: CalendarDays },
  { id: 'board', label: 'Task board', icon: KanbanSquare },
  { id: 'clients', label: 'Client status', icon: Users },
  { id: 'tools', label: 'Renewals & tools', icon: Wrench },
  { id: 'analytics', label: 'Analytics', icon: BarChart3 },
];

const MATCH = {
  exact: { label: 'Same name', tone: 'red' },
  phonetic: { label: 'Sounds alike', tone: 'red' },
  contains: { label: 'Contains', tone: 'amber' },
  similar: { label: 'Similar', tone: 'amber' },
};

function useTheme() {
  const dark = useDark();
  return {
    dark,
    card: dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200',
    line: dark ? 'border-slate-700' : 'border-slate-200',
    head: dark ? 'bg-slate-800 text-slate-300' : 'bg-slate-50 text-slate-500',
    text: dark ? 'text-slate-100' : 'text-slate-800',
    muted: dark ? 'text-slate-400' : 'text-slate-500',
    input: `h-9 px-3 text-[13px] border outline-none ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`,
    btn: `inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border transition-colors disabled:opacity-50 ${dark ? 'border-slate-600 text-slate-200 hover:bg-slate-800' : 'border-slate-300 text-slate-700 hover:bg-slate-50'}`,
    primary: 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50',
  };
}

function Pill({ tone = 'slate', children, title }) {
  const tones = {
    red: 'bg-red-50 text-red-700 border-red-200', amber: 'bg-amber-50 text-amber-800 border-amber-200',
    green: 'bg-emerald-50 text-emerald-700 border-emerald-200', blue: 'bg-blue-50 text-blue-700 border-blue-200',
    slate: 'bg-slate-100 text-slate-600 border-slate-200',
  };
  return <span title={title} className={`inline-flex items-center px-1.5 py-0.5 text-[11px] font-semibold border whitespace-nowrap ${tones[tone]}`}>{children}</span>;
}


function fmtDate(v) {
  if (!v) return '';
  const m = String(v).match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})/); // Indian records are day/month/year
  const d = m ? new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1])) : new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

/* ── job progress ─────────────────────────────────────────────────────────── */

function useJob(onFinished) {
  const [job, setJob] = useState(null);
  const timer = useRef(null);
  const stop = () => { if (timer.current) clearTimeout(timer.current); timer.current = null; };
  const watch = useCallback((first) => {
    stop();
    setJob(first);
    const poll = async (id) => {
      try {
        const { data } = await api.get(`${BASE}/jobs/${id}`);
        setJob(data);
        if (data.status === 'running') timer.current = setTimeout(() => poll(id), 1500);
        else onFinished?.(data);
      } catch { setJob((j) => (j ? { ...j, status: 'error', message: 'Lost track of this job. Refresh to see the results.' } : j)); }
    };
    if (first?.status === 'running') timer.current = setTimeout(() => poll(first.id), 1200);
    else onFinished?.(first);
  }, [onFinished]);
  useEffect(() => stop, []);
  return [job, watch, () => setJob(null)];
}

function JobBar({ job, onClose }) {
  const t = useTheme();
  if (!job) return null;
  const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
  const running = job.status === 'running';
  return (
    <div className={`border px-3 py-2 flex items-center gap-3 ${job.status === 'error' ? 'border-red-300 bg-red-50' : t.card}`} data-testid="tm-job">
      {running ? <Loader2 className="w-4 h-4 animate-spin" style={{ color: BLUE }} /> : <RefreshCw className="w-4 h-4" style={{ color: BLUE }} />}
      <div className="flex-1 min-w-0">
        <div className={`text-[12px] font-semibold ${job.status === 'error' ? 'text-red-700' : t.text}`}>
          {running ? `Working… ${job.done}/${job.total || '?'}` : job.status === 'error' ? 'Stopped' : 'Done'}
          {job.agent_code ? ` · ${job.agent_code}` : ''}
        </div>
        {job.message && <div className={`text-[11px] ${job.status === 'error' ? 'text-red-700' : t.muted}`}>{job.message}</div>}
        {running && <div className={`h-1 mt-1 ${t.dark ? 'bg-slate-700' : 'bg-slate-200'}`}><div className="h-1" style={{ width: `${pct}%`, background: BLUE }} /></div>}
      </div>
      {!running && <button type="button" onClick={onClose} aria-label="Close" className={t.muted}><X className="w-4 h-4" /></button>}
    </div>
  );
}

/* ── connect agent window ─────────────────────────────────────────────────── */

const CONNECT_MODES = [
  { id: 'code', label: 'Agent code', icon: IdCard },
  { id: 'efiling', label: 'IP India eFiling login', icon: KeyRound },
  { id: 'upload', label: 'Upload list', icon: FileSpreadsheet },
];


function ConnectAgentModal({ onClose, onStarted }) {
  const t = useTheme();
  const [mode, setMode] = useState('code');
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  // eFiling
  const [cap, setCap] = useState(null);
  const [login, setLogin] = useState({ user_id: '', password: '', captcha: '' });
  const [showPw, setShowPw] = useState(false);
  // upload
  const [pasted, setPasted] = useState('');
  const [fileNums, setFileNums] = useState([]);
  const [fileDetails, setFileDetails] = useState([]);
  const [fileKind, setFileKind] = useState('');
  const [fileName, setFileName] = useState('');

  const loadCaptcha = useCallback(async () => {
    try {
      const { data } = await api.post('/trademark-sphere/portals/agent/captcha');
      setCap(data); setLogin((l) => ({ ...l, captcha: '' }));
    } catch (e) { toast.error(err(e, "IP India eFiling didn't answer. Try again in a minute.")); }
  }, []);
  useEffect(() => { if (mode === 'efiling' && !cap) loadCaptcha(); }, [mode, cap, loadCaptcha]);

  const uploadNums = useMemo(() => [...new Set([...extractApplicationNumbers(pasted), ...fileNums])], [pasted, fileNums]);

  const readFile = async (file) => {
    if (!file) return;
    setFileName(file.name);
    try {
      let rows;
      if (/\.(xlsx|xls|csv)$/i.test(file.name)) {
        const XLSX = await import('xlsx');
        const wb = XLSX.read(await file.arrayBuffer(), { type: 'array' }); // dates stay Excel day numbers (no time-zone shift)
        rows = wb.SheetNames.flatMap((n) => XLSX.utils.sheet_to_json(wb.Sheets[n], { header: 1, raw: true, defval: null }));
      } else {
        rows = (await file.text()).split(/\r?\n/).map((l) => l.split(/[,;\t]/));
      }
      const parsed = parseApplicationSheet(rows);
      setFileNums(parsed.numbers);
      setFileDetails(parsed.details);
      setFileKind(parsed.kind);
      if (!parsed.numbers.length) toast.error('No application numbers found in that file.');
    } catch { toast.error("Couldn't read that file. Use .xlsx, .csv or .txt."); }
  };

  const submit = async () => {
    setBusy(true);
    try {
      if (mode === 'code') {
        if (!code.trim()) { toast.error('Enter the agent code.'); return; }
        let agent;
        try {
          ({ data: agent } = await api.post(`${BASE}/agents`, { agent_code: code, name }));
        } catch (e) {
          if (e?.response?.status !== 409) throw e;
          const { data: list } = await api.get(`${BASE}/agents`);
          agent = list.find((a) => a.agent_code === code.replace(/\s+/g, '').toUpperCase());
        }
        const { data: job } = await api.post(`${BASE}/agents/${agent.id}/sync`);
        onStarted(job);
      } else if (mode === 'efiling') {
        if (!login.user_id || !login.password || !login.captcha) { toast.error('Enter user ID, password and the captcha.'); return; }
        const { data } = await api.post('/trademark-sphere/portals/agent/login', { session_id: cap?.session_id, ...login }, { timeout: 240000 });
        const nums = data.application_numbers || [];
        if (!nums.length) { toast.error('Signed in, but no applications were listed on the dashboard.'); return; }
        const { data: job } = await api.post(`${BASE}/import`, {
          application_numbers: nums, full_details: data.full_details || [], agent_code: code, source: 'ipindia-efiling',
        });
        onStarted(job);
      } else {
        if (!uploadNums.length) { toast.error('Paste application numbers or choose a file.'); return; }
        const { data: job } = await api.post(`${BASE}/import`, {
          application_numbers: uploadNums, agent_code: code, source: 'upload', full_details: fileDetails,
        });
        onStarted(job);
      }
    } catch (e) {
      toast.error(err(e, 'That did not work. Try again.'));
      if (mode === 'efiling') loadCaptcha();
    } finally { setBusy(false); }
  };

  const label = `block text-[11px] font-semibold mb-1 ${t.muted}`;
  return (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center p-4 bg-black/45" onMouseDown={onClose}>
      <div className={`w-full border ${t.card}`} style={{ maxWidth: 560 }} onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="Connect your TM agent">
        <div className="flex items-center justify-between px-4 py-3 text-white" style={{ background: BLUE }}>
          <div className="text-[14px] font-semibold">Connect your TM agent</div>
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="p-4 space-y-3">
          <div className={`grid grid-cols-3 border ${t.line}`} role="tablist">
            {CONNECT_MODES.map((m) => (
              <button key={m.id} type="button" role="tab" aria-selected={mode === m.id} onClick={() => setMode(m.id)}
                className={`flex items-center justify-center gap-1.5 h-9 text-[12px] font-semibold border-r last:border-r-0 ${t.line} ${mode === m.id ? 'text-white' : t.muted}`}
                style={mode === m.id ? { background: BLUE } : undefined}>
                <m.icon className="w-3.5 h-3.5" />{m.label}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className={label} htmlFor="tm-code">Agent code{mode !== 'code' ? ' (to tag these)' : ''}</label>
              <input id="tm-code" className={`${t.input} w-full`} value={code} onChange={(e) => setCode(e.target.value)} placeholder="12345" />
            </div>
            {mode === 'code' && (
              <div>
                <label className={label} htmlFor="tm-name">Agent name</label>
                <input id="tm-name" className={`${t.input} w-full`} value={name} onChange={(e) => setName(e.target.value)} placeholder="R. Shah" />
              </div>
            )}
          </div>

          {mode === 'code' && (
            <p className={`text-[12px] ${t.muted}`}>Finds every application filed under this code, then fetches each one's status from TradeMarx. Very new filings can take a few weeks to show up.</p>
          )}

          {mode === 'efiling' && (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className={label} htmlFor="tm-uid">eFiling user ID</label>
                  <input id="tm-uid" className={`${t.input} w-full`} autoComplete="username" value={login.user_id} onChange={(e) => setLogin({ ...login, user_id: e.target.value })} />
                </div>
                <div>
                  <label className={label} htmlFor="tm-pw">Password</label>
                  <div className="relative">
                    <input id="tm-pw" type={showPw ? 'text' : 'password'} autoComplete="current-password" className={`${t.input} w-full pr-8`} value={login.password} onChange={(e) => setLogin({ ...login, password: e.target.value })} />
                    <button type="button" className={`absolute right-2 top-2.5 ${t.muted}`} onClick={() => setShowPw((v) => !v)} aria-label={showPw ? 'Hide password' : 'Show password'}>
                      {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
              </div>
              <div className="flex items-end gap-3">
                <div className={`h-12 w-40 border flex items-center justify-center ${t.line}`}>
                  {cap?.captcha_image ? <img src={cap.captcha_image} alt="Captcha" className="max-h-11" /> : <Loader2 className="w-4 h-4 animate-spin" />}
                </div>
                <button type="button" className={t.btn} onClick={loadCaptcha}><RefreshCw className="w-3.5 h-3.5" />New captcha</button>
                <div className="flex-1">
                  <label className={label} htmlFor="tm-cap">Captcha</label>
                  <input id="tm-cap" className={`${t.input} w-full`} value={login.captcha} onChange={(e) => setLogin({ ...login, captcha: e.target.value })} />
                </div>
              </div>
              <p className={`text-[12px] ${t.muted}`}>Signs in to IP India eFiling once to list every application on the agent's dashboard. The password is used for this sign-in only and isn't saved.</p>
            </>
          )}

          {mode === 'upload' && (
            <>
              <div>
                <label className={label} htmlFor="tm-paste">Paste application numbers</label>
                <textarea id="tm-paste" rows={4} className={`${t.input} w-full h-auto py-2`} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={'5786788\n6012230, 4410921'} />
              </div>
              <label className={`${t.btn} cursor-pointer w-fit`}>
                <Upload className="w-3.5 h-3.5" />{fileName || 'Choose Excel, CSV or text file'}
                <input type="file" accept=".xlsx,.xls,.csv,.txt" className="hidden" onChange={(e) => readFile(e.target.files?.[0])} />
              </label>
              <p className={`text-[12px] ${t.muted}`}>
                {uploadNums.length} application number{uploadNums.length === 1 ? '' : 's'} found
                {fileKind === 'efiling-history' ? ` — read as an IP India eFiling history: ${fileDetails.length} applications filed (with class, date and status) plus ${uploadNums.length - fileDetails.length} referred to by later forms. Transaction numbers are left out.`
                  : fileKind === 'header' ? ' from the "Application No" column.'
                  : '. Any column works — we pick out the numbers.'}
              </p>
            </>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" className={t.btn} onClick={onClose}>Cancel</button>
            <button type="button" className={t.primary} style={{ background: BLUE }} onClick={submit} disabled={busy}>
              {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              {mode === 'efiling' ? 'Sign in and fetch' : mode === 'upload' ? `Import ${uploadNums.length || ''}`.trim() : 'Fetch applications'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── agent bar ────────────────────────────────────────────────────────────── */

function quotaText(q) {
  if (!q) return '';
  const part = (k, label) => (q[k]?.remaining != null && q[k]?.limit ? `${label} ${q[k].remaining}/${q[k].limit}` : null);
  const bits = [part('search', 'searches'), part('status', 'status'), part('journal', 'journal')].filter(Boolean);
  return bits.length ? ` · TradeMarx left today: ${bits.join(', ')}` : '';
}

function AgentBar({ overview, onAdd, onSync, onRemove, onCheck, onVerify, onRename }) {
  const t = useTheme();
  const agents = overview?.agents || [];
  const manage = overview?.can_manage;
  const last = overview?.last_check?.last_run_at;
  return (
    <div className={`border px-3 py-2.5 flex flex-wrap items-center gap-2 ${t.card}`} data-testid="tm-agent-bar">
      <IdCard className="w-4 h-4" style={{ color: BLUE }} />
      <span className={`text-[12px] font-semibold ${t.text}`}>Firm agent codes</span>
      {agents.length === 0 && <span className={`text-[12px] ${t.muted}`}>None yet.</span>}
      {agents.map((a) => (
        <span key={a.id} className={`inline-flex items-center gap-1.5 border px-2 h-7 text-[12px] ${t.line} ${t.text}`} title={a.last_synced_at ? `Last synced ${fmtDate(a.last_synced_at)}` : 'Not synced yet'}>
          <b>{a.agent_code}</b>{a.name ? <span className={t.muted}>· {a.name}</span> : null}
          {manage && <button type="button" onClick={() => onRename(a)} aria-label={`${a.name ? 'Change' : 'Add'} name for ${a.agent_code}`} data-testid={`agent-name-${a.agent_code}`}
            className={a.name ? t.muted : 'text-amber-600 font-semibold'} title="The agent's name, used to tally against the attorney on record at the trade marks portal">{a.name ? <Pencil className="w-3.5 h-3.5" /> : 'add name'}</button>}
          {manage && <button type="button" onClick={() => onSync(a)} aria-label={`Sync ${a.agent_code}`} className={t.muted}><RefreshCw className="w-3.5 h-3.5" /></button>}
          {manage && <button type="button" onClick={() => onRemove(a)} aria-label={`Remove ${a.agent_code}`} className={t.muted}><X className="w-3.5 h-3.5" /></button>}
        </span>
      ))}
      <span className={`ml-auto text-[11px] ${t.muted}`} title="Every morning a share of marks is checked so each one is looked at once a week, within TradeMarx's free daily limits.">
        {last ? `Last check ${fmtDate(last)}` : 'Checks run every morning'}{quotaText(overview?.trademarx_quota)}
      </span>
      {manage && agents.length > 0 && <button type="button" className={t.btn} onClick={onVerify} data-testid="verify-agents" title="Read the attorney on record for each application and tally it with your agent code and name"><BadgeCheck className="w-3.5 h-3.5" />Verify agent names</button>}
      {manage && <button type="button" className={t.btn} onClick={onCheck}><ShieldAlert className="w-3.5 h-3.5" />Run checks now</button>}
      {manage && <button type="button" className={t.primary} style={{ background: BLUE }} onClick={onAdd}><Plus className="w-3.5 h-3.5" />Add agent</button>}
    </div>
  );
}

/* ── portfolio tab ────────────────────────────────────────────────────────── */

const SEARCH_FIELDS = [
  { id: 'all', label: 'All fields', hint: 'Search brand name, application no., proprietor, company or status' },
  { id: 'number', label: 'Application no.', hint: 'One or more application numbers, e.g. 4796294, 4779643' },
  { id: 'mark', label: 'Brand / mark name', hint: 'Brand or mark name' },
  { id: 'owner', label: 'Proprietor / company', hint: 'Proprietor, applicant, company or client name' },
  { id: 'status', label: 'Status', hint: 'Status text, e.g. Opposed, Objected, Registered' },
];

// Pages that open from a card rather than the tab bar.
export const TM_PAGES = ['examination'];
const PAGE_SIZES = [25, 50, 100];

function Pager({ page, pages, total, size, onPage, onSize, loading }) {
  const t = useTheme();
  const nums = [];
  for (let i = Math.max(1, page - 2); i <= Math.min(pages, page + 2); i += 1) nums.push(i);
  const btn = (label, to, active = false, disabled = false) => (
    <button key={`${label}-${to}`} type="button" disabled={disabled || loading} onClick={() => onPage(to)} aria-current={active ? 'page' : undefined}
      className={`min-w-[32px] h-8 px-2 text-[12px] font-semibold border ${t.line} ${active ? 'text-white' : t.text} disabled:opacity-40`}
      style={active ? { background: BLUE, borderColor: BLUE } : undefined}>{label}</button>
  );
  const from = total ? (page - 1) * size + 1 : 0;
  return (
    <div className={`flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-t text-[11px] ${t.line} ${t.muted}`}>
      <span>{loading ? 'Loading…' : `Showing ${from}–${Math.min(page * size, total)} of ${total}`}</span>
      <div className="flex items-center gap-1">
        {btn('«', 1, false, page <= 1)}{btn('‹', page - 1, false, page <= 1)}
        {nums[0] > 1 && <span className="px-1">…</span>}
        {nums.map((n) => btn(String(n), n, n === page))}
        {nums[nums.length - 1] < pages && <span className="px-1">…</span>}
        {btn('›', page + 1, false, page >= pages)}{btn('»', pages, false, page >= pages)}
      </div>
      <label className="flex items-center gap-1.5">Rows per page
        <select className={`${t.input} h-8 py-0`} value={size} onChange={(e) => onSize(Number(e.target.value))} aria-label="Rows per page">
          {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
    </div>
  );
}

function PortfolioTab({ overview, reloadKey, onShowLookalikes, onChanged, onAdd, jump }) {
  const t = useTheme();
  const [q, setQ] = useState('');
  const [field, setField] = useState('all');
  const [status, setStatus] = useState(jump?.value || '');
  const [agent, setAgent] = useState('');
  const [view, setView] = useState('own'); // 'own' | 'other_agent'
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [shareMark, setShareMark] = useState(null);
  const [taskSeed, setTaskSeed] = useState(null);
  const gate = useTaskGate(rows);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(50);
  const pages = Math.max(1, Math.ceil(total / size));

  const load = useCallback(async (pageNo = 1) => {
    setLoading(true);
    try {
      const { data } = await api.get(`${BASE}/items`, { params: { search: q.trim() || undefined, field, status: status || undefined, agent: agent || undefined, relation: view === 'other_agent' ? 'other_agent' : undefined, skip: (pageNo - 1) * size, limit: size } });
      setRows(data.items); setTotal(data.total); setPage(pageNo);
    } catch (e) { toast.error(err(e, "Couldn't load the portfolio.")); } finally { setLoading(false); }
  }, [q, field, status, agent, view, size]);
  useEffect(() => { const id = setTimeout(() => load(1), 250); return () => clearTimeout(id); }, [load, reloadKey]);
  const goPage = (n) => { load(Math.min(Math.max(1, n), pages)); window.scrollTo?.({ top: 0, behavior: 'smooth' }); };

  const refresh = async (r) => {
    setBusy(r.id);
    try {
      const { data } = await api.post(`${BASE}/items/${r.id}/refresh`);
      setRows((prev) => prev.map((x) => (x.id === r.id ? { ...x, ...data.item } : x)));
      toast.success(`${r.application_number} refreshed`); onChanged();
    } catch (e) { toast.error(err(e, 'Refresh failed.')); } finally { setBusy(''); }
  };
  const remove = async (r) => {
    if (!window.confirm(`Remove ${r.application_number} (${r.word_mark || 'no name'}) from the portfolio?`)) return;
    try { await api.delete(`${BASE}/items/${r.id}`); setRows((p) => p.filter((x) => x.id !== r.id)); onChanged(); } catch (e) { toast.error(err(e, 'Could not remove it.')); }
  };

  const keep = async (r) => {
    try { await api.post(`${BASE}/items/${r.id}/keep`); setRows((p) => p.filter((x) => x.id !== r.id)); onChanged(); toast.success(`${r.application_number} kept as yours`); }
    catch (e) { toast.error(err(e, 'Could not update it.')); }
  };
  const removeAllOther = async () => {
    const n = overview?.stats?.other_agent || 0;
    if (!window.confirm(`Permanently delete the ${n} application${n === 1 ? '' : 's'} filed by other agents? This cannot be undone.`)) return;
    try { const { data } = await api.post(`${BASE}/other-agent/remove`, { confirm: true }); toast.success(`${data.deleted} removed`); setView('own'); onChanged(); }
    catch (e) { toast.error(err(e, 'Could not remove them.')); }
  };
  const otherCount = overview?.stats?.other_agent || 0;
  const unverified = overview?.stats?.agent_unverified || 0;

  const th = `px-2.5 py-2 text-left text-[11px] font-semibold ${t.head}`;
  const td = `px-2.5 py-2 text-[12px] align-top ${t.text}`;
  return (
    <div className="space-y-3">
      {(otherCount > 0 || unverified > 0 || view === 'other_agent') && (
        <div className="border border-amber-300 bg-amber-50 text-amber-900 px-3 py-2.5 flex flex-wrap items-center gap-2 text-[12px]" data-testid="agent-check-banner">
          <ShieldAlert className="w-4 h-4 shrink-0" />
          {view === 'other_agent' ? (
            <span className="font-semibold">Applications where another agent is on record. They are left out of your counts, calendar and reports. Tick the ones that are yours after all.</span>
          ) : (
            <span>
              {otherCount > 0 && <b>{otherCount} application{otherCount === 1 ? ' is' : 's are'} filed by other agents and hidden. </b>}
              {unverified > 0 && <span>{unverified} could not be tallied with your agent name yet (details or name missing).</span>}
            </span>
          )}
          <span className="ml-auto flex gap-2">
            {view === 'other_agent'
              ? <>
                  {overview?.can_manage && otherCount > 0 && <button type="button" className={t.btn} onClick={removeAllOther} data-testid="remove-other-agent"><Trash2 className="w-3.5 h-3.5" />Delete all {otherCount}</button>}
                  <button type="button" className={t.btn} onClick={() => setView('own')}>Back to my portfolio</button>
                </>
              : otherCount > 0 && <button type="button" className={t.btn} onClick={() => setView('other_agent')} data-testid="show-other-agent">Review them</button>}
          </span>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <select className={t.input} value={field} onChange={(e) => setField(e.target.value)} aria-label="Search in">
          {SEARCH_FIELDS.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
        </select>
        <div className="relative flex-1 min-w-[220px]">
          <Search className={`absolute left-2.5 top-2.5 w-4 h-4 ${t.muted}`} />
          <input className={`${t.input} w-full pl-8`} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search applications"
            placeholder={(SEARCH_FIELDS.find((f) => f.id === field) || SEARCH_FIELDS[0]).hint} />
        </div>
        <select className={t.input} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
          <option value="">All status</option>
          {[...new Set([...(overview?.status_counts || []).map((x) => x.label), 'Registered', 'Objected', 'Opposed', 'Advertised', 'Accepted', 'Formalities', 'Refused', 'Abandoned', 'Withdrawn'])].map((s) => <option key={s}>{s}</option>)}
        </select>
        <select className={t.input} value={agent} onChange={(e) => setAgent(e.target.value)} aria-label="Agent code">
          <option value="">All agent codes</option>
          {(overview?.agents || []).map((a) => <option key={a.id} value={a.agent_code}>{a.agent_code}</option>)}
        </select>
      </div>

      {!loading && rows.length === 0 ? (
        <div className={`border p-8 text-center ${t.card}`}>
          <Briefcase className="w-7 h-7 mx-auto mb-2" style={{ color: BLUE }} />
          <div className={`text-[14px] font-semibold ${t.text}`}>{q || status || agent ? 'Nothing matches these filters' : "Bring in your firm's applications"}</div>
          <div className={`text-[12px] mt-1 ${t.muted}`}>Add an agent code, sign in to IP India eFiling, or upload a list of application numbers.</div>
          {overview?.can_manage && !(q || status || agent) && <button type="button" className={`${t.primary} mt-3`} style={{ background: BLUE }} onClick={onAdd}><Plus className="w-3.5 h-3.5" />Add agent</button>}
        </div>
      ) : (
        <div className={`border overflow-x-auto ${t.card}`}>
          <table className="w-full border-collapse min-w-[860px]">
            <thead><tr>
              <th className={th}>Application</th><th className={th}>Mark</th><th className={th}>Class</th><th className={th}>Status</th>
              <th className={th}>Proprietor / client</th><th className={th}>Renewal</th><th className={th}>Look-alikes</th><th className={`${th} text-right`}>Actions</th>
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className={`border-t ${t.line}`}>
                  <td className={td}><div className="font-mono">{r.application_number}</div><div className={`text-[11px] ${t.muted}`}>{fmtDate(r.filing_date)}</div></td>
                  <td className={td}>
                    <div className="flex items-center gap-2">
                      {r.trademark_image_url ? <img src={r.trademark_image_url} alt="" className="w-7 h-7 object-contain border bg-white" loading="lazy" /> : null}
                      {r.word_mark ? <span className="font-semibold">{r.word_mark}</span>
                        : <span className={`text-[11px] ${t.muted}`} title="Filled in by the morning checks, about 40 a day">{r.details_pending ? 'Name coming' : '—'}</span>}
                    </div>
                    {(r.agent_codes || []).length > 0 && <div className={`text-[11px] ${t.muted}`}>Agent {r.agent_codes.join(', ')}</div>}
                    {view === 'other_agent' && <div className="text-[11px] text-amber-700" data-testid="attorney-on-record">On record: {r.attorney_on_record || r.attorney || 'unknown'}</div>}
                  </td>
                  <td className={td}>{r.class_number || '—'}</td>
                  <td className={td}>{r.tm_status ? <Pill tone={statusTone(r.tm_status)}>{r.tm_status}</Pill> : <span className={t.muted}>Not fetched</span>}</td>
                  <td className={td}><div className="line-clamp-2">{r.client_name || r.proprietor || '—'}</div></td>
                  <td className={td}>{r.renewal_due ? <span className={r.renewal_status === 'overdue' || r.renewal_status === 'critical' ? 'text-red-600 font-semibold' : ''}>{fmtDate(r.renewal_due)}</span> : <span className={t.muted}>—</span>}</td>
                  <td className={td}>
                    {r.lookalike_count ? (
                      <button type="button" className="text-red-600 font-semibold underline-offset-2 hover:underline" onClick={() => onShowLookalikes(r)}>{r.lookalike_count} found</button>
                    ) : <span className={t.muted}>None</span>}
                  </td>
                  <td className={`${td} text-right whitespace-nowrap`}>
                    <div className="inline-flex items-center justify-end gap-1 min-w-[196px]" data-testid="row-actions">
                      {view === 'own' && <IconBtn title="Share status with client" tone="green" testId="share-btn" onClick={() => setShareMark(r)}><Share2 className="w-4 h-4" /></IconBtn>}
                      {view === 'own' && gate.enabled && (gate.links[r.id] || []).length > 0
                        ? <IconBtn title="Task created. Create another" tone="blue" onClick={() => setTaskSeed({ tm_id: r.id, kind: 'reply', date: '', word_mark: r.word_mark, application_number: r.application_number })}><CheckSquare className="w-4 h-4" /></IconBtn>
                        : view === 'own' && gate.enabled && <IconBtn title="Create task: file reply or attend hearing" tone="blue" testId="task-btn" onClick={() => setTaskSeed({ tm_id: r.id, kind: 'reply', date: '', word_mark: r.word_mark, application_number: r.application_number })}><ListChecks className="w-4 h-4" /></IconBtn>}
                      <IconBtn title="Refresh status and look-alikes" tone="amber" onClick={() => refresh(r)} disabled={busy === r.id}>
                        {busy === r.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
                      </IconBtn>
                      {r.detail_url ? <IconBtn title="Open record" tone="navy" href={r.detail_url}><ExternalLink className="w-4 h-4" /></IconBtn> : <span className="w-7 h-7 shrink-0" aria-hidden="true" />}
                      {overview?.can_manage && view === 'other_agent' && <IconBtn title="This one is mine: keep it" tone="teal" onClick={() => keep(r)}><Check className="w-4 h-4" /></IconBtn>}
                      {overview?.can_manage && <IconBtn title="Remove" tone="red" onClick={() => remove(r)}><Trash2 className="w-4 h-4" /></IconBtn>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pager page={page} pages={pages} total={total} size={size} loading={loading} onPage={goPage} onSize={setSize} />
        </div>
      )}
      {shareMark && <ShareModal mark={shareMark} onClose={() => setShareMark(null)} />}
      {taskSeed && <TaskModal seed={taskSeed} onClose={() => setTaskSeed(null)} onCreated={gate.reload} />}
    </div>
  );
}

/* ── look-alike / journal hits table ──────────────────────────────────────── */

function HitsTable({ rows, onState, empty }) {
  const t = useTheme();
  if (!rows.length) return <div className={`border p-8 text-center text-[12px] ${t.card} ${t.muted}`}>{empty}</div>;
  const th = `px-2.5 py-2 text-left text-[11px] font-semibold ${t.head}`;
  const td = `px-2.5 py-2 text-[12px] align-top ${t.text}`;
  return (
    <div className={`border overflow-x-auto ${t.card}`}>
      <table className="w-full border-collapse min-w-[860px]">
        <thead><tr>
          <th className={th}>Your mark</th><th className={th}>Their mark</th><th className={th}>Match</th>
          <th className={th}>Their status</th><th className={th}>Proprietor</th><th className={`${th} text-right`}>Actions</th>
        </tr></thead>
        <tbody>
          {rows.map((h) => {
            const m = MATCH[h.match_type] || { label: h.match_type, tone: 'slate' };
            return (
              <tr key={h.id} className={`border-t ${t.line}`}>
                <td className={td}><div className="font-semibold">{h.my_mark}</div><div className={`text-[11px] ${t.muted}`}>{h.my_application_number} · class {h.my_class || '—'}</div></td>
                <td className={td}><div className="font-semibold">{h.their_mark}</div><div className={`text-[11px] ${t.muted}`}>{h.their_application_number} · class {h.their_class || '—'}{h.their_filing_date ? ` · filed ${fmtDate(h.their_filing_date)}` : ''}</div></td>
                <td className={td}><div className="flex flex-wrap gap-1"><Pill tone={m.tone}>{m.label}</Pill>{h.same_class ? <Pill tone="red">Same class</Pill> : <Pill>Other class</Pill>}</div></td>
                <td className={td}>{h.their_status ? <Pill tone={statusTone(h.their_status)}>{h.their_status}</Pill> : '—'}</td>
                <td className={td}><div className="line-clamp-2">{h.their_proprietor || '—'}</div></td>
                <td className={`${td} text-right whitespace-nowrap`}>
                  {h.state !== 'watching' && <button type="button" className={`${t.btn} h-7`} onClick={() => onState(h, 'watching')}>Watch</button>}{' '}
                  {h.state !== 'dismissed' && <button type="button" className={`${t.btn} h-7`} onClick={() => onState(h, 'dismissed')}>Dismiss</button>}{' '}
                  {h.state !== 'new' && <button type="button" className={`${t.btn} h-7`} onClick={() => onState(h, 'new')}>Move to new</button>}
                  {h.their_url && <a href={h.their_url} target="_blank" rel="noopener noreferrer" aria-label="Open their record" className={`inline-block p-1 align-middle ${t.muted}`}><ExternalLink className="w-4 h-4" /></a>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const STATES = [{ id: 'new', label: 'New' }, { id: 'watching', label: 'Watching' }, { id: 'dismissed', label: 'Dismissed' }, { id: 'all', label: 'All' }];

function StateFilter({ value, onChange }) {
  const t = useTheme();
  return (
    <div className={`inline-flex border ${t.line}`}>
      {STATES.map((s) => (
        <button key={s.id} type="button" onClick={() => onChange(s.id)} aria-pressed={value === s.id}
          className={`px-3 h-8 text-[12px] font-semibold border-r last:border-r-0 ${t.line} ${value === s.id ? 'text-white' : t.muted}`}
          style={value === s.id ? { background: BLUE } : undefined}>{s.label}</button>
      ))}
    </div>
  );
}

function LookalikesTab({ focus, onClearFocus, reloadKey, onChanged }) {
  const t = useTheme();
  const [state, setState] = useState('new');
  const [showAll, setShowAll] = useState(false);
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [hidden, setHidden] = useState(0);

  const load = useCallback(async () => {
    try {
      const { data } = await api.get(`${BASE}/lookalikes`, { params: { state: focus ? 'all' : state, tm_id: focus?.id, show: showAll ? 'all' : 'relevant' } });
      setRows(data.items); setTotal(data.total); setHidden(data.hidden_low || 0);
    } catch (e) { toast.error(err(e, "Couldn't load look-alike marks.")); }
  }, [state, focus, showAll]);
  useEffect(() => { load(); }, [load, reloadKey]);

  const setRowState = async (h, s) => {
    try { await api.put(`${BASE}/lookalikes/${h.id}`, { state: s }); load(); onChanged(); } catch (e) { toast.error(err(e, 'Could not update it.')); }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {!focus && <StateFilter value={state} onChange={setState} />}
        {focus && (
          <span className={`inline-flex items-center gap-2 border px-2 h-8 text-[12px] ${t.line} ${t.text}`}>
            Showing look-alikes of <b>{focus.word_mark}</b> ({focus.application_number})
            <button type="button" onClick={onClearFocus} aria-label="Show all"><X className="w-3.5 h-3.5" /></button>
          </span>
        )}
        <label className={`inline-flex items-center gap-2 text-[12px] ${t.text}`} title="Other classes and refused / abandoned / removed marks are kept but not alerted">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          Include other classes &amp; dead marks{!showAll && hidden ? ` (${hidden} hidden)` : ''}
        </label>
        <span className={`ml-auto text-[11px] ${t.muted}`}>{total} mark{total === 1 ? '' : 's'} · {showAll ? 'all classes' : 'same class, live marks'} · searched on the brand words (logo / device words left out)</span>
      </div>
      <HitsTable rows={rows} onState={setRowState} empty={state === 'new' && !focus ? 'No new look-alike marks in the same class. The morning checks add any they find here.' : 'Nothing here.'} />
    </div>
  );
}

function JournalTab({ overview, reloadKey, onChanged }) {
  const t = useTheme();
  const manage = overview?.can_manage;
  const [data, setData] = useState({ settings: {}, hits: [] });
  const [lastNo, setLastNo] = useState('');
  const [checkNo, setCheckNo] = useState('');
  const [state, setState] = useState('all');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (no) => {
    try {
      const { data: d } = await api.get(`${BASE}/journal`, { params: { journal_no: no || undefined, state } });
      setData(d); setLastNo((v) => v || d.settings?.last_checked_no || '');
    } catch (e) { toast.error(err(e, "Couldn't load journal matches.")); }
  }, [state]);
  useEffect(() => { load(); }, [load, reloadKey]);

  const save = async () => {
    try { await api.put(`${BASE}/journal`, { last_checked_no: lastNo }); toast.success('Saved. The weekly check reads the journals after this one.'); onChanged(); } catch (e) { toast.error(err(e, 'Could not save.')); }
  };
  const check = async () => {
    if (!checkNo.trim()) { toast.error('Enter a journal number.'); return; }
    setBusy(true);
    try {
      const { data: r } = await api.post(`${BASE}/journal/check`, { last_checked_no: checkNo });
      toast.success(`Journal ${checkNo}: ${r.records}${r.total && r.total > r.records ? ` of ${r.total}` : ''} filings read, ${r.matches} match your portfolio (${r.new} new).`);
      if (r.total && r.total > r.records) toast.message("TradeMarx returns at most 1,000 filings per journal, or fewer when today's limit runs low.");
      load(checkNo); onChanged();
    } catch (e) { toast.error(err(e, 'Journal check failed.')); } finally { setBusy(false); }
  };
  const setRowState = async (h, s) => {
    try { await api.put(`${BASE}/lookalikes/${h.id}`, { state: s }); load(data.journal_no); onChanged(); } catch (e) { toast.error(err(e, 'Could not update it.')); }
  };
  const history = data.settings?.history || [];

  return (
    <div className="space-y-3">
      <div className={`border p-3 grid gap-4 md:grid-cols-3 ${t.card}`}>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>Last journal reviewed</div>
          <div className={`text-[11px] mb-2 ${t.muted}`}>Each morning the check reads any journal published after this one.</div>
          <div className="flex gap-2">
            <input className={`${t.input} w-28`} value={lastNo} onChange={(e) => setLastNo(e.target.value)} placeholder="2250" disabled={!manage} aria-label="Last journal reviewed" />
            {manage && <button type="button" className={t.btn} onClick={save}>Save</button>}
          </div>
        </div>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>Check a journal now</div>
          <div className={`text-[11px] mb-2 ${t.muted}`}>Matches every mark in it against your whole portfolio.</div>
          <div className="flex gap-2">
            <input className={`${t.input} w-28`} value={checkNo} onChange={(e) => setCheckNo(e.target.value)} placeholder="2251" disabled={!manage} aria-label="Journal number to check" />
            {manage && <button type="button" className={t.primary} style={{ background: BLUE }} onClick={check} disabled={busy}>{busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}Check</button>}
          </div>
        </div>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>Recent journals</div>
          {history.length === 0 ? <div className={`text-[11px] mt-1 ${t.muted}`}>None checked yet.</div> : (
            <div className="mt-1 flex flex-wrap gap-1.5">
              {history.slice(-8).reverse().map((h) => (
                <button key={`${h.journal_no}-${h.at}`} type="button" onClick={() => load(h.journal_no)}
                  className={`border px-2 h-7 text-[11px] ${t.line} ${String(data.journal_no) === String(h.journal_no) ? 'text-white' : t.text}`}
                  style={String(data.journal_no) === String(h.journal_no) ? { background: BLUE } : undefined}
                  title={`${h.records} marks read, ${h.matches} matches`}>
                  {h.journal_no} · {h.matches}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="flex items-center gap-3">
        <StateFilter value={state} onChange={setState} />
        <span className={`text-[11px] ${t.muted}`}>{data.journal_no ? `Journal ${data.journal_no}` : 'No journal selected'} · {data.hits.length} match{data.hits.length === 1 ? '' : 'es'}</span>
      </div>
      <HitsTable rows={data.hits} onState={setRowState} empty={data.journal_no ? 'No marks in this journal look like yours.' : 'Set the last journal reviewed, or check one now.'} />
    </div>
  );
}

/* ── hearings & oppositions ───────────────────────────────────────────────── */

const KIND = {
  objection: { label: 'Objection hearing', tone: 'amber' },
  review: { label: 'Review', tone: 'blue' },
  opposition: { label: 'Opposition', tone: 'red' },
  rectification: { label: 'Rectification', tone: 'red' },
};

function HearingsTab({ overview, reloadKey, onChanged }) {
  const t = useTheme();
  const manage = overview?.can_manage;
  const [scope, setScope] = useState('upcoming');
  const [data, setData] = useState({ items: [], settings: {} });
  const [hSeed, setHSeed] = useState(null);
  const hGate = useTaskGate((data.items || []).map((h) => ({ id: h.tm_id })));
  const [opp, setOpp] = useState({ items: [], total: 0 });
  const [matters, setMatters] = useState({ items: [], total: 0 });
  const [names, setNames] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [{ data: h }, { data: o }, { data: m }] = await Promise.all([
        api.get(`${BASE}/hearings`, { params: { scope } }),
        api.get(`${BASE}/items`, { params: { search: 'oppos', field: 'status', limit: 200 } }),
        api.get(`${BASE}/items`, { params: { relation: 'opposition', limit: 200 } }),
      ]);
      setData(h); setOpp(o); setMatters(m); setNames((v) => v || (h.settings?.agent_names || []).join(', '));
    } catch (e) { toast.error(err(e, "Couldn't load hearings.")); }
  }, [scope]);
  useEffect(() => { load(); }, [load, reloadKey]);

  const check = async () => {
    setBusy(true);
    try {
      const { data: r } = await api.post(`${BASE}/hearings/check`, {}, { timeout: 90000 });
      toast.success(`IP India's list has ${r.listed} hearings (${(r.dates || []).join(', ') || 'no date'}); ${r.matched} are yours${r.new ? `, ${r.new} new` : ''}.`);
      load(); onChanged();
    } catch (e) { toast.error(err(e, "Couldn't read IP India's hearing list.")); } finally { setBusy(false); }
  };
  const saveNames = async () => {
    try {
      const list = names.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
      await api.put(`${BASE}/hearings-settings`, { agent_names: list });
      toast.success('Saved. Hearings listed under these names are picked up too.');
    } catch (e) { toast.error(err(e, 'Could not save.')); }
  };
  const setState = async (h, state) => {
    try { await api.put(`${BASE}/hearings/${encodeURIComponent(h.id)}`, { state }); load(); onChanged(); } catch (e) { toast.error(err(e, 'Could not update it.')); }
  };

  const th = `px-2.5 py-2 text-left text-[11px] font-semibold ${t.head}`;
  const td = `px-2.5 py-2 text-[12px] align-top ${t.text}`;
  const st = data.settings || {};
  return (
    <div className="space-y-3">
      <div className={`border p-3 grid gap-4 md:grid-cols-3 ${t.card}`}>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>IP India hearing cause list</div>
          <div className={`text-[11px] mb-2 ${t.muted}`}>
            Read every morning before hearings start and matched to your applications and agent names.
            {st.last_checked_at ? ` Last read ${fmtDate(st.last_checked_at)}: ${st.listed ?? 0} hearings listed, ${st.matched ?? 0} yours.` : ' Not read yet.'}
          </div>
          <button type="button" className={t.primary} style={{ background: BLUE }} onClick={check} disabled={busy}>
            {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}Check today's list now
          </button>
        </div>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>Other dates</div>
          <div className={`text-[11px] mb-2 ${t.muted}`}>IP India only shows other dates after a captcha, so search them on its page by agent name or application number.</div>
          <a href={data.cause_list_url || 'https://tmrsearch.ipindia.gov.in/TMRDynamicUtility/CauseListForHearingCase/Index'} target="_blank" rel="noopener noreferrer" className={`${t.btn} inline-flex`}>
            <ExternalLink className="w-3.5 h-3.5" />Open IP India cause list
          </a>
        </div>
        <div>
          <div className={`text-[12px] font-semibold ${t.text}`}>Agent names on the list</div>
          <div className={`text-[11px] mb-2 ${t.muted}`}>Names as IP India prints them (e.g. MANTHAN DESAI), so hearings of applications not yet in the portfolio show up too.</div>
          <div className="flex gap-2">
            <input className={`${t.input} flex-1`} value={names} onChange={(e) => setNames(e.target.value)} placeholder="MANTHAN DESAI" disabled={!manage} aria-label="Agent names" />
            {manage && <button type="button" className={t.btn} onClick={saveNames}>Save</button>}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className={`inline-flex border ${t.line}`}>
          {[['upcoming', 'Today & upcoming'], ['past', 'Past'], ['all', 'All']].map(([id, label]) => (
            <button key={id} type="button" onClick={() => setScope(id)} aria-pressed={scope === id}
              className={`px-3 h-8 text-[12px] font-semibold border-r last:border-r-0 ${t.line} ${scope === id ? 'text-white' : t.muted}`}
              style={scope === id ? { background: BLUE } : undefined}>{label}</button>
          ))}
        </div>
        <span className={`text-[11px] ${t.muted}`}>{data.items.length} hearing{data.items.length === 1 ? '' : 's'}</span>
      </div>

      {data.items.length === 0 ? (
        <div className={`border p-8 text-center text-[12px] ${t.card} ${t.muted}`}>
          {scope === 'upcoming' ? "None of your applications are on today's IP India hearing list." : 'No hearings recorded yet.'}
        </div>
      ) : (
        <div className={`border overflow-x-auto ${t.card}`}>
          <table className="w-full border-collapse min-w-[920px]">
            <thead><tr>
              <th className={th}>Hearing</th><th className={th}>Application</th><th className={th}>Applicant</th>
              <th className={th}>Agent</th><th className={th}>Type</th><th className={th}>Room</th><th className={`${th} text-right`}>Actions</th>
            </tr></thead>
            <tbody>
              {data.items.map((h) => {
                const k = KIND[h.kind] || { label: h.application_type || 'Hearing', tone: 'slate' };
                return (
                  <tr key={h.id} className={`border-t ${t.line} ${h.state === 'done' ? 'opacity-60' : ''}`}>
                    <td className={td}><div className="font-semibold">{fmtDate(h.hearing_date)}</div><div className={`text-[11px] ${t.muted}`}>{h.slot || '—'}</div></td>
                    <td className={td}><div className="font-mono">{h.application_number}</div><div className={`text-[11px] ${t.muted}`}>{h.word_mark || (h.matched_by === 'agent name' ? 'Not in portfolio yet' : '—')}</div></td>
                    <td className={td}><div className="line-clamp-2">{h.applicant_name || '—'}</div></td>
                    <td className={td}><div className="line-clamp-2">{h.agent_name || '—'}</div></td>
                    <td className={td}><Pill tone={k.tone} title={h.application_type}>{k.label}</Pill></td>
                    <td className={td}>{h.room || '—'}</td>
                    <td className={`${td} text-right whitespace-nowrap`}>
                      <div className="inline-flex items-center justify-end gap-1.5">
                        {hGate.enabled && h.tm_id && ((hGate.links[h.tm_id] || []).some((l) => l.kind === 'hearing' && l.date === h.hearing_date)
                          ? <span className="inline-flex items-center justify-center w-7 h-7 text-sky-700" title="Task created" data-testid="task-done"><CheckSquare className="w-4 h-4" /></span>
                          : <IconBtn title="Create task: attend hearing" tone="blue" testId="hearing-task-btn" onClick={() => setHSeed({ tm_id: h.tm_id, kind: 'hearing', date: h.hearing_date, word_mark: h.word_mark, application_number: h.application_number })}><ListChecks className="w-4 h-4" /></IconBtn>)}
                        {h.state === 'done'
                          ? <button type="button" className={`${t.btn} h-7`} onClick={() => setState(h, 'new')}>Reopen</button>
                          : <button type="button" className={`${t.btn} h-7`} onClick={() => setState(h, 'done')}><CheckCircle2 className="w-3.5 h-3.5" />Done</button>}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className={`text-[13px] font-semibold pt-2 ${t.text}`}>Your opposed applications ({opp.total})</div>
      {opp.items.length === 0 ? (
        <div className={`border p-6 text-center text-[12px] ${t.card} ${t.muted}`}>No application in the portfolio has an opposition status yet. Statuses update with the morning checks.</div>
      ) : (
        <div className={`border overflow-x-auto ${t.card}`}>
          <table className="w-full border-collapse min-w-[760px]">
            <thead><tr>
              <th className={th}>Application</th><th className={th}>Mark</th><th className={th}>Class</th><th className={th}>Status</th><th className={th}>Proprietor / client</th><th className={`${th} text-right`}>Record</th>
            </tr></thead>
            <tbody>
              {opp.items.map((r) => (
                <tr key={r.id} className={`border-t ${t.line}`}>
                  <td className={td}><div className="font-mono">{r.application_number}</div><div className={`text-[11px] ${t.muted}`}>{fmtDate(r.filing_date)}</div></td>
                  <td className={td}><span className="font-semibold">{r.word_mark || '—'}</span></td>
                  <td className={td}>{r.class_number || '—'}</td>
                  <td className={td}><Pill tone={statusTone(r.tm_status)}>{r.tm_status}</Pill></td>
                  <td className={td}><div className="line-clamp-2">{r.client_name || r.proprietor || '—'}</div></td>
                  <td className={`${td} text-right`}>{r.detail_url ? <a href={r.detail_url} target="_blank" rel="noopener noreferrer" aria-label="Open record" className={`inline-block p-1 ${t.muted}`}><ExternalLink className="w-4 h-4" /></a> : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className={`text-[13px] font-semibold pt-2 ${t.text}`}>Opposition &amp; rectification matters — other parties' marks ({matters.total})</div>
      <div className={`text-[11px] -mt-2 ${t.muted}`}>Marks your TM-O filings refer to. They are not your applications, so they stay out of the portfolio, the cards and look-alike checks.</div>
      {matters.items.length === 0 ? (
        <div className={`border p-6 text-center text-[12px] ${t.card} ${t.muted}`}>None yet. Upload your eFiling history again (or sign in to eFiling) to sort TM-O references here.</div>
      ) : (
        <div className={`border overflow-x-auto ${t.card}`}>
          <table className="w-full border-collapse min-w-[760px]">
            <thead><tr>
              <th className={th}>Their application</th><th className={th}>Mark</th><th className={th}>Class</th><th className={th}>Status</th><th className={th}>Proprietor</th><th className={th}>Your forms</th>
            </tr></thead>
            <tbody>
              {matters.items.map((r) => (
                <tr key={r.id} className={`border-t ${t.line}`}>
                  <td className={td}><span className="font-mono">{r.application_number}</span></td>
                  <td className={td}><span className="font-semibold">{r.word_mark || 'Name coming'}</span></td>
                  <td className={td}>{r.class_number || '—'}</td>
                  <td className={td}>{r.tm_status ? <Pill tone={statusTone(r.tm_status)}>{r.tm_status}</Pill> : '—'}</td>
                  <td className={td}><div className="line-clamp-2">{r.proprietor || '—'}</div></td>
                  <td className={td}>{(r.ref_forms || []).join(', ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {hSeed && <TaskModal seed={hSeed} onClose={() => setHSeed(null)} onCreated={hGate.reload} />}
    </div>
  );
}

/* ── examination reports (opens from its card) ───────────────────────────── */

function ExaminationPage({ overview, reloadKey, onChanged, onBack }) {
  const t = useTheme();
  const [state, setState] = useState('pending');
  const [data, setData] = useState({ items: [], counts: {} });
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);
  const size = 50;

  const load = useCallback(async () => {
    setLoading(true);
    try { const { data: d } = await api.get(`${BASE}/examination`, { params: { state } }); setData(d); setPage(1); }
    catch (e) { toast.error(err(e, "Couldn't load examination reports.")); } finally { setLoading(false); }
  }, [state]);
  useEffect(() => { load(); }, [load, reloadKey]);

  const save = async (r, body) => {
    try { await api.put(`${BASE}/items/${r.id}/examination`, body); load(); onChanged(); }
    catch (e) { toast.error(err(e, 'Could not save it.')); }
  };

  const needle = q.trim().toLowerCase();
  const rows = data.items.filter((r) => !needle || [r.application_number, r.word_mark, r.proprietor, r.client_name]
    .some((v) => String(v || '').toLowerCase().includes(needle)));
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const shown = rows.slice((page - 1) * size, page * size);
  const c = data.counts || {};
  const th = `px-2.5 py-2 text-left text-[11px] font-semibold ${t.head}`;
  const td = `px-2.5 py-2 text-[12px] align-top ${t.text}`;
  const dueTone = (r) => (r.exam_days_left == null ? 'slate' : r.exam_days_left < 0 ? 'red' : r.exam_days_left <= 7 ? 'amber' : 'blue');
  const dueText = (r) => (r.exam_days_left == null ? 'Add report date'
    : r.exam_days_left < 0 ? `${-r.exam_days_left} days overdue` : r.exam_days_left === 0 ? 'Due today' : `${r.exam_days_left} days left`);

  return (
    <div className="space-y-3">
      <div className={`border p-3 flex flex-wrap items-center gap-3 ${t.card}`}>
        <button type="button" className={t.btn} onClick={onBack}>← Back to portfolio</button>
        <div className="min-w-0">
          <div className={`text-[14px] font-bold ${t.text}`}>Objected — examination reports</div>
          <div className={`text-[11px] ${t.muted}`}>
            Reply due one month from receiving the report — Trade Marks Rules 2017, rule 33(4); without a reply the Registrar may treat the application as abandoned.
            Replies are read from MIS-R filings in your eFiling history.
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className={`inline-flex border ${t.line}`}>
          {[['pending', `Awaiting reply (${c.pending ?? 0})`], ['replied', `Replied (${c.replied ?? 0})`]].map(([id, label]) => (
            <button key={id} type="button" onClick={() => setState(id)} aria-pressed={state === id}
              className={`px-3 h-9 text-[12px] font-semibold border-r last:border-r-0 ${t.line} ${state === id ? 'text-white' : t.muted}`}
              style={state === id ? { background: BLUE } : undefined}>{label}</button>
          ))}
        </div>
        {state === 'pending' && c.overdue ? <Pill tone="red">{c.overdue} overdue</Pill> : null}
        {state === 'pending' && c.no_report_date ? <span className={`text-[11px] ${t.muted}`}>{c.no_report_date} without a report date — add it to start the one-month count</span> : null}
        <div className="relative ml-auto min-w-[240px]">
          <Search className={`absolute left-2.5 top-2.5 w-4 h-4 ${t.muted}`} />
          <input className={`${t.input} w-full pl-8`} value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Application no., mark or proprietor" aria-label="Search examination reports" />
        </div>
      </div>

      {loading ? <div className={`border p-8 text-center text-[12px] ${t.card} ${t.muted}`}>Loading…</div> : shown.length === 0 ? (
        <div className={`border p-8 text-center text-[12px] ${t.card} ${t.muted}`}>{state === 'pending' ? 'No examination report is waiting for a reply.' : 'No replies recorded yet. Upload your eFiling history (MIS-R rows) or mark replies here.'}</div>
      ) : (
        <div className={`border overflow-x-auto ${t.card}`}>
          <table className="w-full border-collapse min-w-[980px]">
            <thead><tr>
              <th className={th}>Application</th><th className={th}>Mark</th><th className={th}>Class</th><th className={th}>Status</th>
              <th className={th}>Report received</th>
              {state === 'pending' ? <><th className={th}>Reply due</th><th className={th}>Time left</th></> : <><th className={th}>Reply filed</th><th className={th}>Filed as</th></>}
              <th className={`${th} text-right`}>{state === 'pending' ? 'Mark replied' : ''}</th>
            </tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id} className={`border-t ${t.line}`}>
                  <td className={td}><div className="font-mono">{r.application_number}</div><div className={`text-[11px] ${t.muted}`}>{fmtDate(r.filing_date)}</div></td>
                  <td className={td}><div className="font-semibold">{r.word_mark || 'Name coming'}</div><div className={`text-[11px] line-clamp-1 ${t.muted}`}>{r.client_name || r.proprietor || ''}</div></td>
                  <td className={td}>{r.class_number || '—'}</td>
                  <td className={td}>{r.tm_status ? <Pill tone={statusTone(r.tm_status)}>{r.tm_status}</Pill> : '—'}</td>
                  <td className={td}>
                    <input type="date" className={`${t.input} h-8 py-0 w-[140px]`} style={{ height: 32, minHeight: 32 }} value={r.exam_report_date || ''} max={new Date().toISOString().slice(0, 10)}
                      onChange={(e) => save(r, { exam_report_date: e.target.value })} aria-label={`Report received for ${r.application_number}`} />
                  </td>
                  {state === 'pending' ? (
                    <>
                      <td className={td}>{r.exam_due_date ? fmtDate(r.exam_due_date) : '—'}</td>
                      <td className={td}><Pill tone={dueTone(r)}>{dueText(r)}</Pill></td>
                    </>
                  ) : (
                    <>
                      <td className={td}>{fmtDate(r.exam_reply_date)}</td>
                      <td className={td}>{r.exam_reply_form || '—'}</td>
                    </>
                  )}
                  <td className={`${td} text-right`}>
                    {state === 'pending' ? (
                      <input type="date" className={`${t.input} h-8 py-0 w-[140px]`} style={{ height: 32, minHeight: 32 }} value="" max={new Date().toISOString().slice(0, 10)}
                        onChange={(e) => e.target.value && save(r, { exam_reply_date: e.target.value })} aria-label={`Reply filed on for ${r.application_number}`} title="Date the reply was filed" />
                    ) : r.exam_reply_form === 'marked by hand' ? (
                      <button type="button" className={`${t.btn} h-7`} onClick={() => save(r, { exam_reply_date: '' })}>Undo</button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length > size && <Pager page={page} pages={pages} total={rows.length} size={size} onPage={(n) => setPage(Math.min(Math.max(1, n), pages))} onSize={() => {}} />}
        </div>
      )}
    </div>
  );
}

/* ── workspace ────────────────────────────────────────────────────────────── */

export default function TrademarkWorkspace({ tab, onTab, children, canDocument = true, applicants }) {
  const t = useTheme();
  const [overview, setOverview] = useState(null);
  const [showConnect, setShowConnect] = useState(false);
  const [focus, setFocus] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [jump, setJump] = useState(null);       // {value, n}: a status card was clicked
  const goStatus = (value) => { setJump({ value, n: Date.now() }); onTab('portfolio'); };
  const section = sectionOf(tab);
  const lastAgentTab = useRef('portfolio');                 // coming back to Trademark Agent reopens the service you were on
  if (section === 'agent') lastAgentTab.current = tab;
  const goSection = (id) => onTab(id === 'agent' ? lastAgentTab.current : id);

  const loadOverview = useCallback(async () => {
    try { const { data } = await api.get(`${BASE}/overview`); setOverview(data); } catch { /* the page still offers search */ }
  }, []);
  const changed = useCallback(() => { loadOverview(); }, [loadOverview]);
  const onFinished = useCallback((j) => {
    if (j?.status === 'done') toast.success(j.message || 'Done');
    if (j?.status === 'error') toast.error(j.message || 'Stopped');
    loadOverview(); setReloadKey((k) => k + 1);
  }, [loadOverview]);
  const [job, watch, clearJob] = useJob(onFinished);

  useEffect(() => { loadOverview(); }, [loadOverview]);
  useEffect(() => { if (overview?.running_job && !job) watch(overview.running_job); }, [overview, job, watch]);

  const sync = async (a) => {
    try { const { data } = await api.post(`${BASE}/agents/${a.id}/sync`); watch(data); } catch (e) { toast.error(err(e, 'Sync failed to start.')); }
  };
  const removeAgent = async (a) => {
    if (!window.confirm(`Remove agent code ${a.agent_code}? Its applications stay in the portfolio.`)) return;
    try { await api.delete(`${BASE}/agents/${a.id}`); loadOverview(); } catch (e) { toast.error(err(e, 'Could not remove it.')); }
  };
  const verifyAgents = async () => {
    try { const { data } = await api.post(`${BASE}/agents/verify`); watch(data); } catch (e) { toast.error(err(e, 'Could not start the check.')); }
  };
  const renameAgent = async (a) => {
    const name = window.prompt(`Name of the agent for code ${a.agent_code}, exactly as registered with the Trade Marks Registry:`, a.name || '');
    if (name == null) return;
    try { await api.put(`${BASE}/agents/${a.id}`, { name: name.trim() }); loadOverview(); toast.success('Name saved. Run "Verify agent names" to tally.'); }
    catch (e) { toast.error(err(e, 'Could not save the name.')); }
  };
  const checkNow = async () => {
    try { const { data } = await api.post(`${BASE}/check-now`); watch(data); } catch (e) { toast.error(err(e, 'Checks failed to start.')); }
  };

  const s = overview?.stats || {};
  const stats = [
    { label: 'Applications', value: s.applications ?? '—', color: BLUE, onClick: () => onTab('portfolio') },
    { label: 'Registered', value: s.registered ?? '—', color: '#15803d', onClick: () => goStatus('Registered') },
    { label: s.exam_overdue ? `Objected · ${s.exam_overdue} reply overdue` : 'Objected · exam reports', value: s.objected ?? '—',
      color: s.exam_overdue ? '#b91c1c' : '#b45309', onClick: () => onTab('examination') },
    { label: 'Opposed', value: s.opposed ?? '—', color: '#b91c1c', onClick: () => goStatus('Opposed') },
    { label: 'Hearings', value: s.hearings_upcoming ?? '—', color: '#0D3B66', onClick: () => onTab('hearings') },
    { label: 'Renewals in 30 days', value: s.due_30 ?? '—', color: '#7c3aed' },
    { label: 'New look-alikes', value: (s.lookalikes_new ?? 0) + (s.journal_new ?? 0), color: '#b91c1c', onClick: () => onTab('lookalikes') },
    { label: 'Advertised · opposition window', value: s.advertised ?? '—', color: '#0e7490', onClick: () => goStatus('Advertised') },
  ];

  return (
    <div className="space-y-3 mb-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="tablist" aria-label="Trademark Sphere parts" className="onx-tabs onx-tabs-compact" data-testid="tm-sections">
          {TM_SECTIONS.filter((x) => x.id !== 'document' || canDocument).map((x) => (
            <button key={x.id} type="button" role="tab" aria-selected={section === x.id} aria-current={section === x.id ? 'page' : undefined} onClick={() => goSection(x.id)}>
              <x.icon className="w-3.5 h-3.5 shrink-0" /><span>{x.label}</span>
            </button>
          ))}
        </div>
        <button type="button" onClick={() => window.location.reload()} className={t.btn} title="Reload this page"><RefreshCw className="w-3.5 h-3.5" />Refresh</button>
      </div>

      {section === 'agent' && overview && <PageStatCards stats={stats} />}
      {section === 'agent' && overview?.status_counts?.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-2" data-testid="status-cards">
          {overview.status_counts.map((x) => (
            <button key={x.label} type="button" onClick={() => goStatus(x.label)} title={`Show ${x.label} (${x.count})`}
              className={`flex items-center justify-between gap-2 text-left px-3 py-2 border transition-shadow hover:shadow-md ${t.card} ${jump?.value === x.label && tab === 'portfolio' ? 'ring-2 ring-blue-400' : ''}`}>
              <span className={`text-[12px] font-semibold leading-snug break-words min-w-0 ${t.text}`}>{x.label}</span>
              <span className="text-lg font-bold tabular-nums shrink-0" style={{ color: BLUE }}>{x.count}</span>
            </button>
          ))}
        </div>
      )}

      {section === 'agent' && (
        <>
          <div role="tablist" aria-label="Trademark Agent services" className="onx-tabs onx-tabs-compact onx-tabs-line" data-testid="tm-tabs">
            {TM_TABS.map((x) => {
              const on = x.id === tab;
              const badge = x.id === 'lookalikes' ? s.lookalikes_new : x.id === 'journal' ? s.journal_new : x.id === 'hearings' ? s.hearings_new : 0;
              return (
                <button key={x.id} type="button" role="tab" aria-selected={on} aria-current={on ? 'page' : undefined} onClick={() => onTab(x.id)}>
                  <x.icon className="w-3.5 h-3.5 shrink-0" /><span>{x.label}</span>
                  {badge ? <span className="px-1.5 text-[11px] bg-red-600 text-white">{badge}</span> : null}
                </button>
              );
            })}
          </div>

          {overview && !overview.trademarx_ready && (
            <div className="border border-amber-300 bg-amber-50 text-amber-800 px-3 py-2 text-[12px]">TradeMarx isn't connected on the server, so statuses come from the older lookup and look-alike checks are paused.</div>
          )}
          <AgentBar overview={overview} onAdd={() => setShowConnect(true)} onSync={sync} onRemove={removeAgent} onCheck={checkNow} onVerify={verifyAgents} onRename={renameAgent} />
          <JobBar job={job} onClose={clearJob} />
          {tab === 'portfolio' && <PortfolioTab key={jump?.n || 0} jump={jump} overview={overview} reloadKey={reloadKey} onChanged={changed} onAdd={() => setShowConnect(true)}
            onShowLookalikes={(r) => { setFocus(r); onTab('lookalikes'); }} />}
          {tab === 'lookalikes' && <LookalikesTab focus={focus} onClearFocus={() => setFocus(null)} reloadKey={reloadKey} onChanged={changed} />}
          {tab === 'journal' && <JournalTab overview={overview} reloadKey={reloadKey} onChanged={changed} />}
          {tab === 'hearings' && <HearingsTab overview={overview} reloadKey={reloadKey} onChanged={changed} />}
          {tab === 'drafting' && <DraftingTab />}
          {tab === 'tools' && <ToolsTab />}
          {tab === 'clients' && <ClientsTab reloadKey={reloadKey} />}
          {tab === 'board' && <BoardTab />}
          {tab === 'analytics' && <AnalyticsTab reloadKey={reloadKey} />}
          {tab === 'calendar' && <CalendarTab reloadKey={reloadKey} />}
          {tab === 'examination' && <ExaminationPage overview={overview} reloadKey={reloadKey} onChanged={changed} onBack={() => onTab('portfolio')} />}
        </>
      )}
      {section === 'search' && children}
      {section === 'document' && canDocument && <DocumentTab applicants={applicants} />}

      {showConnect && <ConnectAgentModal onClose={() => setShowConnect(false)} onStarted={(j) => { setShowConnect(false); watch(j); loadOverview(); }} />}
    </div>
  );
}
