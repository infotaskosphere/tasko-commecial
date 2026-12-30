// PermissionMatrix.jsx — Admin → Permission Matrix.
// One person at a time. The editor is the same component Users uses (PersonPermissionEditor) and saves the
// same /users/{id}/permissions payload, with Admin > Roles as the benchmark.

import React, { useEffect, useMemo, useState } from 'react';
import { Search, ShieldCheck, KeyRound } from 'lucide-react';
import { Input } from '@/components/ui/input';
import api from '@/lib/api';
import { toast } from 'sonner';
import { PageShell, PageBanner, LoadingState, EmptyState } from '@/components/ui/PageKit';
import PersonPermissionEditor from '@/components/governance/PersonPermissionEditor';
import { HIGH_RISK_FLAGS } from '@/lib/permissionGuidance';
import { currentDepartments } from '@/lib/departments';
import { roleLabel } from '@/lib/userIdentity';
import { fetchRoleGrants, pageCount, withInherited } from '@/lib/roleTemplates';
import UserAvatar from '@/components/UserAvatar';

export default function PermissionMatrix() {
  const [users, setUsers] = useState([]);
  const [clients, setClients] = useState([]);
  const [selectedUserId, setSelectedUserId] = useState(null);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [permissionsLoading, setPermissionsLoading] = useState(false);
  const [permissions, setPermissions] = useState({});
  const [baseline, setBaseline] = useState({});
  const [saving, setSaving] = useState(false);
  const [grants, setGrants] = useState([]);
  const [surface, setSurface] = useState([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  useEffect(() => { api.get('/role-admin/permission-surface').then(({ data }) => setSurface(data?.modules || data || [])).catch(() => {}); }, []);
  useEffect(() => { fetchRoleGrants().then(setGrants).catch(() => toast.error('Could not load the roles')); }, []);

  useEffect(() => {
    (async () => {
      try {
        const [{ data: userData }, { data: clientData }] = await Promise.all([
          api.get('/users'),
          api.get('/clients/names'),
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
        const next = withInherited(data);
        setPermissions(next);
        setBaseline(next);
        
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

  const editingName = selectedUser ? (selectedUser.full_name || selectedUser.email) : '—';

  const changes = useMemo(() => {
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
  }, [permissions, baseline]);

  const handleSave = async () => {
    if (!selectedUserId || saving) return;
    setSaving(true);
    try {
      await api.put(`/users/${selectedUserId}/permissions`, permissions);
      // show what was really stored (the licence can hold a page back)
      const { data: stored } = await api.get(`/users/${selectedUserId}/permissions`);
      setPermissions(withInherited(stored));
      setBaseline(withInherited(stored));
      toast.success('Permissions updated');
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not save permissions');
    } finally {
      setSaving(false);
    }
  };

  const pageStats = useMemo(() => pageCount(surface, permissions), [surface, permissions]);
  const risky = useMemo(() => [...HIGH_RISK_FLAGS].filter((f) => permissions?.[f] === true), [permissions]);

  const deptLabels = (selectedUser?.departments || []).map((d) => currentDepartments().label(d)).filter(Boolean);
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
                </div>

                <PersonPermissionEditor key={selectedUserId} permissions={permissions} setPermissions={setPermissions} surface={surface} grants={grants}
                  users={users} clients={clients} userId={selectedUserId} roleKey={selectedUser?.role_key || selectedUser?.role}
                  name={selectedUser?.full_name?.split(' ')[0] || 'they'} isAdminUser={isAdminUser} />
              </>
            )}
          </div>
        </div>
      )}

      {changes > 0 && selectedUserId && (
        <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 bg-[#0f2a5c] px-5 py-3 text-white shadow-xl">
          <div className="text-sm"><b>{changes} unsaved change{changes === 1 ? '' : 's'}</b><span className="ml-2 opacity-75">for {editingName}</span></div>
          <div className="flex gap-2">
            <button type="button" onClick={() => { setPermissions(baseline);  }} className="border border-white/50 px-4 py-1.5 text-sm font-semibold hover:bg-white/10">Discard</button>
            <button type="button" onClick={handleSave} disabled={saving} className="border px-4 py-1.5 text-sm font-semibold text-white disabled:opacity-60">{saving ? 'Saving…' : 'Save permissions'}</button>
          </div>
        </div>
      )}
    </PageShell>
  );
}
