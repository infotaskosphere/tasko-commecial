// The work area with several pages: windows side by side, small floating ones, the lines between them and the strip for
// scrolling sideways. Where things stand is worked out in lib/windows/layout.js; the state is lib/windows/store.js.
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Columns2, GripVertical, Maximize2, Minimize2, Minus, PictureInPicture2, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import { GAP, STEP, fullWidth, leaves, places } from '@/lib/windows/layout';
import { paneName } from '@/lib/windows/pane';
import {
  aimAt, close, dock, fitAll, float, focus, followScroll, fromPanes, getArea, getScroll, getWindows, moveFloat, moveTo, openAt, resizeBy,
  reveal, scrollBy, setArea, setEnd, setLine, setScroll, toggleBig, useWindows,
} from '@/lib/windows/store';
import './windows.css';

const STRIP = 56;
const BAR = 34;
const moving = (on) => document.documentElement.classList.toggle('onxw-moving', on);

/** While a line or a corner is pulled, only the window's edge follows the pointer: the page in it keeps its size and is
 *  laid out once, when the pointer lets go. Laying out two full pages for every movement left the line far behind. */
function holdPages() {
  const held = [...document.querySelectorAll('.onxw-page iframe')];
  const own = document.querySelector('main[data-window]')?.firstElementChild;       // the page that stayed in the app
  if (own) held.push(own);
  const names = ['width', 'height', 'max-width'];
  const before = held.map((el) => names.map((n) => [n, el.style.getPropertyValue(n), el.style.getPropertyPriority(n)]));
  const sizes = held.map((el) => [`${el.offsetWidth}px`, el === own ? '' : `${el.offsetHeight}px`, 'none']);
  held.forEach((el, i) => names.forEach((n, k) => { if (sizes[i][k]) el.style.setProperty(n, sizes[i][k], 'important'); }));
  return () => held.forEach((el, i) => before[i].forEach(([n, value, priority]) => (value ? el.style.setProperty(n, value, priority) : el.style.removeProperty(n))));
}

/** One movement of the pointer, from pressing to letting go. `resizing`: the size of windows changes with it. */
function follow(e, { start, move, end, resizing }) {
  if (e.button) return;
  const el = e.currentTarget; const x0 = e.clientX; const y0 = e.clientY; let on = false; let next = null; let frame = 0; let release = null;
  try { el.setPointerCapture(e.pointerId); } catch { /* the pointer is already gone */ }
  const go = (ev) => {
    if (!on && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 5) return;
    if (!on) { on = true; moving(true); if (resizing) release = holdPages(); start?.(); }
    next = [ev.clientX, ev.clientY];                             // a mouse reports far more often than the screen draws
    if (!frame) frame = requestAnimationFrame(now);
  };
  const now = () => { cancelAnimationFrame(frame); frame = 0; if (next) { const [x, y] = next; next = null; move(x - x0, y - y0, x, y); } };
  const stop = (ev, cancelled) => {
    ['pointermove', 'pointerup', 'pointercancel'].forEach((n, i) => el.removeEventListener(n, [go, up, off][i]));
    window.removeEventListener('keydown', key, true);
    if (cancelled) { cancelAnimationFrame(frame); next = null; } else now();
    if (on) { moving(false); end?.(!cancelled, ev?.clientX, ev?.clientY); release?.(); }
  };
  const up = (ev) => stop(ev, false); const off = (ev) => stop(ev, true);
  const key = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); stop(null, true); } };
  el.addEventListener('pointermove', go); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', off);
  window.addEventListener('keydown', key, true);
}

