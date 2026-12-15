import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { Check, Folder, FolderOpen, Loader2, Search, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Box, CompanyPicker, MEETING_TYPES, MeetrixBanner, NAVY, SessionPanel, fmtDur, fmtWhen } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

const SEL_ALL = { kind: 'all' };
const monthOf = (iso) => { try { return new Date(iso).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }).toUpperCase(); } catch { return ''; } };
const selKey = (s) => `${s.kind}|${s.company || ''}|${s.type || ''}`;
const sel_cls = (on) => `w-full text-left flex items-center gap-2 px-3 py-2 text-sm border-l-[3px] ${on ? 'bg-[#e8f0fa] dark:bg-slate-800 font-bold' : 'border-transparent hover:bg-slate-50 dark:hover:bg-slate-800'}`;

function Count({ n, warn }) {
  return <span className={`ml-auto text-[11px] px-1.5 ${warn ? 'bg-amber-100 text-amber-800' : 'bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300'}`}>{n}</span>;
}

/** Company + meeting type editor used for one meeting or a whole batch of unfiled meetings. */
function FileEditor({ initial, ids, label, onDone, onCancel }) {
  const [company, setCompany] = useState({ id: initial?.client_id || '', name: initial?.client_name || '' });
  const [type, setType] = useState(initial?.meeting_type || 'Board Meeting');
  const [busy, setBusy] = useState(false);
  const apply = async () => {
    if (!company.name) { toast.error('Choose a company first.'); return; }
    setBusy(true);
    try { const r = await meetrixApi.fileSessions({ ids, client_id: company.id, client_name: company.name, meeting_type: type, retitle: true }); toast.success(`${r.updated} meeting${r.updated === 1 ? '' : 's'} filed under ${company.name}`); onDone(); }
    catch (e) { toast.error(meetrixError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <CompanyPicker value={company} onChange={setCompany} className="w-[260px] max-w-full" />
      <select value={type} onChange={(e) => setType(e.target.value)} className="border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-2 py-2 text-sm rounded-none">{MEETING_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
      <Button onClick={apply} disabled={busy} className="rounded-none text-white" style={{ background: NAVY }} data-testid="file-apply">{busy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Check className="h-4 w-4 mr-1.5" />}{label || 'Apply'}</Button>
      {onCancel && <button type="button" onClick={onCancel} className="text-xs text-slate-500 underline">Cancel</button>}
    </div>
  );
}

export default function MeetrixMeetings() {
  const [params, setParams] = useSearchParams();
  const [tree, setTree] = useState({ companies: [], unfiled: 0, empty: 0, total: 0 });
  const [sel, setSel] = useState(SEL_ALL);
  const [q, setQ] = useState(''); const [cq, setCq] = useState('');
  const [rows, setRows] = useState([]); const [loading, setLoading] = useState(true); const [err, setErr] = useState('');
  const [open, setOpen] = useState(null); const [editing, setEditing] = useState(false);
  const openId = params.get('open');

  const loadTree = useCallback(() => meetrixApi.folders().then(setTree).catch((e) => setErr(meetrixError(e))), []);
  const loadRows = useCallback(() => {
    setLoading(true);
    const p = { type: 'meeting', q, limit: 200, hide_empty: sel.kind !== 'empty' };
    if (sel.kind === 'company') { p.client_name = sel.company; if (sel.type) p.meeting_type = sel.type; }
    if (sel.kind === 'unfiled') { p.unfiled = true; }
    if (sel.kind === 'empty') { p.empty = true; }
    meetrixApi.sessions(p).then((r) => setRows(r.items))
      .catch((e) => setErr(meetrixError(e))).finally(() => setLoading(false));
  }, [q, sel]);
  useEffect(() => { loadTree(); }, [loadTree]);
  useEffect(() => { const t = setTimeout(loadRows, 250); return () => clearTimeout(t); }, [loadRows]);
  const loadOpen = useCallback(() => { if (openId) meetrixApi.session(openId).then(setOpen).catch((e) => setErr(meetrixError(e))); else setOpen(null); }, [openId]);
  useEffect(() => { loadOpen(); setEditing(false); }, [loadOpen]);
  const refresh = () => { loadTree(); loadRows(); loadOpen(); setEditing(false); };

  const companies = useMemo(() => tree.companies.filter((c) => c.client_name.toLowerCase().includes(cq.trim().toLowerCase())), [tree.companies, cq]);
  const grouped = useMemo(() => { const g = []; rows.forEach((r) => { const m = monthOf(r.created_at); if (!g.length || g[g.length - 1].m !== m) g.push({ m, items: [] }); g[g.length - 1].items.push(r); }); return g; }, [rows]);
  const heading = sel.kind === 'company' ? `${sel.company}${sel.type ? ` › ${sel.type}` : ''}` : sel.kind === 'unfiled' ? 'No company chosen' : sel.kind === 'empty' ? 'Empty recordings' : 'All meetings';
  const purge = async () => { try { const r = await meetrixApi.purgeEmpty(); toast.success(`${r.deleted} empty recording${r.deleted === 1 ? '' : 's'} deleted`); setSel(SEL_ALL); refresh(); } catch (e) { toast.error(meetrixError(e)); } };

  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Meetings &amp; Minutes" subtitle={'Every meeting is filed under its company, titled "Board Meeting of <Company>"'} />
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="grid lg:grid-cols-[290px_340px_minmax(0,1fr)] gap-4 items-start">
        {/* Companies */}
        <Box title="Companies" right={<span className="text-[11px] text-slate-500">from ClientSync</span>}>
          <div className="relative mb-2"><Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" /><input value={cq} onChange={(e) => setCq(e.target.value)} placeholder="Search company…" className="w-full border border-slate-300 dark:border-slate-600 dark:bg-slate-900 pl-8 pr-2 py-2 text-sm rounded-none" /></div>
          <div className="-mx-1 max-h-[600px] overflow-y-auto">
            <button type="button" onClick={() => setSel(SEL_ALL)} className={sel_cls(sel.kind === 'all')} style={sel.kind === 'all' ? { borderLeftColor: NAVY } : undefined}><Folder className="h-4 w-4 text-slate-400" />All meetings<Count n={tree.total} /></button>
            <p className="text-[10px] tracking-widest font-bold text-slate-400 px-3 pt-3 pb-1">COMPANIES</p>
            {companies.map((c) => {
              const on = sel.kind === 'company' && sel.company === c.client_name;
              return (
                <div key={c.client_name}>
                  <button type="button" onClick={() => setSel({ kind: 'company', company: c.client_name, type: '' })} className={sel_cls(on && !sel.type)} style={on && !sel.type ? { borderLeftColor: NAVY } : undefined}>
                    {on ? <FolderOpen className="h-4 w-4" style={{ color: NAVY }} /> : <Folder className="h-4 w-4 text-slate-400" />}<span className="truncate">{c.client_name}</span><Count n={c.count} />
                  </button>
                  {on && c.types.map((t) => (
                    <button key={t.type} type="button" onClick={() => setSel({ kind: 'company', company: c.client_name, type: t.type })} className={`${sel_cls(sel.type === t.type)} pl-10 text-xs`} style={sel.type === t.type ? { borderLeftColor: NAVY, color: NAVY } : undefined}>{t.type}<Count n={t.count} /></button>
                  ))}
                </div>
              );
            })}
            {!companies.length && <p className="text-xs text-slate-500 px-3 py-2">{tree.companies.length ? 'No company matches.' : 'No meetings filed yet. Choose a company when you record.'}</p>}
            <p className="text-[10px] tracking-widest font-bold text-slate-400 px-3 pt-3 pb-1">NOT FILED</p>
            <button type="button" onClick={() => setSel({ kind: 'unfiled' })} className={sel_cls(sel.kind === 'unfiled')} style={sel.kind === 'unfiled' ? { borderLeftColor: NAVY } : undefined} data-testid="folder-unfiled"><Folder className="h-4 w-4 text-amber-500" />No company chosen<Count n={tree.unfiled} warn={tree.unfiled > 0} /></button>
            {tree.empty > 0 && <button type="button" onClick={() => setSel({ kind: 'empty' })} className={sel_cls(sel.kind === 'empty')} style={sel.kind === 'empty' ? { borderLeftColor: NAVY } : undefined}><Folder className="h-4 w-4 text-slate-300" />Empty recordings<Count n={tree.empty} /></button>}
          </div>
          {sel.kind === 'unfiled' && rows.length > 0 && (
            <div className="mt-3 border border-dashed border-amber-500 bg-amber-50 dark:bg-amber-950/30 p-2.5 text-xs text-amber-900 dark:text-amber-200">
              <p className="font-bold mb-1">File these {rows.length} meetings</p>
              <p className="mb-2">Pick a company and meeting type. Each meeting is named "Type of Company".</p>
              <FileEditor ids={rows.map((r) => r.id)} label={`Apply to all ${rows.length}`} onDone={refresh} />
            </div>
          )}
          {sel.kind === 'empty' && rows.length > 0 && (
            <div className="mt-3"><Button onClick={purge} variant="outline" className="rounded-none text-red-600 border-red-300" data-testid="purge-empty"><Trash2 className="h-4 w-4 mr-1.5" />Delete all {rows.length} empty recordings</Button></div>
          )}
        </Box>

        {/* Meetings in the selected folder */}
        <Box title={heading} right={<span className="text-[11px] text-slate-500">{rows.length}</span>}>
          <div className="relative mb-2"><Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search in transcripts and minutes…" className="w-full border border-slate-300 dark:border-slate-600 dark:bg-slate-900 pl-8 pr-2 py-2 text-sm rounded-none" /></div>
          {loading ? <div className="flex justify-center p-6"><Loader2 className="h-5 w-5 animate-spin" style={{ color: NAVY }} /></div> : rows.length ? (
            <div className="-mx-1 max-h-[600px] overflow-y-auto">
              {grouped.map((g) => (
                <div key={g.m}>
                  <p className="text-[10px] tracking-widest font-bold text-slate-400 bg-slate-50 dark:bg-slate-800 px-3 py-1.5">{g.m}</p>
                  {g.items.map((r) => (
                    <button key={r.id} type="button" onClick={() => setParams({ open: r.id })} data-testid="meeting-row"
                      className={`w-full text-left px-3 py-2.5 border-b border-slate-100 dark:border-slate-700 border-l-[3px] ${openId === r.id ? 'bg-[#e8f0fa] dark:bg-slate-800' : 'border-l-transparent hover:bg-slate-50 dark:hover:bg-slate-800'}`} style={openId === r.id ? { borderLeftColor: NAVY } : undefined}>
                      <p className="font-semibold text-sm truncate">{r.title}</p>
                      <p className="text-[11px] text-slate-500 mt-0.5">{fmtWhen(r.created_at)} · {fmtDur(r.duration_sec)}{sel.kind === 'all' && r.client_name ? ` · ${r.client_name}` : ''}</p>
                      <div className="flex flex-wrap gap-1.5 mt-1.5">
                        <span className={`text-[10.5px] px-1.5 border ${r.minutes ? 'text-green-700 border-green-300 bg-green-50' : 'text-amber-700 border-amber-300 bg-amber-50'}`}>{r.minutes ? 'Minutes ✓' : 'No minutes'}</span>
                        {(r.applied?.tasks?.length || 0) > 0 && <span className="text-[10.5px] px-1.5 border border-slate-300 text-slate-600">{r.applied.tasks.length} task{r.applied.tasks.length === 1 ? '' : 's'}</span>}
                        {(r.applied?.leads?.length || 0) > 0 && <span className="text-[10.5px] px-1.5 border border-slate-300 text-slate-600">{r.applied.leads.length} lead{r.applied.leads.length === 1 ? '' : 's'}</span>}
                      </div>
                    </button>
                  ))}
                </div>
              ))}
            </div>
          ) : <p className="text-sm text-slate-500">No meetings here.</p>}
        </Box>

        {/* Opened meeting */}
        <div className="min-w-0 space-y-3">
          {open ? (
            <>
              <Box>
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  <span className="text-xs font-bold tracking-wide" style={{ color: NAVY }}>FILED UNDER</span>
                  {!editing ? (<>
                    <span className="font-semibold">{open.client_name || 'No company chosen'}</span>{open.meeting_type && <span className="text-slate-500">· {open.meeting_type}</span>}
                    <Button variant="outline" onClick={() => setEditing(true)} className="rounded-none h-8 ml-auto" data-testid="change-company">{open.client_name ? 'Change company' : 'Choose company'}</Button>
                  </>) : <FileEditor key={open.id} initial={open} ids={[open.id]} label="Apply" onDone={refresh} onCancel={() => setEditing(false)} />}
                </div>
              </Box>
              <SessionPanel key={open.id} session={open} />
            </>
          ) : <Box><p className="text-sm text-slate-500">Select a meeting to read its transcript, prepare minutes and add tasks and leads.</p></Box>}
        </div>
      </div>
    </div>
  );
}
