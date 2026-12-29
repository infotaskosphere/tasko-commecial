// Admin-menu pages an administrator can hand to a staff member. The server applies the same rule on every request.
export function hasAdminPageTick(user, flag, action = 'view') {
  if (user?.role === 'admin') return true;
  if (user?.permissions?.[flag] !== true) return false;
  const actions = user.permissions.governance_matrix?.[`admin.${flag}`];
  return !Array.isArray(actions) || actions.includes(action);
}
