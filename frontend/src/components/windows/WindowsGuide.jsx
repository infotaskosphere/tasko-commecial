// The first-time guide to working with several windows: a welcome with a drawn demonstration, then one short tip at the
// moment each thing is first useful. Every person sees each part once; what was seen is kept with their account.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import api from '@/lib/api';
import { fetchUiPreferences } from '@/lib/uiPreferences';
import { GAP, aim, land, places, pullLine, widen } from '@/lib/windows/layout';
import { getArea, getScroll, getWindows, useWindows } from '@/lib/windows/store';
import './guide.css';

const TIPS = {
  open: ['Start here', 'Hold any page in the menu, drag it here and drop it on a side. For pages of another module, rest the pointer on its name at the top.'],
  move: ['Move this window', 'Drag this bar onto the other window to swap them, or to a side to move it. Double-click it for full size.'],
  size: ['Wider or narrower', 'Drag this line, or press + and − on a window. If it all gets wider than your screen, scroll sideways.'],
};
const ORDER = ['open', 'move', 'size'];
const localKey = (user) => `onx_windows_guide:${user}`;
const readLocal = (user) => { try { return JSON.parse(localStorage.getItem(localKey(user)) || '[]'); } catch { return []; } };

/** Which parts this person has seen; null until the account has answered. */
function useSeen(user) {
  const [seen, setSeen] = useState(null);
  useEffect(() => {
    let live = true; setSeen(null);
    if (!user) return undefined;
    fetchUiPreferences(user).then((res) => { if (live) setSeen([...new Set([...(res?.data?.windows_guide || []), ...readLocal(user)])]); }).catch(() => {});
    return () => { live = false; };
  }, [user]);
  const mark = useCallback((...parts) => setSeen((was) => {
    const next = [...new Set([...(was || []), ...parts])];
    if (was && next.length === was.length) return was;
    try { localStorage.setItem(localKey(user), JSON.stringify(next)); } catch { /* storage blocked */ }
    api.put('/ui-preferences', { windows_guide: next }, { _silent: true }).catch(() => {});
    return next;
  }), [user]);
  return [seen, mark];
}

const Picture = ({ kind }) => (
  <svg viewBox="0 0 120 70" aria-hidden="true">
    {kind === 'open' && <><path fill="#0d3b66" d="M0 0h26v70H0z" /><path fill="#fff" stroke="#9fb1c8" d="M32 6h40v58H32z" /><path fill="#1d4ed833" stroke="#1d4ed8" strokeDasharray="4 3" d="M76 6h38v58H76z" /><path className="onxg-mv" style={{ '--d': '72px' }} fill="#fff" stroke="#0d3b66" d="M5 28h32v13H5z" /></>}
    {kind === 'swap' && <><path fill="#fff" stroke="#9fb1c8" d="M6 6h52v58H6zM62 6h52v58H62z" /><path fill="#cbd7e6" d="M62 6h52v11H62z" /><path className="onxg-mv" style={{ '--d': '56px' }} fill="#0d3b66" d="M6 6h52v11H6z" /></>}
    {kind === 'wide' && <><path fill="#fff" stroke="#9fb1c8" d="M6 6h108v46H6z" /><path className="onxg-mv" style={{ '--d': '30px' }} fill="#1d4ed8" d="M44 6h5v46h-5z" /><path fill="#d5deea" d="M6 57h108v7H6z" /><path className="onxg-mv" style={{ '--d': '48px' }} fill="#6c87a8" d="M6 57h60v7H6z" /></>}
  </svg>
);

