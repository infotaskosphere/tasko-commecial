import React, { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { format, parseISO } from 'date-fns';
import { toast } from 'sonner';
import {
  Landmark, Plus, UploadCloud, RefreshCw, CheckCircle2, AlertTriangle, AlertCircle, Sparkles, Check,
  Trash2, Link2, Unlink, X, ChevronRight, Search, Edit3, Eye, History, Ban, BookOpen,
  ShieldCheck, FileCheck2,
} from 'lucide-react';
import GifLoader, { MiniLoader, ContentLoader } from '@/components/ui/GifLoader.jsx';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import api from '@/lib/api';
import TdsShortfallPrompt from '@/components/tds/TdsShortfallPrompt';
import { normalizeCompanies } from "@/lib/companies";
import CompanyBar from '@/components/finix/CompanyBar.jsx';

import { useDark } from '@/hooks/useDark';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { canPerformFinixAction } from '@/lib/commercialPermissionMatrix';
import RequestAccessGate from '@/components/RequestAccessGate.jsx';
import { mirrorBankToSettings, bankFromAccount } from '@/lib/bankSync';
import { GuidanceNote } from '@/components/ui/GuidanceNote.jsx';
import { useNavigate } from 'react-router-dom';
import ExistingRecordsPanel from '@/components/ExistingRecordsPanel.jsx';
import ClassifyByParty from '@/components/finix/ClassifyByParty.jsx';
import CreateFromBankLine from '@/components/finix/CreateFromBankLine.jsx';

const COLORS = { deepBlue: '#0D3B66', mediumBlue: '#1F6FB2', emeraldGreen: '#1FAF5A', amber: '#F59E0B', coral: '#FF6B6B' };
// A bank line is in one of four states. "Parked" = posted to the Suspense account (9998) because nobody has said
// what the money is for yet; it is NOT matched, and the books are not right until it is classified.
const isParked = (t) => t.matched_type === 'suspense';
const isSettled = (t) => !!t.matched_type && !isParked(t);
const DOC_TYPES = ['sale', 'purchase', 'zte_sale', 'zte_purchase'];
const fmtC = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const fmtDate = (value) => { if (!value) return '—'; try { return format(parseISO(value), 'dd MMM yyyy'); } catch { return value; } };

// ─── Field helpers ── invoices in this app store the invoice number as
// `invoice_no` and the party as `client_name` / `supplier_name` (see
// backend/invoicing.py). Older records may use `invoice_number` /
// `customer_name` / `vendor_name`, so keep the fallbacks. Without these,
// the match dialog rendered "— · —" for every row.
const invNumber = (inv) => inv?.invoice_no || inv?.invoice_number || inv?.number || inv?.bill_number || '';
const invParty = (inv) =>
  inv?.client_name || inv?.customer_name || inv?.supplier_name ||
  inv?.vendor_name || inv?.party_name || inv?.buyer_name || '';
const invAmount = (inv) => Number(inv?.grand_total || inv?.total || inv?.amount || 0);
const invDate = (inv) => inv?.invoice_date || inv?.date || inv?.bill_date;

// Clean numbers and special characters from bank description to get core merchant/party
const cleanDescription = (str) => {
  if (!str) return '';
  return str.toLowerCase()
    .replace(/[0-9]+/g, '')
    .replace(/[\/\-\_\.\,\:\;\*\&\#\@\(\)\+]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
};

// Normalise the different response shapes used by the sale and purchase APIs.
const getPagedRows = (payload) => {
  const data = payload?.data !== undefined ? payload.data : payload;
  if (Array.isArray(data)) return data;
  for (const key of ['items', 'invoices', 'purchase_invoices', 'results']) {
    if (Array.isArray(data?.[key])) return data[key];
  }
  return [];
};

// Bank matching needs the full invoice register, but the purchase API caps each
// page at 1,000 rows. Follow the API's pagination metadata (or keep reading full
// pages for older response shapes) instead of requesting an invalid page_size.
async function fetchAllPagedRecords(url, params = {}, pageSize = 1000) {
  const requestPage = async (page) => {
    const { data } = await api.get(url, {
      params: { ...params, page, page_size: pageSize },
    });
    return data;
  };

  const firstPayload = await requestPage(1);
  const firstRows = getPagedRows(firstPayload);
  const allRows = [...firstRows];
  const declaredPages = Number(firstPayload?.total_pages ?? firstPayload?.totalPages);
  const totalValue = firstPayload?.total;
  const total = Number(totalValue);
  const totalPages = Number.isFinite(declaredPages) && declaredPages > 0
    ? Math.ceil(declaredPages)
    : (totalValue !== undefined && totalValue !== null && Number.isFinite(total) && total >= 0
      ? Math.ceil(total / pageSize)
      : null);

  for (
    let page = 2;
    totalPages !== null ? page <= totalPages : allRows.length >= (page - 1) * pageSize;
    page += 1
  ) {
    const payload = await requestPage(page);
    const pageRows = getPagedRows(payload);
    if (!pageRows.length) break;
    allRows.push(...pageRows);
    if (pageRows.length < pageSize) break;
  }

  // A duplicate at a page boundary should not inflate the suggestion cache.
  const seenIds = new Set();
  return allRows.filter((row) => {
    if (!row?.id) return true;
    const id = String(row.id);
    if (seenIds.has(id)) return false;
    seenIds.add(id);
    return true;
  });
}

// Computes similarity score (0 to 100) between two transactions
const getTxnSimilarity = (t1, t2) => {
  const isDebit1 = Number(t1.debit || 0) > 0;
  const isDebit2 = Number(t2.debit || 0) > 0;
  if (isDebit1 !== isDebit2) return 0;

  const desc1 = cleanDescription(t1.description);
  const desc2 = cleanDescription(t2.description);
  if (desc1 === desc2 && desc1 !== '') return 100;
  if (!desc1 || !desc2) return 0;

  // Dice's Coefficient (bigram matching)
  const getBigrams = (str) => {
    const bigrams = new Set();
    for (let i = 0; i < str.length - 1; i++) {
      bigrams.add(str.slice(i, i + 2));
    }
    return bigrams;
  };
  const b1 = getBigrams(desc1);
  const b2 = getBigrams(desc2);
  if (b1.size === 0 || b2.size === 0) return 0;

  let intersection = 0;
  b1.forEach(b => {
    if (b2.has(b)) intersection++;
  });
  return Math.round((2 * intersection) / (b1.size + b2.size) * 100);
};

// ─── Smart suggestion scorer: amount, date, narration, party name, ───
// ─── invoice no, bank reference, GSTIN — returns a 0-99 confidence %. ───
function scoreInvoiceMatch(txn, inv) {
  let score = 0;
  const txnAmt = Number(txn.debit || txn.credit || 0);
  const invAmt = invAmount(inv);
  if (txnAmt > 0 && invAmt > 0) {
    const diff = Math.abs(txnAmt - invAmt) / Math.max(txnAmt, invAmt);
    if (diff < 0.001) score += 45;
    else if (diff < 0.02) score += 38;
    else if (diff < 0.05) score += 25;
    else if (diff < 0.1) score += 12;
  }
  try {
    const td = new Date(txn.date), id = new Date(invDate(inv));
    const days = Math.abs((td - id) / 86400000);
    if (days <= 1) score += 18;
    else if (days <= 7) score += 12;
    else if (days <= 30) score += 6;
  } catch {}
  const desc = ((txn.description || '') + ' ' + (txn.reference || '')).toLowerCase();
  const party = invParty(inv).toLowerCase();
  if (party && desc.includes(party.split(' ')[0])) score += 14;
  const invNo = invNumber(inv).toLowerCase();
  if (invNo && desc.includes(invNo)) score += 9;
  // Bank reference number — UTR/cheque/ref on the invoice matching the bank line's own reference column.
  const invRef = (inv.reference_number || inv.utr || inv.payment_reference || '').toLowerCase();
  if (invRef && (txn.reference || '').toLowerCase().includes(invRef)) score += 8;
  // GSTIN — occasionally present in narration for GST-linked NEFT/RTGS transfers.
  const gstin = (inv.gstin || inv.customer_gstin || inv.supplier_gstin || '').toLowerCase();
  if (gstin && desc.includes(gstin)) score += 6;
  return Math.min(99, Math.max(0, Math.round(score)));
}

function BankAccountsInner() {
  const navigate = useNavigate();
  const isDark = useDark();
  const { user } = useAuth();
  const canEditBank = canPerformFinixAction(user, 'can_view_bank', 'edit');
  const canDeleteBank = canPerformFinixAction(user, 'can_view_bank', 'delete');
  const canMatch = canEditBank;
  const fileRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [accounts, setAccounts] = useState([]);
  const [companies, setCompanies] = useState([]);
  const [companyFilter, setCompanyFilter] = useState('');
  const [selected, setSelected] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const transactionsRef = useRef([]);
  useEffect(() => { transactionsRef.current = transactions; }, [transactions]);
  const [txnLoading, setTxnLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  // Statement queue: many files, uploaded one after another (oldest month first).
  const [queue, setQueue] = useState([]);
  const [showNewAccount, setShowNewAccount] = useState(false);
  const [lastStatement, setLastStatement] = useState(null);
  const [rematching, setRematching] = useState(false);
  const [resetPlan, setResetPlan] = useState(null);      // preview of "start this statement again"
  const [resetText, setResetText] = useState('');
  const [resetBusy, setResetBusy] = useState(false);
  const openReset = async () => {
    if (!selected) return;
    setResetText('');
    try {
      const { data } = await api.get(`/bank-accounts/${selected.id}/reset-preview`);
      setResetPlan(data);
    } catch (err) { toast.error(err.response?.data?.detail || 'Could not prepare the reset'); }
  };
  const runReset = async () => {
    if (!selected) return;
    setResetBusy(true);
    try {
      const { data } = await api.post(`/bank-accounts/${selected.id}/reset`, { confirm: resetText });
      toast.success(`Statement cleared: ${data.transactions_removed} lines and ${data.journal_entries_removed} entries removed. Upload the statement again.`);
      setResetPlan(null);
      await fetchAccounts();
      try { await fetchTransactions?.(selected.id); } catch { /* list refreshes on next open */ }
    } catch (err) { toast.error(err.response?.data?.detail || 'Reset failed — nothing was changed'); }
    finally { setResetBusy(false); }
  };
  const rematchParked = async () => {
    if (!selected) return;
    setRematching(true);
    try {
      const { data } = await api.post(`/bank-accounts/${selected.id}/rematch-parked`);
      const fixedNote = data.repaired ? `${data.repaired} receipt(s) that were counted as Sales a second time moved back to Suspense. ` : '';
      toast.success(data.settled || data.suggested
        ? `${fixedNote}${data.settled} parked line(s) settled against invoices/bills · ${data.suggested} suggestion(s) to review`
        : `${fixedNote}Checked ${data.checked} parked line(s): none match an invoice or bill with certainty yet.`);
      await fetchAccounts();
      await fetchTransactions(selected.id);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Could not re-match parked lines');
    } finally {
      setRematching(false);
    }
  };
  const [form, setForm] = useState({ bank_name: '', account_holder: '', account_number: '', ifsc: '', branch: '', account_type: 'current', opening_balance: 0, upi_id: '', company_id: '' });
  const [savingAccount, setSavingAccount] = useState(false);
  const [companyDetailsLoading, setCompanyDetailsLoading] = useState(false);
  const [editingAccountId, setEditingAccountId] = useState(null);

  const openEditAccount = (a) => {
    if (!canEditBank) { toast.error('Edit permission is required. Ask your admin to grant it in Permission Matrix.'); return; }
    setEditingAccountId(a.id);
    setForm({
      bank_name: a.bank_name || '',
      account_holder: a.account_holder || '',
      account_number: a.account_number_masked || '',
      ifsc: a.ifsc || '',
      branch: a.branch || '',
      account_type: a.account_type || 'current',
      opening_balance: a.opening_balance || 0,
      upi_id: a.upi_id || '',
      company_id: a.company_id || '',
    });
    setShowNewAccount(true);
  };

  // Manual match state
  const [filter, setFilter] = useState('all');
  const [selectedIds, setSelectedIds] = useState({});
  const [matchDialog, setMatchDialog] = useState(null);
  const [linkAsk, setLinkAsk] = useState(null);        // { txn, invoiceId, label, data } — tie a bank line to a receipt entered by hand
  const [linkBusy, setLinkBusy] = useState(false);
  const lastMatchError = useRef('');
  const [matchFail, setMatchFail] = useState(null);       // { txn, doc, kind, reason }: document saved but the bank line is not matched yet
  const [createFor, setCreateFor] = useState(null);       // bank line we are creating an invoice / bill for
  const [dlgMode, setDlgMode] = useState('match');        // Edit Match pop-up: 'match' (post to the books) | 'link' (tie to receipts already recorded)
  const [linkTicks, setLinkTicks] = useState({});         // invoice id -> { inv, receipts } for the ticked invoices
  const [tdsAsk, setTdsAsk] = useState(null);          // { txn, inv, score } waiting for the TDS question
  const [tdsChoice, setTdsChoice] = useState({ apply: false });
  const [auditDialog, setAuditDialog] = useState(null);
  const [progress, setProgress] = useState(null);
  const [invoiceCache, setInvoiceCache] = useState([]);
  const [invoiceSearch, setInvoiceSearch] = useState('');
  const [invoiceLoading, setInvoiceLoading] = useState(false);
  const [loadedCompanyId, setLoadedCompanyId] = useState('');

  // States for manual purchase invoice creation
  const [showNewPurchaseForm, setShowNewPurchaseForm] = useState(false);
  const [newPurchaseForm, setNewPurchaseForm] = useState({ supplier_name: '', invoice_no: '', invoice_date: '', gst_rate: '18', grand_total: '' });
  const [savingPurchase, setSavingPurchase] = useState(false);

  // Ledger heads (chart of accounts) for the "Expense Head" tab + inline "Create head"
  const [showClassify, setShowClassify] = useState(false);
  const [ledgerCache, setLedgerCache] = useState([]);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [dialogTab, setDialogTab] = useState('invoice'); // 'invoice' | 'expense'
  const [showNewHead, setShowNewHead] = useState(false);
  const [newHead, setNewHead] = useState({ code: '', name: '', type: 'expense', sub_type: 'operating_expense' });
  const [savingHead, setSavingHead] = useState(false);

  // Direct expense account creation states
  const [showNewExpenseHeadForm, setShowNewExpenseHeadForm] = useState(false);
  const [newExpenseHead, setNewExpenseHead] = useState({ code: '', name: '' });
  const [savingExpenseHead, setSavingExpenseHead] = useState(false);

  // Futuristic AI Copilot & Fast Local Feed Search States
  const [txnSearchText, setTxnSearchText] = useState('');
  const [isAutoMatching, setIsAutoMatching] = useState(false);

  // ─── Pre-upload duplicate check + friendlier drop zone ────────────────
  const [showExistingRecords, setShowExistingRecords] = useState(false);
  const [isDragging, setIsDragging] = useState(false);

  // Helper to explain WHY an invoice has been suggested
  const getScoreReason = (txn, inv) => {
    const reasons = [];
    const txnAmt = Number(txn.debit || txn.credit || 0);
    const invAmt = invAmount(inv);
    if (txnAmt > 0 && invAmt > 0) {
      const diff = Math.abs(txnAmt - invAmt) / Math.max(txnAmt, invAmt);
      if (diff < 0.001) reasons.push('Exact amount match (+45%)');
      else if (diff < 0.02) reasons.push('Amount matches within 2% (+38%)');
      else if (diff < 0.05) reasons.push('Amount matches within 5% (+25%)');
    }
    try {
      const td = new Date(txn.date), id = new Date(invDate(inv));
      const days = Math.abs((td - id) / 86400000);
      if (days <= 1) reasons.push('Date within 1 day (+18%)');
      else if (days <= 7) reasons.push('Date within 7 days (+12%)');
      else if (days <= 30) reasons.push('Date within 30 days (+6%)');
    } catch {}
    const desc = ((txn.description || '') + ' ' + (txn.reference || '')).toLowerCase();
    const party = invParty(inv).toLowerCase();
    if (party && desc.includes(party.split(' ')[0])) reasons.push('Overlap in party name (+14%)');
    const invNo = invNumber(inv).toLowerCase();
    if (invNo && desc.includes(invNo)) reasons.push('Invoice ID in bank narrative (+9%)');
    const invRef = (inv.reference_number || inv.utr || inv.payment_reference || '').toLowerCase();
    if (invRef && (txn.reference || '').toLowerCase().includes(invRef)) reasons.push('Matching payment reference (+8%)');
    return reasons.join(' · ') || 'Partial Match (minimum score threshold met)';
  };

  const accountsLoadedRef = useRef(false);
  const fetchAccounts = async () => {
    // Full-page loader only on the very first load; later refreshes update in place (no flash, no lost state).
    if (!accountsLoadedRef.current) setLoading(true);
    try {
      const { data } = await api.get('/bank-accounts');
      setAccounts(data || []);
      accountsLoadedRef.current = true;
      if (data?.length && !selected) setSelected(data[0]);
    } catch { toast.error('Failed to load bank accounts'); }
    finally { setLoading(false); }
  };

  const fetchTransactions = async (bankAccountId) => {
    if (!bankAccountId) return;
    // Only blank the list with a loader on the very first load; refreshes keep the rows visible (no flicker).
    setTxnLoading(prev => prev || transactionsRef.current.length === 0);
    try {
      const { data } = await api.get(`/bank-accounts/${bankAccountId}/transactions`);
      setTransactions(data || []);
      setSelectedIds({});
    } catch { toast.error('Failed to load transactions'); }
    finally { setTxnLoading(false); }
  };

  useEffect(() => {
    fetchAccounts();
    api.get('/companies/list').then(r => setCompanies(normalizeCompanies(r))).catch(() => {});
  }, []);

  const stats = useMemo(() => {
    const totalBalance = accounts.reduce((s, a) => s + Number(a.current_balance || 0), 0);
    // A line parked in Suspense is NOT matched: its money sits in the Suspense account until it is classified.
    const matched = transactions.filter(isSettled).length;
    const parked = transactions.filter(isParked).length;
    return { totalBalance, accountCount: accounts.length, matched, parked, unmatched: transactions.length - matched - parked };
  }, [accounts, transactions]);

  const deferredSearch = useDeferredValue(txnSearchText);
  const visibleTxns = useMemo(() => {
    let list = transactions;
    if (filter === 'matched') list = transactions.filter(t => isSettled(t) && !t.ignored);
    else if (filter === 'suspense') list = transactions.filter(t => isParked(t) && !t.ignored);
    else if (filter === 'unmatched') list = transactions.filter(t => !t.matched_type && !t.ignored);
    else if (filter === 'ignored') list = transactions.filter(t => t.ignored);

    if (deferredSearch.trim()) {
      const q = deferredSearch.toLowerCase();
      list = list.filter(t => {
        const desc = (t.description || '').toLowerCase();
        const ref = (t.reference || '').toLowerCase();
        const amtStr = String(t.debit || t.credit || '');
        const dateStr = fmtDate(t.date).toLowerCase();
        const matchLabel = (t.matched_label || '').toLowerCase();
        return desc.includes(q) || ref.includes(q) || amtStr.includes(q) || dateStr.includes(q) || matchLabel.includes(q);
      });
    }
    return list;
  }, [transactions, filter, deferredSearch]);

  const PAGE_ROWS = 50;
  const [rowLimit, setRowLimit] = useState(PAGE_ROWS);
  useEffect(() => { setRowLimit(PAGE_ROWS); }, [filter, deferredSearch, selected?.id]);
  const shownTxns = useMemo(() => visibleTxns.slice(0, rowLimit), [visibleTxns, rowLimit]);
  const suggestionsFor = (txn) => {
    if (!invoiceCache.length || !txn) return [];
    const isDebit = Number(txn.debit || 0) > 0;
    return invoiceCache
      .filter(i => isDebit ? !!i.isPurchase : !i.isPurchase)
      .map(inv => ({ inv, score: scoreInvoiceMatch(txn, inv) }))
      .sort((a, b) => b.score - a.score)
      .slice(0, 6);
  };

  // Best invoice suggestion, computed once per shown row (not on every render)
  const topByTxn = useMemo(() => {
    const m = {};
    if (!invoiceCache.length) return m;
    for (const t of shownTxns) {
      if (isSettled(t) || t.ignored) continue;   // parked lines still get an invoice suggestion
      m[t.id] = suggestionsFor(t)[0] || null;
    }
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownTxns, invoiceCache]);


  const copilotStats = useMemo(() => {
    const unmatched = transactions.filter(t => !isSettled(t) && !t.ignored);
    let totalScore = 0;
    let counted = 0;
    let highConfCount = 0;

    unmatched.forEach(t => {
      const isDebit = Number(t.debit || 0) > 0;
      let best = 0;
      for (const inv of invoiceCache) {
        if (isDebit ? !inv.isPurchase : !!inv.isPurchase) continue;
        const sc = scoreInvoiceMatch(t, inv);
        if (sc > best) best = sc;
      }
      if (best >= 80) {
        totalScore += best;
        counted++;
        highConfCount++;
      } else {
        const desc = (t.description || '').toLowerCase();
        if (desc.includes('salary') || desc.includes('wages') || desc.includes('payroll') || desc.includes('rent') || desc.includes('lease') || desc.includes('interest') || desc.includes('audit') || desc.includes('professional') || desc.includes('office') || desc.includes('stationery')) {
          totalScore += 85;
          counted++;
          highConfCount++;
        }
      }
    });

    const avgScore = counted > 0 ? Math.round(totalScore / counted) : 0;
    return { avgScore, highConfCount };
  }, [transactions, invoiceCache]);

  const autoMatchAllHighConfidence = async () => {
    if (!selected) return;
    const unmatched = transactions.filter(t => !t.matched_type && !t.ignored);
    if (!unmatched.length) {
      toast.info('No unmatched transactions found.');
      return;
    }
    
    if (!window.confirm(`Found ${unmatched.length} unmatched transactions. Run advanced AI Auto-Matching now? This will map transactions to matching invoices and ledger accounts.`)) {
      return;
    }

    setIsAutoMatching(true);
    try {
      const { data } = await api.post('/bank-transactions/ai-auto-match', {
        bank_account_id: selected.id
      });
      if (data.success) {
        toast.success(data.message || 'Successfully auto-matched transactions!');
        await fetchAccounts();
        await fetchTransactions(selected.id);
      } else {
        toast.error(data.error || 'Error during AI auto-matching');
      }
    } catch (err) {
      toast.error(err.response?.data?.error || err.response?.data?.detail || 'Error during AI auto-matching');
    } finally {
      setIsAutoMatching(false);
    }
  };

  const bankFieldsFromCompany = (company = {}) => ({
    bank_name: company.bank_name || '',
    account_holder: company.bank_account_name || company.bank_account_holder || '',
    account_number: company.bank_account_no || company.bank_account_number || company.account_number_full || '',
    ifsc: String(company.bank_ifsc || company.ifsc || '').toUpperCase(),
    branch: company.bank_branch || company.branch || '',
    account_type: String(company.bank_account_type || 'current').toLowerCase(),
    upi_id: company.upi_id || '',
  });

  const handleCompanyChange = async (value) => {
    const companyId = value === '__none__' ? '' : value;
    if (!companyId) {
      setCompanyDetailsLoading(false);
      setForm(current => ({ ...current, company_id: '' }));
      return;
    }

    const cachedCompany = companies.find(c => String(c.id) === String(companyId));
    setForm(current => ({
      ...current,
      company_id: companyId,
      ...bankFieldsFromCompany(cachedCompany || {}),
    }));

    // Show clear feedback while refreshing the latest saved bank details.
    setCompanyDetailsLoading(true);
    try {
      const { data: company } = await api.get(`/companies/${companyId}`, { _silent: true });
      if (company && typeof company === 'object') {
        setForm(current => current.company_id === companyId
          ? { ...current, ...bankFieldsFromCompany(company) }
          : current);
      }
    } catch {
      // The company-list record already provides a fallback if the detail fetch fails.
    } finally {
      setCompanyDetailsLoading(false);
    }
  };

  const createAccount = async () => {
    if (editingAccountId && !canEditBank) { toast.error('Edit permission is required. Ask your admin to grant it in Permission Matrix.'); return; }
    if (!form.bank_name.trim()) { toast.error('Bank name is required'); return; }
    setSavingAccount(true);
    try {
      if (editingAccountId) {
        await api.put(`/bank-accounts/${editingAccountId}`, form);
        if (form.company_id) mirrorBankToSettings(form.company_id, bankFromAccount({ ...form, account_number_full: form.account_number }));
        toast.success(form.company_id ? 'Bank account updated & synced to invoice/quotation settings' : 'Bank account updated');
      } else {
        await api.post('/bank-accounts', form);
        if (form.company_id) mirrorBankToSettings(form.company_id, bankFromAccount(form));
        toast.success(form.company_id ? 'Bank account added & synced to invoice/quotation settings' : 'Bank account added');
      }
      setShowNewAccount(false);
      setEditingAccountId(null);
      setForm({ bank_name: '', account_holder: '', account_number: '', ifsc: '', branch: '', account_type: 'current', opening_balance: 0, upi_id: '', company_id: '' });
      await fetchAccounts();
    } catch (err) { toast.error(err.response?.data?.detail || 'Failed to save bank account'); }
    finally { setSavingAccount(false); }
  };

  const deleteAccount = async (id) => {
    if (!canDeleteBank) { toast.error('Delete permission is required. Ask your admin to grant it in Permission Matrix.'); return; }
    if (!window.confirm('Delete this bank account and all its transactions?')) return;
    try {
      await api.delete(`/bank-accounts/${id}`);
      toast.success('Bank account deleted');
      if (selected?.id === id) setSelected(null);
      await fetchAccounts();
    } catch { toast.error('Failed to delete bank account'); }
  };

  const fmtFileSize = (bytes) => {
    if (!bytes && bytes !== 0) return '';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const handleDragOver = (e) => { e.preventDefault(); setIsDragging(true); };
  const handleDragLeave = (e) => { e.preventDefault(); setIsDragging(false); };
  const STATEMENT_EXTS = ['csv', 'xlsx', 'xls', 'xlsm', 'txt', 'tsv', 'htm', 'html', 'xml', 'pdf'];
  const MONTH_NAMES = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
  // "Sept.pdf" / "statement_04-2026.pdf" -> a sortable month number; -1 when the name says nothing.
  const monthRank = (name) => {
    const n = String(name || '').toLowerCase().replace(/\.[a-z0-9]+$/, '');
    const word = MONTH_NAMES.findIndex((m) => new RegExp(`(^|[^a-z])${m}`).test(n));
    const year = (n.match(/20\d\d/) || [0])[0] * 1;
    return word >= 0 ? year * 12 + word : -1;
  };
  const orderQueue = (items) => {
    const pending = items.filter((q) => q.status === 'queued' || q.status === 'failed' || q.status === 'password');
    const rest = items.filter((q) => !pending.includes(q));
    const sortable = pending.every((q) => monthRank(q.file.name) >= 0);
    const sorted = sortable ? [...pending].sort((x, y) => monthRank(x.file.name) - monthRank(y.file.name)) : pending;
    return [...rest, ...sorted];
  };
  const addFiles = (list) => {
    const incoming = Array.from(list || []);
    if (!incoming.length) return;
    const bad = incoming.filter((f) => !STATEMENT_EXTS.includes((f.name.split('.').pop() || '').toLowerCase()));
    if (bad.length) toast.error(`Unsupported file type: ${bad.map((f) => f.name).join(', ')} — upload CSV, XLS, XLSX or PDF statements.`);
    setQueue((prev) => {
      const have = new Set(prev.map((q) => `${q.file.name}|${q.file.size}`));
      const fresh = incoming
        .filter((f) => STATEMENT_EXTS.includes((f.name.split('.').pop() || '').toLowerCase()) && !have.has(`${f.name}|${f.size}`))
        .map((f) => ({ id: `${f.name}-${f.size}-${Math.random().toString(36).slice(2, 7)}`, file: f, status: 'queued', message: '' }));
      return orderQueue([...prev, ...fresh]);
    });
    if (fileRef.current) fileRef.current.value = '';
  };
  const removeQueued = (id) => setQueue((prev) => prev.filter((q) => q.id !== id));
  const clearQueue = () => { setQueue([]); if (fileRef.current) fileRef.current.value = ''; };
  const patchQueue = (id, patch) => setQueue((prev) => prev.map((q) => (q.id === id ? { ...q, ...patch } : q)));

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    addFiles(e.dataTransfer?.files);
  };

  // Reads one statement. Returns { status, message, saved, matched, duplicates, statement }.
  const uploadOne = async (item, pdfPassword) => {
    const fd = new FormData();
    fd.append('file', item.file);
    if (typeof pdfPassword === 'string' && pdfPassword) fd.append('password', pdfPassword);
    try {
      const { data } = await api.post(`/bank-accounts/${selected.id}/upload-statement`, fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 600000, // a year of lines is read, matched and posted in one request
      });
      const warnings = Array.isArray(data?.warnings) ? data.warnings : [];
      if (data?.success === false || (data?.transactions_saved ?? 0) === 0) {
        const already = (data?.duplicates_skipped ?? 0) > 0;
        if (already) return { status: 'done', message: `Already on file · ${data.duplicates_skipped} rows skipped`, saved: 0, matched: 0, duplicates: data.duplicates_skipped, warnings };
        return { status: 'failed', message: warnings[0] || 'No transactions could be read from this file.', warnings };
      }
      return {
        status: 'done',
        message: `${data.transactions_saved} rows · ${data.auto_matched} matched${data.auto_suspensed ? ` · ${data.auto_suspensed} in Suspense` : ''}`,
        saved: data.transactions_saved, matched: data.auto_matched || 0, parked: data.auto_suspensed || 0, duplicates: data.duplicates_skipped || 0, posted: data.auto_posted || 0,
        warnings, statement: data.statement ? { ...data.statement, saved: data.transactions_saved, duplicates: data.duplicates_skipped || 0, warnings } : null,
      };
    } catch (err) {
      const det = err?.response?.data?.detail;
      if (det && typeof det === 'object' && det.code === 'pdf_password_required') {
        const pw = window.prompt(`${item.file.name}\n${det.message}\n\nPDF password:`);
        if (pw) return uploadOne(item, pw);
        return { status: 'password', message: 'Needs password' };
      }
      const detail = (typeof det === 'string' ? det : det?.message) || err?.response?.data?.warnings?.[0] || err?.message || 'Could not read this statement';
      return { status: 'failed', message: detail };
    }
  };

  const handleUpload = async (onlyId) => {
    if (!selected) { toast.error('Choose a bank account first'); return; }
    const todo = queue.filter((q) => (typeof onlyId === 'string' ? q.id === onlyId : q.status !== 'done'));
    if (!todo.length) { toast.error('Choose a statement file first'); return; }
    setUploading(true);
    let last = null;
    let okCount = 0;
    let rows = 0;
    let matched = 0;
    let posted = 0;
    let parkedN = 0;
    for (let i = 0; i < todo.length; i += 1) {
      const item = todo[i];
      setProgress({ label: `Statement ${i + 1} of ${todo.length} · ${item.file.name}`, pct: Math.round((i / todo.length) * 100), step: i + 1, total: todo.length });
      patchQueue(item.id, { status: 'reading', message: '' });
      const res = await uploadOne(item);
      patchQueue(item.id, res);
      if (res.status === 'done') {
        okCount += 1; rows += res.saved || 0; matched += res.matched || 0; parkedN += res.parked || 0; posted += res.posted || 0;
        if (res.statement) last = res.statement;
        (res.warnings || []).forEach((w) => (toast.warning ? toast.warning(`${item.file.name}: ${w}`) : toast(w)));
      }
    }
    setProgress({ label: 'Completed', pct: 100, step: todo.length, total: todo.length });
    setTimeout(() => setProgress(null), 900);
    if (last) setLastStatement(last);
    if (okCount) {
      toast.success(`${okCount} of ${todo.length} statement${todo.length === 1 ? '' : 's'} read · ${rows} transactions · ${matched} matched · ${parkedN} in Suspense (to classify) · ${posted} posted to ledger`);
      await Promise.all([fetchAccounts(), fetchTransactions(selected.id)]);
    } else {
      toast.error('No statement could be read — see the list for the reason.');
    }
    setUploading(false);
  };

  const unmatchTxn = async (txnId, silent = false) => {
    let reason = '';
    if (!silent) {
      if (!window.confirm('Unmatch this transaction? The reconciliation link and its journal entry will be removed. The invoice, receipt, voucher, ledger and audit history are preserved.')) return false;
      reason = window.prompt('Optional: reason for unmatching (recorded in the audit trail)') || '';
    }
    try {
      await api.post(`/bank-transactions/${txnId}/unmatch`, { reason });
      if (!silent) toast.success('Unmatched — journal entry reversed');
      await fetchTransactions(selected.id);
      return true;
    } catch (err) { toast.error(err.response?.data?.detail || 'Failed to unmatch'); return false; }
  };

  // The invoice already has a receipt entered by hand: offer to tie this bank line to it instead of posting the money twice.
  useEffect(() => { setDlgMode('match'); setLinkTicks({}); }, [matchDialog?.txn?.id]);
  const toggleLinkTick = async (inv) => {
    if (linkTicks[inv.id]) { setLinkTicks(({ [inv.id]: _drop, ...rest }) => rest); return; }
    try {
      const { data } = await api.get(`/bank-transactions/${matchDialog.txn.id}/link-candidates`, { params: { invoice_id: inv.id } });
      setLinkTicks((t) => ({ ...t, [inv.id]: { inv, receipts: (data.receipts || []).filter((r) => !r.linked_to_other_line) } }));
    } catch (e) { toast.error(e.response?.data?.detail || 'Could not load the receipts of this invoice'); }
  };
  const linkTicked = Object.values(linkTicks);
  const linkReceiptIds = linkTicked.flatMap((t) => t.receipts.map((r) => r.id));
  const linkTotal = Math.round(linkTicked.reduce((a, t) => a + t.receipts.reduce((x, r) => x + Number(r.amount || 0), 0), 0) * 100) / 100;
  const linkBank = Number(matchDialog?.txn?.credit || 0);
  const linkLeft = Math.round((linkBank - linkTotal) * 100) / 100;
  const linkFits = linkReceiptIds.length > 0 && Math.abs(linkLeft) <= 1;
  const runLinkTicked = async () => {
    if (!matchDialog?.txn || !linkFits) return;
    setLinkBusy(true);
    try {
      await api.post(`/bank-transactions/${matchDialog.txn.id}/link-receipt`, { payment_ids: linkReceiptIds });
      toast.success(`Linked to ${linkReceiptIds.length} receipt${linkReceiptIds.length > 1 ? 's' : ''} · nothing posted twice`);
      setMatchDialog(null); setLinkTicks({});
      await fetchTransactions(selected.id);
    } catch (e) { toast.error(e.response?.data?.detail || 'Failed to link'); }
    finally { setLinkBusy(false); }
  };

  const offerReceiptLink = async (txn, invoiceId, label) => {
    try {
      const { data } = await api.get(`/bank-transactions/${txn.id}/link-candidates`, { params: { invoice_id: invoiceId } });
      setLinkAsk({ txn, invoiceId, label, data });
    } catch (e) { toast.error(e.response?.data?.detail || 'Could not load the receipts of this invoice'); }
  };
  const isReceiptExists = (err) => err?.response?.status === 409 && String(err.response?.data?.detail || '').includes('Link to receipt');
  const runLinkReceipt = async (paymentId) => {
    if (!linkAsk) return;
    setLinkBusy(true);
    try {
      await api.post(`/bank-transactions/${linkAsk.txn.id}/link-receipt`, { payment_id: paymentId });
      toast.success('Linked to the receipt · nothing posted twice');
      setLinkAsk(null); setMatchDialog(null);
      await fetchTransactions(selected.id);
    } catch (e) { toast.error(e.response?.data?.detail || 'Failed to link'); }
    finally { setLinkBusy(false); }
  };

  const approveSuggestedMatch = async (txn) => {
    if (!txn || !txn.suggested_match) return;
    const { matched_type, matched_id, matched_label } = txn.suggested_match;
    try {
      const payload = {
        matched_type,
        matched_id,
        matched_label,
        post_journal: true,
        confidence: 100
      };
      await api.post(`/bank-transactions/${txn.id}/match`, payload);
      toast.success('Suggested match approved and posted!');
      await fetchTransactions(selected.id);
    } catch (err) {
      if (isReceiptExists(err)) { offerReceiptLink(txn, matched_id, matched_label); return; }
      toast.error(err.response?.data?.detail || 'Failed to approve suggestion');
    }
  };

  const rejectSuggestedMatch = async (txn) => {
    if (!txn) return;
    try {
      await api.post(`/bank-transactions/${txn.id}/reject-suggestion`);
      toast.success('Suggested match dismissed');
      await fetchTransactions(selected.id);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to dismiss suggestion');
    }
  };

  const loadInvoices = async (force = false) => {
    const companyId = selected?.company_id || '';
    if (invoiceCache.length && loadedCompanyId === companyId && !force) return;
    setInvoiceLoading(true);
    try {
      const [salesRes, purchasesRes] = await Promise.allSettled([
        fetchAllPagedRecords('/invoices', { company_id: companyId }),
        fetchAllPagedRecords('/purchase-invoices', { company_id: companyId }),
      ]);

      const salesRows = salesRes.status === 'fulfilled' ? salesRes.value : [];
      const purchaseRows = purchasesRes.status === 'fulfilled' ? purchasesRes.value : [];

      if (salesRes.status === 'rejected') {
        console.error('[Bank Accounts] Could not load the full sales register for matching.', salesRes.reason);
        toast.warning('Sales invoices could not be fully loaded. Some bank matches may be unavailable.');
      }
      if (purchasesRes.status === 'rejected') {
        console.error('[Bank Accounts] Could not load the full purchase register for matching.', purchasesRes.reason);
        toast.warning('Purchase invoices could not be fully loaded. Some bank matches may be unavailable.');
      }

      const salesList = salesRows.map(s => ({
        ...s,
        isPurchase: false,
        invoice_no: s.invoice_no || s.invoice_number || s.number || s.bill_number || '',
        client_name: s.client_name || s.customer_name || s.party_name || s.buyer_name || 'Customer',
        grand_total: s.grand_total || s.amount || s.total || 0,
        invoice_date: s.invoice_date || s.date || s.bill_date || ''
      }));

      const purchasesList = purchaseRows.map(p => ({
        ...p,
        isPurchase: true,
        invoice_no: p.invoice_no || p.bill_number || p.invoice_number || '',
        client_name: p.supplier_name || p.vendor_name || p.client_name || 'Vendor',
        grand_total: p.grand_total || p.amount || p.total || 0,
        invoice_date: p.invoice_date || p.date || p.bill_date || ''
      }));

      setInvoiceCache([...salesList, ...purchasesList]);
      // A failed page must remain retryable instead of caching a partial register as complete.
      setLoadedCompanyId(
        salesRes.status === 'fulfilled' && purchasesRes.status === 'fulfilled' ? companyId : ''
      );
    } catch { /* silent */ }
    finally { setInvoiceLoading(false); }
  };

  const loadLedgers = async (force = false) => {
    if (ledgerCache.length && !force) return;
    setLedgerLoading(true);
    try {
      const companyId = selected?.company_id || '';
      const { data } = await api.get('/chart-of-accounts', { params: { company_id: companyId } });
      setLedgerCache(Array.isArray(data) ? data : []);
    } catch { /* silent — user may not have COA permission */ }
    finally { setLedgerLoading(false); }
  };

  useEffect(() => {
    if (selected) {
      setTransactions([]);
      fetchTransactions(selected.id);
      loadInvoices(true);
      loadLedgers(true);
    }
  }, [selected?.id]);

  const openMatch = async (txn, mode) => {
    setInvoiceSearch('');
    setDialogTab('invoice');
    setMatchDialog({ txn, mode });

    // Guess vendor name from transaction description
    const rawDesc = txn.description || '';
    let cleanVendor = rawDesc
      .replace(/(payment to|transfer to|paid to|to|rtgs|neft|imps|upi|gpay|paytm|pos|chg)/gi, '')
      .replace(/[\s\-_]+/g, ' ')
      .trim();
    if (cleanVendor.length > 50) cleanVendor = cleanVendor.slice(0, 50);

    const randomSuffix = Math.floor(1000 + Math.random() * 9000);
    const billNo = txn.reference ? `BILL-${txn.reference}` : `BILL-${txn.date?.replace(/-/g, '') || ''}-${randomSuffix}`;

    setNewPurchaseForm({
      supplier_name: cleanVendor.toUpperCase(),
      invoice_no: billNo,
      invoice_date: txn.date || new Date().toISOString().split('T')[0],
      gst_rate: '18',
      grand_total: Number(txn.debit || 0).toString()
    });
    setShowNewPurchaseForm(false);
    setShowNewExpenseHeadForm(false);

    loadInvoices();
    loadLedgers();
  };

  const createAndMatchPurchaseInvoice = async () => {
    if (!newPurchaseForm.supplier_name.trim()) { toast.error('Supplier name is required'); return; }
    if (!newPurchaseForm.invoice_no.trim()) { toast.error('Invoice/Bill number is required'); return; }
    if (!newPurchaseForm.invoice_date.trim()) { toast.error('Invoice/Bill date is required'); return; }

    setSavingPurchase(true);
    try {
      const gtotal = Number(newPurchaseForm.grand_total || 0);
      const rate = Number(newPurchaseForm.gst_rate || 0);
      const total_gst = Math.round((gtotal - (gtotal / (1 + rate / 100)) + Number.EPSILON) * 100) / 100;
      const taxable_amount = Math.round((gtotal - total_gst + Number.EPSILON) * 100) / 100;

      const payload = {
        company_id: selected?.company_id || '',
        client_name: selected?.account_holder || '',
        supplier_name: newPurchaseForm.supplier_name.trim(),
        supplier_gstin: '',
        invoice_no: newPurchaseForm.invoice_no.trim(),
        invoice_date: newPurchaseForm.invoice_date,
        taxable_amount,
        total_gst,
        grand_total: gtotal,
        currency: 'INR'
      };

      const { data } = await api.post('/purchase-invoices', payload);
      const newInv = data.purchase_invoice;

      // Force cache reset
      setInvoiceCache([]);

      const matched_label = `${invNumber(newInv) || '—'} · ${invParty(newInv) || '—'}`.trim();
      const matchPayload = {
        matched_type: 'purchase',
        matched_id: newInv.id,
        matched_label,
        post_journal: true,
        confidence: 100
      };

      await api.post(`/bank-transactions/${matchDialog.txn.id}/match`, matchPayload);
      toast.success('Bill created and transaction matched!');

      const origTxn = matchDialog.txn;
      setMatchDialog(null);
      await fetchAccounts();
      await fetchTransactions(selected.id);

      // AI Copilot automatically matches similar transactions
      await checkAndAutoMatchSimilar(origTxn, newInv, 'invoice');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create and match bill');
    } finally {
      setSavingPurchase(false);
    }
  };

  const checkAndAutoMatchSimilar = async (matchedTxn, matchTarget, type) => {
    // Find all unmatched, non-ignored transactions in the currently selected bank account, excluding matchedTxn itself
    const unmatched = transactions.filter(t => t.id !== matchedTxn.id && !t.matched_type && !t.ignored);
    const similarTxns = [];

    for (const other of unmatched) {
      const sim = getTxnSimilarity(matchedTxn, other);
      if (sim >= 90) {
        similarTxns.push({ txn: other, score: sim });
      }
    }

    if (similarTxns.length === 0) return;

    toast.info(`🤖 AI Copilot: Found ${similarTxns.length} transactions of 90%+ similar nature. Auto-matching them now...`, {
      icon: '🤖',
      duration: 3500
    });

    let successCount = 0;
    try {
      for (const item of similarTxns) {
        if (type === 'ledger') {
          const matched_type = matchTarget.code === '9998' ? 'suspense' : 'expense';
          const matched_label = `${matchTarget.code} · ${matchTarget.name}`;
          const payload = { matched_type, matched_id: matchTarget.id, matched_label, post_journal: true };
          await api.post(`/bank-transactions/${item.txn.id}/match`, payload);
          successCount++;
        } else if (type === 'invoice') {
          const suggestions = suggestionsFor(item.txn);
          if (suggestions.length && suggestions[0].score >= 70) {
            const bestInv = suggestions[0].inv;
            const isDebit = Number(item.txn.debit || 0) > 0;
            const matched_type = isDebit ? 'purchase' : 'sale';
            const matched_label = `${invNumber(bestInv) || '—'} · ${invParty(bestInv) || '—'}`.trim();
            const payload = { 
              matched_type, 
              matched_id: bestInv.id, 
              matched_label, 
              post_journal: true, 
              confidence: suggestions[0].score 
            };
            await api.post(`/bank-transactions/${item.txn.id}/match`, payload);
            successCount++;
          } else {
            const isDebit = Number(item.txn.debit || 0) > 0;
            const matched_type = isDebit ? 'purchase' : 'sale';
            const matched_label = `${invNumber(matchTarget) || '—'} · ${invParty(matchTarget) || '—'}`.trim();
            const payload = { 
              matched_type, 
              matched_id: matchTarget.id, 
              matched_label, 
              post_journal: true, 
              confidence: item.score 
            };
            await api.post(`/bank-transactions/${item.txn.id}/match`, payload);
            successCount++;
          }
        }
      }
      if (successCount > 0) {
        toast.success(`🤖 AI Copilot: Auto-matched ${successCount} additional similar transactions!`);
        await fetchTransactions(selected.id);
      }
    } catch (err) {
      console.error('Error auto-matching similar transactions:', err);
    }
  };

  // `tds` is undefined on the first click: we first ask the server whether the shortfall looks like TDS.
  // After the person answers the question it is { apply, section, amount }, and the match goes through.
  const confirmMatch = async (txn, inv, score, tds) => {
    try {
      const isDebit = Number(txn.debit || 0) > 0;
      const matched_type = isDebit ? 'purchase' : 'sale';
      const matched_label = `${invNumber(inv) || '—'} · ${invParty(inv) || '—'}`.trim();
      if (tds === undefined) {
        try {
          const { data } = await api.post('/tds/shortfall-check', {
            side: matched_type, invoice_id: inv.id, amount: Number(isDebit ? txn.debit : txn.credit) || 0, payment_date: txn.date || '' });
          if (data?.matches?.length) { setTdsChoice({ apply: false }); setTdsAsk({ txn, inv, score }); return 'tds'; }
        } catch { /* no check possible: carry on as an ordinary match */ }
      }
      const payload = { matched_type, matched_id: inv.id, matched_label, post_journal: true, confidence: score ?? null,
        ...(tds?.apply ? { tds_section: tds.section, tds_amount: tds.amount } : {}) };
      if (txn.matched_type) {
        await api.post(`/bank-transactions/${txn.id}/edit-match`, payload);
        toast.success('Match updated · ledger updated');
      } else {
        await api.post(`/bank-transactions/${txn.id}/match`, payload);
        toast.success('Matched · ledger updated');
      }
      setTdsAsk(null);
      setMatchDialog(null);
      await fetchTransactions(selected.id);

      // Trigger auto matching for similar items
      await checkAndAutoMatchSimilar(txn, inv, 'invoice');
      return true;
    } catch (err) {
      if (isReceiptExists(err)) { offerReceiptLink(txn, inv.id, `${invNumber(inv) || ''} · ${invParty(inv) || ''}`); return 'link'; }
      toast.error(err.response?.data?.detail || 'Failed to match');
      lastMatchError.current = err.response?.data?.detail || 'Failed to match';
      return false;
    }
  };

  // Match a bank line to a chart-of-accounts head (any expense ledger, or the
  // "Suspense Account" 9998). Backend posts Dr <head>/Cr Bank for debits and
  // the reverse for credits — see backend/bank_accounts.py::_auto_post_for_match.
  const confirmLedgerMatch = async (txn, acct, opts = {}) => {
    try {
      const matched_type = opts.suspense ? 'suspense' : 'expense';
      const matched_label = `${acct.code} · ${acct.name}`;
      const payload = { matched_type, matched_id: acct.id, matched_label, post_journal: true };
      if (txn.matched_type) {
        await api.post(`/bank-transactions/${txn.id}/edit-match`, payload);
        toast.success(opts.suspense ? 'Parked in Suspense · ledger posted' : 'Matched to head · ledger posted');
      } else {
        await api.post(`/bank-transactions/${txn.id}/match`, payload);
        toast.success(opts.suspense ? 'Parked in Suspense · ledger posted' : 'Matched to head · ledger posted');
      }
      setMatchDialog(null);
      await fetchTransactions(selected.id);

      // Trigger auto matching for similar items
      await checkAndAutoMatchSimilar(txn, acct, 'ledger');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to match');
    }
  };

  // One-click: park directly to Suspense from the transaction row, no dialog.
  // A document was just created for this bank line: match the line to it with the normal match flow, so the TDS
  // question, the duplicate-receipt guard and the ledger posting all behave exactly as for any other match.
  const matchToCreated = async (kind, doc) => {
    const txn = createFor;
    if (!txn || !doc?.id) return;
    setCreateFor(null);
    lastMatchError.current = '';
    const out = await confirmMatch(txn, doc, null);
    if (out === false) setMatchFail({ txn, doc, kind, reason: lastMatchError.current });
    else if (out === true) toast.success(`${kind === 'sale' ? 'Invoice' : 'Bill'} created and matched`);
  };

  const retryMatchFail = async () => {
    const f = matchFail; if (!f) return;
    lastMatchError.current = '';
    const out = await confirmMatch(f.txn, f.doc, null);
    if (out === false) setMatchFail({ ...f, reason: lastMatchError.current }); else setMatchFail(null);
  };

  const deleteCreatedDoc = async () => {
    const f = matchFail; if (!f) return;
    if (!window.confirm(`Delete ${f.kind === 'sale' ? 'invoice' : 'bill'} ${invNumber(f.doc)}? It was created from this bank line and is not matched.`)) return;
    try {
      await api.delete(f.kind === 'sale' ? `/invoices/${f.doc.id}` : `/purchase-invoices/${f.doc.id}`);
      toast.success('Deleted'); setMatchFail(null);
    } catch (err) { toast.error(err.response?.data?.detail || 'Could not delete it'); }
  };

  const parkToSuspense = async (txn) => {
    if (!ledgerCache.length) await loadLedgers(true);
    const list = ledgerCache.length ? ledgerCache : [];
    const suspense = list.find(a => a.code === '9998') || list.find(a => /suspense/i.test(a.name || ''));
    if (!suspense) {
      toast.error('Suspense account not found — open the Chart of Accounts once to seed defaults.');
      return;
    }
    await confirmLedgerMatch(txn, suspense, { suspense: true });
  };

  const createHead = async () => {
    if (!newHead.code.trim() || !newHead.name.trim()) { toast.error('Code and name are required'); return; }
    setSavingHead(true);
    try {
      const { data } = await api.post('/chart-of-accounts', {
        company_id: selected?.company_id || '',
        code: newHead.code.trim(), name: newHead.name.trim(),
        type: newHead.type, sub_type: newHead.sub_type,
      });
      toast.success(`Ledger head "${data.name}" created`);
      setLedgerCache(prev => [...prev, data].sort((a, b) => (a.code || '').localeCompare(b.code || '')));
      setShowNewHead(false);
      setNewHead({ code: '', name: '', type: 'expense', sub_type: 'operating_expense' });
      // Immediately offer to match the current transaction to the new head
      if (matchDialog?.txn) await confirmLedgerMatch(matchDialog.txn, data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create ledger head');
    } finally { setSavingHead(false); }
  };

  const getSuggestedExpenseCode = () => {
    const codes = ledgerCache.map(c => Number(c.code)).filter(c => c >= 5000 && c < 6000);
    if (!codes.length) return '5100';
    return String(Math.max(...codes) + 10);
  };

  const createAndMatchDirectExpense = async () => {
    if (!newExpenseHead.code.trim() || !newExpenseHead.name.trim()) {
      toast.error('Code and name are required');
      return;
    }
    setSavingExpenseHead(true);
    try {
      const { data: acct } = await api.post('/chart-of-accounts', {
        company_id: selected?.company_id || '',
        code: newExpenseHead.code.trim(),
        name: newExpenseHead.name.trim(),
        type: 'expense',
        sub_type: 'operating_expense'
      });
      toast.success(`Expense Account "${acct.name}" created successfully`);
      setLedgerCache(prev => [...prev, acct].sort((a, b) => (a.code || '').localeCompare(b.code || '')));
      setShowNewExpenseHeadForm(false);
      if (matchDialog?.txn) {
        await confirmLedgerMatch(matchDialog.txn, acct);
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create and match expense account');
    } finally {
      setSavingExpenseHead(false);
    }
  };


  const viewAudit = async (txn) => {
    try {
      const { data } = await api.get(`/bank-transactions/${txn.id}/audit-trail`);
      setAuditDialog({ txn, entries: Array.isArray(data) ? data : (data?.entries || [data]) });
    } catch { toast.error('No audit trail available'); }
  };

  const viewLedger = (txn) => {
    if (!txn.journal_entry_id) { toast.error('No journal entry posted for this transaction yet'); return; }
    navigate(`/journal-entries?entry=${txn.journal_entry_id}`);
  };

  const toggleIgnore = async (txn) => {
    const next = !txn.ignored;
    setTransactions(ts => ts.map(x => x.id === txn.id ? { ...x, ignored: next } : x));
    try {
      await api.post(`/bank-transactions/${txn.id}/ignore`, { ignored: next });
    } catch {
      toast.error('Failed to update — reverting');
      setTransactions(ts => ts.map(x => x.id === txn.id ? { ...x, ignored: !next } : x));
    }
  };

  const selectedList = Object.keys(selectedIds).filter(k => selectedIds[k]);
  const bulkUnmatch = async () => {
    if (!selectedList.length) return;
    if (!window.confirm(`Unmatch ${selectedList.length} transactions? Journal entries will be reversed. Invoices and audit history are preserved.`)) return;
    for (const id of selectedList) { await unmatchTxn(id, true); }
    toast.success(`${selectedList.length} unmatched`);
  };
  const bulkIgnore = async () => {
    if (!selectedList.length) return;
    const ids = [...selectedList];
    setTransactions(ts => ts.map(t => selectedIds[t.id] ? { ...t, ignored: true } : t));
    setSelectedIds({});
    try {
      await Promise.all(ids.map(id => api.post(`/bank-transactions/${id}/ignore`, { ignored: true })));
      toast.success(`${ids.length} marked ignored`);
    } catch {
      toast.error('Some transactions could not be marked ignored');
      await fetchTransactions(selected.id);
    }
  };

  const filteredInvoices = useMemo(() => {
    if (!matchDialog?.txn) return [];
    const isDebit = Number(matchDialog.txn.debit || 0) > 0;
    const q = invoiceSearch.trim().toLowerCase();
    
    // If it's debit, show ONLY purchase invoices; if it's credit, show ONLY sales invoices
    const base = invoiceCache.filter(i => isDebit ? !!i.isPurchase : !i.isPurchase);
    
    if (!q) return base.slice(0, 200);
    return base.filter(i => {
      const hay = [invNumber(i), invParty(i), i.gstin, i.customer_gstin, i.supplier_gstin, invAmount(i), invDate(i)]
        .filter(Boolean).join(' ').toLowerCase();
      return hay.includes(q);
    }).slice(0, 200);
  }, [invoiceCache, invoiceSearch, matchDialog?.txn]);

  const filteredLedgers = useMemo(() => {
    const q = invoiceSearch.trim().toLowerCase();
    const base = (ledgerCache || []).filter(a => a.is_active !== false);
    if (!q) return base.slice(0, 300);
    return base.filter(a => `${a.code} ${a.name} ${a.type} ${a.sub_type}`.toLowerCase().includes(q)).slice(0, 300);
  }, [ledgerCache, invoiceSearch]);

  if (loading) return <ContentLoader />;

  if (showClassify && selected) {
    return (
      <div className={`min-h-full ${isDark ? 'bg-slate-900' : 'bg-slate-50'}`}>
        <ClassifyByParty key={selected.id} account={selected} ledgers={ledgerCache} companies={companies} accounts={accounts}
          onSwitchAccount={(a) => { setCompanyFilter(a.company_id || ''); setSelected(a); }}
          onBack={() => { setShowClassify(false); fetchAccounts(); fetchTransactions(selected.id); }}
          onChanged={() => { fetchAccounts(); }}
          onHeadAdded={(h) => setLedgerCache(prev => [...prev, h].sort((a, b) => (a.code || '').localeCompare(b.code || '')))} />
      </div>
    );
  }

  return (
    <div className={`min-h-full ${isDark ? 'bg-slate-900' : 'bg-slate-50'}`}>
      <div className="space-y-5 w-full">
        <div className="rounded-3xl overflow-hidden shadow-xl" style={{ background: `linear-gradient(135deg, ${COLORS.deepBlue}, ${COLORS.mediumBlue})` }}>
          <div className="p-6 md:p-7 flex flex-col lg:flex-row lg:items-center justify-between gap-5 text-white">
            <div className="flex items-start gap-4 min-w-0 flex-1">
              <div className="h-14 w-14 rounded-2xl bg-white/15 border border-white/20 flex items-center justify-center shadow-lg shrink-0">
                <Landmark className="h-7 w-7" />
              </div>
              <div className="min-w-0">
                <p className="text-xs uppercase tracking-[0.25em] text-blue-100 font-bold">Accounts</p>
                <h1 className="text-2xl md:text-3xl font-bold tracking-tight mt-1">Bank Accounts</h1>
                <p className="text-sm text-blue-100 mt-1 max-w-2xl">
                  Upload a statement from any bank. Transactions are read automatically, matched to purchase/sale invoices, and posted to the ledger.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2 shrink-0 lg:max-w-full">
              <Button onClick={() => setShowNewAccount(true)} variant="outline" className="shrink-0 whitespace-nowrap bg-white/10 border-white/25 text-white hover:bg-white/20">
                <Plus className="h-4 w-4 mr-2" /> Add bank account
              </Button>
              <Button onClick={fetchAccounts} variant="outline" className="shrink-0 whitespace-nowrap bg-white/10 border-white/25 text-white hover:bg-white/20">
                <RefreshCw className="h-4 w-4 mr-2" /> Refresh
              </Button>
            </div>
          </div>
        </div>

        <CompanyBar companies={companies} value={companyFilter} onChange={setCompanyFilter} />

        <GuidanceNote pageKey="bank-accounts" isDark={isDark} />

        <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
          {[
            { label: 'Bank Accounts', value: stats.accountCount, icon: Landmark, color: COLORS.mediumBlue },
            { label: 'Total Balance', value: fmtC(stats.totalBalance), icon: CheckCircle2, color: COLORS.emeraldGreen },
            { label: 'Matched (this account)', value: stats.matched, icon: Link2, color: COLORS.deepBlue },
            { label: 'Unmatched (this account)', value: Math.max(stats.unmatched, 0), icon: AlertTriangle, color: stats.unmatched || stats.parked ? COLORS.amber : COLORS.emeraldGreen, note: stats.parked ? `+ ${stats.parked} in Suspense` : '' },
          ].map((s) => (
            <div key={s.label} className={`rounded-2xl border p-4 shadow-sm ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[10px] uppercase tracking-widest font-bold text-slate-400">{s.label}</p>
                  <p className={`text-xl font-bold mt-1 ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>{s.value}</p>
                  {s.note ? <p className="text-[10px] font-bold text-amber-600 mt-0.5">{s.note}</p> : null}
                </div>
                <div className="h-10 w-10 rounded-xl flex items-center justify-center text-white" style={{ background: s.color }}>
                  <s.icon className="h-5 w-5" />
                </div>
              </div>
            </div>
          ))}
        </div>

        <div className="space-y-5">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-widest text-slate-400 px-1 mb-2">Your bank accounts</p>
            {accounts.length === 0 ? (
              <div className={`rounded-3xl border shadow-sm p-6 text-center ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
                <p className="text-sm text-slate-400">No bank accounts yet. Add one to get started.</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
                {accounts.filter(a => !companyFilter || a.company_id === companyFilter).map(a => (
                  <button key={a.id} onClick={() => setSelected(a)}
                    className={`w-full text-left rounded-2xl p-4 border shadow-sm transition flex items-center justify-between gap-2 ${
                      selected?.id === a.id ? 'border-blue-300 bg-blue-50/60'
                      : isDark ? 'bg-slate-800 border-slate-700 hover:bg-slate-700/40' : 'bg-white border-slate-200 hover:bg-slate-50'
                    }`}>
                    <div className="min-w-0">
                      <p className={`font-bold text-sm truncate ${isDark && selected?.id !== a.id ? 'text-slate-100' : 'text-slate-900'}`}>{a.bank_name}</p>
                      <p className="text-xs text-slate-400 truncate">{a.account_number_masked || a.account_holder}</p>
                      {a.company_id && companies.find(c => c.id === a.company_id) && (
                        <p className="text-[10px] text-blue-500 font-semibold truncate mt-0.5">
                          {companies.find(c => c.id === a.company_id)?.name}
                        </p>
                      )}
                      <p className="text-sm font-bold mt-1" style={{ color: COLORS.emeraldGreen }}>{fmtC(a.current_balance)}</p>
                    </div>
                    <div className="flex flex-col items-end gap-2">
                      <ChevronRight className="h-4 w-4 text-slate-300" />
                      <div className="flex items-center gap-2">
                        {canEditBank && <Edit3 className="h-3.5 w-3.5 text-slate-400 hover:text-blue-500 cursor-pointer"
                          onClick={(e) => { e.stopPropagation(); openEditAccount(a); }} />}
                        {canDeleteBank && <Trash2 className="h-3.5 w-3.5 text-slate-400 hover:text-rose-500 cursor-pointer"
                          onClick={(e) => { e.stopPropagation(); deleteAccount(a.id); }} />}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-4">
            {!selected ? (
              <div className={`rounded-3xl border shadow-sm py-20 text-center ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
                <Landmark className="h-12 w-12 mx-auto text-slate-300 mb-3" />
                <p className="text-sm font-semibold text-slate-400">Select or add a bank account</p>
              </div>
            ) : (
              <>
                <div className={`rounded-3xl border shadow-sm p-5 ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
                  <div className="flex items-center justify-between gap-3 mb-4 flex-wrap">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="h-10 w-10 rounded-xl flex items-center justify-center text-white shrink-0" style={{ background: COLORS.mediumBlue }}>
                        <UploadCloud className="h-5 w-5" />
                      </div>
                      <div className="min-w-0">
                        <h2 className={`font-bold truncate ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>Upload statement — {selected.bank_name}</h2>
                        <p className="text-xs text-slate-400">CSV, XLSX, or PDF exports. Large PDFs auto-batch (3 pages/req, parallel).</p>
                      </div>
                    </div>
                  </div>

                  {/* Duplicate-avoidance banner — surfaces what's already on file
                      (from the Invoicing/Purchases cache loaded for this company)
                      so the user can confirm nothing gets booked twice before
                      reading a statement in. */}
                  {(() => {
                    const openSales = invoiceCache.filter(r => !r.isPurchase && !['paid', 'cancelled'].includes((r.status || '').toLowerCase()));
                    const openPurchases = invoiceCache.filter(r => r.isPurchase && (r.payment_status || 'unpaid').toLowerCase() !== 'paid');
                    return (
                      <button
                        type="button"
                        onClick={() => setShowExistingRecords(true)}
                        className={`w-full mb-4 rounded-2xl border px-4 py-3 flex items-center gap-3 text-left transition-all hover:shadow-md ${
                          isDark ? 'bg-emerald-950/20 border-emerald-800/40 hover:bg-emerald-950/30' : 'bg-emerald-50/70 border-emerald-200 hover:bg-emerald-50'
                        }`}
                      >
                        <div className="h-9 w-9 rounded-xl flex items-center justify-center text-white shrink-0" style={{ background: COLORS.emeraldGreen }}>
                          <ShieldCheck className="h-4.5 w-4.5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className={`text-sm font-bold ${isDark ? 'text-emerald-300' : 'text-emerald-800'}`}>
                            {invoiceLoading ? 'Checking existing records…' : `${openSales.length} open sale${openSales.length === 1 ? '' : 's'} · ${openPurchases.length} open purchase${openPurchases.length === 1 ? '' : 's'} already on file`}
                          </p>
                          <p className={`text-[11px] ${isDark ? 'text-emerald-400/80' : 'text-emerald-700/80'}`}>Review before uploading — matching statement lines link to these automatically, so nothing is entered twice.</p>
                        </div>
                        <Badge variant="outline" className={`shrink-0 text-[10px] ${isDark ? 'border-emerald-700 text-emerald-300' : 'border-emerald-300 text-emerald-700'}`}>Review</Badge>
                      </button>
                    );
                  })()}

                  <div
                    onDragOver={handleDragOver}
                    onDragLeave={handleDragLeave}
                    onDrop={handleDrop}
                    className={`border-2 border-dashed rounded-2xl p-6 text-center transition-all ${
                      isDragging
                        ? (isDark ? 'border-blue-400 bg-blue-950/40 scale-[1.01]' : 'border-blue-400 bg-blue-100/60 scale-[1.01]')
                        : (isDark ? 'border-slate-700 bg-slate-900/60' : 'border-blue-100 bg-blue-50/60')
                    }`}
                  >
                    <input ref={fileRef} type="file" multiple accept=".csv,.xlsx,.xls,.xlsm,.txt,.tsv,.htm,.html,.xml,.pdf" className="hidden" onChange={e => addFiles(e.target.files)} />
                    {!queue.length ? (
                      <>
                        <UploadCloud className="h-9 w-9 mx-auto mb-3" style={{ color: COLORS.mediumBlue }} />
                        <p className={`text-sm font-semibold ${isDark ? 'text-slate-200' : 'text-slate-700'}`}>Drag &amp; drop your statements here</p>
                        <p className="text-xs text-slate-400 mt-1">one or many files at once — for example a whole year of monthly PDFs</p>
                        <div className="mt-3">
                          <Button type="button" variant="outline" onClick={() => fileRef.current?.click()} className="rounded-xl">Browse files</Button>
                        </div>
                      </>
                    ) : (
                      <div className="text-left" data-testid="statement-queue">
                        <p className={`text-sm font-bold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{queue.length} statement{queue.length === 1 ? '' : 's'} ready</p>
                        <p className="text-[11px] text-slate-400 mb-2">Uploaded one after another, oldest month first when the file names show the month. Add more any time, or drop them on this box.</p>
                        <div className="max-h-[320px] overflow-y-auto pr-1">
                          {queue.map((q) => (
                            <div key={q.id} className={`flex items-center gap-3 p-2.5 mb-1.5 ${isDark ? 'bg-slate-800 border border-slate-700' : 'bg-white border border-slate-200'}`}>
                              <div className="h-8 w-8 flex items-center justify-center text-white shrink-0 text-[10px] font-bold" style={{ background: q.status === 'failed' ? '#b91c1c' : q.status === 'password' ? '#b45309' : COLORS.mediumBlue }}>
                                {(q.file.name.split('.').pop() || '').toUpperCase().slice(0, 4)}
                              </div>
                              <div className="min-w-0 flex-1">
                                <p className={`text-sm font-semibold truncate ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{q.file.name}</p>
                                <p className="text-[11px] text-slate-400">{fmtFileSize(q.file.size)}</p>
                              </div>
                              <div className={`text-xs font-semibold text-right max-w-[280px] ${q.status === 'done' ? 'text-emerald-600' : q.status === 'failed' ? 'text-red-600' : q.status === 'password' ? 'text-amber-600' : q.status === 'reading' ? 'text-blue-600' : 'text-slate-400'}`}>
                                {q.status === 'queued' && 'Waiting'}
                                {q.status === 'reading' && '● Reading and matching…'}
                                {q.status === 'done' && `✓ Done · ${q.message}`}
                                {q.status === 'failed' && `✕ ${q.message}`}
                                {q.status === 'password' && (<span>Needs password · <button type="button" className="underline" onClick={() => handleUpload(q.id)} disabled={uploading}>enter</button></span>)}
                              </div>
                              <button type="button" disabled={uploading && q.status === 'reading'} onClick={() => removeQueued(q.id)} aria-label={`Remove ${q.file.name}`} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 shrink-0">
                                <X className="h-4 w-4 text-slate-400" />
                              </button>
                            </div>
                          ))}
                        </div>
                        {queue.some((q) => q.status === 'done' || q.status === 'failed') && (
                          <div className="mt-2 grid grid-cols-2 sm:grid-cols-4 gap-2 text-center text-[11px] text-slate-500">
                            <div><b className="block text-base text-slate-800 dark:text-slate-100">{queue.filter((q) => q.status === 'done').length} of {queue.length}</b>statements done</div>
                            <div><b className="block text-base text-slate-800 dark:text-slate-100">{queue.reduce((n, q) => n + (q.saved || 0), 0)}</b>rows read</div>
                            <div><b className="block text-base text-slate-800 dark:text-slate-100">{queue.reduce((n, q) => n + (q.matched || 0), 0)}</b>matched</div>
                            <div><b className="block text-base text-slate-800 dark:text-slate-100">{queue.reduce((n, q) => n + (q.duplicates || 0), 0)}</b>already on file (skipped)</div>
                          </div>
                        )}
                      </div>
                    )}
                    <div className="mt-4 flex flex-wrap justify-center gap-2">
                      {queue.length > 0 && <Button type="button" variant="outline" onClick={() => fileRef.current?.click()} disabled={uploading} className="rounded-xl">Add more files</Button>}
                      {queue.length > 0 && <Button type="button" variant="outline" onClick={clearQueue} disabled={uploading} className="rounded-xl">Clear all</Button>}
                      <Button onClick={() => handleUpload()} disabled={uploading || !queue.some((q) => q.status !== 'done')} className="rounded-xl text-white" style={{ background: COLORS.deepBlue }}>
                        {uploading ? <MiniLoader height={18} /> : (queue.filter((q) => q.status !== 'done').length > 1 ? `Read & Match ${queue.filter((q) => q.status !== 'done').length} statements` : 'Read & Match')}
                      </Button>
                      <Button type="button" variant="outline" onClick={rematchParked} disabled={rematching} className="rounded-xl"
                        title="Settle lines parked in Suspense against invoices / bills that now match (fixes money counted twice)">
                        {rematching ? <MiniLoader height={18} /> : 'Re-match parked lines'}
                      </Button>
                      {canMatch && (
                        <Button type="button" variant="outline" onClick={() => { loadLedgers(); setShowClassify(true); }} className="rounded-xl"
                          title="Group the unmatched lines by party and pick a head once per party">
                          Classify by party
                        </Button>
                      )}
                      {canDeleteBank && (
                        <Button type="button" variant="outline" onClick={openReset} className="rounded-none border-red-300 text-red-700 hover:bg-red-50"
                          title="Remove this account's statement lines and the entries they created, then upload the statement again">
                          Start statement again
                        </Button>
                      )}
                    </div>
                    {lastStatement && (
                      <div className="mt-4 rounded-xl border border-slate-200 dark:border-slate-700 p-3 text-left text-[11px]">
                        <p className="font-bold text-slate-700 dark:text-slate-200 mb-1">
                          {lastStatement.check?.ok ? '✓ Statement checked against its running balance' : '⚠ Statement read — please review'}
                          {lastStatement.reader === 'ai' ? ' (read by AI)' : ''}
                        </p>
                        <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-slate-600 dark:text-slate-300">
                          <span>Period</span><span className="text-right">{lastStatement.period_from || '—'} to {lastStatement.period_to || '—'}</span>
                          <span>Opening balance</span><span className="text-right font-mono">{lastStatement.opening_balance == null ? '—' : fmtC(lastStatement.opening_balance)}</span>
                          <span>Withdrawals</span><span className="text-right font-mono">{fmtC(lastStatement.total_debit || 0)}</span>
                          <span>Deposits</span><span className="text-right font-mono">{fmtC(lastStatement.total_credit || 0)}</span>
                          <span>Closing balance</span><span className="text-right font-mono font-bold">{lastStatement.closing_balance == null ? '—' : fmtC(lastStatement.closing_balance)}</span>
                          <span>Rows read · new · already imported</span><span className="text-right">{lastStatement.check?.rows ?? 0} · {lastStatement.saved} · {lastStatement.duplicates}</span>
                        </div>
                        {(lastStatement.warnings || []).map((w, i) => <p key={i} className="mt-1 text-amber-700 dark:text-amber-300">• {w}</p>)}
                      </div>
                    )}
                    {progress && (
                      <div className="mt-4 text-left">
                        <div className="flex justify-between text-[11px] font-bold text-slate-500 mb-1">
                          <span>{progress.label}</span>
                          <span>{progress.pct}%</span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                          <div className="h-full rounded-full transition-all" style={{ width: `${progress.pct}%`, background: COLORS.mediumBlue }} />
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Futuristic AI Copilot Intelligence Hub */}
                <div className={`relative rounded-3xl border p-5 overflow-hidden shadow-md transition-all duration-300 ${
                  isDark 
                    ? 'bg-gradient-to-br from-slate-900 via-indigo-950/20 to-slate-900 border-indigo-500/30 shadow-indigo-500/5' 
                    : 'bg-gradient-to-br from-white via-indigo-50/20 to-white border-indigo-200 shadow-indigo-100/40'
                }`}>
                  {/* Subtle animated light trail at top */}
                  <div className="absolute top-0 left-0 right-0 h-[2px] bg-gradient-to-r from-transparent via-indigo-500 to-transparent animate-pulse" />
                  
                  <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4">
                    <div className="flex items-start gap-3.5">
                      <div className="h-10 w-10 rounded-2xl bg-indigo-500/10 border border-indigo-500/20 flex items-center justify-center text-indigo-500 flex-shrink-0 animate-pulse">
                        <Sparkles className="h-5 w-5" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <h3 className={`font-bold text-sm ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>AI Matchmaker &amp; AI Search</h3>
                          <span className="text-[9px] uppercase tracking-wider font-extrabold px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-500 border border-indigo-500/20">Active</span>
                        </div>
                        <p className="text-xs text-slate-400 mt-1 max-w-xl">
                          Our neural mapping engine analyzes transaction size, payment dates, party aliases, and narration references to automatically suggest ledger reconciliations.
                        </p>
                      </div>
                    </div>
                    
                    <div className="flex flex-wrap items-center gap-3 sm:self-center">
                      <div className="text-left sm:text-right px-3 py-1 rounded-xl bg-slate-500/5 border border-slate-500/10">
                        <span className="block text-[9px] uppercase tracking-wider font-bold text-slate-400">Match Confidence</span>
                        <span className="text-xs font-black text-indigo-500">{copilotStats.avgScore}% avg</span>
                      </div>
                      
                      <div className="text-left sm:text-right px-3 py-1 rounded-xl bg-slate-500/5 border border-slate-500/10">
                        <span className="block text-[9px] uppercase tracking-wider font-bold text-slate-400">High Conf Ready</span>
                        <span className="text-xs font-black text-emerald-500">{copilotStats.highConfCount} rows</span>
                      </div>
                      
                      <Button
                        onClick={autoMatchAllHighConfidence}
                        disabled={isAutoMatching || transactions.filter(t => !t.matched_type && !t.ignored).length === 0}
                        className="rounded-xl text-white font-bold text-xs shadow-sm shadow-indigo-500/20 px-4 bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-700 hover:to-violet-700 border-none h-9 gap-1.5"
                      >
                        {isAutoMatching ? (
                          <MiniLoader height={14} />
                        ) : (
                          <>
                            <Sparkles className="h-3.5 w-3.5" />
                            <span>Run AI Auto-Match</span>
                          </>
                        )}
                      </Button>
                    </div>
                  </div>
                </div>

                <div className={`rounded-3xl border shadow-sm overflow-hidden ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
                  <div className="p-4 border-b flex flex-col md:flex-row md:items-center justify-between gap-3" style={{ borderColor: isDark ? '#334155' : '#e2e8f0' }}>
                    <div className="flex items-center justify-between w-full md:w-auto">
                      <div>
                        <h2 className={`font-bold ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>Transactions</h2>
                        <p className="text-xs text-slate-400">{visibleTxns.length} of {transactions.length} rows</p>
                      </div>
                    </div>
                    
                    <div className="flex flex-wrap items-center gap-3 w-full md:w-auto">
                      {/* Interactive Instant Local Search Box */}
                      <div className="relative w-full sm:w-48 lg:w-60">
                        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
                        <Input 
                          placeholder="Instant feed search…" 
                          value={txnSearchText} 
                          onChange={(e) => setTxnSearchText(e.target.value)} 
                          className="pl-8 h-8 text-xs w-full bg-slate-500/5 border-slate-500/10 focus:border-indigo-500 transition-all rounded-xl" 
                        />
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        {['all','matched','suspense','unmatched','ignored'].map(f => (
                          <button key={f} onClick={() => setFilter(f)}
                            className={`text-[11px] font-bold px-3 py-1 rounded-full border transition ${filter === f ? 'bg-blue-600 text-white border-blue-600' : 'bg-white text-slate-600 border-slate-200 hover:border-blue-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700'}`}>
                            {f[0].toUpperCase() + f.slice(1)}
                          </button>
                        ))}
                      </div>
                      
                      {selectedList.length > 0 && canMatch && (
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-[11px] font-bold text-slate-500">{selectedList.length} selected</span>
                          <Button size="sm" variant="outline" className="rounded-full h-7 text-xs" onClick={bulkUnmatch}>Bulk Unmatch</Button>
                          <Button size="sm" variant="outline" className="rounded-full h-7 text-xs" onClick={bulkIgnore}>Bulk Ignore</Button>
                          <Button size="sm" variant="outline" className="rounded-full h-7 text-xs" onClick={() => { setSelectedIds({}); loadInvoices(); toast.success('Suggestions refreshed'); }}>Refresh Suggestions</Button>
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="divide-y max-h-[600px] overflow-y-auto" style={{ borderColor: isDark ? '#334155' : '#e2e8f0' }}>
                    {txnLoading ? (
                      <div className="p-10 text-center"><MiniLoader height={24} /></div>
                    ) : visibleTxns.length === 0 ? (
                      <div className="py-16 text-center">
                        <p className="text-sm font-semibold text-slate-400">No transactions to show</p>
                        <p className="text-xs text-slate-400 mt-1">Upload a statement above or switch the filter.</p>
                      </div>
                    ) : shownTxns.map(t => {
                      const top = topByTxn[t.id] || null;
                      const hasSuggestion = t.suggested_match && t.suggested_match.pending_approval;
                      const isUnmatched = !t.matched_type && !t.ignored;
                      const parked = isParked(t) && !t.ignored;
                      const needsHead = isUnmatched || parked;
                      
                      // Compute special background styles based on status
                      let rowBgClass = isDark ? 'hover:bg-slate-700/40' : 'hover:bg-slate-50';
                      let borderClass = '';
                      
                      if (parked) {
                        rowBgClass = isDark ? 'bg-amber-950/10 hover:bg-amber-950/20' : 'bg-amber-50/40 hover:bg-amber-50/70';
                        borderClass = 'border-l-4 border-amber-500';
                      } else if (isUnmatched) {
                        if (hasSuggestion) {
                          rowBgClass = isDark ? 'bg-indigo-950/15 hover:bg-indigo-950/25' : 'bg-indigo-50/50 hover:bg-indigo-50/80';
                          borderClass = 'border-l-4 border-indigo-500';
                        } else if (t.credit) {
                          rowBgClass = isDark ? 'bg-amber-950/10 hover:bg-amber-950/20' : 'bg-amber-50/40 hover:bg-amber-50/70';
                          borderClass = 'border-l-4 border-amber-500';
                        } else if (t.debit) {
                          rowBgClass = isDark ? 'bg-rose-950/10 hover:bg-rose-950/20' : 'bg-rose-50/30 hover:bg-rose-50/60';
                          borderClass = 'border-l-4 border-rose-400';
                        }
                      }

                      return (
                        <div key={t.id} className={`p-4 flex items-start gap-3 transition-colors ${rowBgClass} ${borderClass} ${t.ignored ? 'opacity-60' : ''}`}>
                          <input type="checkbox" className="mt-1"
                            checked={!!selectedIds[t.id]}
                            onChange={e => setSelectedIds(s => ({ ...s, [t.id]: e.target.checked }))} />
                          <div className="min-w-0 flex-1">
                            <p className={`text-sm font-semibold truncate ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>{t.description || 'No description'}</p>
                            <p className="text-xs text-slate-400 mt-0.5">
                              {fmtDate(t.date)} {t.reference ? `· ${t.reference}` : ''}
                            </p>
                            {t.note ? (
                              <p className="text-xs mt-1 px-2 py-1 border border-amber-300 bg-amber-50 text-amber-900 max-w-xl">📝 {t.note}</p>
                            ) : null}
                            
                            {/* Visual Discrepancy Badges & AI Suggestions */}
                            <div className="flex flex-wrap items-center gap-2 mt-2">
                              {t.ignored ? (
                                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200">Ignored</span>
                              ) : parked ? (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 border border-amber-200">
                                  <AlertCircle className="h-3 w-3 text-amber-600" /> In Suspense · not classified yet
                                </span>
                              ) : t.matched_type ? (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                                  <Link2 className="h-3 w-3" /> Matched · {t.matched_label || t.matched_type} {t.journal_entry_id ? '· posted' : ''}
                                </span>
                              ) : hasSuggestion ? (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-800 border border-indigo-200">
                                  <Sparkles className="h-3 w-3 text-indigo-600" /> Suggested Match (Pending Approval)
                                </span>
                              ) : t.credit ? (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 border border-amber-200">
                                  <AlertCircle className="h-3 w-3 text-amber-600" /> Missing Sale Invoice (Unreported Income)
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 border border-rose-200">
                                  <AlertTriangle className="h-3 w-3 text-rose-600" /> Missing Purchase/Expense Record
                                </span>
                              )}

                              {!isSettled(t) && !hasSuggestion && top && top.score >= 30 && (
                                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                                  Suggested Invoice: {invNumber(top.inv) || '—'} · {invParty(top.inv) || '—'} · {top.score}%
                                </span>
                              )}
                            </div>

                            {/* Pending Suggestion Confirmation Panel */}
                            {hasSuggestion && (
                              <div className="mt-3.5 p-3 rounded-xl border border-indigo-100 bg-white dark:bg-slate-800/80 shadow-sm space-y-2 max-w-xl">
                                <p className="text-xs text-slate-600 dark:text-slate-300">
                                  Prior matched logic pattern found: classify as <strong className="text-indigo-900 dark:text-indigo-200">{t.suggested_match.matched_label}</strong> ({t.suggested_match.matched_type})?
                                </p>
                                <div className="flex items-center gap-2">
                                  <button
                                    onClick={() => approveSuggestedMatch(t)}
                                    className="text-[11px] font-bold px-3 py-1 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg shadow-sm transition inline-flex items-center gap-1"
                                  >
                                    <Check className="h-3 w-3" /> Approve Match
                                  </button>
                                  <button
                                    onClick={() => rejectSuggestedMatch(t)}
                                    className="text-[11px] font-bold px-3 py-1 bg-white hover:bg-slate-50 text-slate-600 border border-slate-200 rounded-lg transition inline-flex items-center gap-1"
                                  >
                                    <X className="h-3 w-3" /> Reject
                                  </button>
                                </div>
                              </div>
                            )}

                            {/* Informative Help Text for discrepancies with integrated AI Suggestion & Quick Match */}
                            {needsHead && !hasSuggestion && top && top.score >= 70 ? (
                              <div className="mt-3 p-3 rounded-2xl border border-dashed border-emerald-500/30 bg-emerald-500/[0.02] max-w-xl flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-all">
                                <div className="space-y-0.5">
                                  <div className="flex items-center gap-1.5">
                                    <Sparkles className="h-3.5 w-3.5 text-emerald-500" />
                                    <span className={`text-xs font-bold ${isDark ? 'text-emerald-400' : 'text-emerald-700'}`}>
                                      AI Suggested: {top.score}% confidence match
                                    </span>
                                  </div>
                                  <p className={`text-xs font-medium truncate max-w-[320px] ${isDark ? 'text-slate-300' : 'text-slate-700'}`}>
                                    {invNumber(top.inv)} · {invParty(top.inv)} ({fmtC(invAmount(top.inv))})
                                  </p>
                                  <p className="text-[10px] text-slate-400">
                                    Why this matched: {getScoreReason(t, top.inv)}
                                  </p>
                                </div>
                                <button
                                  onClick={() => confirmMatch(t, top.inv, top.score)}
                                  className="self-end sm:self-center text-[11px] font-bold px-3 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg shadow-sm transition-all duration-200 flex items-center gap-1"
                                >
                                  <Check className="h-3.5 w-3.5" /> Quick Match
                                </button>
                              </div>
                            ) : parked && !hasSuggestion ? (
                              <p className="text-xs text-amber-700 mt-2 italic">
                                {t.credit
                                  ? `${fmtC(t.credit)} is in the books but parked in Suspense, so it is not in any real ledger yet. Match it to a sale invoice or pick the correct head.`
                                  : `${fmtC(t.debit)} is in the books but parked in Suspense, so it is not in any real ledger yet. Match it to a bill or pick the correct expense head.`}
                              </p>
                            ) : isUnmatched && !hasSuggestion ? (
                              <p className="text-xs text-slate-400 mt-2 italic">
                                {t.credit 
                                  ? `This deposit of ${fmtC(t.credit)} is on the statement but has no matching sale report invoice. Match it to an existing sale, park it, or create a record.`
                                  : `This expense of ${fmtC(t.debit)} is on the statement but has no matching purchase/expense bill. Match it, park it, or create a purchase bill.`
                                }
                              </p>
                            ) : null}

                            <div className="flex flex-wrap gap-1.5 mt-2.5">
                              {t.matched_type ? (
                                <>
                                  {canMatch && (
                                    <button onClick={() => openMatch(t, 'edit')} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-blue-400 hover:text-blue-600 inline-flex items-center gap-1">{parked ? <><Search className="h-3 w-3" /> Match</> : <><Edit3 className="h-3 w-3" /> Edit Match</>}</button>
                                  )}
                                  {canMatch && !parked && (
                                    <button onClick={() => unmatchTxn(t.id)} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-rose-400 hover:text-rose-600 inline-flex items-center gap-1"><Unlink className="h-3 w-3" /> Unmatch</button>
                                  )}
                                  {t.matched_id && DOC_TYPES.includes(t.matched_type) && (
                                    <button onClick={() => navigate(`/invoicing?open=${t.matched_id}`)} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-slate-400 inline-flex items-center gap-1"><Eye className="h-3 w-3" /> Invoice</button>
                                  )}
                                  {t.journal_entry_id && (
                                    <button onClick={() => viewLedger(t)} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-slate-400 inline-flex items-center gap-1"><BookOpen className="h-3 w-3" /> Ledger</button>
                                  )}
                                  <button onClick={() => viewAudit(t)} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-slate-400 inline-flex items-center gap-1"><History className="h-3 w-3" /> Audit</button>
                                </>
                              ) : (
                                <>
                                  {canMatch ? (
                                    <>
                                      <button onClick={() => openMatch(t, 'match')} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-emerald-400 hover:text-emerald-600 inline-flex items-center gap-1"><Search className="h-3 w-3" /> Match</button>
                                      <button onClick={() => setCreateFor(t)} data-testid="create-doc-row" title="No invoice yet? Create it here and match this line to it" className="text-[11px] font-bold px-2.5 py-1 border border-[#0d3b66] text-[#0d3b66] hover:bg-blue-50 inline-flex items-center gap-1">+ {Number(t.credit || 0) > 0 ? 'Create invoice' : 'Create bill'}</button>
                                      <button onClick={() => parkToSuspense(t)} title="Post to Suspense — reclassify to the correct expense head later" className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-amber-200 text-amber-700 hover:border-amber-400 hover:bg-amber-50 inline-flex items-center gap-1"><BookOpen className="h-3 w-3" /> Park to Suspense</button>
                                      <button onClick={() => toggleIgnore(t)} className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-slate-200 hover:border-slate-400 inline-flex items-center gap-1"><Ban className="h-3 w-3" /> {t.ignored ? 'Unignore' : 'Ignore'}</button>
                                    </>
                                  ) : (
                                    <span className="text-[10px] text-slate-400 italic">View only — request Match access from your admin</span>
                                  )}
                                </>
                              )}
                            </div>
                          </div>
                          <div className="text-right flex-shrink-0">
                            <p className={`font-bold ${t.debit ? 'text-rose-500' : 'text-emerald-600'}`}>
                              {t.debit ? `- ${fmtC(t.debit)}` : `+ ${fmtC(t.credit)}`}
                            </p>
                          </div>
                        </div>
                      );
                    })}
                    {!txnLoading && visibleTxns.length > shownTxns.length && (
                      <div className="p-3 text-center">
                        <Button size="sm" variant="outline" className="h-8 text-xs"
                          onClick={() => setRowLimit(n => n + PAGE_ROWS * 2)}>
                          Show more ({visibleTxns.length - shownTxns.length} remaining)
                        </Button>
                      </div>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      <CreateFromBankLine txn={createFor} companyId={selected?.company_id} companies={companies} isDark={isDark}
        onClose={() => setCreateFor(null)} onCreated={matchToCreated} />

      <Dialog open={!!matchFail} onOpenChange={(o) => { if (!o) setMatchFail(null); }}>
        <DialogContent className="rounded-none p-0 sm:max-w-md" data-testid="match-fail-dialog">
          <DialogHeader className="px-5 py-4 text-white bg-gradient-to-r from-[#0d3b66] to-[#2a75b3]">
            <DialogTitle className="text-white">Saved, but not matched yet</DialogTitle>
            <DialogDescription className="text-blue-100">{matchFail?.kind === 'sale' ? 'Invoice' : 'Bill'} {invNumber(matchFail?.doc)} exists.</DialogDescription>
          </DialogHeader>
          <div className="px-5 pb-5 space-y-3 text-sm">
            <p className="text-slate-700">{matchFail?.reason || 'The bank line could not be matched.'}</p>
            <div className="flex flex-wrap justify-end gap-2">
              <button type="button" onClick={deleteCreatedDoc} className="px-3 py-1.5 text-xs font-bold border border-rose-300 text-rose-700 hover:bg-rose-50">Delete it</button>
              <button type="button" onClick={() => setMatchFail(null)} className="px-3 py-1.5 text-xs font-bold border border-slate-300 text-slate-700 hover:bg-slate-50">Keep, match later</button>
              <button type="button" onClick={retryMatchFail} data-testid="match-retry" className="px-3 py-1.5 text-xs font-bold text-white bg-[#0d3b66]">✓ Try matching again</button>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Match / Edit Match dialog */}
      {/* "Is the shortfall TDS?" — asked once, before a bank line is matched to an invoice / bill that it under-pays */}
      <Dialog open={!!resetPlan} onOpenChange={(o) => { if (!o && !resetBusy) setResetPlan(null); }}>
        <DialogContent className="max-w-lg rounded-none sm:rounded-none p-0 overflow-hidden !flex flex-col max-h-[92dvh] gap-0" data-testid="bank-reset-dialog">
          <DialogTitle className="sr-only">Start this bank statement again</DialogTitle>
          <DialogDescription className="sr-only">Removes what the statement created so it can be uploaded fresh.</DialogDescription>
          {resetPlan && (
            <>
              <div className="bg-[#0d3b66] text-white px-5 py-4 shrink-0 pr-14">
                <p className="text-[10px] uppercase tracking-widest text-white/60">Bank accounts · {resetPlan.bank_account}</p>
                <h2 className="font-bold text-lg">Start this bank statement again</h2>
                <p className="text-xs text-white/70">Removes what the statement created, so you can upload it fresh.</p>
              </div>
              <div className="p-5 space-y-4 text-sm overflow-y-auto min-h-0 flex-1">
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-widest text-slate-500 mb-2">Will be removed</p>
                  <table className="w-full border-collapse"><tbody>
                    <tr><td className="border border-slate-200 px-3 py-2">Statement lines</td><td className="border border-slate-200 px-3 py-2 text-right font-bold">{resetPlan.transactions}</td></tr>
                    <tr><td className="border border-slate-200 px-3 py-2">Accounting entries they created (matches, suspense, TDS, corrections)</td><td className="border border-slate-200 px-3 py-2 text-right font-bold">{resetPlan.journal_entries}</td></tr>
                  </tbody></table>
                </div>
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-widest text-slate-500 mb-2">Will be put back to open</p>
                  <table className="w-full border-collapse"><tbody>
                    <tr><td className="border border-slate-200 px-3 py-2">Sales invoices the bank had marked paid</td><td className="border border-slate-200 px-3 py-2 text-right font-bold">{resetPlan.sales_invoices_set_back}</td></tr>
                    <tr><td className="border border-slate-200 px-3 py-2">Purchase bills the bank had marked paid</td><td className="border border-slate-200 px-3 py-2 text-right font-bold">{resetPlan.purchase_bills_set_back}</td></tr>
                  </tbody></table>
                </div>
                <div className="border border-emerald-200 bg-emerald-50 text-emerald-800 px-3 py-2.5 text-[13px] leading-relaxed">
                  <b>✓ Kept as they are:</b> {(resetPlan.keeps || []).join(' · ')}
                </div>
                {resetPlan.can_reset ? (
                  <div>
                    <label className="text-[13px] text-slate-600">Type <b>RESET</b> to confirm</label>
                    <Input value={resetText} onChange={(e) => setResetText(e.target.value)} placeholder="RESET" autoComplete="off"
                      className="mt-1.5 rounded-none tracking-widest" data-testid="bank-reset-confirm" />
                    <p className="text-[11.5px] text-slate-500 mt-2">After this, upload the bank statement again, then the purchase invoices. This cannot be undone.</p>
                  </div>
                ) : (
                  <div className="border border-red-200 bg-red-50 text-red-700 px-3 py-2.5 text-[13px]">
                    {resetPlan.blocked_by_lock} accounting entr{resetPlan.blocked_by_lock === 1 ? 'y is' : 'ies are'} in a locked period. Unlock the period first, then reset.
                  </div>
                )}
              </div>
              <div className="flex justify-end gap-2 px-5 py-3 border-t border-slate-200 bg-slate-50 shrink-0">
                <Button type="button" variant="outline" className="rounded-none" disabled={resetBusy} onClick={() => setResetPlan(null)}>Cancel</Button>
                <Button type="button" className="rounded-none text-white bg-red-700 hover:bg-red-800" data-testid="bank-reset-go"
                  disabled={resetBusy || !resetPlan.can_reset || resetText.trim().toUpperCase() !== 'RESET'} onClick={runReset}>
                  {resetBusy ? <MiniLoader height={18} /> : '✓ Reset statement data'}
                </Button>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={!!linkAsk} onOpenChange={(o) => { if (!o && !linkBusy) setLinkAsk(null); }}>
        <DialogContent className="max-w-lg rounded-none sm:rounded-none p-0 overflow-hidden !flex flex-col max-h-[92dvh] gap-0" data-testid="link-receipt-dialog">
          <DialogTitle className="sr-only">Link to receipt</DialogTitle>
          <DialogDescription className="sr-only">This invoice already has a receipt entered by hand.</DialogDescription>
          {linkAsk && (
            <>
              <div className="shrink-0 px-5 py-4 pr-12 text-white" style={{ background: 'linear-gradient(135deg,#0d3b66,#1769ff)' }}>
                <p className="text-[10px] uppercase tracking-widest text-white/60">Receipt already recorded</p>
                <h2 className="font-bold text-lg">{linkAsk.data.invoice_no} · {linkAsk.data.client_name}</h2>
                <p className="text-xs text-white/70">Bank line {fmtDate(linkAsk.txn.date)} · {fmtC(linkAsk.txn.credit)}</p>
              </div>
              <div className="flex-1 overflow-y-auto px-5 py-4 space-y-3">
                <p className="text-sm text-slate-700">This money is already in the books through a receipt entered by hand. Link the bank line to that receipt: nothing new is posted, so it is not counted twice.</p>
                {(linkAsk.data.receipts || []).length === 0 && <p className="text-sm text-slate-500">No receipt entered by hand was found on this invoice.</p>}
                {(linkAsk.data.receipts || []).map((r) => (
                  <div key={r.id} className={`border p-3 ${r.fits ? 'border-emerald-600 bg-emerald-50' : 'border-slate-300 bg-slate-50'}`}>
                    <div className="flex justify-between gap-3">
                      <div className="text-sm"><b>{fmtC(r.amount)}</b> <span className="text-slate-500">· {r.payment_date} · {String(r.payment_mode || '').toUpperCase()}{r.reference_no ? ` · ${r.reference_no}` : ''}</span></div>
                      <button type="button" disabled={!r.fits || linkBusy} onClick={() => runLinkReceipt(r.id)} data-testid="link-receipt-pick"
                        className="px-3 py-1.5 text-xs font-bold text-white bg-[#1769ff] hover:bg-[#0f57e0] disabled:opacity-40 disabled:cursor-not-allowed">✓ Link</button>
                    </div>
                    {!r.fits && <p className="mt-1 text-[11px] text-amber-700">{r.linked_to_other_line ? 'Already linked to another bank line.' : `Differs from the bank line by ${fmtC(Math.abs(r.difference))}. Correct the receipt amount first.`}</p>}
                  </div>
                ))}
              </div>
              <div className="shrink-0 border-t border-slate-200 bg-slate-50 px-5 py-3 flex justify-end">
                <button type="button" onClick={() => setLinkAsk(null)} disabled={linkBusy} className="px-4 py-2 text-sm font-bold border border-slate-300 hover:bg-white">Cancel</button>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={!!tdsAsk} onOpenChange={(o) => { if (!o) setTdsAsk(null); }}>
        <DialogContent className="max-w-lg rounded-none sm:rounded-none p-0 overflow-hidden">
          <DialogTitle className="sr-only">Is the shortfall TDS?</DialogTitle>
          <DialogDescription className="sr-only">The bank line is less than the invoice or bill.</DialogDescription>
          {tdsAsk && (
            <>
              <div className="bg-[#0d3b66] text-white px-5 py-4">
                <p className="text-[10px] uppercase tracking-widest text-white/60">{Number(tdsAsk.txn.debit || 0) > 0 ? 'Paid less than the bill' : 'Received less than the invoice'}</p>
                <h2 className="font-bold text-lg">{invNumber(tdsAsk.inv) || '—'} · {invParty(tdsAsk.inv) || '—'}</h2>
                <p className="text-xs text-white/70">Bank line {fmtDate(tdsAsk.txn.date)} · {fmtC(Number(tdsAsk.txn.debit || 0) || Number(tdsAsk.txn.credit || 0))}</p>
              </div>
              <div className="p-5 space-y-4">
                <TdsShortfallPrompt side={Number(tdsAsk.txn.debit || 0) > 0 ? 'purchase' : 'sale'} invoiceId={tdsAsk.inv.id}
                  amount={Number(tdsAsk.txn.debit || 0) || Number(tdsAsk.txn.credit || 0)} date={tdsAsk.txn.date} onChange={setTdsChoice} />
                <div className="flex justify-end gap-2 pt-1">
                  <Button type="button" variant="outline" className="rounded-none" onClick={() => setTdsAsk(null)}>Cancel</Button>
                  <Button type="button" className="rounded-none text-white bg-emerald-700 hover:bg-emerald-800"
                    onClick={() => confirmMatch(tdsAsk.txn, tdsAsk.inv, tdsAsk.score, tdsChoice.apply ? tdsChoice : { apply: false })}>
                    ✓ {tdsChoice.apply ? 'Confirm match + TDS' : 'Confirm match'}
                  </Button>
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={!!matchDialog} onOpenChange={(o) => { if (!o) setMatchDialog(null); }}>
        <DialogContent className="sm:max-w-3xl max-h-[94dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{matchDialog?.mode === 'edit' ? 'Edit Match' : 'Match Transaction'}</DialogTitle>
          </DialogHeader>
          {matchDialog && (
            <div className="space-y-3">
              <div className="rounded-xl border p-3 bg-slate-50 text-sm">
                <div className="flex justify-between">
                  <div>
                    <p className="font-bold text-slate-800">{matchDialog.txn.description || 'Transaction'}</p>
                    <p className="text-xs text-slate-500">{fmtDate(matchDialog.txn.date)} · {matchDialog.txn.reference || '—'}</p>
                  </div>
                  <p className={`font-bold ${matchDialog.txn.debit ? 'text-rose-500' : 'text-emerald-600'}`}>
                    {matchDialog.txn.debit ? `- ${fmtC(matchDialog.txn.debit)}` : `+ ${fmtC(matchDialog.txn.credit)}`}
                  </p>
                </div>
              </div>
              {/* Tabs: Invoice vs Expense Head */}
              <div className="flex items-center gap-1 border-b">
                <button onClick={() => setDialogTab('invoice')}
                  className={`text-xs font-bold px-3 py-2 -mb-px border-b-2 ${dialogTab === 'invoice' ? 'border-blue-600 text-blue-700' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>
                  Invoice
                </button>
                <button onClick={() => setDialogTab('expense')}
                  className={`text-xs font-bold px-3 py-2 -mb-px border-b-2 ${dialogTab === 'expense' ? 'border-blue-600 text-blue-700' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>
                  Expense / Ledger Head
                </button>
                <div className="ml-auto flex flex-wrap gap-2">
                  <button type="button" data-testid="create-doc-dialog" onClick={() => setCreateFor(matchDialog.txn)}
                    className="text-[11px] font-bold px-2.5 py-1 border border-[#0d3b66] text-[#0d3b66] hover:bg-blue-50 inline-flex items-center gap-1">
                    + {Number(matchDialog.txn.credit || 0) > 0 ? 'Create invoice' : 'Create bill'}
                  </button>
                  <button onClick={() => { parkToSuspense(matchDialog.txn); }}
                    className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-amber-200 text-amber-700 hover:bg-amber-50 inline-flex items-center gap-1">
                    <BookOpen className="h-3 w-3" /> Park to Suspense
                  </button>
                </div>
              </div>

              {dialogTab === 'invoice' && Number(matchDialog.txn.credit || 0) > 0 && (
                <div className="flex items-center gap-2" data-testid="match-link-tabs">
                  {[['match', 'Match', 'Post this deposit to the books'], ['link', 'Link', 'Tie it to receipts already recorded on the invoices']].map(([k, label, tip]) => (
                    <button key={k} type="button" title={tip} onClick={() => setDlgMode(k)} data-testid={`mode-${k}`}
                      className={`px-4 py-1.5 text-xs font-bold border ${dlgMode === k ? 'bg-[#0d3b66] border-[#0d3b66] text-white' : 'border-slate-300 text-slate-600 hover:bg-slate-50'}`}>{label}</button>
                  ))}
                  {dlgMode === 'link' && <span className="text-[11px] text-slate-500">Tick the invoices this deposit paid; their recorded receipts are added up.</span>}
                </div>
              )}

              <div className="relative">
                <Search className="h-4 w-4 absolute left-3 top-3 text-slate-400" />
                <Input
                  placeholder={dialogTab === 'invoice'
                    ? 'Search by invoice #, party, GSTIN, amount, date…'
                    : 'Search ledger heads by code or name (e.g. 5250 Software, Rent)…'}
                  className="pl-9"
                  value={invoiceSearch}
                  onChange={e => setInvoiceSearch(e.target.value)} />
              </div>

              {dialogTab === 'invoice' ? (
                <div className="space-y-3">
                  {showNewPurchaseForm ? (
                    <div className="border rounded-2xl p-4 bg-blue-50/25 dark:bg-slate-900/40 space-y-3 border-blue-200 dark:border-slate-700">
                      <div className="flex items-center justify-between border-b pb-2 mb-2 dark:border-slate-700">
                        <h3 className="text-xs font-bold text-slate-800 dark:text-slate-200">Create & Match Purchase Bill</h3>
                        <Button size="xs" variant="ghost" onClick={() => setShowNewPurchaseForm(false)}>Cancel</Button>
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Supplier Name</Label>
                          <Input placeholder="e.g. AWS SERVICES" value={newPurchaseForm.supplier_name} onChange={e => setNewPurchaseForm(f => ({ ...f, supplier_name: e.target.value.toUpperCase() }))} />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Bill/Invoice Number</Label>
                          <Input placeholder="e.g. BILL-102" value={newPurchaseForm.invoice_no} onChange={e => setNewPurchaseForm(f => ({ ...f, invoice_no: e.target.value }))} />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Bill Date</Label>
                          <Input type="date" value={newPurchaseForm.invoice_date} onChange={e => setNewPurchaseForm(f => ({ ...f, invoice_date: e.target.value }))} />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">GST Rate (%)</Label>
                          <Select value={newPurchaseForm.gst_rate} onValueChange={v => setNewPurchaseForm(f => ({ ...f, gst_rate: v }))}>
                            <SelectTrigger className="text-sm"><SelectValue /></SelectTrigger>
                            <SelectContent>
                              <SelectItem value="18">18% GST (Standard)</SelectItem>
                              <SelectItem value="12">12% GST</SelectItem>
                              <SelectItem value="5">5% GST</SelectItem>
                              <SelectItem value="28">28% GST</SelectItem>
                              <SelectItem value="0">0% GST (Exempt)</SelectItem>
                            </SelectContent>
                          </Select>
                        </div>
                        <div className="space-y-1 col-span-2">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Total Amount (₹)</Label>
                          <Input type="number" placeholder="Total bill amount" value={newPurchaseForm.grand_total} onChange={e => setNewPurchaseForm(f => ({ ...f, grand_total: e.target.value }))} />
                        </div>
                      </div>
                      <div className="flex gap-2 justify-end pt-2">
                        <Button size="sm" variant="outline" className="rounded-xl" onClick={() => setShowNewPurchaseForm(false)}>Cancel</Button>
                        <Button size="sm" onClick={createAndMatchPurchaseInvoice} disabled={savingPurchase} className="bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl">
                          {savingPurchase ? 'Creating…' : 'Save & Match'}
                        </Button>
                      </div>
                    </div>
                  ) : showNewExpenseHeadForm ? (
                    <div className="border rounded-2xl p-4 bg-amber-50/25 dark:bg-slate-900/40 space-y-3 border-amber-200 dark:border-slate-700">
                      <div className="flex items-center justify-between border-b pb-2 mb-2 dark:border-slate-700">
                        <h3 className="text-xs font-bold text-amber-800 dark:text-amber-200">Create Expense Account & Match</h3>
                        <Button size="xs" variant="ghost" onClick={() => setShowNewExpenseHeadForm(false)}>Cancel</Button>
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Account Code</Label>
                          <Input placeholder="e.g. 5210" value={newExpenseHead.code} onChange={e => setNewExpenseHead(h => ({ ...h, code: e.target.value }))} />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-xs font-semibold text-slate-600 dark:text-slate-400">Expense Account Name</Label>
                          <Input placeholder="e.g. Travel Expenses" value={newExpenseHead.name} onChange={e => setNewExpenseHead(h => ({ ...h, name: e.target.value }))} />
                        </div>
                      </div>
                      <div className="flex gap-2 justify-end pt-2">
                        <Button size="sm" variant="outline" className="rounded-xl" onClick={() => setShowNewExpenseHeadForm(false)}>Cancel</Button>
                        <Button size="sm" onClick={createAndMatchDirectExpense} disabled={savingExpenseHead} className="bg-amber-600 hover:bg-amber-700 text-white rounded-xl">
                          {savingExpenseHead ? 'Creating…' : 'Create & Match Expense'}
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <>
                      {Number(matchDialog.txn.debit || 0) > 0 && (
                        <div className="flex flex-col sm:flex-row gap-2 mb-1">
                          <button onClick={() => { setShowNewPurchaseForm(true); setShowNewExpenseHeadForm(false); }} className="flex-1 py-2.5 px-3 rounded-xl border border-dashed border-blue-300 text-blue-700 dark:text-blue-400 bg-blue-50/40 dark:bg-slate-900/60 hover:bg-blue-50 font-bold text-xs inline-flex items-center justify-center gap-1">
                            <Plus className="h-3.5 w-3.5" /> Create & Match Bill
                          </button>
                          <button onClick={() => {
                            setShowNewExpenseHeadForm(true);
                            setShowNewPurchaseForm(false);
                            setNewExpenseHead({
                              code: getSuggestedExpenseCode(),
                              name: (matchDialog.txn.description || '').replace(/[\d\-\/]/g, ' ').replace(/\s+/g, ' ').trim()
                            });
                          }} className="flex-1 py-2.5 px-3 rounded-xl border border-dashed border-amber-300 text-amber-700 dark:text-amber-400 bg-amber-50/40 dark:bg-slate-900/60 hover:bg-amber-50 font-bold text-xs inline-flex items-center justify-center gap-1">
                            <Plus className="h-3.5 w-3.5" /> Book directly to new Expense Account
                          </button>
                        </div>
                      )}
                    </>
                  )}

                  <div className="max-h-[min(360px,34dvh)] overflow-y-auto divide-y border rounded-xl">
                    {invoiceLoading ? (
                      <div className="p-6 text-center"><MiniLoader height={22} /></div>
                    ) : filteredInvoices.length === 0 ? (
                      <div className="p-6 text-center space-y-4">
                        <p className="text-sm text-slate-400">No invoices found for this company.</p>
                        <div className="bg-amber-50/50 dark:bg-slate-900/60 border border-amber-200 dark:border-slate-800 rounded-xl p-4 text-left">
                          <p className="text-xs text-amber-800 dark:text-amber-400 font-semibold mb-3">
                            💡 Since this is an expense with no purchase record (bill), you can book it directly to an Expense Head/Account.
                          </p>
                          <div className="flex flex-col sm:flex-row gap-2">
                            <Button size="sm" variant="outline" className="flex-1 border-amber-300 text-amber-900 dark:text-amber-400 text-xs font-bold bg-white dark:bg-slate-800 hover:bg-amber-50"
                              onClick={() => { setDialogTab('expense'); setShowNewHead(false); }}>
                              Switch to Ledgers
                            </Button>
                            <Button size="sm" className="flex-1 bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold"
                              onClick={() => { setDialogTab('expense'); setShowNewHead(true); }}>
                              + Create New Account
                            </Button>
                          </div>
                        </div>
                      </div>
                    ) : (
                      filteredInvoices
                        .map(inv => ({ inv, score: scoreInvoiceMatch(matchDialog.txn, inv) }))
                        .sort((a, b) => b.score - a.score)
                        .map(({ inv, score }) => (
                          <button key={inv.id} onClick={() => (dlgMode === 'link' && Number(matchDialog.txn.credit || 0) > 0 ? toggleLinkTick(inv) : confirmMatch(matchDialog.txn, inv, score))}
                            className={`w-full text-left p-3 hover:bg-blue-50 flex items-center justify-between gap-3 dark:hover:bg-slate-700/60 ${linkTicks[inv.id] ? 'bg-blue-50' : ''}`}>
                            {dlgMode === 'link' && Number(matchDialog.txn.credit || 0) > 0 && (
                              <span data-testid="link-tick" className={`h-4 w-4 flex-shrink-0 border-2 flex items-center justify-center ${linkTicks[inv.id] ? 'bg-[#0d3b66] border-[#0d3b66]' : 'border-slate-500'}`}>
                                {linkTicks[inv.id] && <span className="text-white text-[11px] font-black leading-none">✓</span>}
                              </span>
                            )}
                            <div className="min-w-0 flex-1">
                              <p className="text-sm font-bold text-slate-800 dark:text-slate-100 truncate">
                                {invNumber(inv) || '—'} · {invParty(inv) || '—'}
                              </p>
                              <p className="text-xs text-slate-500">{fmtDate(invDate(inv))} · {inv.gstin || inv.customer_gstin || inv.supplier_gstin || ''}</p>
                            </div>
                            <div className="text-right flex-shrink-0">
                              <p className="text-sm font-bold text-slate-700 dark:text-slate-300">{fmtC(invAmount(inv))}</p>
                              <p className={`text-[10px] font-bold ${score >= 70 ? 'text-emerald-600' : score >= 40 ? 'text-amber-600' : 'text-slate-400'}`}>{score}% match</p>
                            </div>
                          </button>
                        ))
                    )}
                  </div>
                </div>
              ) : (
                <div className="border rounded-xl">
                  <div className="flex items-center justify-between px-3 py-2 border-b bg-slate-50">
                    <p className="text-[11px] text-slate-500">
                      Pick the ledger head to book this bank line against. Posts Dr {'<head>'} / Cr Bank automatically.
                    </p>
                    <button onClick={() => setShowNewHead(true)}
                      className="text-[11px] font-bold px-2.5 py-1 rounded-md border border-blue-200 text-blue-700 hover:bg-blue-50 inline-flex items-center gap-1">
                      <Plus className="h-3 w-3" /> New Head
                    </button>
                  </div>
                  {showNewHead && (
                    <div className="p-3 border-b bg-blue-50/40 space-y-2">
                      <div className="grid grid-cols-2 gap-2">
                        <Input placeholder="Code (e.g. 5310)" value={newHead.code} onChange={e => setNewHead(h => ({ ...h, code: e.target.value }))} />
                        <Input placeholder="Name (e.g. Internet & Telephone)" value={newHead.name} onChange={e => setNewHead(h => ({ ...h, name: e.target.value }))} />
                        <Select value={newHead.type} onValueChange={v => setNewHead(h => ({ ...h, type: v }))}>
                          <SelectTrigger className="text-sm"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            <SelectItem value="expense">Expense</SelectItem>
                            <SelectItem value="income">Income</SelectItem>
                            <SelectItem value="asset">Asset</SelectItem>
                            <SelectItem value="liability">Liability</SelectItem>
                            <SelectItem value="equity">Equity</SelectItem>
                          </SelectContent>
                        </Select>
                        <Input placeholder="Sub-type (operating_expense)" value={newHead.sub_type} onChange={e => setNewHead(h => ({ ...h, sub_type: e.target.value }))} />
                      </div>
                      <div className="flex gap-2 justify-end">
                        <Button size="sm" variant="outline" onClick={() => setShowNewHead(false)}>Cancel</Button>
                        <Button size="sm" onClick={createHead} disabled={savingHead}>{savingHead ? '…' : 'Create & Match'}</Button>
                      </div>
                    </div>
                  )}
                  <div className="max-h-[360px] overflow-y-auto divide-y">
                    {ledgerLoading ? (
                      <div className="p-6 text-center"><MiniLoader height={22} /></div>
                    ) : filteredLedgers.length === 0 ? (
                      <p className="p-6 text-center text-sm text-slate-400">No ledger heads found. Create one above.</p>
                    ) : (
                      filteredLedgers.map(acct => (
                        <button key={acct.id} onClick={() => confirmLedgerMatch(matchDialog.txn, acct)}
                          className="w-full text-left p-3 hover:bg-emerald-50 flex items-center justify-between gap-3">
                          <div className="min-w-0">
                            <p className="text-sm font-bold text-slate-800 truncate">{acct.code} · {acct.name}</p>
                            <p className="text-xs text-slate-500 capitalize">{acct.type} · {acct.sub_type?.replace(/_/g, ' ')}</p>
                          </div>
                          {acct.code === '9998' && (
                            <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">Suspense</span>
                          )}
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}

              {dlgMode === 'link' && dialogTab === 'invoice' && Number(matchDialog.txn.credit || 0) > 0 && (
                <div className="border border-slate-300" data-testid="link-footer">
                  {linkTicked.length === 0 ? <p className="px-3 py-2 text-xs text-slate-500">No invoice ticked yet.</p> : linkTicked.map((t) => (
                    <div key={t.inv.id} className="flex justify-between gap-3 px-3 py-1.5 text-xs border-b border-slate-200">
                      <span className="truncate">{invNumber(t.inv)} · {t.receipts.length ? `${t.receipts.length} receipt${t.receipts.length > 1 ? 's' : ''}` : <b className="text-amber-700">no receipt recorded</b>}</span>
                      <b>{fmtC(t.receipts.reduce((x, r) => x + Number(r.amount || 0), 0))}</b>
                    </div>
                  ))}
                  <div className="flex justify-between px-3 py-1.5 text-xs"><span>Bank line</span><b>{fmtC(linkBank)}</b></div>
                  <div className={`flex justify-between px-3 py-1.5 text-xs font-bold ${linkFits ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>
                    <span>{linkFits ? '✓ Fully accounted for · nothing posted twice' : linkLeft > 0 ? 'Still to account for' : 'Receipts are more than the bank line by'}</span>
                    {!linkFits && <span>{fmtC(Math.abs(linkLeft))}</span>}
                  </div>
                  <button type="button" disabled={!linkFits || linkBusy} onClick={runLinkTicked} data-testid="link-ticked"
                    className="w-full px-3 py-2.5 text-sm font-bold text-white bg-[#1769ff] hover:bg-[#0f57e0] disabled:opacity-40 disabled:cursor-not-allowed">
                    {linkBusy ? 'Linking…' : `✓ Link ${linkReceiptIds.length || ''} receipt${linkReceiptIds.length === 1 ? '' : 's'}`}
                  </button>
                </div>
              )}
              {!(dlgMode === 'link' && dialogTab === 'invoice' && Number(matchDialog.txn.credit || 0) > 0) && <p className="text-[11px] text-slate-400">
                {dialogTab === 'invoice'
                  ? `Confirming will ${matchDialog.mode === 'edit' ? 'reverse the previous reconciliation and create a new one' : 'create a new reconciliation'} — invoice status, ledger and dashboard update automatically.`
                  : 'Posting will create a journal entry (Dr chosen head / Cr Bank for debits, reverse for credits). Use Suspense when you\'re not sure yet — reclassify later.'}
              </p>}
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Audit trail dialog */}
      <Dialog open={!!auditDialog} onOpenChange={(o) => { if (!o) setAuditDialog(null); }}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader><DialogTitle>Audit trail</DialogTitle></DialogHeader>
          {auditDialog && (
            <div className="space-y-2 max-h-[420px] overflow-y-auto text-sm">
              {(auditDialog.entries || []).length === 0 && <p className="text-slate-400">No audit entries yet.</p>}
              {(auditDialog.entries || []).map((e, i) => {
                const action = e.action || e.match_type || 'event';
                const who = e.performed_by_name || e.matched_by_user || '—';
                const when = e.matched_on || e.edited_on || e.unmatched_on || e.timestamp;
                const badge = action === 'matched' ? { label: 'Matched', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
                  : action === 'edited' ? { label: 'Edited', cls: 'bg-blue-50 text-blue-700 border-blue-200' }
                  : action === 'unmatched' ? { label: 'Unmatched', cls: 'bg-rose-50 text-rose-700 border-rose-200' }
                  : { label: action, cls: 'bg-slate-100 text-slate-600 border-slate-200' };
                const fmtMatch = (m) => m ? `${m.type || '—'} · ${m.label || m.id || '—'}` : '—';
                return (
                  <div key={i} className="border rounded-lg p-3 bg-slate-50 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${badge.cls}`}>{badge.label}</span>
                      <span className="text-[11px] text-slate-400">{when ? fmtDate(when) : ''}</span>
                    </div>
                    <p className="text-xs text-slate-600">By <span className="font-semibold text-slate-800">{who}</span></p>
                    {e.previous_match && <p className="text-xs text-slate-600">Previous match: <span className="font-medium">{fmtMatch(e.previous_match)}</span></p>}
                    {e.new_match && <p className="text-xs text-slate-600">New match: <span className="font-medium">{fmtMatch(e.new_match)}</span></p>}
                    {(e.confidence !== undefined && e.confidence !== null) && <p className="text-xs text-slate-600">Confidence: {Math.round(e.confidence)}%</p>}
                    {e.reason && <p className="text-xs text-slate-600">Reason: <span className="italic">{e.reason}</span></p>}
                  </div>
                );
              })}
            </div>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={showNewAccount} onOpenChange={(open) => {
        setShowNewAccount(open);
        if (!open) {
          setEditingAccountId(null);
          setForm({ bank_name: '', account_holder: '', account_number: '', ifsc: '', branch: '', account_type: 'current', opening_balance: 0, upi_id: '', company_id: '' });
        }
      }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader><DialogTitle>{editingAccountId ? 'Edit bank account' : 'Add bank account'}</DialogTitle></DialogHeader>
          <div className="space-y-3 mt-2">
            <Input placeholder="Bank name (e.g. HDFC Bank)" value={form.bank_name} onChange={e => setForm(f => ({ ...f, bank_name: e.target.value }))} />
            <Input placeholder="Account holder name" value={form.account_holder} onChange={e => setForm(f => ({ ...f, account_holder: e.target.value }))} />
            <Input placeholder="Account number" value={form.account_number} onChange={e => setForm(f => ({ ...f, account_number: e.target.value }))} />
            <Input placeholder="IFSC code" value={form.ifsc} onChange={e => setForm(f => ({ ...f, ifsc: e.target.value.toUpperCase() }))} />
            <Input placeholder="Branch (optional)" value={form.branch} onChange={e => setForm(f => ({ ...f, branch: e.target.value }))} />
            <Input placeholder="UPI ID (optional)" value={form.upi_id} onChange={e => setForm(f => ({ ...f, upi_id: e.target.value }))} />
            <Input type="number" placeholder="Opening balance" value={form.opening_balance} onChange={e => setForm(f => ({ ...f, opening_balance: e.target.value }))} />
            <div className="space-y-1">
              <Label className="text-xs font-semibold text-slate-600">Link to Company (optional)</Label>
              <Select value={form.company_id || '__none__'} onValueChange={handleCompanyChange} disabled={companyDetailsLoading}>
                <SelectTrigger className="rounded-xl text-sm" disabled={companyDetailsLoading}>
                  <SelectValue placeholder="Select company…" />
                  {companyDetailsLoading && <RefreshCw className="ml-2 h-3.5 w-3.5 shrink-0 animate-spin text-slate-500" aria-hidden="true" />}
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__none__">— Not linked —</SelectItem>
                  {companies.map(c => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
                </SelectContent>
              </Select>
              {companyDetailsLoading ? (
                <p className="flex items-center gap-1.5 text-[10px] font-medium text-blue-600" role="status">
                  <RefreshCw className="h-3 w-3 animate-spin" aria-hidden="true" />
                  Fetching company bank details…
                </p>
              ) : (
                <p className="text-[10px] text-slate-400">Selecting a company pre-fills its saved bank details from Master Data. Verify or edit them before saving.</p>
              )}
            </div>
            <Button onClick={createAccount} disabled={savingAccount || companyDetailsLoading} className="w-full rounded-xl">
              {savingAccount ? <MiniLoader height={18} /> : 'Save bank account'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <ExistingRecordsPanel
        open={showExistingRecords}
        onOpenChange={setShowExistingRecords}
        companyId={selected?.company_id || ''}
        isDark={isDark}
        title="Existing sale & purchase records"
        description="Everything already booked for this company, before you read in a new statement. A statement line that matches one of these will link to it automatically — nothing gets entered twice."
      />
    </div>
  );
}

function BankAccounts() {
  return (
    <RequestAccessGate module="bank" moduleLabel="Bank Accounts" permissionFlag="can_view_bank">
      <BankAccountsInner />
    </RequestAccessGate>
  );
}

export default BankAccounts;
