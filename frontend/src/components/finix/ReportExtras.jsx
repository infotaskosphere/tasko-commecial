// Report tabs that read finished figures from the books engine: Cash Flow (indirect),
// Notes to Accounts and Related Parties. They show what the server returned and register
// the same rows for Excel / Word / PDF export, so the file always matches the screen.
import React, { useEffect, useState } from 'react';
import api from '@/lib/api';

const inr = (n) => Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const Card = ({ isDark, title, children }) => (
  <div className={`border p-4 ${isDark ? 'bg-slate-800 border-slate-700 text-slate-100' : 'bg-white border-slate-200 text-slate-900'}`}>
    {title && <h3 className="font-bold mb-3">{title}</h3>}
    {children}
  </div>
);

const Table = ({ columns, rows, isDark }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-sm">
      <thead><tr className={isDark ? 'bg-slate-900/60' : 'bg-slate-50'}>
        {columns.map((c, i) => <th key={c} className={`px-3 py-2 text-[11px] uppercase tracking-wider text-slate-400 ${i ? 'text-right' : 'text-left'}`}>{c}</th>)}
      </tr></thead>
      <tbody className={`divide-y ${isDark ? 'divide-slate-700' : 'divide-slate-100'}`}>
        {rows.map((r, i) => (
          <tr key={i}>{r.map((c, j) => <td key={j} className={`px-3 py-2 ${j ? 'text-right tabular-nums' : ''}`}>{typeof c === 'number' ? inr(c) : c}</td>)}</tr>
        ))}
      </tbody>
    </table>
  </div>
);

export function CashFlowIndirect({ isDark, data, subtitle, onReport }) {
  const cf = data?.mis?.cash_flow;
  const rows = cf ? [
    ['Net cash from operating activities', cf.operating],
    ['Net cash from investing activities', cf.investing],
    ['Net cash from financing activities', cf.financing],
    ['Net increase / (decrease) in cash', cf.net],
    ['Cash and cash equivalents at the start', cf.opening_cash],
    ['Cash and cash equivalents at the end', cf.closing_cash],
  ] : [];
  useEffect(() => {
    onReport?.(cf ? { title: 'Cash Flow Statement (Indirect method)', subtitle, columns: ['Particulars', 'Amount (Rs)'], rows } : null);
  }, [data, subtitle]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!cf) return <Card isDark={isDark}><p className="text-sm text-slate-400">No cash flow found for this period.</p></Card>;
  return (
    <Card isDark={isDark} title="Cash Flow Statement — Indirect method">
      <Table isDark={isDark} columns={['Particulars', 'Amount (Rs)']} rows={rows} />
      <p className={`text-xs mt-3 ${cf.reconciles ? 'text-emerald-600' : 'text-rose-600'}`}>
        {cf.reconciles ? 'Ties to the change in cash and bank balances.' : `Does not tie to the change in cash and bank balances (difference Rs ${inr(cf.difference)}). Check for entries without a classified account.`}
      </p>
    </Card>
  );
}

function useFetch(url, params, enabled) {
  const [state, setState] = useState({ loading: true, data: null, error: '' });
  const key = JSON.stringify(params);
  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    setState({ loading: true, data: null, error: '' });
    api.get(url, { params }).then((r) => live && setState({ loading: false, data: r.data, error: '' }))
      .catch((e) => live && setState({ loading: false, data: null, error: e?.response?.data?.detail || 'Could not load this report.' }));
    return () => { live = false; };
  }, [url, key, enabled]); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}

