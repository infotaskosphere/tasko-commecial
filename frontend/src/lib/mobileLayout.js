/**
 * Layout for the OneNexa phone app only (a phone browser, the website and the computer software are untouched).
 *
 * The same pages serve every screen, so rather than change each one, this marks the parts that do not fit a phone
 * (stat cards, rows of tabs, tables, the blue page banner) and mobile-app.css lays them out compactly.
 */
const NAVY = "rgb(13, 59, 102)";
const VALUE = /^[₹+\-]?\s*[\d.,]+\s*(%|h|hrs|m|d|L|K|Cr)?$|^(—|N\/A)$/;

const elements = (node) => Array.from(node.children).filter((c) => !/^(SCRIPT|STYLE)$/.test(c.tagName) && c.offsetParent !== null);

// A stat card: a short block with one big number on it.
function isStat(card) {
  if (/^(BUTTON|INPUT|SELECT|TABLE|LABEL)$/.test(card.tagName) && !card.querySelector("p, div")) return false;
  const text = card.innerText || "";
  if (!text || text.length > 110 || card.querySelector("input, select, table, textarea")) return false;
  return Array.from(card.querySelectorAll("p, div, span, h2, h3")).some(
    (n) => {
      if (n.children.length > 1 || !VALUE.test(n.textContent.trim().split("/")[0].trim())) return false;
      const look = getComputedStyle(n);
      return parseFloat(look.fontSize) >= 14 && Number(look.fontWeight) >= 700;
    },
  );
}

// A row of tabs or filter buttons whose words are being squeezed or run into each other.
function isSqueezedRow(box, kids, style) {
  // Anything short that is already swiped sideways (steps of a form, quick voucher buttons) goes onto more lines.
  if (style.display.includes("flex") && style.flexDirection.startsWith("row") && /auto|scroll/.test(style.overflowX)
    && box.scrollWidth > box.clientWidth + 8 && box.offsetHeight < 80 && !box.closest("table, [role=dialog]") && !box.querySelector("table, input")) return true;
  const row = (style.display.includes("flex") && style.flexDirection.startsWith("row")) || style.display.includes("grid");
  if (!row || kids.length < 3 || box.closest("table, [role=dialog]")) return false;
  // A grid of cards or of whole page sections is not a row of tabs.
  if (box.offsetHeight > 260 || (style.display.includes("grid") && !kids.every((k) => k.matches("button, a, [role=tab]")))) return false;
  if (!kids.every((k) => k.matches("button, a, [role=tab], span, div") && !k.querySelector("input, table"))) return false;
  if (kids.filter((k) => k.matches("button, a, [role=tab]")).length < 2) return false;
  if (Math.max(...kids.map((k) => k.offsetHeight)) > 64) return false;
  if (box.scrollWidth > box.clientWidth + 2) return true;
  return kids.some((k) => k.scrollWidth > k.clientWidth + 1 || Array.from(k.querySelectorAll("span")).some(
    (s) => s.getBoundingClientRect().right > k.getBoundingClientRect().right + 1,
  ));
}

// Lists drawn as rows of columns (Tasks, To Do, Due Dates): the name column collapsed to one letter on a phone.
// Give it a width, keep headings and rows in the same columns, and swipe the whole list sideways together.
function fitColumnLists(root) {
  root.querySelectorAll('[style*="grid-template-columns"]').forEach((row) => {
    const columns = row.style.gridTemplateColumns;
    if (/minmax\(0(px)?, ?1fr\)/.test(columns) && columns.split(" ").length > 5) {
      row.style.gridTemplateColumns = columns.replace(/minmax\(0(px)?, ?1fr\)/, "150px");
      row.classList.add("onx-cols");
    }
    if (!row.classList.contains("onx-cols")) return;
    const list = row.parentElement?.closest('[class*="space-y-"], [class*="overflow-y-auto"]');
    if (!list) return;
    list.classList.add("onx-list");
    for (let box = row; box && box !== list; box = box.parentElement) box.classList.add("onx-grow");
  });
}

