// Remove background: pictures are cut out on this computer (cutout/worker.js), touched up with a brush,
// given a new background and downloaded at full size.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Brush, Download, Eraser, Eye, FileArchive, ImagePlus, Loader2, Plus, RotateCcw, Undo2, Upload, X } from 'lucide-react';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { extOf, keepCopies, saveBlob, stem, why } from './client';
import { loadModel } from './cutout/model';
import { blobOf, canvasOf, compose, cutCanvas, originalOf, paintStroke, subjectArea } from './cutout/picture';
import { zipParts } from './cutout/zip';

const ACCEPT = ['.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.avif'];
const MOST_FILES = 50;
const MOST_SIZE = 40 * 1024 * 1024;
const SWATCHES = ['#d32f2f', '#f9a825', '#2e7d32', '#1565c0', '#0d3b66', '#6a1b9a', '#eceff1', '#000000'];
const FORMATS = [['png', 'PNG', 'image/png'], ['jpg', 'JPG', 'image/jpeg'], ['webp', 'WEBP', 'image/webp']];
const CHECKS = 'repeating-conic-gradient(#d7dbe0 0 25%, #ffffff 0 50%) 0 0 / 20px 20px';
let counter = 0;

export default function CutOut({ isDark }) {
  const s = styles(isDark);
  const [items, setItems] = useState([]);
  const [active, setActive] = useState('');
  const [engine, setEngine] = useState({ stage: 'idle', progress: 0, error: '' });
  const [look, setLook] = useState({ background: 'none', colour: '#1565c0', picture: null, blur: 12, shadow: false, trim: false });
  const [format, setFormat] = useState('png');
  const [tool, setTool] = useState('');              // '', erase, restore
  const [brush, setBrush] = useState(40);            // on screen, in pixels
  const [before, setBefore] = useState(false);
  const [shown, setShown] = useState(0);             // bumps when the working canvases change
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const worker = useRef(null);
  const work = useRef({ id: '', cut: null, original: null, area: null });
  const view = useRef(null);
  const stroke = useRef(null);
  const sent = useRef('');
  const kept = useRef(new Set());
  const item = items.find((x) => x.id === active);
  const done = items.filter((x) => x.status === 'done');

  const change = useCallback((id, more) => setItems((all) => all.map((x) => (x.id === id ? { ...x, ...more } : x))), []);

  useEffect(() => () => { worker.current?.terminate(); worker.current = null; }, []);

  // the model is fetched and started only once a picture has been added
  const start = useCallback(async () => {
    if (worker.current) return;
    const w = new Worker(new URL('./cutout/worker.js', import.meta.url), { type: 'module' });
    worker.current = w;
    const fail = (error) => {
      w.terminate();
      if (worker.current === w) worker.current = null;
      sent.current = '';
      setEngine({ stage: 'failed', progress: 0, error });
    };
    w.onerror = () => fail('The background remover could not start in this browser. Update the browser and try again.');
    w.onmessage = async ({ data }) => {
      if (data.type === 'ready') { setEngine({ stage: 'ready', progress: 1, error: '' }); return; }
      if (data.type === 'failed') {
        if (!data.id) { fail('The background remover could not start on this computer. It needs about 3 GB of free memory.'); return; }
        sent.current = '';
        change(data.id, { status: 'error', error: 'This picture could not be processed. Close other tabs or programs to free memory, then try again.' });
        // a failed run can leave the engine unusable: start afresh for the next picture
        w.terminate(); worker.current = null; setEngine({ stage: 'idle', progress: 0, error: '' });
        return;
      }
      try {
        const { picture } = data;
        const canvas = canvasOf(picture.width, picture.height);
        canvas.getContext('2d').putImageData(picture, 0, 0);
        const base = await blobOf(canvas);
        change(data.id, { status: 'done', base, width: picture.width, height: picture.height, empty: data.empty });
      } catch (error) {
        change(data.id, { status: 'error', error: error.message });
      }
      sent.current = '';
    };
    try {
      setEngine({ stage: 'model', progress: 0, error: '' });
      const model = await loadModel((progress) => setEngine({ stage: 'model', progress, error: '' }));
      setEngine({ stage: 'starting', progress: 1, error: '' });
      w.postMessage({ type: 'load', model }, [model]);
    } catch (error) {
      fail(await why(error));
    }
  }, [change]);

  const working = items.some((x) => x.status === 'working');
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    setSeconds(0);
    if (!working) return undefined;
    const timer = setInterval(() => setSeconds((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [working, items.filter((x) => x.status === 'done').length]);

  const waiting = items.find((x) => x.status === 'waiting');
  useEffect(() => { if (waiting && engine.stage === 'idle') start(); }, [waiting, engine.stage, start]);

  // one picture at a time
  useEffect(() => {
    if (!waiting || engine.stage !== 'ready' || sent.current) return;
    sent.current = waiting.id;
    change(waiting.id, { status: 'working' });
    createImageBitmap(waiting.file)
      .then((bitmap) => worker.current.postMessage({ type: 'cut', id: waiting.id, bitmap }, [bitmap]))
      .catch(() => { sent.current = ''; change(waiting.id, { status: 'error', error: 'This file is not a picture that can be opened.' }); });
  }, [waiting, engine.stage, items, change]);

  const add = (list) => {
    const chosen = Array.from(list || []);
    const good = chosen.filter((f) => (ACCEPT.includes(extOf(f.name)) || (!f.name && f.type.startsWith('image/'))) && f.size <= MOST_SIZE);
    setNote(good.length < chosen.length ? 'Some files were left out: only pictures (JPG, PNG, WEBP, BMP, GIF) up to 40 MB.' : '');
    if (!good.length) return;
    const fresh = good.slice(0, Math.max(0, MOST_FILES - items.length)).map((file) => {
      counter += 1;
      return { id: `p${counter}`, file, name: file.name || `picture ${counter}.png`, url: URL.createObjectURL(file), status: 'waiting', strokes: [] };
    });
    setItems((all) => [...all, ...fresh]);
    setActive((id) => id || fresh[0]?.id || '');
    if (engine.stage === 'failed') setEngine({ stage: 'idle', progress: 0, error: '' });
  };

  useEffect(() => {
    const paste = (e) => { if (e.clipboardData?.files?.length) add(e.clipboardData.files); };
    window.addEventListener('paste', paste);
    return () => window.removeEventListener('paste', paste);
  });

  const remove = (id) => {
    const gone = items.find((x) => x.id === id);
    if (gone) URL.revokeObjectURL(gone.url);
    const left = items.filter((x) => x.id !== id);
    setItems(left);
    if (id === active) setActive(left[0]?.id || '');
    if (sent.current === id) sent.current = '';
  };
  const clear = () => { items.forEach((x) => URL.revokeObjectURL(x.url)); setItems([]); setActive(''); setTool(''); setNote(''); sent.current = ''; };

  // the working canvases of the picture on screen
  useEffect(() => {
    let gone = false;
    setBefore(false);
    if (!item?.base) { work.current = { id: '', cut: null, original: null, area: null }; setShown((n) => n + 1); return undefined; }
    (async () => {
      const original = await originalOf(item.file, item.width, item.height);
      const cut = await cutCanvas(item.base, original, item.strokes);
      if (gone) return;
      work.current = { id: item.id, cut, original, area: subjectArea(cut) };
      setShown((n) => n + 1);
    })().catch(() => !gone && change(item.id, { status: 'error', error: 'This picture is too large for this computer.' }));
    return () => { gone = true; };
  }, [item?.id, item?.base]);   // strokes are painted straight onto the canvas

  const whole = () => ({ x: 0, y: 0, w: work.current.cut.width, h: work.current.cut.height });
  const draw = useCallback(() => {
    const canvas = view.current;
    const { cut, original, area } = work.current;
    if (!canvas || !cut) return;
    const part = look.trim && !tool && !before ? area : { x: 0, y: 0, w: cut.width, h: cut.height };
    const scale = Math.min(1, 1400 / Math.max(part.w, part.h));
    const width = Math.max(1, Math.round(part.w * scale));
    const height = Math.max(1, Math.round(part.h * scale));
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    if (before) canvas.getContext('2d').drawImage(original, 0, 0, width, height);
    else compose(canvas, { cut, original, look, area: part });
  }, [look, tool, before]);
  useEffect(() => { draw(); }, [draw, shown, item?.status]);

  // brush
  const point = (e) => {
    const box = view.current.getBoundingClientRect();
    const k = work.current.cut.width / box.width;
    return { at: [(e.clientX - box.left) * k, (e.clientY - box.top) * k], size: brush * k };
  };
  const down = (e) => {
    if (!tool || work.current.id !== active) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    const { at, size } = point(e);
    stroke.current = { mode: tool, size, points: [at] };
    paintStroke(work.current.cut, work.current.original, stroke.current);
    draw();
  };
  const drag = (e) => {
    if (!stroke.current) return;
    const { at, size } = point(e);
    const last = stroke.current.points[stroke.current.points.length - 1];
    stroke.current.points.push(at);
    paintStroke(work.current.cut, work.current.original, { mode: stroke.current.mode, size, points: [last, at] });
    draw();
  };
  const up = () => {
    if (!stroke.current) return;
    const made = stroke.current;
    stroke.current = null;
    change(active, { strokes: [...item.strokes, made] });
    work.current.area = subjectArea(work.current.cut);
    draw();
  };
  const redo = async (strokes) => {
    change(item.id, { strokes });
    const cut = await cutCanvas(item.base, work.current.original, strokes);
    work.current = { ...work.current, cut, area: subjectArea(cut) };
    setShown((n) => n + 1);
  };

  // downloads
  const type = FORMATS.find(([k]) => k === format)[2];
  const names = () => {
    const used = new Set();
    return new Map(done.map((x) => {
      let name = `${stem(x.name)}.${format}`;
      for (let n = 2; used.has(name.toLowerCase()); n += 1) name = `${stem(x.name)} (${n}).${format}`;
      used.add(name.toLowerCase());
      return [x.id, name];
    }));
  };
  const render = async (x) => {
    const here = work.current.id === x.id;
    const original = here ? work.current.original : await originalOf(x.file, x.width, x.height);
    const cut = here ? work.current.cut : await cutCanvas(x.base, original, x.strokes);
    const area = look.trim ? subjectArea(cut) : { x: 0, y: 0, w: cut.width, h: cut.height };
    const out = canvasOf(area.w, area.h);
    const shownLook = format === 'jpg' && look.background === 'none' ? { ...look, background: 'white' } : look;
    compose(out, { cut, original, look: shownLook, area });
    return blobOf(out, type, 0.95);
  };
  // a copy of each finished picture goes to the super admin's computer, like DocMatic's other files
  const remember = async (made) => {
    const fresh = made.filter((m) => !kept.current.has(m.mark));
    if (!fresh.length) return;
    try {
      const tooLarge = await keepCopies(fresh.map((m) => new File([m.blob], m.name, { type: m.blob.type })));
      fresh.forEach((m) => kept.current.add(m.mark));
      if (tooLarge) setNote('Downloaded. A picture over 40 MB is not copied to the super admin’s computer; JPG or WEBP is smaller.');
    } catch {
      setNote('The download is done, but a copy could not be sent to the super admin’s computer.');
    }
  };
  const mark = (x) => JSON.stringify([x.id, x.strokes.length, x.strokes.at(-1)?.points.length, format, look.background, look.colour, look.blur, look.shadow, look.trim]);

  const download = async (how) => {
    if (busy) return;
    setBusy(how);
    setNote('');
    try {
      const name = names();
      const made = [];
      for (const x of how === 'one' ? [item] : done) made.push({ name: name.get(x.id), blob: await render(x), mark: mark(x) });
      if (how === 'zip') {
        const files = await Promise.all(made.map(async (m) => ({ name: m.name, bytes: new Uint8Array(await m.blob.arrayBuffer()) })));
        saveBlob(new Blob(zipParts(files), { type: 'application/zip' }), 'Background removed.zip');
      } else {
        for (const m of made) {
          saveBlob(m.blob, m.name);
          if (made.length > 1) await new Promise((r) => { setTimeout(r, 350); });
        }
      }
      remember(made);
    } catch (error) {
      setNote(error.message || 'That did not work. Please try again.');
    }
    setBusy('');
  };

  const pickPicture = async (file) => {
    if (!file) return;
    try { const picture = await createImageBitmap(file); setLook((x) => ({ ...x, background: 'picture', picture })); } catch { setNote('That background is not a picture that can be opened.'); }
  };

  const percent = Math.round(engine.progress * 100);
  const status = (x) => {
    if (x.status === 'done') return '';
    if (x.status === 'error') return x.error;
    if (engine.stage === 'failed') return engine.error;
    if (engine.stage === 'model') return `Getting the tool ready${percent ? ` · ${percent}%` : ''}. This happens only the first time on this computer.`;
    if (engine.stage === 'starting') return 'Starting…';
    return x.status === 'working' ? `Removing the background… ${seconds} s (this can take up to a minute)` : 'Waiting its turn';
  };
  const failed = item && (item.status === 'error' || (item.status !== 'done' && engine.stage === 'failed'));
  const chip = (on) => `${s.btn} ${on ? 'font-bold' : ''}`;
  const chosen = (on) => (on ? { borderColor: NAVY, boxShadow: `inset 0 0 0 1px ${NAVY}` } : undefined);
  const picker = (
    <input type="file" multiple accept={ACCEPT.join(',')} className="hidden" data-testid="cutout-files" onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
  );

  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_300px] mb-8"
      onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); add(e.dataTransfer.files); }}>
      <div className={`border min-w-0 ${s.card}`}>
        <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line}`}>
          <span className="w-8 h-8 flex items-center justify-center text-white" style={{ background: NAVY }}><Eraser className="w-4 h-4" /></span>
          <span className={`text-[14px] font-bold mr-auto ${s.text}`}>Remove background</span>
          {item?.status === 'done' && (
            <>
              <button type="button" className={chip(tool === 'erase')} style={chosen(tool === 'erase')} aria-pressed={tool === 'erase'} onClick={() => setTool(tool === 'erase' ? '' : 'erase')}><Eraser className="w-3.5 h-3.5" />Erase</button>
              <button type="button" className={chip(tool === 'restore')} style={chosen(tool === 'restore')} aria-pressed={tool === 'restore'} onClick={() => setTool(tool === 'restore' ? '' : 'restore')}><Brush className="w-3.5 h-3.5" />Restore</button>
              <button type="button" className={s.btn} disabled={!item.strokes.length} onClick={() => redo(item.strokes.slice(0, -1))}><Undo2 className="w-3.5 h-3.5" />Undo</button>
              <button type="button" className={s.btn} disabled={!item.strokes.length} onClick={() => redo([])}><RotateCcw className="w-3.5 h-3.5" />Reset</button>
              <button type="button" className={chip(before)} style={chosen(before)} aria-pressed={before} onClick={() => setBefore((v) => !v)}><Eye className="w-3.5 h-3.5" />Original</button>
            </>
          )}
          {!!items.length && <button type="button" className={s.btn} onClick={clear}>Clear</button>}
        </div>

        {!items.length ? (
          <label className={`m-2 flex flex-col items-center justify-center gap-1 py-20 border-2 border-dashed cursor-pointer ${s.line} ${s.soft}`}>
            <Upload className="w-6 h-6" style={{ color: NAVY }} />
            <span className={`text-[14px] font-semibold ${s.text}`}>Choose pictures, drop them here or paste</span>
            <span className={`text-[11.5px] ${s.muted}`}>JPG, PNG, WEBP, BMP, GIF · up to 50 at a time · full-size downloads</span>
            <span className={`text-[11.5px] ${s.muted}`}>The background is removed on this computer. The first time, about 95 MB is downloaded.</span>
            {picker}
          </label>
        ) : (
          <>
            <div className={`relative flex items-center justify-center h-[min(60vh,540px)] p-2 ${s.soft}`}>
              {item?.status === 'done' ? (
                <canvas ref={view} data-testid="cutout-view" className="max-w-full max-h-full touch-none" style={{ background: CHECKS, cursor: tool ? 'crosshair' : 'default' }}
                  onPointerDown={down} onPointerMove={drag} onPointerUp={up} onPointerCancel={up} />
              ) : item && (
                <>
                  <img src={item.url} alt={item.name} className={`max-w-full max-h-full ${failed ? '' : 'opacity-40'}`} />
                  <span className={`absolute inset-x-4 bottom-4 flex items-center justify-center gap-2 px-3 py-2 border text-[12.5px] font-semibold ${s.card} ${failed ? 'text-red-600' : s.text}`} role="status">
                    {!failed && <Loader2 className="w-4 h-4 shrink-0 animate-spin" />}{status(item)}
                    {failed && <button type="button" className={s.btn} onClick={() => { change(item.id, { status: 'waiting', error: '' }); setEngine((x) => (x.stage === 'failed' ? { stage: 'idle', progress: 0, error: '' } : x)); }}>Try again</button>}
                  </span>
                </>
              )}
              {item?.status === 'done' && tool && (
                <label className={`absolute top-2 left-1/2 -translate-x-1/2 flex items-center gap-2 px-3 h-8 border text-[12px] font-semibold ${s.card} ${s.text}`}>
                  Brush size
                  <input type="range" min="6" max="120" value={brush} aria-label="Brush size" className="w-32" onChange={(e) => setBrush(Number(e.target.value))} />
                </label>
              )}
              {item?.status === 'done' && item.empty && !item.strokes.length && (
                <span className={`absolute inset-x-4 bottom-4 px-3 py-2 border text-center text-[12.5px] font-semibold text-amber-700 ${s.card}`}>No clear subject was found in this picture. Use Restore to paint back what you want to keep.</span>
              )}
            </div>
            <div className={`flex items-center gap-2 p-2 border-t overflow-x-auto ${s.line}`}>
              {items.map((x) => (
                <span key={x.id} className="relative shrink-0">
                  <button type="button" aria-label={`Show ${x.name}`} aria-current={x.id === active} title={x.name} onClick={() => setActive(x.id)}
                    className={`block w-16 h-16 border ${s.line}`} style={chosen(x.id === active)}>
                    <img src={x.url} alt="" className={`w-full h-full object-cover ${x.status === 'done' ? '' : 'opacity-40'}`} />
                    {x.status === 'working' && <Loader2 className="absolute inset-0 m-auto w-5 h-5 animate-spin" />}
                  </button>
                  <button type="button" aria-label={`Remove ${x.name}`} onClick={() => remove(x.id)} className={`absolute -top-1 -right-1 p-0.5 border ${s.card} ${s.text}`}><X className="w-3 h-3" /></button>
                </span>
              ))}
              <label className={`shrink-0 w-16 h-16 flex flex-col items-center justify-center border-2 border-dashed cursor-pointer text-[11px] font-semibold ${s.line} ${s.muted}`}>
                <ImagePlus className="w-4 h-4" />Add{picker}
              </label>
              {item && <span className={`ml-auto text-[11.5px] min-w-0 [overflow-wrap:anywhere] ${s.muted}`}>{item.name}{item.width ? ` · ${item.width} × ${item.height}` : ''}</span>}
            </div>
          </>
        )}
      </div>

      <div className={`border self-start lg:sticky lg:top-2 ${s.card}`}>
        <fieldset className={`p-2.5 border-b space-y-1.5 ${s.line}`}>
          <legend className={`float-left w-full text-[11px] font-semibold uppercase mb-1 ${s.muted}`}>Background</legend>
          <div className="clear-both grid grid-cols-3 gap-1.5">
            {[['none', 'Transparent'], ['white', 'White'], ['blur', 'Blurred']].map(([k, label]) => (
              <button key={k} type="button" className={chip(look.background === k)} style={chosen(look.background === k)} aria-pressed={look.background === k} onClick={() => setLook((x) => ({ ...x, background: k }))}>{label}</button>
            ))}
          </div>
          {look.background === 'blur' && <input type="range" min="3" max="40" value={look.blur} aria-label="How blurred" className="w-full" onChange={(e) => setLook((x) => ({ ...x, blur: Number(e.target.value) }))} />}
          <div className="flex flex-wrap items-center gap-1">
            {SWATCHES.map((c) => (
              <button key={c} type="button" aria-label={`Colour ${c}`} className={`w-7 h-7 border ${s.line}`} style={{ background: c, ...chosen(look.background === 'colour' && look.colour === c) }}
                onClick={() => setLook((x) => ({ ...x, background: 'colour', colour: c }))} />
            ))}
            <label title="Any colour" className={`relative w-7 h-7 border cursor-pointer flex items-center justify-center ${s.line}`} style={{ background: 'conic-gradient(#f44336, #ffeb3b, #4caf50, #00bcd4, #3f51b5, #e91e63, #f44336)' }}>
              <Plus className="w-4 h-4 text-white drop-shadow" />
              <input type="color" aria-label="Any colour" value={look.colour} className="absolute inset-0 opacity-0 cursor-pointer" onChange={(e) => setLook((x) => ({ ...x, background: 'colour', colour: e.target.value }))} />
            </label>
          </div>
          <label className={`${chip(look.background === 'picture')} w-full cursor-pointer`} style={chosen(look.background === 'picture')}>
            <ImagePlus className="w-3.5 h-3.5" />Use my own picture
            <input type="file" accept="image/*" className="hidden" data-testid="cutout-background" onChange={(e) => { pickPicture(e.target.files[0]); e.target.value = ''; }} />
          </label>
        </fieldset>
        <div className={`p-2.5 border-b space-y-1.5 text-[12.5px] ${s.line} ${s.text}`}>
          <label className="flex items-center gap-2"><input type="checkbox" aria-label="Soft shadow" checked={look.shadow} onChange={(e) => setLook((x) => ({ ...x, shadow: e.target.checked }))} />Soft shadow</label>
          <label className="flex items-center gap-2"><input type="checkbox" aria-label="Trim empty space around it" checked={look.trim} onChange={(e) => setLook((x) => ({ ...x, trim: e.target.checked }))} />Trim empty space around it</label>
        </div>
        <div className="p-2.5 space-y-1.5">
          <div className="grid grid-cols-3 gap-1.5" role="group" aria-label="File type">
            {FORMATS.map(([k, label]) => (
              <button key={k} type="button" className={chip(format === k)} style={chosen(format === k)} aria-pressed={format === k} onClick={() => setFormat(k)}>{label}</button>
            ))}
          </div>
          {format === 'jpg' && look.background === 'none' && <p className={`text-[11.5px] ${s.muted}`}>JPG cannot be see-through, so the background will be white.</p>}
          <button type="button" className={`${s.primary} w-full !h-9`} style={{ background: NAVY }} disabled={item?.status !== 'done' || !!busy} onClick={() => download('one')}>
            {busy === 'one' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}Download
          </button>
          {done.length > 1 && (
            <div className="grid grid-cols-2 gap-1.5">
              <button type="button" className={s.btn} disabled={!!busy} onClick={() => download('zip')}>{busy === 'zip' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileArchive className="w-3.5 h-3.5" />}All in ZIP</button>
              <button type="button" className={s.btn} disabled={!!busy} onClick={() => download('each')}>{busy === 'each' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}All {done.length} separately</button>
            </div>
          )}
          {note && <p className="text-[12px] font-semibold text-red-600" role="alert">{note}</p>}
          <p className={`text-[11.5px] ${s.muted}`}>A downloaded picture is also kept on the super admin’s computer.</p>
        </div>
      </div>
    </div>
  );
}
