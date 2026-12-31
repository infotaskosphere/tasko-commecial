// Resting the pointer on a module's name shows its pages, to click or to drag into the work area without leaving the
// page that is open.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { GripVertical } from 'lucide-react';

const OPEN_AFTER = 450; const CLOSE_AFTER = 220;

export function useModulePeek(enabled) {
  const [peek, setPeek] = useState(null);                       // { id, x, y }
  const timer = useRef(0);
  const later = useCallback((fn, ms) => { clearTimeout(timer.current); timer.current = setTimeout(fn, ms); }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  const hide = useCallback(() => { clearTimeout(timer.current); setPeek(null); }, []);
  return {
    peek, hide,
    keep: () => clearTimeout(timer.current),
    leave: () => later(() => setPeek(null), CLOSE_AFTER),
    over: (id) => (e) => {
      if (!enabled || e.pointerType === 'touch' || e.buttons) return;
      const r = e.currentTarget.getBoundingClientRect();
      later(() => setPeek({ id, x: r.left, y: r.bottom }), peek ? 120 : OPEN_AFTER);
    },
  };
}

export default function ModulePeek({ peek, items, label, dragging, keep, leave, hide, onOpen, onDrag, onDragEnd, isDark }) {
  useEffect(() => {
    if (!peek) return undefined;
    const key = (e) => { if (e.key === 'Escape') hide(); };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [peek, hide]);
  if (!peek || !items?.length) return null;
  return (
    <div role="menu" aria-label={`${label} pages`} data-testid="module-peek" onPointerEnter={keep} onPointerLeave={() => { if (!dragging) leave(); }}
      className={`fixed z-[48] w-[250px] border shadow-xl ${isDark ? 'bg-slate-900 border-slate-700 text-slate-200' : 'bg-white border-slate-300 text-slate-700'}`}
      style={{ left: Math.max(8, Math.min(peek.x, window.innerWidth - 258)), top: peek.y + 4, ...(dragging ? { opacity: 0, pointerEvents: 'none' } : {}) }}>
      <p className="px-3 pt-2 pb-1 text-[11.5px] text-slate-500 dark:text-slate-400">Click to open, or drag beside your page</p>
      <div className="max-h-[60vh] overflow-y-auto pb-1.5">
        {items.map((item) => (
          <a key={item.path} role="menuitem" href={item.path} draggable data-peek={item.path}
            onClick={(e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); hide(); onOpen(item.path); }}
            onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.path); onDrag(item.path); }}
            onDragEnd={() => { onDragEnd(); hide(); }}
            className={`flex items-center gap-2.5 px-3 py-2 text-[13px] font-medium ${isDark ? 'hover:bg-slate-800' : 'hover:bg-slate-100'}`}>
            <item.icon className="h-4 w-4 flex-none text-slate-400" /><span className="min-w-0 flex-1 truncate">{item.label}</span><GripVertical className="h-3.5 w-3.5 flex-none opacity-40" />
          </a>
        ))}
      </div>
    </div>
  );
}
