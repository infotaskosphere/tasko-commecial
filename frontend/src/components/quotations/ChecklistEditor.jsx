// ChecklistEditor.jsx — the "Document Checklist" card in the quotation form (step 3).
//
// Shows the documents the client has to provide for the chosen service. The user can untick a document, rename it,
// add their own and reset to the standard list. Only this quotation changes; the standard list is never touched.
//
// The editor keeps a list of rows (the form owns it, so it survives going back and forth between steps):
//   { id, text, include, kind: 'standard' | 'added', original }
// rowsToSave() turns the rows into what the API stores.
import React, { useState } from 'react';
import { scrollShadow } from '@/lib/scrollShadow';
import { FileCheck, Plus, Trash2, RotateCcw } from 'lucide-react';
import { cn } from '@/lib/utils';
import OnOffToggle from '@/components/ui/OnOffToggle';

let counter = 0;
const newId = () => `doc-${Date.now().toString(36)}-${(counter += 1)}-${Math.random().toString(36).slice(2, 6)}`;
const clean = (v) => String(v == null ? '' : v).trim();
const same = (a, b) => clean(a).toLowerCase() === clean(b).toLowerCase();

/** Rows for a quotation that has not been edited: the service's standard documents, all ticked. */
export function standardRows(standard) {
  return (standard || []).map((text) => ({ id: newId(), text, original: text, include: true, kind: 'standard' }));
}

/**
 * Rows for an existing quotation.
 * saved = { customised, items, extras }. A quotation that was never edited shows the standard list plus its old extras;
 * an edited one shows exactly what was saved, and the standard documents it left out stay in the list, unticked.
 */
export function buildRows(standard, saved) {
  const std = (standard || []).map((t) => clean(t)).filter(Boolean);
  const { customised, items, extras } = saved || {};
  if (!customised) {
    const rows = standardRows(std);
    (extras || []).map(clean).filter(Boolean).forEach((text) => {
      rows.push({ id: newId(), text, original: '', include: true, kind: 'added' });
    });
    return rows;
  }
  const kept = (items || []).map(clean).filter(Boolean);
  const rows = kept.map((text) => {
    const match = std.find((s) => s === text);
    return match
      ? { id: newId(), text, original: match, include: true, kind: 'standard' }
      : { id: newId(), text, original: '', include: true, kind: 'added' };
  });
  std.forEach((s) => {
    if (!rows.some((r) => r.kind === 'standard' && r.original === s)) {
      rows.push({ id: newId(), text: s, original: s, include: false, kind: 'standard' });
    }
  });
  return rows;
}

/** True when the list differs from the standard one: something unticked, renamed or added. */
export function rowsEdited(rows) {
  return (rows || []).some((r) => r.kind !== 'standard' || !r.include || clean(r.text) !== clean(r.original));
}

/**
 * What the API stores. An untouched list is saved as "not customised" so the server keeps using the service's
 * standard list; an edited one is saved exactly as it is (even when it is short or empty).
 */
export function rowsToSave(rows) {
  const customised = rowsEdited(rows);
  const items = (rows || []).filter((r) => r.include).map((r) => clean(r.text)).filter(Boolean);
  return { checklist_customised: customised, checklist_items: customised ? items : [], extra_checklist_items: [] };
}

/** The documents that will be printed, in order. */
export function includedDocuments(rows) {
  return (rows || []).filter((r) => r.include).map((r) => clean(r.text)).filter(Boolean);
}

