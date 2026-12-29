// Step 2: what was read, where from, and how sure; then what the client directory would gain.
import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, Loader2, Plus, Trash2 } from 'lucide-react';
import DateFields from './DateFields';
import { VerifyUdin } from './DoubtPopup';
import { firstYear } from './applies';
import { NAVY, ROW_INPUT, isFigure, money, styles } from './ui';

// "Asha Sample" and "SAMPLE ASHA RAVI": every word of the shorter name is in the longer one
const samePerson = (a, b) => {
  const [x, y] = [a, b].map((n) => String(n || '').toLowerCase().match(/[a-z]{2,}/g) || []).sort((m, n) => m.length - n.length);
  return x.length >= 2 && x.every((w) => y.includes(w));
};

const LEVEL = {
  green: 'border-emerald-300 bg-emerald-50 text-emerald-900',
  amber: 'border-amber-300 bg-amber-50 text-amber-900',
  red: 'border-red-300 bg-red-50 text-red-800',
};

export default function CheckStep({ review, values, setValue, directors, setDirectors, holders, setHolders, dates, setDates, fy, pending, onAsk, onBack, onNext, busy, isDark }) {
  const s = styles(isDark);
  const [tab, setTab] = useState('company');
  const doubted = new Set(review.doubts.map((d) => d.key));
  const waiting = new Set(pending.map((d) => d.key));

  const mark = (key, sure, value) => {
    if (waiting.has(key)) return <button type="button" onClick={() => onAsk(key)} className="w-6 h-6 text-[12px] font-bold border border-red-300 bg-red-50 text-red-700" title="Please check this">!</button>;
    if (value === '') return <span className={s.muted} title="Not in these files">–</span>;
    if (sure || doubted.has(key)) return <span className="text-emerald-600 font-bold" title="Read clearly or confirmed by you">✓</span>;
    return <span className="text-amber-600 font-bold" title="Not certain, or not found">?</span>;
  };

  const fieldRows = (group) => Object.entries(review.fields).filter(([, f]) => f.group === group).map(([key, f]) => (
    <tr key={key} className={`border-t ${s.line}`}>
      <td className={`px-2.5 py-1 font-semibold whitespace-nowrap ${s.text}`}>{f.label}</td>
      <td className="px-2 py-1"><input style={ROW_INPUT} className={`${s.input}`} value={values[key] ?? f.value ?? ''} aria-label={f.label} onChange={(e) => setValue(key, e.target.value)} /></td>
      <td className={`px-2 py-1 text-[11px] ${s.muted}`}>{f.sources.join(', ') || 'Not found'}{key === 'udin' && <VerifyUdin />}</td>
      <td className="px-2 py-1 text-center">{mark(key, f.sure, String(values[key] ?? f.value ?? ''))}</td>
    </tr>
  ));

  const head = (cols) => (
    <thead className={`sticky top-0 ${s.soft}`}><tr className={s.muted}>{cols.map((c, i) => <th key={i} className="text-left font-semibold px-2.5 py-1.5">{c}</th>)}</tr></thead>
  );

  const list = (rows, setRows, cols, blank, addLabel) => (
    <>
      <table className="w-full text-[12px]">
        {head([...cols.map((c) => c.label), ''])}
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={`border-t ${s.line}`}>
              {cols.map((c) => (
                <td key={c.key} className="px-1.5 py-1" style={c.width ? { width: c.width } : undefined}>
                  <input style={ROW_INPUT} className={`${s.input}`} value={r[c.key] ?? ''} aria-label={`${c.label} ${i + 1}`}
                    onChange={(e) => setRows(rows.map((x, k) => (k === i ? { ...x, [c.key]: e.target.value } : x)))} />
                </td>
              ))}
              <td className="px-1.5 py-1 w-10"><button type="button" className={`${s.btn} !h-7 !px-1.5`} onClick={() => setRows(rows.filter((_, k) => k !== i))} aria-label={`Remove row ${i + 1}`}><Trash2 className="w-3.5 h-3.5" /></button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="p-2"><button type="button" className={s.btn} onClick={() => setRows([...rows, { ...blank }])}><Plus className="w-3.5 h-3.5" />{addLabel}</button></div>
    </>
  );

  const figureRows = (rows, title) => [
    <tr key={title} className={`border-t ${s.line} ${s.soft}`}><td colSpan={4} className={`px-2.5 py-1 font-semibold ${s.text}`}>{title}</td></tr>,
    ...rows.map((r) => {
      const key = `row:${r.key}`;
      return (
        <tr key={`${title}-${r.key}`} className={`border-t ${s.line}`}>
          <td className={`px-2.5 py-1 ${s.text}`}>{r.label}</td>
          <td className="px-2 py-1 w-40"><input style={isFigure(values[key]) ? ROW_INPUT : { ...ROW_INPUT, borderColor: '#dc2626', background: '#fef2f2' }} className={`${s.input} text-right`} inputMode="decimal" title={isFigure(values[key]) ? undefined : 'Type the number only, without words'} value={values[key] ?? r.current ?? ''} aria-label={r.label} onChange={(e) => setValue(key, e.target.value)} /></td>
          <td className={`px-2 py-1 text-right ${s.muted}`}>{money(r.previous)}</td>
          <td className="px-2 py-1 text-center w-14">{mark(key, r.sure)}</td>
        </tr>
      );
    }),
  ];
  const shown = new Set([...review.balance, ...review.figures].map((r) => `row:${r.key}`));
  // asked about but not found on any page: it still needs a row to be typed into
  const unread = review.doubts.filter((d) => d.key.startsWith('row:') && !shown.has(d.key)).map((d) => ({ key: d.key.slice(4), label: d.label, current: '', previous: null, sure: false }));

  const tabs = [['company', 'Company'], ['directors', `Directors (${directors.length})`], ['holders', `Shareholders (${holders.length})`], ['auditor', 'Auditor'], ['figures', 'Figures'], ...(review.kyc ? [['kyc', 'Director and shareholder KYC']] : []), ['dates', dates.meeting_dates.length ? 'Meetings and dates' : 'Meetings and dates (to fill)']];

  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_240px] 2xl:grid-cols-[minmax(0,1fr)_300px] lg:h-[calc(100vh-300px)] lg:min-h-[420px]">
      <div className={`flex flex-col min-h-0 border ${s.card}`}>
        <div className={`flex flex-wrap gap-1 p-2 border-b ${s.line}`} role="tablist" aria-label="Details read">
          {tabs.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
              className={`h-7 px-2.5 text-[12px] font-semibold border ${tab === id ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`}
              style={tab === id ? { background: NAVY } : undefined}>{label}</button>
          ))}
          {pending.length > 0 && <button type="button" className="ml-auto h-7 px-2.5 text-[12px] font-semibold border border-red-300 bg-red-50 text-red-700" onClick={() => onAsk(pending[0].key)}>{pending.length} to confirm</button>}
        </div>
        <div className="flex-1 min-h-0 overflow-auto max-h-[60vh] lg:max-h-none">
          {(tab === 'company' || tab === 'auditor') && (
            <table className="w-full text-[12px]">
              <colgroup><col style={{ width: '24%' }} /><col style={{ width: '52%' }} /><col /><col style={{ width: 44 }} /></colgroup>
              {head(['Field', 'Value (click to correct)', 'Read from', ''])}
              <tbody>
                {fieldRows(tab)}
              </tbody>
            </table>
          )}
          {tab === 'directors' && list(directors, setDirectors, [{ key: 'name', label: 'Name' }, { key: 'din', label: 'DIN', width: '9rem' }, { key: 'designation', label: 'Designation', width: '11rem' }], { name: '', din: '', designation: 'Director' }, 'Add director')}
          {tab === 'holders' && (
            <>
              <p className={`px-2.5 py-1.5 text-[11.5px] ${s.muted}`}>From: {review.shareholders_from}</p>
              {list(holders, setHolders, [{ key: 'name', label: 'Name', width: '30%' }, { key: 'address', label: 'Address' }, { key: 'folio', label: 'Folio', width: '4.5rem' }, { key: 'shares', label: 'Shares', width: '6rem' }], { name: '', folio: '', shares: '', address: '' }, 'Add shareholder')}
            </>
          )}
          {tab === 'kyc' && (
            <div className="p-2.5 space-y-2">
              <p className={`text-[11.5px] ${s.muted}`}>Read from the cards for Form MBP-1. A scan can misread a letter, so compare with the picture. Card numbers are not kept.</p>
              {review.kyc?.unmatched?.length > 0 && <p className="text-[11.5px] border border-amber-300 bg-amber-50 text-amber-900 px-2.5 py-1.5">Not matched to any director or shareholder: {review.kyc.unmatched.join(', ')}</p>}
              {directors.map((d, i) => {
                const card = review.kyc?.people.find((p) => p.director === d.name);
                const put = (patch) => setDirectors(directors.map((x, k) => (k === i ? { ...x, ...patch } : x)));
                const picture = (png, label) => (png ? <img src={`data:image/png;base64,${png}`} alt={label} className={`max-w-full max-h-28 border ${s.line} bg-white`} /> : null);
                return (
                  <div key={i} className={`border p-2 space-y-1.5 ${s.line}`}>
                    <p className={`text-[12.5px] font-semibold ${s.text}`}>{d.name} <span className={`font-normal ${s.muted}`}>{card ? '' : '· no card found, please type'}</span></p>
                    <label className={`block text-[11px] font-semibold ${s.muted}`}>Parent or spouse name
                      <input className={s.input} aria-label={`Parent or spouse of ${d.name}`} value={d.relative || ''} onChange={(e) => put({ relative: e.target.value })} />
                    </label>
                    {picture(card?.relative_crop, `Name on the card of ${d.name}`)}
                    <label className={`block text-[11px] font-semibold ${s.muted}`}>Home address
                      <textarea rows={2} className={`${s.input} !h-auto py-1`} aria-label={`Home address of ${d.name}`} value={d.address || ''} onChange={(e) => put({ address: e.target.value })} />
                    </label>
                    {picture(card?.address_crop, `Address on the card of ${d.name}`)}
                  </div>
                );
              })}
              {holders.map((h, i) => {
                // a shareholder who is also a director is already above
                if (directors.some((d) => samePerson(d.name, h.name))) return null;
                const card = review.kyc?.people.find((p) => samePerson(p.director, h.name));
                return (
                  <div key={`h${i}`} className={`border p-2 space-y-1.5 ${s.line}`}>
                    <p className={`text-[12.5px] font-semibold ${s.text}`}>{h.name} <span className={`font-normal ${s.muted}`}>· shareholder{card ? '' : ' · no card found, please type'}</span></p>
                    <label className={`block text-[11px] font-semibold ${s.muted}`}>Home address
                      <textarea rows={2} className={`${s.input} !h-auto py-1`} aria-label={`Home address of ${h.name}`} value={h.address || ''}
                        onChange={(e) => setHolders(holders.map((x, k) => (k === i ? { ...x, address: e.target.value } : x)))} />
                    </label>
                    {card?.address_crop && <img src={`data:image/png;base64,${card.address_crop}`} alt={`Address on the card of ${h.name}`} className={`max-w-full max-h-28 border ${s.line} bg-white`} />}
                  </div>
                );
              })}
            </div>
          )}
          {tab === 'dates' && (
            <div className="p-2.5 space-y-2 max-w-[640px]">
              <p className={`text-[11.5px] ${s.muted}`}>These go into the AOC-4 and MGT-7 / MGT-7A papers. You can also fill or change them there.</p>
              <DateFields value={dates} onChange={setDates} people={directors} fy={fy} auditor wide isDark={isDark}
                auditSigned={values.signed_on ?? review.fields.signed_on?.value}
                firstAgm={firstYear(values.date_of_incorporation ?? review.fields.date_of_incorporation?.value, fy)} />
            </div>
          )}
          {tab === 'figures' && (
            <>
            <p className={`flex flex-wrap items-center gap-1.5 px-2.5 py-1.5 text-[11.5px] ${s.muted}`}>
              The accounts are in
              <select className={`${s.input} !h-7 !w-auto`} aria-label="Unit of the accounts" value={values.unit_name ?? review.unit_name} onChange={(e) => setValue('unit_name', e.target.value)}>
                {['Rupees', 'Hundreds', 'Thousands', 'Lakhs', 'Millions', 'Crores'].map((u) => <option key={u}>{u}</option>)}
              </select>
              Type figures as printed; the documents show full rupees (1.1 in lakhs becomes 1,10,000).
            </p>
            <table className="w-full text-[12px]">
              {head([`Item (₹ in ${String(values.unit_name ?? review.unit_name).toLowerCase()})`, 'This year', 'Last year', ''])}
              <tbody>
                {figureRows(review.balance, 'Balance sheet')}
                {figureRows([...review.figures, ...unread], 'Profit and loss')}
              </tbody>
            </table>
            </>
          )}
        </div>
        <div className={`flex items-center justify-between gap-2 p-2 border-t ${s.line}`}>
          <button type="button" className={s.btn} onClick={onBack}><ArrowLeft className="w-3.5 h-3.5" />Upload again</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={busy || pending.length > 0} onClick={onNext}
            title={pending.length ? 'Confirm the doubtful values first' : undefined}>
            {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}Next: client directory<ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div className={`flex flex-col min-h-0 border ${s.card}`}>
        <p className={`px-2.5 py-2 text-[12.5px] font-semibold border-b ${s.line} ${s.text}`}>Checks across your documents</p>
        <div className="flex-1 min-h-0 overflow-auto p-2 space-y-1.5">
          {review.checks.map((c, i) => (
            <div key={i} className={`border px-2.5 py-1.5 text-[11.5px] ${LEVEL[c.level] || LEVEL.amber}`}><b>{c.title}</b> {c.text}</div>
          ))}
          {!review.checks.length && <p className={`text-[11.5px] ${s.muted}`}>{review.doubts.length ? 'Only the values asked about in the pop-up.' : 'Nothing to report.'}</p>}
        </div>
      </div>
    </div>
  );
}

