// DocumentChecklist.jsx — LeadSense > Document Checklist.
//
// The documents a client has to share for each service (company formation, GST, trademark, ...), ready to view, edit,
// copy, print and send on WhatsApp. Every checklist is drawn in the company's own invoice / quotation design (logo,
// colours, header, signature), and the company can be changed or added exactly as on Quotations and Sales.
//
// The standard checklists live in lib/documentChecklists.js and are never changed. A firm's edits, and the checklists it
// adds, are saved on the server as that firm's own copy (backend/document_checklists.py); "Restore original" removes it.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
  Building2, Check, ClipboardCheck, Copy, FileText, Loader2, MessageCircle, Palette, Pencil, Plus, Printer,
  RotateCcw, Search, Trash2, TriangleAlert,
} from 'lucide-react';
import api from '@/lib/api';
import { cn } from '@/lib/utils';
import { useAuth } from '@/contexts/AuthContext';
import { useDark } from '@/hooks/useDark';
import { fetchCompanies } from '@/lib/companies';
import { CompanyListModal } from '@/components/CompanyProfiles';
import DesignPicker from '@/components/quotations/DesignPicker';
import ChecklistBuilder from '@/components/documentChecklist/ChecklistBuilder';
import ShareDialog from '@/components/documentChecklist/ShareDialog';
import { INVOICE_TEMPLATES } from '@/pages/InvoiceTemplates';
import { getInvSettings } from '@/pages/InvoiceSettings';
import { templateName, themeName } from '@/lib/documentDesign';
import {
  blankChecklist, categoriesOf, checklistLines, checklistProblem, countDocuments, mergeChecklists, newChecklistId,
  toSavePayload, withKeys,
} from '@/lib/documentChecklists';
import {
  CHECKLIST_TEMPLATE_IDS, checklistPrintTitle, generateChecklistHTML, resolveChecklistDesign,
} from '@/lib/documentChecklistDoc';
import { printHtml } from '@/lib/htmlToPdf';
import { getChecklistSettings, rememberCompany, rememberedCompany, saveChecklistSettings } from '@/lib/checklistSettings';

const PAGE_TEMPLATES = INVOICE_TEMPLATES.filter((t) => CHECKLIST_TEMPLATE_IDS.includes(t.id));
const errorText = (e) => {
  const d = e && e.response && e.response.data && e.response.data.detail;
  return (typeof d === 'string' && d) || (e && e.message) || 'Something went wrong.';
};

/** A button that needs a second press ("Sure?") before it does something that cannot be undone. */
function ConfirmButton({ children, confirmText, onConfirm, className, disabled, testId }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return undefined;
    const t = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(t);
  }, [armed]);
  return (
    <button type="button" disabled={disabled} data-testid={testId}
      className={cn(className, armed && '!border-red-500 !bg-red-600 !text-white')}
      onClick={() => { if (armed) { setArmed(false); onConfirm(); } else setArmed(true); }}>
      {armed ? confirmText : children}
    </button>
  );
}

/** The A4 page, shrunk to fit its box. */
function PaperPreview({ html }) {
  const wrap = useRef(null);
  const frame = useRef(null);
  const [scale, setScale] = useState(1);
  const [height, setHeight] = useState(1123);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const fit = () => setScale(Math.max(0.3, Math.min(1, (el.clientWidth - 2) / 794)));
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const measure = useCallback(() => {
    const d = frame.current && frame.current.contentDocument;
    if (d && d.body) setHeight(Math.max(d.documentElement.scrollHeight, d.body.scrollHeight, 400));
  }, []);

  return (
    <div ref={wrap} className="w-full overflow-hidden" data-testid="chk-preview">
      <div style={{ width: 794 * scale, height: height * scale, margin: '0 auto', overflow: 'hidden', boxShadow: '0 1px 8px rgba(15,23,42,.18)' }}>
        <iframe ref={frame} title="Checklist preview" srcDoc={html} sandbox="allow-same-origin"
          onLoad={() => { measure(); setTimeout(measure, 400); }}
          style={{ width: 794, maxWidth: 'none', height, border: 0, background: '#fff', display: 'block', transform: `scale(${scale})`, transformOrigin: 'top left' }} />
      </div>
    </div>
  );
}

