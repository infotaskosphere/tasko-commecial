// What a correction made from the proofreading pop-up changes in the form, and on a page that was typed on.

export const amount = (value) => {
  const text = String(value ?? '').replace(/,/g, '').trim();
  if (!text || text === '-') return 0;
  const n = Number(text.replace(/[()]/g, ''));
  return text.startsWith('(') ? -n : n;
};

/** Profit after tax as the report works it out from the figures. */
export const profitOf = (f = {}) => amount(f.revenue) + amount(f.other_income) - amount(f.total_expenses)
  - amount(f.prior_period) - amount(f.exceptional) - amount(f.current_tax) - amount(f.deferred_tax) - amount(f.earlier_tax);

// the same figures on the AOC-4 data sheet
const SHEET = { revenue: 'revenue from operations', other_income: 'other income', total_expenses: 'total expenses',
  prior_period: 'prior period items', exceptional: 'exceptional items', current_tax: 'current tax',
  deferred_tax: 'deferred tax', earlier_tax: 'tax of earlier years' };

export function applyFix(form, fix, values) {
  if (fix.kind === 'figures') {
    const target = fix.year === 'previous' ? 'previous' : 'figures';
    const column = fix.year === 'previous' ? 2 : 1;
    const changed = Object.fromEntries(Object.entries(values).map(([key, v]) => [SHEET[key], v]));
    return { ...form, [target]: { ...form[target], ...values },
      statements: (form.statements || []).map((row) => {
        const v = changed[String(row[0]).toLowerCase()];
        return v === undefined ? row : row.map((x, k) => (k === column ? String(amount(v)) : x));
      }) };
  }
  if (fix.kind === 'meeting') {
    const days = [...(form.meeting_dates || [])];
    const at = days.lastIndexOf(fix.value);                 // of two alike, the second is the one to move
    if (at >= 0) days[at] = values.date;
    return { ...form, meeting_dates: days };
  }
  if (fix.kind === 'detail') return { ...form, details: { ...form.details, [fix.name]: values.value } };
  if (fix.kind === 'auditor') return { ...form, auditor: { ...form.auditor, [fix.name]: values.value } };
  if (fix.kind === 'field') return { ...form, [fix.name]: values.value };
  if (fix.kind === 'addresses') {
    return { ...form, members: form.members.map((m, i) => (values[i] ? { ...m, address: values[i] } : m)) };
  }
  return form;
}

/** A regular expression for words on a page; a number is found with or without its commas. */
export const onPage = (find, flags = 'i') => new RegExp(/^_+$/.test(find) ? '(?<!_)_{10}(?!_)' : /^\d+$/.test(find)
  ? `(?<!\\d)(?<!\\d[.,])${find.split('').join(',?')}(?!\\d|[.,]\\d*[1-9])`
  : find.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+'), flags);

/** Pages typed on by hand keep their typing; only the amount that was wrong is put right. */
export function retype(pages, fix, form) {
  const next = profitOf(fix.year === 'previous' ? form.previous : form.figures);
  if (Math.abs(next - fix.printed) > fix.slack || (fix.printed < 0) !== (fix.worked < 0)) return pages;
  const from = onPage(String(Math.round(Math.abs(fix.worked))), 'g');
  const to = String(Math.round(Math.abs(fix.printed)));
  return Object.fromEntries(Object.entries(pages).map(([key, html]) => [key, String(html).replace(from, to)]));
}

export const YELLOW = 'background-color:#ffff00;-webkit-print-color-adjust:exact;print-color-adjust:exact';

/** Every place `find` appears among the words under `within` is wrapped in a highlighted element. */
export function markWords(within, find, { tag = 'mark', style = YELLOW, focus = false } = {}) {
  if (!find) return;
  const match = onPage(find);
  const walker = document.createTreeWalker(within, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach((first) => {
    let node = first;
    for (let hit = match.exec(node.nodeValue); hit; hit = match.exec(node.nodeValue)) {
      const found = node.splitText(hit.index);
      node = found.splitText(hit[0].length);
      const mark = document.createElement(tag);
      mark.style.cssText = style;
      if (focus) mark.dataset.focus = '';
      found.replaceWith(mark);
      mark.appendChild(found);
    }
  });
}

/** A page as it leaves with points still open: blanks and the wrong entries highlighted yellow. */
export function yellow(html, finds = []) {
  const box = document.createElement('template');           // inert: nothing in it is loaded or run
  box.innerHTML = String(html || '');
  ['__________', ...finds].forEach((find) => markWords(box.content, find, { tag: 'span' }));
  return box.innerHTML;
}

/** The entries to highlight on one paper, from the proofreading's points. */
export const wrongOn = (points, key) => (points || [])
  .filter((p) => p.find && (p.level ?? 'fix') === 'fix' && (!p.doc || p.doc === key)).map((p) => p.find);
