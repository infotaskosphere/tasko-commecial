// "My To-Do List" dashboard card drawn as a spiral notepad: ruled paper, handwriting (Caveat, loaded in
// index.html with a cursive fallback), highlighter for overdue / today, a hand-drawn tick for done.
// Same behaviour as the old card: quick add (Enter or + Add) with an optional due date, tick, delete,
// click a line for details, View all. Items ticked here stay on the page, struck through, until reload.
import React, { useMemo, useState } from 'react';
import { format } from 'date-fns';
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover';
import { Calendar as CalendarComponent } from '../ui/calendar';
import Batched from '../Batched';

const HAND = "'Caveat', 'Segoe Print', 'Bradley Hand', 'Comic Sans MS', cursive";
const LINE = 36; // ruled-line height in px; every row sits on one line

// Notepad sheets: two plain sheets sit under the top one; only the top sheet moves. Every few seconds its
// bottom-right corner folds back and the page lifts a little from the spiral edge, then settles flat.
const NP_CSS = `
.np-stage{perspective:900px}
.np-sheet{position:absolute;inset:0}
.np-back3{transform:translate(3px,4.5px)}
.np-back2{transform:translate(2px,3px)}
.np-back1{transform:translate(1px,1.5px);box-shadow:0 6px 9px -4px rgba(40,30,10,.45)}
.np-top{transform-origin:0 50%;animation:np-fly 4.5s ease-in-out infinite}
.np-fold,.np-shade{position:absolute;right:0;bottom:0;width:0;height:0;pointer-events:none;z-index:3}
.np-fold{background:linear-gradient(315deg,#fff 0%,#F7F1DE 40%,#D8CBA5 85%,#BFB088 100%);clip-path:polygon(100% 0,0 100%,100% 100%);animation:np-fold 4.5s ease-in-out infinite}
.np-shade{background:radial-gradient(circle closest-side at 100% 100%,rgba(40,30,10,.34) 0%,rgba(40,30,10,.14) 55%,transparent 100%);animation:np-shade 4.5s ease-in-out infinite}
@keyframes np-fly{0%,30%,100%{transform:rotateY(0)}42%{transform:rotateY(-2deg)}52%{transform:rotateY(-4.5deg)}62%{transform:rotateY(-2.5deg)}72%{transform:rotateY(-4deg)}84%{transform:rotateY(-1deg)}}
@keyframes np-fold{0%,30%,100%{width:0;height:0}42%{width:36px;height:36px}52%{width:78px;height:78px}62%{width:44px;height:44px}72%{width:70px;height:70px}84%{width:20px;height:20px}94%{width:6px;height:6px}}
@keyframes np-shade{0%,30%,100%{width:0;height:0}42%{width:70px;height:70px}52%{width:140px;height:140px}62%{width:80px;height:80px}72%{width:125px;height:125px}84%{width:40px;height:40px}94%{width:12px;height:12px}}
@media (prefers-reduced-motion: reduce){.np-top,.np-fold,.np-shade{animation:none}}
`;


const ymd = (d) => {
  if (!d) return '';
  const s = String(d);
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  const dt = new Date(s);
  return Number.isNaN(dt.getTime()) ? '' : format(dt, 'yyyy-MM-dd');
};

/** 'overdue' | 'today' | 'later' | '' — compared by calendar day, so a task due today is not overdue yet. */
export function dueState(dueDate, today = format(new Date(), 'yyyy-MM-dd')) {
  const d = ymd(dueDate);
  if (!d) return '';
  if (d < today) return 'overdue';
  if (d === today) return 'today';
  return 'later';
}

function daysLate(dueDate) {
  const d = ymd(dueDate);
  if (!d) return 0;
  const ms = new Date(`${format(new Date(), 'yyyy-MM-dd')}T00:00:00`) - new Date(`${d}T00:00:00`);
  return Math.max(1, Math.round(ms / 86400000));
}