function CompanyBadge({ company }) {
  const name = (company && company.name) || '';
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
  const logo = company && (company.logo_base64 || company.logo_url || company.logo);
  return (
    <span className="flex h-8 w-14 flex-none items-center justify-center overflow-hidden border border-slate-200 bg-white">
      {logo ? <img src={logo} alt="" className="max-h-7 max-w-[52px] object-contain" />
        : <span className="text-[11px] font-black text-slate-500">{initials}</span>}
    </span>
  );
}

export default function DocumentChecklist() {
  const isDark = useDark();
  const { user } = useAuth();
  // What this person may do here comes from the "Document Checklist" row of the Permission Matrix (an admin may do
  // everything; a person with no custom row may too). The server checks the same actions, so these only hide buttons.
  const rowActions = user && user.permissions && user.permissions.governance_matrix && user.permissions.governance_matrix['proposals.can_view_document_checklist'];
  const may = (action) => String((user && user.role) || '').toLowerCase() === 'admin' || !Array.isArray(rowActions) || rowActions.includes(action);
  const canEdit = may('edit'); const canDelete = may('delete'); const canPrint = may('print'); const canShare = may('share');

  const [companies, setCompanies] = useState([]);
  const [companyId, setCompanyId] = useState('');
  const [companiesOpen, setCompaniesOpen] = useState(false);
  const [saved, setSaved] = useState([]);
  const [status, setStatus] = useState('loading');      // loading | ready | error
  const [loadError, setLoadError] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('All');
  const [draft, setDraft] = useState(null);             // { mode: 'edit' | 'new', value }
  const [saving, setSaving] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [designOpen, setDesignOpen] = useState(false);
  const [own, setOwn] = useState({ follow_sales: true });
  const [busy, setBusy] = useState('');
  const [showProblem, setShowProblem] = useState(false);

  const loadChecklists = useCallback(async () => {
    try {
      const res = await api.get('/document-checklists');
      setSaved((res.data && res.data.checklists) || []);
      setStatus('ready');
      setLoadError('');
    } catch (e) {
      setStatus('error');
      setLoadError(errorText(e));
    }
  }, []);

  const loadCompanies = useCallback(async () => {
    try {
      const list = await fetchCompanies();
      const rows = Array.isArray(list) ? list : [];
      setCompanies(rows);
      setCompanyId((cur) => {
        if (cur && rows.some((c) => c.id === cur)) return cur;
        const remembered = rememberedCompany();
        return (rows.find((c) => c.id === remembered) || rows[0] || {}).id || '';
      });
    } catch {
      setCompanies([]);
    }
  }, []);

  useEffect(() => { loadChecklists(); loadCompanies(); }, [loadChecklists, loadCompanies]);
  useEffect(() => { if (companyId) { rememberCompany(companyId); setOwn(getChecklistSettings(companyId)); } }, [companyId]);

  const all = useMemo(() => mergeChecklists(saved), [saved]);
  const categories = useMemo(() => categoriesOf(all), [all]);
  useEffect(() => { if (!selectedId && all.length) setSelectedId(all[0].id); }, [all, selectedId]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all.filter((c) => {
      if (category !== 'All' && c.category !== category) return false;
      if (!q) return true;
      const hay = [c.name, c.short, c.category, ...(c.sections || []).flatMap((s) => [s.title, ...(s.items || []).map((i) => i.text)])].join(' ').toLowerCase();
      return hay.includes(q);
    });
  }, [all, query, category]);

  const selected = all.find((c) => c.id === selectedId) || null;
  const company = companies.find((c) => c.id === companyId) || null;
  const sales = useMemo(() => (companyId ? getInvSettings(companyId) : {}), [companyId]);
  const design = useMemo(() => resolveChecklistDesign({ sales, own, company }), [sales, own, company]);
  const designLabel = `${templateName(design.template)} · ${themeName(design.theme)}`;
  const firmName = (company && company.name) || '';

  const docHtml = useCallback((cl, client) => generateChecklistHTML(cl, { company: company || { name: 'Your company' }, design, sales, client }), [company, design, sales]);
  const previewHtml = useMemo(() => (selected && !draft ? docHtml(selected, {}) : ''), [selected, draft, docHtml]);

  const problem = draft ? checklistProblem(draft.value) : '';

  // ── design ─────────────────────────────────────────────────────────────────
  const pickDesign = (patch) => {
    const next = { follow_sales: false, template: design.template, theme: design.theme, custom_color: design.customColor, ...patch };
    if (patch.customColor) { next.custom_color = patch.customColor; delete next.customColor; }
    setOwn(next);
    saveChecklistSettings(companyId, next);
  };
  const useSalesDesign = () => {
    const next = { follow_sales: true };
    setOwn(next);
    saveChecklistSettings(companyId, next);
  };

  // ── edit / save / restore ──────────────────────────────────────────────────
  const startEdit = () => { if (selected) { setShowProblem(false); setDraft({ mode: 'edit', value: withKeys(selected) }); } };
  const startNew = () => { setShowProblem(false); setDraft({ mode: 'new', value: withKeys(blankChecklist()) }); };

  const save = async () => {
    if (!draft) return;
    const why = checklistProblem(draft.value);
    if (why) { setShowProblem(true); toast.error(why); return; }
    const isNew = draft.mode === 'new';
    const id = isNew ? newChecklistId(draft.value.name) : selected.id;
    const payload = toSavePayload(draft.value);
    if (isNew) payload.custom = true; else payload.custom = !!selected.custom;
    if (!payload.short) payload.short = payload.name;
    setSaving(true);
    try {
      await api.put(`/document-checklists/${id}`, payload);
      await loadChecklists();
      setSelectedId(id);
      setDraft(null);
      toast.success(isNew ? 'Checklist added.' : 'Checklist saved as your firm\u2019s version.');
    } catch (e) {
      toast.error(`Not saved: ${errorText(e)}`);
    } finally {
      setSaving(false);
    }
  };

  const restore = async () => {
    if (!selected) return;
    setSaving(true);
    try {
      await api.delete(`/document-checklists/${selected.id}`);
      await loadChecklists();
      setDraft(null);
      if (selected.custom) setSelectedId('');
      toast.success(selected.custom ? 'Checklist deleted.' : 'The original checklist is back.');
    } catch (e) {
      toast.error(`Could not do that: ${errorText(e)}`);
    } finally {
      setSaving(false);
    }
  };

  // ── copy / print ───────────────────────────────────────────────────────────
  const copyText = async () => {
    if (!selected) return;
    const text = [selected.name, '', ...checklistLines(selected)].join('\n');
    try {
      await navigator.clipboard.writeText(text);
      toast.success('Document list copied.');
    } catch {
      toast.error('Could not copy. Select the text in the checklist and copy it.');
    }
  };

  const print = async () => {
    if (!selected) return;
    setBusy('print');
    try {
      await printHtml(docHtml(selected, {}), { title: checklistPrintTitle(selected) });
    } catch (e) {
      toast.error(`Could not open the print window: ${errorText(e)}`);
    } finally {
      setBusy('');
    }
  };

  const surface = isDark ? 'border-slate-700 bg-slate-800 text-slate-100' : 'border-slate-200 bg-white text-slate-800';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const btn = cn('inline-flex h-9 items-center gap-1.5 border px-3 text-[13px] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50',
    isDark ? 'border-slate-600 bg-slate-700 text-slate-100 hover:bg-slate-600' : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50');

  return (
    <div className={cn('min-h-full space-y-4', isDark ? 'bg-slate-900' : 'bg-slate-50')} data-testid="document-checklist-page">
      {/* ── PAGE HEADER ──────────────────────────────────────────────────── */}
      <div className="relative overflow-hidden rounded-2xl border border-slate-200/80 shadow-sm"
        style={{ background: 'linear-gradient(135deg, #0D3B66 0%, #1F6FB2 60%, #1a8fcc 100%)' }}>
        <div className="absolute inset-0 opacity-10" style={{ backgroundImage: 'radial-gradient(circle at 80% 20%, white 0%, transparent 60%)' }} />
        <div className="relative flex flex-col items-start justify-between gap-4 px-4 pb-4 pt-4 sm:flex-row sm:items-center sm:px-6 sm:pt-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl border border-white/20 bg-white/15 backdrop-blur-sm">
              <ClipboardCheck className="h-5 w-5 text-white" />
            </div>
            <div>
              <h1 className="text-2xl font-bold leading-tight tracking-tight text-white">Document Checklist</h1>
              <p className="mt-0.5 text-sm text-blue-200">Documents to collect for every service · Your logo &amp; design · Share on WhatsApp</p>
            </div>
          </div>
        </div>
      </div>

      {/* ── COMPANY, DESIGN, NEW ─────────────────────────────────────────── */}
      <div className={cn('flex flex-wrap items-center gap-2 border p-2', surface)}>
        <div className="flex min-w-[260px] items-center gap-2" data-testid="chk-company">
          <CompanyBadge company={company} />
          <select aria-label="Company" value={companyId} onChange={(e) => setCompanyId(e.target.value)} disabled={!companies.length}
            className={cn('h-9 min-w-[200px] border px-2 text-sm font-bold', isDark ? 'border-slate-600 bg-slate-700' : 'border-slate-300 bg-white')} data-testid="chk-company-select">
            {!companies.length && <option value="">No company yet</option>}
            {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <button type="button" className={btn} onClick={() => setCompaniesOpen(true)} data-testid="chk-companies">
          <Building2 className="h-4 w-4" />Companies
          {companies.length > 0 && <span className="bg-slate-200 px-1.5 text-[11px] font-bold text-slate-700">{companies.length}</span>}
        </button>
        <button type="button" className={btn} onClick={() => setDesignOpen((v) => !v)} aria-expanded={designOpen} data-testid="chk-design-button">
          <Palette className="h-4 w-4" />
          Design: {design.source === 'sales' ? 'Same as Sales' : 'Chosen here'} · {designLabel}
        </button>
        {canEdit && (
          <button type="button" onClick={startNew} disabled={!!draft}
            className="ml-auto inline-flex h-10 items-center gap-2 bg-[#0D3B66] px-5 text-sm font-bold text-white hover:bg-[#0a2f52] disabled:opacity-50" data-testid="chk-new">
            <Plus className="h-4 w-4" />New Checklist
          </button>
        )}
      </div>

      {designOpen && (
        <DesignPicker
          defaultOpen
          design={design}
          locked={design.source !== 'sales'}
          lockedLabel="Chosen for checklists"
          companyName={firmName}
          hasLogo={!!(company && (company.logo_base64 || company.logo_url || company.logo))}
          templates={PAGE_TEMPLATES}
          note={design.substituted ? `Your Sales design (${templateName(design.asked)}) draws its own invoice table and cannot show a checklist, so Classic is used here with the same colours.` : ''}
          onPick={pickDesign}
          onUseSales={useSalesDesign}
          salesLabel={`${templateName(resolveChecklistDesign({ sales, own: { follow_sales: true }, company }).template)} · ${themeName(resolveChecklistDesign({ sales, own: { follow_sales: true }, company }).theme)}`}
        />
      )}

      {!companies.length && status === 'ready' && (
        <div className="flex items-start gap-2 border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" data-testid="chk-no-company">
          <TriangleAlert className="mt-0.5 h-4 w-4 flex-none" />
          <span>No company has been added yet. Add one with the <strong>Companies</strong> button so your logo, address and signature appear on the checklist.</span>
        </div>
      )}

      {status === 'error' && (
        <div className="flex items-center gap-3 border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert" data-testid="chk-load-error">
          <TriangleAlert className="h-4 w-4 flex-none" />
          <span>The checklists could not be loaded: {loadError}</span>
          <button type="button" className="ml-auto font-bold underline" onClick={() => { setStatus('loading'); loadChecklists(); }}>Try again</button>
        </div>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
        {/* ── LIST ────────────────────────────────────────────────────── */}
        <div className={cn('border', surface)} data-testid="chk-list">
          <div className="space-y-2.5 border-b border-slate-200 p-3">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search a service or a document…" aria-label="Search checklists"
                className={cn('h-9 w-full border pl-8 pr-2 text-sm', isDark ? 'border-slate-600 bg-slate-700' : 'border-slate-300 bg-white')} data-testid="chk-search" />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {['All', ...categories].map((c) => {
                const n = c === 'All' ? all.length : all.filter((x) => x.category === c).length;
                if (c !== 'All' && n === 0) return null;
                return (
                  <button key={c} type="button" onClick={() => setCategory(c)} aria-pressed={category === c} data-testid={`chk-cat-${c}`}
                    className={cn('border px-2.5 py-1 text-xs font-semibold', category === c ? 'border-[#0D3B66] bg-[#0D3B66] text-white'
                      : isDark ? 'border-slate-600 bg-slate-700 text-slate-200' : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50')}>
                    {c} <span className="opacity-70">{n}</span>
                  </button>
                );
              })}
            </div>
          </div>
          <div className="max-h-[calc(100vh-330px)] min-h-[240px] overflow-y-auto">
            {status === 'loading' && <p className={cn('flex items-center gap-2 p-4 text-sm', muted)}><Loader2 className="h-4 w-4 animate-spin" />Loading checklists…</p>}
            {status !== 'loading' && !shown.length && <p className={cn('p-4 text-sm', muted)} data-testid="chk-empty">No checklist matches. Clear the search, or add one with New Checklist.</p>}
            {shown.map((c) => (
              <button key={c.id} type="button" onClick={() => { if (!draft) setSelectedId(c.id); }} disabled={!!draft && draft.mode !== 'new' && c.id !== selectedId}
                aria-current={c.id === selectedId} data-testid={`chk-row-${c.id}`}
                className={cn('flex w-full items-center gap-3 border-b border-l-4 px-3 py-3 text-left disabled:opacity-50',
                  isDark ? 'border-b-slate-700' : 'border-b-slate-100',
                  c.id === selectedId && !(draft && draft.mode === 'new')
                    ? (isDark ? 'border-l-[#1F6FB2] bg-slate-700 text-white' : 'border-l-[#1F6FB2] bg-blue-50/80 text-slate-900')
                    : (isDark ? 'border-l-transparent hover:bg-slate-700/60' : 'border-l-transparent hover:bg-slate-50/70'))}>
                <span className="flex h-9 w-9 flex-none items-center justify-center bg-slate-100 text-slate-500"><FileText className="h-4 w-4" /></span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5 text-sm font-bold"><span className="truncate">{c.short || c.name}</span>
                    {c.edited && <span className="flex-none bg-amber-100 px-1.5 text-[10px] font-bold text-amber-800">Edited</span>}
                    {c.custom && <span className="flex-none bg-violet-100 px-1.5 text-[10px] font-bold text-violet-800">Yours</span>}
                  </span>
                  <span className="block truncate text-xs text-slate-500">{c.category} · {countDocuments(c)} documents</span>
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* ── DETAIL ──────────────────────────────────────────────────── */}
        <div className={cn('border', surface)} data-testid="chk-detail">
          {draft ? (
            <div data-testid="chk-editor">
              <div className="flex flex-wrap items-center gap-2 border-b border-amber-200 bg-amber-50 p-3 text-slate-800">
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-base font-bold">{draft.mode === 'new' ? 'New checklist' : `Editing: ${selected.name}`}</h2>
                  <p className="text-xs text-amber-900/80">
                    {draft.mode === 'new' ? 'It is saved as your firm\u2019s own checklist.' : 'Changes are saved as your firm\u2019s own version of this checklist. The original can always be restored.'}
                  </p>
                </div>
                {draft.mode === 'edit' && selected.edited && canDelete && (
                  <ConfirmButton className={btn} confirmText="Sure? Restore" onConfirm={restore} disabled={saving} testId="chk-restore">
                    <RotateCcw className="h-4 w-4" />Restore original
                  </ConfirmButton>
                )}
                {draft.mode === 'edit' && selected.custom && canDelete && (
                  <ConfirmButton className={btn} confirmText="Sure? Delete" onConfirm={restore} disabled={saving} testId="chk-delete">
                    <Trash2 className="h-4 w-4" />Delete checklist
                  </ConfirmButton>
                )}
                <button type="button" className={btn} onClick={() => setDraft(null)} disabled={saving} data-testid="chk-cancel">Cancel</button>
                <button type="button" onClick={save} disabled={saving} data-testid="chk-save"
                  className="inline-flex h-9 items-center gap-1.5 bg-[#0D3B66] px-4 text-[13px] font-bold text-white hover:bg-[#0a2f52] disabled:opacity-50">
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}Save checklist
                </button>
              </div>
              {problem && showProblem && <p className="border-b border-red-100 bg-red-50 px-4 py-1.5 text-xs font-semibold text-red-700" data-testid="chk-problem">{problem}</p>}
              <div className="p-4"><ChecklistBuilder value={draft.value} onChange={(value) => setDraft({ ...draft, value })} categories={categories} /></div>
            </div>
          ) : selected ? (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 p-3">
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-lg font-bold" data-testid="chk-title">{selected.name}</h2>
                  <p className={cn('text-xs', muted)}>{countDocuments(selected)} documents · shown in {designLabel}{selected.edited ? ' · your edited version' : ''}</p>
                </div>
                {canEdit && <button type="button" className={btn} onClick={startEdit} data-testid="chk-edit"><Pencil className="h-4 w-4" />Edit</button>}
                <button type="button" className={btn} onClick={copyText} data-testid="chk-copy"><Copy className="h-4 w-4" />Copy text</button>
                {canPrint && (
                  <button type="button" className={btn} onClick={print} disabled={busy === 'print'} data-testid="chk-print">
                    {busy === 'print' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Printer className="h-4 w-4" />}Print / PDF
                  </button>
                )}
                {canShare && (
                  <button type="button" onClick={() => setShareOpen(true)} data-testid="chk-share"
                    className="inline-flex h-9 items-center gap-1.5 bg-[#25D366] px-3.5 text-[13px] font-bold text-white hover:bg-[#1fb857]">
                    <MessageCircle className="h-4 w-4" />Share on WhatsApp
                  </button>
                )}
              </div>
              <div className={cn('overflow-x-hidden p-4', isDark ? 'bg-slate-900/60' : 'bg-slate-100')}>
                <PaperPreview html={previewHtml} />
              </div>
            </>
          ) : (
            <p className={cn('p-8 text-center text-sm', muted)} data-testid="chk-none">
              {status === 'loading' ? 'Loading…' : 'Choose a checklist on the left, or add your own with New Checklist.'}
            </p>
          )}
        </div>
      </div>

      <ShareDialog
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        checklist={selected}
        firmName={firmName}
        designLabel={designLabel}
        buildHtml={(client) => docHtml(selected, client)}
      />
      <CompanyListModal open={companiesOpen} onClose={() => setCompaniesOpen(false)} onRefresh={loadCompanies} />
    </div>
  );
}