/** The demonstration: drawn windows over the work area, with the same rules as the real ones. Nothing real is touched. */
function Demo({ box, onEnd }) {
  const A = { w: box.w - GAP, h: box.h - GAP * 2 };
  const [view, setView] = useState({ s: { tree: { id: 'a' }, floats: [], wide: 0, wins: {}, live: 'a' }, x: 0 });
  const [hand, setHand] = useState(null); const [say, setSay] = useState('');
  const names = useRef({ a: 'Tasks', b: 'Trademark Sphere', c: 'Clients', d: 'Document Checklist' });
  const done = useRef(onEnd); done.current = onEnd;
  useEffect(() => {
    let live = true; let now = { s: { tree: { id: 'a' }, floats: [], wide: 0, wins: {}, live: 'a' }, x: 0 };
    const quick = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const menu = [...document.querySelectorAll('aside .sidebar-scroll a')].map((a) => a.getBoundingClientRect()).filter((r) => r.width && r.bottom < window.innerHeight);
    const from = (i) => { const r = menu[Math.min(i, menu.length - 1)]; return r ? [r.left + 60 - box.x - GAP, r.top + r.height / 2 - box.y - GAP] : [-100, 80 + i * 40]; };
    let at = [A.w / 2, A.h / 2];
    const show = (more) => { if (!live) throw new Error('over'); now = { ...now, ...more }; setView(now); };
    const wait = (ms) => new Promise((ok, no) => { setTimeout(() => (live ? ok() : no(new Error('over'))), quick ? ms / 2 : ms); });
    const go = async ([x, y], ms, each) => {
      const [x0, y0] = at; const t0 = performance.now();
      for (;;) {
        const k = quick ? 1 : Math.min(1, (performance.now() - t0) / ms); const e = k * k * (3 - 2 * k);
        at = [x0 + (x - x0) * e, y0 + (y - y0) * e]; if (!live) throw new Error('over');
        setHand(at); each?.(...at);
        if (k === 1) return;
        await new Promise(requestAnimationFrame);                                             // eslint-disable-line no-await-in-loop
      }
    };
    const spot = (id) => places(now.s, A).spots.find((r) => r.id === id);
    const carry = async (id, to, words, isNew) => {
      setSay(words); await wait(300);
      const look = (x, y) => (to === 'float' ? { do: 'float' } : aim(now.s, A, x + now.x, y, isNew ? undefined : id, (one) => names.current[one]));
      const end = to === 'float' ? [A.w / 2, A.h - 40] : [to[0] * A.w, to[1] * A.h];
      await go(end, 1200, (x, y) => show({ ghost: names.current[id], target: look(x, y) }));
      await wait(550); const t = look(...end);
      show({ ghost: null, target: null, s: t ? land(now.s, A, t, id).s : now.s }); await wait(1100);
    };
    (async () => {
      await wait(400); await go(from(1), 700); await carry('b', [0.93, 0.5], 'Drag a page from the menu to the right side: it opens beside', true);
      const b = spot('b'); await go([b.x + 60, 16], 600); await carry('b', [0.25, 0.5], 'Drag a window by its bar onto another: they swap places');
      setSay('Drag the line between them to make one bigger');
      const bar = places(now.s, A).bars[0]; const { tree } = now.s; await go([bar.x + 3, A.h / 2], 600);
      await go([bar.x + A.w * 0.12, A.h / 2], 900, (x) => show({ s: { ...now.s, tree: pullLine({ ...now.s, tree }, bar, x - bar.x).tree } })); await wait(700);
      setSay('Press + to make a window wider. The others keep their size');
      const r = spot('b'); await go([r.x + r.w - 128, 16], 600);
      for (let i = 0; i < 3; i += 1) { show({ s: widen(now.s, A, 'b', 140) }); await wait(420); }          // eslint-disable-line no-await-in-loop
      if (now.s.wide) {
        setSay('Wider than the screen? Scroll sideways'); const most = now.s.wide + GAP - A.w;
        await go([A.w * 0.3, A.h - 12], 600); await go([A.w * 0.7, A.h - 12], 1100, (x) => show({ x: (most * (x - A.w * 0.3)) / (A.w * 0.4) })); await wait(600);
        setSay('“Fit to screen” brings them all back'); show({ x: 0, s: { ...now.s, wide: 0 } }); await wait(1100);
      }
      await go(from(2), 700); await carry('c', [0.88, 0.93], 'Drop near the bottom: it opens below', true);
      await go(from(3), 700); await carry('d', 'float', 'Drop on “Float”: it stays on top as a small window', true);
      const f = now.s.floats[0]; await go([f.x + 80, f.y + 14], 600);
      const dx = at[0] - f.x; const dy = at[1] - f.y; await go([80, 90], 1100, (x, y) => show({ s: { ...now.s, floats: [{ ...f, x: Math.max(4, x - dx), y: Math.max(4, y - dy) }] } }));
      await wait(900); done.current();
    })().catch(() => {});
    const key = (e) => { if (e.key === 'Escape') { live = false; done.current(); } };
    window.addEventListener('keydown', key);
    return () => { live = false; window.removeEventListener('keydown', key); };
    // plays once, from the start to the end
  }, []);                                                                                       // eslint-disable-line react-hooks/exhaustive-deps
  const { s, x } = view; const { spots } = places(s, A);
  const sheet = (r, isFloat) => (
    <div key={r.id} className={`onxg-win ${s.live === r.id ? 'live' : ''} ${isFloat ? 'float' : ''}`} style={{ left: r.x - (isFloat ? 0 : x), top: r.y, width: r.w, height: r.h }}>
      <b>{names.current[r.id]}<i>−　+　×</i></b><p /><div><span /><span /><span /></div><em /><em /><em />
    </div>
  );
  return (
    <div className="onxg-stage" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} role="img" aria-label="Demonstration of the windows">
      <div className="onxg-floor">
        {spots.map((r) => sheet(r))}{s.floats.map((r) => sheet(r, true))}
        {view.target?.r && <div className="onxg-drop" style={{ left: view.target.r.x - x, top: view.target.r.y, width: view.target.r.w, height: view.target.r.h }}><b>{view.target.say}</b></div>}
        {s.wide > 0 && <div className="onxg-bar"><i style={{ width: `${(A.w / s.wide) * 100}%`, left: `${(x / s.wide) * 100}%` }} /></div>}
      </div>
      {view.ghost && hand && <div className="onxg-ghost" style={{ left: box.x + GAP + hand[0] + 14, top: box.y + GAP + hand[1] + 14 }}>{view.ghost}</div>}
      {hand && <svg className="onxg-hand" style={{ left: box.x + GAP + hand[0], top: box.y + GAP + hand[1] }} viewBox="0 0 24 24"><path d="M5 2l14 9-6.5 1.2L9 19z" /></svg>}
      <div className="onxg-say" role="status"><span>{say}</span><button type="button" onClick={() => done.current()}>Stop</button></div>
    </div>
  );
}

