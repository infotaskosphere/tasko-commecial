// Searchable head picker: type to filter by name, code or group; arrows + Enter to choose; "Add new head" is always on top.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Plus, Search } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';

const TYPE_TITLE = { asset: 'Assets', liability: 'Liabilities', equity: 'Capital & Drawings', income: 'Income', revenue: 'Income', expense: 'Expenses' };
const TYPE_ORDER = ['asset', 'liability', 'equity', 'income', 'revenue', 'expense'];
const FONT = { fontFamily: 'inherit' };

export default function HeadPicker({ heads, value, onChange, onAddNew, suggestedId, recentIds = [], direction, ariaLabel, width = 300 }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const listRef = useRef(null);
  const inputRef = useRef(null);

  const flat = useMemo(() => Object.values(heads).flat(), [heads]);
  const byId = useMemo(() => Object.fromEntries(flat.map((a) => [a.id, a])), [flat]);
  const chosen = value ? byId[value] : null;

  // rows: [{kind:'new'} | {kind:'head', acct, section}]
  const rows = useMemo(() => {
    const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
    const match = (a) => !tokens.length || tokens.every((t) => `${a.name} ${a.code || ''} ${TYPE_TITLE[a.type] || a.type}`.toLowerCase().includes(t));
    const out = [{ kind: 'new' }];
    const seen = new Set();
    const push = (a, section) => { out.push({ kind: 'head', acct: a, section }); seen.add(a.id); };
    if (!tokens.length) {
      const pinned = [suggestedId, ...recentIds].filter((id, i, arr) => id && byId[id] && arr.indexOf(id) === i).slice(0, 6);
      pinned.forEach((id) => push(byId[id], id === suggestedId ? 'Suggested' : 'Recently used'));
    }
    Object.entries(heads)
      .sort((x, y) => TYPE_ORDER.indexOf(x[0]) - TYPE_ORDER.indexOf(y[0]))
      .forEach(([type, list]) => list.filter(match).forEach((a) => { if (!seen.has(a.id) || tokens.length) out.push({ kind: 'head', acct: a, section: TYPE_TITLE[type] || type, dupe: seen.has(a.id) }); }));
    return out;
  }, [heads, q, suggestedId, recentIds, byId]);

  useEffect(() => { setActive(rows.length > 1 ? 1 : 0); }, [q, open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = listRef.current?.querySelector(`[data-row="${active}"]`);
    if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
  }, [active]);

  const choose = (row) => {
    if (!row) return;
    if (row.kind === 'new') { setOpen(false); onAddNew && onAddNew(q.trim()); } else { onChange(row.acct.id); setOpen(false); }
  };
  const onKey = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(rows.length - 1, i + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(0, i - 1)); }
    else if (e.key === 'Enter') { e.preventDefault(); choose(rows[active]); }
  };

  let lastSection = null;
  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o) setQ(''); }}>
      <PopoverTrigger asChild>
        <button type="button" aria-label={ariaLabel} aria-haspopup="listbox"
          style={{ ...FONT, width, height: 32, border: `1px solid ${chosen ? '#1f6fb2' : '#cbd5e1'}`, background: chosen ? '#eff6ff' : '#fff', padding: '0 8px', fontSize: 13, fontWeight: chosen ? 600 : 400, borderRadius: 0, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, textAlign: 'left' }}>
          <span className="truncate" style={{ color: chosen ? '#0f172a' : '#64748b' }}>{chosen ? chosen.name : 'Choose head…'}</span>
          <ChevronDown size={14} />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="p-0" style={{ width: 360 }} onOpenAutoFocus={(e) => { e.preventDefault(); setTimeout(() => inputRef.current && inputRef.current.focus(), 0); }}>
        <div className="flex items-center gap-2 border-b border-slate-200 px-3" style={{ height: 38 }}>
          <Search size={14} className="text-slate-400 shrink-0" />
          <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} placeholder="Search heads by name or code…"
            aria-label="Search heads" style={{ ...FONT, flex: 1, border: 0, outline: 'none', background: 'transparent', fontSize: 13 }} />
        </div>
        <div ref={listRef} role="listbox" style={{ maxHeight: 320, overflowY: 'auto' }}>
          {rows.map((row, i) => {
            if (row.kind === 'new') {
              return (
                <button type="button" key="new" data-row={i} onClick={() => choose(row)} onMouseEnter={() => setActive(i)}
                  style={{ ...FONT, width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '9px 12px', fontSize: 13, fontWeight: 700, color: '#0d3b66', background: active === i ? '#e0f2fe' : '#f8fafc', borderBottom: '1px solid #e2e8f0', textAlign: 'left' }}>
                  <Plus size={14} /> {q.trim() ? `Add “${q.trim()}” as a new head…` : 'Add new head…'}
                </button>
              );
            }
            const header = row.section !== lastSection ? row.section : null;
            lastSection = row.section;
            const a = row.acct;
            return (
              <React.Fragment key={`${row.section}-${a.id}`}>
                {header && <div style={{ ...FONT, padding: '6px 12px 3px', fontSize: 10, fontWeight: 700, letterSpacing: '.1em', textTransform: 'uppercase', color: '#94a3b8', background: '#fff' }}>{header}</div>}
                <button type="button" role="option" aria-selected={a.id === value} data-row={i} onClick={() => choose(row)} onMouseEnter={() => setActive(i)}
                  style={{ ...FONT, width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, padding: '7px 12px', fontSize: 13, textAlign: 'left', background: active === i ? '#e0f2fe' : '#fff', color: '#0f172a' }}>
                  <span className="truncate">{a.name}</span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0, color: '#94a3b8', fontSize: 11 }}>
                    {a.code}{a.id === value && <Check size={13} color="#16a34a" />}
                  </span>
                </button>
              </React.Fragment>
            );
          })}
          {rows.length === 1 && <p style={{ ...FONT, padding: '10px 12px', fontSize: 12, color: '#64748b' }}>No head matches “{q}”. Add it above.</p>}
        </div>
      </PopoverContent>
    </Popover>
  );
}
