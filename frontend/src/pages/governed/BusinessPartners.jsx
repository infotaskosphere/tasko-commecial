// Admin → Business Partners: the referrers who bring clients and the auditors who audit them.
// One list per company feeds every "Referred By" and "Auditor" field (client form, bulk auditor, lead form,
// convert-to-client, invoicing quick-add client, Master Data client form) and ROC Sphere's statutory auditor.
// Renaming a partner here renames it on every client, lead and invoice that carries the name.
import React, { useEffect, useMemo, useState } from 'react';
import {
  BadgeCheck, Briefcase, Building2, Handshake, Loader2, Mail, Pencil, Phone, Plus, Search, Trash2, UserCheck, Users, X,
} from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { invalidatePartners } from '@/lib/businessPartners';
import { PageShell, PageBanner, StatRow, GuidanceNote, EmptyState } from '@/components/ui/PageKit';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useAuth } from '@/contexts/AuthContext.jsx';
import useDark from '@/hooks/useDark';

const ROLE_META = {
  referrer: { label: 'Referrer', color: '#7C3AED', bg: '#F5F3FF' },
  auditor: { label: 'Auditor', color: '#0F766E', bg: '#F0FDFA' },
};
const EMPTY = {
  name: '', roles: ['referrer'], firm_name: '', contact_person: '', phone: '', email: '', address: '', city: '', state: '',
  pincode: '', pan: '', membership_no: '', firm_reg_no: '', commission_type: '', commission_value: '', notes: '', active: true,
};

const errText = (err, fallback) => {
  const d = err?.response?.data?.detail;
  return typeof d === 'string' ? d : fallback;
};

function RoleChip({ role, small }) {
  const m = ROLE_META[role];
  if (!m) return null;
  return <span className={`inline-flex items-center rounded-md border font-bold ${small ? 'px-1.5 py-px text-[10px]' : 'px-2 py-0.5 text-[11px]'}`}
    style={{ background: m.bg, color: m.color, borderColor: `${m.color}35` }}>{m.label}</span>;
}

function commissionText(p) {
  if (p.commission_value === null || p.commission_value === undefined || p.commission_value === '') return '';
  return p.commission_type === 'percent' ? `${p.commission_value}% commission` : `₹${Number(p.commission_value).toLocaleString('en-IN')} per client`;
}

