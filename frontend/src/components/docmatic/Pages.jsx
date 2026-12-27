// Pictures of the pages: pick pages, turn single pages, or arrange a new document page by page.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, FilePlus2, Loader2, RotateCw, X } from 'lucide-react';
import { pages as fetchPages, why } from './client';
import { NAVY } from '@/components/roc/pvt/ui';

// "1-3, 6" <-> a set of page numbers
export function parseRanges(text, total) {
  const chosen = new Set();
  String(text || '').split(/[,;]/).forEach((part) => {
    const m = /^\s*(\d+)\s*(?:-\s*(\d+))?\s*$/.exec(part);
    if (!m) return;
    const a = Number(m[1]);
    const b = Number(m[2] || m[1]);
    for (let n = Math.max(1, Math.min(a, b)); n <= Math.min(total, Math.max(a, b)); n += 1) chosen.add(n);
  });
  return chosen;
}
export function asRanges(set) {
  const list = [...set].sort((a, b) => a - b);
  const out = [];
  for (let i = 0; i < list.length; i += 1) {
    let j = i;
    while (list[j + 1] === list[j] + 1) j += 1;
    out.push(i === j ? `${list[i]}` : `${list[i]}-${list[j]}`);
    i = j;
  }
  return out.join(', ');
}

/** The pages of a PDF, 24 at a time. */
export function usePages(file, width = 180) {
  const [state, setState] = useState({ pages: [], total: 0, loading: false, error: '' });
  const current = useRef(null);
  const load = useCallback(async (start) => {
    if (!file) return;
    setState((x) => ({ ...x, loading: true, error: '' }));
    try {
      const got = await fetchPages(file, start, 24, width);
      if (current.current !== file) return;
      setState((x) => ({ pages: start === 1 ? got.pages : [...x.pages, ...got.pages], total: got.total, loading: false, error: '' }));
    } catch (e) {
      const message = await why(e);
      if (current.current === file) setState((x) => ({ ...x, loading: false, error: message }));
    }
  }, [file, width]);
  useEffect(() => {
    current.current = file;
    setState({ pages: [], total: 0, loading: false, error: '' });
    load(1);
  }, [file, load]);
  return { ...state, more: () => load(state.pages.length + 1) };
}

function Footer({ view, s }) {
  return (
    <div className="flex items-center gap-2 px-2 pb-2">
      {view.loading && <span className={`inline-flex items-center gap-1.5 text-[12px] ${s.muted}`}><Loader2 className="w-3.5 h-3.5 animate-spin" />Drawing the pages…</span>}
      {view.error && <span className="text-[12px] font-semibold text-red-600">{view.error}</span>}
      {!view.loading && !view.error && view.pages.length < view.total && (
        <button type="button" className={s.btn} onClick={view.more}>Show more pages ({view.total - view.pages.length})</button>
      )}
    </div>
  );
}

const GRID = 'grid gap-2 p-2 grid-cols-[repeat(auto-fill,minmax(112px,1fr))] max-h-[430px] overflow-y-auto';

/** mode "pick": click pages in and out of `selected`. mode "turn": each click turns that page 90°. */
export function PagePicker({ file, mode, selected, turns, onSelect, onTurns, s }) {
  const view = usePages(file);
  const chosen = mode === 'pick' ? parseRanges(selected, view.total) : null;
  const click = (n) => {
    if (mode === 'pick') {
      const next = new Set(chosen);
      if (next.has(n)) next.delete(n); else next.add(n);
      onSelect(asRanges(next));
    } else if (mode === 'turn') {
      const next = { ...turns, [n]: ((turns[n] || 0) + 90) % 360 };
      if (!next[n]) delete next[n];
      onTurns(next);
    }
  };
  return (
    <div className={`border-t ${s.line}`}>
      <p className={`px-2 pt-2 text-[11.5px] ${s.muted}`}>
        {mode === 'pick' ? 'Click pages to choose them.' : mode === 'turn' ? 'Click a page to turn only that page. To turn them all, use “Turn” on the right.' : `${view.total || '…'} pages`}
      </p>
      <div className={GRID}>
        {view.pages.map((p) => (
          <button key={p.n} type="button" onClick={() => click(p.n)} aria-pressed={mode === 'pick' ? chosen.has(p.n) : undefined}
            className={`border p-1 ${s.line} ${mode === 'view' ? 'cursor-default' : 'cursor-pointer'}`} style={mode === 'pick' && chosen.has(p.n) ? { borderColor: NAVY, boxShadow: `0 0 0 2px ${NAVY}` } : undefined}>
            <span className="flex items-center justify-center h-[136px] overflow-hidden">
              <img src={p.image} alt={`Page ${p.n}`} className="max-w-full max-h-full transition-transform" style={{ transform: `rotate(${turns?.[p.n] || 0}deg)` }} />
            </span>
            <span className={`block text-[11px] font-semibold ${s.muted}`}>{p.n}{turns?.[p.n] ? ` · turned ${turns[p.n]}°` : ''}</span>
          </button>
        ))}
      </div>
      <Footer view={view} s={s} />
    </div>
  );
}

