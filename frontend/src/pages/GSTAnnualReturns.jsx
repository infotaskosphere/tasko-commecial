/**
 * GSTAnnualReturns — GSTR-9 (annual return) and GSTR-9C (reconciliation statement) inside GST Sphere.
 *
 * One workspace per GSTIN + financial year, worked through six steps:
 *   1 Setup → 2 Upload → 3 AI Recon → 4 GSTR-9 Review → 5 GSTR-9C & Reasons → 6 Risk & Export
 *
 * Everything is computed on the server (/api/gst-annual); this screen only shows the figures, takes reviewer
 * overrides (each one goes to the audit trail) and downloads the JSON / Excel working papers.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { saveAs } from 'file-saver';
import { motion } from 'framer-motion';
import { toast } from 'sonner';
import {
  AlertTriangle, ArrowLeft, BookOpen, Bot, Calculator, CheckCircle2, ChevronRight, ClipboardList, Download, Eye,
  FileJson, FileSpreadsheet, FileText, Globe, History, Layers, Link2, Loader2, Lock, Plus, RefreshCw, RotateCcw,
  Search, Send, Settings2, ShieldAlert, ShieldCheck, Sparkles, Trash2, Upload, User, X, Inbox, Zap,
} from 'lucide-react';
import api from '@/lib/api';
import PullIcon from '@/components/icons/PullIcon';
import { pullGstinDetails, partyAddress } from '@/lib/gstinPull';
import VendorFollowup from './GSTVendorFollowup.jsx';
import AnnualBulk from './GSTAnnualBulk.jsx';
import { GspFetch } from './GSTPortalConnect.jsx';
import { oneByOne, whatFailed } from '@/lib/oneByOne';
import { sendWhenBack } from '@/lib/serverWait';

/* ── formatting ─────────────────────────────────────────────────────────── */

const n2 = (v) => Number(v || 0);
const fmt = (v, dp = 2) => {
  const n = n2(v);
  if (Math.abs(n) < 0.005) return '–';
  return n.toLocaleString('en-IN', { minimumFractionDigits: dp, maximumFractionDigits: dp });
};
const fmt0 = (v) => fmt(v, 0);
const crore = (v) => {
  const n = n2(v);
  const sign = n < -0.5 ? '−' : '';
  const a = Math.abs(n);
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)} L`;
  return `${sign}₹${fmt0(a)}`;
};
const rupee = (v, dp = 0) => (n2(v) < -0.005 ? `−₹${fmt(-n2(v), dp)}` : `₹${fmt(v, dp)}`);
const compact = { minHeight: 0, height: 28 };
const TAX = ['iamt', 'camt', 'samt', 'csamt'];
const taxOf = (o) => TAX.reduce((s, k) => s + n2(o?.[k]), 0);
const period = (p) => (p && p.length === 6 ? `${p.slice(0, 2)}/${p.slice(2)}` : p || '');
const when = (iso) => { try { return new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }); } catch { return iso; } };
/** Files for one return, sent one after the other. A file that arrived before the server restarted is known again. */
async function sendToReturn(rid, files, hint, unit, onStep) {
  const { results, failed } = await oneByOne(files, async (f) => {
    const fd = new FormData();
    fd.append('files', f);
    fd.append('doc_type', hint || '');
    if (unit) fd.append('unit', unit);
    const send = () => api.post(`/gst-annual/returns/${rid}/upload`, fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 600000 });
    return (await sendWhenBack(send)).data.documents || [];
  }, onStep);
  return { docs: results.flat(), failed };
}

const errText = (e, fallback) => {
  const d = e?.response?.data?.detail;
  if (typeof d === 'string') return d;
  if (d?.message) return d.message;
  return fallback;
};

const fyOptions = () => {
  const now = new Date();
  const end = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1; // FY that ended most recently
  return Array.from({ length: 6 }, (_, i) => {
    const s = end - i;
    return `${s - 1}-${String(s).slice(2)}`;
  });
};

const G9_PARTS = [
  { id: 'II', label: 'Pt II · Outward', tables: ['4', '5'] },
  { id: 'III', label: 'Pt III · ITC', tables: ['6', '7', '8'] },
  { id: 'IV', label: 'Pt IV · Tax paid', tables: ['9'] },
  { id: 'V', label: 'Pt V · Next-year', tables: ['10', '11', '12', '13', '14'] },
  { id: 'VI', label: 'Pt VI · Other', tables: ['15', '16'] },
  { id: 'HSN', label: 'HSN 17 / 18', tables: [] },
];
const G9_TITLES = {
  4: 'Table 4 — Outward supplies on which tax is payable', 5: 'Table 5 — Outward supplies on which tax is not payable',
  6: 'Table 6 — ITC availed', 7: 'Table 7 — ITC reversed and ineligible', 8: 'Table 8 — Other ITC information (GSTR-2B)',
  9: 'Table 9 — Tax paid', 10: 'Tables 10 / 11 — Supplies and credit notes of the year declared next year', 11: 'Table 11',
  12: 'Table 12 — ITC of the year reversed next year', 13: 'Table 13 — ITC of the year availed next year',
  14: 'Table 14 — Differential tax paid', 15: 'Table 15 — Demands and refunds', 16: 'Table 16 — Composition, deemed supply, goods on approval',
};
const G9C_TABLES = [
  { id: '5', label: 'Table 5 · Turnover', reason: '6', diffRow: '5R' },
  { id: '7', label: 'Table 7 · Taxable turnover', reason: '8', diffRow: '7G' },
  { id: '9', label: 'Table 9 · Tax paid', reason: '10', diffRow: '9R' },
  { id: '11', label: 'Table 11 · Additional liability', reason: null },
  { id: '12', label: 'Table 12 · ITC', reason: '13', diffRow: '12F' },
  { id: '14', label: 'Table 14 · ITC on expenses', reason: '15', diffRow: '14T' },
];
const REASON_TABLES = { 6: 'Reasons for un-reconciled turnover (5R)', 8: 'Reasons for un-reconciled taxable turnover (7G)',
  10: 'Reasons for un-paid tax (9R)', 13: 'Reasons for un-reconciled ITC (12F)', 15: 'Reasons for un-reconciled ITC on expenses (14T)' };
const SEV = {
  High: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/10 dark:text-rose-300 dark:border-rose-500/30',
  Medium: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-500/10 dark:text-amber-300 dark:border-amber-500/30',
  Low: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/10 dark:text-sky-300 dark:border-sky-500/30',
};
const SEV_POINTS = { High: 25, Medium: 10, Low: 3 };
const STATUS_STYLE = {
  matched: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300',
  mismatch: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300',
  books_only: 'bg-violet-50 text-violet-700 dark:bg-violet-500/10 dark:text-violet-300',
  portal_only: 'bg-sky-50 text-sky-700 dark:bg-sky-500/10 dark:text-sky-300',
};
const STATUS_LABEL = { matched: 'Matched', mismatch: 'Mismatch', books_only: 'Books only', portal_only: 'Portal only' };
const ITC_LABEL = { ip: 'Inputs', cg: 'Capital goods', is: 'Input services' };
const DOC_TYPES = [
  ['', 'Detect automatically'], ['GSTR1_JSON', 'GSTR-1 (JSON / PDF)'], ['GSTR3B_JSON', 'GSTR-3B (JSON / PDF)'], ['GSTR2B_JSON', 'GSTR-2B JSON'],
  ['GSTR2B_EXCEL', 'GSTR-2B Excel'], ['SALES_REGISTER', 'Sales register'], ['PURCHASE_REGISTER', 'Purchase register'],
  ['TRIAL_BALANCE', 'Trial balance'], ['FIXED_ASSET_REGISTER', 'Fixed asset register'], ['AUDITED_FINANCIALS_PDF', 'Audited financials (PDF)'],
  ['SYS_GSTR9_JSON', 'System-computed GSTR-9 JSON'],
];

/* ── small building blocks ─────────────────────────────────────────────── */

const card = 'bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
const btnPrimary = `${btn} bg-indigo-600 hover:bg-indigo-700 text-white shadow-sm`;
const btnGhost = `${btn} border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`;
const input = 'w-full px-3 py-2 text-sm rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40';
const th = 'px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 text-left whitespace-nowrap';
const td = 'px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200 whitespace-nowrap';
const num = 'text-right tabular-nums';

function Kpi({ label, value, sub, tone = 'slate', icon: Icon }) {
  const tones = {
    slate: 'text-slate-800 dark:text-slate-100', emerald: 'text-emerald-600 dark:text-emerald-400',
    amber: 'text-amber-600 dark:text-amber-400', rose: 'text-rose-600 dark:text-rose-400', indigo: 'text-indigo-600 dark:text-indigo-400',
    sky: 'text-sky-600 dark:text-sky-400', violet: 'text-violet-600 dark:text-violet-400',
  };
  return (
    <div className={`${card} px-4 py-3`}>
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
        {Icon && <Icon className="h-3 w-3" />}{label}
      </div>
      <div className={`mt-1 text-lg font-bold tabular-nums ${tones[tone]}`}>{value}</div>
      {sub && <div className="text-[11px] text-slate-400 mt-0.5">{sub}</div>}
    </div>
  );
}

function Modal({ open, onClose, title, children, wide, footer }) {
  useEscape(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={onClose}>
      <div className={`${card} w-full ${wide ? 'max-w-4xl' : 'max-w-lg'} max-h-[85vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-100 dark:border-slate-700">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-700"><X className="h-4 w-4 text-slate-400" /></button>
        </div>
        <div className="p-5 overflow-auto">{children}</div>
        {footer && <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-700 flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  );
}

