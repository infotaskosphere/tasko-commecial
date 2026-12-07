// ActivityScopePicker — whose activity a user may see in the Activity Tracker.
//
// Writes the `view_other_activity` list:
//   []            → only their own activity
//   [id, id, …]   → their own plus the people picked
//   ['*']         → everyone in the firm
// The list only matters while "Activity Tracker — Team Activity" (can_view_staff_activity) is on;
// the server ignores it otherwise.
import React, { useEffect, useMemo, useState } from 'react';
import { Search, Check } from 'lucide-react';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

export const ALL_PEOPLE = '*';

export function activityScopeMode(list) {
  const ids = Array.isArray(list) ? list.filter(Boolean) : [];
  if (ids.includes(ALL_PEOPLE)) return 'all';
  return ids.length ? 'some' : 'own';
}

const MODES = [
  { id: 'own', label: 'Only their own' },
  { id: 'some', label: 'Selected people' },
  { id: 'all', label: 'Everyone in the firm' },
];

export default function ActivityScopePicker({ value, onChange, users: usersProp, excludeId, disabled = false, compact = false }) {
  const isDark = useDark();
  const list = useMemo(() => (Array.isArray(value) ? value.filter(Boolean).map(String) : []), [value]);
  const [mode, setMode] = useState(() => activityScopeMode(list));
  const [fetched, setFetched] = useState(null);
  const [q, setQ] = useState('');

  // Follow outside changes (another tab of the same dialog, a template, a reload).
  useEffect(() => {
    const next = activityScopeMode(list);
    if (next !== 'own' || mode !== 'some') setMode(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.join('|')]);

  useEffect(() => {
    if (usersProp || mode !== 'some' || fetched) return undefined;
    let alive = true;
    api.get('/users').then(({ data }) => {
      if (alive) setFetched(Array.isArray(data) ? data : (data?.users || []));
    }).catch(() => { if (alive) setFetched([]); });
    return () => { alive = false; };
  }, [usersProp, mode, fetched]);

  const people = useMemo(() => {
    const all = (usersProp || fetched || []).filter((u) => u && u.id && String(u.id) !== String(excludeId || ''));
    const s = q.trim().toLowerCase();
    return s ? all.filter((u) => `${u.full_name || ''} ${u.email || ''}`.toLowerCase().includes(s)) : all;
  }, [usersProp, fetched, excludeId, q]);

  const picked = list.filter((x) => x !== ALL_PEOPLE);

  const choose = (id) => {
    if (disabled) return;
    setMode(id);
    if (id === 'own') onChange([]);
    else if (id === 'all') onChange([ALL_PEOPLE]);
    else onChange(picked);
  };
  const togglePerson = (id) => {
    if (disabled) return;
    const sid = String(id);
    onChange(picked.includes(sid) ? picked.filter((x) => x !== sid) : [...picked, sid]);
  };

  const border = isDark ? 'border-slate-700' : 'border-slate-200';
  const idle = isDark ? 'bg-slate-900 text-slate-300 hover:bg-slate-800' : 'bg-white text-slate-600 hover:bg-slate-50';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';

  return (
    <div className={compact ? '' : 'mt-3'} data-testid="activity-scope">
      <p className={`text-[11px] font-semibold mb-1.5 ${muted}`}>Whose activity can they see?</p>
      <div className={`inline-flex flex-wrap border ${border}`} role="radiogroup" aria-label="Whose activity can they see">
        {MODES.map((m) => {
          const on = mode === m.id;
          return (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={on}
              disabled={disabled}
              onClick={() => choose(m.id)}
              className={`px-2.5 py-1.5 text-[11px] font-semibold border-r last:border-r-0 ${border} transition-colors disabled:opacity-50 ${on ? 'text-white' : idle}`}
              style={on ? { background: '#1F6FB2' } : undefined}
            >
              {m.label}
            </button>
          );
        })}
      </div>

      {mode === 'some' && (
        <div className={`mt-2 border ${border} ${isDark ? 'bg-slate-900/60' : 'bg-white'}`}>
          <div className={`flex items-center gap-2 px-2 py-1.5 border-b ${border}`}>
            <Search className={`w-3.5 h-3.5 ${muted}`} />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Find a person"
              className={`flex-1 bg-transparent text-[12px] outline-none ${isDark ? 'text-slate-100' : 'text-slate-800'}`}
            />
            <span className={`text-[10px] font-semibold ${muted}`}>{picked.length} picked</span>
          </div>
          <div className="max-h-44 overflow-y-auto p-1.5 flex flex-wrap gap-1.5">
            {!usersProp && fetched === null && <span className={`text-[11px] px-1 ${muted}`}>Loading people…</span>}
            {(usersProp || fetched) && people.length === 0 && <span className={`text-[11px] px-1 ${muted}`}>No one to pick.</span>}
            {people.map((u) => {
              const on = picked.includes(String(u.id));
              return (
                <button
                  key={u.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => togglePerson(u.id)}
                  className={`inline-flex items-center gap-1 px-2 py-1 text-[11px] font-semibold border transition-colors disabled:opacity-50 ${on ? 'text-white border-transparent' : `${border} ${idle}`}`}
                  style={on ? { background: '#1F6FB2' } : undefined}
                >
                  {on && <Check className="w-3 h-3" />}
                  {u.full_name || u.email}
                </button>
              );
            })}
          </div>
        </div>
      )}
      {mode === 'all' && (
        <p className={`text-[11px] mt-1.5 ${muted}`}>They will see every person in your firm, including people added later.</p>
      )}
      {mode === 'own' && (
        <p className={`text-[11px] mt-1.5 ${muted}`}>They will see only their own activity.</p>
      )}
    </div>
  );
}
