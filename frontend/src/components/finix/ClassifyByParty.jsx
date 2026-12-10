// Classify by party: lines still waiting for a head are grouped by who they are from/to. Pick a head once per
// party and every line of that party is classified; Finix remembers the party for future uploads.
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { ArrowLeft, Check, Landmark, Search } from 'lucide-react';
import api from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { MiniLoader } from '@/components/ui/GifLoader.jsx';

const PAGE = 40;
const CHANNEL = { upi: 'UPI', neft: 'NEFT', rtgs: 'RTGS', imps: 'IMPS', card: 'Card', mandate: 'Mandate', other: 'Other' };
const money = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const TYPE_TITLE = { expense: 'Expenses', revenue: 'Income', asset: 'Assets', liability: 'Liabilities' };

function Tick({ on, onClick, label }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} aria-pressed={on}
      style={{ width: 18, height: 18, border: `1.5px solid ${on ? '#16a34a' : '#94a3b8'}`, background: on ? '#16a34a' : '#fff', color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', borderRadius: 0, padding: 0 }}>
      {on ? <Check size={12} strokeWidth={3} /> : null}
    </button>
  );
}

export default function ClassifyByParty({ account, ledgers = [], onBack, onChanged }) {
  const [loading, setLoading] = useState(true);
  const [groups, setGroups] = useState([]);
  const [lineCount, setLineCount] = useState(0);
  const [picks, setPicks] = useState({});
  const [ticked, setTicked] = useState({});
  const [learn, setLearn] = useState(true);
  const [dir, setDir] = useState('all');
  const [onlyHint, setOnlyHint] = useState(false);
  const [search, setSearch] = useState('');
  const [limit, setLimit] = useState(PAGE);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState({ parties: 0, lines: 0 });

  const gid = (g) => `${g.direction}|${g.key}`;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get(`/bank-accounts/${account.id}/party-groups`);
      const list = data.groups || [];
      setGroups(list);
      setLineCount(data.lines || 0);
      const pre = {};
      list.forEach((g) => { if (g.hint?.coa_account_id) pre[`${g.direction}|${g.key}`] = g.hint.coa_account_id; });
      setPicks(pre);
      setTicked({});
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not load the parties');
    } finally { setLoading(false); }
  }, [account.id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setLimit(PAGE); }, [dir, onlyHint, search]);

  const heads = useMemo(() => {
    const by = {};
    (ledgers || []).filter((a) => a && a.id && a.type !== 'suspense' && a.is_active !== false).forEach((a) => {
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
  const shown = visible.slice(0, limit);

  const repeatLines = useMemo(() => groups.filter((g) => g.count >= 2).reduce((s, g) => s + g.count, 0), [groups]);
  const autoPct = lineCount ? Math.round((repeatLines / lineCount) * 100) : 0;
  const readyIds = useMemo(() => groups.filter((g) => ticked[gid(g)] && picks[gid(g)]), [groups, ticked, picks]);
  const readyLines = readyIds.reduce((s, g) => s + g.count, 0);

  const setPick = (g, v) => {
    setPicks((p) => ({ ...p, [gid(g)]: v }));
    setTicked((t) => ({ ...t, [gid(g)]: !!v }));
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
      await load();
      onChanged && onChanged();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Could not classify these parties');
    } finally { setBusy(false); }
  };

  const stat = (label, value, color) => (
    <div style={{ background: '#fff', border: '1px solid #e2e8f0', padding: '10px 16px', minWidth: 170 }}>
      <span style={{ fontSize: 10, letterSpacing: '.1em', color: '#64748b', fontWeight: 700 }}>{label}</span>
      <b style={{ display: 'block', fontSize: 20, color: color || '#0f172a' }}>{value}</b>
    </div>
  );
  const pill = (on, text, click) => (
    <button type="button" key={text} onClick={click}
      style={{ padding: '4px 10px', border: `1px solid ${on ? '#1f6fb2' : '#cbd5e1'}`, background: on ? '#1f6fb2' : '#fff', color: on ? '#fff' : '#334155', fontWeight: 700, fontSize: 11, borderRadius: 0 }}>{text}</button>
  );
  const applyBtn = (g) => {
    const ready = !!picks[gid(g)];
    return (
      <button type="button" disabled={!ready || busy} onClick={() => apply([g])}
        style={{ width: 96, height: 32, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 4, fontWeight: 700, fontSize: 12, borderRadius: 0,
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
            <h1 className="text-2xl font-bold tracking-tight mt-1">Classify by party</h1>
            <p className="text-sm text-blue-100 mt-1">Pick a head once per party — every line from that party is classified, and Finix remembers it for next time.</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 shrink-0">
          <Button onClick={onBack} variant="outline" className="shrink-0 whitespace-nowrap bg-white/10 border-white/25 text-white hover:bg-white/20"><ArrowLeft className="h-4 w-4 mr-2" /> Back to transactions</Button>
        </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {stat('LINES WAITING', lineCount)}
        {stat('PARTIES', groups.length)}
        {stat('CLASSIFIED THIS SESSION', `${done.parties} parties · ${done.lines} lines`, '#16a34a')}
        {stat('WILL BE AUTO NEXT TIME', `~${autoPct}%`)}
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
              <tr className="bg-slate-50 text-left" style={{ fontSize: 10, letterSpacing: '.1em', color: '#64748b' }}>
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
                      <b className="block truncate" style={{ maxWidth: 280 }}>{g.party || 'Unknown'}</b>
                      <div className="text-[11px] text-slate-500 truncate" style={{ maxWidth: 280 }}>{g.sample}</div>
                    </td>
                    <td className="p-3"><span style={{ fontSize: 10, fontWeight: 700, padding: '2px 7px', background: '#e0f2fe', color: '#075985' }}>{CHANNEL[g.channel] || g.channel}</span></td>
                    <td className="p-3 text-right">{g.count}</td>
                    <td className="p-3 text-right font-bold" style={{ color: g.direction === 'debit' ? '#e11d48' : '#059669', whiteSpace: 'nowrap' }}>{g.direction === 'debit' ? '− ' : '+ '}{money(g.total)}</td>
                    <td className="p-3">
                      <select value={pick} onChange={(e) => setPick(g, e.target.value)} aria-label={`Head for ${g.party}`}
                        style={{ width: 300, height: 32, border: `1px solid ${pick ? '#1f6fb2' : '#cbd5e1'}`, background: pick ? '#eff6ff' : '#fff', padding: '0 8px', fontSize: 12, fontWeight: pick ? 600 : 400, borderRadius: 0 }}>
                        <option value="">Choose head…</option>
                        {Object.entries(heads).map(([type, list]) => (
                          <optgroup key={type} label={TYPE_TITLE[type] || type}>
                            {list.map((a) => <option key={a.id} value={a.id} title={a.code ? `${a.code} · ${a.name}` : a.name}>{a.name}</option>)}
                          </optgroup>
                        ))}
                      </select>
                      <div className="text-[11px] text-slate-500 mt-0.5">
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
      {!loading && visible.length > shown.length && (
        <div className="text-xs text-slate-500 px-1 flex items-center gap-3">
          Showing {shown.length} of {visible.length} parties
          <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setLimit((n) => n + PAGE * 2)}>Show more</Button>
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
    </div>
  );
}
