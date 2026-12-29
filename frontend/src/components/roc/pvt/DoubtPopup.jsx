// Asked when the reader is not sure: the scrap of the page it read, why it doubts it, and what it could be.
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { ExternalLink, X } from 'lucide-react';
import { NAVY, isFigure, money, styles } from './ui';

/** ICAI gives no open interface to check a UDIN, so the person checks it on ICAI's own page. */
export const VerifyUdin = () => (
  <a href="https://udin.icai.org/" target="_blank" rel="noreferrer" className="underline whitespace-nowrap ml-1">Verify on ICAI portal</a>
);

export default function DoubtPopup({ doubts, start, values, unit, onAnswer, onClose, onOpenPage, isDark }) {
  const s = styles(isDark);
  const [at, setAt] = useState(start || 0);
  const d = doubts[at];
  const [pick, setPick] = useState('');
  const [typed, setTyped] = useState('');

  useEffect(() => {
    if (!d) return;
    const saved = String(values[d.key] ?? '');
    const known = d.options.some((o) => String(o.value) === saved);
    setPick(known ? saved : '');
    setTyped(known ? '' : saved);
  }, [at]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!d) return null;
  const answer = typed.trim() || pick;
  const wrong = d.money && !isFigure(answer);
  const confirm = () => {
    if (wrong) return;
    onAnswer(d.key, answer);
    const next = doubts.findIndex((x, i) => i > at && String(values[x.key] ?? '').trim() === '');
    if (next >= 0) setAt(next);
    else if (at < doubts.length - 1) setAt(at + 1);
    else onClose();
  };
  const show = (v) => (d.money ? money(v) : String(v));

  return createPortal(
    <div className="fixed inset-0 z-[1200] bg-slate-900/60 flex items-center justify-center p-3" role="dialog" aria-modal="true" aria-label="Please check this detail">
      <div className={`w-full max-w-[560px] max-h-[92vh] flex flex-col border shadow-xl ${s.card}`}>
        <div className="flex items-center justify-between gap-2 px-3 h-10 text-white" style={{ background: NAVY }}>
          <span className="text-[13px] font-semibold">{d.money ? 'Please check this figure' : 'Please check this detail'}</span>
          <span className="ml-auto text-[11.5px] opacity-80">{at + 1} of {doubts.length}</span>
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="p-3 space-y-2.5 overflow-y-auto">
          <div>
            <p className={`text-[14px] font-semibold ${s.text}`}>{d.label}</p>
            {(d.file || d.money) && <p className={`text-[11.5px] ${s.muted}`}>{[d.file && `${d.file}, page ${d.page}`, d.money && `₹ in ${String(unit || 'rupees').toLowerCase()}`].filter(Boolean).join(' · ')}</p>}
            {d.key === 'udin' && <p className={`text-[11.5px] ${s.muted}`}><VerifyUdin /></p>}
          </div>
          {d.crop && <div className={`border ${s.line} bg-white p-1`}><img src={`data:image/png;base64,${d.crop}`} alt={`The part of the page where ${d.label} was read`} className="w-full h-auto" /></div>}
          <p className="text-[12px] border border-red-300 bg-red-50 text-red-800 px-2.5 py-1.5">{d.reason}</p>
          <div className="space-y-1">
            {d.options.map((o, i) => (
              <label key={i} className={`flex items-center gap-2 border px-2.5 py-1.5 text-[12.5px] cursor-pointer ${s.line} ${s.text}`}>
                <input type="radio" name="doubt" checked={!typed.trim() && pick === String(o.value)} onChange={() => { setPick(String(o.value)); setTyped(''); }} />
                <b className="break-all">{show(o.value)}</b><span className={s.muted}>— {o.why}</span>
              </label>
            ))}
            <input className={s.input} value={typed} placeholder="Type the correct value" aria-label="Type the correct value"
              onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && answer) confirm(); }} />
            {wrong && <p className="text-[11.5px] text-red-700">Type the number only, without words.</p>}
          </div>
        </div>
        <div className={`flex flex-wrap items-center gap-2 p-2.5 border-t ${s.line}`}>
          {d.page ? <button type="button" className={s.btn} onClick={() => onOpenPage(d.file_kind, d.page)}><ExternalLink className="w-3.5 h-3.5" />Open full page</button> : null}
          <button type="button" className={`${s.btn} ml-auto`} onClick={() => (at < doubts.length - 1 ? setAt(at + 1) : onClose())}>Ask me later</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!answer || wrong} onClick={confirm}>Confirm and next</button>
        </div>
        <p className={`px-2.5 pb-2 text-[11px] ${s.muted}`}>Documents can be made only after every doubtful value is confirmed.</p>
      </div>
    </div>,
    document.body,
  );
}
