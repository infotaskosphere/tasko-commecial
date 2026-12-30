// Admin > Roles is the benchmark. The server says what each role puts on a person ("grant"); Permission
// Governance and Users apply it, compare against it and count pages with the helpers below, so the screens
// cannot drift apart.
import api from '@/lib/api';
import { INHERITED_PERMISSION_FLAGS } from '@/lib/commercialPermissionMatrix';

/** A part of a page that was never set opens exactly when its page does, so it is shown that way. */
export function withInherited(perms) {
  const out = { ...(perms || {}) };
  Object.entries(INHERITED_PERMISSION_FLAGS).forEach(([part, parent]) => {
    if (out[part] === undefined || out[part] === null) {
      if (typeof out[parent] === 'boolean') out[part] = out[parent];
    }
  });
  return out;
}

/** [{ key, label, base_role, permissions, governance_matrix, data_scope }] */
export async function fetchRoleGrants() {
  const { data } = await api.get('/role-admin/role-grants');
  return Array.isArray(data) ? data : [];
}

/** A person's permissions after taking a role. The people and clients picked for them, password
 *  departments and other options are not part of a role, so they stay as they were. */
export function applyRole(current, grant) {
  const rows = Object.fromEntries(Object.entries(current?.governance_matrix || {})
    .filter(([key]) => key.startsWith('platform_console.')));
  const next = { ...(current || {}), ...grant.permissions, governance_matrix: { ...rows, ...grant.governance_matrix } };
  if (Object.keys(grant.data_scope || {}).length) next.data_scope = { ...(current?.data_scope || {}), ...grant.data_scope };
  return next;
}

/** The actions a person really holds on a page (same rule as the server when no ticks were saved). */
export function actionsOn(perms, matrixKey, page) {
  const saved = perms?.governance_matrix?.[matrixKey];
  if (Array.isArray(saved)) return (page.actions || []).filter((a) => saved.includes(a));
  if (!perms?.[page.flag]) return [];
  const manage = page.flag.startsWith('can_view_') ? page.flag.replace('can_view_', 'can_manage_') : null;
  const manageOff = manage && Object.prototype.hasOwnProperty.call(perms, manage) && perms[manage] !== true;
  return (page.actions || []).filter((a) => a === 'view' || a === 'export' || !manageOff);
}

/** "31 of 85 pages on": the one count every permission screen shows. */
export function pageCount(surface, perms) {
  const pages = (surface || []).flatMap((m) => m.pages || []);
  const held = withInherited(perms);
  return { on: pages.filter((p) => held[p.flag]).length, total: pages.length };
}

/** Where a person differs from their role: pages switched differently, pages with different ticks, reach. */
export function roleDifferences(perms, grant, surface) {
  const out = { pages: [], actions: [], reach: [] };
  if (!grant) return out;
  (surface || []).forEach((m) => (m.pages || []).forEach((p) => {
    const mine = !!perms?.[p.flag];
    const role = !!grant.permissions?.[p.flag];
    const name = `${m.label}: ${p.label}`;
    if (mine !== role) { out.pages.push(`${name} (${role ? 'role has it on' : 'role has it off'})`); return; }
    if (!mine) return;
    const key = `${m.module}.${p.flag}`;
    if (actionsOn(perms, key, p).join() !== actionsOn(grant, key, p).join()) out.actions.push(name);
  }));
  Object.entries(grant.data_scope || {}).forEach(([action, level]) => {
    if (perms?.data_scope?.[action] !== level) out.reach.push(`${action} (role: ${level === 'office' ? 'full office' : level})`);
  });
  return out;
}

/** One row per person for Permission Matrix: their role's grant, how many pages they have on, their reach for
 *  View / Create / Edit / Delete and where they differ from the role (the same comparison the person editor shows). */
export function buildPeopleRows(users, grants, surface, scopeLevel) {
  const byKey = new Map((grants || []).map((g) => [g.key, g]));
  return (users || []).map((u) => {
    const key = u.role_key || u.role;
    const grant = byKey.get(key) || null;
    const perms = withInherited(u.permissions || {});
    const pages = pageCount(surface, perms);
    const diff = grant ? roleDifferences(perms, grant, surface) : { pages: [], actions: [], reach: [] };
    const count = diff.pages.length + diff.actions.length + diff.reach.length;
    const reach = {};
    ['view', 'create', 'edit', 'delete'].forEach((a) => { reach[a] = scopeLevel(perms, perms.data_scope, a); });
    return { ...u, roleKey: key, hasRole: !!grant, pagesOn: pages.on, pagesTotal: pages.total, reach, diff, diffCount: count };
  });
}
