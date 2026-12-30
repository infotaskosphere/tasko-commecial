// Roles.jsx — "Admin › Roles" control room.
//
// Two tabs, all powered by backend/roles_admin.py (/api/role-admin/*):
//   Roles        — every role (built-in + custom), create / edit / clone / delete.
//   Permissions  — editable Module → Page permission governance.
//   (People are managed on the separate Admin › Users page: /admin/users.)
//
// Admin role remains full-access and its permissions are intentionally protected
// by the backend. All other roles can be edited and saved.

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Plus, Trash2, Loader2, Search, ShieldCheck, Users as UsersIcon, Save,
  RotateCcw, Copy, UserPlus, Check, X, Fingerprint, Layers, Pencil, Lock,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import api from '@/lib/api';
import RoleActionMatrix from '@/components/governance/RoleActionMatrix';
import DataScopeTable from '@/components/governance/DataScopeTable';
import { toast } from 'sonner';
import {
  PageShell, PageBanner, StatRow, SectionCard, EmptyState, LoadingState, HUB_COLORS,
} from '@/components/ui/PageKit';
import { pageCount } from '@/lib/roleTemplates';

const TABS = [
  { key: 'roles', label: 'Roles', icon: Fingerprint },
  { key: 'permissions', label: 'Permissions', icon: ShieldCheck },
];

function Toggle({ checked, disabled, onChange, label }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`roles-toggle-switch ${checked ? 'is-checked' : ''} ${disabled ? 'is-disabled' : ''}`}
      aria-pressed={checked}
      aria-label={label || (checked ? 'Disable permission' : 'Enable permission')}
    >
      <span className="roles-toggle-knob" />
    </button>
  );
}

