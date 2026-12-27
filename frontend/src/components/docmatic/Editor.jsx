// Work on the page itself: add text, pictures and shapes (edit), sign, black out (redact), crop, or place form fields.
// Every position is kept as a fraction of the page from its top left, which is what the server expects.
import React, { useEffect, useRef, useState } from 'react';
import {
  Check, ChevronLeft, ChevronRight, Circle, Highlighter, Image as ImageIcon, Loader2, Minus, MousePointer2, Pencil, Square, SquareSlash,
  Trash2, Type, Undo2, X,
} from 'lucide-react';
import { NAVY, ROW_INPUT } from '@/components/roc/pvt/ui';
import { pages as fetchPages, why } from './client';
import Signature from './Signature';

const KINDS = {
  edit: ['select', 'text', 'image', 'rect', 'ellipse', 'line', 'highlight', 'draw', 'tick', 'cross', 'whiteout'],
  sign: ['select', 'sign', 'text', 'tick'],
  redact: ['select', 'area'],
  crop: ['area'],
  forms: ['select', 'f-text', 'f-multiline', 'f-checkbox', 'f-dropdown'],
};
const LOOK = {
  select: [MousePointer2, 'Move'], text: [Type, 'Text'], image: [ImageIcon, 'Picture'], sign: [Pencil, 'Signature'], rect: [Square, 'Box'],
  ellipse: [Circle, 'Circle'], line: [Minus, 'Line'], highlight: [Highlighter, 'Highlight'], draw: [Pencil, 'Pen'], tick: [Check, 'Tick'],
  cross: [X, 'Cross'], whiteout: [SquareSlash, 'White-out'], area: [Square, 'Drag a box'], 'f-text': [Type, 'Text field'],
  'f-multiline': [Type, 'Large text'], 'f-checkbox': [Check, 'Tick box'], 'f-dropdown': [Minus, 'Drop-down'],
};
let next = 1;
const newId = () => { next += 1; return next; };
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));

