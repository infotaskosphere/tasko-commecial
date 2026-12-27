// The fields a PDF already has, ready to be typed into.
import React, { useEffect, useState } from 'react';
import { Loader2, Wand2 } from 'lucide-react';
import { fields as fetchFields, why } from './client';

export default function FillForm({ file, values, onValues, onSuggest, s }) {
  const [state, setState] = useState({ fields: null, error: '' });
  const [asking, setAsking] = useState(false);
  const [found, setFound] = useState('');

  useEffect(() => {
    let live = true;
    setState({ fields: null, error: '' });
    setFound('');
    fetchFields(file).then((got) => live && setState({ fields: got.fields, error: '' }))
      .catch(async (e) => { const error = await why(e); if (live) setState({ fields: [], error }); });
    return () => { live = false; };
  }, [file]);

  const suggest = async () => {
    setAsking(true);
    try {
      const got = await fetchFields(file, true);
      onSuggest(got.blanks);
      setFound(got.blanks.length ? `${got.blanks.length} blank places found and marked below. Check and name them.` : 'No blank lines or boxes were found.');
    } catch (e) { setFound(await why(e)); }
    setAsking(false);
  };

  const set = (name, value) => onValues({ ...values, [name]: value });
  return (
    <div className={`border-t p-2 ${s.line}`}>
      {state.fields === null && <p className={`inline-flex items-center gap-1.5 text-[12px] ${s.muted}`}><Loader2 className="w-3.5 h-3.5 animate-spin" />Reading the fields…</p>}
      {state.error && <p className="text-[12px] font-semibold text-red-600">{state.error}</p>}
      {state.fields?.length === 0 && !state.error && (
        <div className="flex flex-wrap items-center gap-2">
          <span className={`text-[12px] ${s.muted}`}>This PDF has no fields yet. Make them on the page below.</span>
          <button type="button" className={s.btn} disabled={asking} onClick={suggest}>{asking ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Wand2 className="w-3.5 h-3.5" />}Find the blank lines and boxes</button>
          {found && <span className={`text-[12px] font-semibold ${s.text}`}>{found}</span>}
        </div>
      )}
      {!!state.fields?.length && (
        <>
          <p className={`text-[11px] font-semibold uppercase mb-1.5 ${s.muted}`}>Fill in ({state.fields.length} fields)</p>
          <div className="grid gap-2 sm:grid-cols-2 max-h-[320px] overflow-y-auto">
            {state.fields.map((f) => {
              const value = values[f.name] ?? f.value;
              if (f.type === 'checkbox') {
                return (
                  <label key={f.name} className={`flex items-center gap-2 text-[12.5px] ${s.text}`}>
                    <input type="checkbox" aria-label={f.name} checked={!!value && value !== 'Off'} onChange={(e) => set(f.name, e.target.checked ? (f.options[0] || 'Yes') : 'Off')} />{f.name}
                  </label>
                );
              }
              return (
                <label key={f.name} className="block">
                  <span className={`block text-[11.5px] font-semibold ${s.muted}`}>{f.name} <span className="font-normal">· page {f.page}</span></span>
                  {f.type === 'choice' || f.type === 'radio' ? (
                    <select className={s.input} aria-label={f.name} value={value === 'Off' ? '' : value} onChange={(e) => set(f.name, e.target.value)}>
                      <option value="">—</option>
                      {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                  ) : <input className={s.input} aria-label={f.name} value={value} autoComplete="off" onChange={(e) => set(f.name, e.target.value)} />}
                </label>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
