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
import { toast } from 'sonner';
import {
  PageShell, PageBanner, StatRow, SectionCard, EmptyState, LoadingState, HUB_COLORS,
} from '@/components/ui/PageKit';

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
  useEffect(() => { setDraftPerms(selected ? { ...selected.permissions } : {}); }, [selected]);

  const dirty = useMemo(
    () => selected && Object.keys(draftPerms).some((k) => !!draftPerms[k] !== !!selected.permissions[k]),
    [draftPerms, selected],
  );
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

  const savePermissions = async () => {
    if (!selected || readOnly) return;
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/roles/${selected.key}`, { permissions: draftPerms });
      setRoles((prev) => prev.map((r) => (r.key === data.key ? { ...r, ...data } : r)));
      setDraftPerms({ ...data.permissions });
      toast.success(`${data.label} permissions saved`);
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
      toast.success('Back to system defaults');
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not reset');
    } finally { setBusy(false); }
  };

  const applyToUsers = async () => {
    if (!selected) return;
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

  const grantedCount = useMemo(
    () => Object.values(draftPerms).filter(Boolean).length, [draftPerms],
  );

  if (loading) return <PageShell width="wide" className="roles-page-shell"><LoadingState label="Loading roles…" /></PageShell>;

  return (
    <PageShell width="wide" className="roles-page-shell">
      <PageBanner
        eyebrow="ADMIN"
        title="Roles & Permission Governance"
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

      <div className="mt-4 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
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
                      <div className="mt-3 flex items-center justify-between text-xs text-slate-500"><span>{r.user_count} user{r.user_count === 1 ? '' : 's'}</span><span>{Object.values(r.permissions).filter(Boolean).length} permissions</span></div>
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
        <SectionCard
          title={isSuperSel ? 'Super Admin — default permissions' : selected ? `${selected.label} — default permissions` : 'Permissions'}
          icon={ShieldCheck}
          actions={<div className="flex flex-wrap items-center gap-2"><select className="roles-role-select rounded-md border border-slate-200 bg-transparent px-3 py-1.5 text-sm dark:border-slate-700" value={selectedKey} onChange={(e) => setSelectedKey(e.target.value)}><option value="super_admin">Super Admin</option>{roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</select>{selected?.is_builtin && !readOnly && <Button size="sm" variant="ghost" onClick={resetRole} disabled={busy}><RotateCcw className="mr-1 h-4 w-4" />Reset</Button>}{!readOnly && <Button size="sm" variant="outline" onClick={applyToUsers} disabled={busy}><UsersIcon className="mr-1 h-4 w-4" />Apply to {selected?.user_count || 0} user(s)</Button>}{!readOnly && <Button size="sm" onClick={savePermissions} disabled={busy || !dirty}>{busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Save className="mr-1 h-4 w-4" />}Save</Button>}</div>}
        >
          {readOnly ? <EmptyState icon={isSuperSel ? Lock : ShieldCheck} title={isSuperSel ? 'Super Admin always has full access' : 'Admin always has full access'} hint={isSuperSel ? 'Super Admin is the licence owner. Access is everything the licence includes, and it cannot be edited, removed or demoted by other admins. Pick Manager, Staff, or a custom role to edit permissions.' : 'The Admin role is protected so an administrator cannot accidentally remove their own management access. Pick Manager, Staff, or a custom role to edit permissions.'} /> : <><div className="mb-4 flex flex-wrap items-center justify-between gap-2"><p className="text-sm text-slate-500">{grantedCount} permission{grantedCount === 1 ? '' : 's'} granted by default. Toggle modules and individual pages, then press <strong>Save</strong> to persist the changes.</p>{dirty && <span className="rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-bold text-amber-700">Unsaved changes</span>}</div><div className="space-y-4 pr-1 -mr-1">{surface.map((mod) => { const pageFlags = mod.pages.map((p) => p.flag); const moduleOn = !!draftPerms[mod.flag]; return <div key={mod.module} className="rounded-xl border border-slate-200 dark:border-slate-700"><div className="flex items-start justify-between gap-3 border-b border-slate-100 p-4 dark:border-slate-800"><div className="min-w-0 flex-1"><div className="font-semibold">{mod.label}</div><p className="mt-0.5 text-xs text-slate-500">{mod.description}</p></div><Toggle checked={moduleOn} disabled={busy} onChange={(v) => toggleFlag(mod.flag, v, pageFlags)} label={`${moduleOn ? 'Disable' : 'Enable'} ${mod.label}`} /></div><div className="grid gap-x-6 gap-y-2 p-4 md:grid-cols-2">{mod.pages.map((p) => <div key={p.flag} className="flex items-center justify-between gap-3 py-1"><div className={moduleOn ? 'min-w-0' : 'min-w-0 opacity-50'}><div className="text-sm">{p.label}</div><div className="text-[11px] uppercase tracking-wide text-slate-400">{(p.actions || []).join(' · ')}</div></div><Toggle checked={!!draftPerms[p.flag]} disabled={!moduleOn || busy} onChange={(v) => toggleFlag(p.flag, v)} label={`${draftPerms[p.flag] ? 'Disable' : 'Enable'} ${p.label}`} /></div>)}</div></div>; })}</div></>}
        </SectionCard>
      )}
    </PageShell>
  );
}
