// Live role templates: what an admin saved for each role on Admin > Roles, so Permission Governance
// and Users start from the same defaults. Falls back to the built-in copy if the call fails.
import api from '@/lib/api';
import { DEFAULT_ROLE_PERMISSIONS, EMPTY_PERMISSIONS } from '@/lib/permissionTemplates';

/** [{ key, label, permissions }] — permissions is the full flag set plus governance_matrix. */
export async function fetchRoleTemplates() {
  try {
    const { data } = await api.get('/role-admin/roles');
    if (!Array.isArray(data)) throw new Error('bad shape');
    return data.map((r) => ({
      key: r.key,
      label: r.label || r.key,
      permissions: {
        ...(DEFAULT_ROLE_PERMISSIONS[r.base_role] || EMPTY_PERMISSIONS),
        ...(r.permissions || {}),
        governance_matrix: r.governance_matrix || {},
      },
    }));
  } catch {
    return Object.keys(DEFAULT_ROLE_PERMISSIONS).map((key) => ({
      key,
      label: key.charAt(0).toUpperCase() + key.slice(1),
      permissions: { ...DEFAULT_ROLE_PERMISSIONS[key] },
    }));
  }
}