export function NotesToAccounts({ isDark, companyId, fy, subtitle, onReport }) {
  const { loading, data, error } = useFetch('/accounting-books/notes', { company_id: companyId, fy }, !!companyId);
  const sections = data?.sections || [];
  useEffect(() => {
    if (!sections.length) { onReport?.(null); return; }
    const rows = [];
    sections.forEach((s, i) => {
      rows.push([`${i + 1}. ${s.title}`, s.standard || '', s.status || '']);
      if (s.text) rows.push(['', s.text, '']);
      if (s.kind === 'table') { rows.push(s.columns); (s.rows || []).forEach((r) => rows.push(r)); }
      if (s.kind === 'policies') (s.policies || []).forEach((p) => rows.push([p.title, p.text, p.standard || '']));
    });
    const width = Math.max(3, ...rows.map((r) => r.length));
    onReport?.({ title: 'Notes to Accounts', subtitle, columns: Array.from({ length: width }, (_, i) => (i === 0 ? 'Note' : i === 1 ? 'Details' : '')), rows: rows.map((r) => [...r, ...Array(width - r.length).fill('')]) });
  }, [data, subtitle]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!companyId) return <Card isDark={isDark}><p className="text-sm text-amber-600">Pick a single company to prepare its Notes to Accounts.</p></Card>;
  if (loading) return <Card isDark={isDark}><p className="text-sm text-slate-400">Preparing notes…</p></Card>;
  if (error) return <Card isDark={isDark}><p className="text-sm text-rose-600">{error}</p></Card>;
  return (
    <div className="space-y-3">
      {sections.map((s, i) => (
        <Card key={`${s.title}-${i}`} isDark={isDark} title={`${i + 1}. ${s.title}`}>
          {s.standard && <p className="text-[11px] text-slate-400 -mt-2 mb-2">{s.standard}</p>}
          {s.kind === 'table' && <Table isDark={isDark} columns={s.columns || []} rows={s.rows || []} />}
          {s.kind === 'policies' && (s.policies || []).map((p) => (
            <div key={p.key} className="mb-2"><p className="text-sm font-semibold">{p.title}</p><p className="text-sm text-slate-500">{p.text}</p></div>
          ))}
          {s.text && <p className="text-sm text-slate-500 mt-2">{s.text}</p>}
          {s.hint && <p className="text-xs text-amber-600 mt-2">{s.hint}</p>}
          {s.status === 'needs_input' && <p className="text-xs font-semibold text-amber-600 mt-2">Needs input before this note is complete.</p>}
        </Card>
      ))}
      {!sections.length && <Card isDark={isDark}><p className="text-sm text-slate-400">No notes found.</p></Card>}
    </div>
  );
}

export function RelatedParties({ isDark, companyId, fy, subtitle, onReport }) {
  const { loading, data, error } = useFetch('/accounting-books/standards/related-parties/disclosure', { company_id: companyId, fy }, !!companyId);
  const rows = [];
  (data?.groups || []).forEach((g) => (g.parties || []).forEach((p) => {
    if (!p.transactions?.length) rows.push([g.label, p.party, '—', 0, p.outstanding]);
    p.transactions.forEach((t, i) => rows.push([g.label, p.party, t.label, t.amount, i === 0 ? p.outstanding : '']));
  }));
  const columns = ['Relationship', 'Party', 'Nature of transaction', 'Amount (Rs)', 'Outstanding (Rs)'];
  useEffect(() => {
    onReport?.(rows.length ? { title: 'Related Party Transactions', subtitle, columns, rows } : null);
  }, [data, subtitle]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!companyId) return <Card isDark={isDark}><p className="text-sm text-amber-600">Pick a single company to see its related party disclosure.</p></Card>;
  if (loading) return <Card isDark={isDark}><p className="text-sm text-slate-400">Loading…</p></Card>;
  if (error) return <Card isDark={isDark}><p className="text-sm text-rose-600">{error}</p></Card>;
  return (
    <Card isDark={isDark} title={`Related Party Transactions${data?.standard ? ` — ${data.standard}` : ''}`}>
      {rows.length ? <Table isDark={isDark} columns={columns} rows={rows} /> : <p className="text-sm text-slate-400">No related party transactions recorded for this year.</p>}
      {data?.kmp_remuneration > 0 && <p className="text-sm mt-3">Key management personnel remuneration: Rs {inr(data.kmp_remuneration)}</p>}
      {(data?.notes || []).map((n) => <p key={n} className="text-xs text-slate-400 mt-2">{n}</p>)}
    </Card>
  );
}
