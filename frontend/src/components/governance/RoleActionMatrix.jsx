// Roles › Permissions editor: modules on the left, a page × action table on the right.
// Every module and page of the permission catalogue is listed; a box is shown only for the
// actions a page really has (a dash otherwise). Page on/off still lives in the plain flags;
// per-page actions live in `governance_matrix` ("<module>.<page_flag>" -> ["view", "edit", ...]).
import React, { useMemo, useState } from 'react';
import { Check, Search, Minus } from 'lucide-react';
import { isHighRisk, actionNote } from '@/lib/permissionGuidance';
import { startingActions } from '@/lib/pageActions';

export const ACTION_COLUMNS = ['view', 'create', 'edit', 'delete', 'export', 'print', 'share', 'approve'];
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

function Switch({ checked, disabled, onChange, label }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`roles-toggle-switch ${checked ? 'is-checked' : ''} ${disabled ? 'is-disabled' : ''}`}
      aria-pressed={checked}
      aria-label={label}
      title={label}
    >
      <span className="roles-toggle-knob" />
    </button>
  );
}

function Box({ on, disabled, onClick, label, title }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      aria-pressed={on}
      aria-label={label}
      title={title}
      style={{ borderRadius: 0 }}
      className={`inline-flex h-[18px] w-[18px] items-center justify-center border-[1.5px] transition-colors ${
        on ? 'border-[#0f2a5c] bg-[#0f2a5c] text-white' : 'border-slate-300 bg-white text-transparent hover:border-slate-400 dark:border-slate-600 dark:bg-slate-900'
      } ${disabled ? 'cursor-not-allowed opacity-40' : ''}`}
    >
      <Check className="h-3 w-3" />
    </button>
  );
}

