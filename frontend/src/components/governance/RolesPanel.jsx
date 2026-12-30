// RolesPanel — the Roles tab of Permission Matrix. One card per role (people, pages on, who matches / differs);
// "Open access" shows the role's pages, ticks and data reach. Saving a role does not change people until
// "Save and apply" (or "Apply to N people") is pressed. Powered by backend/roles_admin.py (/api/role-admin/*).
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus, Trash2, Loader2, ShieldCheck, Users as UsersIcon, Save, RotateCcw, Copy, Check, X, Fingerprint, Pencil, Lock,
  CheckCircle2, AlertTriangle,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import api from '@/lib/api';
import { toast } from 'sonner';
import { EmptyState } from '@/components/ui/PageKit';
import UserAvatar from '@/components/UserAvatar';
import RoleActionMatrix from '@/components/governance/RoleActionMatrix';
import DataScopeTable from '@/components/governance/DataScopeTable';
import { pageCount } from '@/lib/roleTemplates';

const SUPER = 'super_admin';

function RoleCard({ role, people, pages, total, selected, busy, editing, roleEdit, setRoleEdit, onOpen, onClone, onEdit, onDelete, onSaveEdit, onCancelEdit }) {
  const match = people.filter((p) => p.hasRole && !p.diffCount).length;
  const differ = people.filter((p) => p.hasRole && p.diffCount).length;
  const locked = role.editable === false;
  return (
    <div className={`border bg-white p-4 dark:bg-slate-900 ${selected ? 'border-blue-600 ring-2 ring-blue-600/25' : 'border-slate-200 dark:border-slate-700'}`}
      data-testid={`role-card-${role.key}`}>
      {editing ? (
        <div className="space-y-3">
          <Input value={roleEdit.label} onChange={(e) => setRoleEdit({ ...roleEdit, label: e.target.value })} placeholder="Role name" autoFocus />
          <Input value={roleEdit.description} onChange={(e) => setRoleEdit({ ...roleEdit, description: e.target.value })} placeholder="Role description" />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={onSaveEdit} disabled={busy}>{busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Save className="mr-1 h-4 w-4" />}Save</Button>
            <Button size="sm" variant="ghost" onClick={onCancelEdit} disabled={busy}><X className="mr-1 h-4 w-4" />Cancel</Button>
          </div>
        </div>
      ) : (
        <>
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 break-words font-bold text-slate-800 dark:text-slate-100">
                {locked ? <Lock className="h-4 w-4" /> : <Fingerprint className="h-4 w-4 text-[#1F6FB2]" />}
                <span className="break-words">{role.label}</span>
                <span className={`px-2 py-0.5 text-[10px] font-semibold ${role.is_builtin ? 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' : 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'}`}>
                  {role.is_builtin ? (locked ? 'Standard · Locked' : 'Standard') : `Custom · like ${role.base_role}`}
                </span>
              </div>
              <p className="mt-1 break-words text-xs text-slate-500 dark:text-slate-400">{role.description || 'No description'}</p>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {!locked && <Button size="icon" variant="ghost" title="Edit role name" onClick={onEdit}><Pencil className="h-4 w-4" /></Button>}
              {!role.is_builtin && <Button size="icon" variant="ghost" title="Delete role" onClick={onDelete}><Trash2 className="h-4 w-4 text-red-500" /></Button>}
            </div>
          </div>
          <>
              <div className="mt-3 flex items-end justify-between">
                <div><div className="text-2xl font-extrabold leading-none text-slate-800 dark:text-slate-100">{people.length}</div><div className="text-[11px] text-slate-500">{people.length === 1 ? 'person' : 'people'}</div></div>
                <div className="text-right"><div className="text-sm font-bold text-slate-700 dark:text-slate-200">{pages} <span className="font-medium text-slate-400">of {total}</span></div><div className="text-[11px] text-slate-500">pages on</div></div>
              </div>
              <div className="mt-3 flex h-1.5 w-full overflow-hidden bg-slate-100 dark:bg-slate-800" aria-hidden="true">
                <div className="bg-emerald-500" style={{ width: `${people.length ? (match / people.length) * 100 : 100}%` }} />
                <div className="bg-amber-400" style={{ width: `${people.length ? (differ / people.length) * 100 : 0}%` }} />
              </div>
              <div className="mt-1.5 flex justify-between text-[11px]">
                <span className="font-semibold text-emerald-700 dark:text-emerald-400">{match} match</span>
                <span className={differ ? 'font-semibold text-amber-700 dark:text-amber-400' : 'text-slate-400'}>{differ} differ</span>
              </div>
          </>
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={onOpen} aria-pressed={selected}
              className={`inline-flex items-center gap-1 border px-3 py-1.5 text-xs font-semibold ${selected ? 'border-blue-600 bg-blue-600 text-white' : 'border-[#0f2a5c] text-[#0f2a5c] dark:border-slate-400 dark:text-slate-100'}`}>
              <ShieldCheck className="h-3.5 w-3.5" />{selected ? 'Opened' : 'Open access'}
            </button>
            {role.key !== SUPER && <button type="button" onClick={onClone} className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-semibold text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-800"><Copy className="h-3.5 w-3.5" />Clone</button>}
          </div>
        </>
      )}
    </div>
  );
}

export default function RolesPanel({ roles, grants = [], surface, rows, reload, onOpenPerson, initialOpen = null }) {
  const [busy, setBusy] = useState(false);
  const [selectedKey, setSelectedKey] = useState(initialOpen);
  const [draftPerms, setDraftPerms] = useState({});
  const [draftMatrix, setDraftMatrix] = useState({});
  const [draftScope, setDraftScope] = useState({});
  const [addingRole, setAddingRole] = useState(false);
  const [editingRole, setEditingRole] = useState(null);
  const [roleEdit, setRoleEdit] = useState({ label: '', description: '' });
  const [newRole, setNewRole] = useState({ label: '', description: '', base_role: 'staff', clone_from: 'staff' });
  const detailRef = useRef(null);

  const selected = useMemo(() => roles.find((r) => r.key === selectedKey) || null, [roles, selectedKey]);
  const peopleOf = (key) => rows.filter((p) => p.roleKey === key);
  // Super Admin is never edited; Admin-type roles are edited by the Super Admin only (the server decides)
  const readOnly = !!selected && selected.editable === false;
  const adminType = !!selected && selected.base_role === 'admin';

  useEffect(() => {
    const src = selected && selected.key !== SUPER ? selected : null;
    setDraftPerms(src ? { ...src.permissions } : {});
    setDraftMatrix(src ? { ...(src.governance_matrix || {}) } : {});
    setDraftScope(src ? { ...(src.data_scope || {}) } : {});
  }, [selected]);

  const dirty = useMemo(
    () => !!selected && !readOnly && (
      Object.keys(draftPerms).some((k) => !!draftPerms[k] !== !!selected.permissions[k])
      || JSON.stringify(draftMatrix) !== JSON.stringify(selected.governance_matrix || {})
      || JSON.stringify(draftScope) !== JSON.stringify(selected.data_scope || {})
    ),
    [draftPerms, draftMatrix, draftScope, selected, readOnly],
  );
  const changeCount = useMemo(() => {
    if (!selected || readOnly) return 0;
    const flags = Object.keys(draftPerms).filter((k) => !!draftPerms[k] !== !!selected.permissions[k]).length;
    const base = selected.governance_matrix || {};
    const keys = new Set([...Object.keys(base), ...Object.keys(draftMatrix)]);
    let rowsChanged = 0;
    keys.forEach((k) => { if (JSON.stringify(base[k] || null) !== JSON.stringify(draftMatrix[k] || null)) rowsChanged += 1; });
    const baseScope = selected.data_scope || {};
    const scopeRows = ['view', 'create', 'edit', 'delete'].filter((a) => (draftScope[a] || null) !== (baseScope[a] || null)).length;
    return flags + rowsChanged + scopeRows;
  }, [draftPerms, draftMatrix, draftScope, selected, readOnly]);

  const pagesOn = useMemo(() => pageCount(surface, draftPerms), [surface, draftPerms]);
  const folks = selected ? peopleOf(selected.key) : [];

  const open = (key) => {
    if (dirty && !window.confirm('Discard the unsaved changes on this role?')) return;
    setSelectedKey(key);
    setTimeout(() => detailRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }), 60);
  };

  const confirmApply = (role) => window.confirm(
    `Give ${peopleOf(role.key).length} person(s) the ${role.label} role's pages, ticks and data reach?\n\n`
    + 'Page or tick changes made for these people one by one are replaced. The people and clients picked for them stay.',
  );

  const savePermissions = async ({ apply = false } = {}) => {
    if (!selected || readOnly) return;
    if (apply && !confirmApply(selected)) return;
    if (adminType && !window.confirm(`Change what ${selected.label} can do?\n\nThis applies straight away to the ${folks.length} Admin(s) with this role. Your own Super Admin access does not change.`)) return;
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/roles/${selected.key}`, { permissions: draftPerms, governance_matrix: draftMatrix, data_scope: draftScope });
      if (apply) {
        const applied = await api.post(`/role-admin/roles/${data.key}/apply-to-users`);
        toast.success(`${data.label} saved. ${applied.data.message}`);
      } else if (adminType) {
        toast.success(`${data.label} saved. It applies to its Admins straight away.`);
      } else if (folks.length) {
        toast.success(`${data.label} saved. The ${folks.length} person(s) with this role are not changed until you press “Apply to ${folks.length} people”.`);
      } else {
        toast.success(`${data.label} saved`);
      }
      await reload();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not save permissions');
    } finally { setBusy(false); }
  };

  const resetRole = async () => {
    if (!selected?.is_builtin || readOnly) return;
    if (!window.confirm(`Put ${selected.label} back to the system defaults? People are not changed until you apply the role.`)) return;
    setBusy(true);
    try {
      await api.post(`/role-admin/roles/${selected.key}/reset`);
      toast.success('Back to system defaults');
      await reload();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not reset');
    } finally { setBusy(false); }
  };

  const applyToUsers = async () => {
    if (!selected || readOnly) return;
    if (dirty) return toast.error('Save the changes first, or use “Save and apply”.');
    if (!confirmApply(selected)) return;
    setBusy(true);
    try {
      const { data } = await api.post(`/role-admin/roles/${selected.key}/apply-to-users`);
      toast.success(data.message || 'Applied');
      await reload();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not apply');
    } finally { setBusy(false); }
  };

  const saveRoleDetails = async () => {
    if (!editingRole) return;
    if (!roleEdit.label.trim()) return toast.error('Role name is required');
    setBusy(true);
    try {
      const { data } = await api.put(`/role-admin/roles/${editingRole}`, { label: roleEdit.label.trim(), description: roleEdit.description.trim() });
      setEditingRole(null);
      toast.success(`${data.label} updated`);
      await reload();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not update role');
    } finally { setBusy(false); }
  };

  const createRole = async () => {
    if (!newRole.label.trim()) return toast.error('Give the role a name');
    setBusy(true);
    try {
      const { data } = await api.post('/role-admin/roles', {
        label: newRole.label.trim(), description: newRole.description.trim(), base_role: newRole.base_role, clone_from: newRole.clone_from || null,
      });
      toast.success(`Role "${data.label}" created`);
      setAddingRole(false);
      setNewRole({ label: '', description: '', base_role: 'staff', clone_from: 'staff' });
      await reload();
      setSelectedKey(data.key);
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
      if (selectedKey === role.key) setSelectedKey(null);
      await reload();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not delete role');
    } finally { setBusy(false); }
  };

  // what a person with the role ends up with (inside the licence), the same set people are compared with
  const grantOf = (key) => grants.find((g) => g.key === key);

  return (
    <div className="mt-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-extrabold text-slate-800 dark:text-slate-100">Roles</h2>
          <p className="text-xs text-slate-500">Set access once on a role. Everyone with that role can be given it in one click.</p>
        </div>
        <button type="button" onClick={() => { setAddingRole((v) => !v); setEditingRole(null); }} className="inline-flex items-center gap-1 bg-blue-600 px-3 py-2 text-sm font-semibold text-white"><Plus className="h-4 w-4" />New role</button>
      </div>

      {addingRole && (
        <div className="mb-4 grid gap-3 border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900 md:grid-cols-2">
          <Input placeholder="Role name *  (e.g. Senior Manager)" value={newRole.label} onChange={(e) => setNewRole({ ...newRole, label: e.target.value })} />
          <Input placeholder="Description (optional)" value={newRole.description} onChange={(e) => setNewRole({ ...newRole, description: e.target.value })} />
          <label className="text-sm"><span className="mb-1 block text-slate-500">Behaves like</span>
            <select className="w-full border border-slate-200 bg-transparent px-3 py-2 text-sm dark:border-slate-700" value={newRole.base_role} onChange={(e) => setNewRole({ ...newRole, base_role: e.target.value, clone_from: e.target.value })}>
              <option value="staff">Staff (own work only)</option><option value="manager">Manager (own + team)</option><option value="admin">Admin (organisation-wide)</option>
            </select></label>
          <label className="text-sm"><span className="mb-1 block text-slate-500">Start from the permissions of</span>
            <select className="w-full border border-slate-200 bg-transparent px-3 py-2 text-sm dark:border-slate-700" value={newRole.clone_from} onChange={(e) => setNewRole({ ...newRole, clone_from: e.target.value })}>
              {roles.filter((r) => r.key !== SUPER).map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
            </select></label>
          <div className="flex gap-2 md:col-span-2">
            <Button onClick={createRole} disabled={busy}>{busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Check className="mr-1 h-4 w-4" />}Create</Button>
            <Button variant="ghost" onClick={() => setAddingRole(false)}><X className="mr-1 h-4 w-4" />Cancel</Button>
          </div>
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {roles.map((r) => {
          const pc = pageCount(surface, (grantOf(r.key) || r).permissions);
          return (
            <RoleCard key={r.key} role={r} people={peopleOf(r.key)} pages={pc.on} total={pc.total}
              selected={selectedKey === r.key} busy={busy} editing={editingRole === r.key} roleEdit={roleEdit} setRoleEdit={setRoleEdit}
              onOpen={() => open(r.key)}
              onClone={() => { setNewRole({ label: `${r.label} (copy)`, description: r.description || '', base_role: r.base_role, clone_from: r.key }); setAddingRole(true); setEditingRole(null); }}
              onEdit={() => { setEditingRole(r.key); setRoleEdit({ label: r.label || '', description: r.description || '' }); setAddingRole(false); }}
              onDelete={() => deleteRole(r)} onSaveEdit={saveRoleDetails} onCancelEdit={() => setEditingRole(null)} />
          );
        })}
        <button type="button" onClick={() => { setAddingRole(true); setEditingRole(null); }}
          className="flex min-h-[150px] flex-col items-center justify-center gap-1 border-2 border-dashed border-slate-300 text-sm font-semibold text-slate-500 hover:bg-slate-50 dark:border-slate-600 dark:hover:bg-slate-800/40">
          <Plus className="h-5 w-5" />New role<span className="text-[11px] font-normal">Start from Manager, Staff or any role</span>
        </button>
      </div>

      {selected && (
        <div ref={detailRef} className="mt-5 space-y-4 pb-20" data-testid="role-detail">
          <div className="flex flex-wrap items-center justify-between gap-3 border border-slate-200 bg-white px-4 py-3 dark:border-slate-700 dark:bg-slate-900">
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center bg-[#0f2a5c] text-white">{readOnly ? <Lock className="h-5 w-5" /> : <Fingerprint className="h-5 w-5" />}</span>
              <div>
                <div className="text-base font-extrabold text-slate-800 dark:text-slate-100">{selected.label} <span className="text-xs font-medium text-slate-400">· what this role can do by default</span></div>
                <div className="text-xs text-slate-500">{readOnly ? (selectedKey === SUPER ? 'The licence owner’s rights cannot be changed.' : 'Only the Super Admin can change this role.') : adminType ? <>Only you, the Super Admin, can change this. Changes apply to its Admins <b>as soon as you save</b>.</> : <>Changes here do not touch people until you press <b>Save and apply</b>.</>}</div>
              </div>
            </div>
            {!readOnly && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">{pagesOn.on} of {pagesOn.total} pages on</span>
                {selected.is_builtin && <button type="button" onClick={resetRole} disabled={busy} className="inline-flex items-center gap-1 border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-600 dark:border-slate-600 dark:text-slate-300"><RotateCcw className="h-3.5 w-3.5" />Reset to default</button>}
                {!adminType && <button type="button" onClick={applyToUsers} disabled={busy || folks.length === 0} className="inline-flex items-center gap-1 border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-600 disabled:opacity-50 dark:border-slate-600 dark:text-slate-300"><UsersIcon className="h-3.5 w-3.5" />Apply to {folks.length} {folks.length === 1 ? 'person' : 'people'}</button>}
              </div>
            )}
          </div>

          <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5 dark:border-slate-800">
                <div className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100"><UsersIcon className="h-4 w-4 text-[#1F6FB2]" />People with this role <span className="text-xs font-bold text-slate-400">{folks.length}</span></div>
                {folks.length > 0 && <span className="text-[11px] text-slate-500"><b className="text-emerald-700 dark:text-emerald-400">{folks.filter((p) => !p.diffCount).length} match</b> · <b className="text-amber-700 dark:text-amber-400">{folks.filter((p) => p.diffCount).length} differ</b> · click a person to {readOnly || adminType ? 'see their access' : 'change them'}</span>}
              </div>
              {folks.length === 0 ? (
                <p className="px-4 py-3 text-xs text-slate-500">No one has this role yet.</p>
              ) : (
                <div className="flex flex-wrap gap-2 p-3">
                  {folks.slice(0, 16).map((p) => (
                    <button key={p.id} type="button" onClick={() => onOpenPerson(p.id)} className="flex items-center gap-2 border border-slate-200 px-2.5 py-1.5 text-left hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800">
                      <UserAvatar user={p} size={26} />
                      <span className="leading-tight">
                        <span className="block text-xs font-semibold text-slate-800 dark:text-slate-100">{p.full_name || p.email}</span>
                        {p.diffCount
                          ? <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-700 dark:text-amber-400"><AlertTriangle className="h-3 w-3" />{p.diffCount} differ</span>
                          : <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 dark:text-emerald-400"><CheckCircle2 className="h-3 w-3" />Matches</span>}
                      </span>
                    </button>
                  ))}
                  {folks.length > 16 && <span className="flex items-center px-2 text-xs font-semibold text-slate-400">+ {folks.length - 16} more (see the People tab)</span>}
                </div>
              )}
          </div>

          {readOnly ? (
            <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
              <EmptyState icon={selectedKey === SUPER ? Lock : ShieldCheck}
                title={selectedKey === SUPER ? 'Super Admin always has full access' : `Only the Super Admin can change ${selected.label}`}
                hint={selectedKey === SUPER
                  ? 'Super Admin is the person whose name and email the licence was issued to. Access is everything the licence includes, and it cannot be edited, removed or demoted by other admins. Pick Manager, Staff, or a custom role to edit access.'
                  : 'Super Admin and Admin have the same rights until the Super Admin changes this role. Ask the Super Admin if something should be switched off.'} />
            </div>
          ) : (
            <>
              <RoleActionMatrix surface={surface} perms={draftPerms} setPerms={setDraftPerms} matrix={draftMatrix} setMatrix={setDraftMatrix} disabled={busy} />
              {adminType
                ? <p className="border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900">Admins always work with the whole office’s records, so there is no data reach to choose here. Backup &amp; Restore and Delete all tasks belong to the Super Admin only.</p>
                : <DataScopeTable perms={draftPerms} setPerms={setDraftPerms} scope={draftScope} setScope={setDraftScope} disabled={busy} name="this role" forRole />}
            </>
          )}

          {dirty && (
            <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 bg-[#0f2a5c] px-5 py-3 text-white shadow-xl">
              <div className="text-sm"><b>{changeCount} unsaved change{changeCount === 1 ? '' : 's'}</b><span className="ml-2 opacity-75">for {selected.label}</span></div>
              <div className="flex gap-2">
                <button type="button" onClick={() => { setDraftPerms({ ...selected.permissions }); setDraftMatrix({ ...(selected.governance_matrix || {}) }); setDraftScope({ ...(selected.data_scope || {}) }); }} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10">Discard</button>
                <button type="button" onClick={() => savePermissions()} disabled={busy} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10 disabled:opacity-60">{folks.length && !adminType ? 'Save role only' : (busy ? 'Saving…' : 'Save changes')}</button>
                {folks.length > 0 && !adminType && <button type="button" onClick={() => savePermissions({ apply: true })} disabled={busy} className="border border-white bg-white px-4 py-1.5 text-sm font-semibold text-[#0f2a5c] disabled:opacity-60">{busy ? 'Saving…' : `Save and apply to ${folks.length} ${folks.length === 1 ? 'person' : 'people'}`}</button>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
