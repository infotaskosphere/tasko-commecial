// Classify by party: lines still waiting for a head are grouped by who they are from/to. Pick a head once per
// party and every line of that party is classified; Finix remembers the party for future uploads.
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { ArrowLeft, Check, CheckCircle2, Landmark, ListChecks, Search, Sparkles, Users } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useDark } from '@/hooks/useDark';
import api from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { MiniLoader } from '@/components/ui/GifLoader.jsx';
import HeadPicker from '@/components/finix/HeadPicker.jsx';

const PAGE_SIZES = [25, 50, 100];
const NEW_HEAD = '__new__';
const NEW_HEAD_TYPES = [
  { id: 'expense', title: 'Expense', sub: 'operating_expense', range: [5000, 6000] },
  { id: 'income', title: 'Income', sub: 'other_income', range: [4000, 5000] },
  { id: 'asset', title: 'Asset', sub: 'current_asset', range: [1000, 2000] },
  { id: 'liability', title: 'Liability', sub: 'current_liability', range: [2000, 3000] },
  { id: 'equity', title: 'Capital & Drawings', sub: 'equity', range: [3000, 4000] },
];
const APP_FONT = { fontFamily: 'inherit' };
const pageBtn = (on) => ({ ...APP_FONT, minWidth: 30, height: 28, padding: '0 8px', fontSize: 12, fontWeight: 700, borderRadius: 0,
  border: `1px solid ${on ? '#1f6fb2' : '#cbd5e1'}`, background: on ? '#1f6fb2' : '#fff', color: on ? '#fff' : '#334155' });
const CHANNEL = { upi: 'UPI', neft: 'NEFT', rtgs: 'RTGS', imps: 'IMPS', card: 'Card', mandate: 'Mandate', other: 'Other' };
const money = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const TYPE_TITLE = { asset: 'Assets', liability: 'Liabilities', equity: 'Capital & Drawings', income: 'Income', revenue: 'Income', expense: 'Expenses' };
const TYPE_ORDER = ['asset', 'liability', 'equity', 'income', 'revenue', 'expense'];
const fmtDate = (d) => { try { return new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }); } catch { return d || ''; } };

function Tick({ on, onClick, label }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} aria-pressed={on}
      style={{ ...APP_FONT, width: 18, height: 18, border: `1.5px solid ${on ? '#16a34a' : '#94a3b8'}`, background: on ? '#16a34a' : '#fff', color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', borderRadius: 0, padding: 0 }}>
      {on ? <Check size={12} strokeWidth={3} /> : null}
    </button>
  );
}

