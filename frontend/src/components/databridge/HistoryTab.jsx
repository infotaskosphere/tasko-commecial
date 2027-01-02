// Databridge: Export history. Every batch, and the way back: Undo (Finix) or Re-open for editing (Tally file).
import React, { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, downloadBatchFile, downloadBatchZip, errText, fmtWhen } from './api';
import { useDb } from './DbContext';
import { Btn, Card, Chip, Empty, Th } from './ui';

const KIND = { purchase: 'Purchase', sales: 'Sales', bank: 'Bank' };

export default function HistoryTab({ refreshKey, onChanged, onShow }) {
  const { clientId } = useDb();
  const [data, setData] = useState({ batches: [], total: 0 });
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    if (!clientId) return;
    try { setData(await dbApi.batches(clientId, page)); } catch (e) { toast.error(errText(e, 'Could not load the export history.')); }
  }, [clientId, page]);
  useEffect(() => { load(); }, [load, refreshKey]);
  useEffect(() => { setPage(1); }, [clientId]);

  async function act(b, what) {
    const sure = what === 'undo'
      ? `Take these ${b.count} entries out of ${b.finix_company_name || 'Finix'} again? The invoices go back to Ready so you can edit them.`
      : 'Re-open these entries for editing? This does not change Tally: delete what you imported there yourself before importing the corrected files.';
    if (!window.confirm(sure)) return;
    setBusy(b.id + what);
    try {
      if (what === 'undo') { const r = await dbApi.undoBatch(b.id); toast.success(`${r.entries_removed} entries removed from Finix.`); }
      else { await dbApi.reopenBatch(b.id); toast.success('Re-opened for editing.'); }
      await load(); onChanged();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(''); }
  }

  const status = (b) => {
    if (b.status === 'undone') return <Chip tone="grey">Undone</Chip>;
    if (b.status === 'reopened') return <Chip tone="grey">Re-opened</Chip>;
    if (b.test) return <Chip tone="amber">Test</Chip>;
    if (b.direct) {
      const t = b.tally || { done: 0, failed: 0, unsure: 0 };
      if (t.done >= b.count) return <Chip tone="green">✓ In Tally</Chip>;
      return <Chip tone={t.failed || t.unsure ? 'red' : 'amber'}>{t.done ? `${t.done} of ${b.count} in Tally` : 'Not sent yet'}</Chip>;
    }
    if (b.target === 'finix') return b.undo_blocked ? <Chip tone="amber">Books locked</Chip> : <Chip tone="green">✓ Posted</Chip>;
    return <Chip tone="blue">↓ Downloaded</Chip>;
  };

  return (
    <Card title="Export history" padded={false} right={<span>Go back to any batch</span>}>
      {data.batches.length === 0 ? <Empty title="Nothing exported yet" hint="After you export invoices or a bank statement, each batch is listed here with a way to go back." /> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-sm" data-testid="db-history-table">
            <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>When</Th><Th>Batch</Th><Th>Went to</Th><Th right>Entries</Th><Th>Status</Th><Th>Go back</Th></tr></thead>
            <tbody>
              {data.batches.map((b) => (
                <tr key={b.id} className="border-b border-slate-100 align-middle">
                  <td className="whitespace-nowrap px-3 py-3 text-[13px]">{fmtWhen(b.created_at)}</td>
                  <td className="px-3 py-3 font-semibold">{KIND[b.kind] || b.kind} · {b.fy}{b.created_by_name ? <span className="block text-[11px] font-normal text-slate-400">{b.created_by_name}</span> : null}</td>
                  <td className="px-3 py-3 text-[13px]">{b.target === 'finix' ? `Finix · ${b.finix_company_name}` : b.direct ? `Straight into Tally · ${b.tally?.company || b.tally_company}` : `${b.fmt === 'register' ? 'Excel register' : 'Tally XML'} · ${b.files.length} file${b.files.length === 1 ? '' : 's'}`}</td>
                  <td className="px-3 py-3 text-right tabular-nums">{b.count}</td>
                  <td className="px-3 py-3">{status(b)}</td>
                  <td className="px-3 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      {b.target === 'finix' && b.status === 'active' && !b.undo_blocked && <Btn small busy={busy === b.id + 'undo'} onClick={() => act(b, 'undo')}>↶ Undo batch</Btn>}
                      {b.target === 'finix' && b.status === 'active' && b.undo_blocked && <span className="max-w-[260px] text-xs text-slate-500" title={b.undo_blocked}>Cannot undo: {String(b.undo_blocked).replace(/^cannot undo:?\s*/i, '')}</span>}
                      {b.target === 'tally' && !b.direct && b.files.length > 0 && <Btn small icon={Download} onClick={() => (b.files.length > 1 ? downloadBatchZip(b) : downloadBatchFile(b.id, b.files[0].name)).catch((e) => toast.error(errText(e)))}>Download again</Btn>}
                      {b.target === 'tally' && b.status === 'active' && !b.test && <Btn small busy={busy === b.id + 'reopen'} onClick={() => act(b, 'reopen')}>Re-open for editing</Btn>}
                      {b.target === 'tally' && b.status === 'active' && <Btn small kind={b.direct && (b.tally?.done || 0) < b.count ? 'navy' : 'ghost'} onClick={() => onShow(b)}>{b.direct ? ((b.tally?.done || 0) < b.count ? 'Open and send' : 'Details') : 'Import steps'}</Btn>}
                      {b.target === 'finix' && b.files.length > 0 && <Btn small icon={Download} onClick={() => downloadBatchFile(b.id, b.files[0].name).catch((e) => toast.error(errText(e)))}>Register</Btn>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.total > 30 && (
        <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-4 py-2 text-xs text-slate-500">
          <Btn small disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Btn><span>Page {page} of {Math.ceil(data.total / 30)}</span>
          <Btn small disabled={page * 30 >= data.total} onClick={() => setPage((p) => p + 1)}>Next</Btn>
        </div>
      )}
    </Card>
  );
}
