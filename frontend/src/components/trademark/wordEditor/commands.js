// Editing commands for the Word-style page. They work on the page element that holds the text (`root`) through the browser's
// own editing engine, so undo / redo, Ctrl+B / I / U and spell-check behave as in any editor.
import { firstFamily, stackFor } from './fonts';
import { applyCase } from './styles';

const LEAF_BLOCKS = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, div, td, th';
const BLOCKS = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, div, td, th, ul, ol, table, tr';

export const exec = (cmd, value = null) => document.execCommand(cmd, false, value);
/** Edits made straight on the page (not through the browser's editing engine) must still count as an edit, so they are kept with the draft. */
const commit = (root) => root.dispatchEvent(new Event('input', { bubbles: true }));
const css = () => exec('styleWithCSS', true);

export function getRange(root) {
  const sel = window.getSelection();
  if (!sel || !sel.rangeCount) return null;
  const r = sel.getRangeAt(0);
  return root.contains(r.commonAncestorContainer) ? r : null;
}

export function putRange(range) {
  if (!range) return;
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

/** The text blocks the selection touches (innermost ones, so a table cell's paragraph rather than the table). */
export function blocksIn(root, range) {
  if (!range) return [];
  const out = [];
  root.querySelectorAll(LEAF_BLOCKS).forEach((el) => {
    if (!range.intersectsNode(el)) return;
    if (el.querySelector(BLOCKS)) return;
    out.push(el);
  });
  if (!out.length) {
    let n = range.startContainer;
    while (n && n !== root && !(n.nodeType === 1 && n.matches?.(LEAF_BLOCKS))) n = n.parentNode;
    if (n && n !== root) out.push(n);
  }
  return out;
}

// ── font ──────────────────────────────────────────────────────────────────────

export function setFontFamily(name) {
  css();
  exec('fontName', stackFor(name));
}

/** Exact point sizes: the browser only knows seven sizes, so apply the biggest and rewrite it as the size asked for. */
export function setFontSize(root, pt, pending) {
  css();
  exec('fontSize', '7');
  const fixed = fixSizes(root, pt);
  if (pending) pending.current = fixed ? null : pt;
}

export function fixSizes(root, pt) {
  let changed = false;
  root.querySelectorAll('font[size="7"], span[style*="xxx-large"]').forEach((el) => {
    changed = true;
    if (el.tagName === 'FONT') {
      const span = document.createElement('span');
      span.style.fontSize = `${pt}pt`;
      while (el.firstChild) span.appendChild(el.firstChild);
      el.replaceWith(span);
    } else {
      el.style.fontSize = `${pt}pt`;
    }
  });
  return changed;
}

export function currentSizePt() {
  const sel = window.getSelection();
  let n = sel?.anchorNode;
  if (!n) return null;
  if (n.nodeType === 3) n = n.parentElement;
  return n ? Math.round(parseFloat(getComputedStyle(n).fontSize) * 0.75 * 10) / 10 : null;
}

export function setColor(kind, color) {
  css();
  if (kind === 'fore') exec('foreColor', color || '#000000');
  else if (!exec('hiliteColor', color || 'transparent')) exec('backColor', color || 'transparent');
}

export function changeCase(root, mode) {
  const r = getRange(root);
  if (!r || r.collapsed) return false;
  const box = document.createElement('div');
  box.appendChild(r.cloneContents());
  const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  // sentence / title case look at the whole selection, so run them over the joined text and hand each piece back
  const joined = applyCase(nodes.map((n) => n.nodeValue).join(''), mode);
  let at = 0;
  nodes.forEach((n) => { const len = n.nodeValue.length; n.nodeValue = joined.slice(at, at + len); at += len; });
  exec('insertHTML', box.innerHTML);
  return true;
}

export function clearFormatting(root) {
  exec('removeFormat');
  exec('unlink');
  const r = getRange(root);
  // sizes written on the paragraph itself are formatting too
  blocksIn(root, r).forEach((b) => { b.style.fontSize = ''; b.style.fontWeight = ''; b.style.fontStyle = ''; b.style.color = ''; b.style.letterSpacing = ''; });
}

export function applyCharStyle(root, spec) {
  const r = getRange(root);
  if (!r || r.collapsed) return false;
  const box = document.createElement('div');
  box.appendChild(r.cloneContents());
  exec('insertHTML', `<span style="${spec.css}">${box.innerHTML}</span>`);
  return true;
}

// ── paragraph ─────────────────────────────────────────────────────────────────

export function setAlign(kind) {
  css();
  exec({ left: 'justifyLeft', center: 'justifyCenter', right: 'justifyRight', justify: 'justifyFull' }[kind]);
}

export function setLineSpacing(root, n) {
  blocksIn(root, getRange(root)).forEach((b) => { b.style.lineHeight = String(n); });
  commit(root);
}

export function setShading(root, color) {
  blocksIn(root, getRange(root)).forEach((b) => { b.style.backgroundColor = color || ''; });
  commit(root);
}

export function toggleBorders(root) {
  const blocks = blocksIn(root, getRange(root));
  const all = blocks.length && blocks.every((b) => b.style.border);
  blocks.forEach((b) => {
    b.style.border = all ? '' : '1px solid #000000';
    b.style.padding = all ? '' : '2px 4px';
  });
  commit(root);
}

export function applyBlockStyle(root, spec) {
  blocksIn(root, getRange(root)).forEach((b) => {
    Object.entries(spec.css).forEach(([k, v]) => { b.style[k] = v; });
    // words already sized or coloured by hand would hide the style, so the style wins
    b.querySelectorAll('span').forEach((s) => { s.style.fontSize = ''; s.style.color = ''; s.style.letterSpacing = ''; if (spec.css.fontWeight === '') s.style.fontWeight = ''; });
  });
  commit(root);
}

/** Choose the number / bullet style of the list(s) the selection is in — making it a list first when it is not one yet. */
export function setListFormat(root, kind, id) {
  const tag = kind === 'ol' ? 'OL' : 'UL';
  const cmd = kind === 'ol' ? 'insertOrderedList' : 'insertUnorderedList';
  exec('styleWithCSS', false);
  const inRightList = () => { let n = window.getSelection()?.anchorNode; while (n && n !== root) { if (n.nodeType === 1 && n.tagName === tag) return true; n = n.parentNode; } return false; };
  if (!inRightList()) exec(cmd);                    // not a list (or the other kind): make it one
  const range = getRange(root);
  if (!range) return false;
  const hit = [...root.querySelectorAll(tag.toLowerCase())].filter((l) => range.intersectsNode(l));
  const lists = hit.filter((l) => !hit.some((o) => o !== l && l.contains(o)));       // the innermost ones, not the lists around them
  lists.forEach((l) => { l.style.listStyleType = id || ''; });
  commit(root);
  return lists.length > 0;
}

export function insertTable(rows, cols) {
  const cell = '<td style="border:1px solid #000000;padding:4px;vertical-align:top"><br></td>';
  const body = Array.from({ length: rows }, () => `<tr>${cell.repeat(cols)}</tr>`).join('');
  exec('insertHTML', `<table style="width:100%;border-collapse:collapse;border:1px solid #000000"><tbody>${body}</tbody></table><p style="margin:0"><br></p>`);
}

// ── rows and columns ──────────────────────────────────────────────────────────

/** The table cell of the page that `node` is in, if any. */
export function cellOf(root, node) {
  const el = node?.nodeType === 1 ? node : node?.parentElement;
  const cell = el?.closest?.('td, th');
  return cell && root.contains(cell) ? cell : null;
}

// an empty cell or line that looks like the one it is copied from
function emptied(cell) {
  const copy = cell.cloneNode(false);
  const first = cell.firstElementChild;
  if (first && /^(P|DIV)$/.test(first.tagName)) {
    const line = first.cloneNode(false);
    line.innerHTML = '<br>';
    copy.appendChild(line);
  } else copy.innerHTML = '<br>';
  return copy;
}

// which column of the table a cell starts at, counting the cells that span several
const columnOf = (cell) => [...cell.parentElement.cells].slice(0, cell.cellIndex).reduce((n, c) => n + c.colSpan, 0);
const cellAt = (row, column) => {
  let start = 0;
  for (const cell of row.cells) {
    if (column < start + cell.colSpan) return { cell, start };
    start += cell.colSpan;
  }
  return null;
};

export function insertRow(cell, below) {
  const row = cell.parentElement;
  const copy = row.cloneNode(false);
  [...row.cells].forEach((c) => copy.appendChild(emptied(c)));
  row.parentElement.insertBefore(copy, below ? row.nextSibling : row);
  return copy.cells[Math.min(cell.cellIndex, copy.cells.length - 1)];
}

// widths given in percent: room for a new column is taken from the widest one, and given back to it, so that the
// narrow columns are not squeezed until their words break
const percent = (cell) => (cell.style.width.endsWith('%') ? parseFloat(cell.style.width) : 0);
const setPercent = (cell, value) => { cell.style.width = `${Math.round(value * 100) / 100}%`; };
const widest = (cells) => cells.reduce((a, b) => (percent(b) > percent(a) ? b : a));

export function insertColumn(cell, right) {
  const table = cell.closest('table');
  const column = columnOf(cell) + (right ? cell.colSpan - 1 : 0);
  let added = cell;
  [...table.rows].forEach((row) => {
    const found = cellAt(row, column);
    if (!found) return;
    const inside = right ? found.start + found.cell.colSpan - 1 > column : found.start < column;
    if (inside) { found.cell.colSpan += 1; return; }      // the new column falls within a wide cell
    const copy = emptied(found.cell);
    copy.colSpan = 1;
    const others = [...row.cells];
    if (others.every(percent)) {
      const giver = widest(others);
      const share = Math.min(percent(giver) / 2, 100 / (others.length + 1));
      setPercent(giver, percent(giver) - share);
      setPercent(copy, share);
    }
    row.insertBefore(copy, right ? found.cell.nextSibling : found.cell);
    if (row === cell.parentElement) added = copy;
  });
  table.querySelectorAll(':scope > colgroup').forEach((g) => g.remove());
  return added;
}

export function deleteRow(cell) {
  const table = cell.closest('table');
  const at = cell.parentElement.rowIndex;
  cell.parentElement.remove();
  if (!table.rows.length) { table.remove(); return null; }
  const row = table.rows[Math.min(at, table.rows.length - 1)];
  return row.cells[Math.min(cell.cellIndex, row.cells.length - 1)];
}

export function deleteColumn(cell) {
  const table = cell.closest('table');
  const column = columnOf(cell);
  const mine = cell.parentElement;
  [...table.rows].forEach((row) => {
    const found = cellAt(row, column);
    if (!found) return;
    if (found.cell.colSpan > 1) { found.cell.colSpan -= 1; return; }
    const freed = percent(found.cell);
    found.cell.remove();
    const left = [...row.cells];
    if (freed && left.length && left.every(percent)) { const taker = widest(left); setPercent(taker, percent(taker) + freed); }
  });
  if (![...table.rows].some((r) => r.cells.length)) { table.remove(); return null; }
  table.querySelectorAll(':scope > colgroup').forEach((g) => g.remove());
  return mine.cells[Math.max(0, Math.min(cell.cellIndex, mine.cells.length - 1))] || null;
}

export function insertPageBreak() {
  exec('insertHTML', '<hr data-pb="1" class="pb"><p style="margin:0"><br></p>');
}

// ── find & replace ────────────────────────────────────────────────────────────

/** Every place the text occurs, as ranges (a match may run across bold / plain pieces of the same line). */
export function findAll(root, query, matchCase) {
  if (!query) return [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  let text = '';
  while (walker.nextNode()) {
    const n = walker.currentNode;
    nodes.push({ n, start: text.length });
    text += n.nodeValue;
  }
  const hay = matchCase ? text : text.toLowerCase();
  const needle = matchCase ? query : query.toLowerCase();
  const at = (pos) => {
    for (let i = nodes.length - 1; i >= 0; i -= 1) if (pos >= nodes[i].start) return { node: nodes[i].n, offset: pos - nodes[i].start };
    return null;
  };
  const out = [];
  for (let i = hay.indexOf(needle); i !== -1; i = hay.indexOf(needle, i + needle.length)) {
    const a = at(i);
    const b = at(i + needle.length - 1);
    if (!a || !b) continue;
    const range = document.createRange();
    range.setStart(a.node, a.offset);
    range.setEnd(b.node, b.offset + 1);
    out.push(range);
  }
  return out;
}

export function replaceRange(range, text) {
  putRange(range);
  exec('insertText', text);
}

// ── format painter ────────────────────────────────────────────────────────────

export function copyFormat(root) {
  const sel = window.getSelection();
  let n = sel?.anchorNode;
  if (!n || !root.contains(n)) return null;
  if (n.nodeType === 3) n = n.parentElement;
  const cs = getComputedStyle(n);
  return {
    family: firstFamily(cs.fontFamily), size: Math.round(parseFloat(cs.fontSize) * 0.75 * 10) / 10,
    bold: document.queryCommandState('bold'), italic: document.queryCommandState('italic'),
    underline: document.queryCommandState('underline'), strike: document.queryCommandState('strikeThrough'),
    color: cs.color, bg: cs.backgroundColor,
  };
}

const rgbToHex = (rgb) => {
  const m = String(rgb).match(/\d+(\.\d+)?/g);
  if (!m || m.length < 3) return null;
  if (m.length >= 4 && Number(m[3]) === 0) return null;
  return `#${m.slice(0, 3).map((x) => Number(x).toString(16).padStart(2, '0')).join('')}`;
};

export function pasteFormat(root, f, pending) {
  if (!f) return;
  const flip = (cmd, want) => { if (document.queryCommandState(cmd) !== want) exec(cmd); };
  flip('bold', f.bold); flip('italic', f.italic); flip('underline', f.underline); flip('strikeThrough', f.strike);
  setFontFamily(f.family);
  setFontSize(root, f.size, pending);
  setColor('fore', rgbToHex(f.color) || '#000000');
  setColor('back', rgbToHex(f.bg));
}

// ── what the ribbon shows for the caret ───────────────────────────────────────

export function readFormat(root) {
  const sel = window.getSelection();
  if (!sel || !sel.rangeCount || !root.contains(sel.anchorNode)) return null;
  let n = sel.anchorNode;
  if (n.nodeType === 3) n = n.parentElement;
  if (!n) return null;
  const cs = getComputedStyle(n);
  const q = (c) => { try { return document.queryCommandState(c); } catch { return false; } };
  const block = blocksIn(root, getRange(root))[0];
  const bs = block ? getComputedStyle(block) : cs;
  return {
    family: firstFamily(cs.fontFamily), size: Math.round(parseFloat(cs.fontSize) * 0.75 * 10) / 10,
    bold: q('bold'), italic: q('italic'), underline: q('underline'), strike: q('strikeThrough'), sub: q('subscript'), sup: q('superscript'),
    align: q('justifyCenter') ? 'center' : q('justifyRight') ? 'right' : q('justifyFull') ? 'justify' : 'left',
    ul: q('insertUnorderedList'), ol: q('insertOrderedList'),
    listFormat: (n.closest('ol,ul') && n.closest('ol,ul').style.listStyleType) || '',
    line: Math.round((parseFloat(bs.lineHeight) / parseFloat(bs.fontSize) || 1.15) * 100) / 100,
  };
}
