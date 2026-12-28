// A draft MCA form on screen and on paper: Letter sheets with the form's frame, the DRAFT line and "Page n of m".
// The downloads are laid out by the server; this makes the preview and the print look the same.
// A document asks for it with `options.frame`.

// Calibri, which the forms are set in, or a face close to it (never the serif used for letters)
export const FORM_FONT = 'Calibri, Carlito, "Segoe UI", Arial, sans-serif';

const WIDTH = 816;                        // Letter, in CSS pixels
const HEIGHT = 1056;
const ROOM = HEIGHT - 2 * 28;             // what the text of one sheet may take

export const sheetCss = `
  .fsheet{position:relative;box-sizing:border-box;width:${WIDTH}px;min-height:${HEIGHT}px;padding:28px 46px;background:#fff;color:#000;
    font-family:${FORM_FONT};font-size:10pt;line-height:1.2;text-align:left}
  .fsheet p{margin:0;line-height:1.2}
  .fsheet table{border-collapse:collapse}.fsheet td{vertical-align:top;box-sizing:border-box}
  .fsheet hr{border:0;border-top:1px solid #000;margin:0 0 10pt}
  .fbody{position:relative}
  .fframe{position:absolute;left:24px;right:24px;top:24px;bottom:24px;border:1px solid #000;pointer-events:none}
  .fstamp{position:absolute;top:8px;right:24px;color:#c00000;font-weight:700;font-size:7pt}
  .ffoot{position:absolute;bottom:6px;right:69px;font-size:9pt}
`;

const keepsNext = (el) => /(page-)?break-after:\s*avoid/.test(el.getAttribute('style') || '');
const bottomOf = (el) => el.offsetTop + el.offsetHeight;

// the rows of a ruled table that do not fit start the next sheet, under the same column widths and headings
function splitRows(table, next) {
  const body = table.tBodies[0];
  if (!body || body.rows.length < 2) return false;
  const rows = [...body.rows];
  const at = rows.findIndex((r) => table.offsetTop + body.offsetTop + bottomOf(r) > ROOM);
  if (at < 1) return false;
  // a cell that spans rows cannot be cut through
  if (rows.slice(0, at).some((r, i) => [...r.cells].some((c) => i + c.rowSpan > at))) return false;
  const rest = table.cloneNode(false);
  [...table.children].forEach((part) => { if (part.tagName === 'COLGROUP' || part.tagName === 'THEAD') rest.appendChild(part.cloneNode(true)); });
  const moved = table.ownerDocument.createElement('tbody');
  rows.slice(at).forEach((r) => moved.appendChild(r));
  rest.appendChild(moved);
  next.appendChild(rest);
  return true;
}

// moves what runs past the foot of `body` to `next`; false when nothing can be moved
function pushOver(body, next) {
  const items = [...body.children];
  let i = items.findIndex((el) => bottomOf(el) > ROOM);
  if (i < 0) return false;
  if (items[i].tagName === 'TABLE' && splitRows(items[i], next)) {
    items.slice(i + 1).forEach((el) => next.appendChild(el));
    return true;
  }
  while (i > 0 && keepsNext(items[i - 1])) i -= 1;           // a heading goes with what it introduces
  if (i === 0) i = 1;                                        // one thing taller than a sheet stays, the sheet grows
  if (i >= items.length) return false;
  items.slice(i).forEach((el) => next.appendChild(el));
  return true;
}

// lays `html` out into sheets inside `container`, which must be on a page (heights are measured)
export function buildSheets(container, html, options) {
  const doc = container.ownerDocument;
  const sheets = [];
  const add = () => {
    const sheet = doc.createElement('div');
    sheet.className = 'fsheet';
    sheet.innerHTML = '<div class="fframe"></div><div class="fbody"></div>';
    container.appendChild(sheet);
    sheets.push(sheet);
    return sheet.querySelector('.fbody');
  };
  container.innerHTML = '';
  String(html || '').split(/<hr data-pb[^>]*>/).forEach((part) => {
    let body = add();
    body.innerHTML = part;
    while (body.offsetHeight > ROOM && sheets.length < 200) {
      const next = add();
      if (!pushOver(body, next)) { sheets.pop().remove(); break; }
      body = next;
    }
  });
  sheets.forEach((sheet, i) => {
    if (options.stamp) {
      const stamp = doc.createElement('div');
      stamp.className = 'fstamp';
      stamp.textContent = options.stamp;
      sheet.appendChild(stamp);
    }
    const foot = doc.createElement('div');
    foot.className = 'ffoot';
    foot.textContent = `Page ${i + 1} of ${sheets.length}`;
    sheet.appendChild(foot);
  });
}
