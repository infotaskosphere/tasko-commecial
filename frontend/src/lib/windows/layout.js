// Where each window stands. Plain functions on plain data, nothing about React or the browser: a tree of rows and
// columns for the windows side by side, and a list of small floating ones.
//   state: { tree, floats, wide, big, live, wins }    tree: { id } or { dir: 'row' | 'col', kids, size (shares of 1) }
//   A:     the work area { w, h } in pixels;  wide: total width when the windows are wider than the area, else 0

export const GAP = 6;
export const MOST = 4;                 // windows side by side
export const MOST_FLOATS = 2;
export const LEAST = 340;              // narrowest column a page is opened in
export const STEP = 140;               // one press of + or −

export const leaves = (n) => (!n ? [] : n.id ? [n.id] : n.kids.flatMap(leaves));
const room = (A) => A.w - GAP;
export const fullWidth = (s, A) => Math.max(s.wide || 0, room(A));

/** Every window's place, and the lines between them (`at`: the way to the row or column, `i`: after which part). */
export function places(s, A) {
  const spots = []; const bars = [];
  const walk = (n, x, y, w, h, at) => {
    if (n.id) { spots.push({ id: n.id, x, y, w, h }); return; }
    const row = n.dir === 'row'; const space = (row ? w : h) - GAP * (n.kids.length - 1);
    let pos = row ? x : y;
    n.kids.forEach((kid, i) => {
      const len = space * n.size[i];
      if (row) walk(kid, pos, y, len, h, [...at, i]); else walk(kid, x, pos, w, len, [...at, i]);
      pos += len;
      if (i < n.kids.length - 1) {
        bars.push(row ? { at, i, space, dir: 'row', x: pos, y, w: GAP, h } : { at, i, space, dir: 'col', x, y: pos, w, h: GAP });
        pos += GAP;
      }
    });
  };
  if (s.tree) walk(s.tree, 0, 0, fullWidth(s, A), A.h, []);
  return { spots, bars };
}

export function without(n, id) {
  if (!n || n.id) return n && n.id === id ? null : n;
  const kids = []; const size = [];
  n.kids.forEach((kid, i) => { const left = without(kid, id); if (left) { kids.push(left); size.push(n.size[i]); } });
  if (!kids.length) return null;
  if (kids.length === 1) return kids[0];
  const all = size.reduce((a, b) => a + b, 0);
  return { dir: n.dir, kids, size: size.map((k) => k / all) };
}

const SIDES = { left: ['row', true], right: ['row', false], top: ['col', true], bottom: ['col', false] };
export function beside(n, target, id, side) {
  const [dir, first] = SIDES[side];
  if (n.id) return n.id !== target ? n : { dir, kids: first ? [{ id }, n] : [n, { id }], size: [0.5, 0.5] };
  const i = n.kids.findIndex((k) => k.id === target);
  if (i >= 0 && n.dir === dir) {
    const kids = [...n.kids]; const size = [...n.size];
    size[i] /= 2; kids.splice(first ? i : i + 1, 0, { id }); size.splice(i, 0, size[i]);
    return { dir, kids, size };
  }
  return { ...n, kids: n.kids.map((k) => beside(k, target, id, side)) };
}

/** Two windows change places; with an id that is not in the tree, it takes the other's place. */
export const swap = (n, a, b) => (n.id
  ? { id: n.id === a ? b : n.id === b ? a : n.id }
  : { ...n, kids: n.kids.map((k) => swap(k, a, b)) });

// The columns in pixels. Widening one never squeezes the others: the whole gets wider and is scrolled sideways.
const columns = (s, A) => { const space = fullWidth(s, A) - GAP * (s.tree.kids.length - 1); return s.tree.size.map((k) => k * space); };
function withColumns(s, A, px, keep) {
  const gaps = GAP * (px.length - 1); const spare = room(A) - gaps - px.reduce((a, b) => a + b, 0);
  let next = px;
  if (spare > 0) {
    const rest = px.reduce((a, b, i) => (i === keep ? a : a + b), 0);
    next = px.map((p, i) => (i === keep ? p : p + (spare * p) / rest));
  }
  const all = next.reduce((a, b) => a + b, 0);
  return { ...s, tree: { ...s.tree, size: next.map((p) => p / all) }, wide: all + gaps > room(A) + 1 ? all + gaps : 0 };
}
export const roomy = (s, A) => {
  if (!s.tree) return { ...s, wide: 0 };
  return s.tree.dir === 'row' ? withColumns(s, A, columns(s, A).map((p) => Math.max(LEAST, p))) : s;
};

