// Asked for each related party transaction before Form AOC-2 is made: nothing about a contract is assumed.
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { NAVY, money, styles } from './ui';

const yesNo = (v) => (v === true ? 'yes' : v === false ? 'no' : '');

export default function RelatedPopup({ rows, start, approval, onSave, onClose, isDark }) {
  const s = styles(isDark);
  const [at, setAt] = useState(start);
  const [a, setA] = useState({});
  const [all, setAll] = useState(false);
  const r = rows[at];

  useEffect(() => {
    if (!r) return;
    const done = r.answered !== false;
    setA({ include: done ? yesNo(r.include !== false) : '', arms: done ? yesNo(r.arms_length !== false) : '',
      duration: r.duration || '', approval_date: r.approval_date || approval || '', advance: r.advance || '', terms: r.terms || '',
      justification: r.justification || '', special_resolution: r.special_resolution || '', cin: r.cin || '' });
    setAll(false);
  }, [at]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!r) return null;
  const put = (p) => setA((x) => ({ ...x, ...p }));
  const ready = a.include === 'no' || (a.include === 'yes' && a.arms && a.approval_date && (a.arms === 'yes' || String(a.justification || '').trim()));
  const alike = rows.filter((x, i) => i !== at && x.nature === r.nature && x.answered === false).length;

  const save = () => {
    const shared = { include: a.include === 'yes', arms_length: a.arms !== 'no', duration: a.duration, approval_date: a.approval_date,
      terms: a.terms, justification: a.justification, special_resolution: a.special_resolution, answered: true };
    const next = rows.map((x, i) => {
      if (i === at) return { ...x, ...shared, advance: a.advance, cin: a.cin };
      return all && x.nature === r.nature && x.answered === false ? { ...x, ...shared } : x;     // an advance is each party's own
    });
    onSave(next);
    const later = next.findIndex((x, i) => i > at && x.answered === false);
    const any = later >= 0 ? later : next.findIndex((x) => x.answered === false);
    if (any >= 0) setAt(any); else onClose();
  };

  const pick = (key, label) => (
    <fieldset className={`flex flex-wrap items-center gap-3 border px-2.5 py-1.5 text-[12.5px] ${s.line} ${s.text}`}>
      <span className="mr-auto font-semibold">{label}</span>
      {[['yes', 'Yes'], ['no', 'No']].map(([v, t]) => (
        <label key={v} className="flex items-center gap-1 cursor-pointer"><input type="radio" name={key} aria-label={`${label} ${t}`} checked={a[key] === v} onChange={() => put({ [key]: v })} />{t}</label>
      ))}
    </fieldset>
  );
  const text = (key, label, extra = {}) => (
    <label className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input className={s.input} value={a[key] ?? ''} onChange={(e) => put({ [key]: e.target.value })} {...extra} />
    </label>
  );

  return createPortal(
    <div className="fixed inset-0 z-[1000] bg-slate-900/60 flex items-center justify-center p-3" role="dialog" aria-modal="true" aria-label="Related party transaction">
      <div className={`w-full max-w-[560px] max-h-[92vh] flex flex-col border shadow-xl ${s.card}`}>
        <div className="flex items-center gap-2 px-3 h-10 shrink-0 text-white" style={{ background: NAVY }}>
          <span className="text-[13px] font-semibold">Contracts and arrangements (AOC-2)</span>
          <span className="ml-auto text-[11.5px] opacity-80">{at + 1} of {rows.length}</span>
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="p-3 space-y-2 overflow-y-auto">
          <div>
            <p className={`text-[14px] font-semibold ${s.text}`}>{r.party || 'Related party'} <span className={`text-[12px] font-normal ${s.muted}`}>{r.relation}</span></p>
            <p className={`text-[12.5px] ${s.text}`}>{r.nature}{r.amount ? `: Rs. ${money(r.amount)}` : ''}</p>
            {r.unsure && <p className="text-[12px] font-semibold text-red-600">Check this amount against the page: the scan was not clear.</p>}
            {r.why && <p className={`text-[12px] ${s.muted}`}>Section 188 does not cover {r.why}, so this is left out of AOC-2 unless you choose Yes.</p>}
          </div>
          {pick('include', 'Show this in Form AOC-2?')}
          {a.include === 'yes' && (
            <>
              {pick('arms', 'Is it at arm’s length?')}
              <div className="grid grid-cols-2 gap-2">
                {text('duration', 'Duration', { placeholder: 'e.g. 01/04/2025 to 31/03/2026' })}
                {text('approval_date', 'Board approved it on', { type: 'date' })}
              </div>
              <div className="grid grid-cols-2 gap-2">
                {text('terms', 'Salient terms', { placeholder: 'Optional' })}
                {text('advance', 'Advance paid, if any')}
              </div>
              {text('cin', 'CIN / LLPIN / PAN of the party', { placeholder: 'For the AOC-2 form' })}
              {a.arms === 'no' && (
                <>
                  {text('justification', 'Why was it entered into? (justification)')}
                  {text('special_resolution', 'Special resolution passed on', { type: 'date' })}
                </>
              )}
            </>
          )}
          {alike > 0 && (
            <label className={`flex items-center gap-1.5 text-[12px] ${s.text}`}>
              <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
              Use these answers for the other {alike} “{r.nature}” entr{alike > 1 ? 'ies' : 'y'} too
            </label>
          )}
        </div>
        <div className={`flex gap-2 p-2.5 border-t shrink-0 ${s.line}`}>
          <button type="button" className={`${s.btn} ml-auto`} onClick={() => (at < rows.length - 1 ? setAt(at + 1) : onClose())}>Ask me later</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!ready} onClick={save}>Save and next</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
