// One-application look: every page's blue header is the same height as Task Management,
// its buttons / tabs sit in a bar BELOW the header (like Tasks), and the gap between
// the header and what follows is identical everywhere. Dashboards are left alone.
//
// Pages build their banners by hand, so this applies the standard at runtime on the
// rendered banner. It only sets inline styles / classes (never moves React-owned nodes).
export const BANNER_H = 101;      // Task Management banner height at 1920px
export const BANNER_GAP = 14;
const SOLO_PAD = 9;     // header → next block
// In the OneNexa phone app the header keeps its own (smaller) height; see mobile-app.css.
const inPhoneApp = () => Boolean(window.Capacitor?.isNativePlatform?.());
const SKIP = /dashboard|^\/people-matrix$|^\/aiweave|^\/engagex$|^\/master-console|^\/finix-ai|^\/$/;

// The header sits near the top of the page, so only look there. Measuring every box on the page (each row of a
// long task list, after every change) froze the browser for half a minute once there were a few hundred tasks.
export function topBlocks(main, top, limit = 600) {
  const out = [];
  let level = [main];
  let seen = 0;
  for (let depth = 0; depth < 8 && level.length && seen < limit; depth += 1) {
    const next = [];
    for (const node of level) {
      for (const el of node.children) {
        if (seen >= limit) break;
        seen += 1;
        // lists of rows are never the header: tables, and rows that are drawn only when scrolled to
        if (/^(TABLE|UL|OL|SVG|STYLE|SCRIPT)$/i.test(el.tagName) || el.style?.contentVisibility === 'auto') continue;
        const r = el.getBoundingClientRect();
        if (r.height && r.top - top >= 400) continue;
        if (/^(DIV|SECTION|HEADER)$/.test(el.tagName)) out.push(el);
        next.push(el);
      }
    }
    level = next;
  }
  return out;
}

function findBanner(main) {
  const mr = main.getBoundingClientRect();
  // Once found, the header stays the header: do not measure the page again on every change.
  const known = main.querySelector('[data-banner-std]');
  if (known) {
    const h = known.getBoundingClientRect().height;
    // a box marked while the page was still loading can turn out not to be the header: then look again
    if (h > 50 && h < 420 && known.querySelector('h1,h2')) return known;
    known.removeAttribute('data-banner-std');
  }
  const cand = topBlocks(main, mr.top).filter((e) => {
    if (e.closest('[role="dialog"],[data-app-dialog]')) return false;
    const cs = getComputedStyle(e); const r = e.getBoundingClientRect();
    // On a phone, or in a narrow window, a header's round decoration is wide enough to be taken for the header itself.
    if (cs.position === 'absolute' && (inPhoneApp() || !e.querySelector('h1,h2'))) return false;
    return cs.backgroundImage.includes('gradient') && r.width > mr.width * 0.6 && r.height > 50 && r.height < 420 && r.top - mr.top < 400;
  });
  if (!cand.length) return null;
  const top0 = Math.min(...cand.map((e) => e.getBoundingClientRect().top));
  // several nested gradient boxes can start at the same place: the banner is the smallest one holding the title
  const same = cand.filter((e) => e.getBoundingClientRect().top - top0 < 40);
  const titled = same.filter((e) => e.querySelector('h1,h2'));
  return (titled.length ? titled : same).sort((a, b) => a.getBoundingClientRect().height - b.getBoundingClientRect().height)[0];
}

function lca(nodes, stop) {
  let a = nodes[0];
  while (a && a !== stop && !nodes.every((n) => a.contains(n))) a = a.parentElement;
  return a;
}

function actionGroup(banner) {
  const btns = [...banner.querySelectorAll('button,[role="tab"],a[role="button"]')].filter((b) => {
    const r = b.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && !b.closest('[data-banner-bar]') && (b.textContent || '').trim().length > 0;
  });
  if (!btns.length) return null;
  let g = lca(btns, banner);
  if (g && /^(BUTTON|A)$/.test(g.tagName)) {
    const par = g.parentElement;
    if (par && par !== banner && !par.querySelector('h1,h2,h3')) g = par;   // lone button inside its own wrapper
    else return g;                                                          // lone button next to the title → styled as a framed tile
  }
  if (!g || g === banner) return null;
  if (g.querySelector('h1,h2,h3')) return null;      // group holds the title → not an action group
  return g;
}

