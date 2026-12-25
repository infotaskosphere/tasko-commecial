// The papers as sheets, scaled to the width of the side pane. Drawn inside its own frame so the app's styles
// cannot change how a page looks. Read only: "Edit pages" opens the Word-style editor.
import React, { useEffect, useRef, useState } from 'react';
import { LIST_CSS, markerCss } from '@/components/trademark/wordEditor/lists';
import { PAPERS, MARGINS } from '@/components/trademark/wordEditor/styles';

export default function PagePreview({ html, options }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!box.current) return undefined;
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);

  const paper = PAPERS[options.paper] || PAPERS.A4;
  const m = MARGINS[options.margins] || MARGINS.normal;
  const w = options.landscape ? paper.h : paper.w;
  const h = options.landscape ? paper.w : paper.h;
  const zoom = width ? Math.min(1, (width - 32) / w) : 0.6;
  const sheets = String(html || '').split(/<hr data-pb[^>]*>/).map((s) => `<div class="sheet">${s}</div>`).join('');
  const page = `<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:0;padding:12px 0;background:#cbd5e1;color:#000;font:${options.base_size}pt/1.15 "${options.base_font}",Caladea,Carlito,Georgia,serif;overflow-wrap:anywhere}
    .sheet{zoom:${zoom};box-sizing:border-box;width:${w}px;min-height:${h}px;padding:${m.y}px ${m.x}px;margin:0 auto 16px;background:#fff;box-shadow:0 1px 6px rgba(15,23,42,.35)}
    p{margin:0}ul,ol{margin:0 0 10pt;padding-left:36pt}${markerCss()}${LIST_CSS}table{border-collapse:collapse}td{vertical-align:top}
    hr{border:0;border-top:1px solid #000;margin:0 0 10pt}
  </style></head><body>${sheets}</body></html>`;

  return (
    <div ref={box} className="h-full min-h-0">
      <iframe title="Document preview" sandbox="" srcDoc={page} className="block w-full h-full border-0" />
    </div>
  );
}
