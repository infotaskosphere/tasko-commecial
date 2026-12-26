// What the proofreading found. Anything "to correct" stops the print or download; "to check" can be passed.
import React, { useEffect } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { NAVY, styles } from './ui';

export default function ProofPopup({ findings, action, onFix, onContinue, isDark }) {
  const s = styles(isDark);
  const blocked = findings.some((f) => f.level === 'fix');
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onFix(); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [onFix]);
  const groups = [['fix', 'To correct', 'border-red-300 bg-red-50 text-red-800'], ['check', 'To check', 'border-amber-300 bg-amber-50 text-amber-900']];
  return createPortal(
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/50 p-3">
      <div role="dialog" aria-modal="true" aria-label="Proofreading" className={`w-full max-w-[640px] max-h-[86vh] flex flex-col border ${s.card}`}>
        <div className="flex items-center justify-between px-3 py-2 text-white" style={{ background: NAVY }}>
          <span className="text-[13px] font-semibold">Proofreading: {findings.length} point{findings.length > 1 ? 's' : ''} before {action}</span>
          <button type="button" onClick={onFix} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="flex-1 min-h-0 overflow-auto p-3 space-y-3">
          {groups.map(([level, title, tone]) => {
            const list = findings.filter((f) => f.level === level);
            return list.length ? (
              <div key={level}>
                <p className={`text-[11.5px] font-semibold mb-1 ${s.muted}`}>{title} ({list.length})</p>
                <div className="space-y-1">
                  {list.map((f, i) => (
                    <div key={i} className={`border px-2.5 py-1.5 text-[12px] ${tone}`}>{f.where ? <b>{f.where}: </b> : null}{f.text}</div>
                  ))}
                </div>
              </div>
            ) : null;
          })}
          <p className={`text-[11px] ${s.muted}`}>{blocked ? `Correct the points listed under “To correct” first; ${action} opens once they are cleared. ` : ''}This compares your details and pages. It does not check grammar or give a legal opinion.</p>
        </div>
        <div className={`flex justify-end gap-2 p-2 border-t ${s.line}`}>
          {!blocked && <button type="button" className={s.btn} onClick={onContinue}>{action === 'printing' ? 'Print anyway' : 'Download anyway'}</button>}
          <button type="button" autoFocus className={s.primary} style={{ background: NAVY }} onClick={onFix}>Go back and correct</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
