// ROC Sphere's three annual compliance parts in the Permission Matrix. A part never set by an admin follows ROC Sphere.
// The server checks the same ticks; this only keeps tabs and buttons that would be refused off the screen.
const FLAGS = { pvt: 'can_view_roc_pvt', s8: 'can_view_roc_s8', llp: 'can_view_roc_llp' };

export function mayRoc(user, part, action = 'view') {
  const flag = FLAGS[part];
  if (!flag || String(user?.role || '').toLowerCase() === 'admin') return true;
  if (user?.permissions?.[flag] === false) return false;
  const actions = user?.permissions?.governance_matrix?.[`compliance.${flag}`];
  return !Array.isArray(actions) || actions.includes(action);
}
