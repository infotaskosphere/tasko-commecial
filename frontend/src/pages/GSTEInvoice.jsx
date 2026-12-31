/**
 * GST Sphere → E-Invoice (free route, no GSP) and the Client GST Status Board.
 *
 * Create e-invoices from an Excel sales register or Finix sales invoices → the app checks them against the IRP
 * rules → download the bulk-upload JSON → upload it on einvoice1.gst.gov.in (your own login) → import the portal's
 * result Excel / signed JSON here → IRN, Ack No/Date and the signed QR attach to every invoice.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, CheckCircle2, Clock, Download, ExternalLink, FileSpreadsheet, FileUp, Loader2, Pencil, QrCode,
  RefreshCw, Search, ShieldAlert, ShieldCheck, Trash2, Upload, X, Ban, Building2, ListChecks, Info, Users, Save, BookOpen, ChevronDown, ArrowRight, Plus,
  Filter, RotateCcw, User, Check,
} from 'lucide-react';
import { toast } from 'sonner';
import { saveAs } from 'file-saver';
import api from '@/lib/api';
import PullIcon from '@/components/icons/PullIcon';
import { DOC_TYPES, PROBLEM_KINDS, matchesProblem, problemCounts } from '@/lib/einvoiceProblems';
import { useDark } from '@/hooks/useDark';
import { PageStatCards } from '@/components/layout/PageHeader';
import { oneByOne, whatFailed } from '@/lib/oneByOne';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const API = '/gst-annual/einvoice';
const PORTAL = 'https://einvoice1.gst.gov.in';
const STATUS = {
  invalid:    { label: 'Needs fixing',   cls: 'bg-red-50 text-red-700 border-red-200' },
  ready:      { label: 'Ready',          cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  exported:   { label: 'JSON downloaded', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  registered: { label: 'IRN generated',  cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  failed:     { label: 'Portal error',   cls: 'bg-red-50 text-red-700 border-red-200' },
  cancelled:  { label: 'Cancelled',      cls: 'bg-slate-100 text-slate-600 border-slate-200' },
  not_created:{ label: 'Not created',    cls: 'bg-slate-100 text-slate-600 border-slate-200' },
};
const BANDS = [
  { id: 'below5', label: 'Below ₹5 crore (e-invoice not required)' },
  { id: '5to10', label: '₹5–10 crore (e-invoice, no 30-day block)' },
  { id: '10plus', label: '₹10 crore and above (30-day limit)' },
];
/** Buyer has everything the portal needs (name, address, city, 6-digit pincode) — e.g. filled from the party master. */
const buyerComplete = (b) => Boolean(b?.lgl_nm && String(b?.addr1 || '').trim().length >= 3 && String(b?.loc || '').trim()
  && /^\d{6}$/.test(String(b?.pin || '').trim()));
const needsPull = (d) => !['registered', 'cancelled'].includes(d.status) && d.buyer?.gstin && !buyerComplete(d.buyer);

const CLEARTAX = 'https://cleartax.in/gst-number-search/';
async function openClearTax(gstin) {
  try { await navigator.clipboard.writeText(gstin); toast.info(`${gstin} copied — paste it in the ClearTax search box`); } catch { toast.info(`Search ${gstin} on ClearTax`); }
  window.open(CLEARTAX, '_blank', 'noopener,noreferrer');
}
const SOURCE_KEY = 'einv-pull-source';
const getPullSource = () => { try { return localStorage.getItem(SOURCE_KEY) || 'auto'; } catch { return 'auto'; } };
const setPullSource = (v) => { try { localStorage.setItem(SOURCE_KEY, v); } catch { /* ignore */ } window.dispatchEvent(new Event('einv-sources-changed')); };

/** Lookup sources and whether each works right now (set up, and not refused / out of credit last time). */
function useSources() {
  const [st, setSt] = useState(null);
  const load = useCallback(async () => { try { setSt((await api.get(`${API}/lookup-settings`)).data); } catch { setSt(null); } }, []);
  useEffect(() => {
    load();
    window.addEventListener('einv-sources-changed', load);
    return () => window.removeEventListener('einv-sources-changed', load);
  }, [load]);
  return [st, load];
}

/** "Pull from" — Auto (working sources in order) or one working source. */
function SourcePicker({ className = '' }) {
  const [st] = useSources();
  const [val, setVal] = useState(getPullSource);
  const working = st ? Object.entries(st.sources).filter(([, v]) => v.working) : [];
  useEffect(() => { if (st && val !== 'auto' && !working.some(([k]) => k === val)) { setVal('auto'); setPullSource('auto'); } }, [st]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!st) return null;
  return (
    <select className={`${inputCls} ${className}`} value={val} title="Which source Pull uses — only working sources are listed"
      onChange={(e) => { setVal(e.target.value); setPullSource(e.target.value); }}>
      <option value="auto">Pull from: Auto ({working.map(([, v]) => v.label.replace(' (captcha)', '')).join(' → ') || 'none'})</option>
      {working.map(([k, v]) => <option key={k} value={k}>Pull from: {v.label} only</option>)}
    </select>
  );
}

/** Pull registered name / address / pincode for these buyer GSTINs: Cashfree → GSTINCheck on the server (50 per
 *  request); whatever they can't answer opens the GST portal search, where the person types each captcha. */
async function pullParties(gstins, onDone, source = getPullSource()) {
  const list = [...new Set(gstins.filter(Boolean))];
  if (!list.length) { toast.info('Select buyers with a GSTIN first.'); return null; }
  const id = toast.loading(`Pulling details for ${list.length} GSTIN(s)…`);
  let saved = 0, updated = 0;
  const all = [], queue = [], incomplete = [];
  for (let i = 0; i < list.length; i += 50) {
    try {
      const { data } = await api.post(`${API}/parties/pull`, { gstins: list.slice(i, i + 50), source }, { timeout: 600000 });
      saved += data.saved; updated += data.invoices_updated; all.push(...data.results);
      queue.push(...(data.portal_queue || []));
      incomplete.push(...data.results.filter((r) => r.ok && !r.saved));
      toast.loading(`Pulling details… ${Math.min(i + 50, list.length)}/${list.length}`, { id });
    } catch (e) { toast.error(errText(e, 'Lookup failed'), { duration: 10000 }); break; }
  }
  toast.dismiss(id);
  window.dispatchEvent(new Event('einv-sources-changed')); // a source may have just failed or started working
  const missed = all.filter((r) => !r.ok && !r.needs_portal);
  if (missed.length) toast.warning(`${missed.length} not found: ${missed.slice(0, 3).map((m) => `${m.gstin} — ${m.message}`).join('; ')}${missed.length > 3 ? '…' : ''}`, { duration: 10000 });
  if (saved) toast.success(`${saved} part(ies) saved to the party master — ${updated} invoice(s) updated`, { duration: 8000 });
  if (incomplete.length) toast.warning(`${incomplete.length} found without a full address / pincode — finish them on Party Master.`, { duration: 10000 });
  if (queue.length) {
    window.dispatchEvent(new CustomEvent('einv-portal-search', { detail: { gstins: queue, onDone: () => onDone?.(all) } }));
  } else onDone?.(all);
  return all;
}

const CAPTCHA_MODE_KEY = 'einv-captcha-mode';
const BATCH_SIZE = 20;
const PARALLEL = 5; // portal searches running at the same time
async function runPool(items, size, fn) {
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, async () => {
    while (next < items.length) { const item = items[next++]; await fn(item); }
  }));
}

/** GST portal "Search Taxpayer" for GSTINs no paid source answered. Each GSTIN has its own portal session and
 *  captcha; the person types every captcha. Batch: up to 20 on screen, typed and searched together.
 *  One by one: a single captcha at a time. */
