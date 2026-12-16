// Databridge: "Where should these entries go?" A Tally file or a Finix company, with a check before anything is made.
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { dbApi, errText, inrRs } from './api';
import { useDb } from './DbContext';
import Modal from './Modal';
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
  const [target, setTarget] = useState('tally');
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
    target, fmt: target === 'tally' ? fmt : 'xml', tally_company: company, tally_version: version, create_masters: masters,
    with_register: withRegister, finix_company_id: target === 'finix' ? finixCo : '', create_missing: createMissing, test_first: target === 'tally' && testFirst,
  }), [clientId, fy, spec, target, fmt, company, version, masters, withRegister, finixCo, createMissing, testFirst]);

  useEffect(() => {
    if (!open) return undefined;
    if (target === 'finix' && !finixCo) { setPreview(null); setErr(''); return undefined; }
    let alive = true;
    setChecking(true);
    const t = setTimeout(async () => {
      try { const r = await dbApi.exportPreview(body); if (alive) { setPreview(r); setErr(''); } }
      catch (e) { if (alive) { setPreview(null); setErr(errText(e, 'Could not check these entries.')); } }
      finally { if (alive) setChecking(false); }
    }, 350);
    return () => { alive = false; clearTimeout(t); };
  }, [open, body, target, finixCo]);

  const finixProblems = preview?.finix?.problems || [];
  const count = preview?.count || 0;
  const canRun = !!preview && count > 0 && !checking && !busy && !(target === 'finix' && (!finixCo || (finixProblems.length > 0)));

  async function run() {
    setBusy(true);
    try {
      const r = await dbApi.exportRun(body);
      toast.success(target === 'finix' ? `${r.batch.count} entries posted to ${r.batch.finix_company_name || 'Finix'}.` : `${r.batch.files.length} file${r.batch.files.length === 1 ? '' : 's'} ready.`);
      onDone(r);
    } catch (e) { toast.error(errText(e, 'The export could not be completed. Nothing was changed.')); } finally { setBusy(false); }
  }

  const noun = spec?.source === 'bank' ? 'entries' : 'entries';
  const leftOut = preview?.left_out || [];

  return (
    <Modal open={open} onClose={onClose} busy={busy} wide testId="db-export-dialog" title={`Where should these ${count || spec?.ids?.length || spec?.count || ''} ${noun} go?`}
      subtitle="Pick a Tally file or post straight into Finix. You can go back from Export history."
      footer={(
        <>
          <Btn kind="ghost" onClick={onClose} disabled={busy}>← Back</Btn>
          <Btn kind="green" busy={busy} disabled={!canRun} onClick={run}>✓ {target === 'finix' ? `Post ${count} entries` : testFirst ? `Test with ${count} entries` : `Export ${count} entries`}</Btn>
        </>
      )}
    >
      <div className="space-y-4">
        <div role="radiogroup" aria-label="Where to send" className="grid gap-3 md:grid-cols-2">
          <Choice on={target === 'tally'} onPick={() => setTarget('tally')} title="Tally file" testId="db-target-tally">Download files and import them into Tally yourself. No connector needed.</Choice>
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
          {!checking && !err && target === 'finix' && !finixCo && <p className="text-slate-500">Choose the company to check the entries against its books.</p>}
          {!checking && !err && preview && (
            <div className="space-y-1.5">
              <p>
                <b>Before you export:</b> {preview.count} voucher{preview.count === 1 ? '' : 's'} · {inrRs(preview.total)}
                {Object.keys(preview.by_type || {}).length > 1 && <> ({Object.entries(preview.by_type).map(([k, v]) => `${v} ${k}`).join(', ')})</>}
                {preview.count > 0 && <> · debits equal credits in every voucher</>}
                {target === 'tally' && preview.will_create && masters && fmt === 'xml' && <> · {preview.will_create.ledgers} ledger{preview.will_create.ledgers === 1 ? '' : 's'}{preview.will_create.stock_items ? ` and ${preview.will_create.stock_items} stock item${preview.will_create.stock_items === 1 ? '' : 's'}` : ''} go in the masters file</>}
                {preview.files?.length > 1 && <> · {preview.files.length} files{preview.count > 250 ? ' (vouchers are split into files of 250)' : ''}</>}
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
