// Databridge: a ledger drop-down you can type into. Names that are not in the list are accepted and shown as new.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown } from 'lucide-react';
import { dbApi } from './api';
import { useDb } from './DbContext';
import { cx, inputCls } from './ui';

const norm = (s) => String(s || '').toLowerCase().replace(/\s+/g, ' ').trim();
const SRC = { yours: 'yours', learned: 'remembered', party: 'party', default: '' };

export default function LedgerSelect({ value, onChange, placeholder = 'Choose ledger', disabled, flagNew = false, className, ariaLabel, group }) {
  const { clientId, ledgers } = useDb();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(value || '');
  const [remote, setRemote] = useState([]);
  const [rect, setRect] = useState(null);
  const box = useRef(null);
  const timer = useRef(null);

  useEffect(() => { setText(value || ''); }, [value]);

  // 'In your books' means one you created or confirmed before. A name only seen on an uploaded invoice is still new.
  const known = useMemo(() => new Set(ledgers.filter((l) => l.source === 'yours' || l.source === 'learned').map((l) => norm(l.name))), [ledgers]);
  const q = norm(text);
  const local = useMemo(() => {
    const rows = !q || q === norm(value) ? ledgers : ledgers.filter((l) => norm(l.name).includes(q));
    return rows.slice(0, 60);
  }, [ledgers, q, value]);

  useEffect(() => {
    if (!open || !clientId || q.length < 2 || q === norm(value)) { setRemote([]); return undefined; }
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      try { setRemote((await dbApi.ledgers(clientId, text)).ledgers || []); } catch { setRemote([]); }
    }, 220);
    return () => clearTimeout(timer.current);
  }, [open, q, clientId, text, value]);

  const options = useMemo(() => {
    const seen = new Set();
    return [...local, ...remote].filter((o) => { const k = norm(o.name); if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, 80);
  }, [local, remote]);

  useEffect(() => {
    if (!open) return undefined;
    const place = () => { const r = box.current?.getBoundingClientRect(); if (r) setRect({ left: r.left, top: r.bottom, width: Math.max(r.width, 260), below: window.innerHeight - r.bottom }); };
    place();
    const away = (e) => { if (!box.current?.contains(e.target) && !e.target.closest?.('[data-ledger-list]')) setOpen(false); };
    document.addEventListener('mousedown', away);
    window.addEventListener('scroll', place, true);
    window.addEventListener('resize', place);
    return () => { document.removeEventListener('mousedown', away); window.removeEventListener('scroll', place, true); window.removeEventListener('resize', place); };
  }, [open]);

  const commit = (name, opt) => {
    setText(name);
    setOpen(false);
    if (name !== value) onChange(name, opt || ledgers.find((l) => norm(l.name) === norm(name)) || { name, group: group || '' });
  };
  const isNew = flagNew && value && !known.has(norm(value));

  return (
    <div ref={box} className={cx('relative min-w-0', className)}>
      <input
        value={text}
        disabled={disabled}
        aria-label={ariaLabel || placeholder}
        placeholder={placeholder}
        onFocus={() => setOpen(true)}
        onChange={(e) => { setText(e.target.value); setOpen(true); }}
        onBlur={() => { if (text.trim() !== (value || '')) commit(text.trim()); }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); commit(options.find((o) => norm(o.name) === q)?.name || text.trim()); }
          if (e.key === 'Escape') { setOpen(false); setText(value || ''); }
        }}
        className={cx(inputCls, 'pr-7', isNew && 'border-amber-400 bg-amber-50')}
      />
      <ChevronDown className="pointer-events-none absolute right-2 top-2.5 h-4 w-4 text-slate-400" />
      {open && rect && createPortal(
        <ul
          data-ledger-list
          role="listbox"
          style={{ position: 'fixed', left: rect.left, width: rect.width, zIndex: 400, ...(rect.below < 240 ? { bottom: window.innerHeight - (box.current?.getBoundingClientRect().top || 0) } : { top: rect.top }) }}
          className="max-h-60 overflow-auto border border-slate-300 bg-white py-1 text-sm shadow-lg"
        >
          {options.length === 0 && (
            <li className="px-3 py-2 text-xs text-slate-500">{text.trim() ? `No ledger called "${text.trim()}" yet. Press Enter to use it as a new ledger.` : 'No ledgers yet.'}</li>
          )}
          {options.map((o) => (
            <li key={o.name} role="option" aria-selected={norm(o.name) === norm(value)}>
              <button
                type="button"
                data-no-save="1"
                onMouseDown={(e) => { e.preventDefault(); commit(o.name, o); }}
                className="flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left hover:bg-blue-50"
              >
                <span className="truncate font-medium text-slate-800">{o.name}</span>
                <span className="shrink-0 text-[10.5px] text-slate-400">{[o.group, SRC[o.source]].filter(Boolean).join(' · ')}</span>
              </button>
            </li>
          ))}
          {text.trim() && !options.some((o) => norm(o.name) === q) && (
            <li>
              <button type="button" data-no-save="1" onMouseDown={(e) => { e.preventDefault(); commit(text.trim()); }}
                className="w-full border-t border-slate-200 px-3 py-1.5 text-left text-xs font-semibold text-[#0D3B66] hover:bg-blue-50">
                Use "{text.trim()}" as a new ledger
              </button>
            </li>
          )}
        </ul>,
        document.body,
      )}
    </div>
  );
}
