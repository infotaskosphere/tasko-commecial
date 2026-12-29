// Admin → Business Partners: the referrers who bring clients and the auditors who audit them.
// One list per company feeds every "Referred By" and "Auditor" field (client form, bulk auditor, lead form,
// convert-to-client, invoicing quick-add client, Master Data client form) and ROC Sphere's statutory auditor.
// Renaming a partner here renames it on every client, lead and invoice that carries the name.
import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle, ArrowUpDown, BadgeCheck, Building2, Download, EyeOff, Eye, Handshake, Loader2, Mail, MapPin, Pencil,
  Phone, Plus, Search, Trash2, UserCheck, Users, X, GitMerge, Copy, CheckCircle2, ShieldAlert,
} from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { invalidatePartners } from '@/lib/businessPartners';
import { PageShell, PageBanner, EmptyState } from '@/components/ui/PageKit';
import { StatCard } from '@/components/SectionHub.jsx';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useAuth } from '@/contexts/AuthContext.jsx';
import useDark from '@/hooks/useDark'
import { hasAdminPageTick } from '@/lib/adminPageTick';

const ROLE_META = {
  referrer: { label: 'Referrer', color: '#7C3AED', bg: '#F5F3FF', darkBg: 'rgba(124,58,237,0.16)' },
  auditor: { label: 'Auditor', color: '#0F766E', bg: '#F0FDFA', darkBg: 'rgba(15,118,110,0.18)' },
};
const EMPTY = {
  name: '', roles: ['referrer'], firm_name: '', contact_person: '', phone: '', email: '', address: '', city: '', state: '',
  pincode: '', pan: '', membership_no: '', firm_reg_no: '', commission_type: '', commission_value: '', notes: '', active: true,
};
const DETAIL_KEYS = ['firm_name', 'contact_person', 'phone', 'email', 'address', 'city', 'pan', 'membership_no', 'firm_reg_no', 'commission_type'];
const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const SORTS = {
  name: 'Name A–Z', clients: 'Most clients and leads', clients_referred: 'Most clients referred', clients_audited: 'Most clients audited',
  leads_referred: 'Most leads referred', recent: 'Recently added',
};
// cards and chips that show the partners who have at least one record of that kind
const USAGE_KEYS = ['clients_referred', 'clients_audited', 'leads_referred'];

const errText = (err, fallback) => {
  const d = err?.response?.data?.detail;
  return typeof d === 'string' ? d : fallback;
};
const initials = (name) => String(name || '?').replace(/^(ca|cs|cma|adv|dr|mr|mrs|ms)\.?\s+/i, '')
  .split(/[^A-Za-z0-9]+/).filter((w) => w && !/^(and|co|the|of)$/i.test(w)).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
// Referrer before Auditor, whatever order they were stored in
const rolesOf = (p) => Object.keys(ROLE_META).filter((r) => (p?.roles || []).includes(r));
const totalUse = (p) => (p.usage?.clients_referred || 0) + (p.usage?.clients_audited || 0) + (p.usage?.leads_referred || 0);
// imported names arrive with no details: flag those with no way to reach them, and auditors with no credentials
const needsDetails = (p) => (!p.phone && !p.email) || ((p.roles || []).includes('auditor') && !p.membership_no && !p.firm_reg_no);
const commissionText = (p) => {
  if (p.commission_value === null || p.commission_value === undefined || p.commission_value === '' || !p.commission_type) return '';
  return p.commission_type === 'percent' ? `${p.commission_value}% of fees` : `₹${Number(p.commission_value).toLocaleString('en-IN')} / client`;
};

function RoleChip({ role, isDark }) {
  const m = ROLE_META[role];
  if (!m) return null;
  return (
    <span className="inline-flex items-center rounded-md border px-1.5 py-px text-[10px] font-bold"
      style={{ background: isDark ? m.darkBg : m.bg, color: m.color, borderColor: `${m.color}35` }}>{m.label}</span>
  );
}

function Avatar({ p, size = 36 }) {
  const roles = p.roles || [];
  const a = ROLE_META[roles.includes('referrer') ? 'referrer' : 'auditor'];
  const b = roles.length > 1 ? ROLE_META.auditor : a;
  return (
    <div className="shrink-0 rounded-full flex items-center justify-center text-white font-bold"
      style={{ width: size, height: size, fontSize: size * 0.36, background: `linear-gradient(135deg, ${a.color}, ${b.color})` }}>
      {initials(p.name)}
    </div>
  );
}

function UsePill({ n, label, color, onClick }) {
  return (
    <button type="button" onClick={onClick} disabled={!n} title={label}
      className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold transition enabled:hover:brightness-95 disabled:opacity-40"
      style={{ background: `${color}14`, color }}>
      <b>{n}</b><span className="font-medium">{label}</span>
    </button>
  );
}

