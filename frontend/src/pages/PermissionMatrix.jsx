// Permission Matrix: canonical governance UI shared with Users permissions.
// PermissionMatrix.jsx — Admin → Permission Matrix.
// Uses the same Access Governance module tree as Users → Permissions and exposes
// the same six permission scopes: Modules, View, Operations, Edit, Cross-User, Clients.
// The admin page edits the same /users/{id}/permissions payload used by Users.jsx.

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Search, ShieldCheck, Users as UsersIcon, KeyRound, UserCog,
  Zap, Eye, Settings, Pencil, Briefcase, Layers, Fingerprint, FileText,
  Calendar, BarChart2, CheckCircle, Activity, Target, Star, User as UserIcon,
  Receipt, MessageSquare, MessageCircle, Shield, ArrowUpRight, Clock, Bell,
  Download, Trash2, XCircle, Inbox, MapPin, Edit, Check, X, Loader2,
} from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { Button } from '@/components/ui/button';
import api from '@/lib/api';
import { toast } from 'sonner';
import useDark from '@/hooks/useDark';
import {
  PageShell, PageBanner, StatRow, LoadingState, EmptyState, HUB_COLORS,
} from '@/components/ui/PageKit';
import AccessGovernancePanel, { GovCard } from '@/components/governance/AccessGovernancePanel';
import ActivityScopePicker, { ALL_PEOPLE } from '@/components/governance/ActivityScopePicker';
import { DEFAULT_ROLE_PERMISSIONS, PERMISSION_TEMPLATE_ROLES } from '@/lib/permissionTemplates';
import { GLOBAL_PERMS, OPS_PERMS, EDIT_PERMS, MODULE_PERM_KEYS } from '@/lib/permissionCatalog';
import { HIGH_RISK_FLAGS } from '@/lib/permissionGuidance';
import { currentDepartments } from '@/lib/departments';
import { roleLabel } from '@/lib/userIdentity';
import { fetchRoleTemplates } from '@/lib/roleTemplates';
import UserAvatar from '@/components/UserAvatar';
import RoleActionMatrix from '@/components/governance/RoleActionMatrix';

const SCOPE_LISTS = ['view_other_tasks', 'view_other_attendance', 'view_other_reports', 'view_other_todos', 'view_other_activity', 'view_other_visits'];
const OFFICE_FLAGS = ['can_view_all_tasks', 'can_view_all_clients', 'can_view_all_leads'];
const SCOPE_FLAGS = new Set(OFFICE_FLAGS);
const deriveScope = (p) => (p?.can_view_all_tasks === true ? 'office' : SCOPE_LISTS.some((k) => (p?.[k] || []).length) ? 'team' : 'self');

const TXT = { overflowWrap: 'break-word', wordBreak: 'normal' };
const PERMISSION_ICON_MAP = {
  Layers, Briefcase, Fingerprint, FileText, Calendar, BarChart2, CheckCircle,
  Activity, Target, UsersIcon, Eye, Star, UserIcon, ShieldCheck, Receipt,
  MessageSquare, MessageCircle, ArrowUpRight, Clock, Edit, Bell, Download,
  Settings, Trash2, XCircle, Inbox, MapPin, Pencil, Zap,
};

const initialOf = (u) => (u.full_name || u.email || '?').trim().charAt(0).toUpperCase();

function PermToggleRow({ item, permissions, setPermissions, disabled }) {
  const Icon = PERMISSION_ICON_MAP[item.icon] || FileText;
  const enabled = permissions?.[item.key] === true;
  return (
    <div className="flex items-start gap-3 p-3 border border-slate-200 dark:border-slate-700 rounded-xl bg-white dark:bg-slate-800/60">
      <Checkbox
        checked={enabled}
        disabled={disabled}
        onCheckedChange={(checked) => setPermissions((prev) => ({ ...prev, [item.key]: !!checked }))}
        className="mt-0.5 h-[18px] w-[18px]"
        aria-label={item.label}
      />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <Icon className="h-4 w-4 text-[#1F6FB2] shrink-0" />
          <span style={TXT} className="text-sm font-semibold text-slate-800 dark:text-slate-100">{item.label}</span>
          {enabled && <span className="px-2 py-0.5 text-[10px] font-bold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">Enabled</span>}
        </div>
        <p style={TXT} className="text-[11px] mt-1 text-slate-500 dark:text-slate-400">{item.desc}</p>
      </div>
    </div>
  );
}

