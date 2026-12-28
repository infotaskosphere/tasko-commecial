// Keeps `data-has` marks on the elements that satisfy the app's `:has(...)` conditions (see hasConditions.js).
// Marks are written as soon as the page changes, before the browser paints it.
import { HAS_CONDITIONS } from './hasConditions.js';

const WATCHED = ['class', 'id', 'style', 'href', 'disabled', 'role', 'title', 'aria-label', 'aria-selected', 'autocomplete'];

// Splits at `separator`, ignoring anything inside brackets or parentheses.
const split = (text, separator) => {
  const parts = [''];
  let depth = 0;
  for (const ch of text) {
    if (ch === '[' || ch === '(') depth += 1;
    if (ch === ']' || ch === ')') depth -= 1;
    if (ch === separator && !depth) parts.push('');
    else parts[parts.length - 1] += ch;
  }
  return parts.map((part) => part.trim());
};

// `> a > b` means: b is found anywhere, and the marked element is two levels above it.
export const PARTS = HAS_CONDITIONS.map((condition) => split(condition, ',').map((part) => (
  part.startsWith('>')
    ? { selector: part.slice(1).trim(), levels: split(part, '>').length - 1 }
    : { selector: part, levels: 0 }
)));

export function markHas(doc) {
  const wanted = new Map();
  const add = (el, key) => {
    let keys = wanted.get(el);
    if (!keys) wanted.set(el, keys = new Set());
    if (keys.has(key)) return false;
    keys.add(key);
    return true;
  };
  PARTS.forEach((parts, index) => {
    const key = `k${index}`;
    parts.forEach(({ selector, levels }) => {
      doc.querySelectorAll(selector).forEach((match) => {
        let el = match.parentElement;
        if (levels) {
          for (let step = 1; step < levels && el; step += 1) el = el.parentElement;
          if (el) add(el, key);
        } else {
          while (el && add(el, key)) el = el.parentElement;
        }
      });
    });
  });
  doc.querySelectorAll('[data-has]').forEach((el) => { if (!wanted.has(el)) el.removeAttribute('data-has'); });
  wanted.forEach((keys, el) => {
    const value = [...keys].join(' ');
    if (el.getAttribute('data-has') !== value) el.setAttribute('data-has', value);
  });
}

// Animations rewrite `style` many times a second; only a max-width change can matter to a condition.
const matters = (record) => record.type !== 'attributes' || record.attributeName !== 'style'
  || `${record.oldValue}${record.target.getAttribute('style')}`.includes('max-width');

if (typeof document !== 'undefined' && typeof MutationObserver !== 'undefined') {
  const run = () => { try { markHas(document); } catch { /* styling only: never break the page */ } };
  new MutationObserver((records) => { if (records.some(matters)) run(); }).observe(document.documentElement, {
    childList: true, subtree: true, attributes: true, attributeOldValue: true, attributeFilter: WATCHED,
  });
  run();
}
