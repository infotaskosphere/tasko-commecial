// A section of the panel beside the page that opens and closes, as the annual filing panel's do. What is typed inside
// stays while it is closed.
import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';

export default function Fold({ title, start = false, children }) {
  const [open, setOpen] = useState(start);
  return (
    <section className="border border-slate-200 dark:border-slate-700">
      <button type="button" aria-expanded={open} onClick={() => setOpen((x) => !x)} className="w-full flex items-center gap-1.5 px-2 py-1.5 text-left bg-slate-50 dark:bg-slate-800">
        {open ? <ChevronDown className="w-3.5 h-3.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0" />}
        <span className="text-[11.5px] font-semibold text-slate-800 dark:text-slate-100">{title}</span>
      </button>
      <div className={open ? 'p-2 space-y-2.5' : 'hidden'}>{children}</div>
    </section>
  );
}
