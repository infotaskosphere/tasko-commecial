// "My To-Do List" dashboard card drawn as a spiral notepad: ruled paper, handwriting (Caveat, loaded in
// index.html with a cursive fallback), highlighter for overdue / today, a hand-drawn tick for done.
// Same behaviour as the old card: quick add (Enter or + Add) with an optional due date, tick, delete,
// click a line for details, View all. Items ticked here stay on the page, struck through, until reload.
import React, { useMemo, useState } from 'react';
import { format } from 'date-fns';
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover';
import { Calendar as CalendarComponent } from '../ui/calendar';

const HAND = "'Caveat', 'Segoe Print', 'Bradley Hand', 'Comic Sans MS', cursive";
const LINE = 36; // ruled-line height in px; every row sits on one line

// Notepad sheets: two plain sheets sit under the top one; only the top sheet moves. Every few seconds its
// bottom-right corner folds back and the page lifts a little from the spiral edge, then settles flat.
const NP_CSS = `
.np-stage{perspective:1100px}
.np-sheet{position:absolute;inset:0}
.np-back2{transform:translate(4px,5px)}
.np-back1{transform:translate(2px,2.5px);box-shadow:0 10px 16px -8px rgba(40,30,10,.35)}
.np-top{transform-origin:50% 0;animation:np-fly 7s cubic-bezier(.45,.05,.4,1) infinite}
.np-fold,.np-shade{position:absolute;right:0;bottom:0;width:0;height:0;pointer-events:none;z-index:3}
.np-fold{background:linear-gradient(315deg,#FFFFFF 0%,#EFE6CF 55%,#CDBF9C 100%);clip-path:polygon(100% 0,0 100%,100% 100%);animation:np-fold 7s cubic-bezier(.45,.05,.4,1) infinite}
.np-shade{background:linear-gradient(315deg,rgba(40,30,10,.25),transparent 70%);animation:np-shade 7s cubic-bezier(.45,.05,.4,1) infinite}
@keyframes np-fly{0%,48%,100%{transform:none}62%{transform:rotateX(-3deg) rotateZ(-.4deg) translateZ(6px)}76%{transform:rotateX(-6deg) rotateZ(-.9deg) translateZ(14px)}90%{transform:rotateX(-1.5deg) rotateZ(-.2deg) translateZ(3px)}}
@keyframes np-fold{0%,48%,100%{width:0;height:0}62%{width:30px;height:30px}76%{width:56px;height:56px}90%{width:18px;height:18px}}
@keyframes np-shade{0%,48%,100%{width:0;height:0}62%{width:60px;height:60px}76%{width:110px;height:110px}90%{width:40px;height:40px}}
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
    <div className="np-stage relative h-full flex flex-col" style={{ padding: '18px 20px 22px 56px' }} data-testid="todo-notepad">
      <style>{NP_CSS}</style>
      {/* blue stitched leather cover */}
      <div aria-hidden="true" data-np-r style={{ '--np-r': '26px', position: 'absolute', left: 22, top: 0, right: 0, bottom: 0,
        background: 'radial-gradient(120% 90% at 30% 15%, #3E93D8 0%, #2379C0 38%, #14558F 80%, #0D3B66 100%)',
        boxShadow: '0 14px 16px -6px rgba(10,25,50,.45), 0 2px 3px rgba(0,0,0,.35), inset 0 2px 2px rgba(255,255,255,.45), inset 0 -3px 4px rgba(0,0,0,.4)' }}>
        <div data-np-r style={{ '--np-r': '19px', position: 'absolute', inset: 7, border: '2px dashed rgba(255,255,255,.8)' }} />
      </div>
      {/* recess the sheets sit in */}
      <div aria-hidden="true" data-np-r style={{ '--np-r': '18px', position: 'absolute', left: 54, top: 16, right: 18, bottom: 20, background: '#0B2F54', boxShadow: 'inset 0 3px 5px rgba(0,0,0,.6), 0 1px 0 rgba(255,255,255,.25)' }} />
      <div className="relative flex-1 min-h-0 flex flex-col">
        <div aria-hidden="true" data-np-r className="np-sheet np-back2" style={{ '--np-r': '16px', background: c.paper, border: `1px solid ${c.edge}` }} />
        <div aria-hidden="true" data-np-r className="np-sheet np-back1" style={{ '--np-r': '16px', background: c.paper, border: `1px solid ${c.edge}` }} />
        <div data-np-r className="np-top relative flex-1 min-h-0 flex flex-col overflow-hidden" style={{ '--np-r': '16px', background: isDark ? c.paper : `radial-gradient(110% 100% at 50% 40%, #FFFDF3 0%, #FBF6E6 70%, #EFE6C8 100%)`, border: `1px solid ${c.edge}`, boxShadow: 'inset 0 3px 6px rgba(90,70,30,.25), inset 3px 0 6px rgba(90,70,30,.2), 0 1px 2px rgba(40,30,10,.25)' }}>
      <span aria-hidden="true" className="np-shade" />
      <span aria-hidden="true" className="np-fold" />
      <div style={{ height: 6 }} className="flex-shrink-0" />

      {/* title */}
      <div className="flex items-end justify-between flex-shrink-0" style={{ padding: '10px 16px 4px 54px' }}>
        <div className="flex items-center gap-2 min-w-0">
          <span style={{ fontFamily: HAND, fontWeight: 700, fontSize: 30, lineHeight: 1, color: c.title }}>My To-Do List</span>
          {left > 0 && <span className="text-[10px] font-bold px-1.5 py-0.5" style={{ background: '#FDE047', color: '#713F12' }}>{left} LEFT</span>}
        </div>
        <button type="button" onClick={onViewAll} className="text-xs font-semibold whitespace-nowrap" style={{ color: c.link }}>View all →</button>
      </div>

      {/* ruled paper */}
      <div className="relative flex-1 min-h-0" style={{ padding: '0 14px 0 54px' }}>
        <span aria-hidden="true" className="absolute top-0 bottom-0" style={{ left: 40, width: 2, background: c.margin }} />
        {/* add line */}
        <div className="flex items-center gap-2" style={{ height: LINE, borderBottom: `1px solid ${c.rule}` }}>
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
        <div className="slim-scroll overflow-y-auto" style={{ maxHeight: LINE * 5 }}>
          {rows.length === 0 ? (
            <div className="flex items-center" style={{ height: LINE, borderBottom: `1px solid ${c.rule}`, fontFamily: HAND, fontSize: 20, color: c.muted }}>
              Nothing to do — enjoy the blank page ☺
            </div>
          ) : rows.map((t) => {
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
          })}
        </div>
      </div>

      {/* footer */}
      <div className="flex items-center gap-3 text-[11px] flex-shrink-0" style={{ padding: '8px 16px 12px 54px', color: c.muted, borderTop: `1px dashed ${c.edge}` }}>
        <span className="whitespace-nowrap">{doneCount ? `${doneCount} of ${rows.length} done` : `${left} left${overdue ? ` · ${overdue} overdue` : ''}`}</span>
        <div className="flex-1 h-1.5" style={{ background: c.meter }}>
          <div className="h-full" style={{ width: `${pct}%`, background: 'repeating-linear-gradient(45deg, #22C55E 0 6px, #16A34A 6px 12px)', transition: 'width .3s' }} />
        </div>
        <span className="whitespace-nowrap">Click a line for details</span>
      </div>
        </div>
      </div>
      {/* silver spiral rings lying across the cover edge, each ending in a dark socket on the page */}
      <div aria-hidden="true" className="absolute pointer-events-none" style={{ left: 0, top: 0, bottom: 0, width: 80 }}>
        {Array.from({ length: 5 }).map((_, i) => {
          const top = `calc(${((i + 0.5) / 5) * 100}% - 9px)`;
          return (
            <React.Fragment key={i}>
              <span data-np-r style={{ '--np-r': '9px', position: 'absolute', left: 4, top, width: 62, height: 18, background: 'linear-gradient(180deg,#FFFFFF 0%,#EEF1F4 22%,#BDC4CB 62%,#7A838D 100%)', boxShadow: '0 3px 3px rgba(0,0,0,.4), inset 0 -1px 2px rgba(0,0,0,.3), inset 0 1px 1px #fff' }} />
              <span data-np-r style={{ '--np-r': '50%', position: 'absolute', left: 50, top, width: 19, height: 19, background: 'radial-gradient(circle at 40% 30%, #8a929c 0%, #4a525b 35%, #232830 75%, #12151a 100%)', boxShadow: '0 2px 3px rgba(0,0,0,.5), inset 0 1px 1px rgba(255,255,255,.35)' }} />
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}
