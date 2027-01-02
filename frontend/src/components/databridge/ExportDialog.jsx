// Databridge: "Where should these entries go?" A Tally file or a Finix company, with a check before anything is made.
import React, { useEffect, useMemo, useState } from 'react';
import { FileSpreadsheet } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, downloadBankExcel, downloadInvoiceReport, errText, inrRs } from './api';
import { useDb } from './DbContext';
import Modal from './Modal';
import TallyStatus, { useTally } from './TallyStatus';
import { Btn, Chip, Note, SquareSwitch, Tick, cx, inputCls } from './ui';

function Choice({ on, onPick, title, children, tag, disabled, testId }) {
  return (
    <div
      role="radio" aria-checked={on} aria-disabled={disabled} tabIndex={disabled ? -1 : 0} data-testid={testId}
      onClick={() => !disabled && onPick()} onKeyDown={(e) => { if (!disabled && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onPick(); } }}
      className={cx('min-w-0 cursor-pointer border px-4 py-3 transition-colors', on ? 'border-2 border-[#1F6FB2] bg-[#F5F9FE]' : 'border-slate-300 bg-white hover:bg-slate-50', disabled && 'cursor-not-allowed opacity-55')}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2 text-sm font-bold text-slate-900">{title}{tag}</p>
          <div className="mt-0.5 text-[13px] text-slate-500">{children}</div>
        </div>
        <Tick checked={on} onChange={() => !disabled && onPick()} disabled={disabled} label={`Choose ${typeof title === 'string' ? title : 'this'}`} />
      </div>
    </div>
  );
}

