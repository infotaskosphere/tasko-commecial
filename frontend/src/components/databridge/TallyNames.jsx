// Databridge > Masters: bring in the client's own ledger and item names from Tally, so the same party is never made twice.
import React, { useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Monitor, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, fmtWhen } from './api';
import { useDb } from './DbContext';
import TallyStatus, { useTally } from './TallyStatus';
import { readNames } from './tallyLink';
import { Btn, Card, Chip, Note } from './ui';

const LABEL = {
  purchase_ledger: 'Purchase', sales_ledger: 'Sales', round_off_ledger: 'Round off', tds_ledger: 'TDS', cgst_in: 'Input CGST', sgst_in: 'Input SGST', igst_in: 'Input IGST', cess_in: 'Input Cess',
  cgst_out: 'Output CGST', sgst_out: 'Output SGST', igst_out: 'Output IGST', cess_out: 'Output Cess',
};

export default function TallyNames({ onChanged }) {
  const { clientId, client, settings, reloadLedgers, reloadSettings } = useDb();
  const [live, setLive] = useState(false);
  const [how, setHow] = useState(false);
  const [busy, setBusy] = useState('');
  const [got, setGot] = useState(null);
  const fileRef = useRef(null);
  const tally = useTally(live);
  const had = settings?.tally_names;

  async function bring(file, company = '') {
    const r = await dbApi.tallyNames(file, clientId, company);
    setGot(r); setLive(false);
    await Promise.all([reloadLedgers(), reloadSettings()]);
    onChanged();
    toast.success(`${r.ledgers} ledgers${r.items ? ` and ${r.items} stock items` : ''} brought in from Tally.`);
  }
  async function fromFile(f) {
    if (!f) return;
    setBusy('file');
    try { await bring(f); } catch (e) { toast.error(errText(e, 'This file could not be read.')); } finally { setBusy(''); }
  }
  async function fromTally() {
    setBusy('live');
    try {
      const xml = await readNames(tally.company);
      await bring(new File([xml], 'tally.xml', { type: 'application/xml' }), tally.company);
    } catch (e) { toast.error(e?.response ? errText(e) : e.message || 'Tally did not answer.'); } finally { setBusy(''); }
  }
  async function forget() {
    if (!window.confirm(`Forget the Tally names of ${client?.company_name || 'this client'}? Invoices stay as they are.`)) return;
    try { await dbApi.forgetTallyNames(clientId); setGot(null); await Promise.all([reloadLedgers(), reloadSettings()]); onChanged(); } catch (e) { toast.error(errText(e)); }
  }

  return (
    <Card title="Ledger names from Tally" right={had ? <Chip tone="green">✓ {had.ledgers} ledgers{had.items ? `, ${had.items} items` : ''} · {fmtWhen(had.at)}</Chip> : <Chip tone="amber">Not brought in yet</Chip>}>
      <div className="space-y-3" data-testid="db-tally-names">
        <div className="flex flex-wrap items-center gap-3">
          <p className="w-full text-[13px] lg:w-auto lg:min-w-[260px] lg:flex-1 text-slate-600">
            {had ? <>{had.company && <b className="text-slate-800">{had.company}. </b>}Parties are matched by GSTIN, then by name, and no ledger Tally already has is made again. Bring them in again when ledgers were added in Tally.</>
              : 'Bring in the names this client already uses in Tally. Invoices then go to those ledgers, and no second ledger is made for the same party.'}
          </p>
          <input ref={fileRef} type="file" hidden data-testid="db-tally-names-input" accept=".xml,.xlsx,.xls,.csv" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; fromFile(f); }} />
          <Btn icon={Monitor} disabled={!!busy} onClick={() => setLive((v) => !v)}>Read from Tally on this computer</Btn>
          <Btn kind="navy" icon={Upload} busy={busy === 'file'} disabled={!!busy} onClick={() => fileRef.current?.click()}>Upload Tally list</Btn>
        </div>
        {live && (
          <div className="space-y-2">
            <TallyStatus tally={tally} prefer={settings?.tally_company || ''} />
            {tally.state === 'open' && <Btn kind="green" busy={busy === 'live'} disabled={!tally.company} onClick={fromTally}>{busy === 'live' ? 'Reading the ledgers…' : 'Bring in the names'}</Btn>}
          </div>
        )}
        {got && (
          <Note tone="green">
            <div className="min-w-0 space-y-1.5">
              <p>{got.new} new name{got.new === 1 ? '' : 's'}, {got.known} known before{got.invoices_matched ? `. ${got.invoices_matched} invoice${got.invoices_matched === 1 ? '' : 's'} here now use the Tally ledger of the party` : ''}.</p>
              {got.usual.length > 0 && <p className="font-normal">Set to this client's own names: {got.usual.map((u) => <span key={u.field} className="mr-2 inline-block">{LABEL[u.field] || u.field} → <b>{u.now}</b></span>)}</p>}
              {got.missing_count > 0 && <p className="font-normal text-amber-800">{got.missing_count} part{got.missing_count === 1 ? 'y is' : 'ies are'} not in Tally and will be made as new: {got.parties_not_in_tally.slice(0, 8).join(', ')}{got.missing_count > 8 ? '…' : ''}. If one has another name in Tally, open its invoice and choose that ledger.</p>}
            </div>
          </Note>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <button type="button" data-no-save="1" onClick={() => setHow((v) => !v)} className="inline-flex items-center gap-1 font-bold text-[#1F6FB2] hover:underline">{how ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}How to get the list out of Tally</button>
          {had && <button type="button" data-no-save="1" onClick={forget} className="text-slate-500 hover:text-red-700 hover:underline">Forget these names</button>}
        </div>
        {how && (
          <ol className="list-decimal space-y-0.5 pl-5 text-[13px] text-slate-700">
            <li>Open the client's company in TallyPrime and press <b>Alt+E</b> (Export) → <b>Masters</b>.</li>
            <li>Choose <b>All Masters</b>, and for the file format <b>XML (Data Interchange)</b>.</li>
            <li>Press <b>E</b> (Export), then upload that file here. An Excel list with a name column works too.</li>
          </ol>
        )}
      </div>
    </Card>
  );
}
