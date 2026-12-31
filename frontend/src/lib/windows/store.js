// The open windows: one state for the app frame, shared by the menu and the work area. null = one page, as always.
import { useSyncExternalStore } from 'react';
import { GAP, MOST_FLOATS, aim, fit, fullWidth, kept, land, leaves, places, pullLine, roomy, widen, without } from './layout';
import { hasTyping, forgetTyping, paneName } from './pane';

let state = null;
let area = { x: 0, y: 0, w: 0, h: 0 };
let scroll = 0;
let owner = null;                       // whose windows these are (sessionStorage key)
let go = () => {};                      // the app's own router
let nameFor = (path) => path;
let count = 0;
const listeners = new Set();

export const getWindows = () => state;
export const getArea = () => area;
export const getScroll = () => scroll;
export const useWindows = (pick = (s) => s) => useSyncExternalStore(
  (fn) => { listeners.add(fn); return () => listeners.delete(fn); }, () => pick(state), () => null);

/** What the app frame needs. It stays the same while a line is pulled, so the header and menu are not drawn again. */
let brief = null;
export function forFrame(s) {
  if (!s) { brief = null; return null; }
  if (!brief || brief.menu !== s.menu || brief.live !== s.live || brief.wins !== s.wins) brief = { menu: s.menu, live: s.live, wins: s.wins };
  return brief;
}

const KEY = (user) => `onx_windows:${user}`;
function remember() {
  if (!owner) return;
  try {
    // a page that lives in the frame itself is opened again like the others after a refresh
    const wins = state && Object.fromEntries(Object.entries(state.wins).map(([id, w]) => [id, { path: w.path }]));
    if (state) sessionStorage.setItem(KEY(owner), JSON.stringify({ ...state, wins, big: null, menu: null }));
    else sessionStorage.removeItem(KEY(owner));
  } catch { /* storage blocked: the windows are simply not kept over a refresh */ }
}
function set(next) {
  const was = state?.live;
  state = next;
  if (!state) scroll = 0;
  setScroll(scroll);
  remember();
  listeners.forEach((fn) => fn());
  if (state?.live !== was) wake();
}
const frame = (id) => { try { return document.querySelector(`iframe[name="${paneName(id)}"]`)?.contentWindow?.__onxPane || null; } catch { return null; } };
/** Only the window in use refreshes by itself. */
function wake() { if (state) Object.keys(state.wins).forEach((id) => frame(id)?.setActive(id === state.live)); }

export const nativeId = (s = state) => (s ? Object.keys(s.wins).find((id) => s.wins[id].native) : undefined);
export const livePath = (s = state) => s?.wins[s.live]?.path || null;
const title = (id) => nameFor(state.wins[id].path);
const newId = () => { count += 1; return `${Date.now().toString(36)}${count}`; };

/** Called by the app frame: who is signed in, the router, and how pages are called. */
export function setUp({ user, navigate, labelFor, restore }) {
  go = navigate; nameFor = labelFor;
  if (owner === user) return;
  owner = user;
  let saved = null;
  try { saved = restore && user ? JSON.parse(sessionStorage.getItem(KEY(user)) || 'null') : null; } catch { /* damaged */ }
  const pages = Object.values(saved?.wins || {});
  set(pages.length > 1 ? saved : null);
  if (pages.length === 1) asPage(pages[0]);
}
export function forgetWindows() { set(null); owner = null; }

