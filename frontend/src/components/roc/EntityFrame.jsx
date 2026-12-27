// The layout of ROC Yearly Compliance, for the annual compliance tabs: the list on the left, then the chosen
// company's header, figures and tabs, with the work below.
import React, { useState } from 'react';
import { ChevronRight, Loader2, RefreshCw, Search } from 'lucide-react';
import Batched from '@/components/Batched';
import { styles } from './pvt/ui';

const LABELS = { private: 'Private Limited', public: 'Public Limited', llp: 'LLP', section_8: 'Section 8 Company', opc: 'One Person Company' };
const rupees = (n) => `₹${(Number(n) || 0).toLocaleString('en-IN')}`;

export const figuresOf = (c) => {
  if (!c) return [];
  const llp = c.category === 'llp' || (!!c.llpin && !c.cin);
  if (!llp) {
    return [['Paid-up Capital', rupees(c.paid_up_capital)], ['Directors', c.directors?.length || 0],
      ['Shareholders', c.shareholders?.length || 0], ['ROC Documents', c.roc_form_uploads?.length || 0]];
  }
  const designated = c.designated_partners?.length ? c.designated_partners : c.directors || [];
  const everyone = new Set([...designated, ...(c.partners || [])].map((p) => String(p.din || p.name || '').trim().toLowerCase()));
  return [['Contribution', rupees(c.paid_up_capital)], ['Designated Partners', designated.length],
    ['Partners', everyone.size], ['ROC Documents', c.roc_form_uploads?.length || 0]];
};