export default function BusinessPartners() {
  const isDark = useDark();
  const { user } = useAuth() || {};
  const isAdmin = user?.role === 'admin';
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [form, setForm] = useState(null); // EMPTY-shaped draft, with id when editing
  const [saving, setSaving] = useState(false);
  const [detail, setDetail] = useState(null);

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
  };
  useEffect(() => { load(); }, []);

  const shown = useMemo(() => {
    const t = search.trim().toLowerCase();
    return rows.filter((p) => (roleFilter === 'all' || (roleFilter === 'inactive' ? p.active === false : (p.roles || []).includes(roleFilter)))
      && (!t || [p.name, p.firm_name, p.contact_person, p.phone, p.email, p.city, p.membership_no, p.firm_reg_no]
        .some((x) => String(x || '').toLowerCase().includes(t))));
  }, [rows, search, roleFilter]);

  const stats = useMemo(() => ({
    referrers: rows.filter((p) => (p.roles || []).includes('referrer')).length,
    auditors: rows.filter((p) => (p.roles || []).includes('auditor')).length,
    referred: rows.reduce((s, p) => s + (p.usage?.clients_referred || 0), 0),
    leads: rows.reduce((s, p) => s + (p.usage?.leads_referred || 0), 0),
  }), [rows]);

  const openNew = () => setForm({ ...EMPTY });
  const openEdit = (p) => setForm({ ...EMPTY, ...p, commission_value: p.commission_value ?? '', roles: p.roles?.length ? p.roles : ['referrer'] });
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const toggleRole = (r) => setForm((f) => {
    const has = f.roles.includes(r);
    const roles = has ? f.roles.filter((x) => x !== r) : [...f.roles, r];
    return { ...f, roles: roles.length ? roles : f.roles };
  });

  const save = async (e) => {
    e?.preventDefault();
    if (!form.name.trim()) { toast.error('Give the partner a name.'); return; }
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
        if (data?.id && isAdmin) await api.put(`/business-partners/${data.id}`, { ...body, name: data.name });
        toast.success(`${data?.name || body.name} added — it now appears in every ${form.roles.map((r) => ROLE_META[r].label).join(' / ')} list.`);
      }
      setForm(null);
      invalidatePartners();
      await load();
    } catch (err) {
      toast.error(errText(err, 'Could not save the partner.'));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (p) => {
    const used = (p.usage?.clients_referred || 0) + (p.usage?.clients_audited || 0) + (p.usage?.leads_referred || 0);
    if (used) {
      toast.error(`${p.name} is used on ${used} record(s). Change those first, or mark the partner inactive to hide it from the dropdowns.`);
      return;
    }
    if (!window.confirm(`Delete ${p.name} from Business Partners? This cannot be undone.`)) return;
    try {
      await api.delete(`/business-partners/${p.id}`);
      toast.success(`${p.name} deleted.`);
      invalidatePartners();
      load();
    } catch (err) {
      toast.error(errText(err, 'Could not delete the partner.'));
    }
  };

  const setActive = async (p, active) => {
    try {
      await api.put(`/business-partners/${p.id}`, { active });
      toast.success(active ? `${p.name} is back in the dropdowns.` : `${p.name} hidden from the dropdowns; records keep the name.`);
      invalidatePartners();
      load();
    } catch (err) {
      toast.error(errText(err, 'Could not update the partner.'));
    }
  };

  const openDetail = async (p) => {
    setDetail({ ...p, loading: true });
    try {
      const { data } = await api.get(`/business-partners/${p.id}`);
      setDetail(data);
    } catch (err) {
      toast.error(errText(err, 'Could not load the partner.'));
      setDetail(null);
    }
  };

  const card = isDark ? 'border-slate-700 bg-slate-800/40' : 'border-slate-200 bg-white';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const strong = isDark ? 'text-slate-100' : 'text-slate-800';
  const lbl = `text-[10px] font-bold uppercase tracking-wider ${muted}`;

  return (
    <PageShell>
      <PageBanner
        icon={Handshake}
        eyebrow="Admin"
        title="Business Partners"
        subtitle="The referrers who bring you clients and the auditors of your clients. This list feeds every Referred By and Auditor field across the app."
      />

      <StatRow columns={4} items={[
        { icon: Handshake, label: 'Referrers', value: stats.referrers, color: '#7C3AED' },
        { icon: BadgeCheck, label: 'Auditors', value: stats.auditors, color: '#0F766E' },
        { icon: Building2, label: 'Clients referred', value: stats.referred, color: '#1F6FB2' },
        { icon: Users, label: 'Leads referred', value: stats.leads, color: '#B45309' },
      ]} />

      <div className={`rounded-2xl border ${isDark ? 'bg-slate-800/60 border-slate-700/80' : 'bg-white border-slate-200 shadow-sm'}`}>
        <div className={`flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b ${isDark ? 'border-slate-700/80' : 'border-slate-100'}`}>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className={`absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 ${muted}`} />
              <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, firm, phone, membership no…" className="h-9 pl-9 w-72" />
            </div>
            {[['all', 'All'], ['referrer', 'Referrers'], ['auditor', 'Auditors'], ['inactive', 'Inactive']].map(([k, l]) => (
              <button key={k} type="button" onClick={() => setRoleFilter(k)}
                className={`h-9 px-3 rounded-lg text-xs font-semibold border transition ${roleFilter === k ? 'bg-blue-600 text-white border-blue-600' : `${card} ${muted}`}`}>{l}</button>
            ))}
          </div>
          {isAdmin && <Button onClick={openNew} className="h-9"><Plus className="h-4 w-4 mr-1.5" />Add partner</Button>}
        </div>
        <div className="p-5">
          {loading ? (
            <div className="py-10 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
          ) : !shown.length ? (
            <EmptyState icon={Handshake} title={rows.length ? 'No partner matches' : 'No business partners yet'}
              hint={rows.length ? 'Clear the search or the filter.' : 'Add a referrer or auditor, or pick one in a client or lead form — names typed there are added here.'} />
          ) : (
            <div className="space-y-2">
              {shown.map((p) => (
                <div key={p.id} className={`flex flex-wrap items-center gap-3 border rounded-xl px-4 py-3 transition hover:shadow-sm ${card} ${p.active === false ? 'opacity-60' : ''}`}>
                  <button type="button" onClick={() => openDetail(p)} className="min-w-0 flex-1 text-left">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`text-sm font-semibold ${strong}`}>{p.name}</span>
                      {(p.roles || []).map((r) => <RoleChip key={r} role={r} small />)}
                      {p.active === false && <span className="text-[10px] font-bold px-1.5 py-px rounded bg-slate-100 text-slate-500">Inactive</span>}
                    </div>
                    <div className={`text-[11px] mt-0.5 flex flex-wrap gap-x-3 ${muted}`}>
                      {p.firm_name && <span><Briefcase className="inline h-3 w-3 mr-0.5" />{p.firm_name}</span>}
                      {p.phone && <span><Phone className="inline h-3 w-3 mr-0.5" />{p.phone}</span>}
                      {p.email && <span><Mail className="inline h-3 w-3 mr-0.5" />{p.email}</span>}
                      {p.membership_no && <span>M.No. {p.membership_no}</span>}
                      {p.firm_reg_no && <span>FRN {p.firm_reg_no}</span>}
                      {commissionText(p) && <span>{commissionText(p)}</span>}
                    </div>
                  </button>
                  <div className={`flex items-center gap-3 text-[11px] ${muted}`}>
                    {(p.roles || []).includes('referrer') && <span title="Clients referred"><b className={strong}>{p.usage?.clients_referred || 0}</b> clients · <b className={strong}>{p.usage?.leads_referred || 0}</b> leads</span>}
                    {(p.roles || []).includes('auditor') && <span title="Clients audited"><b className={strong}>{p.usage?.clients_audited || 0}</b> audited</span>}
                  </div>
                  {isAdmin && (
                    <div className="flex items-center gap-1">
                      <Button size="sm" variant="ghost" className="h-8" onClick={() => openEdit(p)}><Pencil className="h-3.5 w-3.5 mr-1" />Edit</Button>
                      <Button size="sm" variant="ghost" className="h-8 text-amber-700 hover:bg-amber-50" onClick={() => setActive(p, p.active === false)}>
                        {p.active === false ? 'Activate' : 'Hide'}
                      </Button>
                      <Button size="sm" variant="ghost" className="h-8 text-red-600 hover:bg-red-50" onClick={() => remove(p)} title="Delete (only when no record uses it)"><Trash2 className="h-3.5 w-3.5" /></Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <GuidanceNote icon={Handshake}>
        Names already used on clients and leads were brought in automatically. Anyone can add a new name from a client or
        lead form; an administrator fills in the details here. Renaming a partner renames it on every client, lead and invoice.
        Hide a partner to take it off the dropdowns without touching existing records.
      </GuidanceNote>

      {/* Add / edit */}
      <Dialog open={!!form} onOpenChange={(o) => !o && setForm(null)}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          {form && (
            <form onSubmit={save} className="space-y-4">
              <DialogHeader>
                <DialogTitle>{form.id ? `Edit ${form.name}` : 'Add business partner'}</DialogTitle>
                <DialogDescription>Shown in the Referred By and / or Auditor dropdowns across the app.</DialogDescription>
              </DialogHeader>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1 sm:col-span-2"><span className={lbl}>Name *</span>
                  <Input autoFocus value={form.name} maxLength={200} onChange={(e) => set('name', e.target.value)} placeholder="e.g. CA Suresh Shah" /></label>
                <div className="space-y-1 sm:col-span-2"><span className={lbl}>Role</span>
                  <div className="flex gap-2">
                    {Object.keys(ROLE_META).map((r) => (
                      <button key={r} type="button" onClick={() => toggleRole(r)}
                        className={`h-9 px-3 rounded-lg text-xs font-semibold border transition ${form.roles.includes(r) ? 'text-white' : `${card} ${muted}`}`}
                        style={form.roles.includes(r) ? { background: ROLE_META[r].color, borderColor: ROLE_META[r].color } : {}}>
                        {form.roles.includes(r) ? '✓ ' : ''}{ROLE_META[r].label}
                      </button>
                    ))}
                  </div>
                </div>
                <label className="space-y-1"><span className={lbl}>Firm name</span><Input value={form.firm_name} onChange={(e) => set('firm_name', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Contact person</span><Input value={form.contact_person} onChange={(e) => set('contact_person', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Phone</span><Input value={form.phone} onChange={(e) => set('phone', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>Email</span><Input type="email" value={form.email} onChange={(e) => set('email', e.target.value)} /></label>
                <label className="space-y-1 sm:col-span-2"><span className={lbl}>Address</span><Input value={form.address} onChange={(e) => set('address', e.target.value)} /></label>
                <label className="space-y-1"><span className={lbl}>City</span><Input value={form.city} onChange={(e) => set('city', e.target.value)} /></label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="space-y-1"><span className={lbl}>State</span><Input value={form.state} onChange={(e) => set('state', e.target.value)} /></label>
                  <label className="space-y-1"><span className={lbl}>PIN code</span><Input value={form.pincode} maxLength={6} onChange={(e) => set('pincode', e.target.value.replace(/\D/g, ''))} /></label>
                </div>
              </div>

              {form.roles.includes('auditor') && (
                <div className={`border rounded-xl p-3 space-y-3 ${isDark ? 'border-teal-900 bg-teal-950/20' : 'border-teal-200 bg-teal-50/40'}`}>
                  <div className="text-xs font-bold text-teal-700">Auditor credentials (filled into ROC Sphere)</div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <label className="space-y-1"><span className={lbl}>ICAI membership no.</span><Input value={form.membership_no} onChange={(e) => set('membership_no', e.target.value)} /></label>
                    <label className="space-y-1"><span className={lbl}>Firm reg. no. (FRN)</span><Input value={form.firm_reg_no} onChange={(e) => set('firm_reg_no', e.target.value.toUpperCase())} /></label>
                    <label className="space-y-1"><span className={lbl}>PAN</span><Input value={form.pan} maxLength={10} onChange={(e) => set('pan', e.target.value.toUpperCase())} /></label>
                  </div>
                </div>
              )}
              {form.roles.includes('referrer') && (
                <div className={`border rounded-xl p-3 space-y-3 ${isDark ? 'border-violet-900 bg-violet-950/20' : 'border-violet-200 bg-violet-50/40'}`}>
                  <div className="text-xs font-bold text-violet-700">Referral commission</div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="space-y-1"><span className={lbl}>Type</span>
                      <select value={form.commission_type} onChange={(e) => set('commission_type', e.target.value)}
                        className="flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
                        <option value="">No commission</option>
                        <option value="percent">Percentage of fees</option>
                        <option value="fixed">Fixed amount per client</option>
                      </select></label>
                    {form.commission_type && (
                      <label className="space-y-1"><span className={lbl}>{form.commission_type === 'percent' ? 'Percent (%)' : 'Amount (₹)'}</span>
                        <Input type="number" min="0" step="0.01" max={form.commission_type === 'percent' ? 100 : undefined}
                          value={form.commission_value} onChange={(e) => set('commission_value', e.target.value)} /></label>
                    )}
                  </div>
                </div>
              )}
              <label className="space-y-1 block"><span className={lbl}>Notes</span>
                <textarea value={form.notes} onChange={(e) => set('notes', e.target.value)} rows={2}
                  className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm" /></label>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => setForm(null)}><X className="h-4 w-4 mr-1" />Cancel</Button>
                <Button type="submit" disabled={saving}>{saving ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <UserCheck className="h-4 w-4 mr-1" />}Save</Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>

      {/* Clients and leads of a partner */}
      <Dialog open={!!detail} onOpenChange={(o) => !o && setDetail(null)}>
        <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
          {detail && (
            <div className="space-y-4">
              <DialogHeader>
                <DialogTitle className="flex flex-wrap items-center gap-2">{detail.name}{(detail.roles || []).map((r) => <RoleChip key={r} role={r} />)}</DialogTitle>
                <DialogDescription>{[detail.firm_name, detail.phone, detail.email, detail.city].filter(Boolean).join(' · ') || 'No contact details yet'}</DialogDescription>
              </DialogHeader>
              {detail.loading ? (
                <div className="py-8 flex justify-center"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
              ) : (
                [['Clients referred', detail.clients_referred, 'company_name'], ['Clients audited', detail.clients_audited, 'company_name'],
                  ['Leads referred', detail.leads_referred, 'company_name']]
                  .filter(([, list], i) => (i === 1 ? (detail.roles || []).includes('auditor') : (detail.roles || []).includes('referrer')) || (list || []).length)
                  .map(([title, list]) => (
                    <div key={title}>
                      <div className={`text-xs font-bold mb-2 ${strong}`}>{title} <span className={muted}>({(list || []).length})</span></div>
                      {(list || []).length ? (
                        <div className={`border rounded-xl divide-y ${card} ${isDark ? 'divide-slate-700' : 'divide-slate-100'}`}>
                          {list.map((c) => (
                            <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                              <span className={`font-medium ${strong}`}>{c.company_name || c.contact_name || '—'}</span>
                              <span className={`text-[11px] ${muted}`}>{[c.contact_name, c.city, c.phone, c.status].filter(Boolean).join(' · ')}</span>
                            </div>
                          ))}
                        </div>
                      ) : <div className={`text-xs ${muted}`}>None yet.</div>}
                    </div>
                  ))
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </PageShell>
  );
}