export function setArea(next) {
  if (next.x === area.x && next.y === area.y && next.w === area.w && next.h === area.h) return;
  const old = area; area = next;
  if (state && next.w > 0) {
    const wide = state.wide && old.w && state.wide > next.w - GAP ? state.wide : 0;
    set({ ...state, wide, floats: state.floats.map((f) => kept(f, area)) });
  } else listeners.forEach((fn) => fn());
}
export function setScroll(to) {
  const most = state?.tree && state.wide ? Math.max(0, fullWidth(state, area) + GAP - area.w) : 0;
  scroll = Math.max(0, Math.min(most, to || 0));
  document.documentElement.style.setProperty('--onxw-x', `${-scroll}px`);
  followScroll();
}
/** The scroll bar shows the same place. Not before it is drawn long enough: it would stop short and pull the windows back. */
export function followScroll() {
  const bar = document.getElementById('onxw-scroll');
  if (bar && Math.abs(bar.scrollLeft - scroll) > 1 && bar.scrollWidth - bar.clientWidth >= scroll - 1) bar.scrollLeft = scroll;
}
export const scrollBy = (by) => setScroll(scroll + by);
export function reveal(id) {
  const r = state && places(state, area).spots.find((p) => p.id === id);
  if (!r) return;
  if (r.x < scroll || r.w > area.w) setScroll(r.x); else if (r.x + r.w > scroll + area.w) setScroll(r.x + r.w + GAP - area.w);
}

// ── what a drop at x, y on the screen would do ──────────────────────────────
export function aimAt(x, y, { id, overFloat } = {}) {
  if (overFloat) return !id && (state?.floats.length || 0) >= MOST_FLOATS ? null : { do: 'float' };
  const inside = x >= area.x && y >= area.y && x <= area.x + area.w && y <= area.y + area.h;
  if (!inside) return null;
  const s = state || { tree: { id: 'page' }, floats: [], wide: 0 };
  return aim(s, area, x - area.x + scroll, y - area.y, id, (one) => (state ? title(one) : nameFor(window.location.pathname)));
}

/** The page on the screen becomes a window. With something typed in it, it stays as it is instead of opening afresh. */
function begin() {
  const id = newId();
  const path = window.location.pathname + window.location.search + window.location.hash;
  return { tree: { id }, floats: [], wide: 0, big: null, live: id, menu: null, wins: { [id]: { path, native: hasTyping() } } };
}

