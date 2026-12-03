// "Customize tabs" menu for the module bar: re-order with arrows (or drag on the bar),
// hide tabs you don't use, and reset to the standard order.
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowDown, ArrowUp, Eye, EyeOff, GripVertical, RotateCcw, SlidersHorizontal, X } from 'lucide-react';

export default function ModuleTabCustomizer({ groups, hidden, activeId, onMove, onToggleHidden, onReset, isDark }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ top: 0, right: 0 });
  const btnRef = useRef(null);
  const panelRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const r = btnRef.current?.getBoundingClientRect();
    if (r) setPos({ top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) });
    const close = (e) => {
      if (panelRef.current?.contains(e.target) || btnRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    const esc = (e) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', close);
    window.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', close); window.removeEventListener('keydown', esc); };
  }, [open]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        title="Customize tabs — drag tabs to re-order them, or open this to re-order and hide"
        aria-label="Customize tabs"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={`flex h-[32px] w-8 my-[4px] items-center justify-center rounded-md transition ${isDark ? 'text-slate-400 hover:bg-slate-800 hover:text-slate-100' : 'text-slate-400 hover:bg-slate-100 hover:text-slate-800'} ${open ? (isDark ? 'bg-slate-800 text-slate-100' : 'bg-slate-100 text-slate-800') : ''}`}
      >
        <SlidersHorizontal className="h-4 w-4" />
      </button>
      {open && createPortal(
        <div
          ref={panelRef}
          role="dialog"
          aria-label="Customize module tabs"
          className={`fixed z-[1000] w-80 rounded-2xl border p-3 shadow-2xl ${isDark ? 'border-slate-700 bg-slate-900 text-slate-100' : 'border-slate-200 bg-white text-slate-800'}`}
          style={{ top: pos.top, right: pos.right }}
        >
          <div className="mb-2 flex items-start justify-between gap-2">
            <div>
              <p className="text-sm font-bold">Customize tabs</p>
              <p className={`text-[11px] ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>Drag tabs on the bar, or use the arrows. Your layout is saved to your account.</p>
            </div>
            <button type="button" onClick={() => setOpen(false)} className="rounded-md p-1 text-slate-400 hover:text-slate-700"><X className="h-4 w-4" /></button>
          </div>
          {groups.map((group) => (
            <div key={group.key} className="mt-2">
              <p className={`px-1 pb-1 text-[10px] font-bold uppercase tracking-wider ${isDark ? 'text-slate-500' : 'text-slate-400'}`}>{group.title}</p>
              <ul className="space-y-1">
                {group.tabs.map((tab, i) => {
                  const isHidden = hidden.includes(tab.id);
                  const Icon = tab.icon;
                  return (
                    <li key={tab.id} className={`flex items-center gap-2 rounded-lg border px-2 py-1.5 ${isDark ? 'border-slate-800 bg-slate-800/50' : 'border-slate-100 bg-slate-50'} ${isHidden ? 'opacity-60' : ''}`}>
                      <GripVertical className="h-3.5 w-3.5 text-slate-300" />
                      {Icon && <Icon className="h-4 w-4 flex-shrink-0" style={{ color: tab.color }} />}
                      <span className="flex-1 truncate text-[13px] font-medium">{tab.label}</span>
                      <button type="button" title="Move left" disabled={i === 0} onClick={() => onMove(tab.id, -1)}
                        className="rounded p-1 text-slate-500 hover:bg-white hover:text-slate-900 disabled:opacity-25"><ArrowUp className="h-3.5 w-3.5" /></button>
                      <button type="button" title="Move right" disabled={i === group.tabs.length - 1} onClick={() => onMove(tab.id, 1)}
                        className="rounded p-1 text-slate-500 hover:bg-white hover:text-slate-900 disabled:opacity-25"><ArrowDown className="h-3.5 w-3.5" /></button>
                      <button type="button"
                        title={tab.id === activeId && !isHidden ? "You're in this module — open another one to hide it" : isHidden ? 'Show tab' : 'Hide tab'}
                        disabled={tab.id === activeId && !isHidden}
                        onClick={() => onToggleHidden(tab.id)}
                        className="rounded p-1 text-slate-500 hover:bg-white hover:text-slate-900 disabled:opacity-25">
                        {isHidden ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
          <button type="button" onClick={onReset}
            className={`mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold ${isDark ? 'border-slate-700 hover:bg-slate-800' : 'border-slate-200 hover:bg-slate-50'}`}>
            <RotateCcw className="h-3.5 w-3.5" /> Reset to standard order
          </button>
        </div>,
        document.body,
      )}
    </>
  );
}