function SectionHeader({ icon: Icon, title, color, count }) {
  return (
    <div className="flex items-center justify-between gap-3 mb-3">
      <div className="flex items-center gap-2">
        <span className="w-8 h-8 rounded-lg flex items-center justify-center" style={{ background: `${color}18` }}>
          <Icon className="h-4 w-4" style={{ color }} />
        </span>
        <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100">{title}</h3>
      </div>
      {count !== undefined && <span className="text-xs font-bold text-slate-400">{count} enabled</span>}
    </div>
  );
}

function CrossUserTab({ permissions, users, selectedUserId, setPermissions, isDark, disabled }) {
  const sections = [
    { key: 'view_other_tasks', label: 'Tasks', icon: Layers },
    { key: 'view_other_attendance', label: 'Attendance', icon: Clock },
    { key: 'view_other_reports', label: 'Reports', icon: BarChart2 },
    { key: 'view_other_todos', label: 'Todos', icon: CheckCircle },
    { key: 'view_other_activity', label: 'Activity', icon: Activity },
    { key: 'view_other_visits', label: 'Visits', icon: MapPin },
  ];
  return (
    <div className="space-y-4">
      <SectionHeader icon={UsersIcon} title="Cross-User Data Access" color={HUB_COLORS.emeraldGreen} />
      <p className="text-sm text-slate-500 dark:text-slate-400">Select users whose data this user can view. Cross-visibility is explicit — only selected users will be visible.</p>
      {sections.map((section) => {
        const Icon = section.icon;
        const selected = permissions?.[section.key] || [];
        if (section.key === 'view_other_activity') {
          const everyone = selected.includes(ALL_PEOPLE);
          return (
            <GovCard key={section.key} icon={Icon} title="Activity Tracker" badge={everyone ? 'All' : selected.length} color={HUB_COLORS.emeraldGreen}>
              <div className="p-3">
                <ActivityScopePicker compact value={selected} users={users} excludeId={selectedUserId} disabled={disabled}
                  onChange={(list) => setPermissions((prev) => ({ ...prev, view_other_activity: list }))} />
              </div>
            </GovCard>
          );
        }
        return (
          <GovCard key={section.key} icon={Icon} title={section.label} badge={selected.length} color={HUB_COLORS.emeraldGreen}>
            <div className="p-3 flex flex-wrap gap-2">
              {users.filter((u) => u.id !== selectedUserId).map((u) => {
                const active = selected.includes(u.id);
                return (
                  <button key={u.id} type="button" disabled={disabled}
                    onClick={() => setPermissions((prev) => ({ ...prev, [section.key]: active ? selected.filter((id) => id !== u.id) : [...selected, u.id] }))}
                    className="px-3 py-2 text-xs font-semibold border rounded-xl transition-all disabled:opacity-50"
                    style={active ? { background: HUB_COLORS.emeraldGreen, color: '#fff', borderColor: HUB_COLORS.emeraldGreen } : isDark ? { background: '#1e293b', color: '#94a3b8', borderColor: '#334155' } : { background: '#f8fafc', color: '#475569', borderColor: '#e2e8f0' }}>
                    {active ? '✓ ' : ''}{u.full_name || u.email}
                  </button>
                );
              })}
            </div>
          </GovCard>
        );
      })}
    </div>
  );
}

