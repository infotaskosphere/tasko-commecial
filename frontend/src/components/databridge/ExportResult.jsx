// Databridge: after an export. Tally files in import order with how to import them, or the Finix posting result.
import React, { useState } from 'react';
import { ArrowLeft, Download } from 'lucide-react';
import { toast } from 'sonner';
import { downloadBatchFile, downloadBatchZip, dbApi, errText, inrRs } from './api';
import TallySend from './TallySend';
import { Btn, Card, Chip, Note, Th } from './ui';

export function TallySteps({ batch }) {
  const prime = !/ERP/i.test(batch.tally_version || '');
  const named = !!batch.tally_company;
  const masters = batch.files.some((f) => f.kind === 'masters');
  const parts = batch.files.filter((f) => f.kind === 'vouchers').length;
  const steps = prime ? [
    <>{named ? <>Open the company <b>{batch.tally_company}</b></> : <>Open the company these entries belong to</>} in TallyPrime.</>,
    ...(masters ? [<>Press <b>Alt+O</b> (Import) → <b>Masters</b>, choose the <b>masters</b> file, and if Tally asks what to do with masters that already exist, choose <b>Ignore Duplicates</b>.</>] : []),
    <>Press <b>Alt+O</b> (Import) → <b>Transactions</b> and choose the <b>vouchers</b> file{parts > 1 ? <>. Do the same for each of the {parts} voucher files, one after the other</> : ''}.</>,
    <>Choose <b>Yes</b> when Tally offers to back up the company first.</>,
    <>Open the Day Book and check it shows <b>{batch.count} voucher{batch.count === 1 ? '' : 's'}</b>, {inrRs(batch.total)}, the same as above.</>,
  ] : [
    <>{named ? <>Open the company <b>{batch.tally_company}</b></> : <>Open the company these entries belong to</>} in Tally.ERP 9.</>,
    ...(masters ? [<>Go to <b>Gateway of Tally → Import Data → Masters</b>, enter the <b>masters</b> file, and choose <b>Ignore Duplicates</b> for entries that already exist.</>] : []),
    <>Go to <b>Gateway of Tally → Import Data → Vouchers</b> and enter the <b>vouchers</b> file{parts > 1 ? <>, then the same for each of the {parts} voucher files</> : ''}.</>,
    <>Open the Day Book and check it shows <b>{batch.count} voucher{batch.count === 1 ? '' : 's'}</b>, {inrRs(batch.total)}, the same as above.</>,
  ];
  return (
    <ol className="space-y-1.5 text-[13.5px] leading-relaxed text-slate-700">
      {steps.map((s, i) => <li key={i}><b>{i + 1}.</b> {s}</li>)}
    </ol>
  );
}

function whatIsIn(f, batch, nVoucherFiles) {
  if (f.kind === 'masters') {
    const w = batch.will_create || {};
    return `${w.ledgers || 0} ledger${w.ledgers === 1 ? '' : 's'}${w.stock_items ? ` · ${w.stock_items} stock item${w.stock_items === 1 ? '' : 's'}` : ''} (existing ones are ignored)`;
  }
  if (f.kind === 'vouchers') return `${f.count} voucher${f.count === 1 ? '' : 's'}${nVoucherFiles === 1 ? ` · ${inrRs(batch.total)}` : ''}`;
  return `Excel register of the same ${batch.count} entr${batch.count === 1 ? 'y' : 'ies'}, for checking`;
}

export default function ExportResult(props) {
  return props.result.batch.direct ? <TallySend {...props} batch={props.result.batch} /> : <FilesResult {...props} />;
}

