// LLP Compliance → 2. Check the details: what was read is ticked into the form; everything can be corrected by hand.
// Laid out as the company tabs' check step: the details on the left, the checks on the right.
import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight } from 'lucide-react';
import { NAVY, styles } from '../pvt/ui';
import LlpForms from './LlpForms';
import { choices } from './LlpUploadStep';
import { LlpDetails, LlpMeeting, LlpPartners } from './LlpBoxes';

const bare = (v) => String(v || '').toLowerCase().replace(/[^a-z0-9]/g, '');
const fyText = (y) => `FY ${y}-${String((y + 1) % 100).padStart(2, '0')}`;

export default function LlpCheckStep({ form, change, result, onApply, missing, onBack, onNext, isDark }) {
  const s = styles(isDark);
  const [picked, setTab] = useState('');
  const [ticks, setTicks] = useState({});
  useEffect(() => { setTicks({}); setTab(''); }, [result]);
  const offered = result && !result.applied ? result : null;       // a second reading is put in already
  const items = choices(offered, form);
  const ticked = (it) => ticks[it.key] ?? !String(it.now || '').trim();       // a different value changes only when ticked
  const use = items.filter(ticked);
  const tabs = [...(offered ? [['read', `From files (${items.length})`]] : []), ['llp', 'LLP'], ['partners', `Partners (${form.people.length})`],
    ['meeting', 'Meeting'], ['figures', 'Figures']];
  const tab = tabs.some(([id]) => id === picked) ? picked : tabs[0][0];

  const wrongLlp = result?.accounts_llp && form.name && !bare(result.accounts_llp).includes(bare(form.name).slice(0, 12));
  const wrongYear = result?.accounts_year && result.accounts_year !== form.fy_start + 1;
  const amber = 'border-amber-300 bg-amber-50 text-amber-900';
  const red = 'border-red-300 bg-red-50 text-red-800';
  const checks = [
    wrongLlp && [red, 'Another LLP', `The accounts name “${result.accounts_llp}”, not the LLP chosen. Check the file.`],
    wrongYear && [red, 'Another year', `The accounts are as on 31 March ${result.accounts_year}, but ${fyText(form.fy_start)} is chosen.`],
    missing.length > 0 && [amber, 'Still needed', `${missing.join('; ')}.`],
    ...(result?.notes || []).map((n) => [amber, 'From the files', n]),
  ].filter(Boolean);

  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_240px] 2xl:grid-cols-[minmax(0,1fr)_300px] lg:h-[calc(100vh-300px)] lg:min-h-[420px]">
      <div className={`flex flex-col min-h-0 border ${s.card}`}>
        <div className={`flex flex-wrap gap-1 p-2 border-b ${s.line}`} role="tablist" aria-label="Details read">
          {tabs.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
              className={`h-7 px-2.5 text-[12px] font-semibold border ${tab === id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
              style={tab === id ? { background: NAVY } : undefined}>{label}</button>
          ))}
        </div>
        <div className="flex-1 min-h-0 overflow-auto max-h-[60vh] lg:max-h-none p-2.5">
          {tab === 'read' && (
            !items.length ? <p className={`text-[12px] ${s.muted}`}>Nothing new: the form already has what could be read.</p> : (
              <table className="w-full text-[12px] table-fixed">
                <colgroup><col style={{ width: 44 }} /><col style={{ width: '24%' }} /><col style={{ width: '48%' }} /><col /></colgroup>
                <thead className={s.soft}><tr className={s.muted}>{['Use', 'Field', 'In your files', 'In the form now'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr></thead>
                <tbody>
                  {items.map((it) => (
                    <tr key={it.key} className={`border-t align-top ${s.line} ${s.text}`}>
                      <td className="px-2.5 py-1.5"><input type="checkbox" aria-label={`Use ${it.label}`} checked={ticked(it)} onChange={(e) => setTicks((t) => ({ ...t, [it.key]: e.target.checked }))} /></td>
                      <td className="px-2.5 py-1.5 font-semibold break-words">{it.label}</td>
                      <td className="px-2.5 py-1.5 break-words">{it.read}</td>
                      <td className={`px-2.5 py-1.5 break-words ${s.muted}`}>{it.now || 'Empty'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          )}
          {tab === 'llp' && <LlpDetails form={form} change={change} s={s} wide />}
          {tab === 'partners' && <LlpPartners form={form} change={change} s={s} wide />}
          {tab === 'meeting' && <LlpMeeting form={form} change={change} s={s} wide />}
          {tab === 'figures' && <div className="max-w-[760px] space-y-2"><LlpForms form={form} onChange={change} styles={s} /></div>}
        </div>
        <div className={`flex flex-wrap items-center justify-between gap-2 p-2 border-t ${s.line}`}>
          <button type="button" className={s.btn} onClick={onBack}><ArrowLeft className="w-3.5 h-3.5" />Upload again</button>
          <div className="flex items-center gap-2">
            {result && use.length > 0 && <button type="button" className={s.btn} onClick={() => onApply(use)}>Fill the ticked in</button>}
            <button type="button" className={s.primary} style={{ background: NAVY }} onClick={() => { if (result && use.length) onApply(use); onNext(); }}>
              {result && use.length ? 'Fill in and go to documents' : 'Next: documents'}<ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      <div className={`flex flex-col min-h-0 border ${s.card}`}>
        <p className={`px-2.5 py-2 text-[12.5px] font-semibold border-b ${s.line} ${s.text}`}>Checks across your documents</p>
        <div className="flex-1 min-h-0 overflow-auto p-2 space-y-1.5">
          {checks.map(([look, title, text]) => <div key={`${title}-${text}`} className={`border px-2.5 py-1.5 text-[11.5px] ${look}`}><b>{title}</b> {text}</div>)}
          {!checks.length && <p className={`text-[11.5px] ${s.muted}`}>Nothing to report.</p>}
        </div>
      </div>
    </div>
  );
}