const ACTION = { add: '✓ Will be added', same: 'No change', keep: 'Yours is kept', flag: 'Flag: resigned?' };

export function DirectoryStep({ changes, linked, ticked, setTicked, onBack, onSkip, onSave, busy, isDark }) {
  const s = styles(isDark);
  return (
    <div className={`flex flex-col border ${s.card} lg:h-[calc(100vh-300px)] lg:min-h-[420px]`}>
      <div className={`px-3 py-2 border-b ${s.line}`}>
        <p className={`text-[13.5px] font-semibold ${s.text}`}>Update the client directory</p>
        <p className={`text-[11.5px] ${s.muted}`}>{linked ? 'Empty fields are filled. A different value changes only if you tick it.' : 'This company is not linked to a client, so the directory is not changed.'}</p>
      </div>
      <div className="flex-1 min-h-0 overflow-auto">
        {linked && (
          <table className="w-full text-[12px]">
            <thead className={`sticky top-0 ${s.soft}`}><tr className={s.muted}>{['Field', 'In the directory now', 'In your files', 'Action'].map((h) => <th key={h} className="text-left font-semibold px-2.5 py-1.5">{h}</th>)}</tr></thead>
            <tbody>
              {changes.map((c) => (
                <tr key={c.key} className={`border-t ${s.line} ${c.action === 'ask' ? 'bg-amber-50 text-slate-800' : s.text}`}>
                  <td className="px-2.5 py-1.5 font-semibold">{c.label}</td>
                  <td className="px-2.5 py-1.5">{c.now || <span className="opacity-50">Empty</span>}</td>
                  <td className="px-2.5 py-1.5">{c.new}</td>
                  <td className="px-2.5 py-1.5 whitespace-nowrap">
                    {c.action === 'ask' ? (
                      <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                        <input type="checkbox" checked={ticked.includes(c.key)} aria-label={`Change ${c.label}`}
                          onChange={(e) => setTicked(e.target.checked ? [...ticked, c.key] : ticked.filter((k) => k !== c.key))} />Change it
                      </label>
                    ) : <span className={c.action === 'add' ? 'text-emerald-700 font-semibold' : c.action === 'flag' ? 'text-amber-700 font-semibold' : 'opacity-70'}>{ACTION[c.action]}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className={`flex flex-wrap items-center gap-2 p-2 border-t ${s.line}`}>
        <button type="button" className={s.btn} onClick={onBack}><ArrowLeft className="w-3.5 h-3.5" />Back to details</button>
        <span className={`text-[11.5px] ${s.muted}`}>No one is removed, and saved phone numbers and emails stay.</span>
        <button type="button" className={`${s.btn} ml-auto`} disabled={busy} onClick={onSkip}>Skip</button>
        <button type="button" className={s.primary} style={{ background: NAVY }} disabled={busy} onClick={onSave}>
          {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}{linked ? 'Save to directory and continue' : 'Continue'}<ArrowRight className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}
