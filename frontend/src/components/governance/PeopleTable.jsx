// PeopleTable — the People tab of Permission Matrix: everyone in one table (role, pages on, reach for View / Create /
// Edit / Delete, and whether they match their role). Click a row to open the person's editor.
import React, { useMemo, useState } from 'react';
import { Search, CheckCircle2, AlertTriangle, ChevronRight } from 'lucide-react';
import UserAvatar from '@/components/UserAvatar';

const LEVEL = { none: 'None', self: 'Self', team: 'Team', office: 'Office' };
const LEVEL_CLR = {
  none: 'bg-slate-100 text-slate-400 dark:bg-slate-800 dark:text-slate-500',
  self: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
  team: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  office: 'bg-violet-50 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300',
};
const TH = { background: 'transparent', padding: '10px 12px', borderBottom: '1px solid rgba(148,163,184,.35)' };
const TD = { padding: '10px 12px', borderBottom: '1px solid rgba(148,163,184,.2)' };

export function MatchChip({ row, compact = false }) {
  if (!row.hasRole) return <span className="inline-flex items-center whitespace-nowrap bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-500 dark:bg-slate-800 dark:text-slate-400">No role to compare</span>;
  if (row.diffCount) {
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-700 dark:bg-amber-950/50 dark:text-amber-300">
        <AlertTriangle className="h-3 w-3" />{compact ? `${row.diffCount} differ` : `${row.diffCount} difference${row.diffCount === 1 ? '' : 's'}`}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
      <CheckCircle2 className="h-3 w-3" />{compact ? 'Matches' : 'Matches role'}
    </span>
  );
}

export default function PeopleTable({ rows, roles, onOpen, initialRole = '' }) {
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('all');
  const [role, setRole] = useState(initialRole);
  const counts = useMemo(() => ({
    all: rows.length,
    match: rows.filter((r) => r.hasRole && !r.diffCount).length,
    differ: rows.filter((r) => r.hasRole && r.diffCount).length,
  }), [rows]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows.filter((r) => (
      (filter === 'all' || (filter === 'match' ? r.hasRole && !r.diffCount : r.hasRole && r.diffCount))
      && (!role || r.roleKey === role)
      && (!needle || `${r.full_name || ''} ${r.email || ''} ${r.role_label || ''}`.toLowerCase().includes(needle))
    ));
  }, [rows, q, filter, role]);

  return (
    <div className="mt-4">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search people…" aria-label="Search people"
            className="w-full border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm dark:border-slate-600 dark:bg-slate-900" />
        </div>
        <div className="flex border border-slate-300 bg-white text-xs font-semibold dark:border-slate-600 dark:bg-slate-900" role="group" aria-label="Show">
          {[['all', 'All'], ['match', 'Match their role'], ['differ', 'Differ from role']].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}
              className={`border-r border-slate-300 px-3 py-2 last:border-0 dark:border-slate-600 ${filter === k ? 'bg-[#0f2a5c] text-white' : 'text-slate-600 dark:text-slate-300'}`}>
              {label} <span className="opacity-70">{counts[k]}</span>
            </button>
          ))}
        </div>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role"
          className="border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-600 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300">
          <option value="">All roles</option>
          {roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
        </select>
      </div>

      <div className="overflow-x-auto border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
        <table className="w-full text-sm" style={{ borderCollapse: 'collapse', tableLayout: 'auto', background: 'transparent', border: 0 }}>
          <thead>
            <tr className="text-left text-[11px] font-bold uppercase tracking-wide text-slate-500">
              {['Person', 'Role', 'Pages on', 'View', 'Create', 'Edit', 'Delete', 'Compared with role', ''].map((h) => <th key={h} style={TH}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id} onClick={() => onOpen(r.id)} onKeyDown={(e) => { if (e.key === 'Enter') onOpen(r.id); }} tabIndex={0}
                className="cursor-pointer hover:bg-slate-50 focus:bg-slate-50 dark:hover:bg-slate-800/50 dark:focus:bg-slate-800/50" data-testid={`person-row-${r.id}`}>
                <td style={TD}>
                  <div className="flex items-center gap-3">
                    <UserAvatar user={r} size={32} />
                    <div className="min-w-0">
                      <div className="font-semibold text-slate-800 dark:text-slate-100">{r.full_name || r.email}</div>
                      <div className="text-[11px] text-slate-400">{r.email}</div>
                    </div>
                  </div>
                </td>
                <td style={TD}><span className="whitespace-nowrap bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">{r.role_label || r.roleKey}</span></td>
                <td style={{ ...TD, minWidth: 130 }}>
                  <div className="text-xs font-bold text-slate-700 dark:text-slate-200">{r.pagesOn} <span className="font-medium text-slate-400">of {r.pagesTotal}</span></div>
                  <div className="mt-1 h-1 w-24 bg-slate-100 dark:bg-slate-800"><div className="h-1 bg-[#1F6FB2]" style={{ width: `${r.pagesTotal ? (r.pagesOn / r.pagesTotal) * 100 : 0}%` }} /></div>
                </td>
                {['view', 'create', 'edit', 'delete'].map((a) => (
                  <td key={a} style={{ ...TD, padding: '10px 8px' }}>
                    <span className={`inline-block min-w-[52px] px-2 py-0.5 text-center text-[11px] font-semibold ${LEVEL_CLR[r.reach[a]] || LEVEL_CLR.self}`}>{LEVEL[r.reach[a]] || '—'}</span>
                  </td>
                ))}
                <td style={TD}><MatchChip row={r} /></td>
                <td style={TD}><span className="inline-flex items-center gap-0.5 whitespace-nowrap text-xs font-semibold text-blue-700 dark:text-blue-300">Edit<ChevronRight className="h-3.5 w-3.5" /></span></td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr><td colSpan={9} style={TD} className="py-8 text-center text-sm text-slate-400">No one matches these filters.</td></tr>
            )}
          </tbody>
        </table>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-2.5 text-[11px] text-slate-500 dark:border-slate-800">
          <span>Showing {shown.length} of {rows.length} people. Click a person to change their access.</span>
          <span>Reach: <b>Self</b> own work · <b>Team</b> department and picked people · <b>Office</b> everyone’s</span>
        </div>
      </div>
    </div>
  );
}