function ClientsTab({ permissions, clients, setPermissions, search, setSearch, disabled }) {
  const assigned = permissions?.assigned_clients || [];
  const q = search.trim().toLowerCase();
  const filtered = clients.filter((c) => !q || `${c.company_name || ''} ${c.phone || ''} ${c.email || ''}`.toLowerCase().includes(q));
  const allSelected = filtered.length > 0 && filtered.every((c) => assigned.includes(c.id));
  const toggleAll = () => setPermissions((prev) => {
    const current = prev.assigned_clients || [];
    if (allSelected) {
      const remove = new Set(filtered.map((c) => c.id));
      return { ...prev, assigned_clients: current.filter((id) => !remove.has(id)) };
    }
    return { ...prev, assigned_clients: [...new Set([...current, ...filtered.map((c) => c.id)])] };
  });
  return (
    <div className="space-y-4">
      <SectionHeader icon={Briefcase} title="Client Portfolio" color="#0F766E" count={assigned.length} />
      <div className="flex flex-wrap items-center gap-2">
        <Input placeholder="Search clients…" value={search} onChange={(e) => setSearch(e.target.value)} className="flex-1 min-w-[220px]" />
        <Button type="button" variant="outline" onClick={toggleAll} disabled={disabled || !filtered.length}>
          {allSelected ? <><X className="h-3.5 w-3.5" /> Deselect filtered</> : <><Check className="h-3.5 w-3.5" /> Select filtered</>}
        </Button>
        {assigned.length > 0 && <Button type="button" variant="outline" onClick={() => setPermissions((p) => ({ ...p, assigned_clients: [] }))} disabled={disabled}>Clear All</Button>}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
        {filtered.map((client) => {
          const active = assigned.includes(client.id);
          return (
            <button key={client.id} type="button" disabled={disabled}
              onClick={() => setPermissions((prev) => ({ ...prev, assigned_clients: active ? (prev.assigned_clients || []).filter((id) => id !== client.id) : [...new Set([...(prev.assigned_clients || []), client.id])] }))}
              className={`text-left p-3 border rounded-xl transition-all ${active ? 'border-teal-400 bg-teal-50 dark:bg-teal-950/20' : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/60'} disabled:opacity-50`}>
              <div className="flex items-center gap-2">
                <Checkbox checked={active} readOnly className="h-[18px] w-[18px]" />
                <span style={TXT} className="text-sm font-semibold text-slate-800 dark:text-slate-100 truncate">{client.company_name || client.name || client.email || 'Unnamed client'}</span>
              </div>
              <p className="text-[11px] text-slate-400 mt-1 ml-6">{client.client_type || 'Client'}</p>
            </button>
          );
        })}
        {!filtered.length && <p className="text-sm text-slate-400 py-6 text-center col-span-full">No clients match the search.</p>}
      </div>
    </div>
  );
}

