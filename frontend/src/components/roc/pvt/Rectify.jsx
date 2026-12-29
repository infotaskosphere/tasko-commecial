// "Rectification of documents": the documents read for this company, each with × to take it out and + to add the
// correct one. "Proceed" reads them again and changes only what the correction changes.
import React, { useState } from 'react';
import { ArrowRight, Loader2, Plus, Undo2, X } from 'lucide-react';
import { paperId, toRead } from './rectify';
import { NAVY, styles } from './ui';

/** `slots`: the upload cards; `entries`: the documents read, with the file where it is still to hand. */
export default function Rectify({ slots, entries, needs, onProceed, reading, progress, error, isDark }) {
  const s = styles(isDark);
  const [removed, setRemoved] = useState([]);
  const [added, setAdded] = useState({});
  const out = new Set(removed);
  const adding = Object.values(added).some((list) => list.length);
  const changed = removed.length > 0 || adding;
  // some cards read only together with the master data or the audit report
  const short = needs && changed && needs(toRead(entries, removed, added));
  const sideRemoved = removed.some((id) => ['kyc', 'other'].includes(id.split('|')[0]));

  const add = (slot, picked) => {
    if (!picked.length) return;
    // a card that takes one file: the new one replaces what is there
    if (slot.single) setRemoved((x) => [...new Set([...x, ...entries.filter((e) => e.kind === slot.key).map((e) => paperId(e.kind, e))])]);
    setAdded((x) => {
      const had = slot.single ? [] : x[slot.key] || [];
      const more = picked.filter((f) => !had.some((o) => o.name === f.name && o.size === f.size));
      return { ...x, [slot.key]: slot.single ? picked.slice(0, 1) : [...had, ...more] };
    });
  };
  const plus = (slot, about) => (
    <label className={`${s.btn} !h-7 !px-1.5 cursor-pointer ${reading ? 'opacity-50 pointer-events-none' : ''}`} title={`Add the correct ${slot.title.toLowerCase()}`}>
      <Plus className="w-3.5 h-3.5" />
      <input type="file" className="hidden" multiple={!slot.single} accept={slot.accept} aria-label={`Add the correct ${about}`} disabled={reading}
        onChange={(e) => { add(slot, Array.from(e.target.files || [])); e.target.value = ''; }} />
    </label>
  );

  if (!entries.length) {
    return (
      <div className={`border ${s.card} p-4 text-[12.5px] ${s.text}`}>
        No document is listed for this company and year. Upload them under <b>1. Upload documents</b>; after that, any one of them can be replaced here.
      </div>
    );
  }
  return (
    <div className={`border ${s.card} p-3 space-y-2.5`} data-testid="rectify">
      <p className={`text-[12px] ${s.muted}`}>Press <b>×</b> on a wrong document and <b>+</b> to add the correct one, then <b>Proceed</b>. Only what the new document changes is updated; what you typed by hand stays.</p>
      <table className="w-full text-[12px] table-fixed">
        <colgroup><col style={{ width: '30%' }} /><col /><col style={{ width: 84 }} /></colgroup>
        <tbody>
          {slots.map((slot) => {
            const had = entries.filter((e) => e.kind === slot.key);
            const fresh = added[slot.key] || [];
            const lines = [
              ...had.map((e) => {
                const id = paperId(e.kind, e);
                const gone = out.has(id);
                return (
                  <tr key={id} className={`border-t ${s.line} ${s.text}`}>
                    <td className="px-2 py-1 font-semibold align-top">{slot.title}</td>
                    <td className="px-2 py-1 [overflow-wrap:anywhere]">
                      <span className={gone ? 'line-through text-red-700' : ''}>{e.name}</span>
                      {!e.file && !gone && <span className={`block text-[11px] ${s.muted}`}>Not kept on this computer. It is not read again unless you add it.</span>}
                    </td>
                    <td className="px-2 py-1">
                      <div className="flex gap-1 justify-end">
                        <button type="button" className={`${s.btn} !h-7 !px-1.5`} disabled={reading} aria-label={gone ? `Keep ${e.name}` : `Remove ${e.name}`} title={gone ? 'Keep this document' : 'Remove this document'}
                          onClick={() => setRemoved((x) => (gone ? x.filter((y) => y !== id) : [...x, id]))}>{gone ? <Undo2 className="w-3.5 h-3.5" /> : <X className="w-3.5 h-3.5" />}</button>
                        {plus(slot, `document for ${e.name}`)}
                      </div>
                    </td>
                  </tr>
                );
              }),
              ...fresh.map((f) => (
                <tr key={`new-${slot.key}-${f.name}-${f.size}`} className={`border-t ${s.line} ${s.text}`}>
                  <td className="px-2 py-1 font-semibold align-top">{slot.title}</td>
                  <td className="px-2 py-1 [overflow-wrap:anywhere]"><span className="px-1 mr-1 text-[10px] font-bold border border-emerald-600 text-emerald-700">NEW</span>{f.name}</td>
                  <td className="px-2 py-1 text-right">
                    <button type="button" className={`${s.btn} !h-7 !px-1.5`} disabled={reading} aria-label={`Do not add ${f.name}`}
                      onClick={() => setAdded((x) => ({ ...x, [slot.key]: x[slot.key].filter((o) => o !== f) }))}><X className="w-3.5 h-3.5" /></button>
                  </td>
                </tr>
              )),
            ];
            if (lines.length) return <React.Fragment key={slot.key}>{lines}</React.Fragment>;
            return (
              <tr key={slot.key} className={`border-t ${s.line} ${s.muted}`}>
                <td className="px-2 py-1 font-semibold">{slot.title}</td>
                <td className="px-2 py-1">Nothing uploaded</td>
                <td className="px-2 py-1 text-right">{plus(slot, slot.title.toLowerCase())}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {sideRemoved && <p className={`text-[11.5px] ${s.muted}`}>Details that came from a KYC card or an old form stay in the form. Add the correct document with + to replace them, or change them there.</p>}
      {short && <div className="border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]">{short}</div>}
      {error && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[12px]">{error}</div>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {reading && <span className={`inline-flex items-center gap-1.5 text-[12px] mr-auto ${s.muted}`} role="status"><Loader2 className="w-4 h-4 animate-spin" />{progress || 'Reading…'} A long scanned report can take several minutes.</span>}
        <button type="button" className={s.primary} style={{ background: NAVY }} disabled={reading || !changed || !!short}
          onClick={() => onProceed(removed, added)}>Proceed<ArrowRight className="w-3.5 h-3.5" /></button>
      </div>
    </div>
  );
}

/** Shown after a rectification: what the corrected documents changed. */
export function Rectified({ summary, onClose, isDark }) {
  const s = styles(isDark);
  const { changed, pages } = summary;
  return (
    <div role="status" data-testid="rectified" className={`border border-emerald-600 ${s.card} px-2.5 py-2 text-[12px] ${s.text}`}>
      <div className="flex items-start gap-2">
        <p className="mr-auto font-semibold">{changed.length ? `Documents read again: ${changed.length} detail${changed.length > 1 ? 's' : ''} updated. Everything else is as it was.` : 'Documents read again. Nothing in your details needed to change.'}</p>
        <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
      </div>
      {changed.length > 0 && (
        <ul className="mt-1 max-h-[132px] overflow-auto space-y-0.5">
          {changed.map((c, i) => (
            <li key={i} className="[overflow-wrap:anywhere]"><b>{c.what}</b>: {c.from ? `${c.from} → ` : ''}{c.to || 'cleared'}</li>
          ))}
        </ul>
      )}
      {pages > 0 && <p className="mt-1 text-amber-700">{pages === 1 ? 'One page you edited by hand keeps your text.' : `${pages} pages you edited by hand keep your text.`} Open it and press “Use the details again” to bring in the new details.</p>}
    </div>
  );
}