/** `items` are the companies of this tab; `extra` is a second group under them (e.g. clients still to be marked). */
export default function EntityFrame({
  isDark, heading = 'Companies', note, noun = 'company', items, selectedId, onSelect, disabled, onSync, syncing, addButton, types,
  extra, company, right, before, tabs = [], tab, onTab, subtabs, subtab, onSubtab, children,
  // a page whose list is not companies (LexDraft) says what each line, the header and its figures hold
  labelOf, subline, figures, placeholder, emptyText, search: typed, onSearch,
  done,                                                 // id -> mark, for companies whose papers are finished
}) {
  const s = styles(isDark);
  const [kept, setKept] = useState('');
  const search = typed ?? kept;
  const setSearch = onSearch || setKept;
  const kind = (c) => (labelOf ? labelOf(c) : LABELS[c.category] || LABELS[noun === 'LLP' ? 'llp' : 'private']);
  const [type, setType] = useState('all');
  const has = (c) => `${c.company_name} ${c.cin || ''} ${c.llpin || ''}`.toLowerCase().includes(search.trim().toLowerCase());
  const shown = items.filter((c) => (type === 'all' || c.category === type) && has(c));
  const extras = (extra?.items || []).filter((x) => x.label.toLowerCase().includes(search.trim().toLowerCase()));
  const rule = isDark ? 'border-slate-700' : 'border-slate-200';
  const row = (on) => `w-full text-left px-3 py-2 rounded-lg text-xs flex items-center justify-between gap-2 transition disabled:opacity-50 ${on ? 'bg-blue-600 text-white' : isDark ? 'hover:bg-slate-700/60 text-slate-200' : 'hover:bg-slate-100 text-slate-700'}`;

  return (
    <div className="pb-8 grid grid-cols-1 lg:grid-cols-[240px_minmax(0,1fr)] 2xl:grid-cols-[280px_minmax(0,1fr)] gap-3 2xl:gap-5">
      <aside className={`lg:sticky lg:top-4 self-start rounded-xl border ${s.card} p-3 h-fit min-w-0`}>
        <div className="flex items-center justify-between mb-3">
          <h3 className={`font-semibold text-sm ${s.text}`}>{heading}</h3>
          <div className="flex items-center gap-1.5">
            {onSync && (
              <button type="button" onClick={onSync} disabled={syncing} title="Sync from Clients" aria-label="Sync from Clients"
                className={`p-1.5 rounded-lg disabled:opacity-60 ${isDark ? 'bg-slate-700 hover:bg-slate-600 text-slate-200' : 'bg-slate-100 hover:bg-slate-200 text-slate-600'}`}>
                {syncing ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
              </button>
            )}
            {addButton}
          </div>
        </div>
        {note && <p className={`text-[11px] ${s.muted} mb-3 -mt-2`}>{note}</p>}
        {types && (
          <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Filter companies by entity type" className={`${s.input} mb-2 !text-xs`}>
            <option value="all">All entity types ({items.length})</option>
            {types.map(([v, l]) => <option key={v} value={v}>{l} ({items.filter((c) => c.category === v).length})</option>)}
          </select>
        )}
        <div className="relative mb-3">
          <Search size={14} className={`absolute left-2.5 top-1/2 -translate-y-1/2 ${s.muted}`} />
          <input value={search} onChange={(e) => setSearch(e.target.value)} aria-label={`Search ${noun}`} placeholder={placeholder || `Search ${noun} / ${noun === 'LLP' ? 'LLPIN' : 'CIN'}…`} className={`${s.input} !pl-8 !text-xs`} />
        </div>
        <div className="space-y-1 max-h-[30vh] lg:max-h-[60vh] overflow-y-auto">
          <Batched items={shown} size={60} resetKey={shown.length}>{(rows) => rows.map((c) => {
            const on = selectedId === String(c.id);
            return (
              <button key={c.id} type="button" disabled={disabled} aria-current={on ? 'true' : undefined} onClick={() => !on && onSelect(String(c.id))} className={row(on)}>
                <span className="truncate" title={c.company_name}>
                  <span className="font-medium block truncate">{c.company_name}</span>
                  <span className={`text-[10px] block truncate ${on ? 'text-blue-100' : s.muted}`}>{kind(c)}</span>
                </span>
                {done?.[c.id]
                  ? <span className={`shrink-0 px-1.5 py-0.5 text-[9.5px] font-bold border ${on ? 'border-white text-white' : 'border-green-600 text-green-700 bg-green-50'}`}>DONE</span>
                  : <ChevronRight size={12} className="shrink-0" />}
              </button>
            );
          })}</Batched>
          {!shown.length && !extras.length && (
            <p className={`text-xs ${s.muted} py-6 text-center`}>{search || type !== 'all' ? 'Nothing matches.' : emptyText || `No ${noun} listed yet. Press the sync button, or + to add one.`}</p>
          )}
          {extras.length > 0 && (
            <>
              <p className={`text-[10px] uppercase tracking-wide ${s.muted} px-1 pt-2`}>{extra.title}</p>
              {extras.map((x) => (
                <button key={x.id} type="button" disabled={disabled} onClick={() => extra.onSelect(x.id)} className={row(false)}>
                  <span className="font-medium truncate" title={x.label}>{x.label}</span><ChevronRight size={12} className="shrink-0" />
                </button>
              ))}
            </>
          )}
        </div>
      </aside>

      <main className="min-w-0 space-y-3">
        {before}
        <section className={`rounded-xl border ${s.card} overflow-hidden`}>
          <div className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              {company ? (
                <>
                  <div className="flex flex-wrap items-center gap-2 mb-1">
                    <h2 className={`text-lg font-bold ${s.text} break-words min-w-0`}>{company.company_name}</h2>
                    <span className={`px-2 py-0.5 text-[10px] font-semibold border ${isDark ? 'border-blue-800 bg-blue-950/30 text-blue-300' : 'border-blue-200 bg-blue-50 text-blue-700'}`}>
                      {kind(company)}
                    </span>
                  </div>
                  <p className={`text-xs ${s.muted} truncate`}>{subline ?? (noun === 'LLP' ? `LLPIN: ${company.llpin || company.cin || 'Not available'}` : `CIN: ${company.cin || 'Not available'}`)}</p>
                </>
              ) : <p className={`text-sm ${s.muted}`}>{emptyText || `Select ${noun === 'LLP' ? 'an LLP' : 'a company'} on the left, or add one to get started.`}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2">{right}</div>
          </div>
          {company && (
            <div className={`grid grid-cols-2 sm:grid-cols-4 border-t ${rule}`}>
              {(figures || figuresOf(company)).map(([label, value]) => (
                <div key={label} className={`px-4 py-2 border-r last:border-r-0 ${rule}`}>
                  <p className={`text-[10px] uppercase tracking-wide ${s.muted}`}>{label}</p>
                  <p className={`text-sm font-semibold ${s.text}`}>{value}</p>
                </div>
              ))}
            </div>
          )}
        </section>

        {tabs.length > 0 && (
          <div className={`rounded-xl border ${s.card} overflow-hidden`}>
            <div className={`onx-tabs onx-tabs-line flex border-b ${rule}`} role="group" aria-label="Sections">
              {tabs.map(({ id, label, icon: Icon }) => (
                <button key={id} type="button" data-on={id === tab} aria-pressed={id === tab} onClick={() => onTab(id)}
                  className="min-w-0 px-3 py-3 text-xs font-semibold flex items-center justify-center gap-1.5">
                  {Icon && <Icon size={14} className="shrink-0" />}<span>{label}</span>
                </button>
              ))}
            </div>
            {subtabs && (
              <div className="onx-tabs flex flex-wrap" role="group" aria-label="Details to fill">
                {subtabs.map(({ id, label, icon: Icon, dot }) => (
                  <button key={id} type="button" data-on={id === subtab} aria-pressed={id === subtab} onClick={() => onSubtab(id)}
                    className="min-w-0 px-3 py-2 text-[11px] font-medium flex items-center justify-center gap-1.5">
                    {Icon && <Icon size={13} className="shrink-0" />}<span>{label}</span>
                    {dot && <span className="w-1.5 h-1.5 rounded-full bg-amber-500" title="Something is still needed here" />}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        {children}
      </main>
    </div>
  );
}
