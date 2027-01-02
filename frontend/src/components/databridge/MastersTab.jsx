// Databridge: create many ledgers and stock items from Excel. Checked row by row before anything is created.
import React, { useMemo, useRef, useState } from 'react';
import { saveAs } from 'file-saver';
import { Download, FileSpreadsheet } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, downloadMastersTemplate, errText } from './api';
import { useDb } from './DbContext';
import TallyNames from './TallyNames';
import { Btn, Card, Chip, Empty, Note, Seg, Th, cx, inputBase } from './ui';

function Step({ n, title, sub, state }) {
  return (
    <div className={cx('min-w-0 border-b-[3px] px-4 py-3', state === 'on' ? 'border-[#1F6FB2] bg-blue-50' : 'border-transparent bg-white')}>
      <p className={cx('text-[13px] font-bold', state === 'done' ? 'text-green-700' : 'text-slate-900')}>{state === 'done' ? '✓ ' : ''}{n} {title}</p>
      <p className="truncate text-xs text-slate-500">{sub}</p>
    </div>
  );
}

const ORDER = { fix: 0, new: 1, exists: 2 };
function StatusChip({ r }) {
  if (r.status === 'new') return <Chip tone="green">✓ New</Chip>;
  if (r.status === 'exists') return <Chip tone="blue">Already exists: skipped</Chip>;
  return <Chip tone="red" className="!whitespace-normal">! {r.message}{r.suggestion && !String(r.message).includes(r.suggestion) ? ` Did you mean ${r.suggestion}?` : ''}</Chip>;
}