export function widen(s, A, id, by) {
  if (s.floats.some((f) => f.id === id)) {
    return { ...s, floats: s.floats.map((f) => (f.id === id ? kept({ ...f, w: f.w + by }, A) : f)) };
  }
  if (!s.tree) return s;
  if (s.tree.dir === 'row') {
    const px = columns(s, A); const i = s.tree.kids.findIndex((k) => leaves(k).includes(id));
    px[i] = Math.max(LEAST, px[i] + by);
    return withColumns(s, A, px, i);
  }
  const w = fullWidth(s, A) + by;
  return { ...s, wide: w > room(A) + 1 ? w : 0 };
}

export function fit(s, A) {
  const next = { ...s, wide: 0 };
  if (s.tree?.dir === 'row' && columns(next, A).some((p) => p < 260)) next.tree = { ...s.tree, size: s.tree.size.map(() => 1 / s.tree.size.length) };
  return next;
}

/** The line `bar` moved by `by` pixels. */
export function pullLine(s, bar, by) {
  const change = (n, at) => {
    if (at.length) return { ...n, kids: n.kids.map((k, i) => (i === at[0] ? change(k, at.slice(1)) : k)) };
    const size = [...n.size]; const both = size[bar.i] + size[bar.i + 1]; const least = Math.min(0.12, both / 3);
    size[bar.i] = Math.max(least, Math.min(both - least, size[bar.i] + by / bar.space)); size[bar.i + 1] = both - size[bar.i];
    return { ...n, size };
  };
  return { ...s, tree: change(s.tree, bar.at) };
}

/** A floating window stays inside the work area. */
export function kept(f, A) {
  const w = Math.min(A.w, Math.max(300, f.w)); const h = Math.min(A.h, Math.max(200, f.h));
  return { ...f, w, h, x: Math.max(0, Math.min(f.x, A.w - w)), y: Math.max(0, Math.min(f.y, A.h - h)) };
}
export function newFloat(s, A, id) {
  const w = Math.min(520, A.w * 0.6); const h = Math.min(400, A.h * 0.65); const n = s.floats.length * 30;
  return kept({ id, w, h, x: A.w - w - 20 - n, y: A.h - h - 20 - n }, A);
}

/** What dropping at x, y (scrolled with the windows) would do. `id`: a window being moved; none for a new page. */
export function aim(s, A, x, y, id, nameOf = () => '') {
  const { spots } = places(s, A);
  if (!spots.length) return { do: 'first', r: { x: 0, y: 0, w: room(A), h: A.h }, say: 'Open here' };
  const r = spots.find((p) => x >= p.x - GAP && x <= p.x + p.w + GAP && y >= p.y - GAP && y <= p.y + p.h + GAP);
  if (!r || r.id === id) return null;
  const docked = Boolean(id) && leaves(s.tree).includes(id); const name = nameOf(r.id);
  const fx = (x - r.x) / r.w; const fy = (y - r.y) / r.h;
  const [side, near] = [['left', fx], ['right', 1 - fx], ['top', fy], ['bottom', 1 - fy]].sort((a, b) => a[1] - b[1])[0];
  if (near > 0.3) return docked ? { do: 'swap', at: r.id, r, say: `Swap with ${name}` } : { do: 'over', at: r.id, r, say: `Open in place of ${name}` };
  if (!docked && spots.length >= MOST) return { do: 'over', at: r.id, r, say: `${MOST} windows are open. Drop to replace ${name}` };
  const half = { ...r };
  if (side === 'left' || side === 'right') { half.w = r.w / 2; if (side === 'right') half.x += r.w / 2; }
  else { half.h = r.h / 2; if (side === 'bottom') half.y += r.h / 2; }
  return { do: 'beside', at: r.id, side, r: half, say: `${{ left: 'Left of', right: 'Right of', top: 'Above', bottom: 'Below' }[side]} ${name}` };
}

/** `id` dropped on what aim() found. The window that has to go for it is named in `gone`. */
export function land(s, A, target, id) {
  if (target.do === 'swap') return { s: { ...s, tree: swap(s.tree, id, target.at), live: id } };
  let next = { ...s, big: null, live: id, tree: without(s.tree, id), floats: s.floats.filter((f) => f.id !== id) };
  if (target.do === 'float') return { s: { ...roomy(next, A), floats: [...next.floats, newFloat(next, A, id)] } };
  if (target.do === 'over') return { s: { ...next, tree: swap(next.tree, target.at, id) }, gone: target.at };
  next.tree = target.do === 'first' || !next.tree ? { id } : beside(next.tree, target.at, id, target.side);
  next = roomy(next, A);
  return { s: next };
}
