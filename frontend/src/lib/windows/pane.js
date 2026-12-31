// A page opened in a window of its own (components/windows) is this same app inside a frame, without the header, menu,
// notices and sign-in checks: the app around it does those once for all windows. Must be the first import of
// index.jsx, because it wraps the browser's timers before any page uses them.

const PREFIX = 'onx-window-';
const above = () => { try { return window.parent.__onxWindows || null; } catch { return null; } };

export const IN_PANE = (() => {
  try {
    return typeof window !== 'undefined' && window.self !== window.top && window.name.startsWith(PREFIX)
      && window.parent.location.origin === window.location.origin;
  } catch { return false; }
})();
export const paneName = (id) => PREFIX + id;
const myId = IN_PANE ? window.name.slice(PREFIX.length) : null;

// Boxes a person has typed in and not yet sent: still on the page, still filled, and not a search box.
const touched = new Set();
const isSearch = (box) => box.type === 'search' || /search|filter|find/i.test(`${box.placeholder || ''} ${box.getAttribute('aria-label') || ''}`);
function watchTyping() {
  document.addEventListener('input', (e) => {
    const box = e.target;
    if (e.isTrusted && box?.matches?.('input:not([type=checkbox]):not([type=radio]), textarea, [contenteditable=true]') && !isSearch(box)) touched.add(box);
  }, true);
}
export function hasTyping() {
  for (const box of touched) {
    if (!box.isConnected) touched.delete(box);
    else if (String(box.value ?? box.textContent ?? '').trim() && box.offsetParent !== null) return true;
  }
  return false;
}
export const forgetTyping = () => touched.clear();

let active = true;
const missed = new Set();
/** Only the window in use refreshes by itself. A refresh that came due meanwhile runs once when it is used again. */
function pauseTimers() {
  const every = window.setInterval.bind(window); const stop = window.clearInterval.bind(window);
  window.setInterval = (fn, ms, ...args) => {
    if (typeof fn !== 'function' || !(ms >= 10000)) return every(fn, ms, ...args);
    const run = () => { if (active) fn(...args); else missed.add(run); };
    const id = every(run, ms); runs.set(id, run);
    return id;
  };
  window.clearInterval = (id) => { missed.delete(runs.get(id)); runs.delete(id); stop(id); };
}
const runs = new Map();

/** The router of this window tells the app around it where it is. */
export const tellWhere = (path) => above()?.moved(myId, path);
/** Signed out inside a window: the whole app goes to the sign-in page, not only this frame. */
export const leaveToSignIn = () => { try { window.parent.location.replace('/login'); } catch { window.location.replace('/login'); } };

/** To another website (Google or Microsoft sign-in), which does not let itself be shown inside a window. */
export const leaveApp = (url) => { (IN_PANE ? window.parent : window).location.href = url; };

if (typeof document !== 'undefined') watchTyping();
if (IN_PANE) {
  document.documentElement.classList.add('in-pane');
  try { if (window.parent.onenexaDesktop) window.onenexaDesktop = window.parent.onenexaDesktop; } catch { /* an ordinary browser */ }
  pauseTimers();
  window.__onxPane = {
    go: null,                                              // set once the router is ready (PaneBridge)
    hasTyping,
    setActive(on) {
      active = on;
      if (on) { const due = [...missed]; missed.clear(); due.forEach((run) => run()); }
    },
  };
  const used = () => above()?.used(myId);
  ['pointerdown', 'focusin'].forEach((name) => window.addEventListener(name, used, true));
  // the time a person works is counted by the app around, which does not see what happens inside a frame
  let last = 0;
  ['pointermove', 'keydown', 'wheel', 'touchstart'].forEach((name) => window.addEventListener(name, () => {
    const now = Date.now();
    if (now - last < 2000) return;
    last = now;
    try { window.parent.dispatchEvent(new window.parent.Event('mousemove')); } catch { /* being closed */ }
  }, { capture: true, passive: true }));
  // sideways scrolling that this page has no use for moves the windows
  window.addEventListener('wheel', (e) => {
    const by = e.deltaX || (e.shiftKey ? e.deltaY : 0);
    if (!by) return;
    for (let el = e.target; el instanceof Element; el = el.parentElement) {
      if (el.scrollWidth > el.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(el).overflowX)) return;
    }
    above()?.scrollBy(by);
  }, { passive: true });
}
