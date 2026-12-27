// A workflow: tools run one after another on the same files. Named workflows are remembered in this browser.
import React, { useState } from 'react';
import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react';
import Settings, { defaults } from './Settings';
import { TOOLS } from './tools';

export const STEP_TOOLS = ['merge', 'compress', 'ocr', 'repair', 'rotate', 'numbers', 'watermark', 'remove', 'extract', 'unlock', 'pdfa', 'protect'];
const KEY = 'docmatic-workflows';
const name = (k) => TOOLS.find((t) => t.key === k)?.name || k;
const read = () => { try { return JSON.parse(window.localStorage.getItem(KEY)) || {}; } catch { return {}; } };
let n = 0;
export const newStep = (tool) => { n += 1; return { id: n, tool, values: defaults(tool) }; };

export default function Steps({ steps, onSteps, s }) {
  const [saved, setSaved] = useState(read);
  const [title, setTitle] = useState('');
  const keep = (next) => { setSaved(next); try { window.localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* not remembered */ } };
  const move = (i, by) => { const next = [...steps]; const [x] = next.splice(i, 1); next.splice(i + by, 0, x); onSteps(next); };
  // passwords are never remembered
  const save = () => keep({ ...saved, [title.trim()]: steps.map((x) => ({ tool: x.tool, values: { ...x.values, password: '', again: '', image: null } })) });

  return (
    <div className={`border-t p-2 space-y-2 ${s.line}`}>
      {!!Object.keys(saved).length && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className={`text-[11.5px] font-semibold ${s.muted}`}>Saved:</span>
          {Object.keys(saved).map((k) => (
            <span key={k} className={`inline-flex items-center border ${s.line}`}>
              <button type="button" className={`px-2 h-7 text-[12px] font-semibold ${s.text}`} onClick={() => { onSteps(saved[k].map((x) => ({ ...newStep(x.tool), values: { ...defaults(x.tool), ...x.values } }))); setTitle(k); }}>{k}</button>
              <button type="button" className="px-1 h-7" aria-label={`Delete workflow ${k}`} onClick={() => { const next = { ...saved }; delete next[k]; keep(next); }}><X className="w-3 h-3" /></button>
            </span>
          ))}
        </div>
      )}
      {steps.map((step, i) => (
        <div key={step.id} className={`border ${s.line}`}>
          <div className={`flex items-center gap-2 px-2 py-1 ${s.soft}`}>
            <span className={`text-[12.5px] font-bold mr-auto ${s.text}`}>{i + 1}. {name(step.tool)}</span>
            <button type="button" className="p-1 disabled:opacity-30" aria-label="Move step up" disabled={!i} onClick={() => move(i, -1)}><ArrowUp className="w-3.5 h-3.5" /></button>
            <button type="button" className="p-1 disabled:opacity-30" aria-label="Move step down" disabled={i === steps.length - 1} onClick={() => move(i, 1)}><ArrowDown className="w-3.5 h-3.5" /></button>
            <button type="button" className="p-1" aria-label="Remove step" onClick={() => onSteps(steps.filter((x) => x.id !== step.id))}><X className="w-3.5 h-3.5" /></button>
          </div>
          <Settings tool={step.tool} values={step.values} s={s} onChange={(values) => onSteps(steps.map((x) => (x.id === step.id ? { ...x, values } : x)))} />
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <span className={`inline-flex items-center gap-1 text-[12px] font-semibold ${s.text}`}><Plus className="w-3.5 h-3.5" />Add a step</span>
        <select className={`${s.input} !w-56`} value="" disabled={steps.length >= 8} onChange={(e) => e.target.value && onSteps([...steps, newStep(e.target.value)])}>
          <option value="">Choose a tool…</option>
          {STEP_TOOLS.map((k) => <option key={k} value={k}>{name(k)}</option>)}
        </select>
        {!!steps.length && (
          <span className="inline-flex gap-1.5 ml-auto">
            <input className={`${s.input} !w-48`} placeholder="Name this workflow" value={title} onChange={(e) => setTitle(e.target.value)} />
            <button type="button" className={s.btn} disabled={!title.trim()} onClick={save}>Save</button>
          </span>
        )}
      </div>
    </div>
  );
}