export default function ClassifyByParty({ account, ledgers = [], onBack, onChanged, onHeadAdded }) {
  const isDark = useDark();
  const [detail, setDetail] = useState(null);
  const [newHead, setNewHead] = useState(null); // { group, name, type, code }
  const [savingHead, setSavingHead] = useState(false);
  const [recent, setRecent] = useState([]);
  const [loading, setLoading] = useState(true);
  const [groups, setGroups] = useState([]);
  const [lineCount, setLineCount] = useState(0);
  const [picks, setPicks] = useState({});
  const [ticked, setTicked] = useState({});
  const [learn, setLearn] = useState(true);
  const [dir, setDir] = useState('all');
  const [onlyHint, setOnlyHint] = useState(false);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState({ parties: 0, lines: 0 });

  const gid = (g) => `${g.direction}|${g.key}`;

  const load = useCallback(async (keep = false) => {
    if (!keep) setLoading(true);
    try {
      const { data } = await api.get(`/bank-accounts/${account.id}/party-groups`);
      const list = data.groups || [];
      setGroups(list);
      setLineCount(data.lines || 0);
      const pre = {};
      list.forEach((g) => { if (g.hint?.coa_account_id) pre[`${g.direction}|${g.key}`] = g.hint.coa_account_id; });
      const present = new Set(list.map((g) => `${g.direction}|${g.key}`));
      if (keep) {
        // Keep what you already chose and ticked for the parties still waiting; drop only the ones just classified.
        setPicks((old) => { const n = { ...pre }; Object.keys(old).forEach((k) => { if (present.has(k) && old[k]) n[k] = old[k]; }); return n; });
        setTicked((old) => { const n = {}; Object.keys(old).forEach((k) => { if (present.has(k) && old[k]) n[k] = true; }); return n; });
      } else {
        setPicks(pre);
        setTicked({});
      }
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not load the parties');
    } finally { setLoading(false); }
  }, [account.id]);
  useEffect(() => { load(false); }, [load]);
  useEffect(() => { setPage(1); }, [dir, onlyHint, search, pageSize]);

  const heads = useMemo(() => {
    const by = {};
    (ledgers || []).filter((a) => a && a.id && a.type !== 'suspense' && !['9998', '1010'].includes(String(a.code)) && a.is_active !== false).forEach((a) => {
      (by[a.type] = by[a.type] || []).push(a);
    });
    Object.values(by).forEach((l) => l.sort((x, y) => String(x.name).localeCompare(String(y.name))));
    return by;
  }, [ledgers]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return groups.filter((g) => (dir === 'all' || g.direction === dir)
      && (!onlyHint || g.hint)
      && (!q || `${g.party} ${g.sample} ${g.key}`.toLowerCase().includes(q)));
  }, [groups, dir, onlyHint, search]);
  const pageCount = Math.max(1, Math.ceil(visible.length / pageSize));
  const curPage = Math.min(page, pageCount);
  const shown = visible.slice((curPage - 1) * pageSize, curPage * pageSize);
  const pageNumbers = (() => {
    const out = [];
    for (let i = 1; i <= pageCount; i += 1) {
      if (i === 1 || i === pageCount || Math.abs(i - curPage) <= 1) out.push(i);
      else if (out[out.length - 1] !== '…') out.push('…');
    }
    return out;
  })();

  const repeatLines = useMemo(() => groups.filter((g) => g.count >= 2).reduce((s, g) => s + g.count, 0), [groups]);
  const autoPct = lineCount ? Math.round((repeatLines / lineCount) * 100) : 0;
  const readyIds = useMemo(() => groups.filter((g) => ticked[gid(g)] && picks[gid(g)]), [groups, ticked, picks]);
  const readyLines = readyIds.reduce((s, g) => s + g.count, 0);

  const setPick = (g, v) => {
    setPicks((p) => ({ ...p, [gid(g)]: v }));
    setTicked((t) => ({ ...t, [gid(g)]: !!v }));
  };

  const nextCode = (typeId) => {
    const t = NEW_HEAD_TYPES.find((x) => x.id === typeId) || NEW_HEAD_TYPES[0];
    const used = (ledgers || []).map((a) => Number(a.code)).filter((c) => c >= t.range[0] && c < t.range[1]);
    const next = used.length ? Math.max(...used) + 10 : t.range[0] + 100;
    return String(Math.min(next, t.range[1] - 1));
  };
  const openNewHead = (g, text = '') => setNewHead({ group: g, name: text || '', type: g.direction === 'credit' ? 'income' : 'expense', code: nextCode(g.direction === 'credit' ? 'income' : 'expense') });
  const saveNewHead = async () => {
    if (!newHead.name.trim() || !newHead.code.trim()) { toast.error('Name and code are required'); return; }
    const t = NEW_HEAD_TYPES.find((x) => x.id === newHead.type) || NEW_HEAD_TYPES[0];
    setSavingHead(true);
    try {
      const { data } = await api.post('/chart-of-accounts', { company_id: account.company_id || '', code: newHead.code.trim(), name: newHead.name.trim(), type: t.id, sub_type: t.sub });
      toast.success(`Head "${data.name}" created`);
      onHeadAdded && onHeadAdded(data);
      setPick(newHead.group, data.id);
      setRecent((r) => [data.id, ...r.filter((x) => x !== data.id)].slice(0, 6));
      setRecent((r) => [data.id, ...r.filter((x) => x !== data.id)].slice(0, 6));
      setNewHead(null);
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not create the head');
    } finally { setSavingHead(false); }
  };

  const apply = async (list) => {
    if (!list.length || busy) return;
    setBusy(true);
    try {
      const { data } = await api.post(`/bank-accounts/${account.id}/classify-parties`, {
        items: list.map((g) => ({ txn_ids: g.txn_ids, coa_account_id: picks[gid(g)] })), learn,
      });
      setDone((d) => ({ parties: d.parties + list.length, lines: d.lines + (data.classified || 0) }));
      if (data.failed) toast.warning(`${data.classified} lines classified · ${data.failed} could not be posted`);
      else toast.success(`${data.classified} lines classified${learn ? ' · Finix will remember these parties' : ''}`);
      setRecent((r) => [...new Set([...list.map((g) => picks[gid(g)]), ...r])].filter(Boolean).slice(0, 6));
      await load(true);
      onChanged && onChanged();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not classify these parties');
    } finally { setBusy(false); }
  };

  const stat = (label, value, Icon, bg, tone) => (
    <div className={`border p-4 shadow-sm ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`} style={{ minWidth: 200 }}>
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-[10px] uppercase tracking-widest font-bold text-slate-400">{label}</p>
          <p className={`text-xl font-bold mt-1 ${tone || (isDark ? 'text-slate-100' : 'text-slate-900')}`}>{value}</p>
        </div>
        <div className="h-10 w-10 flex items-center justify-center text-white shrink-0" style={{ background: bg }}><Icon className="h-5 w-5" /></div>
      </div>
    </div>
  );
  const pill = (on, text, click) => (
    <button type="button" key={text} onClick={click}
      style={{ ...APP_FONT, padding: '4px 10px', border: `1px solid ${on ? '#1f6fb2' : '#cbd5e1'}`, background: on ? '#1f6fb2' : '#fff', color: on ? '#fff' : '#334155', fontWeight: 700, fontSize: 11, borderRadius: 0 }}>{text}</button>
  );
  const applyBtn = (g) => {
    const ready = !!picks[gid(g)];
    return (
      <button type="button" disabled={!ready || busy} onClick={() => apply([g])}
        style={{ ...APP_FONT, width: 96, height: 32, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 4, fontWeight: 700, fontSize: 12, borderRadius: 0,
          background: ready ? '#0d3b66' : '#fff', color: ready ? '#fff' : '#94a3b8', border: `1px solid ${ready ? '#0d3b66' : '#cbd5e1'}`, cursor: ready ? 'pointer' : 'not-allowed' }}>
        <Check size={13} strokeWidth={3} /> Apply
      </button>
    );
  };

  return (
    <div className="space-y-3 w-full" data-testid="classify-by-party">
      <div style={{ background: 'linear-gradient(135deg,#0d3b66,#1f6fb2)' }}>
        <div className="p-5 md:p-6 flex flex-col md:flex-row md:items-center justify-between gap-4 text-white">
        <div className="flex items-start gap-4 min-w-0 flex-1">
          <div className="h-12 w-12 border border-white/30 bg-white/15 flex items-center justify-center shrink-0"><Landmark className="h-6 w-6" /></div>
          <div className="min-w-0">
            <p className="text-xs uppercase tracking-[0.25em] text-blue-100 font-bold">Finix · Bank Accounts</p>
            <h1 className="text-2xl md:text-3xl font-bold tracking-tight mt-1">Classify by party</h1>
            <p className="text-sm text-blue-100 mt-1 max-w-2xl">Pick a head once per party — every line from that party is classified, and Finix remembers it for next time.</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 shrink-0">
          <Button onClick={onBack} variant="outline" className="shrink-0 whitespace-nowrap bg-white/10 border-white/25 text-white hover:bg-white/20"><ArrowLeft className="h-4 w-4 mr-2" /> Back to transactions</Button>
        </div>
        </div>
      </div>

      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        {stat('Lines waiting', lineCount, ListChecks, '#1f6fb2')}
        {stat('Parties', groups.length, Users, '#0d3b66')}
        {stat('Classified this session', `${done.parties} parties · ${done.lines} lines`, CheckCircle2, '#16a34a')}
        {stat('Will be auto next time', `~${autoPct}%`, Sparkles, '#7c3aed')}
      </div>

      <div className="flex flex-wrap items-center gap-2 bg-white border border-slate-200 p-3">
        <div className="relative">
          <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search party…" className="pl-8 h-8 text-xs w-64" />
        </div>
        {pill(dir === 'all', 'All', () => setDir('all'))}
        {pill(dir === 'debit', 'Debits', () => setDir('debit'))}
        {pill(dir === 'credit', 'Credits', () => setDir('credit'))}
        {pill(onlyHint, 'Has suggestion', () => setOnlyHint((v) => !v))}
        <span className="flex-1" />
        <span className="text-xs text-slate-500">Apply to future uploads</span>
        <button type="button" onClick={() => setLearn((v) => !v)} className={`roles-toggle-switch ${learn ? 'is-checked' : ''}`} aria-pressed={learn} aria-label="Apply to future uploads" title="Apply to future uploads">
          <span className="roles-toggle-knob" />
        </button>
      </div>

      <div className="bg-white border border-slate-200 overflow-x-auto">
        {loading ? (
          <div className="p-10 text-center"><MiniLoader height={24} /></div>
        ) : visible.length === 0 ? (
          <div className="py-14 text-center">
            <p className="text-sm font-semibold text-slate-500">{groups.length ? 'No party matches this filter' : 'Every line is classified'}</p>
            <p className="text-xs text-slate-400 mt-1">{groups.length ? 'Clear the search or filter to see the rest.' : 'Nothing is waiting for a head.'}</p>
          </div>
        ) : (
          <table className="w-full text-sm" style={{ minWidth: 860 }}>
            <thead>
              <tr className={`text-left text-[10px] uppercase tracking-widest font-bold text-slate-400 ${isDark ? 'bg-slate-800' : 'bg-slate-50'}`}>
                <th className="p-3" style={{ width: 40 }}>
                  <Tick on={shown.length > 0 && shown.every((g) => ticked[gid(g)])} label="Tick all shown"
                    onClick={() => { const all = shown.every((g) => ticked[gid(g)]); setTicked((t) => { const n = { ...t }; shown.forEach((g) => { n[gid(g)] = !all; }); return n; }); }} />
                </th>
                <th className="p-3">PARTY (FROM NARRATION)</th>
                <th className="p-3">CHANNEL</th>
                <th className="p-3 text-right">LINES</th>
                <th className="p-3 text-right">TOTAL</th>
                <th className="p-3">CLASSIFY AS</th>
                <th className="p-3" style={{ width: 120 }} />
              </tr>
            </thead>
            <tbody>
              {shown.map((g) => {
                const id = gid(g);
                const pick = picks[id] || '';
                return (
                  <tr key={id} className="border-t border-slate-100 align-middle">
                    <td className="p-3"><Tick on={!!ticked[id]} label={`Tick ${g.party}`} onClick={() => setTicked((t) => ({ ...t, [id]: !t[id] }))} /></td>
                    <td className="p-3 min-w-0">
                      <p className={`text-sm font-semibold truncate ${isDark ? 'text-slate-100' : 'text-slate-900'}`} style={{ maxWidth: 280 }}>{g.party || 'Unknown'}</p>
                      <p className="text-xs text-slate-400 mt-0.5 truncate" style={{ maxWidth: 280 }}>{g.sample}</p>
                    </td>
                    <td className="p-3"><span style={{ fontSize: 10, fontWeight: 700, padding: '2px 7px', background: '#e0f2fe', color: '#075985' }}>{CHANNEL[g.channel] || g.channel}</span></td>
                    <td className="p-3 text-right">{g.count}</td>
                    <td className="p-3 text-right">
                      <button type="button" onClick={() => setDetail(g)} title="See every line" className="font-bold underline decoration-dotted underline-offset-4"
                        style={{ ...APP_FONT, color: g.direction === 'debit' ? '#e11d48' : '#059669', whiteSpace: 'nowrap', background: 'none', border: 0, padding: 0 }}>
                        {g.direction === 'debit' ? '− ' : '+ '}{money(g.total)}
                      </button>
                    </td>
                    <td className="p-3">
                      <HeadPicker heads={heads} value={pick} ariaLabel={`Head for ${g.party}`} direction={g.direction}
                        suggestedId={g.hint?.coa_account_id} recentIds={recent}
                        onChange={(v) => setPick(g, v)} onAddNew={(text) => openNewHead(g, text)} />
                      <div className="text-xs text-slate-400 mt-1">
                        {g.hint ? (g.hint.source === 'learned' ? 'Taught earlier' : 'Suggested from narration') : (g.category ? `Looks like ${g.category}` : 'No suggestion')}
                      </div>
                    </td>
                    <td className="p-3">{applyBtn(g)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
      {!loading && visible.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 px-1 text-xs text-slate-500" data-testid="party-pagination">
          <span>Showing {(curPage - 1) * pageSize + 1}–{Math.min(curPage * pageSize, visible.length)} of {visible.length} parties</span>
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1">Rows</span>
            <select value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} aria-label="Rows per page"
              style={{ ...APP_FONT, height: 28, border: '1px solid #cbd5e1', background: '#fff', fontSize: 12, padding: '0 6px', borderRadius: 0 }}>
              {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
            <span style={{ width: 8 }} />
            <button type="button" disabled={curPage <= 1} onClick={() => setPage(curPage - 1)} style={{ ...pageBtn(false), opacity: curPage <= 1 ? 0.45 : 1 }}>Prev</button>
            {pageNumbers.map((n, i) => (n === '…'
              ? <span key={`d${i}`} style={{ padding: '0 4px' }}>…</span>
              : <button type="button" key={n} onClick={() => setPage(n)} aria-current={n === curPage ? 'page' : undefined} style={pageBtn(n === curPage)}>{n}</button>))}
            <button type="button" disabled={curPage >= pageCount} onClick={() => setPage(curPage + 1)} style={{ ...pageBtn(false), opacity: curPage >= pageCount ? 0.45 : 1 }}>Next</button>
          </span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 text-white p-3 px-4" style={{ background: '#0d3b66', borderTop: '3px solid #1f6fb2' }}>
        <span className="text-sm"><b>{readyIds.length} {readyIds.length === 1 ? 'party' : 'parties'} ready</b> · {readyLines} lines</span>
        <span className="flex items-center gap-2">
          <Button variant="outline" onClick={() => setTicked({})} disabled={!Object.values(ticked).some(Boolean)} className="bg-white text-[#0d3b66] border-white h-9">Clear</Button>
          <Button onClick={() => apply(readyIds)} disabled={!readyIds.length || busy} className="h-9 font-bold" style={{ background: '#16a34a', color: '#fff' }}>
            {busy ? <MiniLoader height={16} /> : <><Check className="h-4 w-4 mr-1" /> Apply to selected{learn ? ' & teach Finix' : ''}</>}
          </Button>
        </span>
      </div>

      <Dialog open={!!newHead} onOpenChange={(o) => { if (!o) setNewHead(null); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader><DialogTitle>Add new head</DialogTitle></DialogHeader>
          {newHead && (
            <div className="space-y-3">
              <div>
                <p className="text-[10px] uppercase tracking-widest font-bold text-slate-400 mb-1">Name</p>
                <Input autoFocus value={newHead.name} onChange={(e) => setNewHead((h) => ({ ...h, name: e.target.value }))} placeholder="e.g. Trademark Filing Fees" className="text-sm" />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <p className="text-[10px] uppercase tracking-widest font-bold text-slate-400 mb-1">Group</p>
                  <select value={newHead.type} onChange={(e) => setNewHead((h) => ({ ...h, type: e.target.value, code: nextCode(e.target.value) }))}
                    className="w-full text-sm border border-slate-300 bg-white px-2" style={{ ...APP_FONT, height: 36 }}>
                    {NEW_HEAD_TYPES.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
                  </select>
                </div>
                <div>
                  <p className="text-[10px] uppercase tracking-widest font-bold text-slate-400 mb-1">Code</p>
                  <Input value={newHead.code} onChange={(e) => setNewHead((h) => ({ ...h, code: e.target.value }))} className="text-sm" />
                </div>
              </div>
              <p className="text-xs text-slate-400">The head is added to the Chart of Accounts and chosen for this party.</p>
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={() => setNewHead(null)}>Cancel</Button>
                <Button onClick={saveNewHead} disabled={savingHead}>{savingHead ? <MiniLoader height={16} /> : <><Check className="h-4 w-4 mr-1" /> Create head</>}</Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={!!detail} onOpenChange={(o) => { if (!o) setDetail(null); }}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{detail?.party} · {detail?.count} lines · {detail ? `${detail.direction === 'debit' ? '− ' : '+ '}${money(detail.total)}` : ''}</DialogTitle>
          </DialogHeader>
          <div className="max-h-[60vh] overflow-y-auto border border-slate-200 divide-y divide-slate-100" data-testid="party-lines">
            {(detail?.lines || []).map((l) => (
              <div key={l.id} className="flex items-start gap-3 p-3">
                <span className="text-xs font-semibold text-slate-500 shrink-0" style={{ width: 92 }}>{fmtDate(l.date)}</span>
                <span className="text-xs text-slate-700 flex-1 min-w-0 break-words">{l.description}</span>
                <span className="text-sm font-bold shrink-0" style={{ color: detail.direction === 'debit' ? '#e11d48' : '#059669' }}>{money(l.amount)}</span>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
