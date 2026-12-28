// LexDraft (CompliGenie): agreements, deeds and other papers outside company law. It is drawn on ROC Sphere's own
// frame: the clients on the left, the chosen client's header, figures and tabs, then the drafts, the page and its
// details. The client fills one party of every draft; names can be typed instead.
// The server makes the page and the files from what is typed (backend/lexdraft.py); nothing is saved there. A page
// changed by hand in the Word editor is kept while the app is open, and it is what gets printed and downloaded.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronLeft, FileText, Loader2, Pencil, Printer, RotateCcw, ScrollText, Search, UserX } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { useDark } from '@/hooks/useDark';
import { HubBanner } from '@/components/SectionHub.jsx';
import PagePreview from '@/components/roc/PagePreview';
import WordEditor, { printPages } from '@/components/trademark/wordEditor/WordEditor';
import EntityFrame from '@/components/roc/EntityFrame';
import DraftForm, { partyFromClient } from '@/components/lexdraft/DraftForm';
import AddClient from '@/components/lexdraft/AddClient';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { SHADES } from '@/components/roc/shades';
import '@/components/roc/shade.css';
import '@/components/roc/yearly/yearly.css';

const PAGE = { paper: 'A4', landscape: false, page_numbers: false, base_size: 12, base_font: 'Times New Roman', margins: 'normal' };

// pages changed by hand and their page setup, for each client's draft, while the app is open
const EDITED = new Map();
const SETUP = new Map();
const COMMON = ['place', 'date'];       // typed once, printed on every draft that asks for them

async function detailOf(error) {
  try {
    const body = error?.response?.data;
    return (body instanceof Blob ? JSON.parse(await body.text()) : body)?.detail || '';
  } catch { return ''; }
}

const save = (blob, name) => {
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
};