function downloadCsv(rows) {
  const cols = [['Name', 'name'], ['Roles', (p) => (p.roles || []).join(' + ')], ['Firm', 'firm_name'], ['Contact person', 'contact_person'],
    ['Phone', 'phone'], ['Email', 'email'], ['Address', 'address'], ['City', 'city'], ['State', 'state'], ['PIN', 'pincode'],
    ['PAN', 'pan'], ['Membership no.', 'membership_no'], ['FRN', 'firm_reg_no'], ['Commission', commissionText],
    ['Clients referred', (p) => p.usage?.clients_referred || 0], ['Clients audited', (p) => p.usage?.clients_audited || 0],
    ['Leads referred', (p) => p.usage?.leads_referred || 0], ['Active', (p) => (p.active === false ? 'No' : 'Yes')], ['Notes', 'notes']];
  const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [cols.map(([h]) => cell(h)).join(','),
    ...rows.map((p) => cols.map(([, k]) => cell(typeof k === 'function' ? k(p) : p[k])).join(','))];
  const blob = new Blob([`\uFEFF${lines.join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `Business Partners ${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export default function BusinessPartners() {
  const isDark = useDark();
  const { user } = useAuth() || {};
  const isAdmin = user?.role === 'admin';
  const canAdd = hasAdminPageTick(user, 'can_view_business_partners', 'create');
  const canEdit = hasAdminPageTick(user, 'can_view_business_partners', 'edit');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('all');
  const [sort, setSort] = useState('name');
  const [form, setForm] = useState(null); // EMPTY-shaped draft, with id when editing
  const [saving, setSaving] = useState(false);
  const [detail, setDetail] = useState(null);
  const [detailTab, setDetailTab] = useState('clients_referred');
  const [view, setView] = useState('partners'); // 'partners' | 'duplicates'
  const [dups, setDups] = useState([]);
  const [dupsLoading, setDupsLoading] = useState(true);
  const [merge, setMerge] = useState(null); // { ids: [...], keepId, mergeIds: Set, add: '' }
  const [merging, setMerging] = useState(false);
  const [toDelete, setToDelete] = useState(null); // partner awaiting the delete dialog
  const [deleting, setDeleting] = useState(false);

  const loadDups = async () => {
    setDupsLoading(true);
    try {
      const { data } = await api.get('/business-partners/duplicates');
      setDups(Array.isArray(data) ? data : []);
    } catch {
      setDups([]);
    } finally {
      setDupsLoading(false);
    }
  };
  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/business-partners');
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      toast.error(errText(err, 'Could not load business partners.'));
    } finally {
      setLoading(false);
    }
    loadDups();
  };
  useEffect(() => { load(); }, []);

  const counts = useMemo(() => {
    const live = rows.filter((p) => p.active !== false);
    return {
      all: live.length,
      referrer: live.filter((p) => (p.roles || []).includes('referrer')).length,
      auditor: live.filter((p) => (p.roles || []).includes('auditor')).length,
      details: live.filter(needsDetails).length,
      inactive: rows.length - live.length,
      referred: rows.reduce((s, p) => s + (p.usage?.clients_referred || 0), 0),
      audited: rows.reduce((s, p) => s + (p.usage?.clients_audited || 0), 0),
      leads: rows.reduce((s, p) => s + (p.usage?.leads_referred || 0), 0),
      ...Object.fromEntries(USAGE_KEYS.map((k) => [`with_${k}`, live.filter((p) => (p.usage?.[k] || 0) > 0).length])),
    };
  }, [rows]);

  const shown = useMemo(() => {
    const t = search.trim().toLowerCase();
    const keep = (p) => {
      if (filter === 'inactive') return p.active === false;
      if (p.active === false) return false;
      if (filter === 'details') return needsDetails(p);
      if (USAGE_KEYS.includes(filter)) return (p.usage?.[filter] || 0) > 0;
      return filter === 'all' || (p.roles || []).includes(filter);
    };
    const out = rows.filter((p) => keep(p) && (!t || [p.name, p.firm_name, p.contact_person, p.phone, p.email, p.city,
      p.membership_no, p.firm_reg_no, p.pan].some((x) => String(x || '').toLowerCase().includes(t))));
    const by = {
      name: (a, b) => a.name.localeCompare(b.name),
      clients: (a, b) => totalUse(b) - totalUse(a) || a.name.localeCompare(b.name),
      ...Object.fromEntries(USAGE_KEYS.map((k) => [k, (a, b) => (b.usage?.[k] || 0) - (a.usage?.[k] || 0) || a.name.localeCompare(b.name)])),
      recent: (a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')),
    }[sort];
    return out.sort(by);
  }, [rows, search, filter, sort]);

  // ── add / edit ──
  const openNew = () => setForm({ ...EMPTY, roles: filter === 'auditor' ? ['auditor'] : ['referrer'] });
  const openEdit = (p) => setForm({ ...EMPTY, ...p, commission_value: p.commission_value ?? '', roles: p.roles?.length ? p.roles : ['referrer'] });
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const toggleRole = (r) => setForm((f) => {
    const roles = f.roles.includes(r) ? f.roles.filter((x) => x !== r) : [...f.roles, r];
    return { ...f, roles: roles.length ? roles : f.roles };
  });
  const problems = useMemo(() => {
    if (!form) return {};
    const out = {};
    const n = form.name.trim().toLowerCase();
    const clash = n && rows.find((p) => p.name.toLowerCase() === n && p.id !== form.id);
    if (clash) out.name = form.id ? `“${clash.name}” already exists.` : `“${clash.name}” already exists — saving adds these details and roles to it.`;
    if (form.pan && !PAN_RE.test(form.pan)) out.pan = 'PAN is 5 letters, 4 digits, 1 letter (ABCDE1234F).';
    if (form.email && !EMAIL_RE.test(form.email)) out.email = 'Not a valid email address.';
    if (form.commission_type === 'percent' && Number(form.commission_value) > 100) out.commission_value = 'Cannot exceed 100%.';
    return out;
  }, [form, rows]);
  const blocking = form && (problems.pan || problems.email || problems.commission_value || (form.id && problems.name));

  const save = async (e) => {
    e?.preventDefault();
    if (!form.name.trim()) { toast.error('Give the partner a name.'); return; }
    if (blocking) { toast.error('Fix the highlighted fields first.'); return; }
    setSaving(true);
    const body = { ...form, name: form.name.trim(), commission_value: form.commission_value === '' ? null : Number(form.commission_value) };
    try {
      if (form.id) {
        const { data } = await api.put(`/business-partners/${form.id}`, body);
        const moved = Object.values(data?.renamed_on || {}).reduce((s, n) => s + n, 0);
        toast.success(moved ? `${data.name} saved — renamed on ${moved} record(s).` : `${data.name} saved.`);
      } else {
        const { data } = await api.post('/business-partners', body);
        // a name that already existed comes back as that partner: save the details onto it
        if (data?.id && canEdit) await api.put(`/business-partners/${data.id}`, { ...body, name: data.name, roles: data.roles });
        toast.success(`${data?.name || body.name} added to the ${rolesOf(form).map((r) => ROLE_META[r].label).join(' and ')} list${form.roles.length > 1 ? 's' : ''}.`);
      }
      setForm(null);
      invalidatePartners();
      await load();
      if (detail?.id && form.id === detail.id) openDetail({ id: detail.id, name: body.name });
    } catch (err) {
      toast.error(errText(err, 'Could not save the partner.'));
    } finally {
      setSaving(false);
    }
  };

  // opens the in-app delete dialog (the browser's own confirm box is blocked in some windows, e.g. the desktop app)
  const remove = (p) => setToDelete(rows.find((x) => x.id === p.id) || p);
  const doDelete = async (clearRecords) => {
    const p = toDelete;
    if (!p) return;
    setDeleting(true);
    try {
      const { data } = await api.delete(`/business-partners/${p.id}`, { params: clearRecords ? { clear_records: true } : {} });
      const cleared = Object.values(data?.cleared || {}).reduce((s, n) => s + n, 0);
      toast.success(cleared ? `${p.name} deleted and removed from ${cleared} record(s).` : `${p.name} deleted.`);
      setToDelete(null);
      setDetail(null);
      invalidatePartners();
      load();
    } catch (err) {
      toast.error(errText(err, 'Could not delete the partner.'));
    } finally {
      setDeleting(false);
    }
  };

  const setActive = async (p, active) => {
    try {
      await api.put(`/business-partners/${p.id}`, { active });
      toast.success(active ? `${p.name} is back in the dropdowns.` : `${p.name} hidden from the dropdowns. Existing records keep the name.`);
      invalidatePartners();
      load();
    } catch (err) {
      toast.error(errText(err, 'Could not update the partner.'));
    }
  };

  const openDetail = async (p, tab) => {
    setDetail({ ...p, loading: true });
    const roles = p.roles || [];
    setDetailTab(tab || (roles.includes('referrer') ? 'clients_referred' : 'clients_audited'));
    try {
      const { data } = await api.get(`/business-partners/${p.id}`);
      setDetail(data);
    } catch (err) {
      toast.error(errText(err, 'Could not load the partner.'));
      setDetail(null);
    }
  };

  // ── merge ──
  const richness = (p) => totalUse(p) * 10 + DETAIL_KEYS.filter((k) => p[k]).length;
  const openMerge = (partners) => {
    const list = partners.filter(Boolean);
    const keep = [...list].sort((a, b) => richness(b) - richness(a))[0];
    setMerge({ ids: list.map((p) => p.id), keepId: keep?.id, mergeIds: new Set(list.filter((p) => p.id !== keep?.id).map((p) => p.id)), add: '' });
  };
  const doMerge = async () => {
    const mergeIds = [...merge.mergeIds].filter((id) => id !== merge.keepId);
    if (!merge.keepId || !mergeIds.length) { toast.error('Choose the partner to keep and at least one to merge into it.'); return; }
    setMerging(true);
    try {
      const { data } = await api.post('/business-partners/merge', { keep_id: merge.keepId, merge_ids: mergeIds });
      const moved = Object.values(data?.moved || {}).reduce((s, n) => s + n, 0);
      toast.success(`Merged ${(data?.merged_names || []).join(', ')} into ${data?.name}${moved ? ` — ${moved} record(s) updated` : ''}.`);
      setMerge(null);
      setDetail(null);
      invalidatePartners();
      await load();
    } catch (err) {
      toast.error(errText(err, 'Could not merge the partners.'));
    } finally {
      setMerging(false);
    }
  };
  const notDuplicates = async (g) => {
    try {
      await api.post('/business-partners/not-duplicates', { ids: g.partners.map((p) => p.id) });
      toast.success(`${g.partners.map((p) => p.name).join(' and ')} kept as different partners.`);
      setDups((d) => d.filter((x) => x.key !== g.key));
    } catch (err) {
      toast.error(errText(err, 'Could not update the shortlist.'));
    }
  };

  // ── styles ──
  const card = isDark ? 'border-slate-700 bg-slate-800/40' : 'border-slate-200 bg-white';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const strong = isDark ? 'text-slate-100' : 'text-slate-800';
  const lbl = `text-[10px] font-bold uppercase tracking-wider ${muted}`;
  const errCls = 'text-[11px] text-red-600 font-medium';
  const warnCls = 'text-[11px] text-amber-700 font-medium';
  const chip = (active) => `h-8 px-3 rounded-full text-xs font-semibold border transition inline-flex items-center gap-1.5 ${active
    ? 'bg-blue-600 text-white border-blue-600' : `${card} ${muted} hover:border-blue-300`}`;

  const STATS = [
    { key: 'referrer', icon: Handshake, label: 'Referrers', value: counts.referrer, color: '#7C3AED' },
    { key: 'auditor', icon: BadgeCheck, label: 'Auditors', value: counts.auditor, color: '#0F766E' },
    { key: 'clients_referred', icon: Building2, label: 'Clients referred', value: counts.referred, color: '#1F6FB2' },
    { key: 'clients_audited', icon: UserCheck, label: 'Clients audited', value: counts.audited, color: '#0E7490' },
    { key: 'leads_referred', icon: Users, label: 'Leads referred', value: counts.leads, color: '#B45309' },
  ];
  const STAT_TITLE = {
    referrer: 'Show referrers', auditor: 'Show auditors', clients_referred: 'Show partners who referred clients, most first',
    clients_audited: 'Show auditors with clients, most first', leads_referred: 'Show partners who referred leads, most first',
  };
  const pickFilter = (k) => {
    if (filter === k) { setFilter('all'); if (USAGE_KEYS.includes(k)) setSort('name'); return; }
    setFilter(k);
    if (USAGE_KEYS.includes(k)) setSort(k);
    else if (USAGE_KEYS.includes(sort)) setSort('name');
  };

  return (
    <PageShell>
      <PageBanner
        icon={Handshake}
        eyebrow="Admin"
        title="Business Partners"
        subtitle="Referrers who bring you clients and auditors of your clients. This list feeds every Referred By and Auditor field in the app."
      />

      <div className="grid grid-cols-2 tablet:grid-cols-3 lg:grid-cols-5 gap-3">
        {STATS.map((s) => (
          <button key={s.key} type="button" onClick={() => pickFilter(s.key)} title={filter === s.key ? 'Show all partners' : STAT_TITLE[s.key]}
            aria-pressed={filter === s.key}
            className={`text-left rounded-xl transition hover:-translate-y-px focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${filter === s.key ? 'ring-2 ring-offset-1' : ''}`}
            style={filter === s.key ? { '--tw-ring-color': s.color } : undefined}>
            <StatCard isDark={isDark} {...s} loading={loading} />
          </button>
        ))}
      </div>

      {/* view switch */}
      <div className={`inline-flex rounded-xl border p-1 gap-1 ${isDark ? 'border-slate-700 bg-slate-800/60' : 'border-slate-200 bg-white shadow-sm'}`} role="tablist">
        {[['partners', 'Partners', rows.filter((p) => p.active !== false).length, Handshake], ['duplicates', 'Duplicates', dups.length, Copy]].map(([k, l, n, Icon]) => (
          <button key={k} type="button" role="tab" aria-selected={view === k} onClick={() => setView(k)}
            className={`h-9 px-4 rounded-lg text-sm font-semibold inline-flex items-center gap-2 transition ${view === k ? 'bg-blue-600 text-white shadow' : muted}`}>
            <Icon className="h-4 w-4" />{l}
            <span className={`rounded-full px-1.5 text-[11px] ${view === k ? 'bg-white/25' : k === 'duplicates' && n ? 'bg-amber-100 text-amber-800' : isDark ? 'bg-slate-700' : 'bg-slate-100'}`}>
              {k === 'duplicates' && dupsLoading ? '…' : n}
            </span>
          </button>
        ))}
      </div>

      {view === 'partners' && (
      <div className={`rounded-2xl border ${isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200 shadow-sm'}`}>
        {/* toolbar */}
        <div className={`flex flex-col gap-3 px-5 py-4 border-b ${isDark ? 'border-slate-700/80' : 'border-slate-100'}`}>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[220px] max-w-md">
              <Search className={`absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 ${muted}`} />
              <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, firm, phone, email, M.No., FRN…" className="h-9 pl-9 pr-8" />
              {search && <button type="button" onClick={() => setSearch('')} className={`absolute right-2.5 top-1/2 -translate-y-1/2 ${muted}`} aria-label="Clear search"><X className="h-4 w-4" /></button>}
            </div>
            <label className={`h-9 inline-flex items-center gap-1.5 rounded-lg border px-2.5 text-xs ${card} ${muted}`}>
              <ArrowUpDown className="h-3.5 w-3.5" />
              <select value={sort} onChange={(e) => setSort(e.target.value)} className="bg-transparent outline-none font-semibold" aria-label="Sort">
                {Object.entries(SORTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <div className="flex-1" />
            <Button variant="outline" className="h-9" disabled={!shown.length} onClick={() => downloadCsv(shown)}><Download className="h-4 w-4 mr-1.5" />Export</Button>
            {canAdd && <Button onClick={openNew} className="h-9"><Plus className="h-4 w-4 mr-1.5" />Add partner</Button>}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {[['all', 'All', counts.all], ['referrer', 'Referrers', counts.referrer], ['auditor', 'Auditors', counts.auditor],
              ['clients_referred', 'With clients referred', counts.with_clients_referred], ['clients_audited', 'With clients audited', counts.with_clients_audited],
              ['leads_referred', 'With leads', counts.with_leads_referred],
              ['details', 'Needs details', counts.details], ['inactive', 'Hidden', counts.inactive]]
              .filter(([k, , n]) => k === 'all' || n || filter === k)
              .map(([k, l, n]) => (
                <button key={k} type="button" onClick={() => (k === 'all' ? pickFilter(filter) : pickFilter(k))} className={chip(filter === k)}>
                  {k === 'details' && <AlertTriangle className={`h-3 w-3 ${filter === k ? '' : 'text-amber-500'}`} />}
                  {l}<span className={`rounded-full px-1.5 text-[10px] ${filter === k ? 'bg-white/25' : isDark ? 'bg-slate-700' : 'bg-slate-100'}`}>{n}</span>
                </button>
              ))}
          </div>
        </div>

        {/* list */}
        <div className="p-3 sm:p-5">
          {loading ? (
            <div className="py-12 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
          ) : !shown.length ? (
            <EmptyState icon={Handshake} title={rows.length ? 'No partner matches' : 'No business partners yet'}
              hint={rows.length ? 'Clear the search or pick another filter.' : 'Add a referrer or auditor. Names typed in a client or lead form are added here too.'} />
          ) : (
            <div className={`rounded-xl border overflow-hidden ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
              <div className={`hidden lg:grid grid-cols-[minmax(0,2.2fr)_minmax(0,1.6fr)_minmax(0,1.3fr)_minmax(0,1.5fr)_auto] gap-3 px-4 py-2 text-[10px] font-bold uppercase tracking-wider ${muted} ${isDark ? 'bg-slate-900/40' : 'bg-slate-50'}`}>
                <span>Partner</span><span>Contact</span><span>Credentials · commission</span><span>Clients · leads</span><span className="w-[140px] text-right">{canEdit ? 'Actions' : ''}</span>
              </div>
              {shown.map((p, i) => (
                <div key={p.id}
                  className={`grid grid-cols-1 lg:grid-cols-[minmax(0,2.2fr)_minmax(0,1.6fr)_minmax(0,1.3fr)_minmax(0,1.5fr)_auto] gap-x-3 gap-y-1.5 items-center px-4 py-3 transition
                    ${i ? `border-t ${isDark ? 'border-slate-700/70' : 'border-slate-100'}` : ''} ${isDark ? 'hover:bg-slate-700/30' : 'hover:bg-blue-50/40'} ${p.active === false ? 'opacity-60' : ''}`}>
                  <button type="button" onClick={() => openDetail(p)} className="flex items-center gap-3 min-w-0 text-left">
                    <Avatar p={p} />
                    <div className="min-w-0">
                      <div className={`text-sm font-semibold truncate ${strong}`}>{p.name}</div>
                      <div className="flex flex-wrap items-center gap-1 mt-0.5">
                        {rolesOf(p).map((r) => <RoleChip key={r} role={r} isDark={isDark} />)}
                        {p.active === false && <span className="text-[10px] font-bold px-1.5 py-px rounded bg-slate-200 text-slate-600">Hidden</span>}
                        {p.active !== false && needsDetails(p) && (
                          <span className="inline-flex items-center gap-0.5 text-[10px] font-bold px-1.5 py-px rounded bg-amber-50 text-amber-700 border border-amber-200">
                            <AlertTriangle className="h-2.5 w-2.5" />Needs details
                          </span>
                        )}
                        {p.firm_name && <span className={`text-[11px] truncate ${muted}`}>· {p.firm_name}</span>}
                      </div>
                    </div>
                  </button>
                  <div className={`text-[12px] min-w-0 space-y-0.5 ${muted}`}>
                    {p.phone && <a href={`tel:${p.phone}`} className="flex items-center gap-1.5 hover:text-blue-600 truncate"><Phone className="h-3 w-3 shrink-0" />{p.phone}</a>}
                    {p.email && <a href={`mailto:${p.email}`} className="flex items-center gap-1.5 hover:text-blue-600 truncate"><Mail className="h-3 w-3 shrink-0" />{p.email}</a>}
                    {p.city && <div className="flex items-center gap-1.5 truncate"><MapPin className="h-3 w-3 shrink-0" />{p.city}</div>}
                    {!p.phone && !p.email && !p.city && <span className="italic opacity-70">No contact details</span>}
                  </div>
                  <div className={`text-[12px] min-w-0 space-y-0.5 ${muted}`}>
                    {p.membership_no && <div className="truncate">M.No. <b className={strong}>{p.membership_no}</b></div>}
                    {p.firm_reg_no && <div className="truncate">FRN <b className={strong}>{p.firm_reg_no}</b></div>}
                    {commissionText(p) && <div className="truncate text-violet-600 font-semibold">{commissionText(p)}</div>}
                    {!p.membership_no && !p.firm_reg_no && !commissionText(p) && <span className="opacity-50">—</span>}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(p.roles || []).includes('referrer') && <UsePill n={p.usage?.clients_referred || 0} label="clients" color="#1F6FB2" onClick={() => openDetail(p, 'clients_referred')} />}
                    {(p.roles || []).includes('referrer') && <UsePill n={p.usage?.leads_referred || 0} label="leads" color="#B45309" onClick={() => openDetail(p, 'leads_referred')} />}
                    {(p.roles || []).includes('auditor') && <UsePill n={p.usage?.clients_audited || 0} label="audited" color="#0F766E" onClick={() => openDetail(p, 'clients_audited')} />}
                  </div>
                  <div className="flex items-center justify-end gap-0.5 w-full lg:w-[140px]">
                    {canEdit && (
                      <>
                        <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => openEdit(p)} title="Edit"><Pencil className="h-3.5 w-3.5" /></Button>
                        {isAdmin && <Button size="icon" variant="ghost" className="h-8 w-8 text-indigo-600 hover:bg-indigo-50" onClick={() => openMerge([p])} title="Merge with another partner"><GitMerge className="h-3.5 w-3.5" /></Button>}
                        <Button size="icon" variant="ghost" className="h-8 w-8 text-amber-700 hover:bg-amber-50" onClick={() => setActive(p, p.active === false)}
                          title={p.active === false ? 'Show in the dropdowns again' : 'Hide from the dropdowns'}>
                          {p.active === false ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                        </Button>
                        {isAdmin && <Button size="icon" variant="ghost" className="h-8 w-8 text-red-600 hover:bg-red-50" onClick={() => remove(p)} title="Delete"><Trash2 className="h-3.5 w-3.5" /></Button>}
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
          {!loading && rows.length > 0 && (
            <p className={`text-[11px] mt-3 ${muted}`}>
              Showing {shown.length} of {rows.length}. Renaming a partner renames it on every client, lead and invoice; hiding it takes it off the
              dropdowns without touching existing records.
            </p>
          )}
        </div>
      </div>
      )}

      {view === 'duplicates' && (
        <div className={`rounded-2xl border ${isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200 shadow-sm'}`}>
          <div className={`flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b ${isDark ? 'border-slate-700/80' : 'border-slate-100'}`}>
            <div>
              <div className={`text-sm font-bold ${strong}`}>Possible duplicates</div>
              <div className={`text-[12px] ${muted}`}>Partners that look like the same person or firm: same or similar name, phone, email, PAN, membership no. or FRN. Nothing is merged until you press Merge.</div>
            </div>
            <Button variant="outline" className="h-9" onClick={loadDups} disabled={dupsLoading}>{dupsLoading ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Search className="h-4 w-4 mr-1.5" />}Check again</Button>
          </div>
          <div className="p-3 sm:p-5 space-y-3">
            {dupsLoading ? (
              <div className="py-12 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
            ) : !dups.length ? (
              <EmptyState icon={CheckCircle2} title="No duplicates found" hint="Every partner has a distinct name and contact details." />
            ) : dups.map((g) => (
              <div key={g.key} className={`rounded-xl border ${g.strong ? (isDark ? 'border-amber-800' : 'border-amber-300') : (isDark ? 'border-slate-700' : 'border-slate-200')}`}>
                <div className={`flex flex-wrap items-center gap-2 px-4 py-2.5 border-b ${isDark ? 'border-slate-700 bg-slate-900/30' : 'border-slate-100 bg-slate-50/70'} rounded-t-xl`}>
                  <ShieldAlert className={`h-4 w-4 ${g.strong ? 'text-amber-600' : muted}`} />
                  <span className={`text-xs font-bold ${strong}`}>{g.strong ? 'Likely the same' : 'Possibly the same'}</span>
                  {g.reasons.map((r) => <span key={r} className="text-[10px] font-bold px-1.5 py-px rounded bg-amber-50 text-amber-800 border border-amber-200">{r}</span>)}
                  <div className="flex-1" />
                  {isAdmin && (
                    <>
                      <Button size="sm" variant="ghost" className="h-8" onClick={() => notDuplicates(g)}>Not duplicates</Button>
                      <Button size="sm" className="h-8" onClick={() => openMerge(g.partners)}><GitMerge className="h-3.5 w-3.5 mr-1" />Merge</Button>
                    </>
                  )}
                </div>
                <div className={`grid gap-px ${g.partners.length > 2 ? 'lg:grid-cols-3' : 'lg:grid-cols-2'} ${isDark ? 'bg-slate-700' : 'bg-slate-100'} rounded-b-xl overflow-hidden`}>
                  {g.partners.map((p) => (
                    <div key={p.id} className={`p-3 space-y-1.5 ${isDark ? 'bg-slate-800' : 'bg-white'}`}>
                      <div className="flex items-center gap-2.5">
                        <Avatar p={p} size={32} />
                        <div className="min-w-0">
                          <div className={`text-sm font-semibold truncate ${strong}`}>{p.name}</div>
                          <div className="flex flex-wrap gap-1">{rolesOf(p).map((r) => <RoleChip key={r} role={r} isDark={isDark} />)}</div>
                        </div>
                      </div>
                      <div className={`text-[11px] space-y-0.5 ${muted}`}>
                        {[['Firm', p.firm_name], ['Phone', p.phone], ['Email', p.email], ['City', p.city], ['PAN', p.pan], ['M.No.', p.membership_no], ['FRN', p.firm_reg_no]]
                          .filter(([, v]) => v).map(([k, v]) => <div key={k} className="truncate">{k}: <b className={strong}>{v}</b></div>)}
                        {![p.firm_name, p.phone, p.email, p.city, p.pan, p.membership_no, p.firm_reg_no].some(Boolean) && <div className="italic opacity-70">No details</div>}
                      </div>
                      <div className="flex flex-wrap gap-1 pt-0.5">
                        <UsePill n={p.usage?.clients_referred || 0} label="clients" color="#1F6FB2" onClick={() => openDetail(p, 'clients_referred')} />
                        <UsePill n={p.usage?.leads_referred || 0} label="leads" color="#B45309" onClick={() => openDetail(p, 'leads_referred')} />
                        <UsePill n={p.usage?.clients_audited || 0} label="audited" color="#0F766E" onClick={() => openDetail(p, 'clients_audited')} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Add / edit */}
      <Dialog open={!!form} onOpenChange={(o) => !o && setForm(null)}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          {form && (
            <form onSubmit={save} className="space-y-4">
              <DialogHeader>
                <DialogTitle>{form.id ? `Edit ${form.name}` : 'Add business partner'}</DialogTitle>
                <DialogDescription>Shown in the {rolesOf(form).map((r) => ROLE_META[r].label).join(' and ')} dropdown{form.roles.length > 1 ? 's' : ''} across the app.</DialogDescription>
              </DialogHeader>
              <div className="grid gap-3 sm:grid-cols-[1fr_auto] items-start">
                <label className="space-y-1"><span className={lbl}>Name *</span>
                  <Input autoFocus value={form.name} maxLength={200} onChange={(e) => set('name', e.target.value)} placeholder="e.g. CA Suresh Shah" />
                  {problems.name && <span className={form.id ? errCls : warnCls}>{problems.name}</span>}
                  {form.id && form.name.trim() && rows.find((x) => x.id === form.id)?.name !== form.name.trim() && !problems.name && (
                    <span className={warnCls}>Will rename it on {totalUse(rows.find((x) => x.id === form.id) || {})} client / lead record(s).</span>
                  )}
                </label>
                <div className="space-y-1"><span className={lbl}>Role</span>
                  <div className="flex gap-2">
                    {Object.keys(ROLE_META).map((r) => (
                      <button key={r} type="button" onClick={() => toggleRole(r)}
                        className={`h-10 px-3 rounded-lg text-xs font-semibold border transition ${form.roles.includes(r) ? 'text-white' : `${card} ${muted}`}`}
                        style={form.roles.includes(r) ? { background: ROLE_META[r].color, borderColor: ROLE_META[r].color } : {}}>
                        {form.roles.includes(r) ? '✓ ' : ''}{ROLE_META[r].label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1"><span className={lbl}>Firm name</span><Input value={form.firm_name} onChange={(e) => set('firm_name', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Contact person</span><Input value={form.contact_person} onChange={(e) => set('contact_person', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Phone</span><Input type="tel" value={form.phone} onChange={(e) => set('phone', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Email</span><Input type="email" value={form.email} onChange={(e) => set('email', e.target.value.trim())} />
                  {problems.email && <span className={errCls}>{problems.email}</span>}</label>
                <label className="space-y-1 sm:col-span-2"><span className={lbl}>Address</span><Input value={form.address} onChange={(e) => set('address', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>City</span><Input value={form.city} onChange={(e) => set('city', e.target.value)} /></label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="space-y-1"><span className={lbl}>State</span><Input value={form.state} onChange={(e) => set('state', e.target.value)} /></label>
                  <label className="space-y-1"><span className={lbl}>PIN code</span><Input inputMode="numeric" value={form.pincode} maxLength={6} onChange={(e) => set('pincode', e.target.value.replace(/\D/g, ''))} /></label>
                </div>
              </div>

              {form.roles.includes('auditor') && (
                <div className={`border rounded-xl p-3 space-y-3 ${isDark ? 'border-teal-900 bg-teal-950/20' : 'border-teal-200 bg-teal-50/40'}`}>
                  <div className="text-xs font-bold text-teal-700">Auditor credentials <span className="font-medium opacity-80">— filled into ROC Sphere when this auditor is picked</span></div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <label className="space-y-1"><span className={lbl}>ICAI membership no.</span><Input inputMode="numeric" value={form.membership_no} onChange={(e) => set('membership_no', e.target.value.trim())} /></label>
                    <label className="space-y-1"><span className={lbl}>Firm reg. no. (FRN)</span><Input value={form.firm_reg_no} onChange={(e) => set('firm_reg_no', e.target.value.toUpperCase().trim())} /></label>
                    <label className="space-y-1"><span className={lbl}>PAN</span><Input value={form.pan} maxLength={10} onChange={(e) => set('pan', e.target.value.toUpperCase().trim())} />
                      {problems.pan && <span className={errCls}>{problems.pan}</span>}</label>
                  </div>
                </div>
              )}
              {form.roles.includes('referrer') && (
                <div className={`border rounded-xl p-3 space-y-3 ${isDark ? 'border-violet-900 bg-violet-950/20' : 'border-violet-200 bg-violet-50/40'}`}>
                  <div className="text-xs font-bold text-violet-700">Referral commission</div>
                  <div className="flex flex-wrap items-end gap-3">
                    <div className="flex gap-1.5">
                      {[['', 'None'], ['percent', '% of fees'], ['fixed', '₹ per client']].map(([k, l]) => (
                        <button key={k || 'none'} type="button" onClick={() => set('commission_type', k)}
                          className={`h-10 px-3 rounded-lg text-xs font-semibold border transition ${form.commission_type === k ? 'bg-violet-600 text-white border-violet-600' : `${card} ${muted}`}`}>{l}</button>
                      ))}
                    </div>
                    {form.commission_type && (
                      <label className="space-y-1 w-40"><span className={lbl}>{form.commission_type === 'percent' ? 'Percent (%)' : 'Amount (₹)'}</span>
                        <Input type="number" min="0" step="0.01" max={form.commission_type === 'percent' ? 100 : undefined}
                          value={form.commission_value} onChange={(e) => set('commission_value', e.target.value)} />
                        {problems.commission_value && <span className={errCls}>{problems.commission_value}</span>}</label>
                    )}
                  </div>
                </div>
              )}
              <label className="space-y-1 block"><span className={lbl}>Notes</span>
                <textarea value={form.notes} onChange={(e) => set('notes', e.target.value)} rows={2}
                  className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm" /></label>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => setForm(null)}>Cancel</Button>
                <Button type="submit" disabled={saving || !!blocking}>{saving ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <UserCheck className="h-4 w-4 mr-1" />}Save</Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>

      {/* Delete */}
      <Dialog open={!!toDelete} onOpenChange={(o) => !o && !deleting && setToDelete(null)}>
        <DialogContent className="max-w-lg">
          {toDelete && (() => {
            const p = toDelete;
            const u = p.usage || {};
            const used = totalUse(p);
            const parts = [[u.clients_referred, 'client(s) as Referred By'], [u.clients_audited, 'client(s) as Auditor'], [u.leads_referred, 'lead(s) as Referred By']]
              .filter(([n]) => n).map(([n, l]) => `${n} ${l}`);
            return (
              <div className="space-y-4">
                <DialogHeader>
                  <DialogTitle>Delete {p.name}?</DialogTitle>
                  <DialogDescription>{used ? 'This partner is still used on your records.' : 'It is not used on any client or lead.'}</DialogDescription>
                </DialogHeader>
                {used ? (
                  <div className="space-y-3">
                    <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-[12px] text-amber-900">
                      <b>{p.name}</b> is named on {parts.join(', ')}.
                    </div>
                    <button type="button" onClick={() => { setToDelete(null); openMerge([p]); }}
                      className={`w-full text-left rounded-xl border px-3 py-2.5 transition hover:border-indigo-400 ${card}`}>
                      <div className={`text-sm font-semibold flex items-center gap-1.5 ${strong}`}><GitMerge className="h-4 w-4 text-indigo-600" />Merge into another partner (recommended)</div>
                      <div className={`text-[12px] mt-0.5 ${muted}`}>Those records move to the partner you pick; then {p.name} is deleted.</div>
                    </button>
                    <button type="button" onClick={() => doDelete(true)} disabled={deleting}
                      className="w-full text-left rounded-xl border border-red-200 px-3 py-2.5 transition hover:border-red-400 hover:bg-red-50/60 disabled:opacity-60">
                      <div className="text-sm font-semibold flex items-center gap-1.5 text-red-700">
                        {deleting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}Delete and remove the name from those records
                      </div>
                      <div className={`text-[12px] mt-0.5 ${muted}`}>Their Referred By / Auditor becomes blank. Invoices already issued keep the name. This cannot be undone.</div>
                    </button>
                  </div>
                ) : (
                  <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-[12px] text-red-800">
                    {p.name} will be removed from Business Partners and from every Referred By / Auditor dropdown. This cannot be undone.
                  </div>
                )}
                <DialogFooter>
                  <Button type="button" variant="outline" onClick={() => setToDelete(null)} disabled={deleting}>Cancel</Button>
                  {!used && (
                    <Button type="button" onClick={() => doDelete(false)} disabled={deleting} className="bg-red-600 hover:bg-red-700 text-white">
                      {deleting ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Trash2 className="h-4 w-4 mr-1" />}Delete permanently
                    </Button>
                  )}
                </DialogFooter>
              </div>
            );
          })()}
        </DialogContent>
      </Dialog>

      {/* Merge */}
      <Dialog open={!!merge} onOpenChange={(o) => !o && !merging && setMerge(null)}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          {merge && (() => {
            const inv = merge.ids.map((id) => rows.find((p) => p.id === id) || dups.flatMap((g) => g.partners).find((p) => p.id === id)).filter(Boolean);
            const keep = inv.find((p) => p.id === merge.keepId);
            const going = inv.filter((p) => p.id !== merge.keepId && merge.mergeIds.has(p.id));
            const movedCount = going.reduce((s, p) => s + totalUse(p), 0);
            const others = rows.filter((p) => !merge.ids.includes(p.id)).sort((a, b) => a.name.localeCompare(b.name));
            const toggle = (id) => setMerge((m) => { const ids = new Set(m.mergeIds); ids.has(id) ? ids.delete(id) : ids.add(id); return { ...m, mergeIds: ids }; });
            return (
              <div className="space-y-4">
                <DialogHeader>
                  <DialogTitle>Merge business partners</DialogTitle>
                  <DialogDescription>Choose the partner to keep. The others are merged into it and then deleted.</DialogDescription>
                </DialogHeader>
                <div className="space-y-2">
                  {inv.map((p) => {
                    const isKeep = p.id === merge.keepId;
                    return (
                      <div key={p.id} className={`flex flex-wrap items-center gap-3 rounded-xl border px-3 py-2.5 transition ${isKeep ? 'border-blue-500 ring-1 ring-blue-500' : card}`}>
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input type="radio" name="keep" checked={isKeep} onChange={() => setMerge((m) => ({ ...m, keepId: p.id, mergeIds: new Set([...m.ids].filter((x) => x !== p.id)) }))} />
                          <span className={`text-[11px] font-bold ${isKeep ? 'text-blue-600' : muted}`}>Keep</span>
                        </label>
                        {!isKeep && (
                          <label className="flex items-center gap-2 cursor-pointer">
                            <input type="checkbox" checked={merge.mergeIds.has(p.id)} onChange={() => toggle(p.id)} />
                            <span className={`text-[11px] font-bold ${merge.mergeIds.has(p.id) ? 'text-red-600' : muted}`}>Merge in</span>
                          </label>
                        )}
                        <Avatar p={p} size={30} />
                        <div className="min-w-0 flex-1">
                          <div className={`text-sm font-semibold truncate ${strong}`}>{p.name}</div>
                          <div className={`text-[11px] truncate ${muted}`}>
                            {[rolesOf(p).map((r) => ROLE_META[r].label).join(' + '), p.firm_name, p.phone, p.membership_no && `M.No. ${p.membership_no}`].filter(Boolean).join(' · ')}
                          </div>
                        </div>
                        <span className={`text-[11px] ${muted}`}><b className={strong}>{totalUse(p)}</b> record(s)</span>
                      </div>
                    );
                  })}
                </div>
                <label className="block space-y-1">
                  <span className={lbl}>Add another partner to this merge</span>
                  <select value="" onChange={(e) => { const id = e.target.value; if (!id) return; setMerge((m) => ({ ...m, ids: [...m.ids, id], mergeIds: new Set([...m.mergeIds, id]), keepId: m.keepId || id })); }}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
                    <option value="">Choose a partner…</option>
                    {others.map((p) => <option key={p.id} value={p.id}>{p.name}{p.firm_name ? ` — ${p.firm_name}` : ''} ({rolesOf(p).map((r) => ROLE_META[r].label).join(' + ')})</option>)}
                  </select>
                </label>
                {keep && going.length > 0 ? (
                  <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-[12px] text-red-800 space-y-1">
                    <div className="font-bold flex items-center gap-1.5"><AlertTriangle className="h-3.5 w-3.5" />This cannot be undone</div>
                    <div>
                      {going.map((p) => `“${p.name}”`).join(', ')} will be <b>deleted permanently</b>.
                      {movedCount ? <> The {movedCount} client / lead record(s) that name {going.length > 1 ? 'them' : 'it'} will be changed to <b>“{keep.name}”</b>.</> : null}
                    </div>
                    <div>{keep.name} keeps its own details; blank fields are filled from the merged partner{going.length > 1 ? 's' : ''}, and the roles are combined
                      ({rolesOf({ roles: [...(keep.roles || []), ...going.flatMap((p) => p.roles || [])] }).map((r) => ROLE_META[r].label).join(' + ')}).</div>
                  </div>
                ) : (
                  <div className={`text-[12px] ${muted}`}>{inv.length < 2 ? 'Add the partner to merge with, above.' : 'Tick at least one partner to merge in.'}</div>
                )}
                <DialogFooter>
                  <Button type="button" variant="outline" onClick={() => setMerge(null)} disabled={merging}>Cancel</Button>
                  <Button type="button" onClick={doMerge} disabled={merging || !keep || !going.length} className="bg-red-600 hover:bg-red-700 text-white">
                    {merging ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <GitMerge className="h-4 w-4 mr-1" />}
                    Merge {going.length ? `${going.length} into ${keep?.name}` : ''}
                  </Button>
                </DialogFooter>
              </div>
            );
          })()}
        </DialogContent>
      </Dialog>

      {/* Partner detail */}
      <Dialog open={!!detail} onOpenChange={(o) => !o && setDetail(null)}>
        <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
          {detail && (() => {
            const tabs = [['clients_referred', 'Clients referred'], ['leads_referred', 'Leads referred'], ['clients_audited', 'Clients audited']];
            const list = detail[detailTab] || [];
            const facts = [['Firm', detail.firm_name], ['Contact person', detail.contact_person], ['Phone', detail.phone], ['Email', detail.email],
              ['Address', [detail.address, detail.city, detail.state, detail.pincode].filter(Boolean).join(', ')],
              ['ICAI M.No.', detail.membership_no], ['FRN', detail.firm_reg_no], ['PAN', detail.pan], ['Commission', commissionText(detail)], ['Notes', detail.notes]]
              .filter(([, v]) => v);
            return (
              <div className="space-y-4">
                <DialogHeader>
                  <div className="flex items-center gap-3">
                    <Avatar p={detail} size={44} />
                    <div className="min-w-0">
                      <DialogTitle className="truncate">{detail.name}</DialogTitle>
                      <DialogDescription className="sr-only">Details, clients and leads of {detail.name}</DialogDescription>
                      <div className="flex flex-wrap items-center gap-1 mt-1">
                        {rolesOf(detail).map((r) => <RoleChip key={r} role={r} isDark={isDark} />)}
                        {detail.active === false && <span className="text-[10px] font-bold px-1.5 py-px rounded bg-slate-200 text-slate-600">Hidden</span>}
                      </div>
                    </div>
                    {canEdit && !detail.loading && (
                      <div className="ml-auto mr-6 flex gap-1.5">
                        {isAdmin && <Button size="sm" variant="outline" onClick={() => { const d = detail; setDetail(null); openMerge([rows.find((x) => x.id === d.id) || d]); }}><GitMerge className="h-3.5 w-3.5 mr-1" />Merge</Button>}
                        <Button size="sm" variant="outline" onClick={() => openEdit(detail)}><Pencil className="h-3.5 w-3.5 mr-1" />Edit</Button>
                        {isAdmin && <Button size="sm" variant="outline" className="text-red-600 hover:bg-red-50" onClick={() => { const d = detail; setDetail(null); remove(d); }}><Trash2 className="h-3.5 w-3.5 mr-1" />Delete</Button>}
                      </div>
                    )}
                  </div>
                </DialogHeader>

                {facts.length ? (
                  <div className={`grid sm:grid-cols-2 gap-x-6 gap-y-2 rounded-xl border p-3 ${card}`}>
                    {facts.map(([k, v]) => (
                      <div key={k} className={k === 'Address' || k === 'Notes' ? 'sm:col-span-2' : ''}>
                        <div className={lbl}>{k}</div>
                        <div className={`text-sm break-words ${strong}`}>
                          {k === 'Phone' ? <a className="hover:text-blue-600" href={`tel:${v}`}>{v}</a>
                            : k === 'Email' ? <a className="hover:text-blue-600" href={`mailto:${v}`}>{v}</a> : v}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                    <AlertTriangle className="h-3.5 w-3.5" />No details yet.{canEdit ? ' Use Edit to add contact details and credentials.' : ''}
                  </div>
                )}

                {detail.loading ? (
                  <div className="py-8 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
                ) : (
                  <div>
                    <div className={`onx-tabs flex gap-1 border-b mb-3 ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
                      {tabs.map(([k, l]) => (
                        <button data-on={detailTab === k} key={k} type="button" onClick={() => setDetailTab(k)}
                          className={`px-3 py-2 text-xs font-semibold border-b-2 -mb-px transition ${detailTab === k ? 'border-blue-600 text-blue-600' : `border-transparent ${muted}`}`}>
                          {l} <span className="opacity-70">({(detail[k] || []).length})</span>
                        </button>
                      ))}
                    </div>
                    {list.length ? (
                      <div className={`border rounded-xl divide-y max-h-[45vh] overflow-y-auto ${card} ${isDark ? 'divide-slate-700' : 'divide-slate-100'}`}>
                        {list.map((c) => (
                          <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                            <span className={`font-medium ${strong}`}>{c.company_name || c.contact_name || '—'}</span>
                            <span className={`text-[11px] ${muted}`}>{[c.contact_name !== c.company_name && c.contact_name, c.city, c.phone, c.status].filter(Boolean).join(' · ')}</span>
                          </div>
                        ))}
                      </div>
                    ) : <div className={`text-xs py-4 text-center ${muted}`}>None yet.</div>}
                  </div>
                )}
              </div>
            );
          })()}
        </DialogContent>
      </Dialog>
    </PageShell>
  );
}