export function PortalSearchHost() {
  const [queue, setQueue] = useState([]);
  const [handled, setHandled] = useState(() => new Set());
  const [mode, setModeState] = useState(() => { try { return localStorage.getItem(CAPTCHA_MODE_KEY) || 'batch'; } catch { return 'batch'; } });
  const [saved, setSaved] = useState(0);
  const [fatal, setFatal] = useState('');
  const doneRef = useRef(null);
  const savedRef = useRef(0);
  const foundRef = useRef({}); // gstin → party found on the portal (handed back to whoever asked)
  // one by one
  const [cap, setCap] = useState(null);
  const [text, setText] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const inputRef = useRef(null);
  // batch
  const [rows, setRows] = useState([]); // { gstin, sid, image, text, state, msg }
  const [searching, setSearching] = useState(false);
  const rowInputs = useRef({});

  const remaining = queue.filter((g) => !handled.has(g));
  const gstin = remaining[0];
  const markDone = (g, wasSaved) => {
    setHandled((h) => new Set(h).add(g));
    if (wasSaved) { savedRef.current += 1; setSaved(savedRef.current); }
  };
  const setMode = (m) => { try { localStorage.setItem(CAPTCHA_MODE_KEY, m); } catch { /* ignore */ } setModeState(m); };

  const fetchCaptcha = async (g, sid = '') => {
    try {
      const { data } = await api.post(`${API}/lookup/portal/captcha`, { gstin: g, sid }, { timeout: 60000 });
      if (!data.ok && data.reason === 'refused') setFatal(data.message);
      return data;
    } catch (e) { return { ok: false, message: errText(e, 'Could not reach the GST portal.') }; }
  };
  const search = async (g, sid, typed) => {
    try { return (await api.post(`${API}/lookup/portal/search`, { sid, gstin: g, captcha: typed }, { timeout: 60000 })).data; }
    catch (e) { return { ok: false, reason: 'network', message: errText(e, 'Search failed') }; }
  };

  // ── one by one ──
  const loadOne = useCallback(async (g, sid = '') => {
    if (!g) return;
    setBusy(true); setMsg(''); setText('');
    const data = await fetchCaptcha(g, sid);
    if (data.ok) setCap({ sid: data.sid, image: data.image }); else { setCap(null); setMsg(data.message); }
    setBusy(false); setTimeout(() => inputRef.current?.focus(), 50);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const submitOne = async () => {
    if (!text.trim() || !cap || !gstin) return;
    setBusy(true); setMsg('');
    const data = await search(gstin, cap.sid, text);
    setBusy(false);
    if (data.ok) {
      foundRef.current[gstin] = data.party;
      toast.success(`${data.party?.lgl_nm || gstin}: ${data.saved ? `saved — ${data.invoices_updated} invoice(s) updated` : data.message}`);
      markDone(gstin, data.saved); setCap(null); return;
    }
    if (data.reason === 'captcha' && data.image) { setCap({ sid: data.sid, image: data.image }); setText(''); }
    if (data.reason === 'not_found') { toast.warning(`${gstin}: ${data.message}`); markDone(gstin, false); setCap(null); return; }
    if (data.reason === 'refused') setFatal(data.message);
    setMsg(data.message); setTimeout(() => inputRef.current?.focus(), 50);
  };

  // ── batch ──
  const loadBatch = useCallback(async (list) => {
    const batch = list.slice(0, BATCH_SIZE).map((g) => ({ gstin: g, sid: '', image: '', text: '', state: 'loading', msg: '' }));
    setRows(batch);
    if (!batch.length) return;
    await runPool(batch, PARALLEL, async (r) => {
      const data = await fetchCaptcha(r.gstin);
      setRows((cur) => cur.map((x) => (x.gstin !== r.gstin ? x : data.ok
        ? { ...x, sid: data.sid, image: data.image, state: 'ready' }
        : { ...x, state: 'error', msg: data.message })));
    });
    setTimeout(() => rowInputs.current[batch[0].gstin]?.focus(), 50);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const patchRow = (g, patch) => setRows((cur) => cur.map((x) => (x.gstin === g ? { ...x, ...patch } : x)));
  const refreshRow = async (r) => {
    patchRow(r.gstin, { state: 'loading', msg: '', text: '' });
    const data = await fetchCaptcha(r.gstin, r.sid);
    patchRow(r.gstin, data.ok ? { sid: data.sid, image: data.image, state: 'ready' } : { state: 'error', msg: data.message });
  };
  const searchAll = async () => {
    const todo = rows.filter((r) => r.text.trim() && ['ready', 'wrong'].includes(r.state));
    if (!todo.length) { toast.info('Type at least one captcha first.'); return; }
    setSearching(true);
    todo.forEach((r) => patchRow(r.gstin, { state: 'searching', msg: '' }));
    await runPool(todo, PARALLEL, async (r) => {
      const data = await search(r.gstin, r.sid, r.text);
      if (data.ok) {
        foundRef.current[r.gstin] = data.party;
        patchRow(r.gstin, { state: 'done', msg: data.saved ? `${data.party?.lgl_nm || ''} — saved${data.invoices_updated ? `, ${data.invoices_updated} invoice(s) updated` : ''}` : data.message });
        markDone(r.gstin, data.saved);
      } else if (data.reason === 'captcha' && data.image) {
        patchRow(r.gstin, { state: 'wrong', sid: data.sid, image: data.image, text: '', msg: 'Wrong captcha — type the new one' });
      } else if (data.reason === 'not_found') {
        patchRow(r.gstin, { state: 'notfound', msg: data.message }); markDone(r.gstin, false);
      } else {
        patchRow(r.gstin, { state: 'error', msg: data.message });
      }
    });
    setSearching(false);
  };
  const skipRow = (g) => { patchRow(g, { state: 'skipped', msg: 'Skipped' }); markDone(g, false); };

  // open
  useEffect(() => {
    const on = (e) => {
      const list = e.detail?.gstins || [];
      if (!list.length) return;
      doneRef.current = e.detail?.onDone; savedRef.current = 0; foundRef.current = {};
      setQueue(list); setHandled(new Set()); setSaved(0); setFatal(''); setRows([]); setCap(null);
    };
    window.addEventListener('einv-portal-search', on);
    return () => window.removeEventListener('einv-portal-search', on);
  }, []);

  // keep the current screen filled: next captcha (one by one) or next 20 (batch, once this batch is all handled)
  const batchOpen = rows.some((r) => !handled.has(r.gstin));
  useEffect(() => {
    if (!queue.length || fatal) return;
    if (!remaining.length) { close(); return; }
    if (mode === 'one') { if (!cap && !busy && !msg) loadOne(remaining[0]); }
    else if (!batchOpen && !searching) loadBatch(remaining);
  }, [queue, handled, mode, fatal]); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => {
    if (queue.length) toast.info(`GST portal search finished — ${savedRef.current} part(ies) saved.`);
    setQueue([]); setRows([]); setCap(null); setMsg(''); setFatal('');
    window.dispatchEvent(new Event('einv-sources-changed'));
    doneRef.current?.(null, foundRef.current); doneRef.current = null;
  };
  const switchMode = (m) => {
    if (m === mode) return;
    setRows([]); setCap(null); setMsg(''); setMode(m);
  };

  if (!queue.length) return null;
  const typed = rows.filter((r) => r.text.trim() && ['ready', 'wrong'].includes(r.state)).length;
  const doneCount = queue.length - remaining.length;
  const rowTone = { done: 'border-emerald-300 bg-emerald-50/60', notfound: 'border-amber-200 bg-amber-50/60', skipped: 'border-slate-200 bg-slate-50 opacity-60',
    wrong: 'border-red-300', error: 'border-red-300', searching: 'border-blue-300', loading: 'border-slate-200', ready: 'border-slate-200' };
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className={mode === 'batch' ? 'max-w-5xl max-h-[92vh] overflow-y-auto' : 'max-w-md'}>
        <DialogHeader>
          <DialogTitle>GST portal search — {doneCount} of {queue.length} done{saved ? ` · ${saved} saved` : ''}</DialogTitle>
          <DialogDescription>Cashfree and GSTINCheck could not answer these. Type the characters in each image — the app never reads the captcha itself.</DialogDescription>
        </DialogHeader>
        <div className="flex border border-slate-200 w-fit" role="tablist">
          {[['batch', `Batch — ${BATCH_SIZE} at a time`], ['one', 'One by one']].map(([m, l]) => (
            <button key={m} role="tab" aria-selected={mode === m} onClick={() => switchMode(m)} disabled={searching || busy}
              className={`h-8 px-3 text-xs font-semibold ${mode === m ? 'bg-[#0D3B66] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}>{l}</button>
          ))}
        </div>
        {fatal && <div className="px-3 py-2 text-sm border border-red-200 bg-red-50 text-red-700">{fatal}</div>}

        {mode === 'one' ? (
          <div className="space-y-3">
            <div className="text-sm">Search <b className="font-mono">{gstin}</b></div>
            <div className="h-20 flex items-center justify-center border border-slate-200 bg-white">
              {busy && !cap ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : cap ? <img src={cap.image} alt="GST portal captcha" className="h-16" /> : <span className="text-xs text-slate-400">No captcha</span>}
            </div>
            <div className="flex gap-2">
              <input ref={inputRef} className={`${inputCls} flex-1 font-mono tracking-widest`} placeholder="Type the characters" value={text} disabled={!cap || busy}
                onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') submitOne(); }} autoComplete="off" />
              <Button variant="outline" className="h-9 px-2" title="New captcha" disabled={busy || !!fatal} onClick={() => { setCap(null); setMsg(''); loadOne(gstin, cap?.sid || ''); }}><RefreshCw className="h-4 w-4" /></Button>
            </div>
            {msg && <div className="px-3 py-2 text-sm border border-amber-200 bg-amber-50 text-amber-800">{msg}</div>}
            <div className="flex flex-wrap justify-between gap-2 pt-1">
              <div className="flex gap-2">
                <Button variant="ghost" className="h-9" onClick={close}>Stop</Button>
                <Button variant="outline" className="h-9" disabled={busy} onClick={() => { setCap(null); setMsg(''); markDone(gstin, false); }}>Skip</Button>
              </div>
              <Button className="h-9 bg-[#0D3B66] text-white gap-1.5" disabled={busy || !cap || !text.trim()} onClick={submitOne}>
                {busy && cap ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}Search
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="grid md:grid-cols-2 gap-2">
              {rows.map((r, k) => {
                const open = ['ready', 'wrong'].includes(r.state);
                return (
                  <div key={r.gstin} className={`flex items-center gap-2 p-2 border ${rowTone[r.state] || 'border-slate-200'}`}>
                    <div className="w-36 flex-shrink-0">
                      <div className="font-mono text-[11px] font-semibold text-slate-700">{r.gstin}</div>
                      <div className={`text-[10px] leading-tight mt-0.5 ${r.state === 'done' ? 'text-emerald-700' : ['wrong', 'error'].includes(r.state) ? 'text-red-600' : 'text-slate-400'}`}>
                        {r.state === 'loading' ? 'Loading captcha…' : r.state === 'searching' ? 'Searching…' : r.msg || (open ? 'Type the captcha' : '')}
                      </div>
                    </div>
                    <div className="h-12 w-36 flex-shrink-0 flex items-center justify-center bg-white border border-slate-100">
                      {r.state === 'done' ? <CheckCircle2 className="h-6 w-6 text-emerald-600" />
                        : r.image && !['loading', 'notfound', 'skipped'].includes(r.state) ? <img src={r.image} alt={`Captcha for ${r.gstin}`} className="h-11" />
                          : r.state === 'loading' || r.state === 'searching' ? <Loader2 className="h-4 w-4 animate-spin text-blue-500" /> : null}
                    </div>
                    <input ref={(el) => { rowInputs.current[r.gstin] = el; }} className={`${inputCls} h-9 w-24 flex-1 min-w-0 font-mono tracking-wider`} placeholder="Captcha"
                      value={r.text} disabled={!open || searching} autoComplete="off"
                      onChange={(e) => patchRow(r.gstin, { text: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key !== 'Enter') return;
                        const nextRow = rows.slice(k + 1).find((x) => ['ready', 'wrong'].includes(x.state));
                        if (nextRow) rowInputs.current[nextRow.gstin]?.focus(); else searchAll();
                      }} />
                    <div className="flex flex-col">
                      <button className="p-1 text-slate-400 hover:text-[#1F6FB2] disabled:opacity-30" title="New captcha" disabled={searching || ['done', 'notfound', 'skipped', 'loading'].includes(r.state)} onClick={() => refreshRow(r)}><RefreshCw className="h-3.5 w-3.5" /></button>
                      <button className="p-1 text-slate-400 hover:text-red-600 disabled:opacity-30" title="Skip this GSTIN" disabled={searching || ['done', 'notfound', 'skipped'].includes(r.state)} onClick={() => skipRow(r.gstin)}><X className="h-3.5 w-3.5" /></button>
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-100">
              <div className="flex items-center gap-2">
                <Button variant="ghost" className="h-9" onClick={close} disabled={searching}>Stop</Button>
                <span className="text-xs text-slate-500">Enter moves to the next box · {remaining.length} left in total</span>
              </div>
              <Button className="h-9 bg-[#0D3B66] text-white gap-1.5" disabled={searching || !typed} onClick={searchAll}>
                {searching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}Search all ({typed} typed)
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Party Master → which sources Pull uses, in order, and their keys (admin). */
function LookupSourcesCard() {
  const [st, setSt] = useState(null);
  const [setup, setSetup] = useState({});
  const [f, setF] = useState({ cashfree_client_id: '', cashfree_client_secret: '', cashfree_public_key: '', cashfree_env: 'production', gstincheck_key: '' });
  const [busy, setBusy] = useState('');
  const [testG, setTestG] = useState('');
  const [test, setTest] = useState(null);
  const load = useCallback(async () => {
    try { const { data } = await api.get(`${API}/lookup-settings`); setSt(data); setF((x) => ({ ...x, cashfree_env: data.cashfree.env })); } catch { setSt(null); }
  }, []);
  useEffect(() => {
    load();
    window.addEventListener('einv-sources-changed', load);
    return () => window.removeEventListener('einv-sources-changed', load);
  }, [load]);
  if (!st) return null;
  const save = async (extra = {}) => {
    setBusy('save');
    try {
      const { data } = await api.put(`${API}/lookup-settings`, { ...f, ...extra });
      setSt(data); setF({ cashfree_client_id: '', cashfree_client_secret: '', cashfree_public_key: '', cashfree_env: data.cashfree.env, gstincheck_key: '' });
      setSetup({}); window.dispatchEvent(new Event('einv-sources-changed'));
      toast.success('Lookup sources saved — use Test all sources to confirm they work');
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(''); }
  };
  const runTest = async () => {
    setBusy('test'); setTest(null);
    try { setTest((await api.post(`${API}/lookup-settings/test`, { gstin: testG }, { timeout: 120000 })).data); window.dispatchEvent(new Event('einv-sources-changed')); }
    catch (e) { toast.error(errText(e, 'Test failed')); } finally { setBusy(''); }
  };
  const health = (k) => {
    const v = st.sources?.[k] || {};
    if (!v.configured) return chip(false, 'Not set up');
    if (v.last_ok === false) return <span title={v.last_message} className="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 border bg-red-50 text-red-700 border-red-200">Failed — not used</span>;
    if (v.last_ok === true) return chip(true, 'Working');
    return <span className="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 border bg-amber-50 text-amber-700 border-amber-200">Not tested yet</span>;
  };
  const lastMsg = (k) => { const v = st.sources?.[k] || {}; return v.last_ok === false && v.last_message ? <p className="text-[11px] text-red-600">Last error: {v.last_message}</p> : null; };
  const open = (k) => st.sources?.[k]?.configured || setup[k];
  const setupBtn = (k, label) => st.can_edit
    ? <Button variant="outline" className="h-8 gap-1.5 w-full" onClick={() => setSetup({ ...setup, [k]: true })}><Plus className="h-3.5 w-3.5" />Set up {label}</Button>
    : <p className="text-[11px] text-slate-400">Not set up — an admin can add it.</p>;
  const chip = (ok, label = ok ? 'Set up' : 'Not set') => <span className={`text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 border ${ok ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-slate-50 text-slate-500 border-slate-200'}`}>{label}</span>;
  const inp = (k, ph, type = 'text') => <input type={type} className={`${inputCls} w-full`} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} autoComplete="off" disabled={!st.can_edit} />;
  return (
    <Card title="Where Pull looks (tried in this order — failed or unset sources are skipped)" icon={PullIcon}
      actions={st.can_edit && (st.cashfree.configured || st.gstincheck.configured || Object.values(setup).some(Boolean)) ? <Button className="h-9 bg-[#0D3B66] text-white gap-1.5" disabled={busy === 'save'} onClick={() => save()}>{busy === 'save' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}Save</Button> : <span className="text-xs text-slate-500">Only an admin can change these.</span>}>
      <div className="grid lg:grid-cols-3 gap-3">
        <div className="border border-slate-200 dark:border-slate-700 p-3 space-y-2">
          <div className="flex items-center justify-between"><b className="text-sm">1 · Cashfree</b>{health('cashfree')}</div>
          <p className="text-[11px] text-slate-500">Paid per GSTIN, instant, works for bulk. Cashfree only accepts whitelisted IPs: add the backend's outbound IPs (Render dashboard → the backend service → Connect → Outbound) in Cashfree Secure ID, and optionally the 2FA public key.</p>
          {lastMsg('cashfree')}
          {!open('cashfree') ? setupBtn('cashfree', 'Cashfree') : <>
          {inp('cashfree_client_id', st.cashfree.client_id ? `Client ID ${st.cashfree.client_id}` : 'Client ID')}
          {inp('cashfree_client_secret', st.cashfree.has_secret ? 'Client secret saved — type to replace' : 'Client secret', 'password')}
          <textarea className={`${inputCls} w-full h-16 py-1.5 font-mono text-[11px]`} placeholder={st.cashfree.has_public_key ? 'Public key saved — paste to replace' : '2FA public key (optional) — -----BEGIN PUBLIC KEY-----'} value={f.cashfree_public_key} onChange={(e) => setF({ ...f, cashfree_public_key: e.target.value })} disabled={!st.can_edit} />
          <select className={`${inputCls} w-full`} value={f.cashfree_env} onChange={(e) => setF({ ...f, cashfree_env: e.target.value })} disabled={!st.can_edit}>
            <option value="production">Production</option><option value="sandbox">Sandbox (test data only)</option>
          </select>
          {st.can_edit && st.cashfree.configured && <button className="text-[11px] text-red-600 hover:underline" onClick={() => save({ clear: ['cashfree_client_id', 'cashfree_client_secret', 'cashfree_public_key'] })}>Remove Cashfree</button>}
          </>}
        </div>
        <div className="border border-slate-200 dark:border-slate-700 p-3 space-y-2">
          <div className="flex items-center justify-between"><b className="text-sm">2 · GSTINCheck</b>{health('gstincheck')}</div>
          <p className="text-[11px] text-slate-500">Used when Cashfree is not set up, refuses, runs out of balance or doesn't find the GSTIN. Key from gstincheck.co.in (small free tier, then paid).</p>
          {lastMsg('gstincheck')}
          {!open('gstincheck') ? setupBtn('gstincheck', 'GSTINCheck') : <>
          {inp('gstincheck_key', st.gstincheck.key ? `Key ${st.gstincheck.key} — type to replace` : 'GSTINCheck API key', 'password')}
          {st.can_edit && st.gstincheck.configured && <button className="text-[11px] text-red-600 hover:underline" onClick={() => save({ clear: ['gstincheck_key'] })}>Remove key</button>}
          </>}
        </div>
        <div className="border border-slate-200 dark:border-slate-700 p-3 space-y-2">
          <div className="flex items-center justify-between"><b className="text-sm">3 · GST portal</b>{health('gst_portal')}</div>
          <p className="text-[11px] text-slate-500">Free. For GSTINs the first two can't answer, the GST portal's Search Taxpayer captcha opens here and you type it — one per GSTIN.</p>
          {lastMsg('gst_portal')}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <input className={`${inputCls} w-56 font-mono`} placeholder="GSTIN to test with" value={testG} onChange={(e) => setTestG(e.target.value.toUpperCase())} />
        <Button variant="outline" className="h-9 gap-1.5" disabled={busy === 'test' || testG.length !== 15} onClick={runTest}>{busy === 'test' ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}Test all sources</Button>
        {test && ['cashfree', 'gstincheck', 'gst_portal'].map((k) => (
          <span key={k} className={`text-xs px-2 py-1 border ${test[k].ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>
            <b>{{ cashfree: 'Cashfree', gstincheck: 'GSTINCheck', gst_portal: 'GST portal' }[k]}:</b> {test[k].ok ? (test[k].name || test[k].message) : test[k].message}
          </span>
        ))}
      </div>
    </Card>
  );
}

const GOODS_UNITS = [['NOS', 'NOS — numbers'], ['PCS', 'PCS — pieces'], ['BOX', 'BOX — boxes'], ['BTL', 'BTL — bottles'],
  ['PAC', 'PAC — packs'], ['TBS', 'TBS — tablets'], ['UNT', 'UNT — units'], ['KGS', 'KGS — kilograms'], ['LTR', 'LTR — litres'], ['OTH', 'OTH — others']];
const fmt = (n) => (n === null || n === undefined || n === '' ? '—' : `₹${Number(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`);
const errText = (e, f) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : f);

async function blobError(e) {
  const d = e?.response?.data;
  if (d instanceof Blob) { try { return JSON.parse(await d.text())?.detail; } catch { return null; } }
  return errText(e, null);
}

function Badge({ status }) {
  const s = STATUS[status] || { label: status || '—', cls: 'bg-slate-100 text-slate-600 border-slate-200' };
  return <span className={`inline-flex items-center px-2 py-0.5 text-[11px] font-semibold border ${s.cls}`}>{s.label}</span>;
}

function Card({ title, icon: Icon, actions, children, className = '' }) {
  const isDark = useDark();
  return (
    <section className={`border shadow-sm ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'} ${className}`}>
      {(title || actions) && (
        <div className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b ${isDark ? 'border-slate-700' : 'border-slate-100'}`}>
          <div className="flex items-center gap-2 min-w-0">
            {Icon && <Icon className="h-4 w-4 text-[#1F6FB2] flex-shrink-0" />}
            <h3 className={`text-sm font-bold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{title}</h3>
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

// Every chip and small action button in a toolbar row is exactly this size, whatever global styles say.
const CHIP = { height: 36, minHeight: 36, minWidth: 96, lineHeight: '34px', paddingTop: 0, paddingBottom: 0 };
const inputCls = 'h-9 px-3 text-sm border border-slate-200 bg-white dark:bg-slate-900 dark:border-slate-600 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-300';

/* ── supplier picker (own companies + clients with GSTIN) ─────────────── */
function useSellers() {
  const [sellers, setSellers] = useState([]);
  const load = useCallback(async () => {
    try { setSellers((await api.get(`${API}/sellers`)).data.sellers || []); } catch { setSellers([]); }
  }, []);
  useEffect(() => { load(); }, [load]);
  return [sellers, load];
}

function SellerSelect({ sellers, value, onChange, allowAll = false, className = 'min-w-[260px]' }) {
  // Same searchable "Link to client" picker as GSTR-9 / GSTR-9C and GSTR-2B.
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const ref = useRef(null);
  useEffect(() => {
    const away = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', away);
    return () => document.removeEventListener('mousedown', away);
  }, []);
  const keyOf = (s) => `${s.kind}:${s.ref_id}:${s.gstin}`;
  const selected = sellers.find((s) => keyOf(s) === value);
  const needle = q.trim().toLowerCase();
  const match = (s) => !needle || (s.name || '').toLowerCase().includes(needle) || (s.gstin || '').toLowerCase().includes(needle);
  const groups = [['Your companies', sellers.filter((s) => s.kind === 'company' && match(s))], ['Clients', sellers.filter((s) => s.kind === 'client' && match(s))]];
  const pick = (v) => { onChange(v); setOpen(false); setQ(''); };
  return (
    <div ref={ref} className={`relative ${className}`}>
      <button type="button" onClick={() => setOpen((v) => !v)} aria-haspopup="listbox" aria-expanded={open}
        className="w-full h-9 flex items-center gap-2 px-3 text-sm border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 text-left hover:border-indigo-400 focus:outline-none focus:ring-1 focus:ring-blue-300">
        <User className="h-3.5 w-3.5 text-slate-400 flex-shrink-0" />
        <span className={`flex-1 min-w-0 truncate ${selected ? 'text-slate-700 dark:text-slate-100' : 'text-slate-400'}`}>
          {selected ? `${selected.name} — ${selected.gstin}` : (allowAll ? 'All suppliers' : 'Link to client')}
        </span>
        {selected && allowAll && (
          <span role="button" tabIndex={0} aria-label="Clear" onClick={(e) => { e.stopPropagation(); pick(''); }}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); pick(''); } }} className="p-0.5 hover:bg-slate-100 dark:hover:bg-slate-700">
            <X className="h-3.5 w-3.5 text-slate-400" />
          </span>
        )}
        <ChevronDown className={`h-3.5 w-3.5 text-slate-400 flex-shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="absolute z-50 mt-1 w-full min-w-[260px] bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 shadow-xl">
          <div className="p-2 border-b border-slate-100 dark:border-slate-700">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
              <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or GSTIN…"
                className="w-full pl-8 pr-3 py-1.5 text-xs border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 focus:outline-none focus:ring-1 focus:ring-indigo-400" />
            </div>
          </div>
          <div className="max-h-64 overflow-y-auto" role="listbox">
            {allowAll && (
              <button type="button" onClick={() => pick('')} className={`w-full text-left px-3 py-2 text-xs hover:bg-indigo-50 dark:hover:bg-indigo-900/20 ${!value ? 'bg-indigo-50 dark:bg-indigo-900/20' : ''}`}>All suppliers</button>
            )}
            {groups.every(([, list]) => list.length === 0) ? (
              <p className="py-6 text-center text-xs text-slate-400">No suppliers found</p>
            ) : groups.map(([label, list]) => list.length > 0 && (
              <div key={label}>
                <p className="px-3 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</p>
                {list.map((s) => (
                  <button key={keyOf(s)} type="button" role="option" aria-selected={keyOf(s) === value} onClick={() => pick(keyOf(s))}
                    className={`w-full text-left px-3 py-2 text-xs hover:bg-indigo-50 dark:hover:bg-indigo-900/20 flex items-center gap-2 ${keyOf(s) === value ? 'bg-indigo-50 dark:bg-indigo-900/20' : ''}`}>
                    <span className="w-6 h-6 bg-indigo-100 dark:bg-indigo-900/40 flex items-center justify-center flex-shrink-0 text-[10px] font-bold text-indigo-600 dark:text-indigo-400">{(s.name || '?')[0]}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium text-slate-700 dark:text-slate-200">{s.name}</span>
                      <span className="block truncate font-mono text-[10px] text-slate-400">{s.gstin}</span>
                    </span>
                    {keyOf(s) === value && <Check className="h-3.5 w-3.5 text-indigo-500 flex-shrink-0" />}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
const sellerParts = (v) => { const [kind, id, gstin] = (v || '').split(':'); return { kind, id, gstin: gstin || '' }; };

function BandSelect({ sellers, seller, onSaved, block = false }) {
  const { gstin } = sellerParts(seller);
  const current = sellers.find((s) => s.gstin === gstin)?.aato_band || '';
  if (!gstin) return null;
  return (
    <label className={`flex items-center gap-2 text-xs font-semibold text-slate-500 ${block ? 'w-full min-w-0' : ''}`}>
      <span className="whitespace-nowrap">Turnover (AATO)</span>
      <select className={`${inputCls} ${block ? 'flex-1 min-w-0' : 'h-8'} text-xs`} value={current}
        onChange={async (e) => {
          try { await api.put(`${API}/settings/band`, { seller_gstin: gstin, aato_band: e.target.value }); toast.success('Turnover band saved — invoices re-checked'); onSaved?.(); }
          catch (err) { toast.error(errText(err, 'Could not save')); }
        }}>
        <option value="">Not set</option>
        {BANDS.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
      </select>
    </label>
  );
}

/* ═══════════════════════ main module ═══════════════════════ */
export default function GSTEInvoice({ view = 'invoices', onViewChange }) {
  const [sellers, reloadSellers] = useSellers();
  const [seller, setSeller] = useState('');
  useEffect(() => {
    if (!seller && sellers.length) {
      const s = sellers[0];
      setSeller(`${s.kind}:${s.ref_id}:${s.gstin}`);
    }
  }, [sellers, seller]);
  const props = { sellers, seller, setSeller, reloadSellers, go: onViewChange };
  return (
    <div className="space-y-4">
      {view === 'invoices' && <InvoicesView {...props} />}
      {view === 'create' && <CreateView {...props} />}
      {view === 'results' && <ResultsView {...props} />}
      {view === 'tracker' && <TrackerView {...props} />}
      {view === 'history' && <HistoryView {...props} />}
      {view === 'gstr1' && <Gstr1View {...props} />}
      {view === 'verify' && <VerifyView />}
      {view === 'parties' && <PartiesView {...props} />}
      {view === 'guide' && <GuideView go={onViewChange} />}
      {view === 'monitor' && <MonitorView />}
    </div>
  );
}

/* ── Invoices ──────────────────────────────────────────────── */
function InvoicesView({ sellers, seller, setSeller, reloadSellers, go }) {
  const isDark = useDark();
  const { gstin } = sellerParts(seller);
  const [docs, setDocs] = useState([]);
  const [counts, setCounts] = useState({});
  const [status, setStatus] = useState('');
  const [period, setPeriod] = useState('');
  const [q, setQ] = useState('');
  const [loading, setLoading] = useState(false);
  const [sel, setSel] = useState(new Set());
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [docType, setDocType] = useState('');
  const [allDocs, setAllDocs] = useState([]);

  const rechecked = useRef(new Set());
  const load = useCallback(async () => {
    setLoading(true);
    try {
      let { data } = await api.get(`${API}/docs`, { params: { seller_gstin: gstin, status, period, q } });
      // supplier details live in Clients / Companies: refresh open invoices once when they still show old supplier errors
      const key = gstin || '*';
      if (!rechecked.current.has(key) && (data.docs || []).some((d) => (d.errors || []).some((e) => e.startsWith('Supplier')))) {
        rechecked.current.add(key);
        try { await api.post(`${API}/recheck`, { seller_gstin: gstin }, { timeout: 300000 }); ({ data } = await api.get(`${API}/docs`, { params: { seller_gstin: gstin, status, period, q } })); } catch { /* keep the list */ }
      }
      setAllDocs(data.docs || []); setCounts(data.counts || {});
    } catch (e) { toast.error(errText(e, 'Could not load e-invoices')); }
    finally { setLoading(false); }
  }, [gstin, status, period, q]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => setSel(new Set()), [gstin, status, period, problem, docType]);
  const byType = useMemo(() => allDocs.filter((d) => !docType || d.doc_type === docType), [allDocs, docType]);
  const probCounts = useMemo(() => problemCounts(byType), [byType]);
  useEffect(() => { setDocs(byType.filter((d) => matchesProblem(d, problem))); }, [byType, problem]);
  const typeCounts = useMemo(() => allDocs.reduce((a, d) => ({ ...a, [d.doc_type]: (a[d.doc_type] || 0) + 1 }), {}), [allDocs]);

  const shownIds = () => (sel.size ? [...sel] : docs.map((d) => d.id));
  const downloadExcel = async () => {
    const ids = shownIds();
    if (!ids.length) { toast.info('Nothing to download.'); return; }
    setBusy(true);
    try {
      const res = await api.post(`${API}/export-excel`, { doc_ids: ids }, { responseType: 'blob', timeout: 300000 });
      const m = (res.headers?.['content-disposition'] || '').match(/filename="?([^"]+)"?/);
      saveAs(res.data, m ? m[1] : 'einvoices.xlsx');
      toast.success(`${ids.length} document(s) in the Excel file — one row per item, with any problems in the last column.`);
    } catch (e) { toast.error((await blobError(e)) || 'Excel download failed'); }
    finally { setBusy(false); }
  };
  const bulkDelete = async () => {
    const picked = docs.filter((d) => sel.has(d.id));
    const withIrn = picked.filter((d) => ['registered', 'cancelled'].includes(d.status)).length;
    if (!picked.length) return;
    if (!window.confirm(`Delete ${picked.length - withIrn} selected e-invoice(s)?${withIrn ? ` ${withIrn} with an IRN will be kept.` : ''} (Only removes them from this list.)`)) return;
    setBusy(true);
    try {
      const { data } = await api.post(`${API}/docs/bulk-delete`, { doc_ids: picked.map((d) => d.id) });
      toast.success(`${data.deleted} deleted${data.kept ? `, ${data.kept} with an IRN kept` : ''}.`);
      setSel(new Set()); load();
    } catch (e) { toast.error(errText(e, 'Delete failed')); }
    finally { setBusy(false); }
  };
  const resetAll = async () => {
    if (!gstin) { toast.info('Choose the supplier to reset first.'); return; }
    const removable = allDocs.filter((d) => !['registered', 'cancelled'].includes(d.status)).length;
    const name = sellers.find((x) => x.gstin === gstin)?.name || gstin;
    if (!removable) { toast.info('Nothing to reset — only invoices with an IRN are listed.'); return; }
    const scope = period ? ` for ${period}` : ' for all months';
    const typed = window.prompt(`Reset ${name}${scope}?\n\n${removable} e-invoice(s) without an IRN will be removed so you can upload a full new Excel. Invoices with an IRN are kept.\n\nType RESET to confirm.`);
    if ((typed || '').trim().toUpperCase() !== 'RESET') return;
    setBusy(true);
    try {
      const { data } = await api.post(`${API}/docs/reset`, { seller_gstin: gstin, period, expected_count: removable });
      toast.success(`${data.deleted} removed${data.kept_with_irn ? `, ${data.kept_with_irn} with an IRN kept` : ''}. Upload the new Excel from Create.`);
      setSel(new Set()); load();
    } catch (e) { toast.error(errText(e, 'Reset failed')); }
    finally { setBusy(false); }
  };

  const readyIds = docs.filter((d) => ['ready', 'exported', 'failed'].includes(d.status) && !(d.errors || []).length).map((d) => d.id);
  const exportJson = async () => {
    const ids = sel.size ? [...sel] : readyIds;
    if (!ids.length) { toast.info('No ready invoices to export.'); return; }
    setBusy(true);
    try {
      const res = await api.post(`${API}/export`, { doc_ids: ids }, { responseType: 'blob' });
      const cd = res.headers?.['content-disposition'] || '';
      const m = cd.match(/filename="?([^"]+)"?/);
      saveAs(res.data, m ? m[1] : 'einvoice.json');
      const n = res.headers?.['x-exported-count'];
      const skipped = Number(res.headers?.['x-skipped-count'] || 0);
      toast.success(`${n} invoice(s) in one JSON file. Upload it on the e-invoice portal → E-Invoice → Bulk Upload.`,
        { description: skipped ? `${skipped} not ready and left out.` : undefined, duration: 10000 });
      load();
    } catch (e) { toast.error((await blobError(e)) || 'Export failed', { duration: 12000 }); }
    finally { setBusy(false); }
  };

  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <>
      <GuideBanner go={go} />
      <Card>
        {/* Row 1: what to look at — all 40px controls on one even grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1.2fr)_170px_minmax(0,1fr)] gap-2 items-center">
          <SellerSelect sellers={sellers} value={seller} onChange={setSeller} allowAll className="w-full min-w-0" />
          {gstin ? <BandSelect sellers={sellers} seller={seller} block onSaved={() => { reloadSellers(); load(); }} /> : <span className="hidden xl:block" />}
          <input type="month" className={`${inputCls} w-full`} value={period} onChange={(e) => setPeriod(e.target.value)} title="Invoice month" />
          <div className="relative w-full min-w-0">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
            <input className={`${inputCls} w-full pl-9`} placeholder="Search invoice no., buyer, GSTIN, IRN…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        {/* Row 2: filters on the left, actions on the right — every chip and button the same 36px height */}
        {/* Row 2: status chips on an even 7-column grid — every chip the same width */}
        <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2 mt-3">
          {[['', `All (${total})`], ...Object.keys(STATUS).filter((k) => k !== 'not_created').map((k) => [k, `${STATUS[k].label} (${counts[k] || 0})`])].map(([k, label]) => (
            <button key={k || 'all'} onClick={() => setStatus(k)} style={CHIP}
              className={`w-full px-2 text-xs font-semibold border whitespace-nowrap truncate ${status === k ? 'bg-[#0D3B66] text-white border-[#0D3B66]' : isDark ? 'bg-slate-800 border-slate-600 text-slate-300' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>
              {label}
            </button>
          ))}
        </div>
        {/* Row 3: document-type chips on the left, actions on the right — same grid, so columns line up with row 2 */}
        <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2 mt-2">
          {[['', `All types (${allDocs.length})`], ...DOC_TYPES.filter((t) => typeCounts[t.id]).map((t) => [t.id, `${t.label} (${typeCounts[t.id]})`])].map(([k, label]) => (
            <button key={`t-${k || 'all'}`} onClick={() => setDocType(k)} style={CHIP}
              className={`w-full px-2 text-xs font-semibold border whitespace-nowrap truncate ${docType === k ? 'bg-[#1F6FB2] text-white border-[#1F6FB2]' : isDark ? 'bg-slate-800 border-slate-600 text-slate-300' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>
              {label}
            </button>
          ))}
          <Button variant="outline" onClick={load} style={CHIP} className="w-full gap-1.5 px-2 text-xs font-semibold xl:col-start-5"><RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />Refresh</Button>
          <Button variant="outline" style={CHIP} className="w-full gap-1.5 px-2 text-xs font-semibold" title="Re-read supplier details from Clients / Companies and buyer details from the party master, then re-check every open invoice"
            onClick={async () => {
              try { const { data } = await api.post(`${API}/recheck`, { seller_gstin: gstin }, { timeout: 300000 }); toast.success(`${data.rechecked} invoice(s) re-checked with the latest client and party details`); load(); }
              catch (e) { toast.error(errText(e, 'Re-check failed')); }
            }}><ShieldCheck className="h-4 w-4" />Re-check</Button>
          <Button variant="outline" style={CHIP} className="w-full gap-1.5 px-2 text-xs font-semibold text-red-600 border-red-200 hover:bg-red-50" disabled={busy || !gstin}
            title={gstin ? 'Remove every invoice without an IRN for this supplier (and month, if chosen) — then upload a full new Excel' : 'Choose a supplier first'}
            onClick={resetAll}><RotateCcw className="h-4 w-4" />Reset</Button>
        </div>
      </Card>

      <Card title={`E-invoices${sel.size ? ` · ${sel.size} selected` : ''}`} icon={ListChecks}
        actions={<>
          {(() => {
            const missing = [...new Set(docs.filter((d) => sel.has(d.id) && needsPull(d)).map((d) => d.buyer.gstin))];
            return sel.size > 0 && missing.length > 0 && (
              <Button variant="outline" className="h-9 gap-1.5 text-[#1F6FB2]" title="Pull details for the selected invoices' buyers that are still missing them"
                onClick={() => pullParties(missing, () => load())}>
                <PullIcon />Pull missing buyers ({missing.length})
              </Button>
            );
          })()}
          {sel.size > 0 && (
            <Button variant="outline" style={CHIP} className="gap-1.5 px-3 text-red-600 border-red-200 hover:bg-red-50" disabled={busy} onClick={bulkDelete}>
              <Trash2 className="h-4 w-4" />Delete selected ({sel.size})
            </Button>
          )}
          <Button variant="outline" className="h-9 gap-1.5" onClick={() => go?.('create')}><FileUp className="h-4 w-4" />Create</Button>
          <Button variant="outline" className="h-9 gap-1.5" onClick={() => go?.('results')}><Upload className="h-4 w-4" />Import portal results</Button>
          <Button className="h-9 gap-1.5 bg-[#0D3B66] hover:bg-[#1F6FB2] text-white" disabled={busy} onClick={exportJson}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
            Download JSON for portal{sel.size ? '' : ` (${readyIds.length} ready)`}
          </Button>
          <Button variant="outline" className="h-9 gap-1.5 text-emerald-700 border-emerald-200 hover:bg-emerald-50" disabled={busy} onClick={downloadExcel}
            title="Download the selected invoices (or all listed) as Excel — one row per item with buyer, tax and any problems. Doesn't change their status.">
            <FileSpreadsheet className="h-4 w-4" />Excel{sel.size ? ` (${sel.size})` : ` (${docs.length})`}
          </Button>
        </>}>
        {loading && !docs.length ? (
          <div className="py-16 flex justify-center"><Loader2 className="h-6 w-6 animate-spin text-blue-500" /></div>
        ) : !docs.length && allDocs.length ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No documents match this filter.{' '}
            <button className="text-[#1F6FB2] font-semibold hover:underline" onClick={() => { setProblem(''); setDocType(''); }}>Show all</button>
          </div>
        ) : !docs.length ? (
          <div className="py-14 text-center">
            <FileSpreadsheet className="h-10 w-10 mx-auto text-slate-300" />
            <p className="mt-3 font-semibold text-slate-700 dark:text-slate-200">No e-invoices yet</p>
            <p className="text-sm text-slate-500 mt-1">Create them from an Excel sales register or from Finix sales invoices.</p>
            <div className="mt-4 flex justify-center gap-2">
              <Button className="bg-[#0D3B66] text-white gap-1.5" onClick={() => go?.('create')}><FileUp className="h-4 w-4" />Create e-invoices</Button>
              <Button variant="outline" className="gap-1.5" onClick={() => go?.('guide')}><BookOpen className="h-4 w-4" />How it works</Button>
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto -mx-4">
            <table className="w-full text-sm" style={{ minWidth: 900 }}>
              <thead>
                <tr className={`text-[10px] uppercase tracking-wider font-bold ${isDark ? 'text-slate-400 bg-slate-700/40' : 'text-slate-500 bg-slate-50'}`}>
                  <th className="px-4 py-2.5 w-8"><input type="checkbox" checked={docs.length > 0 && sel.size === docs.length}
                    onChange={() => setSel(sel.size === docs.length ? new Set() : new Set(docs.map((d) => d.id)))} /></th>
                  <th className="px-3 py-2.5 text-left">Document</th><th className="px-3 py-2.5 text-left">Date</th>
                  <th className="px-3 py-2.5 text-left">Buyer</th><th className="px-3 py-2.5 text-right">Value</th>
                  <th className="px-3 py-2.5 text-left">Status</th>
                  <th className="px-3 py-2.5 text-left min-w-[250px]">
                    <div className="flex items-center gap-1.5 whitespace-nowrap">
                      IRN / problems
                      <span className="relative inline-flex items-center" title="Filter by problem">
                        <Filter className={`h-3.5 w-3.5 ${problem ? 'text-[#1F6FB2]' : ''}`} />
                        <select aria-label="Filter by problem" value={problem} onChange={(e) => setProblem(e.target.value)}
                          style={{ height: 26, minHeight: 26, paddingTop: 0, paddingBottom: 0, maxWidth: 190 }}
                          className={`ml-1 px-1 text-[11px] normal-case tracking-normal font-semibold border ${problem ? 'border-[#1F6FB2] text-[#1F6FB2]' : 'border-slate-300 text-slate-600'} bg-white dark:bg-slate-800`}>
                          <option value="">All</option>
                          <option value="any">Any problem ({probCounts.any || 0})</option>
                          <option value="none">No problem ({probCounts.none || 0})</option>
                          {PROBLEM_KINDS.filter((k) => probCounts[k.id]).map((k) => <option key={k.id} value={k.id}>{k.label} ({probCounts[k.id]})</option>)}
                        </select>
                      </span>
                    </div>
                  </th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} className={`border-t ${isDark ? 'border-slate-700' : 'border-slate-100'} hover:bg-slate-50/60 dark:hover:bg-slate-700/30`}>
                    <td className="px-4 py-2.5"><input type="checkbox" checked={sel.has(d.id)}
                      onChange={() => { const n = new Set(sel); n.has(d.id) ? n.delete(d.id) : n.add(d.id); setSel(n); }} /></td>
                    <td className="px-3 py-2.5">
                      <button className="font-semibold text-[#0D3B66] dark:text-blue-300 hover:underline" onClick={() => setOpen(d.id)}>{d.doc_no}</button>
                      <div className="text-[11px] text-slate-400">
                        {d.doc_type !== 'INV' ? <span className="mr-1 px-1 border border-purple-200 bg-purple-50 text-purple-700 font-semibold">{d.doc_type === 'CRN' ? 'Credit note' : 'Debit note'}</span> : 'INV · '}
                        {d.sup_typ} · {d.seller?.lgl_nm}
                      </div>
                      {d.changed_after_export && ['ready', 'invalid'].includes(d.status) && (
                        <div className="text-[10px] text-amber-700 font-semibold">Changed after JSON download — download again</div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">{d.doc_date}</td>
                    <td className="px-3 py-2.5"><div className="font-medium">{d.buyer?.lgl_nm || '—'}</div><div className="text-[11px] text-slate-400 font-mono">{d.buyer?.gstin}</div></td>
                    <td className="px-3 py-2.5 text-right font-semibold whitespace-nowrap">{fmt(d.totals?.tot_inv_val)}</td>
                    <td className="px-3 py-2.5"><Badge status={d.status} /></td>
                    <td className="px-3 py-2.5 max-w-[280px]">
                      {d.irn ? (
                        <div className="text-[11px] font-mono text-slate-500 truncate" title={d.irn}>{d.irn.slice(0, 20)}… · Ack {d.ack_no}</div>
                      ) : d.portal_error ? (
                        <div className="text-[11px] text-red-600">{d.portal_error}</div>
                      ) : problem && !['any', 'none'].includes(problem) && d.problem_texts?.[problem] ? (
                        <div className={`text-[11px] ${(d.errors || []).includes(d.problem_texts[problem]) ? 'text-red-600' : 'text-amber-600'}`}>
                          {d.problem_texts[problem]}{(d.errors || []).length + (d.warnings || []).length > 1 ? ` (+${(d.errors || []).length + (d.warnings || []).length - 1})` : ''}
                        </div>
                      ) : (d.errors || []).length ? (
                        <div className="text-[11px] text-red-600">{d.errors[0]}{d.errors.length > 1 ? ` (+${d.errors.length - 1})` : ''}</div>
                      ) : (d.warnings || []).length ? (
                        <div className="text-[11px] text-amber-600">{d.warnings[0]}</div>
                      ) : <span className="text-[11px] text-slate-400">—</span>}
                      {d.status === 'registered' && d.cancel_hours_left !== null && d.cancel_hours_left !== undefined && d.cancel_hours_left > 0 && (
                        <div className="text-[10px] text-slate-400">Can be cancelled for {d.cancel_hours_left} h more</div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap">
                      <Button size="sm" variant="ghost" className="h-8 px-2" title="Open" onClick={() => setOpen(d.id)}><Pencil className="h-4 w-4" /></Button>
                      {needsPull(d) && (
                        <Button size="sm" variant="ghost" className="h-8 px-2 text-[#1F6FB2]" title="Buyer details missing — pull them (saved to the party master for every invoice of this buyer)"
                          onClick={() => pullParties([d.buyer.gstin], () => load())}><PullIcon /></Button>
                      )}
                      {!['registered', 'cancelled'].includes(d.status) && (
                        <Button size="sm" variant="ghost" className="h-8 px-2 text-red-600" title="Delete"
                          onClick={async () => {
                            if (!window.confirm(`Delete e-invoice ${d.doc_no}? (Only removes it from this list.)`)) return;
                            try { await api.delete(`${API}/docs/${d.id}`); load(); } catch (e) { toast.error(errText(e, 'Delete failed')); }
                          }}><Trash2 className="h-4 w-4" /></Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {open && <DocDialog id={open} onClose={() => setOpen(null)} onChanged={load} />}
    </>
  );
}

/* ── one document: edit, fix, QR, cancel ─────────────────────── */
function DocDialog({ id, onClose, onChanged }) {
  const [d, setD] = useState(null);
  const [saving, setSaving] = useState(false);
  const [qr, setQr] = useState('');
  useEffect(() => {
    (async () => {
      try { setD((await api.get(`${API}/docs/${id}`)).data); } catch (e) { toast.error(errText(e, 'Could not open')); onClose(); }
    })();
  }, [id, onClose]);
  useEffect(() => {
    if (!d?.signed_qr || d.signed_qr.split('.').length !== 3) { setQr(''); return; }
    import('qrcode').then((m) => (m.default || m).toDataURL(d.signed_qr, { margin: 1, width: 220, errorCorrectionLevel: 'L' }))
      .then(setQr).catch(() => setQr(''));
  }, [d?.signed_qr]);
  if (!d) return null;
  const locked = ['registered', 'cancelled'].includes(d.status);
  const setBuyer = (k, v) => setD({ ...d, buyer: { ...d.buyer, [k]: v } });
  const setItem = (i, k, v) => setD({ ...d, items: d.items.map((it, j) => (j === i ? { ...it, [k]: v } : it)) });
  const save = async () => {
    setSaving(true);
    try {
      const body = { doc_no: d.doc_no, doc_date: d.doc_date, sup_typ: d.sup_typ, buyer: d.buyer, items: d.items, inv_total: d.inv_total ?? null };
      const res = await api.put(`${API}/docs/${id}`, body);
      setD({ ...(await api.get(`${API}/docs/${id}`)).data });
      toast[res.data.status === 'ready' ? 'success' : 'warning'](res.data.status === 'ready' ? 'Saved — ready for the portal' : 'Saved — still has problems',
        { description: res.data.other_invoices_updated ? `Buyer details saved to the party master — ${res.data.other_invoices_updated} other invoice(s) for this buyer updated too.` : undefined });
      onChanged?.();
    } catch (e) { toast.error(errText(e, 'Save failed')); } finally { setSaving(false); }
  };
  const fetchParty = async () => {
    try {
      const { data } = await api.post(`${API}/docs/${id}/fetch-party`);
      setD({ ...(await api.get(`${API}/docs/${id}`)).data });
      toast.info(data.notes.join(' ')); onChanged?.();
    } catch (e) { toast.error(errText(e, 'Lookup failed')); }
  };
  const cancel = async () => {
    const reason = window.prompt('You must first cancel the IRN on the e-invoice portal (within 24 hours).\nReason: 1 Duplicate · 2 Data entry mistake · 3 Order cancelled · 4 Others', '2');
    if (!reason) return;
    try {
      const { data } = await api.post(`${API}/docs/${id}/cancel`, { reason });
      if (data.warning) toast.warning(data.warning, { duration: 9000 }); else toast.success('Marked cancelled');
      setD({ ...(await api.get(`${API}/docs/${id}`)).data }); onChanged?.();
    } catch (e) { toast.error(errText(e, 'Could not mark cancelled')); }
  };
  const field = (label, value, onChange, opts = {}) => (
    <label className="block text-[11px] font-semibold text-slate-500">{label}
      <input className={`${inputCls} w-full mt-1`} value={value ?? ''} disabled={locked || opts.disabled} onChange={(e) => onChange(e.target.value)} {...opts} />
    </label>
  );
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-5xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-3">E-invoice {d.doc_no} <Badge status={d.status} /></DialogTitle>
          <DialogDescription>{d.seller?.lgl_nm} ({d.seller?.gstin}) · {d.doc_type} · {d.sup_typ} · {d.doc_date}</DialogDescription>
        </DialogHeader>

        {(d.errors?.length > 0 || d.warnings?.length > 0 || d.portal_error) && (
          <div className="space-y-1.5">
            {d.portal_error && <div className="px-3 py-2 text-sm bg-red-50 border border-red-200 text-red-700">Portal: {d.portal_error}</div>}
            {(d.errors || []).map((e, i) => <div key={i} className="px-3 py-2 text-sm bg-red-50 border border-red-200 text-red-700 flex gap-2"><AlertTriangle className="h-4 w-4 mt-0.5 flex-shrink-0" />{e}</div>)}
            {(d.warnings || []).map((e, i) => <div key={i} className="px-3 py-2 text-sm bg-amber-50 border border-amber-200 text-amber-800 flex gap-2"><Info className="h-4 w-4 mt-0.5 flex-shrink-0" />{e}</div>)}
          </div>
        )}

        {d.irn && (
          <div className="grid md:grid-cols-[1fr_auto] gap-4 p-3 border border-emerald-200 bg-emerald-50/50">
            <div className="text-sm space-y-1 min-w-0">
              <div className="font-semibold text-emerald-800">IRN generated</div>
              <div className="font-mono text-xs break-all">{d.irn}</div>
              <div className="text-xs text-slate-600">Ack No {d.ack_no} · Ack Date {d.ack_dt}</div>
              {d.status === 'registered' && <Button size="sm" variant="outline" className="mt-2 gap-1.5 text-red-600" onClick={cancel}><Ban className="h-4 w-4" />Mark IRN cancelled</Button>}
            </div>
            {qr && (
              <div className="text-center">
                <img src={qr} alt="Signed e-invoice QR" className="h-40 w-40 border bg-white" />
                <Button size="sm" variant="ghost" className="mt-1 h-7 text-xs gap-1" onClick={() => saveAs(qr, `${d.doc_no.replace(/\//g, '-')}-QR.png`)}><Download className="h-3.5 w-3.5" />QR image</Button>
              </div>
            )}
          </div>
        )}

        <div className="grid md:grid-cols-2 gap-4">
          <div className="space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Document</div>
            <div className="grid grid-cols-2 gap-2">
              {field('Document no.', d.doc_no, (v) => setD({ ...d, doc_no: v }))}
              {field('Date', d.doc_date, (v) => setD({ ...d, doc_date: v }), { type: 'date' })}
            </div>
            <div className="text-xs text-slate-500">Taxable {fmt(d.totals?.ass_val)} · CGST {fmt(d.totals?.cgst)} · SGST {fmt(d.totals?.sgst)} · IGST {fmt(d.totals?.igst)} · Round-off {fmt(d.totals?.rnd_off)} · <b>Total {fmt(d.totals?.tot_inv_val)}</b></div>
          </div>
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Buyer</div>
              {!locked && <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={fetchParty}><RefreshCw className="h-3.5 w-3.5" />Fetch party details</Button>}
            </div>
            <div className="grid grid-cols-2 gap-2">
              {field('GSTIN', d.buyer?.gstin, (v) => setBuyer('gstin', v.toUpperCase()))}
              {field('Legal name', d.buyer?.lgl_nm, (v) => setBuyer('lgl_nm', v))}
              {field('Address', d.buyer?.addr1, (v) => setBuyer('addr1', v))}
              {field('City', d.buyer?.loc, (v) => setBuyer('loc', v))}
              {field('Pincode', d.buyer?.pin, (v) => setBuyer('pin', v))}
              {field('Place of supply (state code)', d.buyer?.pos, (v) => setBuyer('pos', v))}
            </div>
            {(d.notes || []).length > 0 && <div className="text-[11px] text-slate-400">{d.notes.join(' ')}</div>}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs" style={{ minWidth: 760 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              {['#', 'Description', 'HSN/SAC', 'Service', 'Qty', 'Unit', 'Unit price', 'Discount', 'GST %', 'Taxable', 'Tax', 'Total'].map((h) => <th key={h} className="px-2 py-2 text-left">{h}</th>)}
            </tr></thead>
            <tbody>
              {(d.items || []).map((it, i) => (
                <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
                  <td className="px-2 py-1.5">{it.sl}</td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-48`} disabled={locked} value={it.desc || ''} onChange={(e) => setItem(i, 'desc', e.target.value)} /></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-24`} disabled={locked} value={it.hsn || ''} onChange={(e) => setItem(i, 'hsn', e.target.value)} /></td>
                  <td className="px-2 py-1.5"><select className={`${inputCls} h-8`} disabled={locked} value={it.is_service} onChange={(e) => setItem(i, 'is_service', e.target.value)}><option value="Y">Y</option><option value="N">N</option></select></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-16`} disabled={locked} value={it.qty} onChange={(e) => setItem(i, 'qty', e.target.value)} /></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-16`} disabled={locked} value={it.unit || ''} onChange={(e) => setItem(i, 'unit', e.target.value.toUpperCase())} /></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-24`} disabled={locked} value={it.unit_price} onChange={(e) => setItem(i, 'unit_price', e.target.value)} /></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-20`} disabled={locked} value={it.discount} onChange={(e) => setItem(i, 'discount', e.target.value)} /></td>
                  <td className="px-2 py-1.5"><input className={`${inputCls} h-8 w-16`} disabled={locked} value={it.gst_rate} onChange={(e) => setItem(i, 'gst_rate', e.target.value)} /></td>
                  <td className="px-2 py-1.5 text-right">{fmt(it.ass_amt)}</td>
                  <td className="px-2 py-1.5 text-right">{fmt((it.cgst || 0) + (it.sgst || 0) + (it.igst || 0))}</td>
                  <td className="px-2 py-1.5 text-right font-semibold">{fmt(it.tot_item_val)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!locked && (
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Close</Button>
            <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={saving} onClick={save}>{saving && <Loader2 className="h-4 w-4 animate-spin" />}Save & re-check</Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/* ── Create ──────────────────────────────────────────────── */
function CreateView({ sellers, seller, setSeller, go }) {
  const isDark = useDark();
  const fileRef = useRef(null);
  const [busy, setBusy] = useState('');
  const [result, setResult] = useState(null);
  const companies = sellers.filter((s) => s.kind === 'company');
  const [company, setCompany] = useState('');
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today.slice(0, 8) + '01');
  const [to, setTo] = useState(today);
  const [unit, setUnit] = useState('NOS');
  useEffect(() => { if (!company && companies.length) setCompany(companies[0].ref_id); }, [companies, company]);

  const template = async () => {
    const res = await api.get(`${API}/template`, { responseType: 'blob' });
    saveAs(res.data, 'e-invoice-template.xlsx');
  };
  const upload = async (file) => {
    const { kind, id } = sellerParts(seller);
    if (!kind) { toast.error('Choose the supplier first.'); return; }
    const fd = new FormData();
    fd.append('seller_kind', kind); fd.append('seller_id', id); fd.append('default_unit', unit); fd.append('file', file);
    setBusy('excel');
    try { setResult((await api.post(`${API}/import-excel`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 })).data); }
    catch (e) { toast.error(errText(e, 'Import failed')); } finally { setBusy(''); }
  };
  const finix = async () => {
    setBusy('finix');
    try { setResult((await api.post(`${API}/from-finix`, { company_id: company, date_from: from, date_to: to })).data); }
    catch (e) { toast.error(errText(e, 'Could not read Finix invoices')); } finally { setBusy(''); }
  };
  return (
    <>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="From Excel — GSTR-1 report or sales register" icon={FileSpreadsheet}>
          <ol className="text-sm text-slate-600 dark:text-slate-300 space-y-1.5 list-decimal pl-5">
            <li>Choose whose invoices these are (your company or a client).</li>
            <li>Upload the <b>GSTR-1 details report</b> from your billing software (.xls / .xlsx) as it is — or fill our template, one row per item.</li>
            <li>B2B invoices and credit notes are picked up; B2C is skipped. Party address and pincode come from the party master / Clients by GSTIN.</li>
            <li>Every invoice is checked against the e-invoice portal's rules before you upload.</li>
          </ol>
          <div className="flex flex-wrap gap-2 mt-4">
            <SellerSelect sellers={sellers} value={seller} onChange={setSeller} />
            <select className={inputCls} value={unit} onChange={(e) => setUnit(e.target.value)} title="Used for goods when the file has no unit column">
              {GOODS_UNITS.map(([u, l]) => <option key={u} value={u}>Unit if missing: {l}</option>)}
            </select>
            <Button variant="outline" className="gap-1.5" onClick={template}><Download className="h-4 w-4" />Template</Button>
            <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy === 'excel'} onClick={() => fileRef.current?.click()}>
              {busy === 'excel' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}Upload Excel / CSV
            </Button>
            <input ref={fileRef} type="file" accept=".xlsx,.xls,.xlsm,.csv" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) upload(f); }} />
          </div>
        </Card>
        <Card title="From Finix sales invoices" icon={Building2}>
          <p className="text-sm text-slate-600 dark:text-slate-300">B2B tax invoices, credit and debit notes (with a buyer GSTIN) that don't have an IRN yet. B2C invoices are skipped — they are not e-invoiced.</p>
          <div className="flex flex-wrap items-end gap-2 mt-4">
            <select className={inputCls} value={company} onChange={(e) => setCompany(e.target.value)}>
              {companies.map((c) => <option key={c.ref_id} value={c.ref_id}>{c.name} — {c.gstin}</option>)}
            </select>
            <label className="text-[11px] font-semibold text-slate-500">From<input type="date" className={`${inputCls} block mt-1`} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
            <label className="text-[11px] font-semibold text-slate-500">To<input type="date" className={`${inputCls} block mt-1`} value={to} onChange={(e) => setTo(e.target.value)} /></label>
            <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy === 'finix' || !company} onClick={finix}>
              {busy === 'finix' ? <Loader2 className="h-4 w-4 animate-spin" /> : <ListChecks className="h-4 w-4" />}Bring invoices
            </Button>
          </div>
          {!companies.length && <p className="text-xs text-amber-600 mt-3">Add a GSTIN to your company in Master Data first.</p>}
        </Card>
      </div>
      {result && (
        <Card title="Result" icon={CheckCircle2} actions={<Button className="bg-[#0D3B66] text-white" onClick={() => go?.('invoices')}>Review invoices</Button>}>
          <PageStatCards stats={[
            { label: 'New', value: result.created ?? 0, color: '#1F6FB2' },
            { label: 'Updated', value: result.updated ?? 0, color: '#0D3B66' },
            { label: 'Unchanged (left as is)', value: result.unchanged ?? 0, color: '#15803d' },
            { label: 'Skipped (already IRN)', value: (result.skipped || []).length, color: '#64748b' },
            { label: 'B2C skipped (not e-invoiced)', value: result.b2c_skipped ?? 0, color: '#64748b' },
          ]} />
          {result.message && <p className="text-sm text-slate-500 mt-3">{result.message}</p>}
          {result.parties_missing > 0 && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 px-3 py-2.5 border border-blue-200 bg-blue-50 text-sm text-blue-900">
              <span><b>{result.parties_missing} buyer(s)</b> need an address and pincode before their invoices can go to the portal. Fill each one once — every invoice for that buyer updates, now and in later months.
                {result.lookup_available === false ? ' Press Pull all there — without Cashfree / GSTINCheck set up, the GST portal search opens and you type a captcha per buyer.' : ' Press Pull all there to fetch them automatically.'}</span>
              <Button className="bg-[#0D3B66] text-white gap-1.5" onClick={() => go?.('parties')}><Users className="h-4 w-4" />Fill party details</Button>
            </div>
          )}
          {(result.changed_after_export || []).length > 0 && (
            <div className="mt-3 px-3 py-2.5 border border-amber-200 bg-amber-50 text-sm text-amber-900">
              <b>{result.changed_after_export.length} invoice(s) changed after their JSON was downloaded</b> ({result.changed_after_export.slice(0, 8).map((x) => x.doc_no).join(', ')}{result.changed_after_export.length > 8 ? '…' : ''}).
              They are back to Ready — download the JSON again for them. If the old JSON was already uploaded on the portal, cancel those IRNs there first.
            </div>
          )}
          {(result.not_in_file || []).length > 0 && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 px-3 py-2.5 border border-slate-300 bg-slate-50 text-sm text-slate-700">
              <span><b>{result.not_in_file.length} invoice(s)</b> of {result.months?.join(', ')} are in the app but not in this Excel ({result.not_in_file.slice(0, 8).map((x) => x.doc_no).join(', ')}{result.not_in_file.length > 8 ? '…' : ''}). Remove them if they were deleted or renumbered in your books.</span>
              <Button variant="outline" className="gap-1.5 text-red-600 border-red-200" onClick={async () => {
                if (!window.confirm(`Remove ${result.not_in_file.length} invoice(s) that are not in this Excel?`)) return;
                try {
                  const { data } = await api.post(`${API}/docs/bulk-delete`, { doc_ids: result.not_in_file.map((x) => x.id) });
                  toast.success(`${data.deleted} removed.`); setResult({ ...result, not_in_file: [] });
                } catch (e) { toast.error(errText(e, 'Could not remove them')); }
              }}><Trash2 className="h-4 w-4" />Remove {result.not_in_file.length}</Button>
            </div>
          )}
          {(result.skipped || []).length > 0 && (
            <ul className="mt-3 text-xs space-y-1 p-3 border border-slate-200 bg-slate-50 text-slate-600">
              {result.skipped.slice(0, 10).map((x, i) => <li key={i}>{x.doc_no}: {x.reason}</li>)}
            </ul>
          )}
          {(result.problems || []).length > 0 && (
            <ul className={`mt-3 text-xs space-y-1 p-3 border ${isDark ? 'border-amber-800 bg-amber-900/20' : 'border-amber-200 bg-amber-50'} text-amber-800 dark:text-amber-300`}>
              {result.problems.slice(0, 20).map((p, i) => <li key={i}>{p}</li>)}
            </ul>
          )}
        </Card>
      )}
    </>
  );
}

/* ── Import portal results ───────────────────────────────────── */
function ResultsView({ sellers, seller, setSeller, go }) {
  const fileRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const upload = async (files) => {
    setBusy(true);
    try {
      const { results, failed } = await oneByOne(files, async (f) => {
        const fd = new FormData();
        fd.append('files', f);
        fd.append('seller_gstin', sellerParts(seller).gstin);
        return (await api.post(`${API}/import-results`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 })).data;
      });
      const sum = (key) => results.reduce((n, r) => n + (r[key] || 0), 0);
      setRes({ rows: sum('rows'), registered: sum('registered'), failed: sum('failed'), unmatched_count: sum('unmatched_count'), unmatched: results.flatMap((r) => r.unmatched || []).slice(0, 50) });
      if (failed.length) toast.error(whatFailed(failed, (e) => errText(e, 'import failed')), { duration: 10000 });
    }
    catch (e) { toast.error(errText(e, 'Import failed')); } finally { setBusy(false); }
  };
  return (
    <>
      <Card title="Upload on the e-invoice portal, then bring the results back" icon={ExternalLink}>
        <ol className="text-sm text-slate-600 dark:text-slate-300 space-y-2 list-decimal pl-5">
          <li>Download the JSON from <b>Invoices → Download JSON for portal</b>.</li>
          <li>Open <a href={PORTAL} target="_blank" rel="noreferrer" className="text-[#1F6FB2] underline">einvoice1.gst.gov.in</a>, log in with the supplier's e-invoice user (captcha / OTP on the portal).</li>
          <li>Go to <b>E-Invoice → Bulk Upload</b>, choose the JSON and press <b>Upload</b>. IRNs are generated instantly.</li>
          <li>Press <b>Download Excel</b> on the result screen — or later use <b>Download e-Invoice JSON</b> (signed invoices, available for 6 months).</li>
          <li>Upload that file here. IRN, Ack No/Date and the signed QR attach to each invoice (and to the Finix invoice).</li>
        </ol>
        <div className="flex flex-wrap gap-2 mt-4">
          <SellerSelect sellers={sellers} value={seller} onChange={setSeller} allowAll />
          <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy} onClick={() => fileRef.current?.click()}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}Upload result Excel / signed JSON / ZIP
          </Button>
          <input ref={fileRef} type="file" multiple accept=".xlsx,.xls,.csv,.json,.zip" hidden onChange={(e) => { const f = e.target.files; if (f?.length) upload(f); e.target.value = ''; }} />
        </div>
      </Card>
      {res && (
        <Card title="Imported" icon={CheckCircle2} actions={<Button className="bg-[#0D3B66] text-white" onClick={() => go?.('invoices')}>See invoices</Button>}>
          <PageStatCards stats={[
            { label: 'Rows read', value: res.rows, color: '#0D3B66' },
            { label: 'IRN attached', value: res.registered, color: '#059669' },
            { label: 'Portal errors', value: res.failed, color: '#dc2626' },
            { label: 'Not matched', value: res.unmatched_count, color: '#64748b' },
          ]} />
          {res.unmatched_count > 0 && <p className="text-xs text-slate-500 mt-3">Not found in this app: {res.unmatched.join(', ')}{res.unmatched_count > res.unmatched.length ? '…' : ''}</p>}
        </Card>
      )}
    </>
  );
}

/* ── 30-day tracker ─────────────────────────────────────────── */
const fmtDT = (v) => { if (!v) return '—'; const d = new Date(v); return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }); };

function HistoryView({ sellers, seller, setSeller }) {
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const { gstin } = sellerParts(seller);
  const load = useCallback(async () => {
    try { setData((await api.get(`${API}/history`, { params: { seller_gstin: gstin } })).data); } catch (e) { setData({ batches: [], events: [] }); toast.error(errText(e, 'Could not load history')); }
  }, [gstin]);
  useEffect(() => { load(); }, [load]);
  const ql = q.trim().toLowerCase();
  const batches = (data?.batches || []).filter((b) => !ql || `${b.file_name} ${b.seller_gstin} ${b.created_by}`.toLowerCase().includes(ql));
  const events = (data?.events || []).filter((e) => !ql || `${e.doc_no} ${e.buyer} ${e.irn} ${e.seller_gstin}`.toLowerCase().includes(ql));
  const th = 'px-3 py-2.5 text-left';
  return (
    <>
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <SellerSelect sellers={sellers} value={seller} onChange={setSeller} allowAll />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search file, invoice no, buyer, IRN…" className="h-9 w-72 px-3 text-sm border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500" style={{ borderRadius: 0 }} />
          <Button variant="outline" className="h-9 gap-1.5" onClick={load}><RefreshCw className="h-4 w-4" />Refresh</Button>
        </div>
      </Card>
      <Card title="Bulk files downloaded" icon={FileUp}>
        {!data ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : !batches.length ? <p className="text-sm text-slate-500 py-6 text-center">No bulk JSON has been downloaded yet.</p> : (
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 820 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              {['Downloaded', 'File', 'Supplier', 'Invoices', 'IRN generated', 'Failed', 'Waiting for result', 'By'].map((h) => <th key={h} className={th}>{h}</th>)}
            </tr></thead>
            <tbody>{batches.map((b) => (
              <tr key={b.id} className="border-t border-slate-100 dark:border-slate-700">
                <td className="px-3 py-2 whitespace-nowrap">{fmtDT(b.created_at)}</td>
                <td className="px-3 py-2 font-mono text-xs">{b.file_name}</td>
                <td className="px-3 py-2 font-mono text-xs">{b.seller_gstin}</td>
                <td className="px-3 py-2 font-semibold">{b.count}</td>
                <td className="px-3 py-2 text-emerald-600 font-semibold">{b.registered}{b.cancelled ? <span className="text-slate-400 font-normal"> (+{b.cancelled} cancelled)</span> : null}</td>
                <td className={`px-3 py-2 ${b.failed ? 'text-red-600 font-semibold' : 'text-slate-400'}`}>{b.failed}</td>
                <td className={`px-3 py-2 ${b.waiting ? 'text-amber-600 font-semibold' : 'text-slate-400'}`}>{b.waiting}</td>
                <td className="px-3 py-2 text-slate-500">{b.created_by || '—'}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
      <Card title="IRN activity" icon={Clock}>
        {!data ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : !events.length ? <p className="text-sm text-slate-500 py-6 text-center">No IRN has been generated or cancelled yet.</p> : (
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 820 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              {['When', 'Event', 'Document', 'Buyer', 'IRN', 'Supplier'].map((h) => <th key={h} className={th}>{h}</th>)}
            </tr></thead>
            <tbody>{events.map((e, i) => (
              <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
                <td className="px-3 py-2 whitespace-nowrap">{fmtDT(e.at)}</td>
                <td className={`px-3 py-2 font-semibold ${e.event === 'IRN cancelled' ? 'text-red-600' : 'text-emerald-600'}`}>{e.event}{e.note ? <div className="text-[11px] font-normal text-slate-400">{e.note}{e.by ? ` · ${e.by}` : ''}</div> : null}</td>
                <td className="px-3 py-2 font-semibold">{e.doc_no}<div className="text-[11px] font-normal text-slate-400">{e.doc_type}</div></td>
                <td className="px-3 py-2">{e.buyer || '—'}</td>
                <td className="px-3 py-2 font-mono text-[11px] break-all max-w-[260px]">{e.irn || '—'}</td>
                <td className="px-3 py-2 font-mono text-xs">{e.seller_gstin}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
    </>
  );
}

function TrackerView({ sellers, seller, setSeller }) {
  const [data, setData] = useState(null);
  const { gstin } = sellerParts(seller);
  const load = useCallback(async () => {
    try { setData((await api.get(`${API}/tracker`, { params: { seller_gstin: gstin } })).data); } catch (e) { toast.error(errText(e, 'Could not load')); }
  }, [gstin]);
  useEffect(() => { load(); }, [load]);
  const stateCls = { overdue: 'text-red-600 font-bold', due_soon: 'text-amber-600 font-semibold', ok: 'text-emerald-600', no_limit: 'text-slate-500', band_unknown: 'text-slate-400' };
  const stateLbl = { overdue: 'Past 30 days — IRP will block', due_soon: 'Due soon', ok: 'Within 30 days', no_limit: 'No 30-day limit', band_unknown: 'Set turnover band' };
  return (
    <>
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <SellerSelect sellers={sellers} value={seller} onChange={setSeller} allowAll />
          <Button variant="outline" className="h-9 gap-1.5" onClick={load}><RefreshCw className="h-4 w-4" />Refresh</Button>
          <span className="text-xs text-slate-500">Since 1 April 2025, businesses with turnover of ₹10 crore and above must report each e-invoice within 30 days of the invoice date.</span>
        </div>
      </Card>
      {data && <PageStatCards stats={[
        { label: 'Not reported', value: data.summary.total, icon: Clock, color: '#0D3B66' },
        { label: 'Past 30 days', value: data.summary.overdue, icon: AlertTriangle, color: '#dc2626' },
        { label: 'Due in 5 days', value: data.summary.due_soon, icon: Clock, color: '#d97706' },
        { label: 'Not created yet', value: data.summary.not_created, icon: FileUp, color: '#64748b' },
      ]} />}
      <Card title="Invoices waiting for an IRN" icon={Clock}>
        {!data ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : !data.rows.length ? <p className="text-sm text-slate-500 py-6 text-center">Nothing pending. 🎉</p> : (
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 820 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              {['Supplier', 'Document', 'Date', 'Buyer', 'Value', 'Status', 'Deadline', 'Days left', ''].map((h) => <th key={h} className="px-3 py-2.5 text-left">{h}</th>)}
            </tr></thead>
            <tbody>{data.rows.map((r, i) => (
              <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
                <td className="px-3 py-2"><div className="font-medium">{r.seller_name}</div><div className="text-[11px] font-mono text-slate-400">{r.seller_gstin}</div></td>
                <td className="px-3 py-2 font-semibold">{r.doc_no}<div className="text-[11px] text-slate-400">{r.doc_type}</div></td>
                <td className="px-3 py-2">{r.doc_date}</td><td className="px-3 py-2">{r.buyer}</td>
                <td className="px-3 py-2">{fmt(r.total)}</td><td className="px-3 py-2"><Badge status={r.status} /></td>
                <td className="px-3 py-2">{r.deadline}</td>
                <td className={`px-3 py-2 ${stateCls[r.state]}`}>{r.days_left ?? '—'}<div className="text-[11px] font-normal">{stateLbl[r.state]}</div></td>
                <td className="px-3 py-2"></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
    </>
  );
}

/* ── e-invoice vs GSTR-1 ────────────────────────────────────── */
function Gstr1View({ sellers, seller, setSeller }) {
  const [period, setPeriod] = useState(new Date().toISOString().slice(0, 7));
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    const { gstin } = sellerParts(seller);
    if (!gstin) { toast.error('Choose the supplier.'); return; }
    setBusy(true);
    try { setRes((await api.get(`${API}/gstr1-check`, { params: { seller_gstin: gstin, period } })).data); }
    catch (e) { toast.error(errText(e, 'Check failed')); } finally { setBusy(false); }
  };
  const List = ({ title, rows, cols, tone }) => (
    <Card title={`${title} (${rows.length})`} icon={tone === 'bad' ? AlertTriangle : CheckCircle2}>
      {!rows.length ? <p className="text-sm text-slate-500">None.</p> : (
        <div className="overflow-x-auto -mx-4"><table className="w-full text-sm"><thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
          {cols.map(([k, l]) => <th key={k} className="px-3 py-2 text-left">{l}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-slate-100 dark:border-slate-700">{cols.map(([k]) => <td key={k} className="px-3 py-2">{typeof r[k] === 'number' ? fmt(r[k]) : (r[k] || '—')}</td>)}</tr>)}</tbody>
        </table></div>
      )}
    </Card>
  );
  return (
    <>
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <SellerSelect sellers={sellers} value={seller} onChange={setSeller} />
          <input type="month" className={inputCls} value={period} onChange={(e) => setPeriod(e.target.value)} />
          <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy} onClick={run}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ListChecks className="h-4 w-4" />}Run check</Button>
          <span className="text-xs text-slate-500">E-invoices flow into GSTR-1 automatically — this finds what's missing or different before you file.</span>
        </div>
      </Card>
      {res && (
        <>
          {res.hint && <div className="px-4 py-3 text-sm border border-amber-200 bg-amber-50 text-amber-800">{res.hint}</div>}
          <PageStatCards stats={[
            { label: 'E-invoices', value: res.einvoices, color: '#0D3B66' }, { label: 'Matched', value: res.matched, color: '#059669' },
            { label: 'In GSTR-1, no IRN', value: res.in_gstr1_without_irn.length, color: '#dc2626' },
            { label: 'Value mismatch', value: res.value_mismatch.length, color: '#d97706' },
          ]} />
          <List title="In GSTR-1 but no IRN" tone="bad" rows={res.in_gstr1_without_irn} cols={[['doc_no', 'Invoice'], ['doc_date', 'Date'], ['buyer_gstin', 'Buyer GSTIN'], ['taxable', 'Taxable']]} />
          <List title="E-invoice not in GSTR-1" tone="bad" rows={res.in_einvoice_not_gstr1} cols={[['doc_no', 'Invoice'], ['doc_date', 'Date'], ['buyer', 'Buyer'], ['taxable', 'Taxable']]} />
          <List title="Value mismatch" tone="bad" rows={res.value_mismatch} cols={[['doc_no', 'Invoice'], ['einv_taxable', 'E-inv taxable'], ['gstr1_taxable', 'GSTR-1 taxable'], ['einv_tax', 'E-inv tax'], ['gstr1_tax', 'GSTR-1 tax']]} />
          <List title="Cancelled IRN still in GSTR-1" tone="bad" rows={res.cancelled_irn_in_gstr1} cols={[['doc_no', 'Invoice'], ['irn', 'IRN'], ['gstr1_value', 'GSTR-1 taxable']]} />
        </>
      )}
    </>
  );
}

/* ── verify supplier QR ─────────────────────────────────────── */
function VerifyView() {
  const [qr, setQr] = useState('');
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [keys, setKeys] = useState(null);
  const imgRef = useRef(null);
  const keyRef = useRef(null);
  const loadKeys = useCallback(async () => { try { setKeys((await api.get(`${API}/irp-keys`)).data); } catch { /* ignore */ } }, []);
  useEffect(() => { loadKeys(); }, [loadKeys]);
  const verify = async (text) => {
    setBusy(true);
    try { setRes((await api.post(`${API}/verify-qr`, { qr: (text ?? qr).trim() })).data); }
    catch (e) { setRes(null); toast.error(errText(e, 'Could not read this QR')); } finally { setBusy(false); }
  };
  const fromImage = async (file) => {
    if (!('BarcodeDetector' in window)) { toast.info('This browser cannot read QR images. Scan the QR with any QR app and paste the text here.'); return; }
    try {
      const bmp = await createImageBitmap(file);
      const found = await new window.BarcodeDetector({ formats: ['qr_code'] }).detect(bmp);
      if (!found.length) { toast.error('No QR code found in that image.'); return; }
      setQr(found[0].rawValue); verify(found[0].rawValue);
    } catch { toast.error('Could not read the image.'); }
  };
  const d = res?.details;
  return (
    <div className="grid lg:grid-cols-[1.2fr_1fr] gap-4">
      <Card title="Verify a supplier's e-invoice QR" icon={QrCode}>
        <p className="text-sm text-slate-600 dark:text-slate-300">Before claiming ITC, check that a purchase bill's e-invoice is genuine. Paste the QR text (scan it with any QR app) or upload a photo / screenshot of the QR.</p>
        <textarea className={`${inputCls} w-full h-28 mt-3 py-2 font-mono text-xs`} placeholder="eyJhbGciOi…" value={qr} onChange={(e) => setQr(e.target.value)} />
        <div className="flex flex-wrap gap-2 mt-2">
          <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy || !qr.trim()} onClick={() => verify()}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}Verify</Button>
          <Button variant="outline" className="gap-1.5" onClick={() => imgRef.current?.click()}><Upload className="h-4 w-4" />QR image</Button>
          {qr && <Button variant="ghost" className="gap-1" onClick={() => { setQr(''); setRes(null); }}><X className="h-4 w-4" />Clear</Button>}
          <input ref={imgRef} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) fromImage(f); }} />
        </div>
        {res && (
          <div className="mt-4 space-y-3">
            <div className={`px-3 py-2.5 text-sm font-semibold border flex gap-2 ${res.verified === true ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : res.verified === false ? 'bg-red-50 border-red-200 text-red-700' : 'bg-blue-50 border-blue-200 text-blue-800'}`}>
              {res.verified === false ? <ShieldAlert className="h-4 w-4 mt-0.5" /> : <ShieldCheck className="h-4 w-4 mt-0.5" />}{res.verdict}
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
              {[['Supplier GSTIN', d.seller_gstin], ['Buyer GSTIN', d.buyer_gstin], ['Document', `${d.doc_type || ''} ${d.doc_no || ''}`], ['Date', d.doc_date],
                ['Invoice value', fmt(d.total)], ['Items', d.item_count], ['Main HSN', d.main_hsn], ['IRN date', d.irn_date]].map(([k, v]) => (
                <React.Fragment key={k}><dt className="text-slate-500">{k}</dt><dd className="font-medium break-all">{v || '—'}</dd></React.Fragment>
              ))}
              <dt className="text-slate-500">IRN</dt><dd className="font-mono text-[11px] break-all">{d.irn}</dd>
            </dl>
            {res.purchase_match ? (
              <div className={`px-3 py-2 text-sm border ${res.purchase_match.same_total ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-amber-200 bg-amber-50 text-amber-800'}`}>
                Booked in Purchase as bill {res.purchase_match.bill_no} — {fmt(res.purchase_match.booked_total)} {res.purchase_match.same_total ? '(same total ✓)' : '(total differs from the e-invoice)'}
              </div>
            ) : <div className="text-xs text-slate-500">Not found in your Purchase register yet.</div>}
          </div>
        )}
      </Card>
      <Card title="IRP public key" icon={ShieldCheck}>
        <p className="text-sm text-slate-600 dark:text-slate-300">To check the government signature (not just read the QR), add the IRP public key once: e-invoice portal → Help → Downloads → <b>Public Keys</b>.</p>
        <div className="mt-3 text-sm">{keys?.keys?.length || keys?.env_keys ? (
          <ul className="space-y-1">{(keys.keys || []).map((k, i) => <li key={i} className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-emerald-600" />{k.name}</li>)}{keys.env_keys && <li className="text-slate-500">Server key configured</li>}</ul>
        ) : <span className="text-amber-600">No key added yet.</span>}</div>
        <Button variant="outline" className="mt-3 gap-1.5" onClick={() => keyRef.current?.click()}><Upload className="h-4 w-4" />Add public key / certificate</Button>
        <input ref={keyRef} type="file" accept=".pem,.cer,.crt,.key,.txt" hidden onChange={async (e) => {
          const f = e.target.files?.[0]; e.target.value = ''; if (!f) return;
          const fd = new FormData(); fd.append('file', f);
          try { await api.post(`${API}/irp-keys`, fd, { headers: { 'Content-Type': 'multipart/form-data' } }); toast.success('Key added'); loadKeys(); }
          catch (err) { toast.error(errText(err, 'Not a valid key')); }
        }} />
      </Card>
    </div>
  );
}

/* ── party master ───────────────────────────────────────────── */
function PartyRow({ row, onSaved, checked, onCheck }) {
  const [f, setF] = useState({ lgl_nm: row.lgl_nm || '', addr1: row.addr1 || '', loc: row.loc || '', pin: row.pin || '' });
  const [busy, setBusy] = useState(false);
  const [pulling, setPulling] = useState(false);
  const pull = async () => {
    setPulling(true);
    const res = await pullParties([row.gstin], () => onSaved?.());
    setPulling(false);
    const r = res?.[0];
    if (r?.ok && r.saved) { onSaved?.(); return; }
    if (r?.needs_portal) return; // the GST portal search dialog takes over
    if (r?.ok && r.party) {  // found but incomplete: put what came back in the boxes to finish by hand
      setF((cur) => ({ lgl_nm: r.party.lgl_nm || cur.lgl_nm, addr1: r.party.addr1 || cur.addr1, loc: r.party.loc || cur.loc, pin: r.party.pin || cur.pin }));
    }
  };
  const save = async () => {
    setBusy(true);
    try {
      const { data } = await api.put(`${API}/parties/${row.gstin}`, f);
      toast.success(`Saved — ${data.invoices_updated} invoice(s) updated`); onSaved?.();
    } catch (e) { toast.error(errText(e, 'Could not save')); } finally { setBusy(false); }
  };
  const inp = (k, ph, cls) => <input className={`${inputCls} h-8 ${cls}`} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />;
  return (
    <tr className="border-t border-slate-100 dark:border-slate-700 align-top">
      <td className="pl-4 pr-1 py-3"><input type="checkbox" checked={checked} onChange={onCheck} aria-label={`Select ${row.gstin}`} /></td>
      <td className="px-3 py-2"><div className="font-mono text-xs flex items-center gap-1.5">{row.gstin}
        <button className="text-slate-400 hover:text-[#1F6FB2]" title="Look it up on ClearTax yourself (copies the GSTIN)" onClick={() => openClearTax(row.gstin)}><ExternalLink className="h-3.5 w-3.5" /></button></div><div className="text-[11px] text-slate-400">{row.invoices} invoice(s) · {row.doc_nos.join(', ')}{row.invoices > row.doc_nos.length ? '…' : ''}</div></td>
      <td className="px-2 py-2">{inp('lgl_nm', 'Legal name', 'w-48')}</td>
      <td className="px-2 py-2">{inp('addr1', 'Address', 'w-64')}</td>
      <td className="px-2 py-2">{inp('loc', 'City', 'w-32')}</td>
      <td className="px-2 py-2">{inp('pin', 'Pincode', 'w-24')}</td>
      <td className="px-3 py-2 text-right whitespace-nowrap">
        <Button size="sm" className="h-8 bg-[#0D3B66] text-white gap-1" disabled={busy} onClick={save}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}Save</Button>
        <Button size="sm" variant="outline" className="h-8 ml-1.5 gap-1 text-[#1F6FB2]" disabled={pulling} title="Pull name, address and pincode from the GSTIN registry and save" onClick={pull}>
          {pulling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PullIcon className="h-3.5 w-3.5" />}Pull
        </Button>
      </td>
    </tr>
  );
}

function PartiesView() {
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);
  const load = useCallback(async () => {
    try { setData((await api.get(`${API}/parties`, { params: { q } })).data); } catch (e) { toast.error(errText(e, 'Could not load')); }
  }, [q]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  const template = async () => { const res = await api.get(`${API}/parties/template`, { responseType: 'blob' }); saveAs(res.data, 'e-invoice-parties.xlsx'); };
  const upload = async (file) => {
    const fd = new FormData(); fd.append('file', file);
    setBusy(true);
    try {
      const { data: r } = await api.post(`${API}/parties/import`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 });
      toast.success(`${r.saved} part(ies) saved — ${r.invoices_updated} invoice(s) updated`,
        { description: r.incomplete_count ? `${r.incomplete_count} row(s) skipped: name, address, city and 6-digit pincode are all needed.` : undefined, duration: 8000 });
      load();
    } catch (e) { toast.error(errText(e, 'Import failed')); } finally { setBusy(false); }
  };
  const needs = data?.needs_details || [];
  const [picked, setPicked] = useState(new Set());
  useEffect(() => { setPicked((cur) => new Set([...cur].filter((g) => needs.some((r) => r.gstin === g)))); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = needs.slice(0, 200);
  const allPicked = shown.length > 0 && shown.every((r) => picked.has(r.gstin));
  const [pulling, setPulling] = useState(false);
  const pullPicked = async (list) => { setPulling(true); await pullParties(list, () => load()); setPulling(false); setPicked(new Set()); };
  return (
    <>
      {data && <PageStatCards stats={[
        { label: 'Saved parties', value: data.count, icon: Users, color: '#0D3B66' },
        { label: 'Buyers missing details', value: needs.length, icon: AlertTriangle, color: needs.length ? '#dc2626' : '#059669' },
        { label: 'Invoices waiting on them', value: needs.reduce((a, r) => a + r.invoices, 0), icon: Clock, color: '#d97706' },
      ]} />}
      <Card title="Fill buyer details once" icon={Users}
        actions={<>
          <input className={inputCls} placeholder="Search GSTIN or name…" value={q} onChange={(e) => setQ(e.target.value)} />
          <SourcePicker />
          <Button variant="outline" className="h-9 gap-1.5 text-[#1F6FB2]" disabled={pulling || !needs.length}
            title="Pull name, address and pincode for the selected buyers (or all listed when none is selected)"
            onClick={() => pullPicked(picked.size ? [...picked] : shown.map((r) => r.gstin))}>
            {pulling ? <Loader2 className="h-4 w-4 animate-spin" /> : <PullIcon />}{picked.size ? `Pull selected (${picked.size})` : `Pull all (${shown.length})`}
          </Button>
          <Button variant="outline" className="h-9 gap-1.5" onClick={template}><Download className="h-4 w-4" />Excel of missing parties</Button>
          <Button className="h-9 bg-[#0D3B66] text-white gap-1.5" disabled={busy} onClick={() => fileRef.current?.click()}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}Import party list</Button>
          <input ref={fileRef} type="file" accept=".xlsx,.xls,.csv" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) upload(f); }} />
        </>}>
        <p className="text-xs text-slate-500 mb-3">The e-invoice portal needs each buyer's address and pincode, which a GSTR-1 report does not have. <b>Pull</b> fetches the registered name, address and pincode (tick buyers, or Pull all) — from Cashfree, then GSTINCheck, then the GST portal with a captcha you type (set up below). Or fill them here, import your billing software's party list (GSTIN, Name, Address, City, Pincode), or use <ExternalLink className="inline h-3 w-3" /> to look one up on ClearTax yourself. Saved parties are reused every month.</p>
        {!data ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : !needs.length ? (
          <div className="py-8 text-center text-sm text-emerald-700"><CheckCircle2 className="h-6 w-6 mx-auto mb-2" />Every buyer on your open e-invoices has full details.</div>
        ) : (
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 980 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              <th className="pl-4 pr-1 py-2.5 w-8"><input type="checkbox" checked={allPicked} aria-label="Select all"
                onChange={() => setPicked(allPicked ? new Set() : new Set(shown.map((r) => r.gstin)))} /></th>
              {['Buyer GSTIN', 'Legal name', 'Address', 'City', 'Pincode', ''].map((h) => <th key={h} className="px-3 py-2.5 text-left">{h}</th>)}
            </tr></thead>
            <tbody>{shown.map((r) => <PartyRow key={r.gstin} row={r} onSaved={load} checked={picked.has(r.gstin)}
              onCheck={() => setPicked((cur) => { const n = new Set(cur); n.has(r.gstin) ? n.delete(r.gstin) : n.add(r.gstin); return n; })} />)}</tbody>
          </table></div>
        )}
      </Card>
      <LookupSourcesCard />
      {data?.parties?.length > 0 && (
        <Card title={`Saved parties (${data.count})`} icon={CheckCircle2}>
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 820 }}>
            <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
              {['Party', 'GSTIN', 'Address', 'City', 'Pincode', 'Source', ''].map((h) => <th key={h} className="px-3 py-2.5 text-left">{h}</th>)}
            </tr></thead>
            <tbody>{data.parties.slice(0, 500).map((p) => (
              <tr key={p.gstin} className="border-t border-slate-100 dark:border-slate-700">
                <td className="px-3 py-2 font-medium">{p.lgl_nm}</td><td className="px-3 py-2 font-mono text-xs">{p.gstin}</td>
                <td className="px-3 py-2 text-slate-600">{p.addr1}</td><td className="px-3 py-2">{p.loc}</td><td className="px-3 py-2">{p.pin}</td>
                <td className="px-3 py-2 text-xs text-slate-400 capitalize">{(p.source || '').replace('_', ' ')}</td>
                <td className="px-3 py-2 text-right"><Button size="sm" variant="ghost" className="h-8 px-2 text-red-600" title="Remove"
                  onClick={async () => { if (!window.confirm(`Remove ${p.lgl_nm} from the party master?`)) return; await api.delete(`${API}/parties/${p.gstin}`); load(); }}><Trash2 className="h-4 w-4" /></Button></td>
              </tr>
            ))}</tbody>
          </table></div>
        </Card>
      )}
    </>
  );
}

/* ── GSTIN health monitor ───────────────────────────────────── */
function MonitorView() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState('');
  const load = useCallback(async () => { try { setData((await api.get(`${API}/gstin-monitor`)).data); } catch (e) { toast.error(errText(e, 'Could not load')); } }, []);
  useEffect(() => { load(); }, [load]);
  const run = async () => {
    setBusy(true);
    try {
      const { data: r } = await api.post(`${API}/gstin-monitor/run`, { limit: 20 }, { timeout: 300000 });
      if (r.changed.length) toast.warning(`${r.changed.length} GSTIN status change(s) found`, { duration: 8000 });
      else toast.success(`Checked ${r.checked} GSTIN(s)${r.remaining ? ` — ${r.remaining} left, run again` : ''}`);
      if (r.note) toast.info(r.note, { duration: 10000 });
      load();
    } catch (e) { toast.error(errText(e, 'Check failed')); } finally { setBusy(false); }
  };
  const rows = useMemo(() => (data?.rows || []).filter((r) => !q || `${r.name} ${r.gstin}`.toLowerCase().includes(q.toLowerCase())), [data, q]);
  return (
    <>
      {data && <PageStatCards stats={[
        { label: 'Parties with GSTIN', value: data.summary.parties, color: '#0D3B66' },
        { label: 'Checked', value: data.summary.checked, color: '#1F6FB2' },
        { label: 'Status confirmed', value: data.summary.confirmed, color: '#059669' },
        { label: 'Not active', value: data.summary.not_active, icon: AlertTriangle, color: '#dc2626' },
      ]} />}
      <Card title="Client & vendor GSTIN health" icon={ShieldCheck}
        actions={<>
          <input className={inputCls} placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button className="bg-[#0D3B66] text-white gap-1.5" disabled={busy} onClick={run}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}Check next 20</Button>
        </>}>
        <p className="text-xs text-slate-500 mb-3">A cancelled or suspended supplier GSTIN puts your ITC at risk. Checks use the free GSTIN lookup (small daily quota), oldest first.</p>
        <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 720 }}>
          <thead><tr className="text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50 dark:bg-slate-700/40">
            {['Party', 'GSTIN', 'Type', 'Status', 'Changed', 'Last checked'].map((h) => <th key={h} className="px-3 py-2.5 text-left">{h}</th>)}
          </tr></thead>
          <tbody>{rows.slice(0, 500).map((r) => {
            const bad = r.confirmed && r.status && !['active', 'act'].includes(r.status.toLowerCase());
            return (
              <tr key={r.gstin} className="border-t border-slate-100 dark:border-slate-700">
                <td className="px-3 py-2 font-medium">{r.name || r.legal_name || '—'}</td>
                <td className="px-3 py-2 font-mono text-xs">{r.gstin}</td>
                <td className="px-3 py-2 capitalize text-slate-500">{r.kind}</td>
                <td className={`px-3 py-2 ${bad ? 'text-red-600 font-bold' : r.confirmed ? 'text-emerald-700' : 'text-slate-400'}`}>{r.status ? `${r.status}${r.confirmed ? '' : ' (unconfirmed)'}` : 'Not checked'}</td>
                <td className="px-3 py-2 text-xs">{r.previous_status && r.changed_at ? `${r.previous_status} → ${r.status}` : '—'}</td>
                <td className="px-3 py-2 text-xs text-slate-500">{r.checked_at ? r.checked_at.slice(0, 10) : '—'}</td>
              </tr>
            );
          })}</tbody>
        </table></div>
      </Card>
    </>
  );
}

/* ── tutorial ───────────────────────────────────────────────── */
const GUIDE_KEY = 'gst-einvoice-guide-dismissed';
function GuideBanner({ go }) {
  const [hidden, setHidden] = useState(() => { try { return localStorage.getItem(GUIDE_KEY) === '1'; } catch { return false; } });
  if (hidden) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border border-blue-200 bg-blue-50 dark:bg-blue-900/20 dark:border-blue-800">
      <div className="flex items-center gap-3 text-sm text-blue-900 dark:text-blue-200">
        <BookOpen className="h-5 w-5 flex-shrink-0" />
        <span><b>New to e-invoicing here?</b> The guide walks you through the one-time setup and the monthly steps — Excel to IRN in about 5 minutes per client.</span>
      </div>
      <div className="flex items-center gap-2">
        <Button className="h-8 bg-[#0D3B66] text-white gap-1.5" onClick={() => go?.('guide')}><BookOpen className="h-4 w-4" />Open guide</Button>
        <Button variant="ghost" className="h-8 px-2" title="Hide" onClick={() => { try { localStorage.setItem(GUIDE_KEY, '1'); } catch { /* ignore */ } setHidden(true); }}><X className="h-4 w-4" /></Button>
      </div>
    </div>
  );
}

const SETUP_STEPS = [
  { title: 'Check the client is enabled for e-invoicing',
    body: <>On <a href={`${PORTAL}`} target="_blank" rel="noreferrer" className="text-[#1F6FB2] underline">einvoice1.gst.gov.in</a> use <b>Search → e-Invoice Status of taxpayer</b> with the client's GSTIN. If the turnover has crossed ₹5 crore but it shows not enabled, use <b>Registration → e-Invoice Enablement</b>.</> },
  { title: 'Create the client\'s login on the e-invoice portal',
    body: <>Still on the portal: <b>Registration → e-Invoice</b>, enter the GSTIN and the OTP sent to the client's registered mobile, then set a username and password. This normal portal login is all you need — no GSP, no API user, no cost.</> },
  { title: 'Add the client here with full GST details',
    body: <>In <b>Clients</b>, the client needs its GSTIN, GST address, city and pincode — these become the supplier details on every e-invoice. Your own firm uses the company details from Master Data.</>, to: null },
  { title: 'Set the turnover band',
    body: <>On the <b>Invoices</b> tab pick the client, then set <b>Turnover (AATO)</b>. At ₹10 crore and above the portal refuses invoices older than 30 days, and the app warns you before that happens.</>, to: 'invoices', cta: 'Open Invoices' },
  { title: 'Load the party master once',
    body: <>The portal needs every buyer's address and pincode, which a GSTR-1 report does not carry. After the first upload, tick the buyers (or Pull all) and press <b>Pull</b> to fetch the registered name, address and pincode from the GSTIN registry — or import your billing software's party list. Saved parties are reused every month.</>, to: 'parties', cta: 'Open Party Master' },
];

const MONTH_STEPS = [
  { title: 'Bring the invoices in', where: 'In this app', to: 'create', cta: 'Open Create',
    body: <>Pick the client and upload the <b>GSTR-1 details report</b> from the billing software exactly as it is (.xls / .xlsx) — or our Excel template, or pull Finix sales invoices. B2B invoices and credit/debit notes are picked up; B2C is skipped because it is not e-invoiced. Uploading the same file again updates, never duplicates.</> },
  { title: 'Fix anything flagged', where: 'In this app', to: 'invoices', cta: 'Open Invoices',
    body: <>Every invoice is checked against the portal's rules first. Filter <b>Needs fixing</b> and open an invoice to see what is wrong. Missing buyer address or pincode? Fill it once on <b>Party Master</b> — every invoice for that buyer is fixed together.</> },
  { title: 'Download the JSON', where: 'In this app', to: 'invoices', cta: 'Open Invoices',
    body: <>Press <b>Download JSON for portal</b>. You get one file with all ready invoices of that client (the portal takes up to 2 MB — around 1,500 invoices). Those invoices move to <b>JSON downloaded</b>.</> },
  { title: 'Upload it on the e-invoice portal', where: 'On einvoice1.gst.gov.in',
    body: <>Log in with the client's username, password and captcha / OTP. Go to <b>E-Invoice → Bulk Upload</b>, choose the JSON file and press <b>Upload</b>. The portal generates the IRNs right away and shows a result for every invoice — success, or the error.</> },
  { title: 'Download the portal\'s result', where: 'On einvoice1.gst.gov.in',
    body: <>On that result screen press <b>Download Excel</b> and save the file. Don't close the screen before you have it.</> },
  { title: 'Import the result here', where: 'In this app', to: 'results', cta: 'Open Import Results',
    body: <>Upload that Excel on <b>Import Results</b>. Each invoice gets its IRN, Ack No, Ack Date and signed QR (Finix invoices print them too). Any the portal rejected are marked <b>Portal error</b> with the reason — fix them, download the JSON again (only those go in) and upload once more.</> },
];

const AFTER_STEPS = [
  { title: 'Wrong invoice? Cancel within 24 hours', to: 'invoices', cta: 'Open Invoices',
    body: <>Cancel the IRN on the portal (<b>E-Invoice → Cancel</b>) within 24 hours, then open the invoice here and press <b>Mark IRN cancelled</b>. After 24 hours the only fix is a credit note. An invoice with an IRN can't be edited.</> },
  { title: 'Watch the 30-day limit', to: 'tracker', cta: 'Open 30-Day Tracker',
    body: <>The tracker lists every invoice still without an IRN with its last reporting day, so month-end batches are never late.</> },
  { title: 'Check GSTR-1 before filing', to: 'gstr1', cta: 'Open GSTR-1 Check',
    body: <>E-invoices flow into GSTR-1 automatically. This check finds invoices in GSTR-1 without an IRN, e-invoices missing from GSTR-1, value differences and cancelled IRNs still in the return.</> },
  { title: 'Verify supplier e-invoices before ITC', to: 'verify', cta: 'Open Verify QR',
    body: <>Paste or upload the QR from a purchase bill to confirm it is a genuine signed e-invoice and matches what you booked.</> },
];

const FAQ = [
  ['Do I upload invoices one by one?', 'No. All ready invoices of a client go in one JSON file and one upload. The portal registers them together.'],
  ['What if I upload the same invoice twice?', 'The portal gives only one IRN per supplier GSTIN, document type and invoice number — a repeat is rejected as a duplicate, never registered twice.'],
  ['Why are B2C invoices missing?', 'E-invoicing applies to B2B supplies, exports and credit/debit notes to registered buyers. B2C sales are not reported to the e-invoice portal.'],
  ['The file has no unit / description — is that a problem?', 'Description is optional and left out. Goods need a GST unit code, so choose the unit (NOS, PCS, BOX…) when you upload; you can change it per invoice.'],
  ['How does Pull get buyer details?', 'In order: Cashfree (if set up), then GSTINCheck (if set up), then the GST portal\'s own Search Taxpayer — where you type the captcha for each remaining GSTIN. Complete answers are saved to the party master. Set the sources up on Party Master → "Where Pull looks".'],
  ['Do I need a GSP or any paid service?', 'No. This route uses only the free e-invoice portal with the client\'s own login. A GSP would only remove the manual upload step.'],
  ['Where do the IRN and QR show?', 'On each e-invoice here (with a downloadable QR image), on the Finix invoice PDF (IRN, Ack No, Ack Date), and in the Client GST Status board.'],
];

function StepCard({ n, title, where, body, to, cta, go }) {
  return (
    <div className="flex gap-4 p-4 border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800">
      <div className="h-8 w-8 flex-shrink-0 flex items-center justify-center bg-[#0D3B66] text-white text-sm font-bold">{n}</div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="font-bold text-slate-800 dark:text-slate-100">{title}</h4>
          {where && <span className={`text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 border ${where.startsWith('On ') ? 'bg-amber-50 text-amber-700 border-amber-200' : 'bg-blue-50 text-blue-700 border-blue-200'}`}>{where}</span>}
        </div>
        <p className="text-sm text-slate-600 dark:text-slate-300 mt-1 leading-relaxed">{body}</p>
        {to && <Button size="sm" variant="outline" className="mt-2 h-8 gap-1.5" onClick={() => go?.(to)}>{cta}<ArrowRight className="h-3.5 w-3.5" /></Button>}
      </div>
    </div>
  );
}

function GuideView({ go }) {
  const [open, setOpen] = useState(null);
  return (
    <div className="space-y-4">
      <Card title="How e-invoicing works here" icon={BookOpen}
        actions={<Button variant="outline" className="h-9 gap-1.5" onClick={() => window.open(PORTAL, '_blank', 'noopener,noreferrer')}><ExternalLink className="h-4 w-4" />Open e-invoice portal</Button>}>
        <div className="grid md:grid-cols-4 gap-0 border border-slate-200 dark:border-slate-700">
          {[['1', 'Upload GSTR-1 file', 'In this app'], ['2', 'Download one JSON', 'In this app'], ['3', 'Bulk Upload on portal', 'On the portal'], ['4', 'Import result → IRN & QR', 'In this app']].map(([n, t, w], i) => (
            <div key={n} className={`p-4 ${i < 3 ? 'md:border-r' : ''} border-b md:border-b-0 border-slate-200 dark:border-slate-700`}>
              <div className="text-2xl font-black text-[#1F6FB2]">{n}</div>
              <div className="font-semibold text-slate-800 dark:text-slate-100 mt-1">{t}</div>
              <div className="text-xs text-slate-500">{w}</div>
            </div>
          ))}
        </div>
        <p className="text-sm text-slate-600 dark:text-slate-300 mt-3">Free route, no GSP: the app prepares and checks everything, you do one upload per client on the government portal with the client's own login, and bring the result back. Same IRN, Ack and QR as any paid software.</p>
      </Card>

      <Card title="One-time setup for each client" icon={ShieldCheck}>
        <div className="space-y-2">{SETUP_STEPS.map((st, i) => <StepCard key={i} n={i + 1} {...st} go={go} />)}</div>
      </Card>

      <Card title="Every month (about 5 minutes per client)" icon={Clock}>
        <div className="space-y-2">{MONTH_STEPS.map((st, i) => <StepCard key={i} n={i + 1} {...st} go={go} />)}</div>
      </Card>

      <Card title="After the IRNs come back" icon={CheckCircle2}>
        <div className="grid md:grid-cols-2 gap-2">{AFTER_STEPS.map((st, i) => <StepCard key={i} n={i + 1} {...st} go={go} />)}</div>
      </Card>

      <Card title="Common questions" icon={Info}>
        <div className="divide-y divide-slate-100 dark:divide-slate-700 border border-slate-200 dark:border-slate-700">
          {FAQ.map(([qq, a], i) => (
            <div key={i}>
              <button className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left text-sm font-semibold text-slate-800 dark:text-slate-100 hover:bg-slate-50 dark:hover:bg-slate-700/40" onClick={() => setOpen(open === i ? null : i)}>
                {qq}<ChevronDown className={`h-4 w-4 flex-shrink-0 transition-transform ${open === i ? 'rotate-180' : ''}`} />
              </button>
              {open === i && <p className="px-4 pb-3 text-sm text-slate-600 dark:text-slate-300">{a}</p>}
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

/* ═══════════════════════ Client GST status board ═══════════════════════ */
export function GSTStatusBoard({ onOpen }) {
  const isDark = useDark();
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(async (manual = false) => {
    setBusy(true);
    try { setData((await api.get(`${API}/status-board`)).data); if (manual === true) toast.success('Status refreshed'); }
    catch (e) { toast.error(errText(e, 'Could not load')); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { load(); }, [load]);
  // pick up changes made in other tabs (a saved return, a new e-invoice) when the user comes back
  useEffect(() => {
    const onVisible = () => { if (document.visibilityState === 'visible') load(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [load]);
  const rows = useMemo(() => (data?.rows || []).filter((r) => !q || `${r.name} ${r.gstin}`.toLowerCase().includes(q.toLowerCase())), [data, q]);
  const sum = useMemo(() => (data?.rows || []).reduce((a, r) => ({
    pending: a.pending + r.einvoice.pending, failed: a.failed + r.einvoice.failed, overdue: a.overdue + r.einvoice.overdue,
    gstr9: a.gstr9 + (r.gstr9 && r.gstr9.status !== 'Filed' ? 1 : 0),
  }), { pending: 0, failed: 0, overdue: 0, gstr9: 0 }), [data]);
  return (
    <div className="space-y-4">
      {data && <PageStatCards stats={[
        { label: 'Clients & companies', value: data.rows.length, color: '#0D3B66' },
        { label: 'E-invoices pending', value: sum.pending, color: '#1F6FB2' },
        { label: 'E-invoice errors / overdue', value: sum.failed + sum.overdue, color: '#dc2626' },
        { label: `GSTR-9 open (FY ${data.gstr9_fy || data.fy})`, value: sum.gstr9, color: '#d97706' },
      ]} />}
      <Card title={`GST status — FY ${data?.fy || ''}`} icon={ListChecks}
        actions={<><input className={inputCls} placeholder="Search client…" value={q} onChange={(e) => setQ(e.target.value)} /><Button variant="outline" className="h-9 gap-1.5" disabled={busy} onClick={() => load(true)}><RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} />Refresh</Button></>}>
        {!data ? <Loader2 className="h-5 w-5 animate-spin text-blue-500" /> : (
          <div className="overflow-x-auto -mx-4"><table className="w-full text-sm" style={{ minWidth: 860 }}>
            <thead><tr className={`text-[10px] uppercase tracking-wider font-bold ${isDark ? 'text-slate-400 bg-slate-700/40' : 'text-slate-500 bg-slate-50'}`}>
              {['Client', 'GSTIN status', 'E-invoice (IRN / pending / errors)', 'Last 2B reconciliation', 'GSTR-9 / 9C'].map((h) => <th key={h} className="px-3 py-2.5 text-left">{h}</th>)}
            </tr></thead>
            <tbody>{rows.map((r) => {
              const e = r.einvoice;
              const badG = r.gstin_status && !['active', 'act'].includes(r.gstin_status.toLowerCase());
              return (
                <tr key={r.gstin} className={`border-t ${isDark ? 'border-slate-700' : 'border-slate-100'}`}>
                  <td className="px-3 py-2.5"><div className="font-semibold">{r.name}{r.own && <span className="ml-2 text-[10px] px-1.5 py-0.5 bg-blue-50 text-blue-700 border border-blue-200">Own</span>}</div><div className="text-[11px] font-mono text-slate-400">{r.gstin}</div></td>
                  <td className={`px-3 py-2.5 ${badG ? 'text-red-600 font-bold' : 'text-slate-600'}`}>{r.gstin_status || '—'}</td>
                  <td className="px-3 py-2.5">
                    <button className="text-left hover:underline" onClick={() => onOpen?.('einvoice', r)}>
                      <span className="text-emerald-700 font-semibold">{e.registered}</span> / <span className="text-blue-700 font-semibold">{e.pending}</span> / <span className={`${e.failed || e.overdue ? 'text-red-600 font-bold' : 'text-slate-500'}`}>{e.failed + e.overdue}</span>
                      {e.overdue > 0 && <div className="text-[11px] text-red-600">{e.overdue} past 30 days</div>}
                    </button>
                  </td>
                  <td className="px-3 py-2.5">{r.reco_2b ? <><div>{r.reco_2b.period}</div><div className="text-[11px] text-slate-400">{String(r.reco_2b.at || '').slice(0, 10)}</div></> : <span className="text-slate-400">Not done</span>}</td>
                  <td className="px-3 py-2.5">{r.gstr9 ? <button className="hover:underline" onClick={() => onOpen?.('gstr9', r)}><span className={r.gstr9.status === 'Filed' ? 'text-emerald-700 font-semibold' : 'text-amber-700 font-semibold'}>{r.gstr9.status}</span></button> : <span className="text-slate-400">Not started</span>}</td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
      </Card>
    </div>
  );
}