export function openAt(path, target) {
  const same = state && Object.keys(state.wins).find((id) => bare(state.wins[id].path) === bare(path));
  if (same && target.do !== 'float') { moveTo(same, target); return; }
  const start = state || begin();
  const id = newId();
  const at = target.at === 'page' ? { ...target, at: start.live } : target;
  if (!state && target.do === 'over') { go(path); return; }                 // one page in place of the only one
  const { s, gone } = land({ ...start, wins: { ...start.wins, [id]: { path } } }, area, at, id);
  if (gone && !mayClose(gone, start)) return;
  if (gone) delete s.wins[gone];
  set({ ...s, menu: null });
  reveal(id);
}
const bare = (path) => String(path).split(/[?#]/)[0];

export function moveTo(id, target) {
  if (!target) return;
  if (target.at === id) { focus(id); return; }
  const docked = leaves(state.tree).includes(id);
  if (target.do === 'over' && docked) { set(land(state, area, { ...target, do: 'swap' }, id).s); return; }
  const { s, gone } = land(state, area, target, id);
  if (gone) { if (!mayClose(gone)) return; s.wins = { ...s.wins }; delete s.wins[gone]; }
  set(s); reveal(id);
}

/** A menu click while windows are open: the page opens in the window in use, like it would in the app alone. */
export function openInLive(path) {
  if (!state) return false;
  const ids = Object.keys(state.wins);
  const same = ids.find((id) => bare(state.wins[id].path) === bare(path));
  if (same && same !== state.live) { focus(same); reveal(same); return true; }
  const { live } = state;
  if (ids.length === 1) { if (!mayClose(live)) return true; const native = state.wins[live].native; set(null); if (!native || bare(window.location.pathname) !== path) go(path); return true; }
  if (state.wins[live].native) return false;                               // the app's own router does it
  const pane = frame(live);
  if (pane?.hasTyping?.() && !window.confirm('Leave this page? What you typed in it is not saved.')) return true;
  if (pane?.go) pane.go(path);
  set({ ...state, menu: null, wins: { ...state.wins, [live]: { path, turn: pane?.go ? state.wins[live].turn : (state.wins[live].turn || 0) + 1 } } });
  return true;
}

function mayClose(id, s = state) {
  const w = s.wins[id];
  const typed = w?.native ? hasTyping() : frame(id)?.hasTyping?.();
  return !typed || window.confirm(`Close ${nameFor(w.path)}? What you typed in it is not saved.`);
}
function asPage({ path, native }) {
  set(null);
  if (!native && path !== window.location.pathname + window.location.search + window.location.hash) go(path);
}
export function close(id) {
  if (!state?.wins[id]) return;
  const ids = Object.keys(state.wins);
  if (ids.length === 1) {                                                  // the last one: back to the app as always
    if (state.wins[id].native || mayClose(id)) asPage(state.wins[id]);
    return;
  }
  if (!mayClose(id)) return;
  const wins = { ...state.wins }; const wasNative = wins[id].native; delete wins[id];
  let next = { ...state, wins, tree: without(state.tree, id), floats: state.floats.filter((f) => f.id !== id), big: state.big === id ? null : state.big };
  if (!next.tree && next.floats.length) { next = { ...next, tree: { id: next.floats[0].id }, floats: next.floats.slice(1) }; }
  next = next.tree?.dir === 'row' ? roomy(next, area) : { ...next, wide: 0 };
  if (next.live === id) next.live = leaves(next.tree)[0];
  if (wasNative) forgetTyping();
  const left = Object.keys(wins);
  // One page left: it is the app's own page again, without a window around it. With something typed in it, it is not
  // opened afresh; it only loses its bar (WorkWindows draws a single window like the page itself).
  if (left.length === 1 && (wins[left[0]].native || !frame(left[0])?.hasTyping?.())) { asPage(wins[left[0]]); return; }
  set(next);
}

export function focus(id) { if (state?.wins[id] && (state.live !== id || state.menu)) set({ ...state, live: id, menu: null }); }
export function resizeBy(id, by) { if (!state) return; set({ ...widen({ ...state, big: null }, area, id, by), live: id }); reveal(id); }
export function fitAll() { if (state) { set(fit(state, area)); setScroll(0); } }
export function toggleBig(id) { if (state) set({ ...state, live: id, big: state.big === id ? null : id }); }
export function float(id) { if (state && !state.floats.some((f) => f.id === id) && state.floats.length < MOST_FLOATS && leaves(state.tree).length > 1) set(land(state, area, { do: 'float' }, id).s); }
export function dock(id) {
  if (!state) return false;
  const all = leaves(state.tree); if (all.length >= 4) return false;
  set(land(state, area, { do: 'beside', at: all[all.length - 1], side: 'right' }, id).s); reveal(id);
  return true;
}
export function moveFloat(id, box) { if (state) set({ ...state, floats: state.floats.map((f) => (f.id === id ? kept({ ...f, ...box }, area) : f)) }); }
export function setLine(from, bar, by) { if (state) set({ ...state, tree: pullLine({ ...state, tree: from }, bar, by).tree }); }
export function setEnd(from, by) {
  if (!state) return;
  const ids = leaves(from.tree);
  set({ ...state, ...pickLayout(widen(from, area, ids[ids.length - 1], by)) }); setScroll(1e6);
}
const pickLayout = ({ tree, wide }) => ({ tree, wide });
export function showMenu(section) { if (state) set({ ...state, menu: section }); }

/** What a window tells about itself. */
export const fromPanes = {
  moved(id, path) {
    const w = state?.wins[id];
    if (!w || w.path === path) return;
    set({ ...state, menu: id === state.live ? null : state.menu, wins: { ...state.wins, [id]: { ...w, path } } });
  },
  used: focus,
  scrollBy,
  ready(id) { frame(id)?.setActive(id === state?.live); },
};
/** The app's own page changed (a notice, the search, the Back button). */
export function appMoved(path) {
  if (!state) return;
  const own = nativeId();
  if (own) { if (state.wins[own].path !== path || state.live !== own) set({ ...state, live: own, menu: null, wins: { ...state.wins, [own]: { ...state.wins[own], path } } }); return; }
  openInLive(path);
}
