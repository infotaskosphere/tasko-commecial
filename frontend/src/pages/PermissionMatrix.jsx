// PermissionMatrix.jsx — Admin → Permission Matrix.
// One page for all access: the Roles tab (set access once on a role and give it to everyone with that role), the
// People tab (everyone at a glance and who differs from their role) and a person's own editor. Saves the same
// /users/{id}/permissions payload as before, with the role as the benchmark.

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ShieldCheck, Fingerprint, Users as UsersIcon, CheckCircle2, AlertTriangle, ArrowLeft } from 'lucide-react';
import api from '@/lib/api';
import { toast } from 'sonner';
import { PageShell, PageBanner, StatRow, LoadingState } from '@/components/ui/PageKit';
import PersonPermissionEditor from '@/components/governance/PersonPermissionEditor';
import RolesPanel from '@/components/governance/RolesPanel';
import PeopleTable, { MatchChip } from '@/components/governance/PeopleTable';
import { scopeLevel } from '@/components/governance/DataScopeTable';
import { HIGH_RISK_FLAGS } from '@/lib/permissionGuidance';
import { currentDepartments } from '@/lib/departments';
import { buildPeopleRows, fetchRoleGrants, pageCount, withInherited } from '@/lib/roleTemplates';
import UserAvatar from '@/components/UserAvatar';

const TABS = [
  { key: 'roles', label: 'Roles', icon: Fingerprint },
  { key: 'people', label: 'People', icon: UsersIcon },
];

// A server that has not been updated yet sends neither Super Admin nor `editable`: show the four standard roles anyway.
function standardRoles(list) {
  const withOwner = list.some((r) => r.key === 'super_admin') ? list : [{
    key: 'super_admin', label: 'Super Admin', is_builtin: true, base_role: 'admin', permissions: {},
    description: 'Licence owner: the person whose name and email the licence was issued to. Full access to everything the licence includes.',
  }, ...list];
  return withOwner.map((r) => ({ ...r, editable: r.editable ?? !['super_admin', 'admin'].includes(r.key) }));
}

function countChanges(permissions, baseline) {
  const keys = new Set([...Object.keys(permissions || {}), ...Object.keys(baseline || {})]);
  let count = 0;
  keys.forEach((key) => {
    const a = permissions?.[key];
    const b = baseline?.[key];
    if ((a && typeof a === 'object' && !Array.isArray(a)) || (b && typeof b === 'object' && !Array.isArray(b))) {
      if (JSON.stringify(a || {}) !== JSON.stringify(b || {})) count += 1;
    } else if (Array.isArray(a) || Array.isArray(b)) {
      const aa = Array.isArray(a) ? [...a].sort() : [];
      const bb = Array.isArray(b) ? [...b].sort() : [];
      if (JSON.stringify(aa) !== JSON.stringify(bb)) count += 1;
    } else if ((a ?? false) !== (b ?? false)) count += 1;
  });
  return count;
}

