// OnOffToggle.jsx — a clear two-button On | Off choice.
//
// The app draws every corner square (square-corners.css overrides even inline styles), so a round "switch" shows as a
// plain rectangle there. Two labelled buttons read correctly in a square design and are easy to use on a touch screen.
import React from 'react';
import { cn } from '@/lib/utils';

export default function OnOffToggle({ on, onChange, label, onText = 'On', offText = 'Off', className }) {
  return (
    <div role="group" aria-label={label} className={cn('inline-flex flex-none border border-slate-300 bg-white text-xs font-bold', className)}>
      <button
        type="button"
        aria-pressed={!!on}
        onClick={() => onChange(true)}
        className={cn('px-3 py-1.5 transition-colors', on ? 'bg-[#0D3B66] text-white' : 'text-slate-500 hover:bg-slate-50')}
      >
        {onText}
      </button>
      <button
        type="button"
        aria-pressed={!on}
        onClick={() => onChange(false)}
        className={cn('border-l border-slate-300 px-3 py-1.5 transition-colors', !on ? 'bg-slate-600 text-white' : 'text-slate-500 hover:bg-slate-50')}
      >
        {offText}
      </button>
    </div>
  );
}