// What the arrangement depends on: the header's box and contents, its button bar, and what follows it.
function signature(banner) {
  const b = banner.getBoundingClientRect();
  const bar = banner.querySelector('[data-banner-bar]')?.getBoundingClientRect();
  let el = banner;
  while (el.parentElement && !el.nextElementSibling) el = el.parentElement;
  const next = el.nextElementSibling?.getBoundingClientRect();
  return [b.width, b.height, b.left, banner.querySelectorAll('*').length, bar && `${bar.top - b.top},${bar.left},${bar.width},${bar.height}`,
    next && next.top - b.bottom, banner.style.marginBottom, window.innerWidth].join('|');
}

export function applyBannerStandard(main, pathname) {
  if (!main || SKIP.test(pathname)) return;
  const banner = findBanner(main);
  if (!banner) return;
  // Re-running undoes and redoes the padding, which lays the whole page out again. Skip it when nothing moved.
  if (banner.dataset.bannerSig && banner.dataset.bannerSig === signature(banner)) return;
  banner.setAttribute('data-banner-std', '1');
  const cs = getComputedStyle(banner);
  if (cs.position === 'static') banner.style.position = 'relative';

  // 1) buttons / tabs → bar below the header
  let group = banner.querySelector('[data-banner-bar]');
  if (!group) {
    group = actionGroup(banner);
    if (group) {
      if (/^(BUTTON|A)$/.test(group.tagName)) {
        group.setAttribute('data-banner-bar', 'solo');
        if (/^\s*(\+|new\b|add\b|schedule\b|generate\b)/i.test(group.textContent || '')) group.setAttribute('data-tone', 'primary');
      } else {
        group.setAttribute('data-banner-bar', '1');
        group.classList.add('ts-task-actionbar');
        group.setAttribute('data-task-action-bar', 'true');
        group.setAttribute('role', 'toolbar');
        if (group.querySelectorAll(':scope > button').length <= 4) group.setAttribute('data-few', '1');
      }
      banner.style.setProperty('overflow', 'visible', 'important');
      banner.style.setProperty('clip-path', 'inset(0 0 -400px 0)', 'important');
    }
  }
  if (group) group.style.setProperty('position', 'absolute', 'important');   // out of the flow before measuring the header

  // 2) same height as Task Management (content is centred by padding)
  const setImp = (k, v, el = banner) => el.style.setProperty(k, v, 'important');
  const title = banner.querySelector('h1,h2');
  if (title && parseFloat(getComputedStyle(title).fontSize) > 24) { setImp('font-size', '1.5rem', title); setImp('line-height', '2rem', title); }
  const padded = [banner, ...[...banner.children].filter((c) => c.tagName !== 'STYLE' && getComputedStyle(c).position !== 'absolute')];
  for (const el of padded) { el.style.removeProperty('padding-top'); el.style.removeProperty('padding-bottom'); }
  const h = banner.getBoundingClientRect().height;
  if (!inPhoneApp() && Math.abs(h - BANNER_H) > 0.5 && h < 180) {
    const host = padded.reduce((best, el) => {
      const cs2 = getComputedStyle(el); const v = (parseFloat(cs2.paddingTop) || 0) + (parseFloat(cs2.paddingBottom) || 0);
      return v > best.v ? { el, v } : best;
    }, { el: banner, v: -1 }).el;
    const hs = getComputedStyle(host);
    const half = (BANNER_H - h) / 2;                      // + grows, - shrinks
    setImp('padding-top', `${Math.max(4, (parseFloat(hs.paddingTop) || 0) + half)}px`, host);
    setImp('padding-bottom', `${Math.max(4, (parseFloat(hs.paddingBottom) || 0) + half)}px`, host);
  }

  if (group) {
    const set = (k, v) => group.style.setProperty(k, v, 'important');
    set('position', 'absolute'); set('right', 'auto'); set('bottom', 'auto');
    set('max-width', 'none'); set('z-index', '5'); set('margin', '0');
    // place it against the banner even when an inner wrapper is the positioned ancestor
    set('top', '0'); set('left', '0'); set('width', 'auto');
    const op = group.offsetParent || banner;
    const opr = op.getBoundingClientRect(); const br = banner.getBoundingClientRect();
    const solo = group.getAttribute('data-banner-bar') === 'solo';
    const pad = solo ? SOLO_PAD : 0;
    set('top', `${br.bottom + BANNER_GAP + pad - opr.top - (op.clientTop || 0)}px`);
    set('left', `${br.left + pad - opr.left - (op.clientLeft || 0)}px`);
    set('width', solo ? '200px' : `${br.width}px`);
    for (const b of group.querySelectorAll('button')) b.toggleAttribute('data-icon-only', !(b.textContent || '').trim());
    for (const b of (group.getAttribute('data-banner-bar') === 'solo' ? [] : group.querySelectorAll(':scope > button'))) {
      if (b.hasAttribute('data-tone')) continue;
      if (/^\s*(\+|new\b|add\b|schedule\b|generate\b)/i.test(b.textContent || '')) b.setAttribute('data-tone', 'primary');
    }
  }

  // 3) identical gap below the header (and below the bar when there is one)
  banner.style.removeProperty('margin-bottom');
  const findNext = () => {
    // the block that really follows the header in the page flow
    let el = banner;
    while (el && el !== main) {
      let sib = el.nextElementSibling;
      while (sib && (sib.tagName === 'STYLE' || sib.tagName === 'SCRIPT' || getComputedStyle(sib).position === 'absolute' || getComputedStyle(sib).display === 'none' || sib.getBoundingClientRect().height < 2)) sib = sib.nextElementSibling;
      if (sib) return { next: sib, nt: sib.getBoundingClientRect().top };
      el = el.parentElement;
    }
    return { next: null, nt: 0 };
  };
  let mb = 0;
  for (let i = 0; i < 5; i += 1) {
    const b = banner.getBoundingClientRect();
    const base = group ? Math.max(b.bottom, group.getBoundingClientRect().bottom + (group.getAttribute('data-banner-bar') === 'solo' ? SOLO_PAD : 0)) : b.bottom;
    let { next, nt } = findNext();
    if (!next) break;
    if (i === 0) { next.style.setProperty('margin-top', '0', 'important'); nt = next.getBoundingClientRect().top; }
    const delta = BANNER_GAP - (nt - base);
    if (Math.abs(delta) < 0.5) break;
    mb += delta;
    banner.style.setProperty('margin-bottom', `${mb}px`, 'important');
  }
  banner.dataset.bannerSig = signature(banner);
}

