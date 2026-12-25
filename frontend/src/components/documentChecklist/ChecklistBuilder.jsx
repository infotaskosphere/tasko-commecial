// ChecklistBuilder.jsx — the editor for one Document Checklist (LeadSense > Document Checklist > Edit / New Checklist).
//
// A checklist is groups (an optional heading) of documents. Each document has a name, optional details, an Optional
// switch and, when the client may choose between papers, a list of choices with "Needed: any one / any two".
// The component only edits the draft it is given (value) and reports every change (onChange); saving, restoring and
// cancelling are the page's job. Documents move up and down with the arrows and are removed with the bin.
import React from 'react';
import { ArrowDown, ArrowUp, Plus, Trash2, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { blankItem, blankSection } from '@/lib/documentChecklists';

const PICKS = ['Any one', 'Any two', 'Any three'];
const field = 'h-9 w-full border border-slate-300 bg-white px-2.5 text-[13px] text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-200';
const iconBtn = 'inline-flex h-8 w-8 flex-none items-center justify-center text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-30';
const label = 'mb-1 block text-[10px] font-bold uppercase tracking-wider text-slate-500';

const swap = (list, i, j) => {
  if (j < 0 || j >= list.length) return list;
  const next = [...list];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
};

export default function ChecklistBuilder({ value, onChange, categories = [] }) {
  const cl = value;
  const set = (patch) => onChange({ ...cl, ...patch });
  const setSection = (si, patch) => set({ sections: cl.sections.map((s, i) => (i === si ? { ...s, ...patch } : s)) });
  const setItem = (si, ii, patch) => setSection(si, { items: cl.sections[si].items.map((it, i) => (i === ii ? { ...it, ...patch } : it)) });

  let number = 0;
  return (
    <div className="space-y-4" data-testid="chk-builder">
      <div className="grid gap-3 md:grid-cols-[2fr_1.4fr_1fr]">
        <div>
          <label className={label} htmlFor="chk-name">Checklist name</label>
          <input id="chk-name" className={field} value={cl.name || ''} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. GST registration" data-testid="chk-name" />
        </div>
        <div>
          <label className={label} htmlFor="chk-short">Short name on document</label>
          <input id="chk-short" className={field} value={cl.short || ''} onChange={(e) => set({ short: e.target.value })} placeholder="Shown on the printed checklist (same as the name if empty)" data-testid="chk-short" />
        </div>
        <div>
          <label className={label} htmlFor="chk-category">Category</label>
          <input id="chk-category" list="chk-categories" className={field} value={cl.category || ''} onChange={(e) => set({ category: e.target.value })} placeholder="Pick or type" data-testid="chk-category" />
          <datalist id="chk-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
        </div>
      </div>

      {cl.sections.map((section, si) => (
        <div key={section._k} className="space-y-2 border border-slate-200 bg-slate-50/60 p-2.5" data-testid={`chk-group-${si}`}>
          <div className="flex items-center gap-2">
            <span className="w-[88px] flex-none text-[10px] font-bold uppercase tracking-wider text-slate-500">Group heading</span>
            <input className={field} value={section.title || ''} onChange={(e) => setSection(si, { title: e.target.value })}
              placeholder="No heading (single list)" data-testid={`chk-group-title-${si}`} />
            <button type="button" className={iconBtn} title="Move group up" aria-label="Move group up" disabled={si === 0}
              onClick={() => set({ sections: swap(cl.sections, si, si - 1) })}><ArrowUp className="h-4 w-4" /></button>
            <button type="button" className={iconBtn} title="Move group down" aria-label="Move group down" disabled={si === cl.sections.length - 1}
              onClick={() => set({ sections: swap(cl.sections, si, si + 1) })}><ArrowDown className="h-4 w-4" /></button>
            <button type="button" className={cn(iconBtn, 'text-red-500 hover:bg-red-50 hover:text-red-600')} title="Remove this group" aria-label="Remove this group"
              disabled={cl.sections.length === 1} onClick={() => set({ sections: cl.sections.filter((_, i) => i !== si) })}><Trash2 className="h-4 w-4" /></button>
          </div>

          {section.items.map((item, ii) => {
            number += 1;
            const options = item.options || [];
            return (
              <div key={item._k} className="border border-slate-200 bg-white p-2" data-testid={`chk-item-${si}-${ii}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="w-6 flex-none text-center text-xs font-bold text-slate-400">{number}</span>
                  <input className={cn(field, 'min-w-[200px] flex-[2] font-semibold')} value={item.text || ''} aria-label={`Document ${number}`}
                    onChange={(e) => setItem(si, ii, { text: e.target.value })} placeholder="Document name" data-testid={`chk-text-${si}-${ii}`} />
                  <input className={cn(field, 'min-w-[160px] flex-1')} value={item.note || ''} aria-label={`Details for document ${number}`}
                    onChange={(e) => setItem(si, ii, { note: e.target.value })} placeholder="Details (optional)" />
                  <label className="inline-flex flex-none cursor-pointer items-center gap-1.5 text-xs font-semibold text-slate-600">
                    <input type="checkbox" checked={!!item.optional} onChange={(e) => setItem(si, ii, { optional: e.target.checked })}
                      className="h-3.5 w-3.5" data-testid={`chk-optional-${si}-${ii}`} />Optional
                  </label>
                  <button type="button" className={iconBtn} title="Move up" aria-label={`Move document ${number} up`} disabled={ii === 0}
                    onClick={() => setSection(si, { items: swap(section.items, ii, ii - 1) })}><ArrowUp className="h-4 w-4" /></button>
                  <button type="button" className={iconBtn} title="Move down" aria-label={`Move document ${number} down`} disabled={ii === section.items.length - 1}
                    onClick={() => setSection(si, { items: swap(section.items, ii, ii + 1) })}><ArrowDown className="h-4 w-4" /></button>
                  <button type="button" className={cn(iconBtn, 'text-red-500 hover:bg-red-50 hover:text-red-600')} title="Remove this document" aria-label={`Remove document ${number}`}
                    onClick={() => setSection(si, { items: section.items.filter((_, i) => i !== ii) })} data-testid={`chk-remove-${si}-${ii}`}><Trash2 className="h-4 w-4" /></button>
                </div>

                {options.length > 0 && (
                  <div className="mt-2 space-y-1.5 pl-8">
                    {options.map((opt, oi) => (
                      <div key={oi} className="flex items-center gap-2">
                        <span className="h-1.5 w-1.5 flex-none bg-slate-400" />
                        <input className={field} value={opt} aria-label={`Choice ${oi + 1} of document ${number}`}
                          onChange={(e) => setItem(si, ii, { options: options.map((o, k) => (k === oi ? e.target.value : o)) })} placeholder="A choice, e.g. Aadhaar card" />
                        <button type="button" className={cn(iconBtn, 'h-7 w-7 text-red-500 hover:bg-red-50')} title="Remove this choice" aria-label="Remove this choice"
                          onClick={() => setItem(si, ii, { options: options.filter((_, k) => k !== oi), ...(options.length === 1 ? { pick: '' } : {}) })}><X className="h-3.5 w-3.5" /></button>
                      </div>
                    ))}
                  </div>
                )}
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 pl-8 text-xs">
                  <button type="button" className="inline-flex items-center gap-1 font-semibold text-blue-600 hover:underline"
                    onClick={() => setItem(si, ii, { options: [...options, ''] })} data-testid={`chk-add-choice-${si}-${ii}`}>
                    <Plus className="h-3.5 w-3.5" />{options.length ? 'Add a choice' : 'Add choices (the client picks from a list)'}
                  </button>
                  {options.length > 0 && (
                    <label className="inline-flex items-center gap-1.5 text-slate-600">Needed:
                      <select className="h-7 border border-slate-300 bg-white px-1.5 text-xs font-semibold" value={item.pick || ''}
                        onChange={(e) => setItem(si, ii, { pick: e.target.value })} aria-label={`How many choices are needed for document ${number}`}>
                        <option value="">All of them</option>
                        {PICKS.map((p) => <option key={p} value={p}>{p}</option>)}
                      </select>
                    </label>
                  )}
                </div>
              </div>
            );
          })}

          <button type="button" className="inline-flex items-center gap-1 px-1 py-1 text-xs font-bold text-blue-700 hover:underline"
            onClick={() => setSection(si, { items: [...section.items, blankItem()] })} data-testid={`chk-add-doc-${si}`}>
            <Plus className="h-3.5 w-3.5" />Add a document
          </button>
        </div>
      ))}

      <button type="button" className="inline-flex items-center gap-1.5 border border-dashed border-slate-400 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:border-blue-500 hover:text-blue-700"
        onClick={() => set({ sections: [...cl.sections, blankSection()] })} data-testid="chk-add-group">
        <Plus className="h-3.5 w-3.5" />Add a group (with its own heading)
      </button>

      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <label className={label} htmlFor="chk-note">Note at the bottom of the document</label>
          <textarea id="chk-note" rows={3} className={cn(field, 'h-auto py-2')} value={cl.note || ''} onChange={(e) => set({ note: e.target.value })}
            placeholder="Leave empty to use the standard note" />
        </div>
        <div>
          <label className={label} htmlFor="chk-extra">Extra points (one per line)</label>
          <textarea id="chk-extra" rows={3} className={cn(field, 'h-auto py-2')} value={(cl.notes || []).join('\n')}
            onChange={(e) => set({ notes: e.target.value.split('\n') })} placeholder="e.g. Recognition is issued in 2 to 7 working days" />
        </div>
      </div>
    </div>
  );
}