export default function TodoNotepad({
  todos, newTodo, setNewTodo, onAdd, dueDate, setDueDate, pickerOpen, setPickerOpen,
  onToggle, onDelete, onSelect, onViewAll, isDark,
}) {
  // Ticked during this visit: keep them on the page, struck through, at the bottom.
  const [doneHere, setDoneHere] = useState({});
  const idOf = (t) => t._id || t.id;

  const rows = useMemo(() => {
    const open = todos.filter((t) => !t.completed);
    const done = todos.filter((t) => t.completed && doneHere[idOf(t)]);
    const rank = { overdue: 0, today: 1, later: 2, '': 3 };
    open.sort((a, b) => rank[dueState(a.due_date)] - rank[dueState(b.due_date)]
      || (ymd(a.due_date) || '9999').localeCompare(ymd(b.due_date) || '9999'));
    return [...open, ...done];
  }, [todos, doneHere]);

  const left = rows.filter((t) => !t.completed).length;
  const overdue = rows.filter((t) => !t.completed && dueState(t.due_date) === 'overdue').length;
  const doneCount = rows.length - left;
  const pct = rows.length ? Math.round((doneCount / rows.length) * 100) : 0;

  const tick = (t) => {
    const id = idOf(t);
    setDoneHere((m) => ({ ...m, [id]: !t.completed }));
    onToggle(id);
  };

  const c = isDark
    ? { paper: '#1E2533', edge: '#334155', shadow: '#0F172A', rule: '#2E3B52', margin: '#7F1D1D', ink: '#E2E8F0',
        title: '#93C5FD', muted: '#94A3B8', bind: '#0B1220', hole: '#1E2533', box: '#CBD5E1', link: '#93C5FD',
        red: 'rgba(248,113,113,.35)', yel: 'rgba(253,224,71,.28)', meter: '#2E3B52' }
    : { paper: '#FFFDF3', edge: '#E8DFC0', shadow: '#EADFB8', rule: '#C9DBF0', margin: '#F2A3A3', ink: '#1E293B',
        title: '#0D3B66', muted: '#94A3B8', bind: '#0D3B66', hole: '#EEF2F7', box: '#334155', link: '#1F6FB2',
        red: '#FECACA', yel: '#FEF08A', meter: '#F1EAD0' };
  const highlight = (color) => ({ background: `linear-gradient(transparent 40%, ${color} 40%, ${color} 88%, transparent 88%)` });

  return (
    <div className="np-stage relative h-full flex flex-col" style={{ padding: '12px 13px 16px 40px' }} data-testid="todo-notepad">
      <style>{NP_CSS}</style>
      {/* blue stitched leather cover */}
      <div aria-hidden="true" data-np-r style={{ '--np-r': '15px', position: 'absolute', left: 14, top: 0, right: 0, bottom: 0, overflow: 'hidden',
        background: 'radial-gradient(130% 110% at 25% 8%, #4AA0E4 0%, #2379C0 38%, #14558F 78%, #0B3560 100%)',
        boxShadow: '0 14px 16px -6px rgba(8,22,46,.55), 0 3px 4px rgba(0,0,0,.35), inset 0 1px 1px rgba(255,255,255,.55), inset 0 -2px 3px rgba(0,0,0,.45), inset 1px 0 1px rgba(255,255,255,.25)' }}>
        <svg width="100%" height="100%" style={{ position: 'absolute', inset: 0, opacity: .55, mixBlendMode: 'overlay' }}>
          <filter id="np-leather"><feTurbulence type="fractalNoise" baseFrequency=".8" numOctaves="3" result="n" /><feDiffuseLighting in="n" lightingColor="#bbccdd" surfaceScale="1.6"><feDistantLight azimuth="225" elevation="55" /></feDiffuseLighting></filter>
          <rect width="100%" height="100%" filter="url(#np-leather)" />
        </svg>
        <div data-np-r style={{ '--np-r': '11px', position: 'absolute', inset: 5, border: '1.6px dashed #EAF3FB', filter: 'drop-shadow(0 1px .5px rgba(0,0,0,.55))' }} />
      </div>
      {/* recess the sheets sit in */}
      <div aria-hidden="true" data-np-r style={{ '--np-r': '9px', position: 'absolute', left: 34, top: 10, right: 9, bottom: 12, background: '#08264A', boxShadow: 'inset 0 3px 5px rgba(0,0,0,.7), 0 1px 0 rgba(255,255,255,.3)' }} />
      <div className="relative flex-1 min-h-0 flex flex-col">
        <div aria-hidden="true" data-np-r className="np-sheet np-back3" style={{ '--np-r': '7px', background: c.paper, border: `1px solid ${c.edge}` }} />
        <div aria-hidden="true" data-np-r className="np-sheet np-back2" style={{ '--np-r': '7px', background: c.paper, border: `1px solid ${c.edge}` }} />
        <div aria-hidden="true" data-np-r className="np-sheet np-back1" style={{ '--np-r': '7px', background: c.paper, border: `1px solid ${c.edge}` }} />
        <div data-np-r className="np-top relative flex-1 min-h-0 flex flex-col overflow-hidden" style={{ '--np-r': '7px',
          background: isDark ? `linear-gradient(90deg, rgba(0,0,0,.35) 0, transparent 38px), ${c.paper}` : 'linear-gradient(90deg, rgba(120,95,45,.28) 0, rgba(120,95,45,.1) 14px, transparent 38px), radial-gradient(110% 100% at 55% 40%, #FFFEF6 0%, #FBF7E8 65%, #F1E8CB 100%)',
          border: `1px solid ${c.edge}`, boxShadow: 'inset 0 2px 4px rgba(90,70,30,.22), inset 0 -2px 3px rgba(255,255,255,.5)' }}>
      {!isDark && (
        <svg aria-hidden="true" width="100%" height="100%" style={{ position: 'absolute', inset: 0, opacity: .5, mixBlendMode: 'multiply', pointerEvents: 'none' }}>
          <filter id="np-paper"><feTurbulence type="fractalNoise" baseFrequency=".75" numOctaves="3" /><feColorMatrix values="0 0 0 0 .5 0 0 0 0 .42 0 0 0 0 .28 0 0 0 .13 0" /></filter>
          <rect width="100%" height="100%" filter="url(#np-paper)" />
        </svg>
      )}
      <span aria-hidden="true" className="np-shade" />
      <span aria-hidden="true" className="np-fold" />
      <div style={{ height: 4 }} className="flex-shrink-0" />

      {/* title */}
      <div className="flex items-end justify-between flex-shrink-0" style={{ padding: '8px 16px 4px 38px' }}>
        <div className="flex items-center gap-2 min-w-0">
          <span style={{ fontFamily: HAND, fontWeight: 700, fontSize: 30, lineHeight: 1, color: c.title }}>My To-Do List</span>
          {left > 0 && <span className="text-[10px] font-bold px-1.5 py-0.5" style={{ background: '#FDE047', color: '#713F12' }}>{left} LEFT</span>}
        </div>
        <button type="button" onClick={onViewAll} className="text-xs font-semibold whitespace-nowrap" style={{ color: c.link }}>View all →</button>
      </div>

      {/* ruled paper */}
      <div className="relative flex-1 min-h-0 flex flex-col" style={{ padding: '0 14px 0 38px' }}>
        <span aria-hidden="true" className="absolute top-0 bottom-0" style={{ left: 26, width: 1, background: c.margin }} />
        {/* add line */}
        <div className="flex items-center gap-2 flex-shrink-0" style={{ height: LINE, borderBottom: `1px solid ${c.rule}` }}>
          <span aria-hidden="true">✏️</span>
          <input
            type="text" value={newTodo} onChange={(e) => setNewTodo(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && onAdd()}
            placeholder="Jot something down…" aria-label="New to-do"
            className="flex-1 min-w-0 bg-transparent border-0 outline-none placeholder:opacity-70"
            style={{ fontFamily: HAND, fontSize: 21, color: c.ink, border: 0, outline: 'none', boxShadow: 'none', minHeight: 0, height: LINE - 6, padding: 0, background: 'transparent' }}
          />
          <Popover open={pickerOpen} onOpenChange={setPickerOpen}>
            <PopoverTrigger asChild>
              <button type="button" className="text-[11px] font-semibold px-1.5 py-0.5 whitespace-nowrap"
                style={dueDate
                  ? { color: '#92400E', background: '#FEF3C7', border: '1px solid #D6A84E' }
                  : { color: isDark ? '#FCD34D' : '#92400E', border: '1px dashed #D6A84E', background: isDark ? 'transparent' : '#FFF7D6' }}
                aria-label="Due date">
                📅 {dueDate ? format(dueDate, 'd MMM') : 'Due date'}
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-auto p-0" align="end">
              <CalendarComponent mode="single" selected={dueDate} onSelect={(d) => { setDueDate(d); setPickerOpen(false); }} initialFocus />
            </PopoverContent>
          </Popover>
          <button type="button" onClick={onAdd} disabled={!newTodo.trim()}
            className="text-[11px] font-extrabold text-white px-2.5 py-1 tracking-wide disabled:opacity-50"
            style={{ background: '#1F6FB2', boxShadow: '2px 2px 0 #0D3B66', transform: 'rotate(-2deg)' }}>+ ADD</button>
        </div>

        {/* lines */}
        <div className="slim-scroll overflow-y-auto flex-1 min-h-0">
          {rows.length === 0 ? (
            <div className="flex items-center" style={{ height: LINE, borderBottom: `1px solid ${c.rule}`, fontFamily: HAND, fontSize: 20, color: c.muted }}>
              Nothing to do — enjoy the blank page ☺
            </div>
          ) : <Batched items={rows} size={20}>{(visible) => visible.map((t) => {
            const st = t.completed ? '' : dueState(t.due_date);
            return (
              <div key={idOf(t)} role="button" tabIndex={0} onClick={() => onSelect(t)}
                onKeyDown={(e) => e.key === 'Enter' && onSelect(t)}
                className="group flex items-center gap-2.5 cursor-pointer"
                style={{ height: LINE, borderBottom: `1px solid ${c.rule}` }}>
                <button type="button" aria-label={t.completed ? 'Mark not done' : 'Mark done'}
                  onClick={(e) => { e.stopPropagation(); tick(t); }}
                  className="relative flex-shrink-0"
                  style={{ width: 17, height: 17, border: `2px solid ${t.completed ? '#15803D' : c.box}`, transform: 'rotate(-3deg)' }}>
                  {t.completed && <span className="absolute" style={{ left: 0, top: -11, fontFamily: HAND, fontSize: 22, fontWeight: 700, color: '#16A34A' }}>✓</span>}
                </button>
                <span className="flex-1 min-w-0 truncate" title={t.title}
                  style={{ fontFamily: HAND, fontSize: 21, fontWeight: 500, lineHeight: `${LINE - 4}px`,
                    color: t.completed ? c.muted : c.ink,
                    textDecoration: t.completed ? 'line-through' : 'none', textDecorationColor: '#F87171', textDecorationThickness: 2 }}>
                  <span style={st === 'overdue' ? highlight(c.red) : st === 'today' ? highlight(c.yel) : undefined}>{t.title}</span>
                </span>
                {st === 'overdue' && (
                  <span className="text-[10px] font-bold px-1.5 py-0.5 whitespace-nowrap"
                    style={{ color: '#B91C1C', border: '1.5px solid #B91C1C', background: isDark ? 'transparent' : '#FFF1F1', transform: 'rotate(-4deg)' }}>
                    OVERDUE {daysLate(t.due_date)}D
                  </span>
                )}
                {st === 'today' && <span className="text-[10px] font-bold px-1.5 py-0.5" style={{ color: '#92400E', background: '#FEF3C7' }}>TODAY</span>}
                {st === 'later' && <span className="text-[10px] font-bold px-1.5 py-0.5 whitespace-nowrap" style={{ color: '#1E40AF', background: '#DBEAFE' }}>{format(new Date(`${ymd(t.due_date)}T00:00:00`), 'd MMM').toUpperCase()}</span>}
                <button type="button" aria-label="Delete to-do" onClick={(e) => { e.stopPropagation(); onDelete(idOf(t)); }}
                  className="text-sm font-bold px-1 opacity-40 group-hover:opacity-100 hover:text-red-500" style={{ color: c.muted }}>✕</button>
              </div>
            );
          })}</Batched>}
        </div>
      </div>

      {/* footer */}
      <div className="flex items-center gap-3 text-[11px] flex-shrink-0" style={{ padding: '8px 34px 10px 38px', color: c.muted, borderTop: `1px dashed ${c.edge}` }}>
        <span className="whitespace-nowrap">{doneCount ? `${doneCount} of ${rows.length} done` : `${left} left${overdue ? ` · ${overdue} overdue` : ''}`}</span>
        <div className="flex-1 h-1.5" style={{ background: c.meter }}>
          <div className="h-full" style={{ width: `${pct}%`, background: 'repeating-linear-gradient(45deg, #22C55E 0 6px, #16A34A 6px 12px)', transition: 'width .3s' }} />
        </div>
        <span className="whitespace-nowrap">Click a line for details</span>
      </div>
        </div>
      </div>
      {/* silver spiral rings lying across the cover edge, each ending in a dark socket on the page */}
      <div aria-hidden="true" className="absolute pointer-events-none" style={{ left: 0, top: 0, bottom: 0, width: 60 }}>
        {Array.from({ length: 5 }).map((_, i) => {
          const top = `calc(${((i + 0.5) / 5) * 100}% - 5px)`;
          return (
            <React.Fragment key={i}>
              <span data-np-r style={{ '--np-r': '50%', position: 'absolute', left: 44, top: `calc(${((i + 0.5) / 5) * 100}% + 2px)`, width: 22, height: 9, background: 'radial-gradient(rgba(40,30,10,.35), transparent 70%)', filter: 'blur(1px)' }} />
              <span data-np-r style={{ '--np-r': '6px', position: 'absolute', left: 0, top, width: 44, height: 11, background: 'linear-gradient(180deg,#fff 0%,#F2F5F8 18%,#C9D0D7 55%,#8A939D 85%,#6C7580 100%)', boxShadow: '0 3px 3px rgba(0,0,0,.45), 0 6px 6px -2px rgba(0,0,0,.25), inset 0 -1px 1px rgba(0,0,0,.35)' }}>
                <span data-np-r style={{ '--np-r': '2px', position: 'absolute', left: 6, right: 10, top: 2, height: 2, background: 'rgba(255,255,255,.95)' }} />
              </span>
              <span data-np-r style={{ '--np-r': '50%', position: 'absolute', left: 33, top: `calc(${((i + 0.5) / 5) * 100}% - 6.5px)`, width: 14, height: 14, background: 'radial-gradient(circle at 38% 30%, #a0a8b2 0%, #5a626c 30%, #2a3038 65%, #12151a 100%)', boxShadow: '0 2px 3px rgba(0,0,0,.6), inset 0 1px 1px rgba(255,255,255,.4), 0 0 0 1px rgba(0,0,0,.3)' }} />
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}
