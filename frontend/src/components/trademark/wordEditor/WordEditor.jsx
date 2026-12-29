// A Word-style page editor for the Trademark Document tab: ribbon, one page per document, find & replace, zoom, page setup.
// The pages are ordinary HTML (inline styles) edited with the browser's own engine; `getPages()` hands that HTML to the server,
// which writes it as Word / PDF. No highlight is ever added by the app: only colours the person picks appear.
import React, { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, Minus, Plus, RotateCcw, Settings2, X } from 'lucide-react';
import { toast } from 'sonner';
import WordRibbon from './WordRibbon';
import { COMMON_FONTS, SIZES, loadLocalFonts } from './fonts';
import { MARGINS, PAPERS } from './styles';
import { buildSheets, FORM_FONT, sheetCss } from './formSheets';
import * as C from './commands';
import { LIST_CSS, markerCss } from './lists';

const NAVY = '#0D3B66';
const DEFAULT_FONT = 'Cambria';

const PAGE_CSS = `
.tm-page{background:#fff;color:#000;outline:none;line-height:1.15;overflow-wrap:anywhere;box-sizing:border-box;caret-color:#000}
.tm-page p,.tm-page div,.tm-page h1,.tm-page h2,.tm-page h3,.tm-page h4,.tm-page h5,.tm-page h6{margin:0}
.tm-page h1{font-size:20pt;font-weight:700}.tm-page h2{font-size:16pt;font-weight:700}.tm-page h3{font-size:14pt;font-weight:700}
.tm-page h4{font-size:12pt;font-weight:700}.tm-page h5{font-size:11pt;font-weight:700}.tm-page h6{font-size:10pt;font-weight:700}
.tm-page ul,.tm-page ol{margin:0 0 10pt;padding-left:36pt}
${markerCss('.tm-page')}${LIST_CSS}
.tm-page blockquote{margin:0 0 0 30pt;padding:0;border:0}
.tm-page table{border-collapse:collapse}.tm-page td,.tm-page th{vertical-align:top;min-width:12px}
/* on screen only: the edges of a table that prints without borders, as Word shows them */
.tm-page td:not([style*="solid"]),.tm-page th:not([style*="solid"]){outline:1px dashed #cbd5e1;outline-offset:-1px}
.tm-page hr{border:0;border-top:1px dashed #808080;margin:0 0 10pt}
/* a draft MCA form draws its own lines: no dashed guides, and set as close as the form is */
.tm-page.tm-form td:not([style*="solid"]),.tm-page.tm-form th:not([style*="solid"]){outline:none}
.tm-page.tm-form p{line-height:1.2}.tm-page.tm-form td{box-sizing:border-box}
#root main .tm-page.tm-form table,.tm-page.tm-form table{border:0;background:transparent;overflow:visible}
#root main .tm-page.tm-form tbody td{border-bottom:0 solid #000}
.tm-page hr[data-pb]{border-top:2px dashed #94a3b8;margin:14px 0;position:relative;overflow:visible}
.tm-page hr[data-pb]::after{content:'Page break';position:absolute;left:50%;top:-9px;transform:translateX(-50%);background:#fff;color:#64748b;font:11px Arial,sans-serif;padding:0 8px}
.tm-page ::selection{background:#b3d4fc}
.tm-marks p::after,.tm-marks li::after,.tm-marks h1::after,.tm-marks h2::after,.tm-marks h3::after,.tm-marks blockquote::after{content:'¶';color:#94a3b8;font-family:Arial,sans-serif;font-weight:400;font-style:normal}
@media (max-width:1599px){.tmw-ribbon .tmw-label{display:none}}
@media (max-width:1100px){.tmw-ribbon .tmw-group{padding-left:4px;padding-right:4px}}
.tmw-ribbon{scrollbar-width:thin}
/* where the window is narrow the groups go to a second line, so the Styles are never squeezed out */
.tmw-ribbon{flex-wrap:wrap;row-gap:6px;overflow-x:visible}.tmw-ribbon .tmw-styles{flex:1 1 180px!important}
@media (max-width:1999px){.tmw-ribbon .tmw-group:first-child .tmw-label{display:none}}
`;

