// Databridge: purchase entries from the GSTR-2B. Upload, see what is not in Databridge yet, tick, make the entries.
import React, { useMemo, useRef, useState } from 'react';
import { ArrowLeft, Landmark } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, fmtDate, inr, inrRs } from './api';
import { useDb } from './DbContext';
import { Btn, Card, Chip, Empty, Note, Seg, SquareSwitch, Stat, Th, Tick, cx, inputBase } from './ui';

const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const period = (p) => `${MONTH[Number(p.slice(0, 2)) - 1] || ''} ${p.slice(2)}`.trim();
const gstOf = (r) => r.cgst + r.sgst + r.igst + r.cess;

function Status({ r }) {
  if (r.status === 'have') return <Chip tone="blue">Already in Databridge</Chip>;
  if (r.status === 'amended') return <Chip tone="amber">Changed by the supplier</Chip>;
  if (r.status === 'differs') return <Chip tone="amber">{Math.abs(r.have_total - r.total) > 1 ? `In Databridge as ${inr(r.have_total)}` : 'In Databridge, other GST'}</Chip>;
  return (
    <span className="flex flex-wrap gap-1">
      <Chip tone="green">✓ New</Chip>{r.doc === 'CN' && <Chip tone="navy">Purchase return</Chip>}
      {r.rcm && <Chip tone="amber">Reverse charge</Chip>}{!r.itc && <Chip tone="red">No ITC</Chip>}
    </span>
  );
}