export default function ChecklistEditor({ service, standard, rows, onRows, attach, onAttach, staleFor, className }) {
  const [draft, setDraft] = useState('');
  const [note, setNote] = useState('');
  const list = rows || [];
  const included = list.filter((r) => r.include).length;
  const edited = rowsEdited(list);

  const update = (id, patch) => onRows(list.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  const remove = (id) => onRows(list.filter((r) => r.id !== id));
  const setAll = (include) => onRows(list.map((r) => ({ ...r, include })));
  const reset = () => { setNote(''); onRows(standardRows(standard)); };

  const add = () => {
    const text = clean(draft);
    if (!text) return;
    if (list.some((r) => same(r.text, text))) {
      setNote('That document is already in the list.');
      return;
    }
    setNote('');
    onRows([...list, { id: newId(), text, original: '', include: true, kind: 'added' }]);
    setDraft('');
  };

  return (
    <div className={cn('flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-300 bg-white', className)}>
      {/* header */}
      <div className="flex flex-none flex-wrap items-center gap-x-3 gap-y-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
        <FileCheck className="h-4 w-4 flex-none text-blue-600" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold text-slate-800">Document Checklist</p>
          <p className="truncate text-[11px] text-slate-500">{service ? `For ${service}` : 'Choose a service in step 2'}</p>
        </div>
        <div className="flex flex-none items-center gap-2 text-xs font-semibold text-slate-600">
          Attach to quotation
          <OnOffToggle on={!!attach} onChange={onAttach} label="Attach document checklist to the quotation" onText="Yes" offText="No" />
        </div>
      </div>

      {attach ? (
        <>
          {/* tools */}
          <div className="flex flex-none flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 px-4 py-2 text-xs text-slate-500">
            <span><strong className="text-slate-700">{included}</strong> of {list.length} included</span>
            <button type="button" onClick={() => setAll(true)} className="font-semibold text-blue-600 hover:underline">Select all</button>
            <button type="button" onClick={() => setAll(false)} className="font-semibold text-blue-600 hover:underline">Clear</button>
            <button
              type="button"
              onClick={reset}
              disabled={!edited}
              className="ml-auto inline-flex items-center gap-1 font-semibold text-blue-600 hover:underline disabled:cursor-default disabled:text-slate-300 disabled:no-underline"
            >
              <RotateCcw className="h-3 w-3" />Reset to standard list
            </button>
          </div>

          {staleFor && (
            <p className="flex-none border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-[11px] text-amber-800">
              This list was edited for {staleFor}. Use “Reset to standard list” to load the {service || 'service'} documents instead.
            </p>
          )}

          {/* documents */}
          <div className="max-h-[min(48vh,380px)] min-h-[120px] overflow-y-auto" style={scrollShadow('#ffffff')} data-testid="qtn-checklist-list">
            {list.length === 0 && (
              <p className="px-4 py-6 text-center text-xs text-slate-400">No documents yet. Add the first one below.</p>
            )}
            {list.map((r, i) => (
              <div
                key={r.id}
                className={cn('flex items-center gap-2.5 border-b border-slate-100 px-4 py-1', !r.include && 'bg-slate-50/70')}
                data-testid="qtn-checklist-row"
              >
                <span className="w-5 flex-none text-right text-[11px] text-slate-400">{i + 1}</span>
                <input
                  type="checkbox"
                  checked={r.include}
                  onChange={(e) => update(r.id, { include: e.target.checked })}
                  aria-label={`Include ${r.text}`}
                  className="h-4 w-4 flex-none cursor-pointer rounded border-slate-400 accent-[#0D3B66]"
                />
                <input
                  value={r.text}
                  onChange={(e) => update(r.id, { text: e.target.value })}
                  onBlur={(e) => { if (!clean(e.target.value)) update(r.id, { text: r.original || '' }); }}
                  aria-label={`Document ${i + 1}`}
                  title="Click to rename"
                  className={cn(
                    'min-w-0 flex-1 truncate rounded-md border border-transparent bg-transparent px-1.5 py-1 text-[13px] outline-none',
                    'hover:border-slate-200 focus:border-blue-400 focus:bg-white',
                    r.include ? 'text-slate-800' : 'text-slate-400 line-through',
                  )}
                />
                {r.kind === 'standard' && clean(r.text) !== clean(r.original) && (
                  <>
                    <span className="flex-none rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">Edited</span>
                    <button type="button" title="Undo the rename" onClick={() => update(r.id, { text: r.original })} className="flex-none text-slate-400 hover:text-slate-700">
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
                {r.kind === 'added' && (
                  <>
                    <span className="flex-none rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">Added</span>
                    <button type="button" title="Remove this document" onClick={() => remove(r.id)} className="flex-none text-red-400 hover:text-red-600">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
              </div>
            ))}
          </div>

          {/* add */}
          <div className="flex-none border-t border-slate-200 bg-slate-50 px-4 py-2.5">
            <div className="flex gap-2">
              <input
                value={draft}
                onChange={(e) => { setDraft(e.target.value); setNote(''); }}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }}
                placeholder="Type a document name and press Enter"
                aria-label="New document name"
                className="h-9 min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 text-sm outline-none focus:border-blue-400"
              />
              <button
                type="button"
                onClick={add}
                disabled={!clean(draft)}
                className="inline-flex h-9 flex-none items-center gap-1 rounded-xl bg-[#0D3B66] px-3 text-sm font-semibold text-white disabled:opacity-40"
              >
                <Plus className="h-4 w-4" />Add document
              </button>
            </div>
            <p className={cn('mt-1.5 text-[11px]', note ? 'text-red-500' : 'text-slate-400')}>
              {note || 'Applies to this quotation only. The standard list is not changed.'}
            </p>
          </div>
        </>
      ) : (
        <div className="flex flex-1 items-center justify-center px-6 py-10 text-center text-xs text-slate-400">
          The document checklist is switched off, so it will not appear on the quotation, the PDF or the print.
        </div>
      )}
    </div>
  );
}