export function watchBanner(main, getPath) {
  if (!main) return () => {};
  const timers = [];
  const apply = () => { try { applyBannerStandard(main, getPath()); } catch { /* cosmetic only */ } };
  // Entrance animations (translate / fade) move blocks for a moment, so measure again once they settle.
  const run = () => { timers.forEach(clearTimeout); timers.length = 0; [120, 700, 1600].forEach((d) => timers.push(setTimeout(apply, d))); };
  // Changes away from the header (rows added further down a list) cannot move it, so they are ignored: redoing
  // the layout for each of them made long lists stutter while scrolling.
  const mo = new MutationObserver((records) => {
    const banner = main.querySelector('[data-banner-std]');
    // A header that has just appeared is arranged now, before the screen is painted, so its buttons are never
    // seen inside it first and then jumping below. The delayed runs above correct the measurements afterwards.
    if (!main.querySelector('[data-banner-bar]') && records.some((r) => (banner ? banner.contains(r.target)
      : [...r.addedNodes].some((n) => n.nodeType === 1 && (n.matches('h1,h2') || n.querySelector('h1,h2')))))) apply();
    if (!banner || records.some((r) => banner.contains(r.target) || r.target.contains(banner))) run();
  });
  mo.observe(main, { childList: true, subtree: true });
  window.addEventListener('resize', run);
  apply();
  run();
  return () => { mo.disconnect(); window.removeEventListener('resize', run); timers.forEach(clearTimeout); };
}