function useEscape(open, onClose) {
  useEffect(() => {
    if (!open) return undefined;
    const h = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [open, onClose]);
}

function Drawer({ open, onClose, title, subtitle, children }) {
  useEscape(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[1000] flex justify-end bg-black/30" onMouseDown={onClose}>
      <div className="h-full w-full max-w-5xl bg-white dark:bg-slate-900 shadow-2xl flex flex-col" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-700">
          <div>
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</h3>
            {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800"><X className="h-4 w-4 text-slate-400" /></button>
        </div>
        <div className="flex-1 overflow-auto p-5">{children}</div>
      </div>
    </div>
  );
}

function Confirm({ open, title, body, confirmLabel, danger, onConfirm, onClose, busy }) {
  return (
    <Modal open={open} onClose={onClose} title={title} footer={<>
      <button className={btnGhost} onClick={onClose}>Cancel</button>
      <button className={`${btn} ${danger ? 'bg-rose-600 hover:bg-rose-700' : 'bg-indigo-600 hover:bg-indigo-700'} text-white`} disabled={busy} onClick={onConfirm}>
        {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}{confirmLabel}
      </button>
    </>}>
      <div className="text-sm text-slate-600 dark:text-slate-300 space-y-2">{body}</div>
    </Modal>
  );
}

const Pill = ({ children, className = '' }) => (
  <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold border border-transparent ${className}`}>{children}</span>
);

async function download(url, fallbackName) {
  const res = await api.get(url, { responseType: 'blob' });
  const cd = res.headers?.['content-disposition'] || '';
  const m = cd.match(/filename="?([^"]+)"?/);
  saveAs(res.data, m ? m[1] : fallbackName);
}

async function blobError(e) {
  const data = e?.response?.data;
  if (data instanceof Blob) {
    try { return JSON.parse(await data.text()); } catch { return null; }
  }
  return data || null;
}

/* ════════════════════════════════════════════════════════════════════════
   Entry: New (form, like "New Reconciliation") · History · Results
════════════════════════════════════════════════════════════════════════ */

const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

const UPLOAD_GROUPS = [
  {
    id: 'portal', title: 'Returns from the GST portal', tone: 'sky', icon: Globe,
    sub: 'Returns Dashboard → select month → Download JSON or PDF. Drop all months at once, or one ZIP / RAR per return.',
    items: [
      { key: 'g1', type: 'GSTR1_JSON', label: 'GSTR-1', hint: '12 months — JSON or PDF (+ Apr–Oct of next year for amendments)', accept: '.json,.pdf,.zip,.rar,.7z', expect: ['GSTR1_JSON'], required: true },
      { key: 'g3b', type: 'GSTR3B_JSON', label: 'GSTR-3B', hint: '12 months — JSON or PDF', accept: '.json,.pdf,.zip,.rar,.7z', expect: ['GSTR3B_JSON'], required: true },
      { key: 'g2b', type: 'GSTR2B_JSON', label: 'GSTR-2B', hint: 'JSON or Excel, 12 months (+ Apr–Oct next year for Tables 8A / 13)', accept: '.json,.xlsx,.xls,.zip,.rar,.7z', expect: ['GSTR2B_JSON', 'GSTR2B_EXCEL'] },
    ],
  },
  {
    id: 'books', title: 'Books of account', tone: 'violet', icon: BookOpen,
    sub: 'Invoice-wise registers from Tally, Busy, Marg or any ERP (.xlsx / .csv). Returns can be in the registers (as Sales Return / Credit Note vouchers) or uploaded separately.',
    items: [
      { key: 'sales', type: 'SALES_REGISTER', label: 'Sales register', hint: 'Invoice no, date, GSTIN, taxable value, tax, HSN', accept: '.xlsx,.xls,.xlsm,.csv,.zip,.rar,.7z', expect: ['SALES_REGISTER'] },
      { key: 'purch', type: 'PURCHASE_REGISTER', label: 'Purchase register', hint: 'Add payment date / outstanding for the Rule 37 test', accept: '.xlsx,.xls,.xlsm,.csv,.zip,.rar,.7z', expect: ['PURCHASE_REGISTER'] },
      { key: 'sret', type: 'SALES_RETURN_REGISTER', label: 'Sales returns / credit notes', hint: 'Goods returned by customers and credit notes issued — reduce outward supplies (Tables 4I / 5H)', accept: '.xlsx,.xls,.xlsm,.csv,.zip,.rar,.7z', expect: ['SALES_RETURN_REGISTER'] },
      { key: 'pret', type: 'PURCHASE_RETURN_REGISTER', label: 'Purchase returns / debit notes', hint: 'Goods returned to suppliers — reduce ITC (Table 6 / 7)', accept: '.xlsx,.xls,.xlsm,.csv,.zip,.rar,.7z', expect: ['PURCHASE_RETURN_REGISTER'] },
    ],
  },
  {
    id: 'fin', title: 'Financials (for GSTR-9C)', tone: 'emerald', icon: FileText,
    sub: 'Trial balance and audited statements are required — GSTR-9C turnover (Table 5A) is read from them.',
    items: [
      { key: 'tb', type: 'TRIAL_BALANCE', label: 'Trial balance', hint: 'Year-end closing trial balance — Excel, CSV or PDF from Tally, Busy, Marg', accept: '.xlsx,.xls,.xlsm,.csv,.pdf', expect: ['TRIAL_BALANCE'], required: true, unit: true },
      { key: 'far', type: 'FIXED_ASSET_REGISTER', label: 'Fixed asset register', hint: 'Identifies capital-goods ITC (Table 6B)', accept: '.xlsx,.xls,.xlsm,.csv', expect: ['FIXED_ASSET_REGISTER'], unit: true },
      { key: 'fs', type: 'AUDITED_FINANCIALS_PDF', label: 'Audited financial statements', hint: 'PDF — figures in ₹, hundreds, thousands, lakhs or crores are read correctly', accept: '.pdf', expect: ['AUDITED_FINANCIALS_PDF'], required: true, unit: true },
    ],
  },
];
const ZONE_TONE = {
  sky: { ring: 'border-sky-400 bg-sky-50/70 dark:bg-sky-500/10', icon: 'text-sky-600 bg-sky-100 dark:bg-sky-500/20 dark:text-sky-300', chip: 'bg-sky-100 text-sky-700 dark:bg-sky-500/20 dark:text-sky-200', bar: 'bg-sky-500' },
  violet: { ring: 'border-violet-400 bg-violet-50/70 dark:bg-violet-500/10', icon: 'text-violet-600 bg-violet-100 dark:bg-violet-500/20 dark:text-violet-300', chip: 'bg-violet-100 text-violet-700 dark:bg-violet-500/20 dark:text-violet-200', bar: 'bg-violet-500' },
  emerald: { ring: 'border-emerald-400 bg-emerald-50/70 dark:bg-emerald-500/10', icon: 'text-emerald-600 bg-emerald-100 dark:bg-emerald-500/20 dark:text-emerald-300', chip: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-200', bar: 'bg-emerald-500' },
  slate: { ring: 'border-indigo-400 bg-indigo-50/60 dark:bg-indigo-500/10', icon: 'text-indigo-600 bg-indigo-100 dark:bg-indigo-500/20 dark:text-indigo-300', chip: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200', bar: 'bg-indigo-500' },
};
const UNIT_OPTIONS = [['', 'Detect from file'], ['rupees', 'Rupees'], ['hundreds', 'Hundreds'], ['thousands', 'Thousands'], ['lakhs', 'Lakhs'], ['crores', 'Crores']];
const DEFAULT_SETTINGS = { tolerance: 1, fuzzy: true, auto_ai: true, auto_reasons: true };

export default function GSTAnnualReturns({ focus = 'gstr9', view = 'new', onViewChange, clients = [], ClientSelector, lookupGstin, onOpenConnect }) {
  const [openId, setOpenId] = useState(() => {
    const url = new URL(window.location.href);
    const id = url.searchParams.get('return');
    if (id) { url.searchParams.delete('return'); window.history.replaceState(null, '', url.toString()); }
    return id || null;
  });
  const [from, setFrom] = useState('history');
  const open = (id, origin = 'history') => { setFrom(origin); setOpenId(id); if (origin !== 'bulk') onViewChange?.('history'); };
  if (openId) {
    return (
      <ReturnResults rid={openId} focus={focus} onOpenConnect={onOpenConnect} backLabel={from === 'bulk' ? 'Bulk board' : 'History'}
        onBack={() => { setOpenId(null); onViewChange?.(from); }}
        onNew={() => { setOpenId(null); onViewChange?.('new'); }}
        onDeleted={() => { setOpenId(null); onViewChange?.(from); }} />
    );
  }
  if (view === 'bulk') return <AnnualBulk clients={clients} onOpenReturn={(id) => open(id, 'bulk')} onOpenConnect={onOpenConnect} />;
  if (view === 'history') return <ReturnHistory focus={focus} onOpen={open} onNew={() => onViewChange?.('new')} />;
  return <NewAnnualReturn focus={focus} clients={clients} ClientSelector={ClientSelector} lookupGstin={lookupGstin} onDone={open} onOpenConnect={onOpenConnect} />;
}

/* ── shared section header (numbered, like a guided form) ─────────────── */

function Section({ n, title, sub, right, children, done }) {
  return (
    <section className="py-6 first:pt-0 border-b last:border-b-0 border-slate-100 dark:border-slate-700/70">
      <div className="flex items-start gap-3 mb-4">
        <span className={`h-7 w-7 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 ${done
          ? 'bg-emerald-500 text-white' : 'bg-slate-900 text-white dark:bg-white dark:text-slate-900'}`}>{done ? <CheckCircle2 className="h-4 w-4" /> : n}</span>
        <div className="flex-1 min-w-0">
          <h3 className="text-[15px] font-semibold text-slate-900 dark:text-white leading-7">{title}</h3>
          {sub && <p className="text-xs text-slate-500 dark:text-slate-400 -mt-0.5">{sub}</p>}
        </div>
        {right}
      </div>
      <div className="tablet:pl-10">{children}</div>
    </section>
  );
}

function Toggle({ checked, onChange, label, sub }) {
  return (
    <label className="flex items-start gap-3 cursor-pointer select-none">
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={`mt-0.5 relative inline-flex h-5 w-9 flex-shrink-0 rounded-full transition-colors ${checked ? 'bg-indigo-600' : 'bg-slate-300 dark:bg-slate-600'}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${checked ? 'left-[18px]' : 'left-0.5'}`} />
      </button>
      <span>
        <span className="block text-sm font-medium text-slate-800 dark:text-slate-100">{label}</span>
        {sub && <span className="block text-xs text-slate-500 dark:text-slate-400">{sub}</span>}
      </span>
    </label>
  );
}

function MultiDropZone({ item, tone, files, onAdd, onRemove, unit, onUnit }) {
  const ref = useRef(null);
  const [drag, setDrag] = useState(false);
  const t = ZONE_TONE[tone];
  const has = files.length > 0;
  const size = files.reduce((s, f) => s + f.size, 0);
  return (
    <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
      onDrop={(e) => { e.preventDefault(); setDrag(false); onAdd([...e.dataTransfer.files]); }}
      onClick={() => ref.current?.click()}
      className={`group relative rounded-xl border-2 border-dashed p-4 cursor-pointer transition-all ${has || drag ? t.ring
        : 'border-slate-200 dark:border-slate-600 bg-slate-50/60 dark:bg-slate-900/30 hover:border-slate-300 hover:bg-white dark:hover:bg-slate-800'}`}>
      <input ref={ref} type="file" multiple accept={item.accept} className="hidden" onChange={(e) => { onAdd([...e.target.files]); e.target.value = ''; }} />
      <div className="flex items-start gap-3">
        <div className={`h-9 w-9 rounded-lg flex items-center justify-center flex-shrink-0 ${has ? t.icon : 'bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-600 text-slate-400'}`}>
          {has ? <CheckCircle2 className="h-4.5 w-4.5" /> : <Upload className="h-4 w-4" />}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-semibold text-slate-800 dark:text-slate-100">{item.label}</span>
            {item.required && <span className="text-[10px] font-semibold text-rose-500">required</span>}
            {has && <span className={`ml-auto text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${t.chip}`}>{files.length} file{files.length > 1 ? 's' : ''} · {(size / 1024 / 1024).toFixed(1)} MB</span>}
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 leading-snug">{item.hint}</p>
        </div>
      </div>
      {has && (
        <div className="mt-3 flex flex-wrap gap-1" onClick={(e) => e.stopPropagation()}>
          {files.slice(0, 8).map((f, i) => (
            <span key={`${f.name}-${i}`} className="inline-flex items-center gap-1 max-w-[180px] text-[10px] px-1.5 py-0.5 rounded bg-white/80 dark:bg-slate-800 border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300">
              <span className="truncate">{f.name}</span>
              <button onClick={() => onRemove(i)} className="hover:text-rose-500"><X className="h-3 w-3" /></button>
            </span>
          ))}
          {files.length > 8 && <span className="text-[10px] text-slate-400 self-center">+{files.length - 8} more</span>}
        </div>
      )}
      {item.unit && onUnit && (
        <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500" onClick={(e) => e.stopPropagation()}>
          <span>Amounts are in</span>
          <select value={unit || ''} onChange={(e) => onUnit(e.target.value)}
            className="text-[11px] px-2 py-1 rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200">
            {UNIT_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
      )}
    </div>
  );
}

function NewAnnualReturn({ focus, clients, ClientSelector, lookupGstin, onDone, onOpenConnect }) {
  const fys = useMemo(fyOptions, []);
  const [client, setClient] = useState(null);
  const [co, setCo] = useState({ legal_name: '', gstin: '', pan: '', address: '', phone: '', email: '', fy: fys[0], aggregate_turnover: '', registration_type: 'Regular' });
  const [files, setFiles] = useState({});
  const [bulk, setBulk] = useState([]);
  const [units, setUnits] = useState({});
  const [settings, setSettings] = useState(DEFAULT_SETTINGS);
  const [showSettings, setShowSettings] = useState(false);
  const [lookup, setLookup] = useState('');
  const [run, setRun] = useState(null); // { steps:[{label,state,detail}], error }
  const timer = useRef(null);

  const gstinOk = GSTIN_RE.test((co.gstin || '').trim().toUpperCase());
  const set = (k, v) => setCo((c) => ({ ...c, [k]: v }));
  const fetchGstin = useCallback(async (g) => {
    if (!lookupGstin || !GSTIN_RE.test(g)) return;
    setLookup('busy');
    try {
      const r = await lookupGstin(g);
      setCo((c) => ({ ...c, legal_name: c.legal_name || r.legalName || r.tradeName || '', pan: c.pan || r.pan || g.slice(2, 12), address: c.address || r.address || '' }));
      setLookup(r.legalName || r.tradeName ? 'ok' : 'valid');
    } catch { setLookup(''); }
  }, [lookupGstin]);
  // Pull: registered legal name + full address from Cashfree → GSTINCheck → GST portal (captcha), like Party Master.
  const [pulling, setPulling] = useState(false);
  const pullGstin = async (e) => {
    e?.preventDefault();
    const g = (co.gstin || '').trim().toUpperCase();
    setPulling(true);
    try {
      const res = await pullGstinDetails(g);
      if (!res?.party) { toast.info('No details found for this GSTIN.'); return; }
      const p = res.party;
      const address = partyAddress(p);
      setCo((c) => ({ ...c, legal_name: p.lgl_nm || p.trd_nm || c.legal_name, pan: c.pan || g.slice(2, 12), address: address || c.address }));
      setLookup('ok');
      toast.success(`Pulled ${p.lgl_nm || p.trd_nm || g}${address ? ' with address' : ''}`);
    } catch (err) {
      toast.error(err.message);
    } finally {
      setPulling(false);
    }
  };
  const setGstin = (v) => {
    const g = v.toUpperCase().replace(/\s/g, '');
    set('gstin', g);
    setLookup('');
    clearTimeout(timer.current);
    if (GSTIN_RE.test(g)) timer.current = setTimeout(() => fetchGstin(g), 500);
  };
  const pickClient = (c) => {
    setClient(c);
    if (!c) return;
    const g = (c.gstin || '').toUpperCase();
    setCo((p) => ({ ...p, legal_name: c.company_name || p.legal_name, gstin: g || p.gstin, pan: c.pan || p.pan,
      address: [c.address, c.city, c.state].filter(Boolean).join(', ') || p.address,
      phone: c.phone || c.contact_persons?.[0]?.phone || p.phone, email: c.email || c.contact_persons?.[0]?.email || p.email }));
    if (GSTIN_RE.test(g)) setLookup('ok');
  };
  const addFiles = (key, list) => setFiles((f) => ({ ...f, [key]: [...(f[key] || []), ...list] }));
  const removeFile = (key, i) => setFiles((f) => ({ ...f, [key]: (f[key] || []).filter((_, j) => j !== i) }));

  const totalFiles = Object.values(files).reduce((s, l) => s + l.length, 0) + bulk.length;
  const hasCore = (files.g1?.length && files.g3b?.length) || bulk.length > 0;
  // the trial balance and the audited statements are compulsory (a ZIP / mixed upload may carry them)
  const missingFin = bulk.length === 0 ? [!files.tb?.length && 'Trial balance', !files.fs?.length && 'Audited financial statements'].filter(Boolean) : [];
  const steps = [
    { label: 'Taxpayer', done: gstinOk && !!co.fy },
    { label: 'Documents', done: totalFiles > 0 },
    { label: 'Settings', done: true },
    { label: focus === 'gstr9c' ? 'Generate 9 & 9C' : 'Generate', done: false },
  ];

  const generate = async () => {
    const plan = [
      { id: 'ws', label: 'Creating workspace' },
      ...UPLOAD_GROUPS.flatMap((g) => g.items).filter((it) => files[it.key]?.length).map((it) => ({ id: it.key, label: `Reading ${it.label} (${files[it.key].length})`, item: it })),
      ...(bulk.length ? [{ id: 'bulk', label: `Reading archives / mixed files (${bulk.length})` }] : []),
      { id: 'recon', label: 'Reconciling books with GSTR-1, 3B and 2B' },
      ...(settings.auto_ai ? [{ id: 'ai', label: 'Classifying uncertain ITC lines with AI' }] : []),
      ...(settings.auto_reasons ? [{ id: 'reasons', label: 'Drafting GSTR-9C reasons' }] : []),
      { id: 'done', label: 'Building GSTR-9, GSTR-9C and risk checks' },
    ];
    const state = { steps: plan.map((p) => ({ ...p, state: 'todo', detail: '' })), error: null };
    const upd = (id, patch) => { state.steps = state.steps.map((s) => (s.id === id ? { ...s, ...patch } : s)); setRun({ ...state }); };
    setRun({ ...state });
    let rid;
    try {
      upd('ws', { state: 'run' });
      const body = { ...co, gstin: co.gstin.trim().toUpperCase(), aggregate_turnover: n2(co.aggregate_turnover), client_id: client?.id || null, settings };
      try {
        rid = (await api.post('/gst-annual/returns', body)).data.id;
        upd('ws', { state: 'ok' });
      } catch (e) {
        const ex = e?.response?.status === 409 ? e.response.data?.detail?.existing_id : null;
        if (!ex) throw e;
        rid = ex;
        const { gstin, fy, ...rest } = body; // eslint-disable-line no-unused-vars
        await api.patch(`/gst-annual/returns/${rid}`, rest);
        upd('ws', { state: 'ok', detail: 'A workspace for this GSTIN and year already existed — new files are added to it' });
      }
      const send = async (id, list, hint, expect, unit) => {
        upd(id, { state: 'run' });
        const { docs, failed } = await sendToReturn(rid, list, hint, unit, (n, total, name) => upd(id, { detail: total > 1 ? `File ${n} of ${total}: ${name}` : '' }));
        const unknown = docs.filter((d) => d.doc_type === 'UNKNOWN').length;
        const other = expect ? docs.filter((d) => d.doc_type !== 'UNKNOWN' && !expect.includes(d.doc_type)) : [];
        const dup = docs.filter((d) => d.duplicate).length;
        const bits = [`${docs.length - unknown} recognised`];
        if (failed.length) bits.push(`not read: ${whatFailed(failed, (e) => errText(e, 'upload failed'))}`);
        if (dup) bits.push(`${dup} already uploaded`);
        if (other.length) bits.push(`${other.length} looked like ${[...new Set(other.map((d) => d.label || d.doc_type))].join(', ')} and were filed as that`);
        if (unknown) bits.push(`${unknown} not recognised`);
        // read-back: the unit used and the headline figure, so a wrong unit is seen at once
        const inr = (v) => `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
        docs.forEach((d) => {
          const m = d.meta || {};
          if (d.doc_type === 'TRIAL_BALANCE') bits.push(`unit: ${m.unit_source || 'rupees'}${m.sales != null ? ` · sales read ${inr(m.sales)}` : ''}`);
          if (d.doc_type === 'AUDITED_FINANCIALS_PDF') {
            const rev = m.figures?.revenue_from_operations;
            bits.push(`unit: ${m.multiplier && m.multiplier !== 1 ? `×${m.multiplier} applied` : 'rupees'}${rev != null ? ` · revenue read ${inr(rev)}` : ''}`);
          }
        });
        const warn = docs.flatMap((d) => d.warnings || []).filter((w) => !/already uploaded/i.test(w));
        if (warn.length) bits.push(warn[0]);
        upd(id, { state: unknown || warn.length || failed.length ? 'warn' : 'ok', detail: bits.join(' · ') });
      };
      for (const s of plan.filter((p) => p.item)) await send(s.id, files[s.item.key], s.item.type, s.item.expect, units[s.item.key]);
      if (bulk.length) await send('bulk', bulk, '', null);
      upd('recon', { state: 'run' });
      let data = (await api.get(`/gst-annual/returns/${rid}/compute`)).data;
      upd('recon', { state: 'ok', detail: `Sales ${data.outward.counts.matched.count}/${data.outward.total_rows} matched · purchases ${data.inward.counts.matched.count}/${data.inward.total_rows} matched` });
      if (settings.auto_ai) {
        upd('ai', { state: 'run' });
        try {
          const r = (await api.post(`/gst-annual/returns/${rid}/ai/classify`)).data;
          upd('ai', { state: 'ok', detail: `${r.classified || 0} line(s) classified` });
        } catch (e) { upd('ai', { state: 'warn', detail: errText(e, 'AI not available — rule-based classification kept') }); }
      }
      if (settings.auto_reasons) {
        upd('reasons', { state: 'run' });
        data = (await api.get(`/gst-annual/returns/${rid}/compute`)).data;
        // draft where there are no reasons yet, and redraft auto-drafted reasons that no longer add up to the difference
        // (figures change once registers are read); reasons the reviewer wrote are kept and flagged by validation instead
        const diffOf = (t) => (t.diffRow === '9R'
          ? ['iamt', 'camt', 'samt', 'csamt'].reduce((s, c) => s + n2(((data.gstr9c || []).find((x) => x.id === '9R')?.final || {})[c]), 0)
          : sumFinal(data.gstr9c, t.diffRow));
        const stale = (t) => {
          const given = data.reasons?.[t.reason] || [];
          if (!given.length) return true;
          const auto = given.every((x) => x.source === 'rule' || x.source === 'ai');
          return auto && Math.abs(given.reduce((s, x) => s + n2(x.amount), 0) - diffOf(t)) >= 1;
        };
        const need = G9C_TABLES.filter((t) => t.reason && Math.abs(diffOf(t)) >= 1 && stale(t));
        for (const t of need) {
          try {
            const g = (await api.post(`/gst-annual/returns/${rid}/reasons/${t.reason}/generate`, null, { params: { use_ai: settings.auto_ai } })).data;
            await api.put(`/gst-annual/returns/${rid}/reasons/${t.reason}`, g.reasons || []);
          } catch { /* left for the reviewer */ }
        }
        upd('reasons', { state: 'ok', detail: need.length ? `Tables ${need.map((t) => t.reason).join(', ')} drafted — review before filing` : 'Nothing un-reconciled' });
      }
      upd('done', { state: 'run' });
      await api.get(`/gst-annual/returns/${rid}/compute`);
      upd('done', { state: 'ok' });
      setTimeout(() => { setRun(null); onDone(rid); }, 700);
    } catch (e) {
      state.error = errText(e, 'Something went wrong.');
      state.steps = state.steps.map((s) => (s.state === 'run' ? { ...s, state: 'fail' } : s));
      setRun({ ...state, rid });
    }
  };

  return (
    <div className="space-y-4">
      {/* progress rail */}
      <div className={`${card} px-4 py-3 overflow-x-auto`}>
        <ol className="flex items-center gap-2 min-w-max">
          {steps.map((s, i) => (
            <li key={s.label} className="flex-shrink-0 flex items-center gap-2 whitespace-nowrap">
              <span className={`h-6 w-6 rounded-full text-[11px] font-bold flex items-center justify-center ${s.done ? 'bg-emerald-500 text-white' : 'bg-slate-100 dark:bg-slate-700 text-slate-500 dark:text-slate-300'}`}>
                {s.done ? <CheckCircle2 className="h-3.5 w-3.5" /> : i + 1}
              </span>
              <span className={`text-xs font-medium ${s.done ? 'text-slate-800 dark:text-slate-100' : 'text-slate-400'}`}>{s.label}</span>
              {i < steps.length - 1 && <span className="w-8 tablet:w-16 h-px bg-slate-200 dark:bg-slate-600" />}
            </li>
          ))}
        </ol>
      </div>

      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className={`${card} p-5 tablet:p-6`}>
        <Section n={1} done={steps[0].done} title="Taxpayer" sub="Link a client to fill these in, or type the GSTIN — the legal name and PAN are fetched for you.">
          {ClientSelector && clients.length > 0 && (
            <div className="mb-4 max-w-xl">
              <label className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide flex items-center gap-1.5 mb-1.5"><User className="h-3.5 w-3.5" />Link to client</label>
              <ClientSelector clients={clients} selectedId={client?.id} onSelect={pickClient} />
            </div>
          )}
          <div className="grid grid-cols-1 tablet:grid-cols-2 lg:grid-cols-3 gap-3">
            <Field label="GSTIN" required right={
              <span className="inline-flex items-center gap-2">
                {lookup === 'busy' ? <Loader2 className="h-3 w-3 animate-spin text-indigo-500" />
                  : gstinOk ? <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-600"><CheckCircle2 className="h-3 w-3" />{lookup === 'ok' ? 'Verified' : 'Valid'}</span> : null}
                {gstinOk && (
                  <button type="button" onClick={pullGstin} disabled={pulling}
                    title="Pull legal name and full address (Cashfree → GSTINCheck → GST portal)"
                    className="inline-flex items-center gap-1 text-[10px] font-semibold text-[#1F6FB2] hover:text-[#0D3B66] disabled:opacity-50">
                    {pulling ? <Loader2 className="h-3 w-3 animate-spin" /> : <PullIcon className="h-3 w-3" />}{pulling ? 'Pulling…' : 'Pull'}
                  </button>
                )}
              </span>}>
              <input className={`${input} font-mono uppercase`} maxLength={15} value={co.gstin} onChange={(e) => setGstin(e.target.value)} placeholder="24AAACX1234B1Z2" />
            </Field>
            <Field label="Legal name" required>
              <input className={input} value={co.legal_name} onChange={(e) => set('legal_name', e.target.value)} placeholder="As per registration" />
            </Field>
            <Field label="Financial year" required>
              <select className={input} value={co.fy} onChange={(e) => set('fy', e.target.value)}>{fys.map((f) => <option key={f} value={f}>FY {f}</option>)}</select>
            </Field>
            <Field label="PAN"><input className={`${input} font-mono uppercase`} value={co.pan} onChange={(e) => set('pan', e.target.value.toUpperCase())} placeholder="From GSTIN" /></Field>
            <Field label="Aggregate turnover of the PAN (₹)" hint="Blank = this GSTIN's turnover. Decides 9C (above ₹5 Cr) and HSN digits.">
              <input className={input} inputMode="decimal" value={co.aggregate_turnover} onChange={(e) => set('aggregate_turnover', e.target.value)} placeholder="Optional" />
            </Field>
            <Field label="Registration">
              <select className={input} value={co.registration_type} onChange={(e) => set('registration_type', e.target.value)}>
                {['Regular', 'SEZ unit', 'SEZ developer', 'Casual taxable person', 'Opted out of composition during the year'].map((o) => <option key={o}>{o}</option>)}
              </select>
            </Field>
            <Field label="Address" className="lg:col-span-1"><input className={input} value={co.address} onChange={(e) => set('address', e.target.value)} placeholder="For the report header" /></Field>
            <Field label="Phone"><input className={input} value={co.phone} onChange={(e) => set('phone', e.target.value)} /></Field>
            <Field label="Email"><input className={input} value={co.email} onChange={(e) => set('email', e.target.value)} /></Field>
          </div>
        </Section>

        <Section n={2} done={totalFiles > 0} title="Upload documents"
          sub="Drop files into the matching box — each file is also checked by its content, so a misplaced file is still filed correctly."
          right={totalFiles > 0 && <span className="text-xs text-slate-500 whitespace-nowrap">{totalFiles} file{totalFiles > 1 ? 's' : ''} ready</span>}>
          <div className="space-y-5">
            {onOpenConnect && (
              <div className="flex flex-wrap items-center gap-3 p-3 rounded-xl border border-indigo-100 dark:border-indigo-500/20 bg-gradient-to-r from-indigo-50 to-sky-50 dark:from-indigo-500/10 dark:to-sky-500/5">
                <Globe className="h-4 w-4 text-indigo-600 flex-shrink-0" />
                <p className="text-xs text-slate-700 dark:text-slate-200 flex-1 min-w-[220px]"><b>Skip the downloads folder.</b> With the free GST Sphere Connector, returns you download on gst.gov.in go straight into this return — or fetch the whole year through a GSP.</p>
                <button type="button" className={btnGhost} onClick={onOpenConnect}>Portal Connect</button>
              </div>
            )}
            {UPLOAD_GROUPS.map((g) => (
              <div key={g.id}>
                <div className="flex items-center gap-2 mb-2">
                  <g.icon className="h-3.5 w-3.5 text-slate-400" />
                  <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 uppercase tracking-wide">{g.title}</span>
                  <span className="text-[11px] text-slate-400 hidden tablet-md:inline">— {g.sub}</span>
                </div>
                <div className={`grid grid-cols-1 tablet:grid-cols-2 ${g.items.length === 3 ? 'lg:grid-cols-3' : ''} gap-3`}>
                  {g.items.map((it) => (
                    <MultiDropZone key={it.key} item={it} tone={g.tone} files={files[it.key] || []} onAdd={(l) => addFiles(it.key, l)} onRemove={(i) => removeFile(it.key, i)}
                      unit={units[it.key]} onUnit={(v) => setUnits((u) => ({ ...u, [it.key]: v }))} />
                  ))}
                </div>
              </div>
            ))}
            <div>
              <div className="flex items-center gap-2 mb-2">
                <Layers className="h-3.5 w-3.5 text-slate-400" />
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 uppercase tracking-wide">Or everything in one go</span>
              </div>
              <MultiDropZone tone="slate" files={bulk} onAdd={(l) => setBulk((b) => [...b, ...l])} onRemove={(i) => setBulk((b) => b.filter((_, j) => j !== i))}
                item={{ label: 'ZIP / RAR or mixed files', hint: 'A ZIP or RAR of the whole year (folders are fine) or any mix of the files above — JSON, PDF and Excel are sorted automatically by content', accept: '.zip,.rar,.7z,.json,.xlsx,.xls,.xlsm,.csv,.pdf' }} />
            </div>
          </div>
        </Section>

        <Section n={3} done title="Reconciliation settings" sub="Defaults suit most returns."
          right={<button className={btnGhost} onClick={() => setShowSettings((v) => !v)}><Settings2 className="h-3.5 w-3.5" />{showSettings ? 'Hide' : 'Customise'}</button>}>
          {!showSettings ? (
            <div className="flex flex-wrap gap-2 text-[11px]">
              <span className="px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">Tolerance ₹{settings.tolerance}</span>
              <span className="px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">Fuzzy invoice matching {settings.fuzzy ? 'on' : 'off'}</span>
              <span className="px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">AI ITC classification {settings.auto_ai ? 'on' : 'off'}</span>
              <span className="px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">Auto-draft 9C reasons {settings.auto_reasons ? 'on' : 'off'}</span>
            </div>
          ) : (
            <div className="grid tablet-md:grid-cols-2 gap-5 p-4 rounded-xl bg-slate-50 dark:bg-slate-900/40 border border-slate-200 dark:border-slate-700">
              <div>
                <label className="text-sm font-medium text-slate-800 dark:text-slate-100">Amount tolerance per invoice (₹)</label>
                <p className="text-xs text-slate-500 mb-1.5">Differences up to this amount count as matched (rounding).</p>
                <input className={`${input} max-w-[160px]`} inputMode="decimal" value={settings.tolerance} onChange={(e) => setSettings((s) => ({ ...s, tolerance: e.target.value }))} />
              </div>
              <Toggle checked={settings.fuzzy} onChange={(v) => setSettings((s) => ({ ...s, fuzzy: v }))} label="Fuzzy invoice-number matching"
                sub="Treats INV/25-26/0042, INV-42 and 42 as the same invoice for the same party." />
              <Toggle checked={settings.auto_ai} onChange={(v) => setSettings((s) => ({ ...s, auto_ai: v }))} label="Classify uncertain ITC lines with AI"
                sub="Only ledger names, descriptions and HSN codes are sent — never party names or GSTINs." />
              <Toggle checked={settings.auto_reasons} onChange={(v) => setSettings((s) => ({ ...s, auto_reasons: v }))} label="Auto-draft GSTR-9C reasons"
                sub="Drafts Tables 6, 8, 10, 13 and 15 from the reconciliation; you review them before filing." />
            </div>
          )}
        </Section>

        <div className="pt-6 flex flex-col tablet:flex-row tablet:items-center gap-3">
          <button onClick={generate} disabled={!gstinOk || !co.fy || !totalFiles || missingFin.length > 0 || !!run}
            className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-700 hover:to-blue-700 disabled:from-slate-200 disabled:to-slate-200 dark:disabled:from-slate-700 dark:disabled:to-slate-700 disabled:text-slate-400 text-white text-sm font-semibold shadow-lg shadow-indigo-500/20 disabled:shadow-none transition-all">
            {run ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            Generate GSTR-9 &amp; GSTR-9C
          </button>
          <p className="text-xs text-slate-500">
            {!gstinOk ? 'Enter a valid GSTIN to continue.' : !totalFiles ? 'Add at least the GSTR-1 and GSTR-3B files.' : missingFin.length ? `Required before you can generate: ${missingFin.join(' and ')}.` : !hasCore ? 'GSTR-1 and GSTR-3B are needed for most tables — the rest will be left for manual entry.' : 'Saved to history automatically. Nothing is filed on the portal.'}
          </p>
        </div>
      </motion.div>

      <Modal open={!!run} onClose={() => (run?.error ? setRun(null) : null)} title="Preparing the annual return">
        <ol className="space-y-2.5">
          {run?.steps.map((s) => (
            <li key={s.id} className="flex gap-2.5">
              <span className="mt-0.5">{s.state === 'run' ? <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
                : s.state === 'ok' ? <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                  : s.state === 'warn' ? <AlertTriangle className="h-4 w-4 text-amber-500" />
                    : s.state === 'fail' ? <X className="h-4 w-4 text-rose-500" /> : <span className="block h-4 w-4 rounded-full border-2 border-slate-200 dark:border-slate-600" />}</span>
              <span className="flex-1">
                <span className={`block text-sm ${s.state === 'todo' ? 'text-slate-400' : 'text-slate-800 dark:text-slate-100'}`}>{s.label}</span>
                {s.detail && <span className="block text-[11px] text-slate-500">{s.detail}</span>}
              </span>
            </li>
          ))}
        </ol>
        {run?.error && (
          <div className="mt-4 p-3 rounded-lg bg-rose-50 dark:bg-rose-500/10 text-xs text-rose-700 dark:text-rose-300">
            {run.error}
            {run.rid && <button className="ml-2 underline font-semibold" onClick={() => { const id = run.rid; setRun(null); onDone(id); }}>Open what was saved</button>}
          </div>
        )}
      </Modal>
    </div>
  );
}

function Field({ label, required, hint, right, children, className = '' }) {
  return (
    <label className={`block ${className}`}>
      <span className="flex items-center gap-1.5 mb-1">
        <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">{label}{required && <span className="text-rose-500 ml-0.5">*</span>}</span>
        <span className="ml-auto">{right}</span>
      </span>
      {children}
      {hint && <span className="block text-[11px] text-slate-400 mt-1 leading-snug">{hint}</span>}
    </label>
  );
}

const sumFinal = (rows, id) => { const r = (rows || []).find((x) => x.id === id); return r ? Object.values(r.final || {}).reduce((s, v) => s + n2(v), 0) : 0; };

/* ── history of annual returns ─────────────────────────────────────────── */

function ReturnHistory({ focus, onOpen, onNew }) {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState('');
  const [fy, setFy] = useState('');
  useEffect(() => {
    api.get('/gst-annual/returns').then((r) => setRows(r.data || [])).catch((e) => { setRows([]); toast.error(errText(e, 'Could not load annual returns.')); });
  }, []);
  const fys = [...new Set((rows || []).map((r) => r.fy))].sort().reverse();
  const shown = (rows || []).filter((r) => (!fy || r.fy === fy) && (!q.trim() || `${r.legal_name} ${r.trade_name} ${r.gstin}`.toLowerCase().includes(q.toLowerCase())));
  return (
    <div className={`${card} overflow-hidden`}>
      <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-3">
        <div>
          <h3 className="text-[15px] font-semibold text-slate-900 dark:text-white">History — GSTR-9 &amp; GSTR-9C</h3>
          <p className="text-xs text-slate-500">GSTR-9 and GSTR-9C share one workspace per GSTIN and financial year.</p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input style={compact} className="pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-56" placeholder="Name or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <select style={compact} className="text-xs px-2 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200" value={fy} onChange={(e) => setFy(e.target.value)}>
            <option value="">All years</option>{fys.map((f) => <option key={f} value={f}>FY {f}</option>)}
          </select>
          <button className={btnPrimary} onClick={onNew}><Plus className="h-3.5 w-3.5" />New</button>
        </div>
      </div>
      {rows === null ? <div className="p-12 flex justify-center"><Loader2 className="h-5 w-5 animate-spin text-slate-400" /></div>
        : shown.length === 0 ? (
          <div className="p-12 text-center">
            <div className="mx-auto h-12 w-12 rounded-2xl bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center mb-3"><ClipboardList className="h-6 w-6 text-indigo-500" /></div>
            <p className="text-sm font-medium text-slate-700 dark:text-slate-200">{rows.length ? 'No returns match the filter' : 'No annual returns yet'}</p>
            <p className="text-xs text-slate-500 mt-1">Upload a year of returns and books to prepare GSTR-9 and GSTR-9C.</p>
            {!rows.length && <button className={`${btnPrimary} mt-4`} onClick={onNew}><Plus className="h-3.5 w-3.5" />Prepare the first one</button>}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50/80 dark:bg-slate-900/40"><tr>
                <th className={th}>Taxpayer</th><th className={th}>FY</th><th className={th}>Status</th>
                <th className={`${th} text-right`}>Turnover</th><th className={`${th} text-right`}>Tax payable</th>
                <th className={`${th} text-right`}>Un-reconciled (5R)</th><th className={th}>Risk</th><th className={th}>Updated</th><th className={th} />
              </tr></thead>
              <tbody>
                {shown.map((r) => {
                  const s = r.snapshot || {};
                  return (
                    <tr key={r.id} onClick={() => onOpen(r.id)} className="border-t border-slate-100 dark:border-slate-700/60 hover:bg-indigo-50/40 dark:hover:bg-slate-700/30 cursor-pointer">
                      <td className={`${td} min-w-[19rem] w-[30%]`}>
                        <div className="flex items-center gap-2.5">
                          <span className="h-8 w-8 rounded-lg bg-gradient-to-br from-indigo-500 to-blue-500 text-white text-xs font-bold flex items-center justify-center flex-shrink-0">{(r.legal_name || r.gstin || '?')[0]}</span>
                          <span className="min-w-0 flex-1"><span className="block truncate font-medium text-slate-800 dark:text-slate-100" title={r.legal_name || r.trade_name || ''}>{r.legal_name || r.trade_name || '—'}</span>
                            <span className="block truncate whitespace-nowrap text-[10px] font-mono text-slate-400">{r.gstin} · {r.state}</span></span>
                        </div>
                      </td>
                      <td className={`${td} whitespace-nowrap`}>{r.fy}</td>
                      <td className={td}><Pill className={r.status === 'Filed' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300'}>{r.status}</Pill>{r.purged_at && <Pill className="ml-1 bg-slate-800 text-white">Purged</Pill>}</td>
                      <td className={`${td} ${num}`}>{s.turnover != null ? crore(s.turnover) : '—'}</td>
                      <td className={`${td} ${num}`}>{s.tax_payable != null ? crore(s.tax_payable) : '—'}</td>
                      <td className={`${td} ${num} ${Math.abs(n2(s.unreconciled_turnover)) >= 1 ? 'text-amber-600 font-semibold' : ''}`}>{s.unreconciled_turnover != null ? rupee(s.unreconciled_turnover) : '—'}</td>
                      <td className={td}>{s.risk_level ? <Pill className={`${SEV[s.risk_level]} border`}>{s.risk_level} · {s.risk_score}</Pill> : '—'}</td>
                      <td className={`${td} text-slate-400`}>{when(r.updated_at)}</td>
                      <td className={td}><ChevronRight className="h-4 w-4 text-slate-300" /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
    </div>
  );
}

/* ════════════════════════════════════════════════════════════════════════
   Results — laid out like the 2B reconciliation results
════════════════════════════════════════════════════════════════════════ */

const RESULT_TABS = [
  { id: 'summary', label: 'Summary', icon: Layers },
  { id: 'outward', label: 'Outward', icon: Globe },
  { id: 'inward', label: 'Inward', icon: BookOpen },
  { id: 'itc', label: 'ITC & Exceptions', icon: ShieldAlert },
  { id: 'vendors', label: 'Supplier follow-up', icon: Send },
  { id: 'gstr9', label: 'GSTR-9', icon: ClipboardList },
  { id: 'gstr9c', label: 'GSTR-9C & Reasons', icon: Calculator },
  { id: 'risk', label: 'Risk & Export', icon: ShieldCheck },
  { id: 'docs', label: 'Documents', icon: Upload },
  { id: 'setup', label: 'Settings', icon: Settings2 },
];

function useExporter(rid) {
  const [busy, setBusy] = useState('');
  const [errors, setErrors] = useState(null);
  const run = useCallback(async (what, force) => {
    setBusy(what);
    setErrors(null);
    try {
      await download(`/gst-annual/returns/${rid}/export/${what}${force ? '?force=true' : ''}`, what);
      toast.success('Downloaded');
    } catch (e) {
      const body = await blobError(e);
      if (e?.response?.status === 422 && body?.detail?.errors) setErrors({ what, errors: body.detail.errors });
      else toast.error(body?.detail?.message || (typeof body?.detail === 'string' ? body.detail : 'Export failed.'));
    } finally { setBusy(''); }
  }, [rid]);
  const modal = (
    <Modal open={!!errors} onClose={() => setErrors(null)} title="Fix these before filing" footer={<>
      <button className={btnGhost} onClick={() => setErrors(null)}>Go back and fix</button>
      <button className={`${btn} bg-amber-600 hover:bg-amber-700 text-white`} onClick={() => { const w = errors.what; setErrors(null); run(w, true); }}>Export anyway</button>
    </>}>
      <ul className="space-y-1.5 text-xs">{errors?.errors.map((e, k) => <li key={k} className="text-rose-600"><b>{e.where}</b> — {e.msg}</li>)}</ul>
    </Modal>
  );
  return { run, busy, modal };
}

function ReturnResults({ rid, focus, onBack, onNew, onDeleted, onOpenConnect, backLabel = 'History' }) {
  const [ret, setRet] = useState(null);
  const [data, setData] = useState(null);
  const [computing, setComputing] = useState(false);
  const [tab, setTab] = useState(focus === 'gstr9c' ? 'gstr9c' : 'summary');
  const [drill, setDrill] = useState(null);
  const exporter = useExporter(rid);

  const loadReturn = useCallback(async () => { const { data: d } = await api.get(`/gst-annual/returns/${rid}`); setRet(d); return d; }, [rid]);
  const compute = useCallback(async (quiet) => {
    setComputing(true);
    try { const { data: d } = await api.get(`/gst-annual/returns/${rid}/compute`); setData(d); return d; } catch (e) {
      if (!quiet) toast.error(errText(e, 'Could not compute the return.'));
      return null;
    } finally { setComputing(false); }
  }, [rid]);
  const refresh = useCallback(async () => { await loadReturn(); return compute(); }, [loadReturn, compute]);

  useEffect(() => {
    (async () => {
      try {
        const d = await loadReturn();
        if ((d.documents || []).some((x) => !x.purged)) await compute(true);
        else setTab(d.purged_at ? 'risk' : 'docs');
      } catch (e) { toast.error(errText(e, 'Could not open the return.')); onBack(); }
    })();
  }, [rid]);

  if (!ret) return <div className={`${card} p-16 flex justify-center`}><Loader2 className="h-6 w-6 animate-spin text-indigo-500" /></div>;
  const snap = data?.snapshot || ret.snapshot || {};
  const g9 = data?.gstr9 || [];
  const v9 = (id, cols = ['txval']) => { const r = g9.find((x) => x.id === id); return r ? cols.reduce((s, c) => s + n2(r.final[c]), 0) : 0; };
  const needsFs = !!data && data.needs_9c && !Object.keys(data.sources?.fs || {}).length && !data.sources?.tb_ledgers;
  const metrics = data ? [
    { label: 'Turnover (5N)', value: crore(v9('5N')), tone: 'text-white' },
    { label: 'Tax payable', value: crore(v9('4N', TAX)), tone: 'text-sky-200' },
    { label: 'Net ITC (7J)', value: crore(v9('7J', TAX)), tone: 'text-emerald-200' },
    { label: 'Un-reconciled (5R)', value: needsFs ? 'Needs FS' : rupee(sumFinal(data.gstr9c, '5R')), tone: needsFs || Math.abs(sumFinal(data.gstr9c, '5R')) >= 1 ? 'text-amber-200' : 'text-emerald-200' },
    { label: 'Risk score', value: `${data.risk.score}/100`, tone: data.risk.level === 'High' ? 'text-rose-200' : data.risk.level === 'Medium' ? 'text-amber-200' : 'text-sky-200' },
  ] : [];
  const needsData = !data && ['summary', 'outward', 'inward', 'itc', 'gstr9', 'gstr9c', 'vendors'].includes(tab);

  return (
    <div className="space-y-4">
      {/* results header — same language as the 2B results banner */}
      <div className="rounded-2xl overflow-hidden shadow-md text-white bg-gradient-to-br from-[#0b1f3f] via-[#1e3a8a] to-[#2563eb]">
        <div className="p-5 flex flex-col xl:flex-row xl:items-center gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-11 w-11 rounded-xl bg-white/15 flex items-center justify-center flex-shrink-0"><ClipboardList className="h-5 w-5" /></div>
            <div className="min-w-0">
              <p className="text-[10px] uppercase tracking-[0.14em] text-white/60 font-semibold">Annual return · FY {ret.fy}</p>
              <h2 className="text-lg font-bold leading-tight truncate">{ret.legal_name || ret.trade_name || 'Untitled taxpayer'}</h2>
              <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[11px]">
                <span className="font-mono bg-white/10 px-1.5 py-0.5 rounded">{ret.gstin}</span>
                <span className="text-white/60">{ret.state}</span>
                {data?.needs_9c && <span className="px-1.5 py-0.5 rounded bg-white/15">9C mandatory</span>}
                {ret.purged_at && <span className="px-1.5 py-0.5 rounded bg-black/30 inline-flex items-center gap-1"><Lock className="h-3 w-3" />Source data purged</span>}
              </div>
            </div>
          </div>
          {metrics.length > 0 && (
            <div className="grid grid-cols-2 tablet-md:grid-cols-5 gap-2 xl:ml-auto">
              {metrics.map((m) => (
                <div key={m.label} className="px-3 py-2 rounded-xl bg-white/10 border border-white/10">
                  <p className={`text-base font-bold tabular-nums leading-tight whitespace-nowrap ${m.tone}`}>{m.value}</p>
                  <p className="text-[10px] text-white/60 mt-0.5">{m.label}</p>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 px-5 py-3 bg-black/20 border-t border-white/10">
          <button onClick={onBack} className="flex items-center gap-1.5 px-3 py-1.5 bg-white/15 hover:bg-white/25 text-xs font-medium rounded-lg border border-white/20"><ArrowLeft className="h-3.5 w-3.5" />{backLabel}</button>
          <select value={ret.status} onChange={async (e) => { await api.patch(`/gst-annual/returns/${rid}`, { status: e.target.value }); loadReturn(); }}
            style={compact} className="text-xs px-2 rounded-lg bg-white/15 border border-white/20 text-white [&>option]:text-slate-800">
            {['Draft', 'In review', 'Reviewed', 'Filed'].map((s) => <option key={s}>{s}</option>)}
          </select>
          <span className="w-px h-5 bg-white/20 hidden tablet:block" />
          {[['gstr9.json', 'GSTR-9 JSON', FileJson, 'bg-indigo-500 hover:bg-indigo-600'], ['gstr9c.json', 'GSTR-9C JSON', FileJson, 'bg-blue-500 hover:bg-blue-600'],
            ['working-papers.xlsx', 'Working papers', FileSpreadsheet, 'bg-emerald-600 hover:bg-emerald-700']].map(([w, l, Icon, c]) => (
            <button key={w} disabled={!data || !!exporter.busy} onClick={() => exporter.run(w)} className={`flex items-center gap-1.5 px-3 py-1.5 ${c} disabled:opacity-50 text-xs font-medium rounded-lg shadow-sm`}>
              {exporter.busy === w ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Icon className="h-3.5 w-3.5" />}{l}
            </button>
          ))}
          <div className="tablet:ml-auto flex items-center gap-2">
            {snap.computed_at && <span className="text-[11px] text-white/50 hidden tablet-md:inline">Computed {when(snap.computed_at)}</span>}
            <button onClick={refresh} disabled={computing || ret.purged_at} className="flex items-center gap-1.5 px-3 py-1.5 bg-white/15 hover:bg-white/25 disabled:opacity-50 text-xs font-medium rounded-lg border border-white/20">
              {computing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}Recompute
            </button>
            <button onClick={onNew} className="flex items-center gap-1.5 px-3 py-1.5 bg-white/15 hover:bg-white/25 text-xs font-medium rounded-lg border border-white/20"><Plus className="h-3.5 w-3.5" />New</button>
          </div>
        </div>
      </div>

      {/* tabs — scroll sideways on small screens */}
      <div className="sticky top-0 z-20 -mx-1 px-1 py-1 bg-slate-50/90 dark:bg-slate-900/90 backdrop-blur">
        <div className="onx-tabs flex gap-1 overflow-x-auto no-scrollbar bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl p-1 shadow-sm">
          {RESULT_TABS.map((t) => (
            <button data-on={tab === t.id} key={t.id} onClick={() => setTab(t.id)} className={`flex-shrink-0 flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold whitespace-nowrap transition-all ${tab === t.id
              ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 dark:hover:text-slate-200'}`}>
              <t.icon className="h-3.5 w-3.5" />{t.label}
              {t.id === 'risk' && data && <span className={`ml-0.5 px-1.5 rounded-full text-[10px] ${tab === t.id ? 'bg-white/20' : SEV[data.risk.level]}`}>{data.risk.checks.length}</span>}
            </button>
          ))}
        </div>
      </div>

      {needsData && (computing
        ? <div className={`${card} p-12 flex flex-col items-center gap-2 text-sm text-slate-500`}><Loader2 className="h-5 w-5 animate-spin text-indigo-500" />Reconciling the year…</div>
        : <div className={`${card} p-10 text-center text-sm text-slate-500`}>{ret.purged_at ? 'Source data was purged after filing — only the final figures remain (see Risk & Export).' : <>No data yet. <button className="text-indigo-600 font-medium" onClick={() => setTab('docs')}>Upload the year's files</button>.</>}</div>)}

      {tab === 'summary' && data && <SummaryTab data={data} go={setTab} onDrill={setDrill} />}
      {tab === 'outward' && data && <OutwardRecon data={data} rid={rid} />}
      {tab === 'inward' && data && <InwardRecon data={data} rid={rid} />}
      {tab === 'itc' && data && <div className="space-y-4"><ItcClassification data={data} rid={rid} onChanged={refresh} /><Exceptions data={data} rid={rid} onDrill={setDrill} /></div>}
      {tab === 'gstr9' && data && <Gstr9Step data={data} rid={rid} onChanged={compute} onDrill={setDrill} onNext={() => setTab('gstr9c')} />}
      {tab === 'gstr9c' && data && <Gstr9cStep data={data} rid={rid} onChanged={compute} onDrill={setDrill} onNext={() => setTab('risk')} />}
      {tab === 'risk' && <RiskExportStep data={data} ret={ret} rid={rid} onChanged={refresh} onDeleted={onDeleted} exporter={exporter} />}
      {tab === 'vendors' && data && <VendorFollowup rid={rid} />}
      {tab === 'docs' && <UploadStep ret={ret} rid={rid} onChanged={loadReturn} onOpenConnect={onOpenConnect} onNext={async () => { const d = await refresh(); if (d) setTab('summary'); }} />}
      {tab === 'setup' && <SetupStep ret={ret} rid={rid} onSaved={refresh} />}

      {exporter.modal}
      <DrillDrawer rid={rid} target={drill} onClose={() => setDrill(null)} />
    </div>
  );
}

/* ── summary dashboard ─────────────────────────────────────────────────── */

function Meter({ label, pct, sub, na }) {
  if (na) {
    return (
      <div className="flex-1 min-w-[200px]">
        <div className="flex items-center justify-between mb-1"><span className="text-xs font-semibold text-slate-600 dark:text-slate-300">{label}</span><span className="text-xs font-semibold text-slate-400 whitespace-nowrap">{na}</span></div>
        <div className="h-2 bg-slate-100 dark:bg-slate-700 rounded-full" />
        {sub && <p className="text-[10px] text-slate-400 mt-1">{sub}</p>}
      </div>
    );
  }
  const p = Math.max(0, Math.min(100, n2(pct)));
  const c = p >= 90 ? 'bg-emerald-500' : p >= 70 ? 'bg-amber-500' : 'bg-rose-500';
  const t = p >= 90 ? 'text-emerald-600' : p >= 70 ? 'text-amber-600' : 'text-rose-600';
  return (
    <div className="flex-1 min-w-[200px]">
      <div className="flex items-center justify-between mb-1"><span className="text-xs font-semibold text-slate-600 dark:text-slate-300">{label}</span><span className={`text-sm font-bold whitespace-nowrap ${t}`}>{p.toFixed(1)}%</span></div>
      <div className="h-2 bg-slate-100 dark:bg-slate-700 rounded-full overflow-hidden"><div className={`h-full ${c} rounded-full`} style={{ width: `${p}%` }} /></div>
      {sub && <p className="text-[10px] text-slate-400 mt-1">{sub}</p>}
    </div>
  );
}

function SummaryTab({ data, go, onDrill }) {
  const o = data.outward, i = data.inward;
  const rate = (c, total) => (total ? (c.matched.count / total) * 100 : 0);
  const g9 = data.gstr9;
  const v = (id) => { const r = g9.find((x) => x.id === id); return r ? taxOf(r.final) : 0; };
  const reasonsOpen = G9C_TABLES.filter((t) => t.reason && Math.abs(sumFinal(data.gstr9c, t.diffRow)) >= 1 && !(data.reasons?.[t.reason] || []).length);
  const shortMonths = o.months.filter((m) => m.has_3b && n2(m.g1_vs_3b_tax) > 1);
  const missing3b = o.months.filter((m) => !m.has_3b).length;
  const noSales = !data.sources?.sales_records, noPurch = !data.sources?.purchase_records;
  const pdfMonths = (data.sources?.gstr1_from_pdf || []).length;
  const cards = [
    { label: 'Tax payable (4N)', value: rupee(v('4N')), sub: `On turnover ${crore(sumFinal(g9, '5N') - 0)}`, tone: 'indigo', go: 'gstr9' },
    { label: 'ITC availed (6O)', value: rupee(v('6O')), sub: `Net after reversals ${rupee(v('7J'))}`, tone: 'emerald', go: 'gstr9' },
    { label: 'ITC at risk', value: rupee(n2(i.counts.books_only.books_tax) + Math.max(0, -v('8D'))), sub: `${i.counts.books_only.count} purchase invoice(s) not in 2B — chase suppliers`, tone: 'rose', go: 'vendors' },
    { label: 'Short-paid in 3B', value: rupee(shortMonths.reduce((s, m) => s + n2(m.g1_vs_3b_tax), 0)), sub: shortMonths.length ? `${shortMonths.length} month(s) — pay via DRC-03` : 'GSTR-1 and 3B agree', tone: shortMonths.length ? 'amber' : 'emerald', go: 'outward' },
  ];
  const tones = { indigo: 'from-indigo-50 border-indigo-200 text-indigo-700 dark:from-indigo-500/10 dark:border-indigo-500/30 dark:text-indigo-300',
    emerald: 'from-emerald-50 border-emerald-200 text-emerald-700 dark:from-emerald-500/10 dark:border-emerald-500/30 dark:text-emerald-300',
    rose: 'from-rose-50 border-rose-200 text-rose-700 dark:from-rose-500/10 dark:border-rose-500/30 dark:text-rose-300',
    amber: 'from-amber-50 border-amber-200 text-amber-700 dark:from-amber-500/10 dark:border-amber-500/30 dark:text-amber-300' };
  const todo = [
    ...(data.sources?.missing_gstr1?.length ? [{ t: `GSTR-1 missing for ${data.sources.missing_gstr1.length} month(s)`, go: 'docs' }] : []),
    ...(missing3b ? [{ t: `GSTR-3B missing for ${missing3b} month(s)`, go: 'docs' }] : []),
    ...(data.sources?.gstr1_from_pdf?.length ? [{ t: `GSTR-1 read from PDF for ${data.sources.gstr1_from_pdf.length} month(s) — add the JSON for invoice-level matching and the HSN table (optional)`, go: 'docs' }] : []),
    ...(noSales || noPurch ? [{ t: `Add the ${[noSales && 'sales', noPurch && 'purchase'].filter(Boolean).join(' and ')} register to reconcile books with the portal`, go: 'docs' }] : []),
    ...(i.counts.portal_only.count && !noPurch ? [{ t: `Book or explain ${i.counts.portal_only.count} supplier invoice(s) seen only in GSTR-2B (Table 8)`, go: 'inward' }] : []),
    ...(i.counts.books_only.count ? [{ t: `Chase suppliers for ${i.counts.books_only.count} purchase invoice(s) missing from GSTR-2B`, go: 'vendors' }] : []),
    ...(data.classification.low_confidence ? [{ t: `Confirm ${data.classification.low_confidence} low-confidence ITC classification(s)`, go: 'itc' }] : []),
    ...reasonsOpen.map((t) => ({ t: `Give reasons for ${t.diffRow} in GSTR-9C Table ${t.reason}`, go: 'gstr9c' })),
    ...(data.validation.errors.length ? [{ t: `${data.validation.errors.length} validation error(s) to clear before export`, go: 'risk' }] : []),
  ];
  return (
    <div className="space-y-4">
      <div className={`${card} p-4 grid grid-cols-1 tablet-md:grid-cols-3 gap-5`}>
        <Meter label="Sales matched with GSTR-1" pct={rate(o.counts, o.total_rows)} sub={noSales ? 'Add the sales register to match invoices with GSTR-1' : `${o.counts.matched.count} of ${o.total_rows} documents${pdfMonths ? ` · ${pdfMonths} PDF month(s) compared in total` : ''}`} na={noSales ? 'No books' : ''} />
        <Meter label="Purchases matched with GSTR-2B" pct={rate(i.counts, i.total_rows)} sub={noPurch ? `Add the purchase register to match it with ${i.total_rows} GSTR-2B documents` : `${i.counts.matched.count} of ${i.total_rows} documents`} na={noPurch ? 'No books' : ''} />
        <div className="flex-1 min-w-[200px]">
          <div className="flex items-center justify-between mb-1"><span className="text-xs font-semibold text-slate-600 dark:text-slate-300">Filing readiness</span>
            <span className={`text-sm font-bold ${todo.length ? 'text-amber-600' : 'text-emerald-600'}`}>{todo.length ? `${todo.length} to do` : 'Ready'}</span></div>
          <div className="flex gap-1">{[...Array(6)].map((_, k) => <span key={k} className={`h-2 flex-1 rounded-full ${k < 6 - Math.min(6, todo.length) ? 'bg-emerald-500' : 'bg-slate-200 dark:bg-slate-700'}`} />)}</div>
          <p className="text-[10px] text-slate-400 mt-1">Risk {data.risk.level} · {data.risk.score}/100</p>
        </div>
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {cards.map((c) => (
          <button key={c.label} onClick={() => go(c.go)} className={`text-left rounded-xl border bg-gradient-to-br to-white dark:to-slate-800 p-4 hover:shadow-md transition-all group ${tones[c.tone]}`}>
            <p className="text-[10px] font-semibold uppercase tracking-wide flex items-center gap-1">{c.label}<ChevronRight className="h-3 w-3 opacity-0 group-hover:opacity-100" /></p>
            <p className="text-xl font-bold mt-1 tabular-nums text-slate-900 dark:text-white">{c.value}</p>
            <p className="text-[11px] mt-0.5 opacity-80">{c.sub}</p>
          </button>
        ))}
      </div>
      <div className="grid xl:grid-cols-5 gap-4">
        <div className={`${card} xl:col-span-3 overflow-hidden`}>
          <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center"><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Month by month</h3>
            <span className="ml-auto text-[11px] text-slate-400">tax, ₹</span></div>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50/80 dark:bg-slate-900/40"><tr>
                <th className={th}>Month</th><th className={`${th} text-right`}>GSTR-1</th><th className={`${th} text-right`}>GSTR-3B</th><th className={`${th} text-right`}>1 − 3B</th>
                <th className={`${th} text-right`}>ITC 2B</th><th className={`${th} text-right`}>ITC 3B</th><th className={`${th} text-right`}>3B − 2B</th>
              </tr></thead>
              <tbody>
                {o.months.map((m, k) => {
                  const im = i.months[k] || {};
                  return (
                    <tr key={m.period} className="border-t border-slate-100 dark:border-slate-700/60">
                      <td className={`${td} font-medium`}>{period(m.period)}</td>
                      <td className={`${td} ${num}`}>{fmt0(taxOf(m.gstr1))}</td><td className={`${td} ${num}`}>{m.has_3b ? fmt0(taxOf(m.gstr3b)) : <span className="text-rose-400">missing</span>}</td>
                      <DiffCell v={m.g1_vs_3b_tax} />
                      <td className={`${td} ${num}`}>{fmt0(taxOf(im.gstr2b))}</td><td className={`${td} ${num}`}>{im.has_3b ? fmt0(taxOf(im.gstr3b_itc)) : '–'}</td>
                      <DiffCell v={im.itc_3b_vs_2b} />
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
        <div className="xl:col-span-2 space-y-4">
          <div className={`${card} p-5`}>
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 mb-3">Before filing</h3>
            {todo.length === 0 ? <p className="text-xs text-emerald-600 flex items-center gap-1.5"><CheckCircle2 className="h-4 w-4" />Everything reconciled — export from Risk &amp; Export.</p> : (
              <ul className="space-y-1">
                {todo.map((x, k) => (
                  <li key={k}><button onClick={() => go(x.go)} className="w-full text-left flex items-start gap-2 text-xs px-2 py-1.5 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700/50">
                    <span className="h-4 w-4 rounded border border-slate-300 dark:border-slate-500 mt-px flex-shrink-0" /><span className="flex-1 text-slate-700 dark:text-slate-200">{x.t}</span><ChevronRight className="h-3.5 w-3.5 text-slate-300" />
                  </button></li>
                ))}
              </ul>
            )}
          </div>
          <div className={`${card} p-5`}>
            <div className="flex items-center mb-3"><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Top scrutiny risks</h3>
              <button className="ml-auto text-[11px] text-indigo-600 font-semibold" onClick={() => go('risk')}>All {data.risk.checks.length} →</button></div>
            <ul className="space-y-2">
              {data.risk.checks.slice(0, 5).map((c) => (
                <li key={c.id} className="flex items-start gap-2">
                  <Pill className={`${SEV[c.severity]} border mt-px`}>{c.severity}</Pill>
                  <span className="flex-1 text-xs text-slate-700 dark:text-slate-200">{c.title}</span>
                  {Math.abs(n2(c.amount)) >= 1 && <span className="text-xs tabular-nums text-slate-500">{rupee(c.amount)}</span>}
                </li>
              ))}
            </ul>
            <button className={`${btnGhost} mt-3`} onClick={() => onDrill({ form: 'gstr9', row: '4B', label: '4B — B2B supplies (vouchers)' })}><Eye className="h-3.5 w-3.5" />Sample vouchers (4B)</button>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Step 1: setup ─────────────────────────────────────────────────────── */

function SetupStep({ ret, rid, onSaved, onNext }) {
  const [f, setF] = useState({ legal_name: ret.legal_name || '', trade_name: ret.trade_name || '', aggregate_turnover: ret.aggregate_turnover || '',
    registration_type: ret.registration_type || 'Regular', notes: ret.notes || '' });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api.patch(`/gst-annual/returns/${rid}`, { ...f, aggregate_turnover: n2(f.aggregate_turnover) });
      toast.success('Saved');
      await onSaved();
    } catch (e) { toast.error(errText(e, 'Could not save.')); } finally { setBusy(false); }
  };
  const field = (k, label, props = {}) => (
    <label className="block">
      <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">{label}</span>
      <input className={`${input} mt-1`} value={f[k]} onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value }))} {...props} />
    </label>
  );
  return (
    <div className="grid lg:grid-cols-3 gap-4">
      <div className={`${card} p-5 lg:col-span-2 space-y-3`}>
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Taxpayer and filing setup</h3>
        <div className="grid tablet:grid-cols-2 gap-3">
          {field('legal_name', 'Legal name')}
          {field('trade_name', 'Trade name')}
          <label className="block">
            <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">GSTIN / FY</span>
            <input className={`${input} mt-1 font-mono bg-slate-50 dark:bg-slate-800`} disabled value={`${ret.gstin} · FY ${ret.fy}`} />
          </label>
          <label className="block">
            <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Registration</span>
            <select className={`${input} mt-1`} value={f.registration_type} onChange={(e) => setF((x) => ({ ...x, registration_type: e.target.value }))}>
              {['Regular', 'SEZ unit', 'SEZ developer', 'Casual taxable person', 'Opted out of composition during the year'].map((o) => <option key={o}>{o}</option>)}
            </select>
          </label>
          {field('aggregate_turnover', 'Aggregate turnover of the PAN (₹)', { inputMode: 'decimal', placeholder: 'Blank = this GSTIN\'s Table 5N' })}
        </div>
        <label className="block">
          <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Notes for the reviewer</span>
          <textarea className={`${input} mt-1`} rows={3} value={f.notes} onChange={(e) => setF((x) => ({ ...x, notes: e.target.value }))} />
        </label>
        <div className="flex gap-2">
          <button className={btnPrimary} disabled={busy} onClick={save}>{busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Save</button>
        </div>
      </div>
      <div className="space-y-4">
        <div className={`${card} p-5`}>
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2"><Layers className="h-4 w-4 text-indigo-500" />Other GSTINs on PAN {ret.pan}</h3>
          {(ret.same_pan || []).length === 0 ? (
            <p className="text-xs text-slate-500 mt-2">No other registrations for this PAN and year yet. Open a workspace for each state registration; turnover from all of them decides the 9C and HSN thresholds.</p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {ret.same_pan.map((o) => (
                <li key={o.id} className="text-xs flex items-center justify-between gap-2">
                  <span className="font-mono">{o.gstin}</span><span className="text-slate-400">{o.state}</span>
                  <span className="tabular-nums">{o.snapshot ? crore(o.snapshot.turnover) : '—'}</span>
                </li>
              ))}
              <li className="text-xs flex justify-between border-t border-slate-100 dark:border-slate-700 pt-1.5 font-semibold">
                <span>PAN total (computed GSTINs)</span>
                <span>{crore([ret, ...ret.same_pan].reduce((s, o) => s + n2(o.snapshot?.turnover), 0))}</span>
              </li>
            </ul>
          )}
        </div>
        <SecurityNote />
      </div>
    </div>
  );
}

function SecurityNote() {
  return (
    <div className={`${card} p-5`}>
      <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-emerald-500" />Data handling</h3>
      <ul className="mt-2 space-y-1.5 text-xs text-slate-600 dark:text-slate-300 list-disc pl-4">
        <li>Uploads are stored only in your company's workspace, on the database's encrypted storage.</li>
        <li>The AI sees only ledger names, descriptions, HSN codes and totals — never party names, GSTINs or invoice numbers.</li>
        <li>After filing, <b>Purge</b> (step 6) deletes every uploaded record and keeps only the final figures and the audit trail.</li>
      </ul>
    </div>
  );
}

/* ── Step 2: upload vault ──────────────────────────────────────────────── */

function Coverage({ label, have, months }) {
  return (
    <div className="flex items-center gap-2">
      <span className="w-16 flex-shrink-0 text-[11px] font-semibold text-slate-500">{label}</span>
      <div className="flex gap-0.5 min-w-0">
        {months.map((m) => (
          <span key={m} title={period(m)} className={`h-5 w-7 flex-shrink-0 rounded text-[9px] flex items-center justify-center font-medium ${have.includes(m)
            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300' : 'bg-rose-50 text-rose-400 dark:bg-rose-500/10'}`}>
            {['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'][months.indexOf(m)]}
          </span>
        ))}
      </div>
      <span className="text-[11px] text-slate-400 whitespace-nowrap">{months.filter((m) => have.includes(m)).length}/12</span>
    </div>
  );
}

function UploadStep({ ret, rid, onChanged, onNext, onOpenConnect }) {
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState('');
  const [unit, setUnit] = useState('');
  const [drag, setDrag] = useState(false);
  const [results, setResults] = useState([]);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const [confirmDel, setConfirmDel] = useState(null);
  const fileRef = useRef(null);

  const start = Number(ret.fy.slice(0, 4));
  const months = [...Array(9)].map((_, i) => `${String(i + 4).padStart(2, '0')}${start}`).concat([1, 2, 3].map((m) => `0${m}${start + 1}`));
  const docs = (ret.documents || []).filter((d) => !d.purged);
  const periodsOf = (types) => [...new Set(docs.filter((d) => types.includes(d.doc_type)).flatMap((d) => d.periods || []))];
  const has = (t) => docs.some((d) => d.doc_type === t);

  const upload = async (files) => {
    if (!files?.length) return;
    setBusy(true);
    try {
      const { docs: read, failed } = await sendToReturn(rid, files, hint, unit);
      setResults(read);
      if (failed.length) toast.error(whatFailed(failed, (e) => errText(e, 'upload failed')), { duration: 10000 });
      const good = read.filter((d) => !d.duplicate && d.doc_type !== 'UNKNOWN').length;
      toast.success(`${good} file(s) recognised`);
      await onChanged();
    } catch (e) {
      toast.error(errText(e, 'Upload failed.'));
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const del = async () => {
    await api.delete(`/gst-annual/returns/${rid}/docs/${confirmDel.id}`);
    setConfirmDel(null);
    onChanged();
  };

  const checklist = [
    ['GSTR-1 for all 12 months (+ Apr–Oct of next year for amendments)', periodsOf(['GSTR1_JSON']).length >= 12],
    ['GSTR-3B for all 12 months', periodsOf(['GSTR3B_JSON']).length >= 12],
    ['GSTR-2B for all 12 months (+ Apr–Oct of next year for Table 8A / 13)', periodsOf(['GSTR2B_JSON', 'GSTR2B_EXCEL']).length >= 12],
    ['Sales register', has('SALES_REGISTER')], ['Purchase register (with payment dates for Rule 37)', has('PURCHASE_REGISTER')],
    ['Trial balance (advances, unbilled revenue)', has('TRIAL_BALANCE')], ['Fixed asset register (capital goods ITC)', has('FIXED_ASSET_REGISTER')],
    ['Audited financial statements (9C Table 5A)', has('AUDITED_FINANCIALS_PDF') || has('TRIAL_BALANCE')],
  ];

  return (
    <div className="grid xl:grid-cols-3 gap-4">
      <div className="xl:col-span-2 space-y-4">
        <div className={`${card} p-5`}>
          <div
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}
            onClick={() => !busy && fileRef.current?.click()}
            className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-colors ${drag
              ? 'border-indigo-400 bg-indigo-50/60 dark:bg-indigo-500/10' : 'border-slate-200 dark:border-slate-600 hover:border-indigo-300 hover:bg-slate-50 dark:hover:bg-slate-700/30'}`}>
            {busy ? <Loader2 className="h-8 w-8 mx-auto animate-spin text-indigo-500" /> : <Upload className="h-8 w-8 mx-auto text-indigo-400" />}
            <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">{busy ? 'Reading files…' : 'Drop files or a ZIP / RAR here, or click to choose'}</p>
            <p className="text-xs text-slate-400 mt-1">Portal JSON or PDF (GSTR-1 / 3B), GSTR-2B JSON or Excel, Excel or CSV registers and trial balance, PDF financial statements, ZIP / RAR / 7z archives. Each file is recognised by its content.</p>
            <input ref={fileRef} type="file" multiple className="hidden" accept=".json,.zip,.rar,.7z,.xlsx,.xls,.xlsm,.csv,.pdf,.txt" onChange={(e) => upload(e.target.files)} />
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-slate-500">Treat files as</span>
            <select className="text-xs px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200" value={hint} onChange={(e) => setHint(e.target.value)}>
              {DOC_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <span className="text-[11px] text-slate-500 ml-2" title="For trial balance, fixed asset register and audited statements">Amounts are in</span>
            <select className="text-xs px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200" value={unit} onChange={(e) => setUnit(e.target.value)}>
              {UNIT_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <button className={`${btnGhost} ml-auto`} onClick={() => setSessionsOpen(true)}><Link2 className="h-3.5 w-3.5" />Use a saved GST Sphere 2B reconciliation</button>
          </div>
          {results.length > 0 && (
            <div className="mt-3 space-y-1">
              {results.map((r, i) => (
                <div key={i} className="text-xs flex items-center gap-2">
                  {r.duplicate ? <RotateCcw className="h-3.5 w-3.5 text-slate-400" /> : r.doc_type === 'UNKNOWN' ? <AlertTriangle className="h-3.5 w-3.5 text-amber-500" /> : <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />}
                  <span className="font-medium">{r.filename}</span><span className="text-slate-400">→ {r.label || r.doc_type}</span>
                  {r.record_count != null && <span className="text-slate-400">· {r.record_count} records</span>}
                  {r.doc_type === 'TRIAL_BALANCE' && r.meta?.unit_source && <span className="text-slate-500">· unit: {r.meta.unit_source}{r.meta.sales != null ? ` · sales read ₹${Number(r.meta.sales).toLocaleString('en-IN', { maximumFractionDigits: 2 })}` : ''}</span>}
                  {(r.warnings || []).map((w, j) => <span key={j} className="text-amber-600">· {w}</span>)}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className={`${card} overflow-hidden`}>
          <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center">
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Document vault ({docs.length})</h3>
          </div>
          {docs.length === 0 ? <p className="p-6 text-sm text-slate-500">Nothing uploaded yet.</p> : (
            <div className="overflow-x-auto max-h-[420px]">
              <table className="w-full">
                <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
                  <th className={th}>Document</th><th className={th}>File</th><th className={`${th} text-right`}>Records</th><th className={th}>Periods</th><th className={th}>Notes</th><th className={th} />
                </tr></thead>
                <tbody>
                  {docs.map((d) => (
                    <tr key={d.id} className="border-t border-slate-100 dark:border-slate-700/60">
                      <td className={`${td} font-medium`}>{d.label}{d.source === 'gst_sphere_session' && <Pill className="ml-1 bg-indigo-50 text-indigo-600">GST Sphere</Pill>}</td>
                      <td className={`${td} max-w-[220px] truncate`} title={d.filename}>{d.filename}</td>
                      <td className={`${td} ${num}`}>{d.record_count}</td>
                      <td className={`${td} text-slate-500`}>{(d.periods || []).length > 3 ? `${period(d.periods[0])} … ${period(d.periods[d.periods.length - 1])}` : (d.periods || []).map(period).join(', ')}</td>
                      <td className={`${td} text-amber-600 max-w-[260px] truncate`} title={(d.warnings || []).join('\n')}>{(d.warnings || []).join('; ')}</td>
                      <td className={td}><button className="p-1 rounded hover:bg-rose-50 dark:hover:bg-rose-500/10" onClick={() => setConfirmDel(d)} title="Remove"><Trash2 className="h-3.5 w-3.5 text-rose-500" /></button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      <div className="space-y-4">
        <PortalCard ret={ret} rid={rid} onChanged={onChanged} onOpenConnect={onOpenConnect} />
        <div className={`${card} p-5 space-y-2`}>
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Month coverage</h3>
          <Coverage label="GSTR-1" have={periodsOf(['GSTR1_JSON'])} months={months} />
          <Coverage label="GSTR-3B" have={periodsOf(['GSTR3B_JSON'])} months={months} />
          <Coverage label="GSTR-2B" have={periodsOf(['GSTR2B_JSON', 'GSTR2B_EXCEL'])} months={months} />
        </div>
        <div className={`${card} p-5`}>
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 mb-2">Checklist</h3>
          <ul className="space-y-1.5">
            {checklist.map(([l, ok]) => (
              <li key={l} className="flex items-start gap-2 text-xs">
                {ok ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 mt-px flex-shrink-0" /> : <span className="h-3.5 w-3.5 rounded-full border border-slate-300 mt-px flex-shrink-0" />}
                <span className={ok ? 'text-slate-600 dark:text-slate-300' : 'text-slate-400'}>{l}</span>
              </li>
            ))}
          </ul>
          <button className={`${btnPrimary} w-full justify-center mt-4`} disabled={!docs.length} onClick={onNext}><Bot className="h-3.5 w-3.5" />Reconcile again with these files</button>
          <p className="text-[11px] text-slate-400 mt-2">Missing documents only leave the related tables for manual entry; you can add them later and recompute.</p>
        </div>
      </div>

      <SessionsDialog open={sessionsOpen} gstin={ret.gstin} rid={rid} onClose={() => setSessionsOpen(false)} onLinked={() => { setSessionsOpen(false); onChanged(); }} />
      <Confirm open={!!confirmDel} title="Remove document" danger confirmLabel="Remove" onClose={() => setConfirmDel(null)} onConfirm={del}
        body={<p>Remove <b>{confirmDel?.filename}</b> and its {confirmDel?.record_count} records from this workspace?</p>} />
    </div>
  );
}

function PortalCard({ ret, rid, onChanged, onOpenConnect }) {
  const [busy, setBusy] = useState(false);
  const [gsp, setGsp] = useState(false);
  const pull = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(`/gst-annual/returns/${rid}/pull-inbox`);
      toast.success(data.added ? `${data.added} document(s) added from the portal inbox` : 'Nothing new in the portal inbox for this GSTIN and year');
      onChanged();
    } catch (e) { toast.error(errText(e, 'Could not read the inbox')); } finally { setBusy(false); }
  };
  return (
    <div className={`${card} p-5`}>
      <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2"><Globe className="h-4 w-4 text-indigo-500" />From the GST portal</h3>
      <p className="text-[11px] text-slate-500 mt-1">Files downloaded with the GST Sphere Connector, or fetched through a GSP, are filed here automatically.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button className={btnPrimary} disabled={busy} onClick={pull}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Inbox className="h-3.5 w-3.5" />}Pull from portal inbox</button>
        <button className={btnGhost} onClick={() => setGsp((v) => !v)}><Zap className="h-3.5 w-3.5" />Fetch via GSP</button>
        {onOpenConnect && <button className={btnGhost} onClick={onOpenConnect}><Link2 className="h-3.5 w-3.5" />Browser extension</button>}
      </div>
      {gsp && <div className="mt-3 pt-3 border-t border-slate-100 dark:border-slate-700"><GspFetch gstin={ret.gstin} fy={ret.fy} compactMode onDone={() => onChanged()} /></div>}
    </div>
  );
}

function SessionsDialog({ open, gstin, rid, onClose, onLinked }) {
  const [rows, setRows] = useState(null);
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState('');
  useEffect(() => {
    if (!open) return;
    setRows(null);
    api.get('/gst-annual/sessions', { params: all ? {} : { gstin } }).then((r) => setRows(r.data || [])).catch(() => setRows([]));
  }, [open, all, gstin]);
  const link = async (id) => {
    setBusy(id);
    try {
      const { data } = await api.post(`/gst-annual/returns/${rid}/link-session`, { session_id: id });
      toast.success(`${(data.documents || []).length} document(s) added from the session`);
      onLinked();
    } catch (e) { toast.error(errText(e, 'Could not use that session.')); } finally { setBusy(''); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Saved GST Sphere reconciliations" wide>
      <p className="text-xs text-slate-500 mb-3">A saved Books vs GSTR-2B reconciliation brings in its GSTR-2B and purchase invoices for that month.</p>
      <label className="text-xs flex items-center gap-2 mb-3"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Show sessions of all GSTINs</label>
      {rows === null ? <Loader2 className="h-5 w-5 animate-spin text-slate-400" /> : rows.length === 0 ? <p className="text-sm text-slate-500">No saved sessions{all ? '' : ` for ${gstin}`}.</p> : (
        <table className="w-full">
          <thead><tr><th className={th}>Period</th><th className={th}>Client</th><th className={th}>GSTIN</th><th className={th}>Saved</th><th className={th} /></tr></thead>
          <tbody>{rows.map((s) => (
            <tr key={s.id} className="border-t border-slate-100 dark:border-slate-700">
              <td className={td}>{s.period}</td><td className={td}>{s.client_name}</td><td className={`${td} font-mono`}>{s.client_gstin}</td>
              <td className={`${td} text-slate-400`}>{when(s.created_at)}</td>
              <td className={td}><button className={btnPrimary} disabled={!!busy} onClick={() => link(s.id)}>{busy === s.id && <Loader2 className="h-3 w-3 animate-spin" />}Use</button></td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </Modal>
  );
}

/* ── reconciliation views ─────────────────────────────────────────────── */

function DiffCell({ v }) {
  const n = n2(v);
  return <td className={`${td} ${num} ${Math.abs(n) >= 1 ? (n > 0 ? 'text-rose-600 font-semibold' : 'text-amber-600 font-semibold') : 'text-slate-300'}`}>{fmt0(n)}</td>;
}

function OutwardRecon({ data, rid }) {
  const o = data.outward;
  return (
    <div className="space-y-4">
      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Monthly matrix — tax liability</h3>
          <p className="text-[11px] text-slate-400">Red: GSTR-1 tax higher than GSTR-3B (short payment — pay through DRC-03 with interest).</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-slate-50 dark:bg-slate-900/40"><tr>
              <th className={th}>Month</th><th className={`${th} text-right`}>Books taxable</th><th className={`${th} text-right`}>GSTR-1 taxable</th>
              <th className={`${th} text-right`}>Books tax</th><th className={`${th} text-right`}>GSTR-1 tax</th><th className={`${th} text-right`}>GSTR-3B tax</th>
              <th className={`${th} text-right`}>GSTR-1 − 3B</th><th className={`${th} text-right`}>Books − GSTR-1</th>
            </tr></thead>
            <tbody>
              {o.months.map((m) => (
                <tr key={m.period} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className={`${td} font-medium`}>{period(m.period)}</td>
                  <td className={`${td} ${num}`}>{fmt0(m.books.txval)}</td><td className={`${td} ${num}`}>{fmt0(m.gstr1.txval)}</td>
                  <td className={`${td} ${num}`}>{fmt0(taxOf(m.books))}</td><td className={`${td} ${num}`}>{fmt0(taxOf(m.gstr1))}</td>
                  <td className={`${td} ${num}`}>{m.has_3b ? fmt0(taxOf(m.gstr3b)) : <span className="text-rose-400">missing</span>}</td>
                  <DiffCell v={m.g1_vs_3b_tax} /><DiffCell v={m.books_vs_g1_tax} />
                </tr>
              ))}
              <tr className="border-t-2 border-slate-200 dark:border-slate-600 font-semibold">
                <td className={td}>Year</td>
                {[(m) => m.books.txval, (m) => m.gstr1.txval, (m) => taxOf(m.books), (m) => taxOf(m.gstr1), (m) => taxOf(m.gstr3b)].map((f, k) => (
                  <td key={k} className={`${td} ${num}`}>{fmt0(o.months.reduce((s, m) => s + f(m), 0))}</td>
                ))}
                <DiffCell v={o.months.reduce((s, m) => s + n2(m.g1_vs_3b_tax), 0)} /><DiffCell v={o.months.reduce((s, m) => s + n2(m.books_vs_g1_tax), 0)} />
              </tr>
            </tbody>
          </table>
        </div>
        <div className="px-5 py-2 text-[11px] text-slate-500 border-t border-slate-100 dark:border-slate-700">
          B2C (state / rate summary): books ₹{fmt0(o.b2c.books.txval)} · GSTR-1 ₹{fmt0(o.b2c.gstr1.txval)} — difference ₹{fmt0(o.b2c.gstr1.txval - o.b2c.books.txval)}
          {o.spillover?.length > 0 && <> · {o.spillover.length} document(s) of the year reported in next year's GSTR-1 (Tables 10/11)</>}
        </div>
      </div>
      <InvoiceTable rid={rid} kind="outward" portalLabel="GSTR-1" />
    </div>
  );
}

function InwardRecon({ data, rid }) {
  const i = data.inward;
  return (
    <div className="space-y-4">
      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Monthly matrix — ITC</h3>
          <p className="text-[11px] text-slate-400">Negative 3B − 2B: credit claimed in GSTR-3B beyond what GSTR-2B shows (section 16(2)(aa)).</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-slate-50 dark:bg-slate-900/40"><tr>
              <th className={th}>Month</th><th className={`${th} text-right`}>Books ITC</th><th className={`${th} text-right`}>GSTR-2B ITC</th>
              <th className={`${th} text-right`}>GSTR-3B ITC</th><th className={`${th} text-right`}>2B − 3B</th><th className={`${th} text-right`}>2B − Books</th>
            </tr></thead>
            <tbody>
              {i.months.map((m) => (
                <tr key={m.period} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className={`${td} font-medium`}>{period(m.period)}</td>
                  <td className={`${td} ${num}`}>{fmt0(taxOf(m.books))}</td><td className={`${td} ${num}`}>{fmt0(taxOf(m.gstr2b))}</td>
                  <td className={`${td} ${num}`}>{m.has_3b ? fmt0(taxOf(m.gstr3b_itc)) : <span className="text-rose-400">missing</span>}</td>
                  <DiffCell v={-n2(m.itc_3b_vs_2b)} /><DiffCell v={-n2(m.books_vs_2b)} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {(i.prior_fy_2b?.length > 0 || i.next_fy_2b?.length > 0) && (
          <div className="px-5 py-2 text-[11px] text-slate-500 border-t border-slate-100 dark:border-slate-700">
            {i.prior_fy_2b?.length > 0 && <>Previous-year invoices in this year's 2B: {i.prior_fy_2b.length} (ITC ₹{fmt0(i.prior_fy_2b.reduce((s, r) => s + taxOf(r), 0))}, Table 6A1/8A). </>}
            {i.next_fy_2b?.length > 0 && <>This year's invoices in next year's 2B: {i.next_fy_2b.length} (ITC ₹{fmt0(i.next_fy_2b.reduce((s, r) => s + taxOf(r), 0))}, Tables 8A/8C/13).</>}
          </div>
        )}
      </div>
      <InvoiceTable rid={rid} kind="inward" portalLabel="GSTR-2B" />
    </div>
  );
}

function InvoiceTable({ rid, kind, portalLabel }) {
  const [status, setStatus] = useState('mismatch');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [res, setRes] = useState(null);
  useEffect(() => {
    const t = setTimeout(() => {
      api.get(`/gst-annual/returns/${rid}/recon/${kind}`, { params: { status, search, page, page_size: 50 } })
        .then((r) => setRes(r.data)).catch(() => setRes({ rows: [], total: 0 }));
    }, 250);
    return () => clearTimeout(t);
  }, [rid, kind, status, search, page]);
  const pages = res ? Math.max(1, Math.ceil(res.total / 50)) : 1;
  return (
    <div className={`${card} overflow-hidden`}>
      <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 mr-2">Invoices</h3>
        {['', 'mismatch', 'books_only', 'portal_only', 'matched'].map((s) => (
          <button key={s} onClick={() => { setStatus(s); setPage(1); }} className={`px-2.5 py-1 rounded-full text-[11px] font-medium border ${status === s
            ? 'bg-indigo-600 border-indigo-600 text-white' : 'border-slate-200 dark:border-slate-600 text-slate-500'}`}>{s ? STATUS_LABEL[s] : 'All'}</button>
        ))}
        <div className="relative ml-auto">
          <Search className="h-3.5 w-3.5 absolute left-2.5 top-2 text-slate-400" />
          <input style={compact} className="pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-60"
            placeholder="Invoice no, party or GSTIN" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
        </div>
      </div>
      <div className="overflow-x-auto max-h-[480px]">
        <table className="w-full">
          <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
            <th className={th}>Status</th><th className={th}>Match</th><th className={th}>Party</th><th className={th}>GSTIN</th><th className={th}>Invoice</th><th className={th}>Date</th>
            <th className={`${th} text-right`}>Books taxable</th><th className={`${th} text-right`}>Books tax</th>
            <th className={`${th} text-right`}>{portalLabel} taxable</th><th className={`${th} text-right`}>{portalLabel} tax</th><th className={`${th} text-right`}>Tax diff</th>
          </tr></thead>
          <tbody>
            {!res ? <tr><td colSpan={11} className="p-6 text-center"><Loader2 className="h-4 w-4 animate-spin inline text-slate-400" /></td></tr>
              : res.rows.length === 0 ? <tr><td colSpan={11} className="p-6 text-center text-xs text-slate-400">No invoices.</td></tr>
                : res.rows.map((r, k) => (
                  <tr key={k} className="border-t border-slate-100 dark:border-slate-700/60">
                    <td className={td}><Pill className={STATUS_STYLE[r.status]}>{STATUS_LABEL[r.status]}</Pill>{r.spillover && <Pill className="ml-1 bg-slate-100 text-slate-500">Next yr</Pill>}</td>
                    <td className={`${td} text-slate-400`}>{r.how}</td>
                    <td className={`${td} max-w-[180px] truncate`}>{r.name}</td><td className={`${td} font-mono text-[11px]`}>{r.gstin}</td>
                    <td className={td}>{r.inv_no}{r.portal && r.books && r.portal.inv_no !== r.books.inv_no && <div className="text-[10px] text-slate-400">portal: {r.portal.inv_no}</div>}</td>
                    <td className={td}>{r.date}</td>
                    <td className={`${td} ${num}`}>{r.books ? fmt(r.books.txval) : '–'}</td><td className={`${td} ${num}`}>{r.books ? fmt(taxOf(r.books)) : '–'}</td>
                    <td className={`${td} ${num}`}>{r.portal ? fmt(r.portal.txval) : '–'}</td><td className={`${td} ${num}`}>{r.portal ? fmt(taxOf(r.portal)) : '–'}</td>
                    <DiffCell v={taxOf(r.diff)} />
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {res && res.total > 50 && (
        <div className="px-5 py-2 flex items-center gap-2 text-xs text-slate-500 border-t border-slate-100 dark:border-slate-700">
          {res.total} invoices · page {page} of {pages}
          <button className={`${btnGhost} ml-auto`} disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
          <button className={btnGhost} disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
        </div>
      )}
    </div>
  );
}

function ItcClassification({ data, rid, onChanged }) {
  const cls = data.classification;
  const [filter, setFilter] = useState('');
  const [low, setLow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(200);
  const lines = useMemo(() => cls.lines.filter((l) => (!filter || l.itc_type === filter) && (!low || l.confidence < 0.7)), [cls.lines, filter, low]);
  const setType = async (line, type) => {
    try {
      await api.put(`/gst-annual/returns/${rid}/classification`, { line_id: line.id, itc_type: type });
      toast.success(`${line.inv_no} → ${ITC_LABEL[type]}`);
      onChanged();
    } catch (e) { toast.error(errText(e, 'Could not save.')); }
  };
  const ai = async () => {
    setBusy(true);
    try {
      const { data: d } = await api.post(`/gst-annual/returns/${rid}/ai/classify`);
      toast.success(`AI classified ${d.classified} line(s)`);
      onChanged();
    } catch (e) { toast.error(errText(e, 'AI classification failed.')); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <div className="grid tablet:grid-cols-3 gap-3">
        {['ip', 'cg', 'is'].map((k) => (
          <Kpi key={k} label={`6B · ${ITC_LABEL[k]}`} value={`₹${fmt0(taxOf(cls.totals[k]))}`} sub={`${cls.lines.filter((l) => l.itc_type === k).length} lines · taxable ₹${fmt0(cls.totals[k].txval)}`} tone="indigo" />
        ))}
      </div>
      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 mr-2">Purchase lines</h3>
          {[['', 'All'], ['ip', 'Inputs'], ['cg', 'Capital goods'], ['is', 'Input services']].map(([v, l]) => (
            <button key={v} onClick={() => setFilter(v)} className={`px-2.5 py-1 rounded-full text-[11px] font-medium border ${filter === v ? 'bg-indigo-600 border-indigo-600 text-white' : 'border-slate-200 dark:border-slate-600 text-slate-500'}`}>{l}</button>
          ))}
          <label className="text-[11px] text-slate-500 flex items-center gap-1 ml-2"><input type="checkbox" checked={low} onChange={(e) => setLow(e.target.checked)} />Low confidence only ({cls.low_confidence})</label>
          <button className={`${btnPrimary} ml-auto`} disabled={busy} onClick={ai}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}AI classify uncertain lines</button>
        </div>
        <div className="overflow-x-auto max-h-[520px]">
          <table className="w-full">
            <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
              <th className={th}>Supplier</th><th className={th}>Invoice</th><th className={th}>Ledger / description</th><th className={th}>HSN</th>
              <th className={`${th} text-right`}>ITC</th><th className={th}>Type</th><th className={th}>Why</th><th className={`${th} text-right`}>Conf.</th>
            </tr></thead>
            <tbody>
              {lines.slice(0, show).map((l) => (
                <tr key={l.id} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className={`${td} max-w-[160px] truncate`}>{l.name}</td><td className={td}>{l.inv_no}<div className="text-[10px] text-slate-400">{l.date}</div></td>
                  <td className={`${td} max-w-[220px] truncate`} title={`${l.ledger} — ${l.desc}`}>{l.ledger}<div className="text-[10px] text-slate-400 truncate">{l.desc}</div></td>
                  <td className={`${td} font-mono`}>{l.hsn}</td><td className={`${td} ${num}`}>{fmt(l.tax)}</td>
                  <td className={td}>
                    <select style={compact} value={l.itc_type} onChange={(e) => setType(l, e.target.value)} className="text-xs px-1.5 py-1 rounded border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200">
                      {Object.entries(ITC_LABEL).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                    </select>
                  </td>
                  <td className={`${td} text-slate-500 max-w-[200px] truncate`} title={l.reason}>{l.reason}</td>
                  <td className={`${td} ${num} ${l.confidence < 0.7 ? 'text-amber-600 font-semibold' : 'text-slate-400'}`}>{Math.round(l.confidence * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          {lines.length > show && <div className="p-3 text-center"><button className={btnGhost} onClick={() => setShow((s) => s + 300)}>Show more ({lines.length - show} left)</button></div>}
        </div>
      </div>
    </div>
  );
}

function Exceptions({ data, rid, onDrill }) {
  const { rule37: r37, rule42_43: r4243, classification: cls, hsn_validation: hv } = data;
  const [hsnAi, setHsnAi] = useState(null);
  const [busy, setBusy] = useState(false);
  const askHsn = async () => {
    setBusy(true);
    try { const { data: d } = await api.post(`/gst-annual/returns/${rid}/ai/hsn`); setHsnAi(d.suggestions || []); } catch (e) { toast.error(errText(e, 'HSN suggestions unavailable.')); } finally { setBusy(false); }
  };
  return (
    <div className="grid xl:grid-cols-2 gap-4">
      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center">
          <div><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Blocked credit — section 17(5)</h3>
            <p className="text-[11px] text-slate-400">Goes to GSTR-9 Table 7E (and 9C Table 12/14).</p></div>
          <span className="ml-auto text-sm font-bold text-rose-600">₹{fmt0(cls.blocked.reduce((s, b) => s + taxOf(b), 0))}</span>
        </div>
        <div className="overflow-x-auto max-h-[340px]">
          <table className="w-full"><thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
            <th className={th}>Section</th><th className={th}>Supplier / invoice</th><th className={th}>Ledger</th><th className={`${th} text-right`}>ITC</th></tr></thead>
            <tbody>{cls.blocked.length === 0 ? <tr><td colSpan={4} className="p-4 text-xs text-slate-400 text-center">None found.</td></tr> : cls.blocked.map((b) => (
              <tr key={b.id} className="border-t border-slate-100 dark:border-slate-700/60">
                <td className={td}><Pill className="bg-rose-50 text-rose-700">{b.section}</Pill><div className="text-[10px] text-slate-400 mt-0.5">{b.reason}</div></td>
                <td className={td}>{b.name}<div className="text-[10px] text-slate-400">{b.inv_no} · {b.date}</div></td>
                <td className={`${td} max-w-[180px] truncate`} title={b.desc}>{b.ledger}</td><td className={`${td} ${num}`}>{fmt(taxOf(b))}</td>
              </tr>))}</tbody></table>
        </div>
      </div>

      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center">
          <div><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Rule 37 — unpaid beyond 180 days</h3>
            <p className="text-[11px] text-slate-400">{r37.has_payment_data ? 'From payment dates / outstanding in the purchase register.' : 'Add a payment-date or outstanding column to the purchase register to test this.'}</p></div>
          <span className="ml-auto text-sm font-bold text-rose-600">₹{fmt0(taxOf(r37.total))}</span>
        </div>
        <div className="overflow-x-auto max-h-[340px]">
          <table className="w-full"><thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
            <th className={th}>Supplier / invoice</th><th className={`${th} text-right`}>Days</th><th className={th}>Paid on</th><th className={`${th} text-right`}>Outstanding</th><th className={`${th} text-right`}>ITC to reverse</th></tr></thead>
            <tbody>{r37.rows.length === 0 ? <tr><td colSpan={5} className="p-4 text-xs text-slate-400 text-center">None.</td></tr> : r37.rows.map((x) => (
              <tr key={x.id} className="border-t border-slate-100 dark:border-slate-700/60">
                <td className={td}>{x.name}<div className="text-[10px] text-slate-400">{x.inv_no} · {x.date}</div></td>
                <td className={`${td} ${num} text-rose-600`}>{x.days}</td><td className={td}>{x.payment_date || 'Unpaid'}</td>
                <td className={`${td} ${num}`}>{fmt(x.outstanding)}</td><td className={`${td} ${num}`}>{fmt(taxOf(x))}</td>
              </tr>))}</tbody></table>
        </div>
      </div>

      <div className={`${card} p-5`}>
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Rules 42 / 43 — common credit (estimate)</h3>
        <p className="text-[11px] text-slate-400 mb-3">{r4243.note}</p>
        <div className="grid grid-cols-3 gap-3 text-xs">
          <div><div className="text-slate-400">Exempt ÷ total turnover</div><div className="font-semibold text-slate-700 dark:text-slate-200">{(n2(r4243.ratio) * 100).toFixed(3)}%</div>
            <div className="text-[10px] text-slate-400">₹{fmt0(r4243.exempt_turnover)} of ₹{fmt0(r4243.total_turnover)}</div></div>
          <div><div className="text-slate-400">Rule 42 (inputs, services)</div><div className="font-semibold text-slate-700 dark:text-slate-200">₹{fmt0(taxOf(r4243.rule42))}</div></div>
          <div><div className="text-slate-400">Rule 43 (capital goods)</div><div className="font-semibold text-slate-700 dark:text-slate-200">₹{fmt0(taxOf(r4243.rule43))}</div></div>
        </div>
        <p className="text-[11px] text-slate-400 mt-3">Shown in GSTR-9 Table 7C / 7D. Override there if the annual true-up was already done in GSTR-3B.</p>
      </div>

      <div className={`${card} p-5`}>
        <div className="flex items-center">
          <div><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">HSN validator (Tables 17 / 18)</h3>
            <p className="text-[11px] text-slate-400">{hv.required_digits}-digit HSN required for this turnover.</p></div>
          {hv.issues.length > 0 && <button className={`${btnGhost} ml-auto`} disabled={busy} onClick={askHsn}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}Suggest codes</button>}
        </div>
        {hv.issues.length === 0 ? <p className="text-xs text-emerald-600 mt-3 flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5" />All HSN / SAC codes have the required digits and a single rate.</p> : (
          <ul className="mt-3 space-y-1.5 max-h-[240px] overflow-auto">
            {hv.issues.map((x, k) => (
              <li key={k} className="text-xs border border-amber-200 dark:border-amber-500/30 bg-amber-50/50 dark:bg-amber-500/5 rounded-lg px-3 py-1.5">
                <span className="font-mono font-semibold">{x.hsn || '(blank)'}</span> {x.desc && <span className="text-slate-500">· {x.desc}</span>} <span className="text-slate-400">· ₹{fmt0(x.txval)}</span>
                <div className="text-amber-700 dark:text-amber-300">{(x.problems || []).join('; ')}</div>
                {hsnAi && hsnAi.filter((s) => s.key === `${x.hsn}|${k}`).map((s, j) => <div key={j} className="text-indigo-600">AI suggests <b className="font-mono">{s.hsn}</b>{s.rate != null ? ` @ ${s.rate}%` : ''}{s.note ? ` — ${s.note}` : ''}</div>)}
              </li>
            ))}
          </ul>
        )}
        <button className={`${btnGhost} mt-3`} onClick={() => onDrill({ form: 'gstr9', row: '7E', label: 'Blocked credit (Table 7E)' })}><Eye className="h-3.5 w-3.5" />Vouchers behind 7E</button>
      </div>
    </div>
  );
}

/* ── review grid shared by GSTR-9 and GSTR-9C ──────────────────────────── */

function ReviewGrid({ rows, form, rid, colLabels, onChanged, onDrill, mode }) {
  const [drafts, setDrafts] = useState({});
  const [saving, setSaving] = useState('');
  const [reason, setReason] = useState('');
  const gridRef = useRef(null);
  const cols = useMemo(() => {
    const order = Object.keys(colLabels);
    return [...new Set(rows.flatMap((r) => r.cols))].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  }, [rows, colLabels]);
  const editable = rows.filter((r) => r.editable);

  const commit = async (row, col, raw) => {
    const key = `${row.id}.${col}`;
    const value = raw === '' || raw === null ? null : Number(String(raw).replace(/,/g, ''));
    setDrafts((d) => { const x = { ...d }; delete x[key]; return x; });
    if (value !== null && Number.isNaN(value)) { toast.error('Enter a number'); return; }
    if (value !== null && Math.abs(value - n2(row.final[col])) < 0.005 && !row.overridden.includes(col)) return;
    setSaving(key);
    try {
      await api.put(`/gst-annual/returns/${rid}/cells`, { form, row: row.id, col, value, reason });
      await onChanged();
    } catch (e) { toast.error(errText(e, 'Could not save the figure.')); } finally { setSaving(''); }
  };
  const applySide = async (row, side) => {
    const src = row[side] || {};
    setSaving(row.id);
    try {
      for (const c of row.cols) await api.put(`/gst-annual/returns/${rid}/cells`, { form, row: row.id, col: c, value: n2(src[c]), reason: reason || `Use ${side} figure` });
      await onChanged();
    } catch (e) { toast.error(errText(e, 'Could not save.')); } finally { setSaving(''); }
  };
  const reset = async (row) => {
    setSaving(row.id);
    try {
      for (const c of row.overridden) await api.put(`/gst-annual/returns/${rid}/cells`, { form, row: row.id, col: c, value: null, reason: 'Reset to computed' });
      await onChanged();
    } finally { setSaving(''); }
  };
  const move = (e, ri, ci) => {
    const go = (r, c) => { const el = gridRef.current?.querySelector(`[data-nav="${r}:${c}"]`); if (el) { e.preventDefault(); el.focus(); el.select?.(); } };
    if (e.key === 'ArrowDown' || e.key === 'Enter') go(ri + 1, ci);
    else if (e.key === 'ArrowUp') go(ri - 1, ci);
    else if (e.key === 'ArrowRight' && e.target.selectionStart === e.target.value.length) go(ri, ci + 1);
    else if (e.key === 'ArrowLeft' && e.target.selectionStart === 0) go(ri, ci - 1);
    else if (e.key === 'Escape') { setDrafts({}); e.target.blur(); }
  };
  const differs = (r) => r.portal && r.books && r.cols.some((c) => Math.abs(n2(r.portal[c]) - n2(r.books[c])) >= 1);

  return (
    <div ref={gridRef}>
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <input style={compact} className="text-xs px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-80"
          placeholder="Reason recorded with your next edits (audit trail)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <span className="text-[11px] text-slate-400">↑ ↓ Enter move between Final cells · Esc cancels · blank = back to computed</span>
      </div>
      <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-xl">
        <table className="w-full">
          <thead className="bg-slate-50 dark:bg-slate-900/40"><tr>
            <th className={`${th} w-[34%]`}>Particulars</th><th className={th}>Source</th>
            {cols.map((c) => <th key={c} className={`${th} text-right`}>{colLabels[c] || c}</th>)}<th className={th} />
          </tr></thead>
          <tbody>
            {rows.map((r) => {
              const ri = editable.indexOf(r);
              const showCompare = mode === 'compare' && !r.computed && (r.portal || r.books);
              const sides = showCompare ? [['portal', 'Portal', 'text-sky-600'], ['books', 'AI Books', 'text-violet-600']].filter(([k]) => r[k]) : [];
              const span = 1 + sides.length;
              return (
                <React.Fragment key={r.id}>
                  {sides.map(([k, l, tone], si) => (
                    <tr key={k} className={`${si === 0 ? 'border-t border-slate-200 dark:border-slate-700' : ''} ${k === 'books' && differs(r) ? 'bg-amber-50/40 dark:bg-amber-500/5' : ''}`}>
                      {si === 0 && (
                        <td rowSpan={span} className="px-2.5 py-1.5 align-top text-xs text-slate-700 dark:text-slate-200">
                          <RowLabel r={r} onDrill={onDrill} form={form} />
                        </td>
                      )}
                      <td className={`px-2 py-1 text-[10px] font-semibold ${tone}`}>{l}</td>
                      {cols.map((c) => <td key={c} className={`px-2.5 py-1 text-[11px] ${num} text-slate-500`}>{r.cols.includes(c) && r[k] ? fmt(r[k][c]) : ''}</td>)}
                      <td className="px-1.5 py-1 whitespace-nowrap">
                        {r.editable && differs(r) && <button className="text-[10px] text-indigo-600 hover:underline" disabled={!!saving} onClick={() => applySide(r, k)}>use</button>}
                      </td>
                    </tr>
                  ))}
                  <tr className={`${showCompare ? 'border-b' : 'border-t'} border-slate-200 dark:border-slate-700 ${r.computed ? 'bg-indigo-50/50 dark:bg-indigo-500/5' : ''}`}>
                    {!showCompare && <td className="px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200"><RowLabel r={r} onDrill={onDrill} form={form} /></td>}
                    <td className={`px-2 py-1 text-[10px] font-semibold ${r.computed ? 'text-indigo-600' : 'text-emerald-600'}`}>{r.computed ? 'Formula' : 'Final'}</td>
                    {cols.map((c, ci) => {
                      if (!r.cols.includes(c)) return <td key={c} />;
                      const key = `${r.id}.${c}`;
                      const over = r.overridden.includes(c);
                      if (!r.editable || (r.readonly_cols || []).includes(c)) return <td key={c} className={`px-2.5 py-1.5 text-xs ${num} ${r.computed ? 'font-semibold text-indigo-700 dark:text-indigo-300' : 'text-slate-700 dark:text-slate-200'} ${n2(r.final[c]) < -0.5 ? 'text-rose-600' : ''}`}>{fmt(r.final[c])}</td>;
                      return (
                        <td key={c} className="px-1 py-0.5">
                          <input data-nav={`${ri}:${ci}`} style={compact}
                            value={drafts[key] ?? (Math.abs(n2(r.final[c])) < 0.005 && !over ? '' : fmt(r.final[c]))}
                            placeholder="0.00"
                            onFocus={(e) => { if (drafts[key] === undefined) { const raw = Math.abs(n2(r.final[c])) < 0.005 && !over ? '' : n2(r.final[c]).toFixed(2); setDrafts((d) => ({ ...d, [key]: raw })); requestAnimationFrame(() => e.target.select()); } }}
                            onChange={(e) => setDrafts((d) => ({ ...d, [key]: e.target.value }))}
                            onBlur={(e) => {
                              const raw = drafts[key];
                              if (raw === undefined) return;
                              const unchanged = (raw === '' && Math.abs(n2(r.final[c])) < 0.005 && !over) || (raw !== '' && Math.abs(Number(String(raw).replace(/,/g, '')) - n2(r.final[c])) < 0.005);
                              if (unchanged) { setDrafts((d) => { const x = { ...d }; delete x[key]; return x; }); return; }
                              commit(r, c, e.target.value);
                            }}
                            onKeyDown={(e) => move(e, ri, ci)}
                            className={`w-full min-w-[136px] text-right tabular-nums text-xs px-2 py-1 rounded border focus:outline-none focus:ring-2 focus:ring-indigo-500/40 ${over
                              ? 'bg-yellow-50 border-yellow-300 dark:bg-yellow-500/10 dark:border-yellow-500/40' : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-600'} dark:text-slate-100`} />
                        </td>
                      );
                    })}
                    <td className="px-1.5 py-1 whitespace-nowrap">
                      {(saving === r.id || saving.startsWith(`${r.id}.`)) && <Loader2 className="h-3 w-3 animate-spin text-indigo-500 inline" />}
                      {r.overridden.length > 0 && <button title="Back to computed" className="p-0.5 rounded hover:bg-slate-100 dark:hover:bg-slate-700" onClick={() => reset(r)}><RotateCcw className="h-3 w-3 text-slate-400" /></button>}
                    </td>
                  </tr>
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function RowLabel({ r, onDrill, form }) {
  return (
    <div className="flex items-start gap-1.5">
      <span className="font-mono text-[10px] font-bold text-slate-400 mt-0.5 min-w-[34px]">{r.id}</span>
      <div className="flex-1">
        <span className={r.computed ? 'font-semibold' : ''}>{r.label}</span>
        {r.note && <div className="text-[10px] text-slate-400 leading-snug mt-0.5">{r.note}</div>}
        {r.refs && <div className="text-[10px] text-indigo-400 mt-0.5">= {r.refs.plus.join(' + ')}{r.refs.minus.length ? ` − ${r.refs.minus.join(' − ')}` : ''}</div>}
      </div>
      {r.drill && <button title="Vouchers behind this figure" className="p-0.5 rounded hover:bg-indigo-50 dark:hover:bg-slate-700" onClick={() => onDrill({ form, row: r.id, label: `${r.id} — ${r.label}` })}><Eye className="h-3.5 w-3.5 text-indigo-500" /></button>}
    </div>
  );
}

function ModeToggle({ mode, setMode }) {
  return (
    <div className="flex rounded-lg border border-slate-200 dark:border-slate-600 overflow-hidden text-[11px]">
      {[['compare', 'Portal · Books · Final'], ['final', 'Final only']].map(([v, l]) => (
        <button key={v} onClick={() => setMode(v)} className={`px-2.5 py-1 ${mode === v ? 'bg-indigo-600 text-white' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>{l}</button>
      ))}
    </div>
  );
}

/* ── Step 4: GSTR-9 ────────────────────────────────────────────────────── */

/* ── Late fee estimate for GSTR-9 (shown under Table 9) ────────────────── */

function LateFeeEstimate({ rid }) {
  const todayIso = new Date().toISOString().slice(0, 10);
  const [filedOn, setFiledOn] = useState(todayIso);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let live = true;
    setErr('');
    api.get(`/gst-annual/returns/${rid}/late-fee`, { params: { filed_on: filedOn } })
      .then((r) => { if (live) setRes(r.data); })
      .catch(() => { if (live) { setRes(null); setErr('Could not calculate the late fee.'); } });
    return () => { live = false; };
  }, [rid, filedOn]);
  return (
    <div className="mt-3 border border-slate-200 dark:border-slate-700 p-3 text-xs">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold text-slate-700 dark:text-slate-200">Late fee estimate (GSTR-9)</span>
        <label className="flex items-center gap-2 text-slate-500">If filed on
          <input type="date" value={filedOn} onChange={(e) => setFiledOn(e.target.value)}
            className="border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-xs" />
        </label>
        {res && (
          <span className="text-slate-700 dark:text-slate-200">
            Due {res.due_date} · {res.days_late} day{res.days_late === 1 ? '' : 's'} late ·
            <b className="tabular-nums"> CGST ₹{Number(res.cgst).toLocaleString('en-IN')} + SGST ₹{Number(res.sgst).toLocaleString('en-IN')} = ₹{Number(res.total).toLocaleString('en-IN')}</b>
            {res.capped ? ' (capped)' : ''}
          </span>
        )}
        {err && <span className="text-rose-600">{err}</span>}
      </div>
      {res && (
        <p className="mt-1.5 text-slate-500">
          ₹{res.per_day_per_head} a day per head, capped at {res.cap_percent_per_head}% of turnover (₹{Number(res.cap_per_head).toLocaleString('en-IN')} per head). {res.note}
          {' '}Enter the figure in the Late fee row above if it applies.
        </p>
      )}
    </div>
  );
}

function Gstr9Step({ data, rid, onChanged, onDrill, onNext }) {
  const [part, setPart] = useState('II');
  const [mode, setMode] = useState('compare');
  const g9 = data.gstr9;
  const val = (id, cols = ['txval']) => { const r = g9.find((x) => x.id === id); return r ? cols.reduce((s, c) => s + n2(r.final[c]), 0) : 0; };
  const p = G9_PARTS.find((x) => x.id === part);
  const tables = p.tables;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 tablet-md:grid-cols-4 xl:grid-cols-6 gap-3">
        <Kpi label="Turnover (5N)" value={crore(val('5N'))} tone="indigo" />
        <Kpi label="Tax payable (4N)" value={crore(val('4N', TAX))} />
        <Kpi label="ITC availed (6O)" value={crore(val('6O', TAX))} tone="emerald" />
        <Kpi label="ITC reversed (7I)" value={crore(val('7I', TAX))} tone="rose" />
        <Kpi label="Net ITC (7J)" value={crore(val('7J', TAX))} tone="emerald" />
        <Kpi label="8D (2B − availed)" value={crore(val('8D', TAX))} tone={val('8D', TAX) < -1 ? 'rose' : 'slate'} sub={val('8D', TAX) < -1 ? 'ITC availed exceeds 2B' : 'Lapsed / unclaimed credit'} />
      </div>
      <div className={`${card} p-4`}>
        <div className="flex flex-wrap items-center gap-2 mb-4">
          {G9_PARTS.map((x) => (
            <button key={x.id} onClick={() => setPart(x.id)} className={`px-3 py-1.5 rounded-lg text-xs font-medium ${part === x.id
              ? 'bg-indigo-600 text-white' : 'bg-slate-50 dark:bg-slate-700/50 text-slate-600 dark:text-slate-300 hover:bg-indigo-50'}`}>{x.label}</button>
          ))}
          <div className="ml-auto flex items-center gap-2">
            <ModeToggle mode={mode} setMode={setMode} />
            <button className={btnPrimary} onClick={onNext}>GSTR-9C <ChevronRight className="h-3.5 w-3.5" /></button>
          </div>
        </div>
        {part === 'HSN' ? <HsnTables hsn={data.hsn} hv={data.hsn_validation} /> : tables.map((t) => {
          const rows = g9.filter((r) => r.table === t);
          if (!rows.length) return null;
          return (
            <div key={t} className="mb-6">
              <h4 className="text-xs font-semibold text-slate-700 dark:text-slate-200 mb-2">{G9_TITLES[t]}</h4>
              <ReviewGrid rows={rows} form="gstr9" rid={rid} colLabels={data.col_labels} onChanged={onChanged} onDrill={onDrill} mode={mode} />
              {t === '9' && <LateFeeEstimate rid={rid} />}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function HsnTables({ hsn, hv }) {
  const block = (title, rows, books) => (
    <div className="mb-5">
      <h4 className="text-xs font-semibold text-slate-700 dark:text-slate-200 mb-2">{title}</h4>
      <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-xl max-h-[380px]">
        <table className="w-full">
          <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
            {['HSN', 'Description', 'UQC', 'Qty', 'Rate', 'Taxable', 'IGST', 'CGST', 'SGST', 'Cess'].map((h, k) => <th key={h} className={`${th} ${k >= 3 ? 'text-right' : ''}`}>{h}</th>)}
          </tr></thead>
          <tbody>
            {rows.map((r, k) => {
              const bad = hv.issues.some((x) => x.hsn === r.hsn);
              return (
                <tr key={k} className={`border-t border-slate-100 dark:border-slate-700/60 ${bad ? 'bg-amber-50/50 dark:bg-amber-500/5' : ''}`}>
                  <td className={`${td} font-mono`}>{r.hsn}</td><td className={`${td} max-w-[220px] truncate`}>{r.desc}</td><td className={td}>{r.uqc}</td>
                  <td className={`${td} ${num}`}>{fmt(r.qty)}</td><td className={`${td} ${num}`}>{r.rate}%</td>
                  {['txval', 'iamt', 'camt', 'samt', 'csamt'].map((c) => <td key={c} className={`${td} ${num}`}>{fmt(r[c])}</td>)}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {books && <p className="text-[11px] text-slate-400 mt-1">{books}</p>}
    </div>
  );
  return (
    <div>
      {block('Table 17 — HSN summary of outward supplies (from GSTR-1)', hsn['17'] || [],
        (hsn['17_books'] || []).length ? `Books HSN totals: ₹${fmt0((hsn['17_books'] || []).reduce((s, r) => s + n2(r.txval), 0))} taxable across ${(hsn['17_books'] || []).length} code(s).` : '')}
      {block('Table 18 — HSN summary of inward supplies (from the purchase register)', hsn['18'] || [])}
    </div>
  );
}

/* ── Step 5: GSTR-9C ───────────────────────────────────────────────────── */

function Gstr9cStep({ data, rid, onChanged, onDrill, onNext }) {
  const [table, setTable] = useState('5');
  const [mode, setMode] = useState('compare');
  const [showG9, setShowG9] = useState(false);
  const g9c = data.gstr9c;
  const val = (id) => { const r = g9c.find((x) => x.id === id); return r ? Object.values(r.final).reduce((s, v) => s + n2(v), 0) : 0; };
  const t = G9C_TABLES.find((x) => x.id === table);
  const rows = g9c.filter((r) => r.table === table);
  return (
    <div className="space-y-4">
      {!data.needs_9c && (
        <div className="text-xs px-4 py-2.5 rounded-xl border border-sky-200 bg-sky-50 text-sky-800 dark:bg-sky-500/10 dark:border-sky-500/30 dark:text-sky-200">
          Aggregate turnover is ₹{fmt0(data.aggregate_turnover)} — GSTR-9C is mandatory only above ₹5 crore. It is still prepared here as a reconciliation check.
        </div>
      )}
      <div className="grid grid-cols-2 tablet-md:grid-cols-5 gap-3">
        <Kpi label="FS turnover (5A)" value={crore(val('5A'))} />
        <Kpi label="Adjusted (5P)" value={crore(val('5P'))} />
        <Kpi label="Annual return (5Q)" value={crore(val('5Q'))} tone="indigo" />
        <Kpi label="Un-reconciled turnover (5R)" value={rupee(val('5R'))} tone={Math.abs(val('5R')) >= 1 ? 'amber' : 'emerald'} />
        <Kpi label="Un-reconciled ITC (12F)" value={rupee(val('12F'))} tone={Math.abs(val('12F')) >= 1 ? 'amber' : 'emerald'} />
      </div>
      <div className="grid xl:grid-cols-5 gap-4">
        <div className={`${card} p-4 xl:col-span-3`}>
          <div className="flex flex-wrap items-center gap-2 mb-4">
            {G9C_TABLES.map((x) => (
              <button key={x.id} onClick={() => setTable(x.id)} className={`px-3 py-1.5 rounded-lg text-xs font-medium ${table === x.id
                ? 'bg-indigo-600 text-white' : 'bg-slate-50 dark:bg-slate-700/50 text-slate-600 dark:text-slate-300 hover:bg-indigo-50'}`}>{x.label}</button>
            ))}
            <div className="ml-auto flex items-center gap-2">
              {table === '9' && (
                <button onClick={() => setShowG9((v) => !v)}
                  className={`px-3 py-1.5 text-xs font-medium border ${showG9 ? 'bg-indigo-600 text-white border-indigo-600' : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-indigo-50'}`}>
                  {showG9 ? 'Hide GSTR-9 Table 9' : 'Show GSTR-9 Table 9 too'}
                </button>
              )}
              <ModeToggle mode={mode} setMode={setMode} />
            </div>
          </div>
          {table === '9' && showG9 && (
            <div className="mb-6">
              <h4 className="text-xs font-semibold text-slate-700 dark:text-slate-200 mb-2">GSTR-9 Table 9 — Tax paid (as declared in the annual return)</h4>
              <ReviewGrid rows={data.gstr9.filter((r) => r.table === '9')} form="gstr9" rid={rid} colLabels={data.col_labels} onChanged={onChanged} onDrill={onDrill} mode={mode} />
            </div>
          )}
          {table === '9' && (
            <h4 className="text-xs font-semibold text-slate-700 dark:text-slate-200 mb-2">GSTR-9C Table 9 — Rate-wise liability. Interest, late fee, penalty and others are shown under Central, State/UT, Integrated and Cess, as in the form.</h4>
          )}
          <ReviewGrid rows={rows} form="gstr9c" rid={rid} colLabels={data.col_labels} onChanged={onChanged} onDrill={onDrill} mode={mode} />
        </div>
        <div className="xl:col-span-2 space-y-4">
          {t.reason ? <ReasonsPanel key={t.reason} table={t.reason} diff={val(t.diffRow)} data={data} rid={rid} onChanged={onChanged} />
            : <div className={`${card} p-5 text-xs text-slate-500`}>Table 11 lists additional tax payable because of the un-reconciled amounts above. Enter the rate-wise value and tax.</div>}
          <div className={`${card} p-5`}>
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 mb-2">All reasons tables</h3>
            <ul className="space-y-1.5">
              {G9C_TABLES.filter((x) => x.reason).map((x) => {
                const d = val(x.diffRow);
                const saved = (data.reasons?.[x.reason] || []).length;
                const ok = Math.abs(d) < 1 || saved > 0;
                return (
                  <li key={x.reason}>
                    <button onClick={() => setTable(x.id)} className="w-full flex items-center gap-2 text-xs hover:bg-slate-50 dark:hover:bg-slate-700/50 rounded px-1.5 py-1">
                      {ok ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" /> : <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />}
                      <span className="flex-1 text-left">Table {x.reason} · {x.diffRow}</span>
                      <span className="tabular-nums text-slate-500">₹{fmt0(d)}</span>
                      <span className="text-slate-400 w-16 text-right">{Math.abs(d) < 1 ? 'nil' : `${saved} reason${saved === 1 ? '' : 's'}`}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <button className={`${btnPrimary} w-full justify-center mt-4`} onClick={onNext}>Risk & export <ChevronRight className="h-3.5 w-3.5" /></button>
          </div>
        </div>
      </div>
    </div>
  );
}

function ReasonsPanel({ table, diff, data, rid, onChanged }) {
  const [items, setItems] = useState(data.reasons?.[table] || []);
  const [busy, setBusy] = useState('');
  useEffect(() => { setItems(data.reasons?.[table] || []); }, [data.reasons, table]);
  const bridge = data.bridge?.[table] || [];
  const total = items.reduce((s, x) => s + n2(x.amount), 0);
  const gap = diff - total;
  const generate = async (useAi) => {
    setBusy(useAi ? 'ai' : 'rule');
    try {
      const { data: d } = await api.post(`/gst-annual/returns/${rid}/reasons/${table}/generate`, null, { params: { use_ai: useAi } });
      setItems(d.reasons || []);
      toast.success(d.source === 'ai' ? 'Reasons drafted by AI — review before filing' : 'Reasons drafted from the reconciliation');
      onChanged();
    } catch (e) { toast.error(errText(e, 'Could not draft reasons.')); } finally { setBusy(''); }
  };
  const save = async () => {
    setBusy('save');
    try {
      const { data: d } = await api.put(`/gst-annual/returns/${rid}/reasons/${table}`, items.map((x) => ({ ...x, amount: n2(x.amount) })));
      setItems(d.reasons);
      toast.success('Reasons saved');
      onChanged();
    } catch (e) { toast.error(errText(e, 'Could not save.')); } finally { setBusy(''); }
  };
  const upd = (k, patch) => setItems((xs) => xs.map((x, j) => (j === k ? { ...x, ...patch, source: x.source === 'user' ? 'user' : `${x.source || 'user'}+edited` } : x)));
  return (
    <div className={`${card} p-5`}>
      <div className="flex items-start gap-2">
        <div className="flex-1">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">GSTR-9C Table {table}</h3>
          <p className="text-[11px] text-slate-400">{REASON_TABLES[table]}</p>
        </div>
        <div className="text-right">
          <div className={`text-sm font-bold tabular-nums ${Math.abs(diff) >= 1 ? 'text-amber-600' : 'text-emerald-600'}`}>{rupee(diff, 2)}</div>
          <div className="text-[10px] text-slate-400">to explain</div>
        </div>
      </div>
      {Math.abs(diff) < 1 ? <p className="text-xs text-emerald-600 mt-3 flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5" />Nothing un-reconciled — no reasons needed.</p> : (
        <>
          {bridge.length > 0 && (
            <div className="mt-3 rounded-lg bg-slate-50 dark:bg-slate-900/40 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 mb-1.5">Auto-bridge from the reconciliation</div>
              {bridge.map((b, k) => (
                <div key={k} className="flex gap-2 text-[11px] py-0.5"><span className="flex-1 text-slate-600 dark:text-slate-300">{b.reason}</span><span className="tabular-nums font-medium">{fmt0(b.amount)}</span></div>
              ))}
            </div>
          )}
          <div className="mt-3 flex gap-2">
            <button className={btnPrimary} disabled={!!busy} onClick={() => generate(true)}>{busy === 'ai' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}Draft with AI</button>
            <button className={btnGhost} disabled={!!busy} onClick={() => generate(false)}>{busy === 'rule' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Draft from bridge</button>
          </div>
          <div className="mt-3 space-y-2">
            {items.map((x, k) => (
              <div key={k} className="border border-slate-200 dark:border-slate-700 rounded-lg p-2">
                <textarea rows={2} style={{ minHeight: 0 }} className="w-full text-xs bg-transparent focus:outline-none dark:text-slate-200 resize-y" value={x.text} onChange={(e) => upd(k, { text: e.target.value })} />
                <div className="flex items-center gap-2 mt-1">
                  <Pill className={String(x.source).startsWith('ai') ? 'bg-indigo-50 text-indigo-600' : 'bg-slate-100 text-slate-500'}>{x.source || 'user'}</Pill>
                  <input style={compact} className="ml-auto w-36 text-right text-xs tabular-nums px-2 py-1 rounded border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-100"
                    value={x.amount} onChange={(e) => upd(k, { amount: e.target.value })} />
                  <button className="p-1 rounded hover:bg-rose-50" onClick={() => setItems((xs) => xs.filter((_, j) => j !== k))}><Trash2 className="h-3.5 w-3.5 text-rose-500" /></button>
                </div>
              </div>
            ))}
            <button className="text-xs text-indigo-600 font-medium" onClick={() => setItems((xs) => [...xs, { text: '', amount: 0, source: 'user' }])}>+ Add reason</button>
          </div>
          <div className="mt-3 flex items-center gap-2 text-xs">
            <span className="text-slate-500">Explained ₹{fmt(total)}</span>
            <span className={Math.abs(gap) < 1 ? 'text-emerald-600' : 'text-amber-600'}>· {Math.abs(gap) < 1 ? 'fully explained' : `₹${fmt(gap)} unexplained`}</span>
            <button className={`${btnPrimary} ml-auto`} disabled={!!busy} onClick={save}>{busy === 'save' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Save reasons</button>
          </div>
        </>
      )}
    </div>
  );
}

/* ── Step 6: risk & export ─────────────────────────────────────────────── */

function RiskExportStep({ data, ret, rid, onChanged, onDeleted, exporter }) {
  const [resolved, setResolved] = useState({});
  const [audit, setAudit] = useState(null);
  const [busy, setBusy] = useState('');
  const [confirm, setConfirm] = useState(null);
  useEffect(() => { api.get(`/gst-annual/returns/${rid}/audit`).then((r) => setAudit(r.data || [])).catch(() => setAudit([])); }, [rid, data]);

  const risk = data?.risk;
  const checks = risk?.checks || [];
  const simScore = Math.min(100, checks.filter((c) => c.id !== '9c_required' && !resolved[c.id]).reduce((s, c) => s + SEV_POINTS[c.severity], 0));
  const simLevel = simScore >= 50 ? 'High' : simScore >= 20 ? 'Medium' : 'Low';
  const ring = { High: '#e11d48', Medium: '#d97706', Low: '#0284c7' }[simLevel];

  const purge = async () => {
    setBusy('purge');
    try { await api.post(`/gst-annual/returns/${rid}/purge`); toast.success('Source data purged. Final figures and the audit trail are kept.'); setConfirm(null); onChanged(); } catch (e) { toast.error(errText(e, 'Purge failed.')); } finally { setBusy(''); }
  };
  const remove = async () => {
    setBusy('delete');
    try { await api.delete(`/gst-annual/returns/${rid}`); toast.success('Workspace deleted'); onDeleted(); } catch (e) { toast.error(errText(e, 'Delete failed.')); } finally { setBusy(''); }
  };

  return (
    <div className="space-y-4">
      {data && (
        <div className="grid xl:grid-cols-3 gap-4">
          <div className={`${card} p-5 flex flex-col items-center`}>
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 self-start">Risk simulator</h3>
            <p className="text-[11px] text-slate-400 self-start">Tick the issues you will fix before filing to see the score after.</p>
            <svg viewBox="0 0 120 120" className="w-40 h-40 mt-3">
              <circle cx="60" cy="60" r="50" fill="none" stroke="currentColor" className="text-slate-100 dark:text-slate-700" strokeWidth="12" />
              <circle cx="60" cy="60" r="50" fill="none" stroke={ring} strokeWidth="12" strokeLinecap="round"
                strokeDasharray={`${(simScore / 100) * 314} 314`} transform="rotate(-90 60 60)" style={{ transition: 'stroke-dasharray .4s' }} />
              <text x="60" y="58" textAnchor="middle" className="fill-slate-800 dark:fill-slate-100" fontSize="26" fontWeight="700">{simScore}</text>
              <text x="60" y="76" textAnchor="middle" fill={ring} fontSize="11" fontWeight="600">{simLevel} risk</text>
            </svg>
            {simScore !== risk.score && <p className="text-xs text-slate-500">Now {risk.score} ({risk.level}) → {simScore} after fixes</p>}
          </div>
          <div className={`${card} xl:col-span-2 overflow-hidden`}>
            <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700"><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Scrutiny checks ({checks.length})</h3></div>
            <ul className="divide-y divide-slate-100 dark:divide-slate-700 max-h-[420px] overflow-auto">
              {checks.map((c) => (
                <li key={c.id} className={`px-5 py-3 flex gap-3 ${resolved[c.id] ? 'opacity-50' : ''}`}>
                  <input type="checkbox" className="mt-1" checked={!!resolved[c.id]} onChange={(e) => setResolved((r) => ({ ...r, [c.id]: e.target.checked }))} title="Will fix before filing" />
                  <div className="flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Pill className={`${SEV[c.severity]} border`}>{c.severity}</Pill>
                      <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">{c.title}</span>
                      {Math.abs(n2(c.amount)) >= 1 && <span className="text-xs tabular-nums text-slate-500 ml-auto">₹{fmt0(c.amount)}</span>}
                    </div>
                    <p className="text-[11px] text-slate-500 mt-0.5">{c.detail}</p>
                    <p className="text-[11px] text-indigo-600 dark:text-indigo-300 mt-0.5">→ {c.resolution} {c.tables?.length ? <span className="text-slate-400">(Tables {c.tables.join(', ')})</span> : null}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="grid xl:grid-cols-3 gap-4">
        <div className={`${card} p-5 xl:col-span-2`}>
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Export</h3>
          {data && (
            <div className="mt-2 text-xs space-y-1">
              {data.validation.errors.length === 0 ? <p className="text-emerald-600 flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5" />No validation errors.</p>
                : data.validation.errors.map((e, k) => <p key={k} className="text-rose-600 flex gap-1.5"><AlertTriangle className="h-3.5 w-3.5 flex-shrink-0 mt-px" /><b>{e.where}</b> {e.msg}</p>)}
              {data.validation.warnings.map((e, k) => <p key={k} className="text-amber-600 flex gap-1.5"><AlertTriangle className="h-3.5 w-3.5 flex-shrink-0 mt-px" /><b>{e.where}</b> {e.msg}</p>)}
            </div>
          )}
          <div className="mt-4 grid tablet:grid-cols-3 gap-3">
            {[['gstr9.json', 'GSTR-9 JSON', 'Upload in the GST offline tool', FileJson], ['gstr9c.json', 'GSTR-9C JSON', 'Self-certified reconciliation', FileJson],
              ['working-papers.xlsx', 'Working papers (Excel)', 'Summary, 9, 9C with formulas, recon, ITC, exceptions, HSN, audit trail', FileSpreadsheet]].map(([w, l, s, Icon]) => (
              <button key={w} disabled={!data || !!exporter.busy} onClick={() => exporter.run(w)} className="text-left border border-slate-200 dark:border-slate-600 rounded-xl p-3 hover:border-indigo-300 hover:bg-indigo-50/40 dark:hover:bg-slate-700/40 disabled:opacity-50">
                <div className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-100">{exporter.busy === w ? <Loader2 className="h-4 w-4 animate-spin" /> : <Icon className="h-4 w-4 text-indigo-500" />}{l}</div>
                <div className="text-[11px] text-slate-400 mt-1">{s}</div>
              </button>
            ))}
          </div>
          <p className="text-[11px] text-slate-400 mt-3">The JSON follows the field layout of the GSTN offline tool. GSTN does not publish a formal schema, so open the file in the offline tool and check it before filing.</p>
          {!data && ret.purged_at && <p className="text-xs text-slate-500 mt-3">The source data of this workspace was purged on {when(ret.purged_at)}. Final figures: turnover {crore(ret.snapshot?.turnover)}, tax {crore(ret.snapshot?.tax_payable)}.</p>}
        </div>
        <div className="space-y-4">
          <div className={`${card} p-5`}>
            <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2"><Lock className="h-4 w-4 text-slate-500" />After filing</h3>
            <p className="text-[11px] text-slate-500 mt-1">Purge deletes every uploaded invoice and register line of this workspace. The final figures, the risk snapshot and the audit trail stay.</p>
            <div className="mt-3 flex gap-2">
              <button className={`${btn} bg-slate-800 hover:bg-slate-900 text-white`} disabled={!!ret.purged_at} onClick={() => setConfirm('purge')}><Lock className="h-3.5 w-3.5" />{ret.purged_at ? 'Purged' : 'Purge source data'}</button>
              <button className={`${btn} border border-rose-200 text-rose-600 hover:bg-rose-50`} onClick={() => setConfirm('delete')}><Trash2 className="h-3.5 w-3.5" />Delete workspace</button>
            </div>
          </div>
          <SecurityNote />
        </div>
      </div>

      <div className={`${card} overflow-hidden`}>
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center gap-2"><History className="h-4 w-4 text-indigo-500" /><h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Audit trail</h3></div>
        <div className="max-h-[320px] overflow-auto">
          {audit === null ? <div className="p-6 flex justify-center"><Loader2 className="h-4 w-4 animate-spin text-slate-400" /></div> : (
            <table className="w-full"><thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
              <th className={th}>When</th><th className={th}>Who</th><th className={th}>Action</th><th className={th}>Where</th><th className={`${th} text-right`}>Old</th><th className={`${th} text-right`}>New</th><th className={th}>Detail / reason</th></tr></thead>
              <tbody>{audit.map((a) => (
                <tr key={a.id} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className={`${td} text-slate-400`}>{when(a.at)}</td><td className={td}>{a.user_name}</td><td className={td}>{a.action.replace(/_/g, ' ')}</td>
                  <td className={td}>{[a.form, a.row, a.col].filter(Boolean).join(' · ')}</td>
                  <td className={`${td} ${num}`}>{typeof a.old === 'number' ? fmt(a.old) : (a.old ?? '')}</td><td className={`${td} ${num}`}>{typeof a.new === 'number' ? fmt(a.new) : (a.new ?? '')}</td>
                  <td className={`${td} max-w-[360px] truncate text-slate-500`} title={a.reason || a.detail}>{a.reason || a.detail}</td>
                </tr>))}</tbody></table>
          )}
        </div>
      </div>

      <Confirm open={confirm === 'purge'} title="Purge source data" confirmLabel="Purge" danger busy={busy === 'purge'} onClose={() => setConfirm(null)} onConfirm={purge}
        body={<><p>Every uploaded invoice, register line and statement of <b>{ret.gstin}</b> for FY {ret.fy} will be deleted. This cannot be undone.</p><p>Final figures, the risk snapshot and the audit trail are kept. Download the working papers first if you need the detail.</p></>} />
      <Confirm open={confirm === 'delete'} title="Delete workspace" confirmLabel="Delete" danger busy={busy === 'delete'} onClose={() => setConfirm(null)} onConfirm={remove}
        body={<p>Delete the whole workspace for <b>{ret.gstin}</b> / FY {ret.fy} — documents, figures, reasons and audit trail. This cannot be undone.</p>} />
    </div>
  );
}

/* ── drill-down drawer ─────────────────────────────────────────────────── */

function DrillDrawer({ rid, target, onClose }) {
  const [res, setRes] = useState(null);
  const [q, setQ] = useState('');
  useEffect(() => {
    if (!target) return;
    setRes(null); setQ('');
    api.get(`/gst-annual/returns/${rid}/drill`, { params: { form: target.form, row: target.row } })
      .then((r) => setRes(r.data)).catch((e) => { toast.error(errText(e, 'Could not load the vouchers.')); onClose(); });
  }, [rid, target]);
  const recs = useMemo(() => {
    const s = q.trim().toLowerCase();
    const list = res?.records || [];
    return s ? list.filter((r) => `${r.inv_no} ${r.name} ${r.gstin} ${r.ledger} ${r.desc}`.toLowerCase().includes(s)) : list;
  }, [res, q]);
  const srcLabel = { gstr1: 'GSTR-1', gstr2b: 'GSTR-2B', books_sales: 'Sales register', books_purchase: 'Purchase register' };
  const bySrc = useMemo(() => {
    const m = {};
    (res?.records || []).forEach((r) => { m[r.src] = m[r.src] || { n: 0, txval: 0, tax: 0 }; m[r.src].n += 1; m[r.src].txval += n2(r.txval); m[r.src].tax += taxOf(r); });
    return m;
  }, [res]);
  return (
    <Drawer open={!!target} onClose={onClose} title={target?.label || ''} subtitle="Vouchers behind this figure">
      {!res ? <div className="flex justify-center p-10"><Loader2 className="h-5 w-5 animate-spin text-indigo-500" /></div> : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            {Object.entries(bySrc).map(([k, v]) => (
              <div key={k} className="px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-800 text-xs">
                <div className="font-semibold text-slate-700 dark:text-slate-200">{srcLabel[k] || k}</div>
                <div className="text-slate-500 tabular-nums">{v.n} docs · ₹{fmt0(v.txval)} · tax ₹{fmt0(v.tax)}</div>
              </div>
            ))}
            {res.total > res.records.length && <div className="text-xs text-slate-400 self-center">Showing first {res.records.length} of {res.total}</div>}
          </div>
          <div className="relative w-72">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2 text-slate-400" />
            <input style={compact} className="pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-full" placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          {recs.length === 0 ? <p className="text-sm text-slate-500">No vouchers for this figure.</p> : (
            <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-xl">
              <table className="w-full">
                <thead className="bg-slate-50 dark:bg-slate-900/40 sticky top-0"><tr>
                  <th className={th}>Source</th><th className={th}>Period</th><th className={th}>Date</th><th className={th}>Invoice</th><th className={th}>Party</th><th className={th}>Ledger / HSN</th>
                  <th className={`${th} text-right`}>Taxable</th><th className={`${th} text-right`}>Tax</th><th className={th}>Recon</th>
                </tr></thead>
                <tbody>{recs.slice(0, 1000).map((r, k) => (
                  <tr key={r._id || k} className="border-t border-slate-100 dark:border-slate-700/60">
                    <td className={td}>{srcLabel[r.src] || r.src}</td><td className={td}>{period(r.period)}</td><td className={td}>{r.date}</td>
                    <td className={td}>{r.inv_no}{r.doc !== 'INV' && <Pill className="ml-1 bg-slate-100 text-slate-500">{r.doc}</Pill>}</td>
                    <td className={`${td} max-w-[180px] truncate`}>{r.name}<div className="text-[10px] font-mono text-slate-400">{r.gstin}</div></td>
                    <td className={`${td} max-w-[180px] truncate`}>{r.ledger || r.desc}<div className="text-[10px] font-mono text-slate-400">{r.hsn}</div></td>
                    <td className={`${td} ${num}`}>{fmt(r.txval)}</td><td className={`${td} ${num}`}>{fmt(taxOf(r))}</td>
                    <td className={td}>{r.recon_status && <Pill className={STATUS_STYLE[r.recon_status]}>{STATUS_LABEL[r.recon_status]}</Pill>}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