export default function RoleActionMatrix({ surface, perms, setPerms, matrix, setMatrix, readOnly = false, disabled = false }) {
  const [moduleKey, setModuleKey] = useState(null);
  const [query, setQuery] = useState('');
  const locked = readOnly || disabled;

  const q = query.trim().toLowerCase();
  const visibleModules = useMemo(
    () => surface.filter((m) => !q || m.label.toLowerCase().includes(q) || m.pages.some((p) => p.label.toLowerCase().includes(q))),
    [surface, q],
  );
  const current = surface.find((m) => m.module === (moduleKey || surface[0]?.module)) || surface[0];
  const keyOf = (mod, page) => `${mod.module}.${page.flag}`;

  // Actions a page currently grants: the explicit row, or everything it declares while the page is on.
  const actionsOf = (mod, page) => {
    const explicit = matrix[keyOf(mod, page)];
    if (Array.isArray(explicit)) return new Set(explicit);
    return perms[page.flag] ? new Set(page.actions || []) : new Set();   // no row saved: nothing is held back
  };

  // A page's parts (ROC Sphere's annual compliance) go on and off with it; a part switched on needs its page.
  const setPageOn = (mod, page, on) => {
    const parts = mod.pages.filter((p) => p.parent === page.flag);
    const parent = on && page.parent && !perms[page.parent] ? mod.pages.find((p) => p.flag === page.parent) : null;
    const pages = [page, ...parts, ...(parent ? [parent] : [])];
    setPerms((prev) => {
      const next = { ...prev, ...(on ? { [mod.flag]: true } : {}) };
      pages.forEach((p) => { next[p.flag] = on; });
      return next;
    });
    setMatrix((prev) => {
      const next = { ...prev };
      pages.forEach((p) => { if (on) next[keyOf(mod, p)] = startingActions(p); else delete next[keyOf(mod, p)]; });
      return next;
    });
  };

  const setModuleOn = (mod, on) => {
    setPerms((prev) => {
      const next = { ...prev, [mod.flag]: on };
      if (!on) mod.pages.forEach((p) => { next[p.flag] = false; });
      return next;
    });
    if (!on) {
      setMatrix((prev) => {
        const next = { ...prev };
        mod.pages.forEach((p) => delete next[keyOf(mod, p)]);
        return next;
      });
    }
  };

  const setAll = (mod, on) => {
    setPerms((prev) => {
      const next = { ...prev, [mod.flag]: on || prev[mod.flag] };
      mod.pages.filter((p) => !p.admin_only).forEach((p) => { next[p.flag] = on; });
      return next;
    });
    setMatrix((prev) => {
      const next = { ...prev };
      mod.pages.forEach((p) => { if (on) next[keyOf(mod, p)] = startingActions(p); else delete next[keyOf(mod, p)]; });
      return next;
    });
  };

  const toggleAction = (mod, page, action) => {
    if (!perms[page.flag]) return;
    setMatrix((prev) => {
      const cur = new Set(Array.isArray(prev[keyOf(mod, page)]) ? prev[keyOf(mod, page)] : (page.actions || []));
      if (cur.has(action)) cur.delete(action); else cur.add(action);
      return { ...prev, [keyOf(mod, page)]: (page.actions || []).filter((a) => cur.has(a)) };
    });
  };

  // Header click: switch one action on/off for every page of the module that has it.
  const toggleColumn = (mod, action) => {
    const pages = mod.pages.filter((p) => perms[p.flag] && (p.actions || []).includes(action));
    if (!pages.length) return;
    const allOn = pages.every((p) => actionsOf(mod, p).has(action));
    setMatrix((prev) => {
      const next = { ...prev };
      pages.forEach((p) => {
        const cur = new Set(Array.isArray(next[keyOf(mod, p)]) ? next[keyOf(mod, p)] : (p.actions || []));
        if (allOn) cur.delete(action); else cur.add(action);
        next[keyOf(mod, p)] = (p.actions || []).filter((a) => cur.has(a));
      });
      return next;
    });
  };

  const pagesOn = (mod) => mod.pages.filter((p) => perms[p.flag]).length;
  const usedColumns = ACTION_COLUMNS.filter((a) => current?.pages.some((p) => (p.actions || []).includes(a)));

  if (!current) return null;
  const rows = current.pages.filter((p) => !q || p.label.toLowerCase().includes(q) || current.label.toLowerCase().includes(q));

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[270px_1fr]" data-testid="role-action-matrix">
      <div className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <div className="border-b border-slate-100 p-3 dark:border-slate-800">
          <div className="flex items-center gap-2 border border-slate-200 px-2.5 py-1.5 text-sm dark:border-slate-700">
            <Search className="h-4 w-4 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search modules or pages" className="w-full bg-transparent outline-none placeholder:text-slate-400" />
          </div>
        </div>
        {visibleModules.map((m) => {
          const on = !!perms[m.flag];
          const active = m.module === current.module;
          return (
            <div
              key={m.module}
              role="button"
              tabIndex={0}
              onClick={() => setModuleKey(m.module)}
              onKeyDown={(e) => { if (e.key === 'Enter') setModuleKey(m.module); }}
              className={`flex cursor-pointer items-center justify-between gap-2 border-b border-l-[3px] border-b-slate-100 px-3.5 py-3 dark:border-b-slate-800 ${active ? 'border-l-[#0f2a5c] bg-blue-50/70 dark:bg-slate-800' : 'border-l-transparent hover:bg-slate-50 dark:hover:bg-slate-800/60'}`}
            >
              <div className="min-w-0">
                <div className="text-[13px] font-semibold">{m.label}{m.pages.some((p) => isHighRisk(p.flag)) && <span className="ml-1.5 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">High risk</span>}</div>
                <div className="mt-0.5 text-[11px] text-slate-400">{pagesOn(m)} of {m.pages.length} page{m.pages.length === 1 ? '' : 's'}</div>
              </div>
              <span onClick={(e) => e.stopPropagation()}>
                <Switch checked={on} disabled={locked} onChange={(v) => setModuleOn(m, v)} label={`${on ? 'Turn off' : 'Turn on'} ${m.label}`} />
              </span>
            </div>
          );
        })}
        {!visibleModules.length && <div className="p-4 text-sm text-slate-400">Nothing matches “{query}”.</div>}
      </div>

      <div className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 p-4 dark:border-slate-700">
          <div className="min-w-0">
            <div className="text-base font-bold">{current.label}</div>
            <div className="mt-0.5 text-xs text-slate-500">{current.description}</div>
          </div>
          {!locked && (
            <div className="flex gap-2">
              <button type="button" onClick={() => setAll(current, true)} className="border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-slate-600">All on</button>
              <button type="button" onClick={() => setAll(current, false)} className="border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-slate-600">All off</button>
            </div>
          )}
        </div>
        {!perms[current.flag] && (
          <div className="border-b border-amber-100 bg-amber-50 px-4 py-2 text-xs text-amber-800">
            {current.label} is switched off, so none of its pages open. Turn the module on (left) to use the pages below.
          </div>
        )}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[780px] border-collapse text-[13px]">
            <thead>
              <tr className="bg-slate-50 dark:bg-slate-800/60">
                <th style={{ width: 210 }} className="px-5 py-2.5 text-left text-[10.5px] font-bold uppercase tracking-wider text-slate-500">Page</th>
                <th className="px-2 py-2.5 text-center text-[10.5px] font-bold uppercase tracking-wider text-slate-500">On</th>
                {usedColumns.map((a) => (
                  <th key={a} className="px-1 py-2.5 text-center text-[10.5px] font-bold uppercase text-slate-500">
                    <button type="button" disabled={locked} onClick={() => toggleColumn(current, a)} title={`${actionNote(a)} Click to switch “${cap(a)}” on or off for every page here.`} className="whitespace-nowrap uppercase hover:text-slate-800 disabled:cursor-default">{cap(a)}</button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const pageOn = !!perms[p.flag];
                const acts = actionsOf(current, p);
                return (
                  <tr key={p.flag} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="min-w-[190px] px-5 py-2.5">
                      <span className={`font-semibold ${pageOn ? '' : 'text-slate-400'}`}>{p.label}</span>
                      {isHighRisk(p.flag) && <span className="ml-2 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">High risk</span>}
                    </td>
                    {p.admin_only ? (
                      <td colSpan={usedColumns.length + 1} className="px-2 py-2.5 text-left text-[11px] text-slate-400">Administrators only. It cannot be given to other people.</td>
                    ) : (<>
                    <td className="px-2 py-2.5 text-center"><Switch checked={pageOn} disabled={locked} onChange={(v) => setPageOn(current, p, v)} label={`${pageOn ? 'Turn off' : 'Turn on'} ${p.label}`} /></td>
                    {usedColumns.map((a) => (
                      <td key={a} className="px-2 py-2.5 text-center">
                        {(p.actions || []).includes(a)
                          ? <Box on={pageOn && acts.has(a)} disabled={locked || !pageOn} onClick={() => toggleAction(current, p, a)} label={`${cap(a)} on ${p.label}`} title={actionNote(a)} />
                          : <Minus className="mx-auto h-3.5 w-3.5 text-slate-300" />}
                      </td>
                    ))}
                    </>)}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="border-t border-slate-100 px-5 py-2.5 text-[11px] text-slate-400 dark:border-slate-800">A dash means that action does not exist on that page. Click a column heading to switch that action on or off for every page above.</div>
      </div>
    </div>
  );
}
