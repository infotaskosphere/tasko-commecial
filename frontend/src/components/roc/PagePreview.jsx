// The papers as sheets, scaled to the width of the side pane. Drawn in a shadow root so the app's styles cannot
// change how a page looks. (Not a frame: the desktop app left a framed preview blank.) Read only: "Edit pages"
// opens the Word-style editor.
import React, { useEffect, useRef, useState } from 'react';
import { LIST_CSS, markerCss } from '@/components/trademark/wordEditor/lists';
import { PAPERS, MARGINS } from '@/components/trademark/wordEditor/styles';
import { buildSheets, sheetCss } from '@/components/trademark/wordEditor/formSheets';
import { markWords } from './pvt/proofFix';

const isBlank = (find) => /^_+$/.test(find);

export default function PagePreview({ html, options, mark, wrong }) {
  const flagged = (wrong || []).join('\n');              // the wrong entries, highlighted yellow
  const host = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!host.current) return undefined;
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(host.current);
    return () => ro.disconnect();
  }, []);

  // the point clicked in the proofreading first, so that it can be found again
  const highlight = (pages) => {
    if (mark?.find && !isBlank(mark.find)) markWords(pages, mark.find, { style: 'background-color:#ffff00;outline:3px solid #ca8a04', focus: true });
    flagged.split('\n').forEach((find) => markWords(pages, find));
  };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const root = el.shadowRoot || el.attachShadow({ mode: 'open' });
    const paper = PAPERS[options.paper] || PAPERS.A4;
    const m = MARGINS[options.margins] || MARGINS.normal;
    const w = options.landscape ? paper.h : paper.w;
    const h = options.landscape ? paper.w : paper.h;
    const zoom = width ? Math.min(1, width / w) : 0.6;
    // a detail still to be filled is highlighted yellow
    const marked = String(html || '').replace(/(^|[^_])(_{10})(?!_)/g, '$1<span class="blank">$2</span>');
    if (options.frame) {                               // a draft MCA form: laid out sheet by sheet, then scaled
      root.innerHTML = `<style>.pages{all:initial;display:block;overflow-wrap:anywhere}${sheetCss}
        .fsheet{margin:0 auto 16px;box-shadow:0 1px 6px rgba(15,23,42,.35)}
        .blank{background:#ffff00}</style><div class="pages"></div>`;
      const pages = root.querySelector('.pages');
      buildSheets(pages, marked, options);
      pages.style.zoom = zoom;
      highlight(pages);
      return;
    }
    const sheets = marked.split(/<hr data-pb[^>]*>/).map((s) => `<div class="sheet">${s}</div>`).join('');
    root.innerHTML = `<style>
      .pages{all:initial;display:block;color:#000;font:${options.base_size}pt/1.15 "${options.base_font}",Caladea,Carlito,Georgia,serif;overflow-wrap:anywhere}
      .sheet{zoom:${zoom};box-sizing:border-box;width:${w}px;min-height:${h}px;padding:${m.y}px ${m.x}px;margin:0 auto 16px;background:#fff;box-shadow:0 1px 6px rgba(15,23,42,.35)}
      .blank{background:#ffff00}
      p{margin:0}ul,ol{margin:0 0 10pt;padding-left:36pt}${markerCss()}${LIST_CSS}table{border-collapse:collapse}td{vertical-align:top}
      hr{border:0;border-top:1px solid #000;margin:0 0 10pt}
    </style><div class="pages">${sheets}</div>`;
    highlight(root.querySelector('.pages'));
  }, [html, options, width, mark, flagged]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (host.current?.parentElement) host.current.parentElement.scrollTop = 0; }, [html]);

  // brought to the middle of the pane when a proofreading point is clicked
  useEffect(() => {
    if (!mark?.find) return;
    const spot = host.current?.shadowRoot?.querySelector(isBlank(mark.find) ? '.blank' : '[data-focus]');
    const pane = host.current?.parentElement;
    if (spot && pane) pane.scrollTop += spot.getBoundingClientRect().top - pane.getBoundingClientRect().top - pane.clientHeight / 2;
  }, [html, width, mark]);

  return (
    <div data-testid="page-preview" className="h-full min-h-0 overflow-auto bg-slate-300 px-4 py-3">
      <div ref={host} />
    </div>
  );
}