export default function ExportDialog({ spec, onClose, onDone }) {
  const { clientId, fy, client, ctx, settings } = useDb();
  const open = !!spec;
  const [target, setTarget] = useState('tally');         // tally (files) | direct (straight into Tally) | finix
  const [fmt, setFmt] = useState('xml');
  const [version, setVersion] = useState('');
  const [company, setCompany] = useState('');
  const [masters, setMasters] = useState(true);
  const [testFirst, setTestFirst] = useState(false);
  const [finixCo, setFinixCo] = useState('');
  const [createMissing, setCreateMissing] = useState(true);
  const [withRegister, setWithRegister] = useState(false);
  const [preview, setPreview] = useState(null);
  const [checking, setChecking] = useState(false);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);

  const tallyPc = useTally(open && target === 'direct');
  const direct = target === 'direct';
  const canFinix = !!ctx?.finix?.visible && !!ctx?.finix?.can_post && (ctx?.companies || []).length > 0;
  const versions = ctx?.tally_versions || [];

  useEffect(() => {
    if (!open) return;
    setTarget('tally'); setFmt('xml'); setTestFirst(false); setWithRegister(false); setPreview(null); setErr('');
    setVersion(settings?.tally_version || versions[0] || '');
    setCompany(settings?.tally_company || client?.company_name || '');
    setFinixCo(settings?.finix_company_id || '');
    setMasters(true); setCreateMissing(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const body = useMemo(() => ({
    client_id: clientId, fy, source: spec?.source || 'documents', kind: spec?.kind || 'purchase', ids: spec?.ids || [], statement_id: spec?.statement_id || '',
    target: direct ? 'tally' : target, direct, fmt: target === 'tally' ? fmt : 'xml', tally_company: direct ? tallyPc.company : company, tally_version: version, create_masters: masters,
    with_register: withRegister, finix_company_id: target === 'finix' ? finixCo : '', create_missing: createMissing, test_first: target === 'tally' && testFirst,
  }), [direct, tallyPc.company, clientId, fy, spec, target, fmt, company, version, masters, withRegister, finixCo, createMissing, testFirst]);

  useEffect(() => {
    if (!open) return undefined;
    if ((target === 'finix' && !finixCo) || (direct && !tallyPc.company)) { setPreview(null); setErr(''); return undefined; }
    let alive = true;
    setChecking(true);
    const t = setTimeout(async () => {
      try { const r = await dbApi.exportPreview(body); if (alive) { setPreview(r); setErr(''); } }
      catch (e) { if (alive) { setPreview(null); setErr(errText(e, 'Could not check these entries.')); } }
      finally { if (alive) setChecking(false); }
    }, 350);
    return () => { alive = false; clearTimeout(t); };
  }, [open, body, target, finixCo, direct, tallyPc.company]);

  const finixProblems = preview?.finix?.problems || [];
  const count = preview?.count || 0;
  const canRun = !!preview && count > 0 && !checking && !busy && !(direct && (tallyPc.state !== 'open' || !tallyPc.company)) && !(target === 'finix' && (!finixCo || (finixProblems.length > 0)));

  async function run() {
    setBusy(true);
    try {
      const r = await dbApi.exportRun(body);
      if (!direct) toast.success(target === 'finix' ? `${r.batch.count} entries posted to ${r.batch.finix_company_name || 'Finix'}.` : `${r.batch.files.length} file${r.batch.files.length === 1 ? '' : 's'} ready.`);
      onDone(r);
    } catch (e) { toast.error(errText(e, 'The export could not be completed. Nothing was changed.')); } finally { setBusy(false); }
  }

  // Skip this page: just the Excel file. Nothing is marked as exported, so the entries can still go to Tally or Finix later.
  const [excelBusy, setExcelBusy] = useState(false);
  async function excelOnly() {
    setExcelBusy(true);
    try {
      const name = (client?.company_name || 'Client').replace(/[^\p{L}\p{N} ._-]+/gu, ' ').replace(/\s+/g, ' ').trim();
      if (spec.source === 'bank') await downloadBankExcel(spec.statement_id, `${name} ${fy} bank entries.xlsx`);
      else await downloadInvoiceReport({ client_id: clientId, kind: spec.kind, fy, returns: !!spec.returns, ids: spec.ids }, `${name} ${fy} ${spec.returns ? (spec.kind === 'sales' ? 'credit notes' : 'debit notes') : `${spec.kind} invoices`}.xlsx`);
      toast.success('Excel downloaded. Nothing was marked as exported.');
      onClose();
    } catch (e) { toast.error(errText(e, 'The Excel file could not be made.')); } finally { setExcelBusy(false); }
  }

  const noun = spec?.source === 'bank' ? 'entries' : 'entries';
  const leftOut = preview?.left_out || [];

  return (
    <Modal open={open} onClose={onClose} busy={busy} wide testId="db-export-dialog" title={`Where should these ${count || spec?.ids?.length || spec?.count || ''} ${noun} go?`}
      subtitle="Straight into Tally, a file for Tally, or Finix. You can go back from Export history."
      footer={(
        <>
          <Btn kind="ghost" icon={FileSpreadsheet} className="mr-auto" busy={excelBusy} disabled={busy} onClick={excelOnly} data-testid="db-excel-only" title="Skip this page and download only an Excel file. Nothing is marked as exported.">Skip, only Excel</Btn>
          <Btn kind="ghost" onClick={onClose} disabled={busy}>← Back</Btn>
          <Btn kind="green" busy={busy} disabled={!canRun} onClick={run}>✓ {direct ? (count ? `Send ${count} entr${count === 1 ? 'y' : 'ies'} to Tally` : 'Send to Tally') : target === 'finix' ? `Post ${count} entries` : testFirst ? `Test with ${count} entries` : `Export ${count} entries`}</Btn>
        </>
      )}
    >
      <div className="space-y-4">
        <div role="radiogroup" aria-label="Where to send" className="grid gap-3 md:grid-cols-3">
          <Choice on={direct} onPick={() => setTarget('direct')} title="Straight into Tally" testId="db-target-direct">One button, no file to import. Needs the OneNexa software on the computer where Tally is open.</Choice>
          <Choice on={target === 'tally'} onPick={() => setTarget('tally')} title="Tally file" testId="db-target-tally">Download files and import them into Tally yourself. Works with any computer.</Choice>
          <Choice on={target === 'finix'} onPick={() => setTarget('finix')} title="Finix" disabled={!canFinix} testId="db-target-finix">
            Post the vouchers straight into a company's books in Finix.
            {!canFinix && <span className="mt-1 block text-xs text-amber-700">{ctx?.finix?.visible ? 'You do not have permission to post in Finix.' : 'Finix is not part of this licence.'}</span>}
            {target === 'finix' && canFinix && (
              <select className={cx(inputCls, 'mt-2')} aria-label="Finix company" value={finixCo} onClick={(e) => e.stopPropagation()} onChange={(e) => setFinixCo(e.target.value)}>
                <option value="">Choose company…</option>
                {(ctx?.companies || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            )}
          </Choice>
        </div>

        {direct && <TallyStatus tally={tallyPc} prefer={settings?.tally_company || ''} />}
        {direct && tallyPc.state === 'open' && (
          <SquareSwitch on={masters} onChange={setMasters} label="Also create missing ledgers and stock items" hint="(ledgers already in Tally stay as they are)" />
        )}

        {target === 'tally' && (
          <>
            <div>
              <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">File format</p>
              <div role="radiogroup" aria-label="File format" className="space-y-2">
                <Choice on={fmt === 'xml'} onPick={() => setFmt('xml')} title="Tally XML" testId="db-fmt-xml" tag={<Chip tone="green">RECOMMENDED</Chip>}>Imports directly into TallyPrime and Tally.ERP 9. Masters file first, then vouchers.</Choice>
                <Choice on={false} onPick={() => {}} disabled title="Tally Excel" testId="db-fmt-excel" tag={<Chip tone="grey">Coming next</Chip>}>
                  For TallyPrime 4.0 and later. It needs Tally's own sample Excel files to be laid out exactly right, so it is switched on once those are added.
                </Choice>
                <Choice on={fmt === 'register'} onPick={() => setFmt('register')} title="Excel register" testId="db-fmt-register">One sheet per voucher type with every field, for checking or sharing with the client. Not for importing into Tally.</Choice>
              </div>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="block"><span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Tally version</span>
                <select className={inputCls} aria-label="Tally version" value={version} onChange={(e) => setVersion(e.target.value)}>{versions.map((v) => <option key={v}>{v}</option>)}</select></label>
              <label className="block"><span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Tally company name (optional)</span>
                <input className={inputCls} aria-label="Tally company name" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Blank = whichever company is open in Tally" /></label>
            </div>
            <div className="flex flex-wrap items-center gap-x-8 gap-y-2">
              <SquareSwitch on={masters} onChange={setMasters} label="Also create missing ledgers and stock items" hint="(separate masters file)" disabled={fmt !== 'xml'} />
              <SquareSwitch on={testFirst} onChange={setTestFirst} label="Test first: only the first 3 entries" disabled={fmt !== 'xml'} />
              {fmt === 'xml' && <SquareSwitch on={withRegister} onChange={setWithRegister} label="Also an Excel register" />}
            </div>
          </>
        )}

        {target === 'finix' && finixCo && (
          <div className="flex flex-wrap items-center gap-x-8 gap-y-2">
            <SquareSwitch on={createMissing} onChange={setCreateMissing} label="Create missing ledgers in Finix" hint="(parties and tax ledgers)" />
            <SquareSwitch on={withRegister} onChange={setWithRegister} label="Also an Excel register" />
          </div>
        )}

        <div className="border border-slate-200 bg-slate-50 px-4 py-3 text-[13px]" data-testid="db-export-check" aria-live="polite">
          {checking && <p className="text-slate-500">Checking the entries…</p>}
          {!checking && err && <p className="font-semibold text-red-700">{err}</p>}
          {!checking && !err && direct && !tallyPc.company && <p className="text-slate-500">Choose the Tally company first. The entries are then checked here before anything is sent.</p>}
          {!checking && !err && target === 'finix' && !finixCo && <p className="text-slate-500">Choose the company to check the entries against its books.</p>}
          {!checking && !err && preview && (
            <div className="space-y-1.5">
              <p>
                <b>Before you export:</b> {preview.count} voucher{preview.count === 1 ? '' : 's'} · {inrRs(preview.total)}
                {Object.keys(preview.by_type || {}).length > 1 && <> ({Object.entries(preview.by_type).map(([k, v]) => `${v} ${k}`).join(', ')})</>}
                {preview.count > 0 && <> · debits equal credits in every voucher</>}
                {target !== 'finix' && preview.will_create && masters && (direct || fmt === 'xml') && preview.will_create.ledgers + preview.will_create.stock_items > 0 && <> · {preview.will_create.ledgers} ledger{preview.will_create.ledgers === 1 ? '' : 's'}{preview.will_create.stock_items ? ` and ${preview.will_create.stock_items} stock item${preview.will_create.stock_items === 1 ? '' : 's'}` : ''} {direct ? 'made if Tally does not have them' : 'go in the masters file'}</>}
                {target !== 'finix' && preview.already_in_tally > 0 && <> · {preview.already_in_tally} ledger{preview.already_in_tally === 1 ? '' : 's'} already in Tally</>}
                {!direct && preview.files?.length > 1 && <> · {preview.files.length} files{preview.count > 250 ? ' (vouchers are split into files of 250)' : ''}</>}
              </p>
              {target === 'finix' && preview.finix && (
                <>
                  {preview.finix.party_ledgers.length > 0 && <p>Party ledgers added in Finix: {preview.finix.party_ledgers.slice(0, 6).join(', ')}{preview.finix.party_ledgers.length > 6 ? '…' : ''}</p>}
                  {preview.finix.will_create_ledgers.length > 0 && <p>Other ledgers added: {preview.finix.will_create_ledgers.slice(0, 6).join(', ')}{preview.finix.will_create_ledgers.length > 6 ? '…' : ''}</p>}
                  {finixProblems.map((p, i) => <p key={i} className="font-semibold text-red-700">! {p}</p>)}
                </>
              )}
              {(preview.warnings || []).slice(0, 4).map((w, i) => <p key={i} className="text-amber-700">⚠ {w}</p>)}
              {leftOut.length > 0 && (
                <div className="border-t border-slate-200 pt-1.5">
                  <p className="font-semibold text-amber-800">{preview.left_out_count} left out:</p>
                  <ul className="max-h-24 list-disc overflow-auto pl-5 text-xs text-slate-600">
                    {leftOut.slice(0, 30).map((l, i) => <li key={i}>{l.label} — {l.reason}</li>)}
                    {preview.left_out_count > 30 && <li>…and {preview.left_out_count - 30} more</li>}
                  </ul>
                </div>
              )}
              {preview.count === 0 && <p className="font-semibold text-red-700">Nothing can be exported yet. Fix the items listed above first.</p>}
              {preview.count > 0 && leftOut.length === 0 && !(preview.warnings || []).length && !finixProblems.length && <p className="font-semibold text-green-700">✓ 0 problems found</p>}
            </div>
          )}
        </div>
        {testFirst && target === 'tally' && <Note tone="blue">Test mode makes files for the first 3 entries only and marks nothing as exported, so you can try the import in a test company first.</Note>}
      </div>
    </Modal>
  );
}