export default function MastersTab({ onChanged }) {
  const { clientId, ctx, client, settings, reloadLedgers } = useDb();
  const [kind, setKind] = useState('ledger');
  const [target, setTarget] = useState('tally');            // tally | finix
  const [finixCo, setFinixCo] = useState('');
  const [fileName, setFileName] = useState('');
  const [chk, setChk] = useState(null);
  const [busy, setBusy] = useState('');
  const [made, setMade] = useState(null);
  const fileRef = useRef(null);

  const finixOk = ctx?.finix?.visible && ctx?.finix?.can_post && (ctx?.companies || []).length > 0;
  const rows = useMemo(() => {
    const src = kind === 'ledger' ? (chk?.ledgers || []) : (chk?.items || []);
    return [...src].sort((a, b) => (ORDER[a.status] - ORDER[b.status]) || (a.row - b.row));
  }, [chk, kind]);
  const all = [...(chk?.ledgers || []), ...(chk?.items || [])];
  const count = (st) => all.filter((r) => r.status === st).length;
  const newLed = (chk?.ledgers || []).filter((r) => r.status === 'new').length;
  const newItm = (chk?.items || []).filter((r) => r.status === 'new').length;

  async function pick(file) {
    if (!file) return;
    setBusy('check'); setMade(null);
    try {
      setChk(await dbApi.mastersCheck(file, clientId, target === 'finix' ? finixCo : ''));
      setFileName(file.name);
    } catch (e) { toast.error(errText(e, 'This file could not be read.')); setChk(null); } finally { setBusy(''); }
  }

  async function create() {
    if (target === 'finix' && !finixCo) { toast.error('Choose the Finix company first.'); return; }
    setBusy('create');
    try {
      const r = await dbApi.mastersCreate({
        client_id: clientId, ledgers: chk.ledgers.filter((x) => x.status === 'new'), items: chk.items.filter((x) => x.status === 'new'),
        finix_company_id: target === 'finix' ? finixCo : '',
      });
      setMade(r); setChk(null); setFileName('');
      await reloadLedgers();
      onChanged();
      toast.success(`${r.ledgers_created} ledger${r.ledgers_created === 1 ? '' : 's'} and ${r.items_created} stock item${r.items_created === 1 ? '' : 's'} created.`);
    } catch (e) { toast.error(errText(e, 'Nothing was created.')); } finally { setBusy(''); }
  }

  async function tallyFile() {
    setBusy('file');
    try {
      const { blob, count: n } = await dbApi.mastersTallyFile(clientId, settings?.tally_company || client?.company_name || '');
      saveAs(blob, `${client?.company_name || 'Client'} Databridge masters.xml`);
      toast.success(`Masters file downloaded (${n} entries). Import it into Tally first.`);
    } catch (e) {
      // a blob error body is JSON text; read it for the message
      let msg = errText(e, 'Could not make the masters file.');
      try { const t = await e?.response?.data?.text?.(); if (t) msg = JSON.parse(t).detail || msg; } catch { /* keep the generic message */ }
      toast.error(msg);
    } finally { setBusy(''); }
  }

  function fixCsv() {
    const bad = all.filter((r) => r.status === 'fix');
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [['Row', 'Name', 'Group or unit', 'GSTIN or HSN', 'Problem', 'Suggestion'].map(q).join(',')];
    bad.forEach((r) => lines.push([r.row, r.name, r.group || r.unit || '', r.gstin || r.hsn || '', r.message, r.suggestion || ''].map(q).join(',')));
    saveAs(new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' }), 'Databridge rows to fix.csv');
  }

  const stepNow = made ? 4 : chk ? 3 : 1;

  return (
    <div className="space-y-4">
      <TallyNames onChanged={onChanged} />
      <Card padded={false}>
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-sm font-bold text-slate-900">Create ledgers and stock items in bulk</h2>
            <Seg label="What to create" value={kind} onChange={setKind} options={[{ value: 'ledger', label: 'Ledgers' }, { value: 'item', label: 'Stock items' }]} />
          </div>
          <Btn kind="ghost" icon={Download} onClick={() => downloadMastersTemplate().catch((e) => toast.error(errText(e)))}>Download Excel template</Btn>
        </div>
        <div className="grid border-t border-slate-200 md:grid-cols-4">
          <Step n="1" title="Template" state={stepNow > 1 ? 'done' : 'on'} sub="Ledgers: name, group, GSTIN" />
          <Step n="2" title="Upload" state={chk || made ? 'done' : stepNow === 1 ? 'on' : 'off'} sub={fileName || 'Fill the template, then choose it'} />
          <Step n="3" title="Check" state={made ? 'done' : chk ? 'on' : 'off'} sub="Duplicates and groups" />
          <Step n="4" title="Create" state={made ? 'on' : 'off'} sub="Tally file or Finix" />
        </div>
      </Card>

      {!chk && !made && (
        <Card title="Upload the filled template">
          <div className="flex flex-wrap items-center gap-4 border-2 border-dashed border-blue-300 bg-[#F5F9FE] px-5 py-5">
            <div className="flex h-12 w-12 items-center justify-center bg-[#0D3B66] text-white"><FileSpreadsheet className="h-5 w-5" /></div>
            <div className="min-w-[220px] flex-1">
              <p className="text-[15px] font-bold text-slate-900">{busy === 'check' ? 'Checking every row…' : 'Choose the Excel file'}</p>
              <p className="text-[13px] text-slate-500">Ledgers go on the "Ledgers" sheet and stock items on "Stock items". Nothing is created until you have seen the check.</p>
            </div>
            <Btn kind="navy" busy={busy === 'check'} onClick={() => fileRef.current?.click()}>Choose file</Btn>
            <input ref={fileRef} type="file" hidden data-testid="db-masters-input" accept=".xlsx,.xls,.csv" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; pick(f); }} />
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3 text-[13px]">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Create them for</span>
            <Seg label="Target" value={target} onChange={setTarget} options={[{ value: 'tally', label: 'A Tally file' }, { value: 'finix', label: 'Finix', disabled: !finixOk }]} />
            {target === 'finix' && (
              <select className={cx(inputBase, 'h-9 w-64')} aria-label="Finix company" value={finixCo} onChange={(e) => setFinixCo(e.target.value)}>
                <option value="">Choose company…</option>
                {(ctx?.companies || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            )}
            {!finixOk && <span className="text-xs text-slate-400">Finix is not available for your login.</span>}
          </div>
        </Card>
      )}

      {made && (
        <Card title="Created">
          <Note tone="green"><span><b>{made.ledgers_created}</b> ledgers and <b>{made.items_created}</b> stock items were created{made.skipped ? `, ${made.skipped} skipped` : ''}{made.finix_created ? ` · ${made.finix_created} also added to Finix` : ''}. They now appear in every ledger list.</span></Note>
          <div className="mt-3 flex flex-wrap gap-2">
            {target === 'tally' && <Btn kind="navy" icon={Download} busy={busy === 'file'} onClick={tallyFile}>Download Tally masters file</Btn>}
            <Btn onClick={() => setMade(null)}>Upload another file</Btn>
          </div>
          {target === 'tally' && <p className="mt-2 text-xs text-slate-500">In Tally press Alt+O (Import), choose Masters and pick this file. If Tally asks what to do with masters that already exist, choose Ignore Duplicates.</p>}
        </Card>
      )}

      {chk && (
        <Card padded={false}>
          <div className="flex flex-wrap items-center gap-2 px-4 py-3">
            <Chip tone="green">✓ {count('new')} new</Chip><Chip tone="blue">{count('exists')} already exist</Chip>{count('fix') > 0 && <Chip tone="red">! {count('fix')} need fixing</Chip>}
            <span className="ml-auto text-xs text-slate-500">{kind === 'ledger' ? 'Stock items use the same steps: name, unit, HSN, GST rate' : 'Showing stock items'} · {fileName}</span>
          </div>
          {rows.length === 0 ? <Empty title={kind === 'ledger' ? 'No ledgers in this file' : 'No stock items in this file'} hint="Switch between Ledgers and Stock items above." /> : (
            <div className="max-h-[480px] overflow-auto">
              <table className="w-full min-w-[860px] text-sm" data-testid="db-masters-table">
                <colgroup>
                  {kind === 'ledger'
                    ? <><col style={{ width: 56 }} /><col /><col style={{ width: 180 }} /><col style={{ width: 170 }} /><col style={{ width: 330 }} /></>
                    : <><col style={{ width: 56 }} /><col /><col style={{ width: 90 }} /><col style={{ width: 110 }} /><col style={{ width: 80 }} /><col style={{ width: 300 }} /></>}
                </colgroup>
                <thead className="sticky top-0 border-y border-slate-200 bg-slate-50">
                  {kind === 'ledger'
                    ? <tr><Th>Row</Th><Th>Ledger name</Th><Th>Under (group)</Th><Th>GSTIN</Th><Th>Check</Th></tr>
                    : <tr><Th>Row</Th><Th>Item name</Th><Th>Unit</Th><Th>HSN</Th><Th right>GST %</Th><Th>Check</Th></tr>}
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={`${kind}${r.row}`} className="border-b border-slate-100">
                      <td className="px-3 py-2 text-xs text-slate-500">{r.row}</td>
                      <td className="px-3 py-2 font-bold text-slate-900">{r.name}</td>
                      {kind === 'ledger' ? (
                        <><td className="px-3 py-2">{r.group}</td><td className="px-3 py-2 font-mono text-[12px]">{r.gstin || '—'}</td></>
                      ) : (
                        <><td className="px-3 py-2">{r.unit}</td><td className="px-3 py-2 font-mono text-[12px]">{r.hsn || '—'}</td><td className="px-3 py-2 text-right tabular-nums">{r.gst_rate || '—'}</td></>
                      )}
                      <td className="px-3 py-2"><StatusChip r={r} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0D3B66] px-4 py-3 text-[13px] text-white">
            <span><b>{all.length} rows</b> · {newLed + newItm} will be created · {count('exists')} skipped · {count('fix')} to fix (shown first)</span>
            <span className="flex flex-wrap items-center gap-2">
              <Btn small kind="white" onClick={() => { setChk(null); setFileName(''); }}>← Back</Btn>
              {count('fix') > 0 && <Btn small kind="white" onClick={fixCsv}>Download rows to fix</Btn>}
              <Btn small kind="green" disabled={!newLed && !newItm} busy={busy === 'create'}
                onClick={create}>✓ Create {newLed} ledger{newLed === 1 ? '' : 's'}{newItm ? ` and ${newItm} item${newItm === 1 ? '' : 's'}` : ''}{target === 'finix' ? ' in Finix' : ''}</Btn>
            </span>
          </div>
        </Card>
      )}
    </div>
  );
}