const makeStyle = (options, zoomPx) => {
  const paper = PAPERS[options.paper] || PAPERS.A4;
  const m = MARGINS[options.margins] || MARGINS.normal;
  const w = options.landscape ? paper.h : paper.w;
  const h = options.landscape ? paper.w : paper.h;
  if (options.frame) {                  // the form's frame at the sides, and where each sheet would end
    const side = 'linear-gradient(#000,#000)';
    return {
      width: w, minHeight: h, padding: `${m.y}px ${m.x}px`, fontSize: `${options.base_size}pt`, fontFamily: FORM_FONT, lineHeight: 1.2,
      backgroundImage: `${side}, ${side}, linear-gradient(to bottom, transparent ${h - 2}px, #cbd5e1 ${h - 2}px, #cbd5e1 ${h}px)`,
      backgroundSize: `1px 100%, 1px 100%, 100% ${h}px`, backgroundPosition: '24px 0, calc(100% - 24px) 0, 0 0',
      backgroundRepeat: 'no-repeat, no-repeat, repeat', boxShadow: '0 1px 6px rgba(15,23,42,.35)', _w: w, _zoom: zoomPx,
    };
  }
  return {
    width: w, minHeight: h, padding: `${m.y}px ${m.x}px`, fontSize: `${options.base_size}pt`,
    fontFamily: `"${options.base_font}", Caladea, Carlito, Georgia, serif`,
    // a faint line where each sheet of paper would end
    backgroundImage: `linear-gradient(to bottom, transparent ${h - 2}px, #cbd5e1 ${h - 2}px, #cbd5e1 ${h}px)`, backgroundSize: `100% ${h}px`,
    boxShadow: '0 1px 6px rgba(15,23,42,.35)', _w: w, _zoom: zoomPx,
  };
};

// the app squares every button's corners; Word's plus is round
const round = (el) => el?.style.setProperty('border-radius', '50%', 'important');

// what the yellow bar says over a page changed by hand, and the way back
const FORM_NOTE = { text: 'You edited this page by hand, so changes in the form no longer update it.', action: 'Re-fill from the form' };

const stripEditorBits = (el) => {
  const c = el.cloneNode(true);
  c.querySelectorAll('[contenteditable]').forEach((n) => n.removeAttribute('contenteditable'));
  return c.innerHTML.replace(/\u200b/g, '');
};