// Two panels side by side (a list and its details) leave one of them a sliver: put one under the other.
function fitSidePanels(root) {
  root.querySelectorAll("div").forEach((box) => {
    if (box.children.length !== 2 || box.offsetHeight < 300 || box.closest("table, .onx-list, .onx-hero")) return;
    const style = getComputedStyle(box);
    if (!style.display.includes("flex") || !style.flexDirection.startsWith("row")) return;
    const widths = elements(box).map((k) => (k.tagName === "DIV" ? k.offsetWidth : 0));
    if (widths.length === 2 && Math.min(...widths) > 0 && Math.min(...widths) < 160 && Math.max(...widths) >= 200) box.classList.add("onx-stack");
  });
}

// Tab buttons cut to one letter and dots: let them sit on as many lines as their words need.
function fitCutTabs(root) {
  root.querySelectorAll("button .truncate, button.truncate").forEach((label) => {
    if (label.scrollWidth <= label.clientWidth + 1) return;
    const button = label.closest("button");
    if (button.offsetHeight > 64 || button.getAttribute("role") === "combobox") return; // a card or a picker, not a tab
    let row = button.parentElement;
    while (row && row !== root && row.querySelectorAll("button").length < 3) row = row.parentElement;
    // A row of a column list (a task and its buttons) is not a row of tabs; its long title stays on one line.
    if (!row || row === root || row.closest("table, [role=dialog], .onx-cols, .onx-list") || row.querySelector("input, select, [role=combobox]")) return;
    if (Array.from(row.querySelectorAll("button")).some((other) => other.offsetHeight > 64)) return;
    row.classList.add("onx-row");
    for (let box = button.parentElement; box && box !== row; box = box.parentElement) box.classList.add("onx-through");
  });
}

// Several boxes to type in squeezed into one line: two to a line.
function fitFieldRows(root) {
  root.querySelectorAll("div").forEach((box) => {
    const fields = elements(box).filter((k) => k.matches("input, select"));
    if (fields.length >= 3 && fields.some((f) => f.offsetWidth < 80)) box.classList.add("onx-fields");
  });
}