export default function PermissionMatrix() {
  const isDark = useDark();
  const [users, setUsers] = useState([]);
  const [clients, setClients] = useState([]);
  const [selectedUserId, setSelectedUserId] = useState(null);
  const [search, setSearch] = useState('');
  const [clientSearch, setClientSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [permissionsLoading, setPermissionsLoading] = useState(false);
  const [permissions, setPermissions] = useState({});
  const [baseline, setBaseline] = useState({});
  const [activePermTab, setActivePermTab] = useState('open');
  const [saving, setSaving] = useState(false);
  const [roleTemplates, setRoleTemplates] = useState([]);
  const [surface, setSurface] = useState([]);
  const [scopeMode, setScopeMode] = useState(null);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  useEffect(() => { api.get('/role-admin/permission-surface').then(({ data }) => setSurface(data?.modules || data || [])).catch(() => {}); }, []);
  useEffect(() => { fetchRoleTemplates().then(setRoleTemplates); }, []);

  // Refs for the six always-visible governance sections. These power the
  // "Quick Reset" row's tab strip below as an in-page jump-to nav — every
  // section stays rendered on screen at once (no tab hides a category); the
  // buttons just scroll the already-visible section into view.
  useEffect(() => {
    (async () => {
      try {
        const [{ data: userData }, { data: clientData }] = await Promise.all([
          api.get('/users'),
          api.get('/clients'),
        ]);
        const list = Array.isArray(userData) ? userData : userData?.users || [];
        setUsers(list);
        setClients(Array.isArray(clientData) ? clientData : clientData?.data || []);
        if (list.length) setSelectedUserId(list[0].id);
      } catch {
        // Keep user loading resilient if clients endpoint is unavailable.
        try {
          const { data } = await api.get('/users');
          const list = Array.isArray(data) ? data : data?.users || [];
          setUsers(list);
          if (list.length) setSelectedUserId(list[0].id);
        } catch {
          toast.error('Could not load users');
        }
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    if (!selectedUserId) return;
    let alive = true;
    setPermissionsLoading(true);
    (async () => {
      try {
        const { data } = await api.get(`/users/${selectedUserId}/permissions`);
        if (!alive) return;
        const next = data || {};
        setPermissions(next);
        setBaseline(next);
        setScopeMode(null);
      } catch {
        if (alive) toast.error('Could not load this user\'s permissions');
      } finally {
        if (alive) setPermissionsLoading(false);
      }
    })();
    return () => { alive = false; };
  }, [selectedUserId]);

  const selectedUser = users.find((u) => u.id === selectedUserId);
  const isAdminUser = (selectedUser?.role || '').toLowerCase() === 'admin';

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return users;
    return users.filter((u) => `${u.full_name || ''} ${u.email || ''}`.toLowerCase().includes(q));
  }, [users, search]);

  const adminCount = users.filter((u) => (u.role || '').toLowerCase() === 'admin').length;
  const editingName = selectedUser ? (selectedUser.full_name || selectedUser.email) : '—';

  const changes = useMemo(() => {
    const keys = new Set([...Object.keys(permissions || {}), ...Object.keys(baseline || {})]);
    let count = 0;
    keys.forEach((key) => {
      const a = permissions?.[key];
      const b = baseline?.[key];
      if (Array.isArray(a) || Array.isArray(b)) {
        const aa = Array.isArray(a) ? [...a].sort() : [];
        const bb = Array.isArray(b) ? [...b].sort() : [];
        if (JSON.stringify(aa) !== JSON.stringify(bb)) count += 1;
      } else if ((a ?? false) !== (b ?? false)) count += 1;
    });
    return count;
  }, [permissions, baseline]);

  const handleSave = async () => {
    if (!selectedUserId || saving) return;
    setSaving(true);
    try {
      await api.put(`/users/${selectedUserId}/permissions`, permissions);
      setBaseline(permissions);
      toast.success('Permissions updated');
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not save permissions');
    } finally {
      setSaving(false);
    }
  };

  const isEditingDisabled = false;

  const applyPermissionTemplate = (key) => {
    const t = roleTemplates.find((r) => r.key === key);
    const template = t?.permissions || DEFAULT_ROLE_PERMISSIONS?.[key] || {};
    setPermissions({ ...template });
    toast.info(`Started from the ${t?.label || key} template — press Save permissions to apply`);
  };

  const matrix = permissions?.governance_matrix || {};
  const setMatrix = (fn) => setPermissions((prev) => {
    const cur = prev?.governance_matrix || {};
    return { ...prev, governance_matrix: typeof fn === 'function' ? fn(cur) : fn };
  });

  const pageStats = useMemo(() => {
    const pages = (Array.isArray(surface) ? surface : []).flatMap((m) => m.pages || []);
    return { on: pages.filter((pg) => permissions?.[pg.flag]).length, total: pages.length };
  }, [surface, permissions]);
  const risky = useMemo(() => [...HIGH_RISK_FLAGS].filter((f) => permissions?.[f] === true), [permissions]);

  const mode = scopeMode || deriveScope(permissions);
  const teamIds = permissions?.view_other_tasks || [];
  const chooseScope = (next) => {
    setScopeMode(next);
    setPermissions((prev) => {
      const out = { ...prev };
      OFFICE_FLAGS.forEach((f) => { out[f] = next === 'office'; });
      if (next === 'self') SCOPE_LISTS.forEach((k) => { out[k] = []; });
      return out;
    });
  };
  const toggleTeamPerson = (id) => setPermissions((prev) => {
    const has = (prev.view_other_tasks || []).includes(id);
    const out = { ...prev };
    SCOPE_LISTS.forEach((k) => {
      const cur = Array.isArray(prev[k]) ? prev[k] : [];
      out[k] = has ? cur.filter((x) => x !== id) : [...new Set([...cur, id])];
    });
    return out;
  });

  const deptLabels = (selectedUser?.departments || []).map((d) => currentDepartments().label(d)).filter(Boolean);
  const otherPerms = [...GLOBAL_PERMS.filter((i) => !SCOPE_FLAGS.has(i.key)), ...OPS_PERMS, ...EDIT_PERMS];
  const SCOPES = [
    { id: 'self', title: 'Self view', text: 'Only what is assigned to or created by them' },
    { id: 'team', title: 'Team view', text: 'Own work plus the people you pick (cross view)' },
    { id: 'office', title: 'Full office view', text: 'All tasks, clients and leads of the company' },
  ];

  return (
    <PageShell>
      <PageBanner icon={ShieldCheck} eyebrow="Admin" title="Permission Governance" subtitle="Pick a person, tick what they can do. Everything else is optional." />

      {loading ? (
        <LoadingState label="Loading permission matrix…" />
      ) : (
        <div className="grid grid-cols-1 gap-4 pb-20 min-w-0 items-start ">
          <div className="min-w-0 space-y-4">
            {!selectedUserId ? (
              <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"><EmptyState icon={KeyRound} title="Pick a person" hint="Select someone on the left to review and change what they can reach." /></div>
            ) : permissionsLoading ? (
              <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"><LoadingState label="Loading permissions…" /></div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3 border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
                  <div className="flex items-center gap-3 min-w-0">
                    {selectedUser ? <UserAvatar user={selectedUser} size={48} /> : <span className="h-12 w-12 bg-[#0f2a5c]" />}
                    <div className="min-w-0">
                      <div className="relative">
                        <button type="button" onClick={() => setPickerOpen((v) => !v)} aria-expanded={pickerOpen} aria-label="Choose person"
                          className="flex min-w-[260px] items-center justify-between gap-3 border border-[#0f2a5c] bg-white px-3 py-1.5 text-left text-base font-bold dark:bg-slate-900">
                          <span className="truncate">{editingName}</span><span className="text-xs">▾</span>
                        </button>
                        {pickerOpen && (
                          <div className="absolute left-0 top-full z-30 mt-1 w-[340px] border border-slate-300 bg-white shadow-xl dark:border-slate-600 dark:bg-slate-900">
                            <div className="relative border-b border-slate-100 p-2 dark:border-slate-800">
                              <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                              <Input autoFocus className="pl-8" placeholder="Search people…" value={search} onChange={(e) => setSearch(e.target.value)} />
                            </div>
                            <div className="max-h-[320px] overflow-y-auto">
                              {filteredUsers.length === 0 && <p className="py-5 text-center text-xs text-slate-400">No one matches &ldquo;{search}&rdquo;.</p>}
                              {filteredUsers.map((u) => (
                                <button key={u.id} type="button" onClick={() => { setSelectedUserId(u.id); setPickerOpen(false); setSearch(''); }}
                                  className={`flex w-full items-center gap-3 border-l-[3px] px-3 py-2 text-left ${u.id === selectedUserId ? 'border-[#0f2a5c] bg-blue-50/70 dark:bg-slate-800' : 'border-transparent hover:bg-slate-50 dark:hover:bg-slate-800/60'}`}>
                                  <UserAvatar user={u} size={28} />
                                  <span className="min-w-0 flex-1 truncate text-sm font-semibold">{u.full_name || u.email}</span>
                                  <span className="shrink-0 text-[11px] capitalize text-slate-400">{roleLabel(u)}</span>
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="text-xs text-slate-500">
                        {selectedUser ? roleLabel(selectedUser) : ''}{deptLabels.length ? ` · ${deptLabels.join(', ')}` : ''}
                        {pageStats.total > 0 && <> · <b className="text-emerald-700">{pageStats.on} of {pageStats.total} pages on</b></>}
                        {' · '}{risky.length === 0 ? <b className="text-emerald-700">No high-risk access</b> : <b className="text-amber-700">{risky.length} high-risk on</b>}
                      </div>
                    </div>
                  </div>
                  <label className="flex items-center gap-2 text-xs text-slate-500">
                    Copy from template
                    <select value="" onChange={(e) => { if (e.target.value) applyPermissionTemplate(e.target.value); }}
                      className="border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
                      <option value="">Choose…</option>
                      {(roleTemplates.length ? roleTemplates : PERMISSION_TEMPLATE_ROLES.map((k) => ({ key: k, label: k.charAt(0).toUpperCase() + k.slice(1) }))).map((r) => <option key={r.key} value={r.key}>{r.label} template</option>)}
                    </select>
                  </label>
                </div>

                <section className="space-y-2">
                  <div><h3 className="text-sm font-bold">1 · Pages and actions</h3><p className="text-xs text-slate-500">Switch a page on, then tick what this person can do on it.</p></div>
                  {surface.length ? (
                    <RoleActionMatrix surface={surface} perms={permissions} setPerms={setPermissions} matrix={matrix} setMatrix={setMatrix} />
                  ) : <LoadingState label="Loading pages…" />}
                </section>

                <section className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900" data-testid="scope-card">
                  <div className="border-b border-slate-200 p-4 dark:border-slate-700"><h3 className="text-sm font-bold">2 · Whose data can they see?</h3><p className="text-xs text-slate-500">Applies to tasks, clients and leads, plus attendance, reports, todos, activity and visits.</p></div>
                  <div className="grid gap-3 p-4 md:grid-cols-3">
                    {SCOPES.map((o) => (
                      <button key={o.id} type="button" onClick={() => chooseScope(o.id)} aria-pressed={mode === o.id}
                        className={`border p-3 text-left ${mode === o.id ? 'border-[#0f2a5c] bg-blue-50/70 dark:bg-slate-800' : 'border-slate-300 hover:bg-slate-50 dark:border-slate-600'}`}>
                        <span className="flex items-center gap-2 text-sm font-semibold"><span className={`flex h-4 w-4 items-center justify-center border-[1.5px] ${mode === o.id ? 'border-[#0f2a5c] bg-[#0f2a5c] text-white' : 'border-slate-300'}`}>{mode === o.id && <Check className="h-3 w-3" />}</span>{o.title}</span>
                        <span className="mt-1 block text-[11px] text-slate-500">{o.text}</span>
                      </button>
                    ))}
                  </div>
                  {mode === 'team' && (
                    <div className="border-t border-slate-100 p-4 dark:border-slate-800">
                      <div className="mb-2 text-xs font-semibold text-slate-600">Whose work can {selectedUser?.full_name || 'they'} see? <span className="font-normal text-slate-400">· {teamIds.length} picked</span></div>
                      <div className="flex flex-wrap gap-2">
                        {users.filter((u) => u.id !== selectedUserId).map((u) => {
                          const active = teamIds.includes(u.id);
                          return (
                            <button key={u.id} type="button" onClick={() => toggleTeamPerson(u.id)} aria-pressed={active}
                              className={`border px-3 py-1.5 text-xs font-semibold ${active ? 'border-[#0f2a5c] bg-[#0f2a5c] text-white' : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'}`}>
                              {active ? '✓ ' : ''}{u.full_name || u.email}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </section>

                <section className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
                  <button type="button" onClick={() => setAdvancedOpen((v) => !v)} aria-expanded={advancedOpen} className="flex w-full items-center justify-between p-4 text-left">
                    <span><span className="block text-sm font-bold">{advancedOpen ? '▾' : '▸'} Advanced</span><span className="block text-xs text-slate-500">Fine-tune cross view per data type, pick specific clients, approvals, assigning and other options</span></span>
                    <span className="border border-slate-300 px-3 py-1 text-xs font-semibold">{advancedOpen ? 'Hide' : 'Show'}</span>
                  </button>
                  {advancedOpen && (
                    <div className="space-y-5 border-t border-slate-200 p-4 dark:border-slate-700">
                      <div>
                        <SectionHeader icon={UsersIcon} title="Cross view, per data type" color={HUB_COLORS.emeraldGreen} />
                        <CrossUserTab permissions={permissions} users={users} selectedUserId={selectedUserId} setPermissions={setPermissions} isDark={isDark} disabled={false} />
                      </div>
                      <div>
                        <SectionHeader icon={Briefcase} title="Specific clients" color="#0F766E" count={(permissions?.assigned_clients || []).length} />
                        <ClientsTab permissions={permissions} clients={clients} setPermissions={setPermissions} search={clientSearch} setSearch={setClientSearch} disabled={false} />
                      </div>
                      <div>
                        <SectionHeader icon={Settings} title="Other options" color="#7C3AED" count={otherPerms.filter((i) => permissions[i.key]).length} />
                        <div className="grid gap-2 lg:grid-cols-2">{otherPerms.map((item) => <PermToggleRow key={item.key} item={item} permissions={permissions} setPermissions={setPermissions} disabled={false} />)}</div>
                      </div>
                    </div>
                  )}
                </section>
              </>
            )}
          </div>
        </div>
      )}

      {changes > 0 && selectedUserId && (
        <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 bg-[#0f2a5c] px-5 py-3 text-white shadow-xl">
          <div className="text-sm"><b>{changes} unsaved change{changes === 1 ? '' : 's'}</b><span className="ml-2 opacity-75">for {editingName}</span></div>
          <div className="flex gap-2">
            <button type="button" onClick={() => { setPermissions(baseline); setScopeMode(null); }} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10">Discard</button>
            <button type="button" onClick={handleSave} disabled={saving} className="border px-4 py-1.5 text-sm font-semibold text-white disabled:opacity-60">{saving ? 'Saving…' : 'Save permissions'}</button>
          </div>
        </div>
      )}
    </PageShell>
  );
}
