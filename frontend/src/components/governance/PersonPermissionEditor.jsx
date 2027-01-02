// PersonPermissionEditor — the one editor for a single person's access, used by Permission Governance and by
// the permission window on Users. It is laid out like Admin > Roles (pages and actions, then data reach), says
// where the person differs from their role, and keeps the person-only choices under "Advanced".
import React, { useState } from 'react';
import {
  Users as UsersIcon, Zap, Eye, Settings, Pencil, Briefcase, Layers, Fingerprint, FileText,
  Calendar, BarChart2, CheckCircle, Activity, Target, Star, User as UserIcon, ShieldCheck,
  Receipt, MessageSquare, MessageCircle, ArrowUpRight, Clock, Bell,
  Download, Trash2, XCircle, Inbox, MapPin, Edit, Check, X,
} from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import useDark from '@/hooks/useDark';
import { LoadingState, HUB_COLORS } from '@/components/ui/PageKit';
import { GovCard } from '@/components/governance/GovCard';
import ActivityScopePicker, { ALL_PEOPLE } from '@/components/governance/ActivityScopePicker';
import ComplianceDepartmentsPicker from '@/components/governance/ComplianceDepartmentsPicker';
import RoleActionMatrix from '@/components/governance/RoleActionMatrix';
import DataScopeTable from '@/components/governance/DataScopeTable';
import { GLOBAL_PERMS, OPS_PERMS, EDIT_PERMS } from '@/lib/permissionCatalog';
import { applyRole, roleDifferences } from '@/lib/roleTemplates';

// shown in the reach table instead
const SCOPE_FLAGS = new Set(['can_view_all_tasks', 'can_view_all_clients', 'can_view_all_leads']);

const TXT = { overflowWrap: 'break-word', wordBreak: 'normal' };
const PERMISSION_ICON_MAP = {
  Layers, Briefcase, Fingerprint, FileText, Calendar, BarChart2, CheckCircle,
  Activity, Target, UsersIcon, Eye, Star, UserIcon, ShieldCheck, Receipt,
  MessageSquare, MessageCircle, ArrowUpRight, Clock, Edit, Bell, Download,
  Settings, Trash2, XCircle, Inbox, MapPin, Pencil, Zap,
};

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