/** Organise pages: all pages of all files, in the order wanted. */
export function Organiser({ files, plan, onPlan, s }) {
  const [info, setInfo] = useState({ pictures: {}, loading: false, error: '' });
  const done = useRef(new Map());
  const dragged = useRef(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const pictures = {};
      const rows = [];
      setInfo((x) => ({ ...x, loading: true, error: '' }));
      try {
        for (let i = 0; i < files.length; i += 1) {
          const file = files[i];
          let got = done.current.get(file);
          if (!got) {
            got = [];
            let total = 1;
            while (got.length < total && got.length < 200) {
              const part = await fetchPages(file, got.length + 1, 48, 150);
              total = part.total;
              got.push(...part.pages);
              if (!part.pages.length) break;
            }
            if (total > 200) throw Object.assign(new Error(), { response: { data: { detail: `${file.name} has more than 200 pages. Split it first.` } } });
            done.current.set(file, got);
          }
          got.forEach((p) => { pictures[`${i}:${p.n}`] = p.image; rows.push({ id: `${i}:${p.n}:${file.name}`, file: i, page: p.n, rotate: 0 }); });
        }
        if (!live) return;
        setInfo({ pictures, loading: false, error: '' });
        onPlan(rows);
      } catch (e) {
        const message = await why(e);
        if (live) setInfo({ pictures: {}, loading: false, error: message });
      }
    })();
    return () => { live = false; };
  }, [files]); // eslint-disable-line react-hooks/exhaustive-deps

  const move = (from, to) => {
    if (to < 0 || to >= plan.length || from === to) return;
    const next = [...plan];
    const [row] = next.splice(from, 1);
    next.splice(to, 0, row);
    onPlan(next);
  };
  const change = (i, patch) => onPlan(plan.map((row, j) => (j === i ? { ...row, ...patch } : row)));

  return (
    <div className={`border-t ${s.line}`}>
      <div className="flex flex-wrap items-center gap-2 px-2 pt-2">
        <span className={`text-[11.5px] mr-auto ${s.muted}`}>Drag a page, or use its arrows. {plan.length} pages in the new file.</span>
        <button type="button" className={s.btn} disabled={!plan.length} onClick={() => onPlan([...plan, { id: `blank-${plan.length}-${Math.random()}`, blank: true, rotate: 0 }])}>
          <FilePlus2 className="w-3.5 h-3.5" />Add blank page
        </button>
      </div>
      <div className={GRID}>
        {plan.map((row, i) => (
          <div key={row.id} draggable onDragStart={() => { dragged.current = i; }} onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); e.stopPropagation(); if (dragged.current !== null) move(dragged.current, i); dragged.current = null; }}
            className={`border p-1 cursor-move ${s.line}`}>
            <span className="flex items-center justify-center h-[136px] overflow-hidden">
              {row.blank ? <span className={`w-[92px] h-[130px] border border-dashed flex items-center justify-center text-[11px] ${s.line} ${s.muted}`}>Blank</span>
                : <img src={info.pictures[`${row.file}:${row.page}`]} alt={`Page ${row.page}`} draggable={false} className="max-w-full max-h-full" style={{ transform: `rotate(${row.rotate}deg)` }} />}
            </span>
            <span className={`block truncate text-[10.5px] text-center ${s.muted}`}>{row.blank ? 'Blank page' : `${files.length > 1 ? `File ${row.file + 1}, ` : ''}page ${row.page}`}</span>
            <span className="flex justify-between">
              <button type="button" className="p-0.5 disabled:opacity-30" aria-label="Move earlier" disabled={!i} onClick={() => move(i, i - 1)}><ArrowLeft className="w-3.5 h-3.5" /></button>
              <button type="button" className="p-0.5" aria-label="Turn page" onClick={() => change(i, { rotate: (row.rotate + 90) % 360 })}><RotateCw className="w-3.5 h-3.5" /></button>
              <button type="button" className="p-0.5" aria-label="Remove page" onClick={() => onPlan(plan.filter((_, j) => j !== i))}><X className="w-3.5 h-3.5" /></button>
              <button type="button" className="p-0.5 disabled:opacity-30" aria-label="Move later" disabled={i === plan.length - 1} onClick={() => move(i, i + 1)}><ArrowRight className="w-3.5 h-3.5" /></button>
            </span>
          </div>
        ))}
      </div>
      {info.loading && <p className={`flex items-center gap-1.5 px-2 pb-2 text-[12px] ${s.muted}`}><Loader2 className="w-3.5 h-3.5 animate-spin" />Drawing the pages…</p>}
      {info.error && <p className="px-2 pb-2 text-[12px] font-semibold text-red-600">{info.error}</p>}
    </div>
  );
}