export default function PermissionMatrix() {
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'people' ? 'people' : 'roles';
  const personId = params.get('person') || null;

  const [users, setUsers] = useState([]);
  const [roles, setRoles] = useState([]);
  const [grants, setGrants] = useState([]);
  const [surface, setSurface] = useState([]);
  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(true);

  const [permissions, setPermissions] = useState({});
  const [baseline, setBaseline] = useState({});
  const [permissionsLoading, setPermissionsLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [matching, setMatching] = useState(false);

  const go = useCallback((next) => {
    const p = new URLSearchParams(params);
    Object.entries(next).forEach(([k, v]) => { if (v) p.set(k, v); else p.delete(k); });
    setParams(p, { replace: false });
  }, [params, setParams]);

  const loadAll = useCallback(async () => {
    const [u, r, g] = await Promise.allSettled([
      api.get('/role-admin/users', { params: { with_permissions: true } }),
      api.get('/role-admin/roles'),
      fetchRoleGrants(),
    ]);
    if (u.status === 'fulfilled') setUsers(Array.isArray(u.value.data) ? u.value.data : u.value.data?.users || []); else toast.error('Could not load the people');
    if (r.status === 'fulfilled') setRoles(standardRoles(Array.isArray(r.value.data) ? r.value.data : r.value.data?.roles || [])); else toast.error('Could not load the roles');
    if (g.status === 'fulfilled') setGrants(g.value || []);
  }, []);

  useEffect(() => {
    api.get('/role-admin/permission-surface').then(({ data }) => setSurface(data?.modules || data || [])).catch(() => {});
    api.get('/clients/names').then(({ data }) => setClients(Array.isArray(data) ? data : data?.data || [])).catch(() => {});
    loadAll().finally(() => setLoading(false));
  }, [loadAll]);

  const rows = useMemo(() => buildPeopleRows(users, grants, surface, scopeLevel), [users, grants, surface]);
  const rowById = useMemo(() => new Map(rows.map((r) => [r.id, r])), [rows]);
  const selectedUser = personId ? rowById.get(personId) || null : null;
  // Super Admin is a standard role, but it belongs to the licence owner and is never given to anyone
  const roleChoices = useMemo(() => roles.filter((r) => r.key !== 'super_admin'), [roles]);

  // An administrator always has full access: show that, not old ticks saved on their record.
  const adminAccess = (selectedUser?.role || '').toLowerCase() === 'admin' ? selectedUser.permissions : null;
  const personReady = !!selectedUser;

  // load the chosen person's own permissions (the same call the Users window makes)
  useEffect(() => {
    if (!personId || !personReady) return undefined;
    if (adminAccess) {
      setPermissions(withInherited(adminAccess));
      setBaseline(withInherited(adminAccess));
      return undefined;
    }
    let alive = true;
    setPermissionsLoading(true);
    (async () => {
      try {
        const { data } = await api.get(`/users/${personId}/permissions`);
        if (!alive) return;
        const next = withInherited(data);
        setPermissions(next);
        setBaseline(next);
      } catch {
        if (alive) toast.error('Could not load this person\'s permissions');
      } finally {
        if (alive) setPermissionsLoading(false);
      }
    })();
    return () => { alive = false; };
  }, [personId, personReady, adminAccess]);

  const changes = useMemo(() => countChanges(permissions, baseline), [permissions, baseline]);

  const leavePerson = () => {
    if (changes > 0 && !window.confirm('Discard the unsaved changes for this person?')) return;
    go({ person: null });
  };

  const changeRole = async (roleKey) => {
    const target = roleChoices.find((r) => r.key === roleKey);
    if (!selectedUser || !target || roleKey === selectedUser.roleKey) return;
    if (!window.confirm(`Change ${selectedUser.full_name || selectedUser.email} to ${target.label}?\n\nThey get this role's pages, ticks and data reach. Clients and people picked for them stay.`)) return;
    try {
      const { data } = await api.put(`/role-admin/users/${selectedUser.id}/role`, { role_key: roleKey, apply_defaults: true });
      toast.success(data?.message || 'Role updated');
      await loadAll();
      const { data: stored } = await api.get(`/users/${selectedUser.id}/permissions`);
      setPermissions(withInherited(stored));
      setBaseline(withInherited(stored));
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not change role');
    }
  };

  const handleSave = async () => {
    if (!personId || saving) return;
    setSaving(true);
    try {
      await api.put(`/users/${personId}/permissions`, permissions);
      // show what was really stored (the licence can hold a page back)
      const { data: stored } = await api.get(`/users/${personId}/permissions`);
      setPermissions(withInherited(stored));
      setBaseline(withInherited(stored));
      toast.success('Permissions updated');
      loadAll();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not save permissions');
    } finally {
      setSaving(false);
    }
  };

  const differing = useMemo(() => rows.filter((r) => r.hasRole && r.diffCount > 0), [rows]);

  const matchEveryone = async () => {
    const names = differing.map((r) => `• ${r.full_name || r.email} (${r.role_label}): ${r.diffCount} change${r.diffCount === 1 ? '' : 's'}`);
    const list = names.length > 15 ? [...names.slice(0, 15), `… and ${names.length - 15} more`] : names;
    if (!window.confirm(
      `Give ${differing.length} ${differing.length === 1 ? 'person' : 'people'} exactly what their role has?\n\n${list.join('\n')}\n\n`
      + 'Pages the role has are switched on and pages it does not have are switched off. The people and clients picked for them stay.',
    )) return;
    setMatching(true);
    try {
      const { data } = await api.post('/role-admin/apply-roles');
      toast.success(data?.message || 'Everyone now matches their role');
      await loadAll();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not apply the roles');
    } finally {
      setMatching(false);
    }
  };

  const stats = useMemo(() => {
    const withRole = rows.filter((r) => r.hasRole);
    return {
      people: rows.length,
      roles: roles.length,
      match: withRole.filter((r) => !r.diffCount).length,
      differ: withRole.filter((r) => r.diffCount).length,
    };
  }, [rows, roles]);

  /* ───────── one person ───────── */
  if (personId) {
    const isAdminUser = (selectedUser?.role || '').toLowerCase() === 'admin';
    const pageStats = pageCount(surface, permissions);
    const risky = [...HIGH_RISK_FLAGS].filter((f) => permissions?.[f] === true);
    const deptLabels = (selectedUser?.departments || []).map((d) => currentDepartments().label(d)).filter(Boolean);
    const name = selectedUser ? (selectedUser.full_name || selectedUser.email) : '—';
    return (
      <PageShell>
        <PageBanner icon={ShieldCheck} eyebrow="Admin" title="Permission Matrix" subtitle="Set access once on a role, give it to everyone with that role, and see who differs." />
        <button type="button" onClick={leavePerson} className="inline-flex items-center gap-1 text-sm font-semibold text-blue-700 hover:underline dark:text-blue-300"><ArrowLeft className="h-4 w-4" />All people</button>
        {loading || (!selectedUser && users.length === 0) ? <LoadingState label="Loading…" /> : !selectedUser ? (
          <p className="border border-slate-200 bg-white p-6 text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-900">This person could not be found.</p>
        ) : (
          <div className="min-w-0 space-y-4 pb-20">
            <div className="flex flex-wrap items-center justify-between gap-3 border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900" data-testid="person-header">
              <div className="flex min-w-0 items-center gap-3">
                <UserAvatar user={selectedUser} size={52} />
                <div className="min-w-0">
                  <div className="truncate text-lg font-extrabold text-slate-800 dark:text-slate-100">{name}</div>
                  <div className="text-xs text-slate-500">
                    {selectedUser.email} · {selectedUser.role_label || selectedUser.roleKey}{deptLabels.length ? ` · ${deptLabels.join(', ')}` : ''}
                    {pageStats.total > 0 && <> · <b className="text-emerald-700 dark:text-emerald-400">{pageStats.on} of {pageStats.total} pages on</b></>}
                    {' · '}{risky.length === 0 ? <b className="text-emerald-700 dark:text-emerald-400">No high-risk access</b> : <b className="text-amber-700 dark:text-amber-400">{risky.length} high-risk on</b>}
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <MatchChip row={selectedUser} />
                {selectedUser.is_super_admin ? (
                  <span className="bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white dark:bg-slate-200 dark:text-slate-900">Super Admin · licence owner</span>
                ) : <select value={selectedUser.roleKey} onChange={(e) => changeRole(e.target.value)} aria-label="Change role"
                  className="border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
                  {!roleChoices.some((r) => r.key === selectedUser.roleKey) && <option value={selectedUser.roleKey}>{selectedUser.role_label || selectedUser.roleKey}</option>}
                  {roleChoices.map((r) => <option key={r.key} value={r.key}>Role: {r.label}</option>)}
                </select>}
              </div>
            </div>
            {permissionsLoading ? (
              <div className="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"><LoadingState label="Loading permissions…" /></div>
            ) : (
              <PersonPermissionEditor key={personId} permissions={permissions} setPermissions={setPermissions} surface={surface} grants={grants}
                users={users} clients={clients} userId={personId} roleKey={selectedUser.roleKey}
                name={selectedUser.full_name?.split(' ')[0] || 'they'} isAdminUser={isAdminUser} disabled={isAdminUser} />
            )}
          </div>
        )}
        {changes > 0 && !isAdminUser && (
          <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 bg-[#0f2a5c] px-5 py-3 text-white shadow-xl">
            <div className="text-sm"><b>{changes} unsaved change{changes === 1 ? '' : 's'}</b><span className="ml-2 opacity-75">for {name}</span></div>
            <div className="flex gap-2">
              <button type="button" onClick={() => setPermissions(baseline)} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10">Discard</button>
              <button type="button" onClick={handleSave} disabled={saving} className="border px-4 py-1.5 text-sm font-semibold text-white disabled:opacity-60">{saving ? 'Saving…' : 'Save permissions'}</button>
            </div>
          </div>
        )}
      </PageShell>
    );
  }

  /* ───────── roles + people ───────── */
  return (
    <PageShell>
      <PageBanner icon={ShieldCheck} eyebrow="Admin" title="Permission Matrix" subtitle="Set access once on a role, give it to everyone with that role, and see who differs." />
      {loading ? <LoadingState label="Loading permission matrix…" /> : (
        <>
          <StatRow items={[
            { icon: UsersIcon, label: 'People', value: stats.people, color: '#1F6FB2' },
            { icon: Fingerprint, label: 'Roles', value: stats.roles, color: '#7C3AED' },
            { icon: CheckCircle2, label: 'Match their role', value: stats.match, color: '#059669' },
            { icon: AlertTriangle, label: 'Differ from role', value: stats.differ, color: '#D97706' },
          ]} />
          {differing.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200" data-testid="match-everyone">
              <span><b>{differing.length} {differing.length === 1 ? 'person has' : 'people have'} access that differs from their role.</b> The role is the benchmark: bring everyone in line in one step.</span>
              <button type="button" onClick={matchEveryone} disabled={matching} className="bg-[#0f2a5c] px-4 py-2 text-xs font-semibold text-white disabled:opacity-60">{matching ? 'Applying…' : 'Make everyone match their role'}</button>
            </div>
          )}
          <div className="onx-tabs flex flex-wrap gap-2 border-b border-slate-200 pb-2 dark:border-slate-700" role="tablist">
            {TABS.map((t) => {
              const Icon = t.icon;
              const active = tab === t.key;
              const count = t.key === 'roles' ? stats.roles : stats.people;
              return (
                <button key={t.key} type="button" role="tab" aria-selected={active} onClick={() => go({ tab: t.key })}
                  className={`inline-flex items-center gap-2 px-4 py-2 text-sm font-semibold ${active ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'}`}>
                  <Icon className="h-4 w-4" />{t.label}
                  <span className={`px-1.5 text-[11px] font-bold ${active ? 'bg-white/20' : 'bg-slate-100 text-slate-500 dark:bg-slate-800'}`}>{count}</span>
                </button>
              );
            })}
          </div>
          {tab === 'roles'
            ? <RolesPanel roles={roles} grants={grants} surface={surface} rows={rows} reload={loadAll} onOpenPerson={(id) => go({ tab: 'people', person: id })} />
            : <PeopleTable rows={rows} roles={roles} onOpen={(id) => go({ tab: 'people', person: id })} />}
        </>
      )}
    </PageShell>
  );
}