export default function Gstr2bFlow({ onClose, onDone }) {
  const { clientId, fy, client } = useDb();
  const [got, setGot] = useState(null);
  const [busy, setBusy] = useState('');
  const [picked, setPicked] = useState(() => new Set());
  const [show, setShow] = useState('new');
  const [q, setQ] = useState('');
  const [toCost, setToCost] = useState(true);
  const fileRef = useRef(null);

  async function read(file) {
    if (!file) return;
    setBusy('read');
    try {
      const r = await dbApi.read2b(file, clientId);
      setGot(r);
      setPicked(new Set(r.rows.filter((x) => x.status === 'new').map((x) => x.key)));
      setShow(r.summary.new ? 'new' : '');
    } catch (e) { toast.error(errText(e, 'This file could not be read.')); } finally { setBusy(''); }
  }

  const rows = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (got?.rows || []).filter((r) => (!show || (show === 'look' ? r.status === 'differs' || r.status === 'amended' : r.status === show))
      && (!t || `${r.name} ${r.gstin} ${r.no}`.toLowerCase().includes(t)));
  }, [got, show, q]);
  const fresh = rows.filter((r) => r.status === 'new');
  const ticked = (got?.rows || []).filter((r) => picked.has(r.key));
  const sum = ticked.reduce((s, r) => s + (r.doc === 'CN' ? -r.total : r.total), 0);
  const allOn = fresh.length > 0 && fresh.every((r) => picked.has(r.key));
  const tickAll = (on) => setPicked((p) => { const n = new Set(p); fresh.forEach((r) => (on ? n.add(r.key) : n.delete(r.key))); return n; });

  async function create() {
    setBusy('make');
    try {
      const r = await dbApi.create2b({ client_id: clientId, upload_id: got.upload_id, fy, keys: [...picked], no_itc_to_cost: toCost });
      const other = Object.entries(r.years).filter(([y]) => y !== fy).map(([y, n]) => `${n} in ${y}`);
      toast.success(`${r.created} entr${r.created === 1 ? 'y' : 'ies'} made${r.returns ? `, ${r.returns} of them under Debit notes` : ''}${other.length ? `. By their date, ${other.join(' and ')}` : ''}.`);
      onDone();
    } catch (e) { toast.error(errText(e, 'The entries could not be made.')); setBusy(''); }
  }

  const s = got?.summary;
  return (
    <div className="space-y-4" data-testid="db-2b-flow">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Btn icon={ArrowLeft} onClick={onClose}>Back to Purchase</Btn>
        {got && <span className="text-[13px] text-slate-500">{got.file_name}{got.periods.length ? ` · ${got.periods.map(period).join(', ')}` : ''}{got.gstin ? ` · GSTIN ${got.gstin}` : ''}</span>}
      </div>

      <input ref={fileRef} type="file" hidden data-testid="db-2b-input" accept=".xlsx,.xls,.json,.zip" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; read(f); }} />
      {!got && (
        <Card title="Purchase entries from GSTR-2B" right={<span>Excel, JSON or ZIP, as downloaded from the GST portal</span>}>
          <div className="flex flex-wrap items-center gap-4 border-2 border-dashed border-blue-300 bg-[#F5F9FE] px-5 py-6">
            <div className="flex h-12 w-12 items-center justify-center bg-[#0D3B66] text-white"><Landmark className="h-5 w-5" /></div>
            <div className="min-w-[220px] flex-1">
              <p className="text-[15px] font-bold text-slate-900">{busy ? 'Reading and comparing…' : 'Choose the GSTR-2B file'}</p>
              <p className="text-[13px] text-slate-500">It is compared with the purchase bills of {client?.company_name || 'this client'} already in Databridge. Only the missing bills are offered, and nothing is entered until you say so.</p>
            </div>
            <Btn kind="navy" busy={busy === 'read'} onClick={() => fileRef.current?.click()}>Choose file</Btn>
          </div>
        </Card>
      )}

      {got && (
        <>
          {got.other_gstin && <Note tone="red">This GSTR-2B belongs to GSTIN {got.gstin}, but {client?.company_name} has {got.client_gstin}. Check that you chose the right client before making entries.</Note>}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat value={s.bills} label="Bills in the GSTR-2B" tone="blue" onClick={() => setShow('')} active={show === ''} />
            <Stat value={s.new} label="Not in Databridge: can be made" tone="green" onClick={() => setShow('new')} active={show === 'new'} />
            <Stat value={s.have} label="Already in Databridge: skipped" tone="navy" onClick={() => setShow('have')} active={show === 'have'} />
            <Stat value={s.differs + s.amended} label="Figures differ: please check" tone="amber" onClick={() => setShow('look')} active={show === 'look'} />
          </div>
          <Card padded={false} title="Bills" right={(
            <>
              <Seg small label="Show" value={show} onChange={setShow} options={[{ value: '', label: 'All' }, { value: 'new', label: 'New' }, { value: 'look', label: 'Differ' }, { value: 'have', label: 'Already there' }]} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search supplier or bill no." aria-label="Search bills" className={cx(inputBase, 'h-8 w-56 text-xs')} />
            </>
          )}>
            {(s.no_itc > 0 || s.rcm > 0 || got.left.import > 0 || got.left.isd > 0) && (
              <div className="space-y-1.5 border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-[13px] text-slate-700">
                {s.no_itc > 0 && <div><SquareSwitch on={toCost} onChange={setToCost} label={`No ITC on ${s.no_itc} bill${s.no_itc === 1 ? '' : 's'}: add that GST to the purchase cost`} hint={toCost ? '(the GST is not taken as input credit)' : '(off = posted to the input GST ledgers, marked for a check)'} /></div>}
                {s.rcm > 0 && <p>Reverse charge on {s.rcm} bill{s.rcm === 1 ? '' : 's'}: entered without GST. Pass the reverse charge entry yourself.</p>}
                {(got.left.import > 0 || got.left.isd > 0) && <p>{[got.left.import && `${got.left.import} import bill${got.left.import === 1 ? '' : 's'} of entry`, got.left.isd && `${got.left.isd} ISD document${got.left.isd === 1 ? '' : 's'}`].filter(Boolean).join(' and ')} left out. Enter {got.left.import + got.left.isd === 1 ? 'it' : 'them'} by hand.</p>}
              </div>
            )}
            {rows.length === 0 ? <Empty title={show === 'new' ? 'Nothing is missing. Every bill is already in Databridge.' : 'No bills here.'} /> : (
              <div className="max-h-[520px] overflow-auto">
                <table className="w-full min-w-[1000px] text-sm" data-testid="db-2b-table">
                  <colgroup><col style={{ width: 44 }} /><col /><col style={{ width: 150 }} /><col style={{ width: 104 }} /><col style={{ width: 116 }} /><col style={{ width: 110 }} /><col style={{ width: 120 }} /><col style={{ width: 230 }} /></colgroup>
                  <thead className="sticky top-0 z-[1] border-b border-slate-200 bg-slate-50">
                    <tr><th className="px-3 py-2"><Tick checked={allOn} onChange={tickAll} disabled={!fresh.length} label="Select all new bills" /></th><Th>Supplier / GSTIN</Th><Th>Bill no.</Th><Th>Date</Th><Th right>Taxable</Th><Th right>GST</Th><Th right>Total</Th><Th>In Databridge</Th></tr>
                  </thead>
                  <tbody>
                    {rows.slice(0, 1500).map((r) => (
                      <tr key={r.key} className="border-b border-slate-100 hover:bg-slate-50/70">
                        <td className="px-3 py-2.5"><Tick checked={picked.has(r.key)} disabled={r.status !== 'new'} label={`Select bill ${r.no}`} onChange={(on) => setPicked((p) => { const n = new Set(p); if (on) n.add(r.key); else n.delete(r.key); return n; })} /></td>
                        <td className="min-w-0 px-3 py-2.5"><div className="truncate font-semibold text-slate-900">{r.name || '(no name)'}</div><div className="font-mono text-[11.5px] text-slate-500">{r.gstin}</div></td>
                        <td className="break-words px-3 py-2.5 font-mono text-[12.5px]">{r.no}</td>
                        <td className="px-3 py-2.5 text-[13px]">{r.date ? fmtDate(r.date) : '—'}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{inr(r.taxable)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{gstOf(r) ? inr(gstOf(r)) : '—'}</td>
                        <td className="px-3 py-2.5 text-right font-bold tabular-nums">{r.doc === 'CN' ? '− ' : ''}{inr(r.total)}</td>
                        <td className="px-3 py-2.5"><Status r={r} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {rows.length > 1500 && <p className="px-4 py-2 text-xs text-slate-500">The first 1,500 are shown. Use the search to find others; the ticks count for all.</p>}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0D3B66] px-4 py-3 text-[13px] text-white">
              <span><b>{picked.size} ticked</b> · {inrRs(sum)}</span>
              <span className="flex gap-2">
                <Btn small kind="white" onClick={() => fileRef.current?.click()} busy={busy === 'read'}>Choose another file</Btn>
                <Btn small kind="green" disabled={!picked.size} busy={busy === 'make'} onClick={create} data-testid="db-2b-create">✓ Make {picked.size} purchase entr{picked.size === 1 ? 'y' : 'ies'}</Btn>
              </span>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
