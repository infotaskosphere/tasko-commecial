// Databridge: two pop-ups for one bank line. Share it over several ledgers, or say which bills it settles.
import React, { useEffect, useMemo, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, fmtDate, inr, inrRs } from './api';
import { useDb } from './DbContext';
import LedgerSelect from './LedgerSelect';
import Modal from './Modal';
import { Btn, Chip, Empty, Note, Th, Tick, cx, inputBase, inputCls } from './ui';

const num = (v) => { const n = parseFloat(String(v ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };
const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
const amountOf = (l) => Number(l?.credit) || Number(l?.debit) || 0;
const head = (l) => `${fmtDate(l.date)} · ${l.narration}`;
const note = (l) => (l.credit ? 'received' : 'paid');

export function SplitDialog({ line, onClose, onSaved }) {
  const { groups } = useDb();
  const [parts, setParts] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!line) return;
    setParts(line.splits?.length ? line.splits.map((p) => ({ ...p, amount: String(p.amount) }))
      : [{ ledger: line.ledger || '', group: line.group || '', amount: '' }, { ledger: '', group: '', amount: '' }]);
  }, [line]);
  if (!line) return null;
  const want = amountOf(line);
  const left = r2(want - parts.reduce((s, p) => s + num(p.amount), 0));
  const set = (i, patch) => setParts((ps) => ps.map((p, k) => (k === i ? { ...p, ...patch } : p)));
  const bad = parts.some((p) => !p.ledger || !num(p.amount)) || parts.length < 2;

  async function save(list) {
    setBusy(true);
    try { await dbApi.setLineSplits(line.id, list); toast.success(list.length ? `Split over ${list.length} ledgers.` : 'The split was taken away.'); onSaved(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} busy={busy} wide testId="db-split-dialog" title={`Split ${inrRs(want)} ${note(line)}`} subtitle={head(line)}
      footer={(
        <>
          {line.splits?.length > 0 && <Btn kind="danger" className="mr-auto" disabled={busy} onClick={() => save([])}>Remove the split</Btn>}
          <Btn onClick={onClose} disabled={busy}>Cancel</Btn>
          <Btn kind="green" busy={busy} disabled={bad || left !== 0} onClick={() => save(parts.map((p) => ({ ledger: p.ledger, group: p.group || '', amount: num(p.amount) })))}>✓ Save split</Btn>
        </>
      )}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <colgroup><col /><col style={{ width: 190 }} /><col style={{ width: 150 }} /><col style={{ width: 40 }} /></colgroup>
          <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Ledger</Th><Th>Under</Th><Th right>Amount</Th><th /></tr></thead>
          <tbody>
            {parts.map((p, i) => (
              <tr key={i} className="border-b border-slate-100">
                <td className="px-3 py-2"><LedgerSelect ariaLabel={`Ledger of part ${i + 1}`} value={p.ledger} onChange={(name, opt) => set(i, { ledger: name, group: opt?.group || p.group })} /></td>
                <td className="px-3 py-2"><select className={inputCls} aria-label={`Group of part ${i + 1}`} value={p.group || ''} onChange={(e) => set(i, { group: e.target.value })}><option value="">{line.credit ? 'Indirect Incomes' : 'Indirect Expenses'}</option>{groups.map((g) => <option key={g}>{g}</option>)}</select></td>
                <td className="px-3 py-2"><input className={cx(inputCls, 'text-right tabular-nums')} inputMode="decimal" aria-label={`Amount of part ${i + 1}`} value={p.amount} onChange={(e) => set(i, { amount: e.target.value })} /></td>
                <td className="px-2 py-2">{parts.length > 2 && <button type="button" data-no-save="1" aria-label={`Remove part ${i + 1}`} className="text-slate-400 hover:text-red-600" onClick={() => setParts((ps) => ps.filter((_, k) => k !== i))}><Trash2 className="h-4 w-4" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <span className="flex flex-wrap gap-2">
          <Btn small icon={Plus} onClick={() => setParts((ps) => [...ps, { ledger: '', group: '', amount: left > 0 ? String(left) : '' }])}>Add a ledger</Btn>
          {left !== 0 && parts.some((p) => !num(p.amount)) && <Btn small onClick={() => set(parts.findIndex((p) => !num(p.amount)), { amount: String(left) })}>Put the remaining {inr(left)} in the empty part</Btn>}
        </span>
        <span className={cx('text-[13px] font-bold', left === 0 ? 'text-green-700' : 'text-amber-700')} aria-live="polite">{left === 0 ? `✓ Adds up to ${inrRs(want)}` : left > 0 ? `${inrRs(left)} still to place` : `${inrRs(-left)} too much`}</span>
      </div>
      <p className="mt-3 text-xs text-slate-500">{line.credit ? 'If the customer kept back TDS, put the full bill amount against the customer and the TDS as a minus amount, for example −1,000.' : 'For example rent and its GST, or a loan instalment as principal and interest.'}</p>
    </Modal>
  );
}

export function BillsDialog({ line, onClose, onSaved }) {
  const [data, setData] = useState(null);
  const [amt, setAmt] = useState({});                 // doc_id -> typed amount (only ticked bills are here)
  const [hand, setHand] = useState([]);               // [{ ref, amount }]
  const [all, setAll] = useState(false);
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!line) return undefined;
    let alive = true;
    setData(null); setAmt({}); setHand([]); setAll(false); setQ('');
    dbApi.lineBills(line.id).then((r) => {
      if (!alive) return;
      setData(r);
      const start = r.chosen.length ? r.chosen : r.suggested;
      setAmt(Object.fromEntries(start.filter((b) => b.doc_id).map((b) => [b.doc_id, String(b.amount)])));
      setHand(start.filter((b) => !b.doc_id).map((b) => ({ ref: b.ref, amount: String(b.amount) })));
      setAll(!r.bills.some((b) => b.mine));
    }).catch((e) => { toast.error(errText(e, 'Could not load the open bills.')); onClose(); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [line]);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (data?.bills || []).filter((b) => (all || b.mine || amt[b.doc_id] !== undefined) && (!t || `${b.party} ${b.ref}`.toLowerCase().includes(t)));
  }, [data, all, q, amt]);
  if (!line) return null;
  const part = line.splits?.length ? line.splits.find((p) => ['Sundry Debtors', 'Sundry Creditors'].includes(p.group)) || line.splits[0] : null;
  const want = part ? part.amount : amountOf(line);
  const used = r2(Object.values(amt).reduce((s, v) => s + num(v), 0) + hand.reduce((s, h) => s + num(h.amount), 0));
  const rest = r2(want - used);
  const sales = !!line.credit;

  function tick(b, on) {
    setAmt((m) => {
      const n = { ...m };
      if (!on) { delete n[b.doc_id]; return n; }
      n[b.doc_id] = String(rest > 0 ? Math.min(rest, b.open) : b.open);
      return n;
    });
  }
  async function save(clear) {
    setBusy(true);
    try {
      const bills = clear ? [] : [...Object.entries(amt).map(([id, v]) => ({ doc_id: id, ref: data.bills.find((b) => b.doc_id === id)?.ref || '', amount: num(v) })), ...hand.filter((h) => h.ref.trim()).map((h) => ({ doc_id: '', ref: h.ref.trim(), amount: num(h.amount) }))];
      await dbApi.setLineBills(line.id, bills);
      toast.success(bills.length ? `Set against ${bills.length} bill${bills.length === 1 ? '' : 's'}.` : 'No bill is set against this line now.');
      onSaved();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }
  const any = Object.keys(amt).length + hand.filter((h) => h.ref.trim()).length;

  return (
    <Modal open onClose={onClose} busy={busy} wide testId="db-bills-dialog" title={`Which ${sales ? 'invoices' : 'bills'} does this ${inrRs(want)} settle?`} subtitle={head(line)}
      footer={(
        <>
          {line.bills?.length > 0 && <Btn kind="danger" className="mr-auto" disabled={busy} onClick={() => save(true)}>Remove the matching</Btn>}
          <Btn onClick={onClose} disabled={busy}>Cancel</Btn>
          <Btn kind="green" busy={busy} disabled={!any || rest < 0} onClick={() => save(false)}>✓ Save</Btn>
        </>
      )}>
      {!data ? <p className="text-sm text-slate-500">Loading the open {sales ? 'invoices' : 'bills'}…</p> : (
        <div className="space-y-3">
          {data.suggested.length > 0 && <Note tone="green">Databridge found {data.suggested.length === 1 ? 'a bill that fits' : `${data.suggested.length} bills that fit`}. Check and save.</Note>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-[13px] text-slate-700"><Tick checked={all} onChange={setAll} label="Show bills of every party" />Show bills of every party</label>
            <input className={cx(inputBase, 'h-8 w-56 text-xs')} placeholder="Search party or bill no." aria-label="Search bills" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          {shown.length === 0 ? <Empty title={`No open ${sales ? 'sales invoices' : 'purchase bills'} found`} hint="Upload them in Databridge, or type the bill number below if the bill is only in Tally." /> : (
            <div className="max-h-[300px] overflow-auto border border-slate-200">
              <table className="w-full min-w-[640px] text-sm" data-testid="db-bills-table">
                <colgroup><col style={{ width: 40 }} /><col /><col style={{ width: 130 }} /><col style={{ width: 118 }} /><col style={{ width: 120 }} /><col style={{ width: 140 }} /></colgroup>
                <thead className="sticky top-0 border-b border-slate-200 bg-slate-50"><tr><th /><Th>Party</Th><Th>{sales ? 'Invoice no.' : 'Bill no.'}</Th><Th>Date</Th><Th right>Still open</Th><Th right>Settled now</Th></tr></thead>
                <tbody>
                  {shown.map((b) => {
                    const on = amt[b.doc_id] !== undefined;
                    return (
                      <tr key={b.doc_id} className={cx('border-b border-slate-100', on && 'bg-blue-50/60')}>
                        <td className="px-3 py-2"><Tick checked={on} onChange={(v) => tick(b, v)} label={`Settle ${b.ref}`} /></td>
                        <td className="truncate px-3 py-2 font-semibold text-slate-900">{b.party}</td>
                        <td className="px-3 py-2 font-mono text-[12.5px]">{b.ref}</td>
                        <td className="px-3 py-2 text-[13px]">{b.date ? fmtDate(b.date) : '—'}</td>
                        <td className="px-3 py-2 text-right tabular-nums" title={b.returned ? `Total ${inr(b.total)}, less returns ${inr(b.returned)}` : undefined}>{inr(b.open)}{b.open !== b.total && <span className="block text-[11px] text-slate-400">of {inr(b.total)}</span>}</td>
                        <td className="px-3 py-1.5">{on && <input className={cx(inputCls, 'h-8 text-right tabular-nums', num(amt[b.doc_id]) > b.open + 0.005 && 'border-red-400 bg-red-50')} inputMode="decimal" aria-label={`Amount for ${b.ref}`} value={amt[b.doc_id]} onChange={(e) => setAmt((m) => ({ ...m, [b.doc_id]: e.target.value }))} />}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {hand.map((h, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_150px_32px] items-center gap-2">
              <input className={inputCls} placeholder="Bill number, exactly as in Tally" aria-label="Bill number" value={h.ref} onChange={(e) => setHand((x) => x.map((y, k) => (k === i ? { ...y, ref: e.target.value } : y)))} />
              <input className={cx(inputCls, 'text-right')} inputMode="decimal" aria-label="Bill amount" value={h.amount} onChange={(e) => setHand((x) => x.map((y, k) => (k === i ? { ...y, amount: e.target.value } : y)))} />
              <button type="button" data-no-save="1" aria-label="Remove this bill" className="text-slate-400 hover:text-red-600" onClick={() => setHand((x) => x.filter((_, k) => k !== i))}><Trash2 className="h-4 w-4" /></button>
            </div>
          ))}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Btn small icon={Plus} onClick={() => setHand((h) => [...h, { ref: '', amount: rest > 0 ? String(rest) : '' }])}>A bill that is only in Tally</Btn>
            <span className={cx('text-[13px] font-bold', rest < 0 ? 'text-red-700' : 'text-slate-700')} aria-live="polite">
              {rest < 0 ? `${inrRs(-rest)} more than the bank line` : rest === 0 ? <span className="text-green-700">✓ All of {inrRs(want)} is settled</span> : any ? `${inrRs(rest)} stays on account` : ''}
            </span>
          </div>
        </div>
      )}
    </Modal>
  );
}

// What a bank line is set to beyond its ledger: small chips under the ledger box.
export function LineMarks({ line }) {
  if (!line.splits?.length && !line.bills?.length) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {line.splits?.length > 0 && <Chip tone="navy" title={line.splits.map((p) => `${p.ledger} ${inr(p.amount)}`).join('\n')}>Split in {line.splits.length}</Chip>}
      {line.bills?.length > 0 && <Chip tone="green" title={line.bills.map((b) => `${b.ref} ${inr(b.amount)}`).join('\n')}>{line.bills.length === 1 ? `Bill ${line.bills[0].ref}` : `${line.bills.length} bills`}</Chip>}
    </span>
  );
}
