// Step 2: the names to search, their classes and what to check.
import React, { useState } from 'react';
import { Loader2, Plus, Search, Sparkles, X } from 'lucide-react';
import { toast } from 'sonner';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { findClasses } from '@/lib/trademark-qc-api';
import { CLASS_NAMES } from './classNames';
import CloseButton from './CloseButton';

export const MAX_NAMES = 5;
const CHECKS = [['sound', 'Sounds alike'], ['spelling', 'Spelling variants'], ['joined', 'Joined, split and plural'], ['containing', 'Names containing the word']];

export default function BrandStep({ isDark, names, setNames, who, setWho, classes, setClasses, checks, setChecks, alternatives, setAlternatives, busy, onSearch, tools, onClose }) {
  const s = styles(isDark);
  const [ideas, setIdeas] = useState(null);
  const [asking, setAsking] = useState(false);
  const set = (key) => (e) => setWho((w) => ({ ...w, [key]: e.target.value }));
  const label = `block text-[11px] font-semibold uppercase tracking-wide mb-1 ${s.muted}`;
  const add = (c) => setClasses((list) => (list.includes(c) || list.length >= 10 ? list : [...list, c].sort((a, b) => a - b)));
  const toggle = (id) => setChecks((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));

  const suggest = async () => {
    if (!who.goods.trim()) return toast.error('Describe the goods or services first.');
    setAsking(true);
    try {
      const out = await findClasses(who.goods.trim(), 5);
      const list = Array.isArray(out) ? out : out?.results || out?.classes || [];
      setIdeas(list);
      if (!list.length) toast.info('No class could be suggested from those words. Pick from the list.');
    } catch { toast.error('Classes could not be suggested just now.'); }
    setAsking(false);
  };

  const card = `border rounded-xl p-4 min-w-0 ${s.card}`;
  const tick = 'flex items-center gap-2 text-[12.5px] cursor-pointer';

  return (
    <div className="space-y-3">
      <section className={card}>
        <h3 className={`text-sm font-semibold mb-3 ${s.text}`}>Names to search</h3>
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {names.map((n, i) => (
            <div key={i} className="flex gap-1">
              <input className={`${s.input} !h-9 !text-[14px] font-semibold`} maxLength={80} value={n} aria-label={`Name ${i + 1}`} data-testid={i === 0 ? 'search-input' : undefined}
                placeholder={i === 0 ? 'The brand name' : `Another name ${i + 1}`} onChange={(e) => setNames((all) => all.map((x, j) => (j === i ? e.target.value : x)))}
                onKeyDown={(e) => { if (e.key === 'Enter') onSearch(); }} />
              {names.length > 1 && <button type="button" className={`${s.btn} !h-9 !px-2`} aria-label={`Remove name ${i + 1}`} onClick={() => setNames((all) => all.filter((_, j) => j !== i))}><X className="w-3.5 h-3.5" /></button>}
            </div>
          ))}
          {names.length < MAX_NAMES && <button type="button" className={`${s.btn} !h-9 justify-self-start`} onClick={() => setNames((all) => [...all, ''])}><Plus className="w-3.5 h-3.5" />Add another name</button>}
        </div>
      </section>

      <section className={card}>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block"><span className={label}>Kind of mark</span>
            <select className={s.input} value={who.mark_kind} onChange={set('mark_kind')}>
              <option value="Word">Word</option><option value="Logo">Logo (device)</option><option value="Word and logo">Word and logo</option>
            </select>
          </label>
          <label className="block"><span className={label}>Used since (leave empty if not yet used)</span>
            <input type="date" className={s.input} value={who.used_since} onChange={set('used_since')} />
          </label>
          <label className="block sm:col-span-2"><span className={label}>Goods or services</span>
            <textarea className={`${s.input} py-1 resize-none`} style={{ height: 52, minHeight: 52 }} maxLength={600} value={who.goods} onChange={set('goods')} placeholder="For example: health food supplements and snacks" />
          </label>
        </div>
        <span className={`${label} mt-3`}>Classes (none chosen means all classes)</span>
        <div className="flex flex-wrap items-center gap-2">
          {classes.map((c) => (
            <span key={c} className="inline-flex items-center gap-1.5 h-8 pl-2.5 pr-1 text-[12px] font-semibold text-white" style={{ background: NAVY }}>
              Class {c} · {CLASS_NAMES[c]}
              <button type="button" aria-label={`Remove class ${c}`} className="p-1" onClick={() => setClasses((list) => list.filter((x) => x !== c))}><X className="w-3 h-3" /></button>
            </span>
          ))}
          <select aria-label="Add a class" className={`${s.input} !w-56`} value="" onChange={(e) => e.target.value && add(Number(e.target.value))}>
            <option value="">+ Add class…</option>
            {Object.entries(CLASS_NAMES).map(([c, text]) => <option key={c} value={c}>{c} — {text}</option>)}
          </select>
          <button type="button" className={s.btn} disabled={asking} onClick={suggest}>{asking ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}Suggest classes</button>
        </div>
        {ideas?.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-2" aria-label="Suggested classes">
            {ideas.map((x) => (
              <button key={x.class} type="button" className={s.btn} disabled={classes.includes(x.class)} onClick={() => add(x.class)}><Plus className="w-3 h-3" />{x.class} {x.title}</button>
            ))}
          </div>
        )}
      </section>

      <section className={card}>
        <h3 className={`text-sm font-semibold mb-2 ${s.text}`}>What to check</h3>
        <div className={`flex flex-wrap gap-x-5 gap-y-2 ${s.text}`}>
          <label className={`${tick} opacity-70`}><input type="checkbox" checked readOnly disabled />Same name</label>
          {CHECKS.map(([id, text]) => <label key={id} className={tick}><input type="checkbox" checked={checks.includes(id)} onChange={() => toggle(id)} />{text}</label>)}
          <label className={tick}><input type="checkbox" checked={alternatives} onChange={(e) => setAlternatives(e.target.checked)} />Suggest alternative names (optional)</label>
        </div>
      </section>

      <div className="flex flex-wrap items-center justify-end gap-3">
        {busy && <span role="status" className={`text-[12.5px] ${s.muted}`}>{busy}</span>}
        <button type="button" data-testid="study-run" className={`${s.primary} !h-9 !px-4`} style={{ background: NAVY }} disabled={!!busy} onClick={onSearch}>
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Search className="w-3.5 h-3.5" />}Search and continue
        </button>
        <CloseButton className={`${s.btn} !h-9`} disabled={!!busy} onClick={onClose} />
      </div>

      {tools}
    </div>
  );
}