export default function Roles() {
  const [tab, setTab] = useState('roles');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [roles, setRoles] = useState([]);
  const [surface, setSurface] = useState([]);
  const [users, setUsers] = useState([]);
  const [selectedKey, setSelectedKey] = useState('manager');
  const [draftPerms, setDraftPerms] = useState({});
  const [draftMatrix, setDraftMatrix] = useState({});
  const [draftScope, setDraftScope] = useState({});
  const [userSearch, setUserSearch] = useState('');
  const [addingRole, setAddingRole] = useState(false);
  const [editingRole, setEditingRole] = useState(null);
  const [roleEdit, setRoleEdit] = useState({ label: '', description: '' });
  const [newRole, setNewRole] = useState({ label: '', description: '', base_role: 'staff', clone_from: 'staff' });
  const [addingUser, setAddingUser] = useState(false);
  const [newUser, setNewUser] = useState({ full_name: '', email: '', password: '', role_key: 'staff', phone: '' });

  const selected = useMemo(() => roles.find((r) => r.key === selectedKey) || null, [roles, selectedKey]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [r, s, u] = await Promise.all([
        api.get('/role-admin/roles'),
        api.get('/role-admin/permission-surface'),
        api.get('/role-admin/users'),
      ]);
      setRoles(Array.isArray(r.data) ? r.data : []);
      setSurface(Array.isArray(s.data) ? s.data : []);
      setUsers(Array.isArray(u.data) ? u.data : []);
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not load roles');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { setDraftPerms(selected ? { ...selected.permissions } : {}); setDraftMatrix(selected ? { ...(selected.governance_matrix || {}) } : {}); setDraftScope(selected ? { ...(selected.data_scope || {}) } : {}); }, [selected]);

  const dirty = useMemo(
    () => !!selected && (
      Object.keys(draftPerms).some((k) => !!draftPerms[k] !== !!selected.permissions[k])
      || JSON.stringify(draftMatrix) !== JSON.stringify(selected.governance_matrix || {})
      || JSON.stringify(draftScope) !== JSON.stringify(selected.data_scope || {})
    ),
    [draftPerms, draftMatrix, draftScope, selected],
  );
  const changeCount = useMemo(() => {
    if (!selected) return 0;
    const flags = Object.keys(draftPerms).filter((k) => !!draftPerms[k] !== !!selected.permissions[k]).length;
    const base = selected.governance_matrix || {};
    const keys = new Set([...Object.keys(base), ...Object.keys(draftMatrix)]);
    let rows = 0;
    keys.forEach((k) => { if (JSON.stringify(base[k] || null) !== JSON.stringify(draftMatrix[k] || null)) rows += 1; });
    const baseScope = selected.data_scope || {};
    const scopeRows = ['view', 'create', 'edit', 'delete'].filter((a) => (draftScope[a] || null) !== (baseScope[a] || null)).length;
    return flags + rows + scopeRows;
  }, [draftPerms, draftMatrix, draftScope, selected]);
  const isSuperSel = selectedKey === 'super_admin';
  const readOnly = selected?.key === 'admin' || isSuperSel;

  const startEditRole = (role) => {
    setEditingRole(role.key);
    setRoleEdit({ label: role.label || '', description: role.description || '' });
    setAddingRole(false);
  };

  const cancelEditRole = () => {
    setEditingRole(null);
    setRoleEdit({ label: '', description: '' });
  };

  const saveRoleDetails = async () => {
    if (!editingRole) return;
    if (!roleEdit.label.trim()) return toast.error('Role name is required');
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/roles/${editingRole}`, {
        label: roleEdit.label.trim(),
        description: roleEdit.description.trim(),
      });
      setRoles((prev) => prev.map((r) => (r.key === data.key ? { ...r, ...data } : r)));
      setEditingRole(null);
      toast.success(`${data.label} updated`);
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not update role');
    } finally { setBusy(false); }
  };

  const toggleFlag = (flag, value, pageFlags = null) => {
    setDraftPerms((prev) => {
      const next = { ...prev, [flag]: value };
      if (pageFlags && !value) pageFlags.forEach((pf) => { next[pf] = false; });
      return next;
    });
  };

  const confirmApply = (role) => window.confirm(
    `Give ${role.user_count} user(s) the ${role.label} role's pages, ticks and data reach?\n\n`
    + 'Page or tick changes made for these people one by one are replaced. The people and clients picked for them stay.',
  );

  const savePermissions = async ({ apply = false } = {}) => {
    if (!selected || readOnly) return;
    if (apply && !confirmApply(selected)) return;
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/roles/${selected.key}`, { permissions: draftPerms, governance_matrix: draftMatrix, data_scope: draftScope });
      setRoles((prev) => prev.map((r) => (r.key === data.key ? { ...r, ...data } : r)));
      setDraftPerms({ ...data.permissions });
      setDraftMatrix({ ...(data.governance_matrix || {}) });
      setDraftScope({ ...(data.data_scope || {}) });
      if (apply) {
        const applied = await api.post(`/role-admin/roles/${data.key}/apply-to-users`);
        toast.success(`${data.label} saved. ${applied.data.message}`);
      } else if (selected.user_count) {
        toast.success(`${data.label} saved. The ${selected.user_count} user(s) with this role are not changed until you press “Apply to ${selected.user_count} user(s)”.`);
      } else {
        toast.success(`${data.label} saved`);
      }
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not save permissions');
    } finally { setBusy(false); }
  };

  const resetRole = async () => {
    if (!selected?.is_builtin) return;
    setBusy(true);
    try {
      const { data } = await api.post(`/role-admin/roles/${selected.key}/reset`);
      setRoles((prev) => prev.map((r) => (r.key === data.key ? { ...r, ...data } : r)));
      setDraftPerms({ ...data.permissions });
      setDraftMatrix({ ...(data.governance_matrix || {}) });
      setDraftScope({ ...(data.data_scope || {}) });
      toast.success('Back to system defaults');
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not reset');
    } finally { setBusy(false); }
  };

  const applyToUsers = async () => {
    if (!selected) return;
    if (dirty) return toast.error('Save the changes first, or use “Save and apply”.');
    if (!confirmApply(selected)) return;
    setBusy(true);
    try {
      const { data } = await api.post(`/role-admin/roles/${selected.key}/apply-to-users`);
      toast.success(data.message || 'Applied');
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not apply');
    } finally { setBusy(false); }
  };

  const createRole = async () => {
    if (!newRole.label.trim()) return toast.error('Give the role a name');
    setBusy(true);
    try {
      const { data } = await api.post('/role-admin/roles', {
        label: newRole.label.trim(),
        description: newRole.description.trim(),
        base_role: newRole.base_role,
        clone_from: newRole.clone_from || null,
      });
      toast.success(`Role "${data.label}" created`);
      setAddingRole(false);
      setNewRole({ label: '', description: '', base_role: 'staff', clone_from: 'staff' });
      await load();
      setSelectedKey(data.key);
      setTab('permissions');
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not create role');
    } finally { setBusy(false); }
  };

  const deleteRole = async (role) => {
    if (!window.confirm(`Delete the role "${role.label}"?`)) return;
    setBusy(true);
    try {
      await api.delete(`/role-admin/roles/${role.key}`);
      toast.success('Role deleted');
      if (selectedKey === role.key) setSelectedKey('manager');
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not delete role');
    } finally { setBusy(false); }
  };

  const changeUserRole = async (user, roleKey) => {
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/users/${user.id}/role`, {
        role_key: roleKey,
        apply_defaults: true,
      });
      toast.success(data.message || 'Role updated');
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not change role');
    } finally { setBusy(false); }
  };

  const createUser = async () => {
    const { full_name, email, password } = newUser;
    if (!full_name.trim() || !email.trim() || password.length < 6) {
      return toast.error('Name, email and a 6+ character password are required');
    }
    setBusy(true);
    try {
      await api.post('/role-admin/users', { ...newUser, full_name: full_name.trim(), email: email.trim() });
      toast.success('Employee added');
      setAddingUser(false);
      setNewUser({ full_name: '', email: '', password: '', role_key: 'staff', phone: '' });
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not add employee');
    } finally { setBusy(false); }
  };

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    if (!q) return users;
    return users.filter((u) => `${u.full_name} ${u.email} ${u.role_label}`.toLowerCase().includes(q));
  }, [users, userSearch]);

  const pagesOn = useMemo(() => pageCount(surface, draftPerms), [surface, draftPerms]);

  if (loading) return <PageShell width="wide" className="roles-page-shell"><LoadingState label="Loading roles…" /></PageShell>;

  return (
    <PageShell width="wide" className="roles-page-shell">
      <PageBanner
        eyebrow="ADMIN"
        title="Roles"
        subtitle="Define roles, set what each role can do by default, and assign roles to your people."
        icon={Fingerprint}
      />

      <StatRow
        items={[
          { icon: Fingerprint, label: 'Roles', value: roles.length + 1, color: HUB_COLORS.mediumBlue },
          { icon: UsersIcon, label: 'Users', value: users.length, color: HUB_COLORS.mediumBlue },
          { icon: ShieldCheck, label: 'Admins', value: users.filter((u) => u.role === 'admin').length, color: HUB_COLORS.emeraldGreen },
          { icon: Layers, label: 'Custom roles', value: roles.filter((r) => !r.is_builtin).length, color: '#F59E0B' },
        ]}
      />

      <div className="onx-tabs mt-4 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button data-on={tab === t.key}
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`inline-flex items-center gap-2 rounded-none px-4 py-2 text-sm font-medium transition-colors ${
              tab === t.key
                ? 'bg-blue-600 text-white'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200'
            }`}
          >
            <t.icon className="h-4 w-4" /> {t.label}
          </button>
        ))}
      </div>

      {tab === 'roles' && (
        <SectionCard
          title="Roles"
          icon={Fingerprint}
          actions={<Button size="sm" onClick={() => { setAddingRole((v) => !v); setEditingRole(null); }}><Plus className="mr-1 h-4 w-4" /> New role</Button>}
        >
          {addingRole && (
            <div className="mb-4 grid gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-700 md:grid-cols-2">
              <Input placeholder="Role name *  (e.g. Senior Manager)" value={newRole.label} onChange={(e) => setNewRole({ ...newRole, label: e.target.value })} />
              <Input placeholder="Description (optional)" value={newRole.description} onChange={(e) => setNewRole({ ...newRole, description: e.target.value })} />
              <label className="text-sm"><span className="mb-1 block text-slate-500">Behaves like</span><select className="w-full rounded-md border border-slate-200 bg-transparent px-3 py-2 text-sm dark:border-slate-700" value={newRole.base_role} onChange={(e) => setNewRole({ ...newRole, base_role: e.target.value, clone_from: e.target.value })}><option value="staff">Staff (own work only)</option><option value="manager">Manager (own + team)</option><option value="admin">Admin (organisation-wide)</option></select></label>
              <label className="text-sm"><span className="mb-1 block text-slate-500">Start from the permissions of</span><select className="w-full rounded-md border border-slate-200 bg-transparent px-3 py-2 text-sm dark:border-slate-700" value={newRole.clone_from} onChange={(e) => setNewRole({ ...newRole, clone_from: e.target.value })}>{roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</select></label>
              <div className="flex gap-2 md:col-span-2"><Button onClick={createRole} disabled={busy}>{busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Check className="mr-1 h-4 w-4" />}Create</Button><Button variant="ghost" onClick={() => setAddingRole(false)}><X className="mr-1 h-4 w-4" />Cancel</Button></div>
            </div>
          )}

          <div className="pr-1 -mr-1">
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {/* Super Admin: the licensee admin. Always present, read-only, never editable or removable. */}
              <div className="border-2 border-slate-800 bg-slate-50 p-4 dark:border-slate-300 dark:bg-slate-900" style={{ borderRadius: 0 }} data-testid="role-super-admin">
                <div className="flex flex-wrap items-center gap-2 font-semibold"><Lock className="h-4 w-4" /><span>Super Admin</span><span className="shrink-0 bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-white dark:bg-slate-200 dark:text-slate-900" style={{ borderRadius: 0 }}>Built-in · Locked</span></div>
                <p className="mt-1 break-words text-xs text-slate-500">Licence owner. Full access to everything the licence includes. Cannot be edited, deleted or demoted by other admins.</p>
                <div className="mt-3 flex gap-2"><Button size="sm" variant="outline" onClick={() => { setSelectedKey('super_admin'); setTab('permissions'); }}><ShieldCheck className="mr-1 h-4 w-4" />Permissions</Button></div>
              </div>
              {roles.map((r) => (
                <div key={r.key} className={`rounded-xl border p-4 transition-shadow hover:shadow-sm ${selectedKey === r.key ? 'border-blue-500 ring-1 ring-blue-500/30' : 'border-slate-200 dark:border-slate-700'}`}>
                  {editingRole === r.key ? (
                    <div className="space-y-3">
                      <Input value={roleEdit.label} onChange={(e) => setRoleEdit({ ...roleEdit, label: e.target.value })} placeholder="Role name" autoFocus />
                      <Input value={roleEdit.description} onChange={(e) => setRoleEdit({ ...roleEdit, description: e.target.value })} placeholder="Role description" />
                      <div className="flex flex-wrap gap-2"><Button size="sm" onClick={saveRoleDetails} disabled={busy}>{busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Save className="mr-1 h-4 w-4" />}Save</Button><Button size="sm" variant="ghost" onClick={cancelEditRole} disabled={busy}><X className="mr-1 h-4 w-4" />Cancel</Button></div>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-start justify-between gap-2"><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2 font-semibold break-words"><span className="break-words">{r.label}</span><span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">{r.is_builtin ? 'Built-in' : `Custom · like ${r.base_role}`}</span></div><p className="mt-1 break-words text-xs text-slate-500">{r.description || 'No description'}</p></div><div className="flex shrink-0 items-center gap-1">{r.key !== 'admin' && <Button size="icon" variant="ghost" title="Edit role" onClick={() => startEditRole(r)}><Pencil className="h-4 w-4" /></Button>}{!r.is_builtin && <Button size="icon" variant="ghost" title="Delete role" onClick={() => deleteRole(r)}><Trash2 className="h-4 w-4 text-red-500" /></Button>}</div></div>
                      <div className="mt-3 flex items-center justify-between text-xs text-slate-500"><span>{r.user_count} user{r.user_count === 1 ? '' : 's'}</span><span>{pageCount(surface, r.permissions).on} of {pageCount(surface, r.permissions).total} pages on</span></div>
                      <div className="mt-3 flex gap-2"><Button size="sm" variant="outline" onClick={() => { setSelectedKey(r.key); setTab('permissions'); }}><ShieldCheck className="mr-1 h-4 w-4" />Permissions</Button><Button size="sm" variant="ghost" onClick={() => { setNewRole({ label: `${r.label} (copy)`, description: r.description, base_role: r.base_role, clone_from: r.key }); setAddingRole(true); setEditingRole(null); }}> <Copy className="mr-1 h-4 w-4" />Clone</Button></div>
                    </>
                  )}
                </div>
              ))}
            </div>
          </div>
        </SectionCard>
      )}

      {tab === 'permissions' && (
        <div className="space-y-3 pb-20">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap border border-slate-300 bg-white dark:border-slate-600 dark:bg-slate-900" aria-label="Role">
              <button type="button" aria-pressed={isSuperSel} onClick={() => setSelectedKey('super_admin')} className={`inline-flex items-center gap-1.5 border-r border-slate-300 px-4 py-2 text-sm font-semibold dark:border-slate-600 ${isSuperSel ? 'bg-[#0f2a5c] text-white' : 'text-slate-600 hover:bg-slate-50 dark:text-slate-300'}`}><Lock className="h-3.5 w-3.5" />Super Admin</button>
              {roles.map((r) => (
                <button key={r.key} type="button" aria-pressed={selectedKey === r.key} onClick={() => setSelectedKey(r.key)} className={`border-r border-slate-300 px-4 py-2 text-sm font-semibold dark:border-slate-600 ${selectedKey === r.key ? 'bg-[#0f2a5c] text-white' : 'text-slate-600 hover:bg-slate-50 dark:text-slate-300'}`}>{r.label}</button>
              ))}
              <button type="button" onClick={() => { setTab('roles'); setAddingRole(true); setEditingRole(null); }} className="px-4 py-2 text-sm font-semibold text-blue-700 hover:bg-slate-50">＋ New role</button>
            </div>
            {selected && !isSuperSel && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-700">{pagesOn.on} of {pagesOn.total} pages on</span>
                <span className="bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-700">{selected.user_count || 0} user{selected.user_count === 1 ? '' : 's'}</span>
                {selected.is_builtin && !readOnly && <Button size="sm" variant="outline" onClick={resetRole} disabled={busy}><RotateCcw className="mr-1 h-4 w-4" />Reset to default</Button>}
                {!readOnly && <Button size="sm" variant="outline" onClick={applyToUsers} disabled={busy}><UsersIcon className="mr-1 h-4 w-4" />Apply to {selected.user_count || 0} user(s)</Button>}
              </div>
            )}
          </div>
          {readOnly ? (
            <SectionCard title={isSuperSel ? 'Super Admin — default permissions' : 'Admin — default permissions'} icon={isSuperSel ? Lock : ShieldCheck}>
              <EmptyState icon={isSuperSel ? Lock : ShieldCheck} title={isSuperSel ? 'Super Admin always has full access' : 'Admin always has full access'} hint={isSuperSel ? 'Super Admin is the licence owner. Access is everything the licence includes, and it cannot be edited, removed or demoted by other admins. Pick Manager, Staff, or a custom role to edit permissions.' : 'The Admin role is protected so an administrator cannot accidentally remove their own management access. Pick Manager, Staff, or a custom role to edit permissions.'} />
            </SectionCard>
          ) : (
            <div className="space-y-4">
              <RoleActionMatrix surface={surface} perms={draftPerms} setPerms={setDraftPerms} matrix={draftMatrix} setMatrix={setDraftMatrix} disabled={busy} />
              <DataScopeTable perms={draftPerms} setPerms={setDraftPerms} scope={draftScope} setScope={setDraftScope} disabled={busy} name="this role" forRole />
            </div>
          )}
          {dirty && !readOnly && (
            <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 bg-[#0f2a5c] px-5 py-3 text-white shadow-xl">
              <div className="text-sm"><b>{changeCount} unsaved change{changeCount === 1 ? '' : 's'}</b><span className="ml-2 opacity-75">for {selected?.label}</span></div>
              <div className="flex gap-2">
                <button type="button" onClick={() => { setDraftPerms({ ...selected.permissions }); setDraftMatrix({ ...(selected.governance_matrix || {}) }); setDraftScope({ ...(selected.data_scope || {}) }); }} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10">Discard</button>
                <button type="button" onClick={() => savePermissions()} disabled={busy} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10 disabled:opacity-60">{selected?.user_count ? 'Save role only' : (busy ? 'Saving…' : 'Save changes')}</button>
                {selected?.user_count > 0 && <button type="button" onClick={() => savePermissions({ apply: true })} disabled={busy} className="border border-white bg-white px-4 py-1.5 text-sm font-semibold text-[#0f2a5c] disabled:opacity-60">{busy ? 'Saving…' : `Save and apply to ${selected.user_count} user(s)`}</button>}
              </div>
            </div>
          )}
        </div>
      )}
    </PageShell>
  );
}
