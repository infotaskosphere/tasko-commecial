/**
 * Who is who in a licensed company.
 *  - Super Admin   : the administrator the licence was issued to (identity_type "licensee_admin").
 *                    There is exactly one per licensee and it cannot be assigned from the role list.
 *  - Platform Owner: the software seller's account.
 */
const norm = (v) => String(v?.value ?? v ?? '').trim().toLowerCase();

export const isSuperAdminUser = (u) =>
  !!u && (norm(u.identity_type) === 'licensee_admin' || u.is_super_admin === true) && (norm(u.role) === 'admin' || u.is_super_admin === true);

export const isPlatformOwnerUser = (u) =>
  !!u && (
    u.is_platform_owner === true || u.isPlatformOwner === true ||
    norm(u.identity_type).startsWith('platform_owner') ||
    ['platform_owner', 'superadmin', 'saas_admin'].includes(norm(u.role))
  );

export const IDENTITY = {
  platform_owner: { key: 'platform_owner', label: 'Platform Owner', color: '#4F46E5', bg: '#EEF2FF' },
  super_admin: { key: 'super_admin', label: 'Super Admin', color: '#D97706', bg: '#FEF3C7' },
};

/** 'platform_owner' | 'super_admin' | null */
export const identityKind = (u) => (isPlatformOwnerUser(u) ? 'platform_owner' : isSuperAdminUser(u) ? 'super_admin' : null);

// Role tags (Super Admin, Admin, Manager, Staff) are shown only to Admins, the Super Admin and the Platform Owner.
// AuthContext says who is looking; tags drawn by a page carry data-role-tag and are hidden by role-tags.css.
let viewer = null;
export const canSeeRoleTags = (u = viewer) => !!u && (norm(u.role) === 'admin' || isSuperAdminUser(u) || isPlatformOwnerUser(u));
export const setRoleViewer = (u) => {
  viewer = u || null;
  if (typeof document !== 'undefined') document.documentElement.classList.toggle('hide-role-tags', !canSeeRoleTags());
};
/** identityKind, but only for people allowed to see the tag. */
export const shownIdentity = (u) => (canSeeRoleTags() ? identityKind(u) : null);

/** Text to show instead of the plain role: "Super Admin", "Platform Owner" or the role itself. */
export const roleLabel = (u, fallback) => {
  if (!canSeeRoleTags()) return '';
  const k = identityKind(u);
  if (k) return IDENTITY[k].label;
  const r = fallback ?? u?.role;
  const s = norm(r);
  return s ? s.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : '';
};