function Bar({ id, name, isFloat, isBig, canFloat, onMove }) {
  const button = (label, Icon, act) => (
    <button type="button" aria-label={`${label}: ${name}`} title={label} onPointerDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()} onClick={act}><Icon className="h-3.5 w-3.5" /></button>
  );
  return (
    <div className="onxw-bar" data-window-bar={name} onPointerDown={(e) => { focus(id); if (!isBig) onMove(e); }} onDoubleClick={() => toggleBig(id)}>
      <GripVertical className="h-3.5 w-3.5 flex-none opacity-60" /><span title={name}>{name}</span>
      {button('Narrower', Minus, () => { const was = getWindows(); resizeBy(id, -STEP); if (!was.wide && getWindows() && leaves(was.tree).length === 1 && !isFloat) toast('This window already fits the screen.'); })}
      {button('Wider', Plus, () => resizeBy(id, STEP))}
      {isFloat ? button('Put back beside the others', Columns2, () => { if (!dock(id)) toast('Four windows are open. Close one first.'); })
        : canFloat && button('Make it a small window', PictureInPicture2, () => float(id))}
      {button(isBig ? 'Back to its place' : 'Full size', isBig ? Minimize2 : Maximize2, () => toggleBig(id))}
      {button('Close', X, () => close(id))}
    </div>
  );
}

const Pane = React.memo(function Pane({ id, start, name, turn }) {
  const [ready, setReady] = useState(false);
  const first = useRef(start);                                   // later pages are opened by the window's own router
  if (turn !== first.turn) { first.turn = turn; first.current = start; }
  return (
    <>
      <iframe key={turn || 0} name={paneName(id)} title={name} src={first.current} onLoad={() => { setReady(true); fromPanes.ready(id); }}
        allow="clipboard-read; clipboard-write; microphone; camera; display-capture; fullscreen; geolocation" />
      {!ready && <div className="onxw-wait">Opening {name}…</div>}
    </>
  );
}, (a, b) => a.id === b.id && a.turn === b.turn);