const WordEditor = forwardRef(function WordEditor({ docs, initialEdited, onEditedChange, options, onOptions, actions, initialActive, onActive, note = FORM_NOTE }, ref) {
  const [active, setActive] = useState(initialActive || docs[0]?.key);
  const [fmt, setFmt] = useState(null);
  const [marks, setMarks] = useState(false);
  const [painter, setPainter] = useState(false);
  const [colors, setColors] = useState({ fore: '#000000', back: '#FFFF00', shade: '#D9D9D9' });
  const [zoom, setZoom] = useState('fit');
  const [boxW, setBoxW] = useState(900);
  const [spell, setSpell] = useState(false);
  const [stats, setStats] = useState({ words: 0, chars: 0 });
  const [edited, setEdited] = useState(() => new Set(Object.keys(initialEdited || {})));
  const [find, setFind] = useState({ open: false, replace: false, q: '', r: '', matchCase: false, n: null });
  const [extraFonts, setExtraFonts] = useState([]);
  const [recent, setRecent] = useState([]);
  const [loadingFonts, setLoadingFonts] = useState(false);

  const [inCell, setInCell] = useState(null);         // the table cell the caret is in
  const [edge, setEdge] = useState(null);             // where the pointer offers a new row or column
  const pointer = useRef(null);
  const roots = useRef({});
  const saved = useRef(null);
  const pending = useRef(null);
  const painterFmt = useRef(null);
  const snapshot = useRef({ ...(initialEdited || {}) });
  const boxRef = useRef(null);
  const timer = useRef(null);

  const root = () => roots.current[active];

  // the ribbon stops showing the last page's lettering when another page is opened
  useEffect(() => { setFmt(null); onActive?.(active); }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  // keep the open tab valid when documents come and go
  useEffect(() => { if (!docs.some((d) => d.key === active)) setActive(docs[0]?.key); }, [docs, active]);

  // width of the area, for "fit to width"
  useEffect(() => {
    if (!boxRef.current || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(([e]) => setBoxW(e.contentRect.width));
    ro.observe(boxRef.current);
    return () => ro.disconnect();
  }, []);

  // fill / refresh the pages from the form (a page edited by hand is left alone)
  useLayoutEffect(() => {
    docs.forEach((d) => {
      const el = roots.current[d.key];
      if (!el) return;
      if (!el.dataset.ready) {
        el.dataset.ready = '1';
        el.innerHTML = initialEdited?.[d.key] ?? d.html;
        el.dataset.src = d.html;
      } else if (!edited.has(d.key) && el.dataset.src !== d.html) {
        el.innerHTML = d.html;
        el.dataset.src = d.html;
      }
    });
  }, [docs]); // eslint-disable-line react-hooks/exhaustive-deps

  // what the ribbon shows follows the caret; remember where it was for buttons that take focus (font box, colours)
  useEffect(() => {
    let raf = 0;
    const onSel = () => {
      const r = root();
      if (!r) return;
      const range = C.getRange(r);
      if (!range) return;
      saved.current = range.cloneRange();
      setInCell(C.cellOf(r, range.startContainer));
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setFmt(C.readFormat(r)));
    };
    document.addEventListener('selectionchange', onSel);
    return () => { document.removeEventListener('selectionchange', onSel); cancelAnimationFrame(raf); };
  }); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { try { document.execCommand('defaultParagraphSeparator', false, 'p'); } catch { /* older engines */ } }, []);
  useEffect(() => () => { clearTimeout(timer.current); onEditedChange?.(snapshot.current); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const refreshStats = useCallback(() => {
    const r = root();
    if (!r) return;
    const t = r.innerText || '';
    setStats({ words: (t.match(/\S+/g) || []).length, chars: t.replace(/\s/g, '').length });
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const id = setTimeout(refreshStats, 60); return () => clearTimeout(id); }, [active, docs, refreshStats]);

  const withRoot = (fn) => {
    const r = root();
    if (!r) return;
    // A ribbon box (font name, size) takes the caret away from the page. Coming back, the browser puts the caret at the
    // very start, so the selection the person made is put back from the copy kept while they were still in the page.
    const wasInPage = document.activeElement === r;
    r.focus({ preventScroll: true });
    if (!wasInPage && saved.current && r.contains(saved.current.commonAncestorContainer)) C.putRange(saved.current);
    fn(r);
    setFmt(C.readFormat(r));
  };

  // as in Word: near a table, a round plus stands beside the closest row line and above the closest column line
  const locate = (x, y) => {
    pointer.current = { x, y };
    const box = boxRef.current;
    const page = root();
    if (!box || !page) return;
    const near = [...page.querySelectorAll('table')].map((table) => ({ table, r: table.getBoundingClientRect() }))
      .filter(({ r }) => x >= r.left - 30 && x <= r.right + 10 && y >= r.top - 30 && y <= r.bottom + 14)
      .sort((p, q) => p.r.width * p.r.height - q.r.width * q.r.height)[0];          // a table inside a table comes first
    const rows = near ? [...near.table.rows].filter((row) => row.cells.length) : [];
    if (!rows.length) { setEdge(null); return; }
    const area = box.getBoundingClientRect();
    const left = near.r.left - area.left + box.scrollLeft;
    const top = near.r.top - area.top + box.scrollTop;
    const fullest = rows.reduce((p, q) => (q.cells.length > p.cells.length ? q : p));
    const cells = [...fullest.cells];
    const ys = [...rows.map((row) => row.getBoundingClientRect().top), rows[rows.length - 1].getBoundingClientRect().bottom];
    const xs = [...cells.map((c) => c.getBoundingClientRect().left), cells[cells.length - 1].getBoundingClientRect().right];
    const closest = (list, value) => list.reduce((best, v, i) => (Math.abs(v - value) < Math.abs(list[best] - value) ? i : best), 0);
    const i = closest(ys, y);
    const j = closest(xs, x);
    // the caret goes to the new column's cell in the row the pointer is beside
    const under = rows.find((row) => y < row.getBoundingClientRect().bottom) || rows[rows.length - 1];
    const beside = under.cells.length === cells.length ? [...under.cells] : cells;
    setEdge({
      left, top, width: near.r.width, height: near.r.height,
      rowY: ys[i] - area.top + box.scrollTop, row: i === 0 ? rows[0].cells[0] : rows[i - 1].cells[0], below: i > 0,
      colX: xs[j] - area.left + box.scrollLeft, column: j === 0 ? beside[0] : beside[j - 1], right: j > 0,
    });
  };
  const onPointer = (e) => { if (!e.target.closest?.('[data-tabletool]')) locate(e.clientX, e.clientY); };
  useEffect(() => { setInCell(null); setEdge(null); }, [active, zoom, options.paper, options.margins, options.landscape, options.base_font, options.base_size]);

  // make a change to a table and keep the caret in it
  const tableAct = (cell, change) => {
    const r = root();
    if (!r || !cell?.isConnected) { setInCell(null); setEdge(null); return; }
    const next = change(cell);
    r.focus({ preventScroll: true });
    if (next) {
      const range = document.createRange();
      range.selectNodeContents(next);
      range.collapse(true);
      C.putRange(range);
      saved.current = range.cloneRange();
    }
    setInCell(next);
    keep(active, r);
    if (pointer.current) locate(pointer.current.x, pointer.current.y);
  };

  const keep = (key, el) => {
    snapshot.current[key] = el.innerHTML;
    setEdited((s) => (s.has(key) ? s : new Set(s).add(key)));
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { onEditedChange?.(snapshot.current); refreshStats(); }, 350);
  };

  const onInput = (key) => (e) => {
    const el = e.currentTarget;
    if (pending.current) { if (C.fixSizes(el, pending.current)) pending.current = null; }
    keep(key, el);
    setEdge(null);
  };

  const onKeyDown = (e) => {
    const k = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && (k === 'f' || k === 'h')) { e.preventDefault(); setFind((f) => ({ ...f, open: true, replace: k === 'h' })); return; }
    if (e.key === 'Tab') {
      e.preventDefault();
      const inList = document.queryCommandState('insertUnorderedList') || document.queryCommandState('insertOrderedList');
      if (inList) C.exec(e.shiftKey ? 'outdent' : 'indent'); else C.exec('insertText', '\u00a0\u00a0\u00a0\u00a0');
    }
  };

  const onPaste = (e) => {
    e.preventDefault();
    const text = e.clipboardData?.getData('text/plain') || '';
    if (text) C.exec('insertText', text);
  };

  const onMouseUp = () => {
    if (!painterFmt.current) return;
    const r = root();
    const range = r && C.getRange(r);
    if (range && !range.collapsed) {
      C.pasteFormat(r, painterFmt.current, pending);
      painterFmt.current = null;
      setPainter(false);
    }
  };

  const act = {
    colors,
    cmd: (c) => withRoot(() => { C.exec('styleWithCSS', false); C.exec(c); }),
    paste: async () => {
      try { const t = await navigator.clipboard.readText(); withRoot(() => C.exec('insertText', t)); }
      catch { toast.info('Your browser did not allow pasting from the button. Press Ctrl+V instead.'); }
    },
    painter: () => withRoot((r) => {
      if (painterFmt.current) { painterFmt.current = null; setPainter(false); return; }
      painterFmt.current = C.copyFormat(r);
      setPainter(!!painterFmt.current);
      if (painterFmt.current) toast.info('Now select the text to give the same look.');
    }),
    font: (name) => withRoot(() => { C.setFontFamily(name); setRecent((l) => [name, ...l.filter((x) => x !== name)].slice(0, 6)); }),
    size: (pt) => withRoot((r) => C.setFontSize(r, pt, pending)),
    grow: (dir) => withRoot((r) => {
      const cur = C.currentSizePt() || 11;
      const next = dir > 0 ? SIZES.find((s) => s > cur + 0.01) : [...SIZES].reverse().find((s) => s < cur - 0.01);
      C.setFontSize(r, next || Math.max(1, cur + dir * 2), pending);
    }),
    changeCase: (mode) => withRoot((r) => { if (!C.changeCase(r, mode)) toast.info('Select some text first.'); }),
    clear: () => withRoot((r) => C.clearFormatting(r)),
    color: (kind, c) => { setColors((o) => ({ ...o, [kind]: c || o[kind] })); withRoot(() => C.setColor(kind, c)); },
    align: (k) => withRoot(() => C.setAlign(k)),
    line: (n) => withRoot((r) => C.setLineSpacing(r, n)),
    shade: (c) => { if (c) setColors((o) => ({ ...o, shade: c })); withRoot((r) => C.setShading(r, c)); },
    border: () => withRoot((r) => C.toggleBorders(r)),
    marks: () => setMarks((m) => !m),
    blockStyle: (s) => withRoot((r) => C.applyBlockStyle(r, s)),
    listFormat: (kind, id) => withRoot((r) => C.setListFormat(r, kind, id)),
    charStyle: (s) => withRoot((r) => { if (!C.applyCharStyle(r, s)) toast.info('Select some words first.'); }),
    table: (rows, cols) => withRoot(() => C.insertTable(rows, cols)),
    pageBreak: () => withRoot(() => C.insertPageBreak()),
    find: (replace) => setFind((f) => ({ ...f, open: true, replace })),
  };

  // ── find & replace ─────────────────────────────────────────────────────────
  const matches = () => { const r = root(); return r ? C.findAll(r, find.q, find.matchCase) : []; };
  const goTo = (dir) => {
    const list = matches();
    if (!list.length) { setFind((f) => ({ ...f, n: 0 })); return; }
    const r = root();
    const at = saved.current && r.contains(saved.current.commonAncestorContainer) ? saved.current : null;
    let idx = dir > 0 ? list.findIndex((m) => !at || m.compareBoundaryPoints(Range.START_TO_START, at) > 0 || (m.collapsed && false)) : -1;
    if (dir > 0 && idx === -1) idx = 0;
    if (dir < 0) { for (let i = list.length - 1; i >= 0; i -= 1) if (!at || list[i].compareBoundaryPoints(Range.START_TO_START, at) < 0) { idx = i; break; } if (idx === -1) idx = list.length - 1; }
    r.focus({ preventScroll: true });
    C.putRange(list[idx]);
    list[idx].startContainer.parentElement?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    saved.current = list[idx].cloneRange();
    setFind((f) => ({ ...f, n: list.length }));
  };
  const replaceOne = () => {
    const list = matches();
    const r = root();
    if (!list.length || !r) { setFind((f) => ({ ...f, n: 0 })); return; }
    const at = saved.current;
    const cur = list.find((m) => at && m.compareBoundaryPoints(Range.START_TO_START, at) === 0) || list[0];
    r.focus({ preventScroll: true });
    C.replaceRange(cur, find.r);
    saved.current = C.getRange(r)?.cloneRange() || null;
    goTo(1);
  };
  const replaceAll = () => {
    const list = matches();
    const r = root();
    if (!list.length || !r) { setFind((f) => ({ ...f, n: 0 })); return; }
    r.focus({ preventScroll: true });
    [...list].reverse().forEach((m) => C.replaceRange(m, find.r));
    toast.success(`Replaced ${list.length} ${list.length === 1 ? 'place' : 'places'}.`);
    setFind((f) => ({ ...f, n: 0 }));
  };

  const loadAllFonts = async () => {
    setLoadingFonts(true);
    try {
      const list = await loadLocalFonts();
      if (list) setExtraFonts(list.filter((f) => !COMMON_FONTS.includes(f)));
      else toast.info('This browser cannot list the fonts on your computer. You can still type any font name in the font box.');
    } catch { toast.info('Permission to read the fonts on this computer was not given.'); }
    setLoadingFonts(false);
  };

  // ── outside API ────────────────────────────────────────────────────────────
  useImperativeHandle(ref, () => ({
    getPages: () => docs.map((d) => ({ key: d.key, html: roots.current[d.key] ? stripEditorBits(roots.current[d.key]) : d.html })),
    print: (title) => printPages(docs.map((d) => {
      const html = roots.current[d.key] ? stripEditorBits(roots.current[d.key]) : d.html;
      return d.options ? { html, options: d.options } : html;
    }), options, title),
    isEdited: (key) => edited.has(key),
  }), [docs, edited, options]);

  const resetPage = (key) => {
    const d = docs.find((x) => x.key === key);
    const el = roots.current[key];
    if (!d || !el) return;
    el.innerHTML = d.html;
    el.dataset.src = d.html;
    delete snapshot.current[key];
    setInCell(null);
    setEdge(null);
    setEdited((s) => { const n = new Set(s); n.delete(key); return n; });
    onEditedChange?.(snapshot.current);
    refreshStats();
  };

  // a document that brings its own page set-up (a draft MCA form) keeps it; the others follow Page setup
  const own = docs.find((d) => d.key === active)?.options;
  const shown = own || options;
  const paper = PAPERS[shown.paper] || PAPERS.A4;
  const pageW = shown.landscape ? paper.h : paper.w;
  const z = zoom === 'fit' ? Math.max(0.4, Math.min(1, (boxW - 24) / pageW)) : zoom;
  const style = useMemo(() => makeStyle(shown, z), [shown, z]);
  const { _w, _zoom, ...pageStyle } = style; // eslint-disable-line no-unused-vars
  const fontsProp = { extra: extraFonts, recent, loading: loadingFonts, canLoadAll: typeof window !== 'undefined' && typeof window.queryLocalFonts === 'function', loadAll: loadAllFonts };
  const set = (patch) => onOptions({ ...options, ...patch });

  return (
    <div className="flex flex-col min-w-0">
      <style>{PAGE_CSS}</style>
      <WordRibbon fmt={fmt || { family: shown.base_font, size: shown.base_size }} act={act} painter={painter} marks={marks} fonts={fontsProp} />

      {find.open && (
        <div role="search" className="flex flex-wrap items-center gap-2 px-2 py-1.5 border border-t-0 border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 text-[12px]">
          <input aria-label="Find" autoFocus value={find.q} onChange={(e) => setFind({ ...find, q: e.target.value, n: null })} onKeyDown={(e) => { if (e.key === 'Enter') goTo(e.shiftKey ? -1 : 1); if (e.key === 'Escape') setFind({ ...find, open: false }); }}
            placeholder="Find" className="h-7 w-44 px-2 border border-slate-300 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100" />
          <button type="button" onClick={() => goTo(-1)} className="h-7 px-2 border border-slate-300 text-slate-700 dark:text-slate-200">Previous</button>
          <button type="button" onClick={() => goTo(1)} className="h-7 px-2 border border-slate-300 text-slate-700 dark:text-slate-200">Next</button>
          {find.replace && (<>
            <input aria-label="Replace with" value={find.r} onChange={(e) => setFind({ ...find, r: e.target.value })} placeholder="Replace with" className="h-7 w-44 px-2 border border-slate-300 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100" />
            <button type="button" onClick={replaceOne} className="h-7 px-2 border border-slate-300 text-slate-700 dark:text-slate-200">Replace</button>
            <button type="button" onClick={replaceAll} className="h-7 px-2 border border-slate-300 text-slate-700 dark:text-slate-200">Replace all</button>
          </>)}
          <label className="flex items-center gap-1 text-slate-600 dark:text-slate-300"><input type="checkbox" checked={find.matchCase} onChange={(e) => setFind({ ...find, matchCase: e.target.checked, n: null })} />Match case</label>
          {find.n !== null && <span className="text-slate-500">{find.n ? `${find.n} found` : 'Not found'}</span>}
          <button type="button" aria-label="Close find" onClick={() => setFind({ ...find, open: false })} className="ml-auto text-slate-500 hover:text-slate-800"><X className="w-4 h-4" /></button>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 mt-2 mb-1">
        <div role="tablist" aria-label="Documents" className="onx-tabs onx-tabs-compact">
          {docs.map((d) => (
            <button key={d.key} type="button" role="tab" aria-selected={d.key === active} onClick={() => setActive(d.key)}>
              {d.title}{edited.has(d.key) ? ' ✎' : ''}
            </button>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-2">
          {own ? <span className="text-[11.5px] text-slate-500 dark:text-slate-400">MCA form layout (Letter)</span> : <PageSetup options={options} set={set} />}
          <select aria-label="Zoom" value={String(zoom)} onChange={(e) => setZoom(e.target.value === 'fit' ? 'fit' : Number(e.target.value))}
            className="h-8 px-2 text-[12px] border border-slate-300 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">
            <option value="fit">Fit width</option>
            {[0.5, 0.75, 1, 1.25, 1.5].map((v) => <option key={v} value={v}>{Math.round(v * 100)}%</option>)}
          </select>
          {actions}
        </div>
      </div>

      <div ref={boxRef} className="bg-slate-300 dark:bg-slate-950 border border-slate-300 dark:border-slate-600 overflow-auto p-3 relative" style={{ maxHeight: 'calc(100vh - 250px)', minHeight: 360 }} onMouseMove={onPointer} onMouseLeave={() => setEdge(null)}>
        {inCell && (
          <div className="sticky top-0 z-20 h-0">
            <div role="toolbar" data-tabletool aria-label="Remove a row or column" className="absolute right-0 flex items-center gap-1 p-1 whitespace-nowrap bg-white dark:bg-slate-900 border border-slate-400 dark:border-slate-600 shadow-md"
              style={{ top: edited.has(active) ? 36 : 0 }} onMouseDown={(e) => e.preventDefault()}>
              {[['Remove row', 'Remove this row', C.deleteRow], ['Remove column', 'Remove this column', C.deleteColumn]].map(([text, name, change]) => (
                <button key={name} type="button" title={name} aria-label={name} onClick={() => tableAct(inCell, change)}
                  className="inline-flex items-center gap-1 h-6 px-1.5 text-[11.5px] font-semibold border border-slate-300 dark:border-slate-600 text-red-700 dark:text-red-400 hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Minus className="w-3 h-3" />{text}
                </button>
              ))}
            </div>
          </div>
        )}
        {edge && [
          ['row', 'Add a row here', edge.left - 22, edge.rowY - 9, () => tableAct(edge.row, (c) => C.insertRow(c, edge.below)),
            { left: '100%', top: 7, height: 2, width: edge.width + 4 }],
          ['column', 'Add a column here', edge.colX - 9, edge.top - 22, () => tableAct(edge.column, (c) => C.insertColumn(c, edge.right)),
            { top: '100%', left: 7, width: 2, height: edge.height + 4 }],
        ].map(([kind, name, left, top, add, line]) => (
          <button key={kind} type="button" data-tabletool title={name} aria-label={name} onMouseDown={(e) => e.preventDefault()} onClick={add} ref={round}
            className="group absolute z-20 flex items-center justify-center w-[18px] h-[18px] !p-0 !min-h-0 bg-white border border-blue-600 text-blue-600 hover:bg-blue-600 hover:text-white"
            style={{ left, top }}>
            <Plus className="w-3 h-3" />
            <span aria-hidden="true" className="hidden group-hover:block absolute bg-blue-600 pointer-events-none" style={{ ...line, maxWidth: 'none' }} />
          </button>
        ))}
        {docs.map((d) => (
          <div key={d.key} hidden={d.key !== active} style={{ zoom: z, width: 'max-content', margin: '0 auto' }}>
            {edited.has(d.key) && (
              <div className="flex items-center gap-2 mb-2 px-3 py-1.5 text-[12px] bg-amber-50 border border-amber-300 text-amber-900" style={{ width: pageStyle.width }}>
                <span>{note.text}</span>
                <button type="button" onClick={() => resetPage(d.key)} className="ml-auto inline-flex items-center gap-1 font-semibold underline"><RotateCcw className="w-3 h-3" />{note.action}</button>
              </div>
            )}
            <div ref={(el) => { if (el) roots.current[d.key] = el; else delete roots.current[d.key]; }} className={`tm-page ${d.options?.frame ? 'tm-form' : ''} ${marks ? 'tm-marks' : ''}`}
              contentEditable suppressContentEditableWarning spellCheck={spell} role="textbox" aria-multiline="true" aria-label={d.title} data-testid={`tm-page-${d.key}`}
              style={pageStyle} onInput={onInput(d.key)} onKeyDown={onKeyDown} onPaste={onPaste} onMouseUp={onMouseUp} />
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-4 px-2 py-1 text-[11.5px] text-slate-600 dark:text-slate-300 border border-t-0 border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/60">
        <span>{docs.findIndex((d) => d.key === active) + 1} of {docs.length} documents</span>
        <span>{stats.words} words · {stats.chars} characters</span>
        <label className="flex items-center gap-1"><input type="checkbox" checked={spell} onChange={(e) => setSpell(e.target.checked)} />Check spelling</label>
        <span className="ml-auto" style={{ color: NAVY }} />
      </div>
    </div>
  );
});

function PageSetup({ options, set }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, []);
  const field = 'h-8 px-2 text-[12px] border border-slate-300 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 w-full';
  return (
    <span ref={ref} className="relative">
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="inline-flex items-center gap-1.5 h-8 px-2.5 text-[12px] font-semibold border border-slate-300 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">
        <Settings2 className="w-3.5 h-3.5" />Page setup<ChevronDown className="w-3 h-3" />
      </button>
      {open && (
        <div className="absolute z-[60] right-0 top-full mt-1 w-[280px] p-3 space-y-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg text-[12px] text-slate-700 dark:text-slate-200">
          <label className="block">Paper size<select className={field} value={options.paper} onChange={(e) => set({ paper: e.target.value })}>{Object.entries(PAPERS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select></label>
          <label className="block">Orientation<select className={field} value={options.landscape ? 'l' : 'p'} onChange={(e) => set({ landscape: e.target.value === 'l' })}><option value="p">Portrait</option><option value="l">Landscape</option></select></label>
          <label className="block">Margins<select className={field} value={options.margins} onChange={(e) => set({ margins: e.target.value })}>{Object.entries(MARGINS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select></label>
          <div className="grid grid-cols-[1fr_72px] gap-2">
            <label className="block">Default font<input className={field} list="tm-fonts" value={options.base_font} onChange={(e) => set({ base_font: e.target.value || DEFAULT_FONT })} /></label>
            <label className="block">Size<select className={field} value={options.base_size} onChange={(e) => set({ base_size: Number(e.target.value) })}>{SIZES.filter((s) => s >= 8 && s <= 24).map((s) => <option key={s} value={s}>{s}</option>)}</select></label>
          </div>
          <datalist id="tm-fonts">{COMMON_FONTS.map((f) => <option key={f} value={f} />)}</datalist>
          <label className="flex items-center gap-2"><input type="checkbox" checked={!!options.page_numbers} onChange={(e) => set({ page_numbers: e.target.checked })} />Page numbers at the bottom of each page</label>
        </div>
      )}
    </span>
  );
}

/**
 * Print the pages as they are. They are written into a blank window and printed from there, as every other printout in
 * OneNexa is: the browser's print box (choose "Save as PDF" there to keep every font), and in the desktop software
 * the "Save as PDF / Print" box named after the window's title.
 */
/* A letterhead that opens a document prints at the top of each of its pages: a table heading is what browsers repeat.
   Only up to the closing line of the letterhead; anything typed below it stays where it is. */
function withRunningHead(html) {
  const box = document.createElement('template');
  box.innerHTML = html;
  const first = box.content.firstElementChild;
  if (!first?.hasAttribute('data-running-head')) return html;
  const parts = [...first.childNodes];
  const end = parts.findIndex((n) => n.nodeName === 'HR');
  const head = document.createElement('div');
  head.append(...parts.slice(0, end < 0 ? parts.length : end + 1));
  return `<table class="run"><thead><tr><td>${head.innerHTML}</td></tr></thead><tbody><tr><td>${box.innerHTML}</td></tr></tbody></table>`;
}

/* Signatures are not left alone on a new page: the last two rows of a table just above them go with them. */
function withSignedRows(html) {
  const box = document.createElement('template');
  box.innerHTML = html;
  box.content.querySelectorAll('div[style*="page-break-inside"]').forEach((block) => {
    const table = block.previousElementSibling;
    if (table?.tagName !== 'TABLE' || table.rows.length < 5) return;
    const widths = [...table.rows[0].cells].map((c) => c.style.width);
    const tail = table.cloneNode(false);
    const moved = [table.rows[table.rows.length - 2], table.rows[table.rows.length - 1]];
    [...moved[0].cells].forEach((c, i) => { if (widths[i]) c.style.width = widths[i]; });
    table.style.tableLayout = 'fixed';
    tail.style.tableLayout = 'fixed';
    tail.style.marginTop = '-1px';
    tail.append(...moved);
    block.prepend(tail);
  });
  return box.innerHTML;
}

// `items`: each a page's HTML, or { html, options } when it has a page set-up of its own (a draft MCA form)
function printPages(items, options, title) {
  const list = items.map((x) => (typeof x === 'string' ? { html: x, options } : x));
  const paper = options.paper === 'A4' ? 'A4' : options.paper === 'Letter' ? 'Letter' : 'Legal';
  const m = { normal: '2.54cm', moderate: '2.54cm 1.91cm', narrow: '1.27cm', wide: '2.54cm 5.08cm' }[options.margins] || '2.54cm';
  const win = window.open('', '_blank');
  if (!win) { toast.error('The print window was blocked. Allow pop-ups for this site and try again.'); return; }
  const safe = String(title || 'Trademark documents').replace(/[<>&"]/g, '');
  win.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>${safe}</title><style>
    @page{size:${paper} ${options.landscape ? 'landscape' : 'portrait'};margin:${m}}
    body{margin:0;font-family:"${options.base_font}",Caladea,Carlito,Georgia,serif;font-size:${options.base_size}pt;line-height:1.15;color:#000}
    .pg{page-break-after:always}.pg:last-child{page-break-after:auto}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
    p,div,h1,h2,h3,h4,h5,h6{margin:0}ul,ol{margin:0 0 10pt;padding-left:36pt}${markerCss()}${LIST_CSS}blockquote{margin:0 0 0 30pt;padding:0;border:0}
    table{border-collapse:collapse}td{vertical-align:top}hr{border:0;border-top:1px dashed #808080;margin:0 0 10pt}hr[data-pb]{border:0;margin:0;page-break-after:always}
    ${sheetCss}@page mca{size:Letter;margin:0}.fdoc{page:mca;page-break-after:always}.fdoc:last-child{page-break-after:auto}.fsheet{break-after:page;height:1054px}.fsheet:last-child{break-after:auto}
    p{orphans:2;widows:2}tr{page-break-inside:avoid}table.run{width:100%}table.run>thead>tr>td,table.run>tbody>tr>td{padding:0;border:0}table.run>tbody>tr{page-break-inside:auto}
  </style></head><body>${list.map((x) => (x.options.frame ? '<div class="fdoc"></div>' : `<div class="pg">${withRunningHead(withSignedRows(x.html))}</div>`)).join('')}</body></html>`);
  win.document.close();
  [...win.document.body.children].forEach((el, i) => { if (list[i].options.frame) buildSheets(el, list[i].html, list[i].options); });
  setTimeout(() => { try { win.focus(); win.print(); } catch { /* the window was closed */ } }, 300);
}

export default WordEditor;
export { DEFAULT_FONT, printPages };
