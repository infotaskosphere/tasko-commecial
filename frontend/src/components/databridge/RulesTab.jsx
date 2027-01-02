// Databridge: Mapping rules. What Databridge learned from your choices; remove any that are wrong.
import React, { useCallback, useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, fmtWhen } from './api';
import { useDb } from './DbContext';
import { Btn, Card, Chip, Empty, Seg, Th, inputCls } from './ui';

const KIND = { party_ledger: 'Invoice party', party_ledger_return: 'Returns party', bank_ledger: 'Bank line', excel_mapping: 'Excel columns' };

function summary(r) {
  const v = r.value || {};
  if (r.kind === 'bank_ledger') return `Post to ${v.ledger || '?'}${v.vtype === 'Contra' ? ' as a Contra' : ''}`;
  if (r.kind === 'excel_mapping') return `${Object.keys(v.mapping || {}).length} columns matched`;
  const parts = Object.entries(v).filter(([, x]) => x).map(([k, x]) => `${k === 'party' ? 'Party' : k === 'purchase' ? 'Purchase' : k === 'sales' ? 'Sales' : k.toUpperCase()}: ${x}`);
  return parts.join(' · ') || '—';
}

export default function RulesTab({ onChanged }) {
  const { clientId } = useDb();
  const [kind, setKind] = useState('');
  const [rules, setRules] = useState([]);
  const [q, setQ] = useState('');
  const load = useCallback(async () => {
    if (!clientId) return;
    try { setRules((await dbApi.rules(clientId, kind)).rules || []); } catch (e) { toast.error(errText(e, 'Could not load the rules.')); }
  }, [clientId, kind]);
  useEffect(() => { load(); }, [load]);

  const shown = rules.filter((r) => !q.trim() || `${r.label} ${r.key} ${summary(r)}`.toLowerCase().includes(q.trim().toLowerCase()));

  async function remove(r) {
    if (!window.confirm(`Forget this rule for ${r.label || r.key}? Next time Databridge will ask again.`)) return;
    try { await dbApi.deleteRule(r.id); toast.success('Rule removed.'); await load(); onChanged(); } catch (e) { toast.error(errText(e)); }
  }

  return (
    <Card title="Mapping rules" padded={false}
      right={(
        <>
          <Seg label="Rule type" value={kind} onChange={setKind} options={[{ value: '', label: 'All' }, { value: 'party_ledger', label: 'Invoice parties' }, { value: 'bank_ledger', label: 'Bank lines' }, { value: 'excel_mapping', label: 'Excel columns' }]} />
          <input className={`${inputCls} h-8 w-52 text-xs`} aria-label="Search rules" placeholder="Search rules" value={q} onChange={(e) => setQ(e.target.value)} />
        </>
      )}>
      {shown.length === 0 ? <Empty title="No rules yet" hint="When you choose a ledger and leave 'remember' ticked, Databridge keeps it here and uses it next time, so you decide once per party." /> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm" data-testid="db-rules-table">
            <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Type</Th><Th>Applies to</Th><Th>What it does</Th><Th right>Used</Th><Th>Last changed</Th><th className="w-10" /></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id} className="border-b border-slate-100">
                  <td className="px-3 py-2.5"><Chip tone="blue">{KIND[r.kind] || r.kind}</Chip></td>
                  <td className="px-3 py-2.5 font-semibold">{r.label || String(r.key).split(':').slice(1).join(':')}<span className="block font-mono text-[11px] font-normal text-slate-400">{r.key}</span></td>
                  <td className="px-3 py-2.5 text-[13px]">{summary(r)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{r.times_used || 1}×</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-500">{fmtWhen(r.updated_at)}</td>
                  <td className="px-3 py-2.5"><Btn small kind="danger" aria-label={`Remove rule for ${r.label || r.key}`} onClick={() => remove(r)}><Trash2 className="h-3.5 w-3.5" /></Btn></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
