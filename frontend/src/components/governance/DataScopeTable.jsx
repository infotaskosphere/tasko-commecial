// Reach of View / Create / Edit / Delete: None, Self, Team or Full office.
// Shared by Roles › Permissions (a role's default) and Permission Governance (one person).
// Choices are stored in `data_scope` and checked by the server; the older on/off flags are kept
// in step so screens that still read them behave the same.
import React from 'react';
import { Check, Minus } from 'lucide-react';

export const SCOPE_LISTS = ['view_other_tasks', 'view_other_attendance', 'view_other_reports', 'view_other_todos', 'view_other_activity', 'view_other_visits'];
const OFFICE_FLAGS = ['can_view_all_tasks', 'can_view_all_clients', 'can_view_all_leads'];

const LEVELS = [
  { id: 'none', title: 'None', text: 'not allowed' },
  { id: 'self', title: 'Self', text: 'own work only' },
  { id: 'team', title: 'Team', text: 'department and people picked' },
  { id: 'office', title: 'Full office', text: 'everyone’s' },
];
const ROWS = [
  { id: 'view', title: 'View', note: 'see records', noNone: true },
  { id: 'create', title: 'Create', note: 'add records, assign to others' },
  { id: 'edit', title: 'Edit / Update', note: 'change records' },
  { id: 'delete', title: 'Delete', note: 'high risk' },
];

const legacyLevel = (perms, action) => {
  const p = perms || {};
  if (action === 'view') {
    if (p.can_view_all_tasks === true) return 'office';
    return SCOPE_LISTS.some((k) => (p[k] || []).length) ? 'team' : 'self';
  }
  if (action === 'create') return p.can_assign_tasks === true ? 'team' : 'self';
  if (action === 'edit') return p.can_edit_tasks === true || p.can_edit_clients === true ? 'office' : 'self';
  return p.can_delete_tasks === true || p.can_delete_data === true ? 'office' : 'self';
};
export const scopeLevel = (perms, scope, action) => (scope && scope[action]) || legacyLevel(perms, action);

export default function DataScopeTable({ perms, setPerms, scope, setScope, users = [], selectedUserId, allowPeople = false, disabled = false, name = 'they', title, forRole = false }) {
  // A role only holds the reach an admin has picked for it; anything left unpicked is not changed on people.
  const level = (action) => (forRole ? scope?.[action] : scopeLevel(perms, scope, action));
  const teamOn = ROWS.some((r) => level(r.id) === 'team');
  const teamIds = perms?.view_other_tasks || [];

  const choose = (action, next) => {
    if (disabled) return;
    if (forRole) {
      setScope((prev) => {
        const out = { ...(prev || {}), [action]: next };
        if (prev?.[action] === next) delete out[action];   // click the picked box again to leave it unpicked
        return out;
      });
      return;
    }
    setScope((prev) => ({ ...(prev || {}), [action]: next }));
    setPerms((prev) => {
      const out = { ...prev };
      if (action === 'view') {
        OFFICE_FLAGS.forEach((f) => { out[f] = next === 'office'; });
        if (allowPeople && next === 'self') SCOPE_LISTS.forEach((k) => { out[k] = []; });
      } else if (action === 'create') {
        out.can_assign_tasks = next === 'team' || next === 'office';
      } else if (action === 'edit') {
        out.can_edit_tasks = next === 'office';
        out.can_edit_clients = next === 'office';
      } else {
        out.can_delete_tasks = next === 'office';
        out.can_delete_data = next === 'office';
      }
      return out;
    });
  };

  const togglePerson = (id) => setPerms((prev) => {
    const has = (prev.view_other_tasks || []).includes(id);
    const out = { ...prev };
    SCOPE_LISTS.forEach((k) => {
      const cur = Array.isArray(prev[k]) ? prev[k] : [];
      out[k] = has ? cur.filter((x) => x !== id) : [...new Set([...cur, id])];
    });
    return out;
  });

  return (
    <section className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900" data-testid="scope-card">
      <div className="border-b border-slate-200 p-4 dark:border-slate-700">
        <h3 className="text-sm font-bold">{title || `Whose data can ${name} see and change?`}</h3>
        <p className="text-xs text-slate-500">Pick the widest reach for each action. Applies to tasks and clients (View also covers leads, todos, attendance, reports, activity and visits).</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-slate-50 dark:bg-slate-800/60">
              <th style={{ width: 230 }} className="px-5 py-2.5 text-left text-[10.5px] font-bold uppercase tracking-wider text-slate-500">Action</th>
              {LEVELS.map((l) => (
                <th key={l.id} className="px-2 py-2.5 text-center text-[10.5px] font-bold uppercase tracking-wider text-slate-500">
                  {l.title}<span className="block text-[10px] font-normal normal-case tracking-normal text-slate-400">{l.text}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => (
              <tr key={r.id} className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-5 py-3"><span className="font-semibold">{r.title}</span><span className="ml-2 text-[11px] text-slate-400">{r.note}</span>{forRole && !level(r.id) && <span className="block text-[11px] text-amber-700">Not picked: each person keeps their own</span>}</td>
                {LEVELS.map((l) => {
                  const on = level(r.id) === l.id;
                  return (
                    <td key={l.id} className="px-2 py-3 text-center">
                      {r.noNone && l.id === 'none' ? <Minus className="mx-auto h-3.5 w-3.5 text-slate-300" /> : (
                        <button type="button" disabled={disabled} onClick={() => choose(r.id, l.id)} aria-pressed={on} aria-label={`${r.title}: ${l.title}`}
                          style={{ borderRadius: 0 }}
                          className={`inline-flex h-[18px] w-[18px] items-center justify-center border-[1.5px] ${on ? 'border-[#0f2a5c] bg-[#0f2a5c] text-white' : 'border-slate-300 bg-white text-transparent hover:border-slate-400 dark:border-slate-600 dark:bg-slate-900'} ${disabled ? 'cursor-not-allowed opacity-40' : ''}`}>
                          <Check className="h-3 w-3" />
                        </button>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {teamOn && (
        <div className="border-t border-slate-100 p-4 dark:border-slate-800">
          {allowPeople ? (
            <>
              <div className="mb-2 text-xs font-semibold text-slate-600">Team also includes these people <span className="font-normal text-slate-400">· {teamIds.length} picked · everyone in {name === 'they' ? 'their' : 'the'} department is included</span></div>
              <div className="flex flex-wrap gap-2">
                {users.filter((u) => u.id !== selectedUserId).map((u) => {
                  const active = teamIds.includes(u.id);
                  return (
                    <button key={u.id} type="button" disabled={disabled} onClick={() => togglePerson(u.id)} aria-pressed={active}
                      className={`border px-3 py-1.5 text-xs font-semibold ${active ? 'border-[#0f2a5c] bg-[#0f2a5c] text-white' : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'}`}>
                      {active ? '✓ ' : ''}{u.full_name || u.email}
                    </button>
                  );
                })}
              </div>
            </>
          ) : <p className="text-xs text-slate-500">Team means everyone in the person’s own department. Add specific people on each person’s page under Permission Governance.</p>}
        </div>
      )}
    </section>
  );
}