export default function LexDraftPage() {
  const isDark = useDark();
  const s = styles(isDark);
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState('');
  const [clients, setClients] = useState([]);
  const [category, setCategory] = useState('business');
  const [key, setKey] = useState('');
  const [search, setSearch] = useState('');
  const [group, setGroup] = useState('all');
  const [clientId, setClientId] = useState('');
  const [side, setSide] = useState(0);                 // which party of the draft the chosen client is
  const [filled, setFilled] = useState({});           // what was typed, kept for each draft while the page is open
  const [common, setCommon] = useState({});
  const [page, setPage] = useState({ key: '', html: '', error: '' });
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState('');
  const [editing, setEditing] = useState(false);
  const [, redraw] = useState(0);
  const editor = useRef(null);

  useEffect(() => {
    let on = true;
    api.get('/lexdraft/drafts')
      .then(({ data: d }) => on && setData(d))
      .catch(async (e) => on && setFailed((await detailOf(e)) || 'LexDraft could not be opened. Try again in a minute.'));
    api.get('/clients', { _silent: true })
      .then(({ data: d }) => on && setClients(Array.isArray(d) ? d : d?.clients || []))
      .catch(() => {});                               // without the client list the names are typed
    return () => { on = false; };
  }, []);

  const drafts = data?.drafts || [];
  const categories = data?.categories || [];
  const active = categories.find((c) => c.key === category);
  const inCategory = drafts.filter((d) => active?.groups.includes(d.group) && (group === 'all' || d.group === group));
  const draft = drafts.find((d) => d.key === key) || inCategory[0];
  // a search looks through every draft, not only the kind that is open
  const wanted = search.trim().toLowerCase();
  const listed = wanted ? drafts.filter((d) => `${d.title} ${d.group}`.toLowerCase().includes(wanted)) : inCategory;
  const groups = [...new Set(listed.map((d) => d.group))];
  const tabs = active ? (active.groups.length > 1
    ? [{ id: 'all', label: 'All drafts' }, ...active.groups.map((g) => ({ id: g, label: g }))]
    : [{ id: 'all', label: active.groups[0] }]) : [];

  const people = useMemo(() => clients.map((c) => ({ id: String(c.id), company_name: c.company_name || '', category: partyFromClient(c).type, cin: c.cin || c.llpin || '', client: c }))
    .sort((a, b) => a.company_name.localeCompare(b.company_name)), [clients]);
  const person = people.find((c) => c.id === clientId);
  const at = draft ? Math.min(side, draft.parties.length - 1) : 0;
  const role = draft?.parties[at];

  const mine = (draft && filled[draft.key]) || { values: {}, parties: {} };
  const asked = new Set((draft?.fields || []).map((f) => f.key));
  const values = { ...Object.fromEntries(Object.entries(common).filter(([k]) => asked.has(k))), ...mine.values };
  // what was typed for a party stands over what the client's record says
  const parties = person && role ? { ...mine.parties, [role.key]: { ...partyFromClient(person.client), ...mine.parties[role.key] } } : mine.parties;
  const body = JSON.stringify({ values, parties });

  useEffect(() => {
    if (!draft) return undefined;
    let on = true;
    setLoading(true);
    const wait = setTimeout(() => {
      api.post(`/lexdraft/drafts/${draft.key}`, JSON.parse(body), { params: { preview: true }, responseType: 'text', _silent: true, readOnly: true })
        .then(({ data: html }) => on && setPage({ key: draft.key, html, error: '' }))
        .catch(() => on && setPage({ key: draft.key, html: '', error: 'The page could not be shown just now. The Word button still works.' }))
        .finally(() => on && setLoading(false));
    }, 600);
    return () => { on = false; clearTimeout(wait); };
  }, [draft?.key, body]);

  const change = (next) => setFilled((all) => ({ ...all, [draft.key]: next(all[draft.key] || { values: {}, parties: {} }) }));
  const setValue = (field, value) => {
    if (COMMON.includes(field)) setCommon((c) => ({ ...c, [field]: value }));
    else change((m) => ({ ...m, values: { ...m.values, [field]: value } }));
  };
  const setParty = (role, patch) => change((m) => ({ ...m, parties: { ...m.parties, [role]: { ...m.parties[role], ...patch } } }));
  // another client, or another side for the same one, takes over that party only; the other details stay
  const release = (index) => setFilled((all) => Object.fromEntries(Object.entries(all).map(([k, m]) => {
    const other = drafts.find((d) => d.key === k);
    const theirs = other?.parties[Math.min(index, other.parties.length - 1)]?.key;
    const { [theirs]: _dropped, ...rest } = m.parties;
    return [k, { ...m, parties: rest }];
  })));
  const choose = (next) => { release(side); setClientId(next); };
  const takeSide = (next) => { release(side); release(next); setSide(next); };
  const pick = (next) => {
    setKey(next);
    const chosen = drafts.find((d) => d.key === next)?.group;
    const home = categories.find((c) => c.groups.includes(chosen));
    if (home && home.key !== category) { setCategory(home.key); setGroup('all'); }
  };

  const shown = page.key === draft?.key ? page : null;

  // a page changed by hand belongs to the client it was changed for
  const id = `${clientId}|${draft?.key}`;
  const byHand = EDITED.get(id);
  const options = SETUP.get(id) || PAGE;
  const html = byHand ?? shown?.html ?? '';
  const made = shown?.html || byHand || '';
  const docs = useMemo(() => (made ? [{ key: draft.key, title: draft.title, html: made }] : []), [draft?.key, made]);
  const pageNow = () => (editing && editor.current?.getPages()[0]?.html) || html;
  const unedit = () => { EDITED.delete(id); SETUP.delete(id); redraw((n) => n + 1); };

  const download = async (format) => {
    setBusy(format);
    try {
      const changed = SETUP.has(id) || EDITED.has(id) || (editing && editor.current?.isEdited(draft.key));
      const own = changed ? { edited_html: pageNow(), edited_options: options } : {};
      const res = await api.post(`/lexdraft/drafts/${draft.key}`, { ...JSON.parse(body), ...own }, { params: { format }, responseType: 'blob' });
      const name = /filename="?([^";]+)/.exec(res.headers?.['content-disposition'] || '')?.[1];
      save(res.data, name || `${draft.title}.${format}`);
      toast.success(format === 'pdf' ? 'PDF downloaded' : 'Word file downloaded');
    } catch (e) {
      toast.error((await detailOf(e)) || 'The file could not be made. Try again.');
    } finally {
      setBusy('');
    }
  };
  const print = () => printPages([`<div style="font-family:'${options.base_font}',Caladea,serif;font-size:${options.base_size}pt">${pageNow()}</div>`], options, draft.title);
  const fileButtons = (off) => (
    <>
      <button type="button" className={s.btn} disabled={off} onClick={print}><Printer className="w-3.5 h-3.5" />Print</button>
      <button type="button" className={s.btn} disabled={off || !!busy} onClick={() => download('pdf')}>
        {busy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}PDF
      </button>
      <button type="button" className={s.primary} style={{ background: NAVY }} disabled={!draft || !!busy} onClick={() => download('docx')}>
        {busy === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Word
      </button>
    </>
  );
  const count = (keys) => drafts.filter((d) => categories.some((c) => keys.includes(c.key) && c.groups.includes(d.group))).length;
  const typed = (field) => String(values[field.key] ?? field.default ?? '').trim();
  const blank = draft ? draft.fields.filter((f) => !typed(f)).length + draft.parties.filter((p) => !parties[p.key]?.name?.trim()).length : 0;
  const contact = person?.client.contact_persons?.find((p) => p?.name)?.name || person?.client.proprietor_name || '';
  const figures = person ? [['Kind', person.category], ['Contact person', contact || '—'], ['City', person.client.city || '—'], ['Still blank', blank]] : [];
  const searchBox = (
    <span className="relative block min-w-0">
      <Search size={13} className={`absolute left-2 top-1/2 -translate-y-1/2 ${s.muted}`} />
      <input value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search all drafts" placeholder="Search all drafts…" className={`${s.input} !pl-7`} />
    </span>
  );

  return (
    <div style={SHADES.yearly} className={`roc-shade min-h-screen ${isDark ? 'bg-slate-950' : 'bg-slate-50'}`}>
      <HubBanner
        icon={ScrollText}
        eyebrow="Compliance"
        title="LexDraft"
        subtitle="Agreements, deeds, powers of attorney and wills, filled in and ready as Word"
        isDark={isDark}
        stats={[
          { label: 'Drafts', value: drafts.length, loading: !data && !failed },
          { label: 'Business & Firm', value: count(['business', 'firm']), loading: !data && !failed },
          { label: 'Property', value: count(['property']), loading: !data && !failed },
          { label: 'IP, IT & Banking', value: count(['ip', 'banking']), loading: !data && !failed },
          { label: 'Personal & Disputes', value: count(['poa', 'family', 'employment', 'disputes']), loading: !data && !failed },
        ]}
      />

      {failed && <div role="alert" className="border border-red-300 bg-red-50 text-red-800 px-3 py-2 text-[13px]">{failed}</div>}

      {editing && draft && (
        <div className="space-y-2 pb-6">
          <button type="button" className={s.btn} onClick={() => setEditing(false)}><ChevronLeft className="w-3.5 h-3.5" />Back to drafts</button>
          <WordEditor ref={editor} docs={docs}
            initialEdited={EDITED.has(id) ? { [draft.key]: EDITED.get(id) } : {}}
            onEditedChange={(m) => {
              if (m[draft.key] === undefined) EDITED.delete(id); else EDITED.set(id, m[draft.key]);
              redraw((n) => n + 1);
            }}
            options={options} onOptions={(o) => { SETUP.set(id, o); redraw((n) => n + 1); }}
            actions={<>
              <button type="button" className={s.primary} style={{ background: '#16a34a' }} onClick={() => { setEditing(false); toast.success('Your changes are kept while the app is open.'); }}><Check className="w-3.5 h-3.5" />Done</button>
              {fileButtons(!docs.length)}
            </>} />
        </div>
      )}

      {data && (
        <div className={editing ? 'hidden' : ''}>
          <div role="tablist" aria-label="Kinds of draft" className="onx-tabs onx-tabs-compact mb-2">
            {categories.map((c) => (
              <button key={c.key} type="button" role="tab" aria-selected={category === c.key} aria-current={category === c.key ? 'page' : undefined}
                onClick={() => { setCategory(c.key); setGroup('all'); setKey(''); setSearch(''); }}>
                <span>{c.label}</span>
              </button>
            ))}
          </div>

          <EntityFrame
            isDark={isDark} heading="Clients" noun="client" note="Choose a client to fill their details into the draft"
            items={people} selectedId={clientId} onSelect={choose} company={person || null}
            placeholder="Search client…" types={data.party_types.map((x) => [x, x])}
            emptyText={clients.length ? 'Choose a client on the left to fill their details, or type the names beside the page.' : 'No clients to show. Type the names beside the page.'}
            addButton={<AddClient clients={clients} isDark={isDark} onAdded={(c) => { setClients((all) => (all.some((x) => x.id === c.id) ? all : [...all, c])); choose(String(c.id)); }} />}
            labelOf={(c) => c.category} subline={person?.client.address || person?.cin || 'No address saved'} figures={figures}
            tabs={tabs} tab={active?.groups.length > 1 ? group : 'all'} onTab={(next) => { setGroup(next); setKey(''); }}
            right={person && (
              <>
                {draft && draft.parties.length > 1 && (
                  <label className="flex items-center gap-1.5">
                    <span className={`text-[11.5px] shrink-0 ${s.muted}`}>Client is the</span>
                    <select className={`${s.input} !w-auto`} value={at} onChange={(e) => takeSide(Number(e.target.value))}>
                      {draft.parties.map((p, i) => <option key={p.key} value={i}>{p.label}</option>)}
                    </select>
                  </label>
                )}
                <button type="button" className={s.btn} onClick={() => choose('')}><UserX className="w-3.5 h-3.5" />No client</button>
              </>
            )}>
            <div className="roc-compact grid gap-2 lg:grid-cols-[minmax(0,1fr)_300px] lg:grid-rows-[auto_minmax(0,1fr)] 2xl:grid-cols-[210px_minmax(0,1fr)_340px] 2xl:grid-rows-[minmax(0,1fr)] lg:h-[calc(100vh-200px)] lg:min-h-[520px]">
              <div className={`grid gap-2 p-2 border sm:grid-cols-[200px_minmax(0,1fr)] 2xl:hidden lg:col-span-2 ${s.card}`}>
                {searchBox}
                <select aria-label="Draft" className={`${s.input} min-w-0`} value={listed.some((d) => d.key === draft?.key) ? draft.key : ''} onChange={(e) => pick(e.target.value)}>
                  {!listed.some((d) => d.key === draft?.key) && <option value="">{listed.length ? `${listed.length} drafts found — choose one` : 'Nothing matches'}</option>}
                  {groups.map((g) => <optgroup key={g} label={g}>{listed.filter((d) => d.group === g).map((d) => <option key={d.key} value={d.key}>{d.title}</option>)}</optgroup>)}
                </select>
              </div>

              <div className={`hidden 2xl:flex flex-col min-h-0 border ${s.card}`}>
                <div className={`p-2 border-b ${s.line}`}>{searchBox}</div>
                <div className="min-h-0 overflow-auto" role="group" aria-label="Drafts">
                  {groups.map((g) => (
                    <React.Fragment key={g}>
                      <p className={`px-2.5 pt-2 pb-1 text-[10px] uppercase tracking-wide ${s.muted}`}>{g}</p>
                      {listed.filter((d) => d.group === g).map((d) => (
                        <button key={d.key} type="button" onClick={() => pick(d.key)} aria-current={draft?.key === d.key ? 'true' : undefined}
                          className={`w-full text-left px-2.5 py-2 text-[12px] border-b border-l-4 ${s.line} ${s.text} ${draft?.key === d.key ? `font-semibold ${s.soft}` : 'border-l-transparent'}`}
                          style={draft?.key === d.key ? { borderLeftColor: NAVY } : undefined}>{d.title}</button>
                      ))}
                    </React.Fragment>
                  ))}
                  {!listed.length && <p className={`px-3 py-6 text-center text-[12px] ${s.muted}`}>Nothing matches.</p>}
                </div>
              </div>

              <div className={`flex flex-col min-h-0 h-[70vh] lg:h-auto border ${s.card}`}>
                <div className={`flex flex-wrap items-center gap-1.5 p-2 border-b ${s.line}`}>
                  <span className={`text-[12.5px] font-semibold truncate min-w-0 w-full 2xl:w-auto 2xl:flex-1 ${s.text}`}>{draft?.title}</span>
                  {loading && <Loader2 className={`w-3.5 h-3.5 animate-spin ${s.muted}`} aria-label="Updating the page" />}
                  <button type="button" className={s.btn} disabled={!draft} onClick={() => { unedit(); setFilled((all) => { const next = { ...all }; delete next[draft.key]; return next; }); }}>
                    <RotateCcw className="w-3.5 h-3.5" />Clear
                  </button>
                  <button type="button" className={s.btn} disabled={!html || loading} onClick={() => setEditing(true)}><Pencil className="w-3.5 h-3.5" />Edit</button>
                  {fileButtons(!html || loading)}
                </div>
                {byHand !== undefined && (
                  <div className="flex flex-wrap items-center gap-2 border-b border-amber-300 bg-amber-50 text-amber-900 px-3 py-1.5 text-[12px]">
                    <span className="mr-auto">You edited this page by hand, so changes on the right don’t show on it.</span>
                    <button type="button" className="font-semibold underline" onClick={unedit}>Use the details again</button>
                  </div>
                )}
                {shown?.error && <div role="alert" className="border-b border-red-300 bg-red-50 text-red-800 px-3 py-1.5 text-[12px]">{shown.error}</div>}
                <div className="flex-1 min-h-0">
                  {html ? <PagePreview html={html} options={options} /> : (
                    <div className={`h-full flex items-center justify-center text-[13px] ${s.muted}`}>{loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Nothing to show.'}</div>
                  )}
                </div>
              </div>

              <div className={`min-h-0 overflow-auto border p-2 ${s.card}`}>
                {draft && (
                  <DraftForm key={draft.key} draft={draft} partyTypes={data.party_types} clients={clients} values={values} parties={parties}
                    setValue={setValue} setParty={setParty} isDark={isDark} />
                )}
              </div>
            </div>
          </EntityFrame>
        </div>
      )}
    </div>
  );
}