/** `open`: the person asked for the guide. `ready`: this screen can hold windows. */
export default function WindowsGuide({ user, box, open, onClose, ready, mainRef }) {
  const s = useWindows();
  const [seen, mark] = useSeen(ready ? user : null);
  const [stage, setStage] = useState(null);                      // null | 'welcome' | 'demo'
  const first = useRef(null);

  useEffect(() => { if (open) setStage('welcome'); }, [open]);
  useEffect(() => {                                              // the first time: once the page is quiet and nothing covers it
    if (!ready || !seen || seen.includes('welcome') || stage || s) return undefined;
    const timer = setInterval(() => {
      if (document.hidden) return;
      const el = document.elementFromPoint(box.x + box.w / 2, box.y + box.h / 2);
      if (el && mainRef.current?.contains(el) && !document.querySelector('[role=dialog]') && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '')) setStage('welcome');
    }, 3000);
    return () => clearInterval(timer);
  }, [ready, seen, stage, s, box.x, box.y, box.w, box.h, mainRef]);
  const many = Boolean(s && Object.keys(s.wins).length > 1);
  useEffect(() => { if (many && seen) mark('welcome', 'open'); }, [many, seen, mark]);
  useEffect(() => { if (stage === 'welcome') first.current?.focus({ preventScroll: true }); }, [stage]);

  const end = () => { mark('welcome'); setStage(null); onClose?.(); };
  if (!ready) return null;
  if (stage === 'demo') return <Demo box={box} onEnd={() => { end(); }} />;
  if (stage === 'welcome') {
    return (
      <div className="onxg-veil" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} onKeyDown={(e) => { if (e.key === 'Escape') end(); }}>
        <div className="onxg-card" role="dialog" aria-labelledby="onxg-title">
          <h2 id="onxg-title">{seen?.includes('welcome') ? 'Work on many pages together' : 'New: work on many pages together'}</h2>
          <p>Drag any page from the menu and drop it where you want it.</p>
          <ul>
            <li><Picture kind="open" /><b>Open beside</b><span>Drag a menu page to any side</span></li>
            <li><Picture kind="swap" /><b>Swap or move</b><span>Drag a window by its top bar</span></li>
            <li><Picture kind="wide" /><b>Wider or narrower</b><span>Press + or −, or drag the line. Scroll sideways for the rest</span></li>
          </ul>
          <div><button ref={first} type="button" className="go" onClick={() => setStage('demo')}>Show me</button><button type="button" onClick={end}>Try it myself</button>
            <small>See this again any time from <strong>Windows guide</strong> at the top.</small></div>
        </div>
      </div>
    );
  }
  if (!seen || !seen.includes('welcome')) return null;
  const tip = ORDER.find((part) => !seen.includes(part));
  if (!tip || (tip === 'open' ? s : !many) || s?.big) return null;
  let place = { left: box.x + 14, top: box.y + 14 }; let side = tip === 'open';
  if (tip !== 'open') {
    const area = getArea(); const { spots, bars } = places(getWindows(), area); const r = spots.find((one) => one.id === s.live) || spots[0];
    if (tip === 'move') place = { left: area.x + r.x - getScroll() + 18, top: area.y + r.y + 44 };
    else if (bars[0]) { side = bars[0].dir === 'row'; place = side ? { left: area.x + bars[0].x - getScroll() + 18, top: area.y + bars[0].y + bars[0].h / 2 - 34 } : { left: area.x + bars[0].x - getScroll() + 30, top: area.y + bars[0].y + 16 }; } else return null;
    place.left = Math.max(box.x + 8, Math.min(place.left, box.x + box.w - 308));
  }
  return (
    <div className={`onxg-tip ${side ? 'side' : ''}`} role="status" style={place}>
      <b>{TIPS[tip][0]}</b>{TIPS[tip][1]}
      <div><span>Tip {ORDER.indexOf(tip) + 1} of 3</span><button type="button" onClick={() => mark(tip)}>Got it</button></div>
    </div>
  );
}
