/* Long lists are drawn a batch at a time (more appear as you scroll): hundreds of rows at once froze the page. */
import React, { useCallback, useEffect, useRef, useState } from 'react';

function ShowMore({ left, onMore, inTable }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    // observed again after every batch, so it keeps going while the end of the list is on screen
    const io = new IntersectionObserver((entries) => { if (entries[0].isIntersecting) { io.disconnect(); onMore(); } });
    io.observe(el);
    return () => io.disconnect();
  }, [left, onMore]);
  const button = (
    <button type="button" ref={ref} onClick={onMore} className="col-span-full w-full py-3 text-xs font-semibold text-slate-500 hover:text-slate-700">
      Show more ({left} left)
    </button>
  );
  // as wide as the table: a larger colSpan would add columns and squash the others
  const span = (cell) => { const head = cell?.closest('table')?.rows[0]; if (head) cell.colSpan = head.cells.length; };
  return inTable ? <tr><td ref={span}>{button}</td></tr> : button;
}

/** `children` receives the rows to draw. A change of `resetKey` (search, filter) starts again from the top. */
export default function Batched({ items, size = 40, resetKey = '', inTable = false, children }) {
  const [state, setState] = useState({ key: resetKey, shown: size });
  const shown = state.key === resetKey ? state.shown : size;
  const more = useCallback(() => {
    setState((s) => ({ key: resetKey, shown: (s.key === resetKey ? s.shown : size) + size }));
  }, [resetKey, size]);
  return (
    <>
      {children(items.length > shown ? items.slice(0, shown) : items)}
      {items.length > shown && <ShowMore left={items.length - shown} onMore={more} inTable={inTable} />}
    </>
  );
}