export default function Editor({ tool, file, items, onItems, pictures, onPictures, s }) {
  const [page, setPage] = useState(1);
  const [view, setView] = useState({ total: 0, info: null, error: '' });
  const [mode, setMode] = useState(tool === 'sign' ? 'sign' : KINDS[tool][tool === 'crop' ? 0 : 1]);
  const [picked, setPicked] = useState(null);
  const [ink, setInk] = useState(tool === 'edit' ? '#c00000' : '#000000');
  const [signature, setSignature] = useState('');
  const [width, setWidth] = useState(0);
  const sheet = useRef(null);
  const drag = useRef(null);
  const imageInput = useRef(null);
  const cache = useRef(new Map());

  useEffect(() => { setPage(1); cache.current = new Map(); }, [file]);
  useEffect(() => {
    let live = true;
    const have = cache.current.get(page);
    if (have) { setView((v) => ({ ...v, info: have, error: '' })); return undefined; }
    setView((v) => ({ ...v, info: null, error: '' }));
    fetchPages(file, page, 1, 1100).then((got) => {
      if (!live) return;
      cache.current.set(page, got.pages[0]);
      setView({ total: got.total, info: got.pages[0], error: '' });
    }).catch(async (e) => { const error = await why(e); if (live) setView((v) => ({ ...v, error })); });
    return () => { live = false; };
  }, [file, page]);
  useEffect(() => {
    if (!sheet.current) return undefined;
    const watch = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    watch.observe(sheet.current);
    return () => watch.disconnect();
  }, [view.info]);

  const at = (e) => {
    const box = sheet.current.getBoundingClientRect();
    return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
  };
  const add = (item) => {
    // a highlight is always yellow unless its colour is changed afterwards
    const made = { id: newId(), page, colour: item.type === 'highlight' ? '#ffe100' : ink, ...item };
    onItems(tool === 'crop' ? [made] : [...items, made]);
    setPicked(made.id);
    return made;
  };
  const patch = (id, change) => onItems(items.map((x) => (x.id === id ? { ...x, ...change } : x)));
  const remove = (id) => { onItems(items.filter((x) => x.id !== id)); setPicked(null); };

  const addPicture = (dataUrl, type, wide) => {
    const img = new Image();
    img.onload = async () => {
      const name = `img${newId()}`;
      const blob = await (await fetch(dataUrl)).blob();
      onPictures((all) => ({ ...all, [name]: { file: new File([blob], `${name}.${blob.type.includes('jpeg') ? 'jpg' : 'png'}`, { type: blob.type }), url: dataUrl, ratio: img.height / img.width } }));
      if (type === 'sign') setSignature(name);
      else {
        const w = wide;
        const h = (w * view.info.w * (img.height / img.width)) / view.info.h;
        add({ type: 'image', image: name, x: 0.5 - w / 2, y: Math.max(0, 0.5 - h / 2), w, h });
        setMode('select');
      }
    };
    img.src = dataUrl;
  };
  const chooseImage = (f) => {
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => addPicture(reader.result, 'image', 0.35);
    reader.readAsDataURL(f);
  };

  const down = (e) => {
    if (e.button > 0 || !view.info) return;
    const [x, y] = at(e);
    if (mode === 'select') { setPicked(null); return; }
    e.preventDefault();
    if (mode === 'text') { add({ type: 'text', text: 'Type here', size: 14, x, y, w: 0.3, h: 0.04 }); setMode('select'); return; }
    if (mode === 'tick' || mode === 'cross') { add({ type: mode, x: x - 0.012, y: y - 0.009, w: 0.024, h: 0.018, width: 2 }); return; }
    if (mode === 'sign') {
      const picture = pictures[signature];
      if (!picture) return;
      const w = 0.25;
      add({ type: 'image', image: signature, x: clamp(x - w / 2, 0, 1 - w), y, w, h: (w * view.info.w * picture.ratio) / view.info.h });
      setMode('select');
      return;
    }
    if (mode === 'image') { imageInput.current.click(); return; }
    sheet.current.setPointerCapture(e.pointerId);
    let start;
    if (mode === 'draw') start = { type: 'draw', points: [[x, y]], width: 2 };
    else if (mode === 'area') start = { type: 'area', x, y, w: 0, h: 0 };
    else if (mode.startsWith('f-')) start = { type: 'field', field: mode.slice(2), x, y, w: 0, h: 0, name: '', options: '' };
    else start = { type: mode, x, y, w: 0, h: 0, width: 1.5 };
    const made = add(start);
    drag.current = { id: made.id, how: 'new', from: [x, y], made, others: tool === 'crop' ? [] : items };
  };
  const grab = (e, item, how) => {
    if (mode !== 'select' && tool !== 'crop') return;
    e.stopPropagation();
    e.preventDefault();
    setPicked(item.id);
    sheet.current.setPointerCapture(e.pointerId);
    drag.current = { id: item.id, how, from: at(e), made: item, others: items.filter((x) => x.id !== item.id) };
  };
  const moving = (e) => {
    const d = drag.current;
    if (!d) return;
    const [x, y] = at(e);
    const dx = x - d.from[0];
    const dy = y - d.from[1];
    let item = d.made;
    if (d.how === 'new') {
      if (item.type === 'draw') { item = { ...item, points: [...item.points, [x, y]] }; d.made = item; }
      else if (item.type === 'line') item = { ...item, w: dx, h: dy };
      else item = { ...item, x: Math.min(d.from[0], x), y: Math.min(d.from[1], y), w: Math.abs(dx), h: Math.abs(dy) };
      d.last = item;
    } else if (d.how === 'move') {
      if (item.type === 'draw') item = { ...item, points: item.points.map(([px, py]) => [clamp(px + dx), clamp(py + dy)]) };
      else item = { ...item, x: clamp(item.x + dx, 0, 0.99), y: clamp(item.y + dy, 0, 0.99) };
    } else {
      const w = clamp(item.w + dx, 0.015, 1 - item.x);
      const picture = item.type === 'image' && pictures[item.image];
      item = { ...item, w, h: picture ? (w * view.info.w * picture.ratio) / view.info.h : clamp(item.h + dy, 0.008, 1 - item.y) };
    }
    onItems([...d.others, item]);
  };
  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (!d || d.how !== 'new') return;
    const item = d.last || d.made;
    const tiny = item.type === 'draw' ? item.points.length < 3 : Math.abs(item.w) < 0.008 && Math.abs(item.h) < 0.006;
    if (tiny) { onItems(d.others); setPicked(null); }
    else if (item.type === 'field') setMode('select');
  };

  const scale = view.info && width ? width / view.info.w : 1;
  const here = items.filter((x) => x.page === page || x.all);
  const chosen = items.find((x) => x.id === picked);

  const draw = (x) => {
    const on = x.id === picked;
    const frame = { left: `${x.x * 100}%`, top: `${x.y * 100}%`, width: `${x.w * 100}%`, height: `${x.h * 100}%` };
    const handlers = { onPointerDown: (e) => grab(e, x, 'move') };
    const grip = on && x.type !== 'text' && (
      <span onPointerDown={(e) => grab(e, x, 'size')} className="absolute -right-1.5 -bottom-1.5 w-3 h-3 cursor-nwse-resize" style={{ background: NAVY }} />
    );
    const ring = on ? { outline: `2px solid ${NAVY}`, outlineOffset: 1 } : {};
    if (x.type === 'draw' || x.type === 'line') {
      const points = x.type === 'line' ? [[x.x, x.y], [x.x + x.w, x.y + x.h]] : x.points;
      return (
        <svg key={x.id} className="absolute inset-0 w-full h-full overflow-visible pointer-events-none" viewBox="0 0 1000 1000" preserveAspectRatio="none">
          <polyline points={points.map(([a, b]) => `${a * 1000},${b * 1000}`).join(' ')} fill="none" stroke={x.colour} strokeWidth={Math.max(1, x.width * scale)}
            vectorEffect="non-scaling-stroke" style={{ pointerEvents: 'stroke', cursor: 'move', opacity: on ? 0.6 : 1 }} {...handlers} />
        </svg>
      );
    }
    if (x.type === 'text') {
      return (
        <div key={x.id} className="absolute cursor-move whitespace-pre leading-[1.2] select-none" {...handlers}
          style={{ left: `${x.x * 100}%`, top: `${x.y * 100}%`, fontSize: x.size * scale, color: x.colour, fontWeight: x.bold ? 700 : 400, fontFamily: 'Arial, sans-serif', ...ring }}>
          {x.text || ' '}
        </div>
      );
    }
    let body = null;
    let style = { ...frame, ...ring };
    if (x.type === 'image') body = <img src={pictures[x.image]?.url} alt="" draggable={false} className="w-full h-full object-contain object-left-top pointer-events-none" />;
    else if (x.type === 'rect') style = { ...style, border: `${Math.max(1, x.width * scale)}px solid ${x.colour}` };
    else if (x.type === 'ellipse') style = { ...style, border: `${Math.max(1, x.width * scale)}px solid ${x.colour}`, borderRadius: '50%' };
    else if (x.type === 'highlight') style = { ...style, background: x.colour, opacity: 0.4 };
    else if (x.type === 'whiteout') style = { ...style, background: '#fff', border: '1px dashed #94a3b8' };
    else if (x.type === 'tick' || x.type === 'cross') body = <span className="flex w-full h-full items-center justify-center leading-none" style={{ color: x.colour, fontSize: x.h * (view.info.h) * scale }}>{x.type === 'tick' ? '✓' : '✕'}</span>;
    else if (x.type === 'area') style = tool === 'redact' ? { ...style, background: 'rgba(0,0,0,0.82)' } : { ...style, border: `2px solid ${NAVY}`, boxShadow: '0 0 0 2000px rgba(15,23,42,0.45)' };
    else if (x.type === 'field') {
      style = { ...style, border: `1.5px solid ${NAVY}`, background: 'rgba(31,111,178,0.14)' };
      body = <span className="block truncate px-0.5 text-[10px] font-semibold" style={{ color: NAVY }}>{x.name || x.field}</span>;
    }
    return <div key={x.id} className="absolute cursor-move" style={style} {...handlers}>{body}{grip}</div>;
  };

  return (
    <div className={`border-t ${s.line}`}>
      <div className={`flex flex-wrap items-center gap-1 p-2 border-b ${s.line}`}>
        {KINDS[tool].map((k) => {
          const [Icon, label] = LOOK[k];
          return (
            <button key={k} type="button" className={s.btn} aria-pressed={mode === k} style={mode === k ? { background: NAVY, color: '#fff', borderColor: NAVY } : undefined}
              onClick={() => { setMode(k); if (k === 'image') imageInput.current.click(); }}>
              <Icon className="w-3.5 h-3.5" />{label}
            </button>
          );
        })}
        {['edit', 'sign'].includes(tool) && <input type="color" aria-label="Colour" className="h-8 w-9 p-0.5 border border-slate-300" value={chosen?.colour || ink}
          onChange={(e) => { if (chosen) patch(chosen.id, { colour: e.target.value }); if (chosen?.type !== 'highlight') setInk(e.target.value); }} />}
        <button type="button" className={s.btn} disabled={!items.length} onClick={() => { onItems(items.slice(0, -1)); setPicked(null); }}><Undo2 className="w-3.5 h-3.5" />Undo</button>
        <input ref={imageInput} type="file" accept=".png,.jpg,.jpeg" className="hidden" onChange={(e) => { chooseImage(e.target.files[0]); e.target.value = ''; }} />
        <span className="ml-auto inline-flex items-center gap-1">
          <button type="button" className={s.btn} aria-label="Previous page" disabled={page <= 1} onClick={() => { setPage(page - 1); setPicked(null); }}><ChevronLeft className="w-3.5 h-3.5" /></button>
          <span className={`text-[12px] font-semibold ${s.text}`}>Page {page} of {view.total || '…'}</span>
          <button type="button" className={s.btn} aria-label="Next page" disabled={page >= view.total} onClick={() => { setPage(page + 1); setPicked(null); }}><ChevronRight className="w-3.5 h-3.5" /></button>
        </span>
      </div>

      {tool === 'sign' && (
        <div className={`p-2 border-b space-y-1.5 ${s.line}`}>
          {pictures[signature] ? (
            <div className="flex flex-wrap items-center gap-2">
              <img src={pictures[signature].url} alt="Your signature" className="h-10 bg-white border border-slate-300 px-1" />
              <span className={`text-[12px] ${s.muted}`}>Choose “Signature”, then click on the page where it goes.</span>
              <button type="button" className={s.btn} onClick={() => setSignature('')}>Change</button>
            </div>
          ) : <Signature s={s} onDone={(canvas) => { addPicture(canvas.toDataURL('image/png'), 'sign'); setMode('sign'); }} />}
        </div>
      )}

      {chosen && tool !== 'crop' && (
        <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line} ${s.soft}`}>
          {chosen.type === 'text' && (
            <>
              <textarea aria-label="Text" rows={Math.min(4, chosen.text.split('\n').length)} className={`${s.input} !w-72 py-1 leading-tight`} style={{ ...ROW_INPUT, height: 'auto' }} value={chosen.text} onFocus={(e) => e.target.select()}
                onChange={(e) => patch(chosen.id, { text: e.target.value })} />
              <label className={`text-[12px] ${s.muted}`}>Size <input type="number" min="6" max="120" aria-label="Text size" className={`${s.input} !w-16`} value={chosen.size} onChange={(e) => patch(chosen.id, { size: Number(e.target.value) || 14 })} /></label>
              <label className={`text-[12px] inline-flex items-center gap-1 ${s.text}`}><input type="checkbox" aria-label="Bold" checked={!!chosen.bold} onChange={(e) => patch(chosen.id, { bold: e.target.checked })} />Bold</label>
            </>
          )}
          {['rect', 'ellipse', 'line', 'draw'].includes(chosen.type) && (
            <label className={`text-[12px] ${s.muted}`}>Thickness <input type="number" min="0.5" max="30" step="0.5" aria-label="Thickness" className={`${s.input} !w-16`} value={chosen.width} onChange={(e) => patch(chosen.id, { width: Number(e.target.value) || 1 })} /></label>
          )}
          {chosen.type === 'field' && (
            <>
              <input aria-label="Field name" className={`${s.input} !w-52`} placeholder="Field name" value={chosen.name} onChange={(e) => patch(chosen.id, { name: e.target.value })} />
              {chosen.field === 'dropdown' && <input aria-label="Choices" className={`${s.input} !w-64`} placeholder="Choices, separated by commas" value={chosen.options} onChange={(e) => patch(chosen.id, { options: e.target.value })} />}
            </>
          )}
          {['edit', 'sign'].includes(tool) && view.total > 1 && (
            <label className={`text-[12px] inline-flex items-center gap-1 ${s.text}`}><input type="checkbox" aria-label="On every page" checked={!!chosen.all} onChange={(e) => patch(chosen.id, { all: e.target.checked })} />On every page</label>
          )}
          <button type="button" className={`${s.btn} ml-auto`} onClick={() => remove(chosen.id)}><Trash2 className="w-3.5 h-3.5" />Delete</button>
        </div>
      )}

      <div className={`p-2 flex justify-center ${s.soft}`}>
        {view.error ? <p className="py-10 text-[12.5px] font-semibold text-red-600">{view.error}</p>
          : !view.info ? <p className={`py-16 inline-flex items-center gap-1.5 text-[12px] ${s.muted}`}><Loader2 className="w-4 h-4 animate-spin" />Drawing the page…</p>
            : (
              <div ref={sheet} data-testid="docmatic-sheet" className="relative w-full overflow-hidden bg-white shadow touch-none select-none"
                style={{ maxWidth: view.info.w > view.info.h ? 900 : 640, aspectRatio: `${view.info.w} / ${view.info.h}`, cursor: mode === 'select' ? 'default' : 'crosshair' }}
                onPointerDown={down} onPointerMove={moving} onPointerUp={up} onPointerCancel={up}>
                <img src={view.info.image} alt={`Page ${page}`} draggable={false} className="absolute inset-0 w-full h-full pointer-events-none" />
                {here.map(draw)}
              </div>
            )}
      </div>
    </div>
  );
}

/** What the server is sent for the marks made on the page. */
export function marks(tool, items, pictures) {
  if (tool === 'redact') return { areas: items.map((x) => ({ page: x.page, x: x.x, y: x.y, w: x.w, h: x.h })) };
  if (tool === 'forms') {
    return { new: items.map((x) => ({ type: x.field, page: x.page, x: x.x, y: x.y, w: x.w, h: x.h, name: x.name, options: String(x.options || '').split(',').map((o) => o.trim()).filter(Boolean) })) };
  }
  const used = new Set(items.filter((x) => x.type === 'image').map((x) => x.image));
  return {
    items: items.map(({ id, all, ...x }) => ({ ...x, page: all ? 'all' : x.page })),
    extras: Object.entries(pictures).filter(([k]) => used.has(k)).map(([, v]) => v.file),
  };
}