export function fit(root) {
  fitColumnLists(root);
  fitSidePanels(root);
  fitCutTabs(root);
  fitFieldRows(root);
  root.querySelectorAll("div, section, nav, ul").forEach((box) => {
    if (box.closest("#top-module-switcher-bar, header, aside, .onx-list")) return;
    const style = getComputedStyle(box);
    if (!box.classList.contains("onx-hero") && style.backgroundImage.includes(NAVY) && box.offsetHeight > 70) box.classList.add("onx-hero");
    const kids = elements(box);
    if (kids.length >= 2 && /grid|flex/.test(style.display) && !box.classList.contains("onx-stats") && !box.closest(".onx-hero")) {
      const stats = kids.filter(isStat);
      if (stats.length >= 2 && stats.length === kids.length) {
        box.classList.add("onx-stats");
        stats.forEach((stat) => {
          // Spacing goes on the card that is drawn, not on a plain wrapper around it.
          let card = stat;
          while (card.children.length === 1 && card.firstElementChild.tagName === "DIV" && parseFloat(getComputedStyle(card).borderTopWidth) === 0) {
            card = card.firstElementChild;
          }
          card.classList.add("onx-stat");
        });
      }
    }
    if (!box.classList.contains("onx-stats") && !box.classList.contains("onx-row") && !box.closest(".onx-hero") && isSqueezedRow(box, kids, style)) {
      box.classList.add("onx-row");
    }
  });
  // A button too narrow for its own words: let it be as wide as they need, on a second line if necessary.
  root.querySelectorAll("button").forEach((button) => {
    const narrow = button.offsetWidth > 0 && button.offsetWidth < 130 && button.textContent.trim().length > 3;
    // Its words stacked letter by letter or syllable by syllable (not a button drawn as icon over label).
    const stacked = narrow && button.offsetWidth < 90 && button.offsetHeight > 48 && button.offsetHeight >= button.offsetWidth && !getComputedStyle(button).flexDirection.startsWith("column");
    if (narrow && (stacked || button.scrollWidth > button.clientWidth + 2) && !button.closest("table, .onx-row")) {
      button.classList.add("onx-wide");
      button.parentElement.classList.add("onx-wrap");
    }
  });
  // A heading or note squeezed to a sliver by the controls beside it: give it a line of its own.
  root.querySelectorAll("div").forEach((box) => {
    if (box.closest("table") || !box.offsetWidth) return;
    const style = getComputedStyle(box);
    if (!style.display.includes("flex") || !style.flexDirection.startsWith("row")) return;
    elements(box).forEach((kid) => {
      const squeezedText = kid.offsetWidth < 48 && (kid.textContent || "").trim().length > 15;
      const squeezedSearch = kid.offsetWidth < 170 && kid.querySelector('input[placeholder^="Search" i]');
      // Text left a sliver in a row that may wrap (department names beside Edit and Archive).
      if (kid.tagName === "DIV" && style.flexWrap === "wrap" && kid.offsetWidth < 100 && Number(getComputedStyle(kid).flexGrow) > 0
        && (kid.textContent || "").trim().length > 15 && !kid.querySelector("button, input, select")) kid.classList.add("onx-text");
      if (kid.tagName === "DIV" && (squeezedText || squeezedSearch)) {
        box.classList.add("onx-wrap");
        kid.classList.add("onx-room");
      }
    });
  });
  // A sentence with a bold part laid out side by side, so each piece stands in its own narrow column.
  root.querySelectorAll("div, p").forEach((box) => {
    if (!box.querySelector(":scope > b, :scope > strong")) return;
    const style = getComputedStyle(box);
    if (style.display.includes("flex") && style.flexDirection.startsWith("row")
      && Array.from(box.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim())) box.classList.add("onx-sentence");
  });
  // A heading squeezed by what sits beside it until its words split: give it a line of its own.
  root.querySelectorAll("h2, h3, h4").forEach((heading) => {
    if (!heading.offsetWidth || heading.offsetWidth >= 130 || heading.closest("table") || (heading.textContent || "").trim().length > 40) return;
    const line = parseFloat(getComputedStyle(heading).lineHeight) || 20;
    if (heading.offsetHeight < line * 1.6) return;
    let row = heading.parentElement;
    while (row && row !== root && !(getComputedStyle(row).display.includes("flex") && getComputedStyle(row).flexDirection.startsWith("row") && elements(row).length > 1)) row = row.parentElement;
    if (row && row !== root) { row.classList.add("onx-wrap"); heading.classList.add("onx-title"); }
  });
  // A single word broken over two lines.
  root.querySelectorAll("span, p").forEach((word) => {
    const text = (word.textContent || "").trim();
    if (!word.offsetHeight || word.children.length || text.length < 3 || text.length > 14 || /\s/.test(text) || word.closest("table")) return;
    const line = parseFloat(getComputedStyle(word).lineHeight) || parseFloat(getComputedStyle(word).fontSize) * 1.4;
    if (word.getClientRects().length && word.offsetHeight > line * 1.6) {
      word.classList.add("onx-word");
      word.parentElement.parentElement?.classList.add("onx-wrap");
    }
  });
  // Rows with more columns than the screen, cut off by their card (the To Do list): let the card be swiped.
  root.querySelectorAll("div").forEach((box) => {
    if (box.closest(".onx-hero, .onx-list") || box.scrollWidth <= box.clientWidth + 24 || box.clientWidth < 250) return;
    if (getComputedStyle(box).overflowX === "hidden" && (box.innerText || "").length > 20) box.classList.add("onx-table");
  });
  root.querySelectorAll("table").forEach((table) => table.parentElement?.classList.add("onx-table"));
}

export function installMobileLayout(win = window) {
  if (!win.Capacitor?.isNativePlatform?.()) return false;
  const doc = win.document;
  doc.documentElement.classList.add("onx-mobile");
  let waiting = false;
  const run = () => {
    if (waiting) return;
    waiting = true;
    win.setTimeout(() => {
      waiting = false;
      // The module tabs take as many rows as there are modules.
      const bar = doc.getElementById("top-module-switcher-bar");
      if (bar?.offsetHeight) doc.documentElement.style.setProperty("--onx-bar", `${bar.offsetHeight}px`);
      const main = doc.querySelector("main");
      if (main) fit(main);
    }, 120);
  };
  new win.MutationObserver(run).observe(doc.documentElement, { childList: true, subtree: true });
  win.addEventListener("resize", run);
  run();
  return true;
}
