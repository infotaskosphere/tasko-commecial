// Keeps a popup's built-in close (×) button from sitting on top of anything else.
// Popups with their own header band put badges, counters and buttons at the right
// edge — exactly where the close button is drawn. After the popup opens (and whenever
// its content changes) we look for anything under the close button and give that
// header band enough right padding to clear it.
const PROBE = 'button, a, input, select, textarea, span, p, h1, h2, h3, h4, label, img, svg, [role="button"], [role="tab"]';

export function clearCloseButton(content) {
  if (!content) return;
  const close = content.querySelector(':scope > [data-dialog-close], :scope > .absolute[type="button"]');
  if (!close) return;
  const c = close.getBoundingClientRect();
  if (!c.width) return;
  const hit = (r) => r.width > 0 && r.height > 0 && r.left < c.right + 4 && r.right > c.left - 4 && r.top < c.bottom + 4 && r.bottom > c.top - 4;
  for (const el of content.querySelectorAll(PROBE)) {
    if (close.contains(el) || el.contains(close) || el.classList.contains('sr-only')) continue;
    const r = el.getBoundingClientRect();
    if (!hit(r)) continue;
    // The band is the direct child of the popup that holds this element.
    let band = el;
    while (band.parentElement && band.parentElement !== content) band = band.parentElement;
    if (band === close || band === el && band.parentElement !== content) continue;
    const have = parseFloat(getComputedStyle(band).paddingRight) || 0;
    const want = Math.ceil(c.width + (content.getBoundingClientRect().right - c.right) + 12);
    band.style.paddingRight = `${Math.max(have, want)}px`;
  }
}

// The close button should be as tall as the tab / badge sitting right next to it,
// on the same line. Looks at the nearest boxed element to its left and copies its height.
export function matchNeighbourHeight(content) {
  if (!content) return;
  const close = content.querySelector(':scope > [data-dialog-close], :scope > .absolute[type="button"]');
  if (!close) return;
  const c = close.getBoundingClientRect();
  if (!c.width) return;
  const box = content.getBoundingClientRect();
  let best = null;
  for (const el of content.querySelectorAll(PROBE)) {
    if (close.contains(el) || el.contains(close) || el.classList.contains('sr-only')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 16 || r.height < 20 || r.height > 56 || r.right > c.left + 1) continue;
    const mid = (r.top + r.bottom) / 2;
    if (mid < c.top - 8 || mid > c.bottom + 8) continue;
    const cs = getComputedStyle(el);
    const boxed = parseFloat(cs.borderTopWidth) > 0 || (cs.backgroundColor && cs.backgroundColor !== 'rgba(0, 0, 0, 0)');
    if (!boxed) continue;
    const gap = c.left - r.right;
    if (gap > 40) continue;
    if (!best || gap < best.gap) best = { gap, r };
  }
  if (!best) return;
  const h = Math.round(best.r.height);
  close.style.height = `${h}px`;
  close.style.minHeight = `${h}px`;
  close.style.width = `${h}px`;
  close.style.minWidth = `${h}px`;
  close.style.top = `${Math.round((best.r.top + best.r.bottom) / 2 - h / 2 - box.top)}px`;
}

export function watchCloseButton(content) {
  if (!content || typeof MutationObserver === 'undefined') return () => {};
  let raf = 0;
  const run = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => { clearCloseButton(content); matchNeighbourHeight(content); }); };
  const mo = new MutationObserver(run);
  mo.observe(content, { childList: true, subtree: true, characterData: true });
  window.addEventListener('resize', run);
  run();
  return () => { mo.disconnect(); window.removeEventListener('resize', run); cancelAnimationFrame(raf); };
}