/** `box`: the work area of the app frame. `nameOf(path)`: what a page is called. `dragged`: a menu page being dragged. */
export default function WorkWindows({ box, nameOf, dragged, onDropped, mainRef }) {
  const s = useWindows();
  const [target, setTarget] = useState(null);
  const [held, setHeld] = useState(null);                        // a window being moved: { id, name, x, y }
  const [, redraw] = useState(0);
  const pill = useRef(null);
  const creep = useRef(0);
  const single = Boolean(s && Object.keys(s.wins).length === 1);         // looks like the page in the app: no bar, no frame
  const strip = Boolean(s?.wide && !s.big && !single);

  useLayoutEffect(() => {
    setArea({ x: box.x + GAP, y: box.y + GAP, w: box.w - GAP, h: box.h - GAP * 2 - (strip ? STRIP : 0) });
  }, [box.x, box.y, box.w, box.h, strip]);
  useEffect(() => { window.__onxWindows = fromPanes; return () => { delete window.__onxWindows; moving(false); cancelAnimationFrame(creep.current); }; }, []);
  useEffect(() => { if (!dragged) { setTarget(null); cancelAnimationFrame(creep.current); } }, [dragged]);

  useLayoutEffect(followScroll);

  // the page that stayed in the app itself is only placed, not touched
  const area = getArea();
  const { spots, bars } = s ? places(s, area) : { spots: [], bars: [] };
  const spot = (id) => (s.big === id ? { x: 0, y: 0, w: area.w - GAP, h: area.h } : s.floats.find((f) => f.id === id) || spots.find((p) => p.id === id));
  const native = s && Object.keys(s.wins).find((id) => s.wins[id].native);
  const at = native && spot(native);
  useLayoutEffect(() => {
    const main = mainRef.current;
    if (!main || !at) return undefined;
    const free = s.big === native || s.floats.some((f) => f.id === native);
    const own = { position: 'fixed', left: `${area.x + at.x + 1}px`, top: `${area.y + at.y + BAR + 1}px`, width: `${at.w - 2}px`, height: `${at.h - BAR - 2}px`, zIndex: s.big === native ? '39' : free ? '38' : '31', transform: free ? 'none' : 'translateX(var(--onxw-x,0px))' };
    const before = Object.fromEntries(Object.keys(own).map((k) => [k, main.style[k]]));
    Object.assign(main.style, own); main.dataset.window = '1';
    const inner = main.firstElementChild; const min = inner?.style.minWidth; if (inner) inner.style.minWidth = '900px';
    const used = () => focus(native); main.addEventListener('pointerdown', used, true);
    return () => { Object.assign(main.style, before); delete main.dataset.window; if (inner) inner.style.minWidth = min; main.removeEventListener('pointerdown', used, true); };
  });

  // holding something at the left or right edge scrolls to the windows beyond it
  const edge = (x, y, again) => {
    cancelAnimationFrame(creep.current);
    const by = x > area.x + area.w - 34 ? 10 : x < area.x + 26 ? -10 : 0;
    if (!by || !getWindows()?.wide || y < area.y || y > area.y + area.h) return;
    creep.current = requestAnimationFrame(() => { const was = getScroll(); scrollBy(by); if (getScroll() !== was) { again(); edge(x, y, again); } });
  };
  const overPill = (x, y) => { const r = pill.current?.getBoundingClientRect(); return Boolean(r && x > r.left - 14 && x < r.right + 14 && y > r.top - 14 && y < r.bottom + 14); };

  const startMove = (id, name) => (e) => {
    const f = getWindows().floats.find((one) => one.id === id);
    if (f) { follow(e, { move: (dx, dy) => moveFloat(id, { x: f.x + dx, y: f.y + dy }) }); return; }
    if (leaves(getWindows().tree).length < 2) return;
    const look = (x, y) => aimAt(x, y, { id, overFloat: overPill(x, y) });
    follow(e, {
      move: (_dx, _dy, x, y) => { setHeld({ id, name, x, y }); setTarget(look(x, y)); edge(x, y, () => setTarget(look(x, y))); },
      end: (ok, x, y) => { cancelAnimationFrame(creep.current); const to = ok && look(x, y); setHeld(null); setTarget(null); if (to) moveTo(id, to); },
    });
  };
  const startLine = (bar) => (e) => {
    const { tree } = getWindows(); const el = e.currentTarget; el.classList.add('pull');
    follow(e, { resizing: true, move: (dx, dy) => setLine(tree, bar, bar.dir === 'row' ? dx : dy), end: (ok) => { el.classList.remove('pull'); if (!ok) setLine(tree, bar, 0); } });
  };
  const startEnd = (e) => { const from = getWindows(); follow(e, { resizing: true, move: (dx) => setEnd(from, dx), end: (ok) => { if (!ok) setEnd(from, 0); } }); };
  const lineKeys = (bar) => (e) => {
    const by = { ArrowLeft: -30, ArrowUp: -30, ArrowRight: 30, ArrowDown: 30 }[e.key];
    if (by) { e.preventDefault(); setLine(getWindows().tree, bar, by); }
  };

  const px = (r, extra) => ({ left: area.x + r.x, top: area.y + r.y, width: r.w, height: r.h, ...extra });
  const showPill = (held || dragged) && (!s || s.floats.length < 2) && !s?.big;
  const seen = (r) => Math.min(r.x + r.w, getScroll() + area.w) - Math.max(r.x, getScroll()) > Math.min(r.w, area.w) * 0.6;
  const floats = s ? new Set(s.floats.map((f) => f.id)) : new Set();

  return (
    <>
      {s && <div className="onxw-ground" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} />}
      {/* always in the same order: moving a frame in the page would load it again */}
      {s && Object.keys(s.wins).sort().map((id) => {
        const r = spot(id); const w = s.wins[id]; const name = nameOf(w.path); const isFloat = floats.has(id); const isBig = s.big === id;
        if (!r) return null;
        return (
          <section key={id} data-window={name} aria-label={name} style={single ? { left: box.x, top: box.y, width: box.w, height: box.h } : px(r, w.native ? { background: 'transparent' } : null)}
            className={`onxw ${single ? 'single' : ''} ${id === s.live ? 'live' : ''} ${isBig ? 'big' : isFloat ? 'float' : 'docked'} ${held?.id === id ? 'held' : ''}`}>
            {!single && <Bar id={id} name={name} isFloat={isFloat} isBig={isBig} canFloat={leaves(s.tree).length > 1 && s.floats.length < 2} onMove={startMove(id, name)} />}
            {w.native ? <div className="onxw-page" /> : <div className="onxw-page"><Pane id={id} start={w.path} name={name} turn={w.turn} /></div>}
            {isFloat && !isBig && <i className="onxw-grow" onPointerDown={(e) => { const f = { ...r }; follow(e, { resizing: true, move: (dx, dy) => moveFloat(id, { w: f.w + dx, h: f.h + dy }) }); }} />}
          </section>
        );
      })}
      {s && !s.big && bars.map((bar) => (
        <div key={`${bar.at.join('-')}:${bar.i}`} className={`onxw-line ${bar.dir}`} style={px(bar)} role="separator" tabIndex={0} aria-label="Drag to resize"
          aria-orientation={bar.dir === 'row' ? 'vertical' : 'horizontal'} onPointerDown={startLine(bar)} onKeyDown={lineKeys(bar)} />
      ))}
      {s?.tree && !s.big && !single && <div className="onxw-line row end" title="Drag to make it wider" style={px({ x: fullWidth(s, area), y: 0, w: GAP, h: area.h })} onPointerDown={startEnd} />}
      {strip && (
        <div className="onxw-strip" style={{ left: box.x, width: box.w, top: box.y + box.h - STRIP }}>
          <div id="onxw-scroll" onScroll={(e) => { setScroll(e.currentTarget.scrollLeft); redraw((n) => n + 1); }}><i style={{ width: fullWidth(s, area) + GAP * 2 }} /></div>
          <div className="onxw-names">
            <button type="button" aria-label="Scroll left" onClick={() => scrollBy(-area.w * 0.7)}><ChevronLeft className="h-4 w-4" /></button>
            <div>{spots.map((r) => <button key={r.id} type="button" className={seen(r) ? 'seen' : ''} onClick={() => { focus(r.id); reveal(r.id); }}>{nameOf(s.wins[r.id].path)}</button>)}</div>
            <button type="button" aria-label="Scroll right" onClick={() => scrollBy(area.w * 0.7)}><ChevronRight className="h-4 w-4" /></button>
            <button type="button" onClick={fitAll}>Fit to screen</button>
          </div>
        </div>
      )}
      {dragged && (
        <div className="onxw-catch" data-testid="window-drop" style={{ left: box.x, top: box.y, width: box.w, height: box.h }}
          onDragOver={(e) => {
            e.preventDefault(); e.dataTransfer.dropEffect = 'move';
            const { clientX: x, clientY: y } = e; const look = () => aimAt(x, y, { overFloat: overPill(x, y) });
            const next = look();
            setTarget((was) => (was && next && was.do === next.do && was.at === next.at && was.side === next.side ? was : next));
            edge(x, y, () => setTarget(look()));
          }}
          onDragLeave={() => { setTarget(null); cancelAnimationFrame(creep.current); }}
          onDrop={(e) => {
            e.preventDefault(); cancelAnimationFrame(creep.current);
            const to = aimAt(e.clientX, e.clientY, { overFloat: overPill(e.clientX, e.clientY) });
            setTarget(null); if (to) openAt(dragged, to); onDropped?.(Boolean(to));
          }} />
      )}
      {target?.r && <div className="onxw-drop" style={px(target.r)}><b>{target.say}</b></div>}
      {showPill && <div ref={pill} className={`onxw-pill ${target?.do === 'float' ? 'hit' : ''}`} style={{ left: box.x + box.w / 2, top: box.y + box.h - 66, pointerEvents: 'none' }}>Float: drop here for a small window</div>}
      {held && <div className="onxw-ghost" style={{ left: Math.min(held.x + 14, window.innerWidth - 200), top: held.y + 14 }}>{held.name}</div>}
    </>
  );
}
