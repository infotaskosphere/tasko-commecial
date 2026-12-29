// What the proofreading found. Anything "to correct" stops the print or download unless the person chooses to go
// ahead anyway and confirms it; the file then has the wrong entries and blanks highlighted yellow.
// A point can be clicked: it either opens the boxes that settle it here, or goes to the spot on the page.
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, X } from 'lucide-react';
import { FIGURE_LABELS } from '../AnnualDocsTab';
import { amount, profitOf } from './proofFix';
import { NAVY, styles } from './ui';

const HERE = ['figures', 'meeting', 'field', 'detail', 'auditor', 'addresses'];       // settled inside the pop-up
const ELSEWHERE = ['section', 'related'];                                            // opened on the screen behind
const rupees = (n) => `${n < 0 ? 'a loss' : 'a profit'} of Rs. ${Math.abs(n).toLocaleString('en-IN')}`;

function Fix({ fix, form, s, onSave, onShow }) {
  const [values, setValues] = useState(() => {
    if (fix.kind === 'figures') {
      const have = (fix.year === 'previous' ? form.previous : form.figures) || {};
      return Object.fromEntries(FIGURE_LABELS.map(([k]) => [k, have[k] ?? '']));
    }
    if (fix.kind === 'meeting') return { date: fix.suggest || fix.value };
    if (fix.kind === 'detail') return { value: form.details?.[fix.name] || '' };
    if (fix.kind === 'auditor') return { value: form.auditor?.[fix.name] || '' };
    if (fix.kind === 'field') return { value: form[fix.name] || '' };
    return {};
  });
  const box = (key, label, extra = {}) => (
    <label key={key} className="block min-w-0">
      <span className={`block text-[11px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input className={s.input} value={values[key] ?? ''} onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))} {...extra} />
    </label>
  );
  const save = (v = values) => onSave(v);
  const worked = fix.kind === 'figures' ? profitOf(values) : 0;
  const agrees = fix.kind === 'figures' && Math.abs(worked - fix.printed) <= fix.slack;
  const missing = fix.kind === 'addresses' ? (form.members || []).map((m, i) => [m, i]).filter(([m]) => m.name && !m.address) : [];
  // only the figures that were changed go back, so the others stay exactly as they were
  const changed = () => Object.fromEntries(FIGURE_LABELS.map(([k]) => k)
    .filter((k) => String(values[k] ?? '') !== String((fix.year === 'previous' ? form.previous : form.figures)?.[k] ?? ''))
    .map((k) => [k, values[k]]));

  return (
    <form className={`border border-t-0 p-2.5 space-y-2 ${s.line} ${s.soft}`} onSubmit={(e) => { e.preventDefault(); save(fix.kind === 'figures' ? changed() : values); }}>
      {fix.kind === 'figures' && (
        <>
          {Object.entries(fix.suggest || {}).map(([k, v]) => (
            <button key={k} type="button" className={`${s.primary} !h-8`} style={{ background: '#15803d' }} onClick={() => save({ [k]: v })}>
              Use {v} as {FIGURE_LABELS.find(([f]) => f === k)?.[1].toLowerCase()} ({amount(v) < 0 ? 'a credit' : 'a charge'})
            </button>
          ))}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">{FIGURE_LABELS.map(([k, label]) => box(k, label, { inputMode: 'decimal' }))}</div>
          <p className={`text-[11.5px] font-semibold ${agrees ? 'text-emerald-700' : 'text-red-600'}`} aria-live="polite">
            Works out {rupees(worked)}. The audited accounts show {rupees(fix.printed)}.
          </p>
        </>
      )}
      {fix.kind === 'meeting' && box('date', 'Board meeting date', { type: 'date', required: true })}
      {(fix.kind === 'field' || fix.kind === 'detail' || fix.kind === 'auditor') && box('value', fix.label, { type: fix.type || 'text' })}
      {fix.kind === 'addresses' && (missing.length
        ? <div className="space-y-1.5">{missing.map(([m, i]) => box(i, `Address of ${m.name}`))}</div>
        : <p className={`text-[11.5px] ${s.muted}`}>Every shareholder has an address now.</p>)}
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" className={s.primary} style={{ background: NAVY }}>Save and check again</button>
        {onShow && <button type="button" className={`text-[11.5px] font-semibold underline ${s.text}`} onClick={onShow}>Show on the page</button>}
      </div>
    </form>
  );
}

export default function ProofPopup({ findings, action, form, checking, onFix, onContinue, onShow, onApply, isDark }) {
  const s = styles(isDark);
  const [open, setOpen] = useState('');
  const [sure, setSure] = useState(false);                                           // asking before going ahead anyway
  const blocked = findings.some((f) => f.level === 'fix');
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onFix(); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [onFix]);
  const groups = [['fix', 'To correct', 'border-red-300 bg-red-50 text-red-800'], ['check', 'To check', 'border-amber-300 bg-amber-50 text-amber-900']];
  const printing = action === 'printing';
  const wrong = findings.filter((f) => f.level === 'fix').length;
  const verb = printing ? 'Print' : 'Download';

  const point = (f, tone) => {
    const here = !!onApply && !!form && HERE.includes(f.fix?.kind);
    const there = !!onShow && (!!f.doc || ELSEWHERE.includes(f.fix?.kind));
    const words = <span className="min-w-0 mr-auto text-left">{f.where ? <b>{f.where}: </b> : null}{f.text}</span>;
    if (!here && !there) return <div key={f.text + f.where} className={`border px-2.5 py-1.5 text-[12px] ${tone}`}>{words}</div>;
    const id = `${f.where}|${f.text}`;
    return (
      <div key={id}>
        <button type="button" aria-expanded={here ? open === id : undefined} disabled={checking}
          onClick={() => (here ? setOpen(open === id ? '' : id) : onShow(f))}
          className={`w-full flex items-center gap-2 border px-2.5 py-1.5 text-[12px] hover:brightness-95 ${tone}`}>
          {words}
          <span className="shrink-0 flex items-center gap-0.5 text-[11px] font-bold underline">
            {here ? 'Correct' : 'Show'}
            {here && open === id ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </span>
        </button>
        {here && open === id && <Fix fix={f.fix} form={form} s={s} onSave={(values) => { setOpen(''); onApply(f, values); }} onShow={there ? () => onShow(f) : null} />}
      </div>
    );
  };

  return createPortal(
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/50 p-3">
      <div role="dialog" aria-modal="true" aria-label="Proofreading" className={`w-full max-w-[680px] max-h-[86vh] flex flex-col border ${s.card}`}>
        <div className="flex items-center justify-between px-3 py-2 text-white" style={{ background: NAVY }}>
          <span className="flex items-center gap-1.5 text-[13px] font-semibold">
            {checking && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {checking ? 'Checking again…' : findings.length ? `Proofreading: ${findings.length} point${findings.length > 1 ? 's' : ''} before ${action}` : 'Proofreading: all clear'}
          </span>
          <button type="button" onClick={onFix} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="flex-1 min-h-0 overflow-auto p-3 space-y-3">
          {!findings.length && <p className={`flex items-center gap-2 text-[13px] font-semibold ${s.text}`}><CheckCircle2 className="w-5 h-5 text-emerald-600" />Every point is cleared.</p>}
          {groups.map(([level, title, tone]) => {
            const list = findings.filter((f) => f.level === level);
            return list.length ? (
              <div key={level}>
                <p className={`text-[11.5px] font-semibold mb-1 ${s.muted}`}>{title} ({list.length})</p>
                <div className="space-y-1">{list.map((f) => point(f, tone))}</div>
              </div>
            ) : null;
          })}
          {findings.length > 0 && <p className={`text-[11px] ${s.muted}`}>{onShow ? 'Click a point to settle it. ' : ''}{blocked ? `Clear the points under “To correct”, or choose “${verb} anyway”. ` : ''}This compares your details and pages. It does not check grammar or give a legal opinion.</p>}
        </div>
        {sure && findings.length ? (
          <div role="alertdialog" aria-label={`Confirm ${verb.toLowerCase()} anyway`} className="p-3 border-t-2 bg-blue-50 text-slate-900 space-y-2" style={{ borderColor: NAVY }}>
            <p className="text-[13px] font-semibold">{verb} with {findings.length} point{findings.length > 1 ? 's' : ''} still open?</p>
            <p className="text-[12px]">
              {wrong ? `${wrong} of them ${wrong > 1 ? 'are' : 'is'} wrong or missing. ` : ''}
              Blanks{wrong ? ' and wrong entries' : ''} will be highlighted in yellow in the {printing ? 'print' : 'file'}.{wrong ? ' Do not sign or file it until they are corrected.' : ''}
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <button type="button" autoFocus className={s.btn} onClick={() => setSure(false)}>No, go back</button>
              <button type="button" className={s.primary} style={{ background: NAVY }} onClick={() => { setSure(false); onContinue(); }}>Yes, {verb.toLowerCase()} anyway</button>
            </div>
          </div>
        ) : (
          <div className={`flex justify-end gap-2 p-2 border-t ${s.line}`}>
            {findings.length
              ? <button type="button" className={s.btn} disabled={checking} onClick={() => setSure(true)}>{verb} anyway</button>
              : <button type="button" className={s.primary} style={{ background: '#15803d' }} disabled={checking} onClick={onContinue}>{verb} now</button>}
            <button type="button" autoFocus className={findings.length ? s.primary : s.btn} style={findings.length ? { background: NAVY } : undefined} onClick={onFix}>{findings.length ? 'Go back' : 'Close'}</button>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
