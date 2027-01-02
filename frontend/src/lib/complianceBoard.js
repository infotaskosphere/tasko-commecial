// What a compliance looks like on the tracker board: its state, its order, and which department it belongs to.
export const DEPARTMENTS = [
  ['ROC', 'ROC / MCA'], ['GST', 'GST'], ['ITR', 'Income Tax'], ['TDS', 'TDS / TCS'],
  ['AUDIT', 'Audit'], ['PF_ESIC', 'PF / ESIC'], ['PT', 'Professional Tax'], ['OTHER', 'Other'],
];
export const DEPARTMENT_LABEL = Object.fromEntries(DEPARTMENTS);

export const STATE = {
  late: { label: 'Overdue', color: '#EF4444', bg: '#fef2f2', text: '#b91c1c' },
  soon: { label: 'Due in 30 days', color: '#F59E0B', bg: '#fffbeb', text: '#b45309' },
  later: { label: 'Later', color: '#1F6FB2', bg: '#eff6ff', text: '#1d4ed8' },
  done: { label: 'All done', color: '#1FAF5A', bg: '#f0fdf4', text: '#15803d' },
  closed: { label: 'Closed', color: '#94a3b8', bg: '#e2e8f0', text: '#475569' },
};
const ORDER = { late: 0, soon: 1, later: 2, done: 3, closed: 4 };

const dayNumber = (value) => {
  const [y, m, d] = String(value || '').slice(0, 10).split('-').map(Number);
  return y && m && d ? Math.round(Date.UTC(y, m - 1, d) / 86400000) : null;
};
/** Days from today to a date ("2027-01-31"): negative when it has passed, null without a date. */
export function daysTo(value, now = new Date()) {
  const day = dayNumber(value);
  return day === null ? null : day - Math.round(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000);
}

/** closed = put away by a person; done = every client filed; the rest by due date. */
export function stateOf(item, now = new Date()) {
  const s = item._stats || {};
  const left = Math.max(0, (s.total || 0) - (s.done || 0) - (s.na || 0));
  const days = daysTo(item.due_date, now);
  const key = item.is_closed ? 'closed' : s.total && !left ? 'done' : days === null ? 'later' : days < 0 ? 'late' : days <= 30 ? 'soon' : 'later';
  return { key, left, days };
}

export function whenText({ key, days }) {
  if (key === 'closed') return 'Closed';
  if (key === 'done') return 'All done';
  if (days === null) return 'No due date';
  if (days === 0) return 'Due today';
  const n = Math.abs(days);
  return `${n} day${n === 1 ? '' : 's'} ${days < 0 ? 'late' : 'left'}`;
}

/** Most urgent first; finished and closed ones at the end. */
export function byUrgency(a, b) {
  const x = stateOf(a), y = stateOf(b);
  return ORDER[x.key] - ORDER[y.key] || (x.days ?? 99999) - (y.days ?? 99999) || String(a.name).localeCompare(String(b.name));
}

/** One lane per department that has something to show; each lane knows its figures. */
export function lanesOf(items) {
  return DEPARTMENTS.map(([key, label]) => {
    const list = items.filter(i => (DEPARTMENT_LABEL[i.category] ? i.category : 'OTHER') === key).sort(byUrgency);
    const sum = (k) => list.reduce((n, i) => n + (i._stats?.[k] || 0), 0);
    const total = sum('total') - sum('na');
    return { key, label, items: list, pct: total ? Math.round((sum('done') / total) * 100) : 0, late: list.filter(i => stateOf(i).key === 'late').length };
  }).filter(l => l.items.length);
}