function FilesResult({ result, onDone, onReopened }) {
  const batch = result.batch;
  const [busy, setBusy] = useState(false);
  const tally = batch.target === 'tally';
  const nV = batch.files.filter((f) => f.kind === 'vouchers').length;
  let seenV = 0;

  async function reopen() {
    setBusy(true);
    try { await dbApi.reopenBatch(batch.id); toast.success('Re-opened. The entries can be edited and exported again.'); onReopened(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }
  async function undo() {
    if (!window.confirm(`Take these ${batch.count} entries out of ${batch.finix_company_name || 'Finix'} again?`)) return;
    setBusy(true);
    try { const r = await dbApi.undoBatch(batch.id); toast.success(`${r.entries_removed} entries removed. The invoices can be edited again.`); onReopened(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4" data-testid="db-export-result">
      <Card padded={false} title={tally ? <span className="text-green-700">✓ Your {batch.test ? 'test ' : ''}Tally files are ready</span> : <span className="text-green-700">✓ Posted to {batch.finix_company_name || 'Finix'}</span>}
        right={tally ? <span>{batch.fmt === 'register' ? 'Excel register' : 'Tally XML'} · {batch.tally_version || 'Tally'} · {batch.tally_company ? `company “${batch.tally_company}”` : 'whichever company is open in Tally'}</span> : <span>{batch.count} entries · {inrRs(batch.total)}</span>}>
        {batch.test && <div className="px-4 pt-3"><Note tone="blue">This was a test of the first {batch.count} entries. Nothing was marked as exported, so you can try it in a test company and then export everything.</Note></div>}
        {tally && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Order</Th><Th>File</Th><Th>What is in it</Th><th /></tr></thead>
              <tbody>
                {batch.files.map((f) => {
                  if (f.kind === 'vouchers') seenV += 1;
                  const chip = f.kind === 'masters' ? <Chip tone="amber">Import first</Chip>
                    : f.kind === 'vouchers' ? <Chip tone="green">{nV > 1 ? `Import ${seenV === 1 ? 'second' : `then #${seenV}`}` : 'Import second'}</Chip>
                      : <Chip tone="blue">Optional</Chip>;
                  return (
                    <tr key={f.name} className="border-b border-slate-100">
                      <td className="px-3 py-3">{chip}</td>
                      <td className="px-3 py-3 font-mono text-[12.5px] font-bold">{f.name}</td>
                      <td className="px-3 py-3 text-[13px]">{whatIsIn(f, batch, nV)}</td>
                      <td className="px-3 py-3 text-right">
                        <Btn small kind={f.kind === 'register' ? 'ghost' : 'navy'} icon={Download} onClick={() => downloadBatchFile(batch.id, f.name).catch((e) => toast.error(errText(e)))}>Download</Btn>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {batch.files.length > 1 && (
              <div className="border-t border-slate-200 px-4 py-2.5"><Btn small kind="ghost" icon={Download} onClick={() => downloadBatchZip(batch).catch((e) => toast.error(errText(e)))}>Download all as one .zip</Btn></div>
            )}
          </div>
        )}
        {!tally && (
          <div className="space-y-2 px-4 py-4 text-[13.5px] text-slate-700">
            <p>The vouchers are in the books of <b>{batch.finix_company_name}</b> with their own voucher numbers, and balance to the rupee.</p>
            {batch.files.map((f) => (
              <div key={f.name} className="flex items-center justify-between gap-3 border-t border-slate-100 pt-2">
                <span className="font-mono text-[12.5px] font-bold">{f.name}</span>
                <Btn small kind="ghost" icon={Download} onClick={() => downloadBatchFile(batch.id, f.name).catch((e) => toast.error(errText(e)))}>Download register</Btn>
              </div>
            ))}
          </div>
        )}
      </Card>

      {(batch.left_out || []).length > 0 && (
        <Note tone="amber"><span><b>{batch.left_out.length}</b> left out: {batch.left_out.slice(0, 4).map((l) => `${l.label} (${l.reason})`).join('; ')}{batch.left_out.length > 4 ? '…' : ''}</span></Note>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {tally ? (
          <Card title="How to import these into Tally" right={<span>Steps match the version you picked</span>}>
            {batch.fmt === 'register' ? <p className="text-[13.5px] text-slate-600">The Excel register is for checking and sharing. It is not a Tally import file. Export as Tally XML to import.</p> : <TallySteps batch={batch} />}
          </Card>
        ) : (
          <Card title="What happened"><p className="text-[13.5px] text-slate-700">Every entry was posted in one go. If anything had failed, none would have been posted. You can take the whole batch back from Export history while the books are not locked.</p></Card>
        )}
        <Card title="What Databridge already checked">
          <ul className="space-y-1 text-[13.5px] font-semibold text-green-700">
            {tally && <li>✓ File follows Tally's import structure</li>}
            <li>✓ Debits equal credits in all {batch.count} vouchers</li>
            {tally && batch.files.some((f) => f.kind === 'masters') && <li>✓ Every ledger used is in the masters file or already in your list</li>}
            <li>✓ Dates are inside the financial year {batch.fy}</li>
          </ul>
          <p className="mt-3 text-xs text-slate-500">
            {tally ? 'Nothing is changed in Tally until you import. If anything fails, come back here: ' : 'To change anything, take the batch back: '}
            {tally
              ? <button type="button" data-no-save="1" disabled={busy || batch.test} onClick={reopen} className="font-bold text-[#1F6FB2] hover:underline disabled:opacity-50">← Back to this batch (re-open for editing)</button>
              : <button type="button" data-no-save="1" disabled={busy} onClick={undo} className="font-bold text-[#1F6FB2] hover:underline disabled:opacity-50">↶ Undo this batch</button>}
          </p>
        </Card>
      </div>

      <div className="flex justify-between">
        <Btn icon={ArrowLeft} onClick={onDone}>Back to Databridge</Btn>
      </div>
    </div>
  );
}