function RoleBar({ permissions, setPermissions, surface, grants, roleKey, isAdminUser, disabled }) {
  const [open, setOpen] = useState(false);
  const own = grants.find((g) => g.key === roleKey);
  if (isAdminUser) {
    return <div className="border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-300">{roleKey === 'super_admin' ? 'The Super Admin is the licence owner. These rights cannot be edited.' : 'An Admin’s access follows their Admin role. The Super Admin changes it on the Roles tab, for all Admins with that role.'}</div>;
  }
  if (!grants.length || !surface.length) return null;
  const take = (grant) => {
    setPermissions((prev) => applyRole(prev, grant));
    toast.info(`Set to the ${grant.label} role. Press Save to keep it.`);
  };
  const diff = roleDifferences(permissions, own, surface);
  const count = diff.pages.length + diff.actions.length + diff.reach.length;
  const summary = [
    diff.pages.length && `${diff.pages.length} page${diff.pages.length === 1 ? '' : 's'} on or off`,
    diff.actions.length && `ticks on ${diff.actions.length} page${diff.actions.length === 1 ? '' : 's'}`,
    diff.reach.length && `data reach (${diff.reach.length})`,
  ].filter(Boolean).join(', ');
  return (
    <div className={`border px-4 py-3 text-sm ${count ? 'border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200' : 'border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200'}`} data-testid="role-match">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          {!own && <b>This person’s role is not on Admin &rsaquo; Roles.</b>}
          {own && !count && <><b>Matches the {own.label} role.</b> Pages, ticks and data reach are the same as on Admin &rsaquo; Roles.</>}
          {own && count > 0 && <><b>Differs from the {own.label} role:</b> {summary}. <button type="button" className="underline" onClick={() => setOpen((v) => !v)}>{open ? 'Hide list' : 'Show list'}</button></>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {own && count > 0 && !disabled && <button type="button" onClick={() => take(own)} className="border border-[#0f2a5c] bg-[#0f2a5c] px-3 py-1.5 text-xs font-semibold text-white">Set to {own.label} role</button>}
          {!disabled && (
            <select value="" aria-label="Copy from another role" onChange={(e) => { const g = grants.find((x) => x.key === e.target.value); if (g) take(g); }}
              className="border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
              <option value="">Copy from role…</option>
              {grants.filter((g) => g.key !== 'super_admin').map((g) => <option key={g.key} value={g.key}>{g.label}</option>)}
            </select>
          )}
        </div>
      </div>
      {open && count > 0 && (
        <ul className="mt-2 grid gap-x-6 text-xs sm:grid-cols-2">
          {diff.pages.map((t) => <li key={`p-${t}`}>Page — {t}</li>)}
          {diff.actions.map((t) => <li key={`a-${t}`}>Ticks — {t}</li>)}
          {diff.reach.map((t) => <li key={`r-${t}`}>Data reach — {t}</li>)}
        </ul>
      )}
    </div>
  );
}

export default function PersonPermissionEditor({ permissions, setPermissions, surface, grants, users, clients, userId, roleKey, name, isAdminUser = false, disabled = false }) {
  const isDark = useDark();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [clientSearch, setClientSearch] = useState('');
  const matrix = permissions?.governance_matrix || {};
  const setMatrix = (fn) => setPermissions((prev) => {
    const cur = prev?.governance_matrix || {};
    return { ...prev, governance_matrix: typeof fn === 'function' ? fn(cur) : fn };
  });
  const setScopeMap = (fn) => setPermissions((prev) => ({ ...prev, data_scope: typeof fn === 'function' ? fn(prev?.data_scope || {}) : fn }));
  const otherPerms = [...GLOBAL_PERMS.filter((i) => !SCOPE_FLAGS.has(i.key)), ...OPS_PERMS, ...EDIT_PERMS];

  return (
    <div className="space-y-4 min-w-0">
      <RoleBar permissions={permissions} setPermissions={setPermissions} surface={surface} grants={grants} roleKey={roleKey} isAdminUser={isAdminUser} disabled={disabled} />

      <section className="space-y-2">
        <div><h3 className="text-sm font-bold">1 · Pages and actions</h3><p className="text-xs text-slate-500">Switch a page on, then tick what this person can do on it.</p></div>
        {surface.length ? (
          <RoleActionMatrix surface={surface} perms={permissions} setPerms={setPermissions} matrix={matrix} setMatrix={setMatrix} disabled={disabled} />
        ) : <LoadingState label="Loading pages…" />}
      </section>

      <DataScopeTable title="2 · Whose data can they see and change?" perms={permissions} setPerms={setPermissions} scope={permissions?.data_scope || {}} setScope={setScopeMap} users={users} selectedUserId={userId} allowPeople name={name} disabled={disabled} />

      {permissions?.can_view_compliance === true && (
        <section className="space-y-2">
          <div><h3 className="text-sm font-bold">3 · Compliance Tracker: which departments can they see?</h3><p className="text-xs text-slate-500">Each person sees their own department. Tick another department to approve it for this person.</p></div>
          <div className="border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
            {isAdminUser ? <p className="text-xs text-slate-500">An Admin sees every department.</p> : (
              <ComplianceDepartmentsPicker value={permissions?.view_compliance_departments} departments={users.find((u) => u.id === userId)?.departments} name={name} disabled={disabled}
                onChange={(list) => setPermissions((prev) => ({ ...prev, view_compliance_departments: list }))} />
            )}
          </div>
        </section>
      )}

      <section className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <button type="button" onClick={() => setAdvancedOpen((v) => !v)} aria-expanded={advancedOpen} className="flex w-full items-center justify-between p-4 text-left">
          <span><span className="block text-sm font-bold">{advancedOpen ? '▾' : '▸'} Advanced — for this person only</span><span className="block text-xs text-slate-500">Cross view per data type, specific clients, approvals, assigning and other options. A role does not change these.</span></span>
          <span className="border border-slate-300 px-3 py-1 text-xs font-semibold">{advancedOpen ? 'Hide' : 'Show'}</span>
        </button>
        {advancedOpen && (
          <div className="space-y-5 border-t border-slate-200 p-4 dark:border-slate-700">
            <div>
              <SectionHeader icon={UsersIcon} title="Cross view, per data type" color={HUB_COLORS.emeraldGreen} />
              <CrossUserTab permissions={permissions} users={users} selectedUserId={userId} setPermissions={setPermissions} isDark={isDark} disabled={disabled} />
            </div>
            <div>
              <SectionHeader icon={Briefcase} title="Specific clients" color="#0F766E" count={(permissions?.assigned_clients || []).length} />
              <ClientsTab permissions={permissions} clients={clients} setPermissions={setPermissions} search={clientSearch} setSearch={setClientSearch} disabled={disabled} />
            </div>
            <div>
              <SectionHeader icon={Settings} title="Other options" color="#7C3AED" count={otherPerms.filter((i) => permissions?.[i.key]).length} />
              <div className="grid gap-2 lg:grid-cols-2">{otherPerms.map((item) => <PermToggleRow key={item.key} item={item} permissions={permissions} setPermissions={setPermissions} disabled={disabled} />)}</div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
