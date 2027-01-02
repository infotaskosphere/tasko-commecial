// Databridge: an export batch going straight into Tally, a few vouchers at a time, each with its own answer.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, inrRs } from './api';
import { useDb } from './DbContext';
import TallyStatus, { useTally } from './TallyStatus';
import { sendLot } from './tallyLink';
import { Btn, Card, Chip, Note, Stat, Th } from './ui';

const LOT = 15;

export default function TallySend({ batch, onDone, onReopened }) {
  const { reloadLedgers } = useDb();
  const [st, setSt] = useState(null);                 // what the server knows: done, failed, unsure, left
  const [going, setGoing] = useState(false);
  const [stopped, setStopped] = useState('');
  const [busy, setBusy] = useState('');
  const stop = useRef(false);
  const alive = useRef(true);
  const started = useRef(false);
  const tally = useTally(!!st && st.left > 0);
  const company = st?.company || batch.tally_company;

  useEffect(() => { alive.current = true; return () => { alive.current = false; stop.current = true; }; }, []);
  useEffect(() => { dbApi.sendPieces(batch.id).then((r) => alive.current && setSt(r.state)).catch((e) => setStopped(errText(e, 'This batch could not be opened.'))); }, [batch.id]);

  const go = useCallback(async () => {
    setGoing(true); setStopped(''); stop.current = false;
    try {
      const p = await dbApi.sendPieces(batch.id);
      let masters = p.masters;
      for (let i = 0; i < p.vouchers.length && !stop.current; i += LOT) {
        // eslint-disable-next-line no-await-in-loop
        const r = await sendLot({ batch: batch.id, company, masters, vouchers: p.vouchers.slice(i, i + LOT) });
        masters = [];
        // eslint-disable-next-line no-await-in-loop
        const now = await dbApi.sendAnswers(batch.id, { company, answers: r.answers, masters: r.masters || {} });
        if (alive.current) setSt(now);
        if (r.stopped) { if (alive.current) setStopped(r.stopped); break; }
      }
    } catch (e) {
      if (alive.current) setStopped(e?.response ? errText(e) : e.message || 'Sending stopped.');
      try { const r = await dbApi.sendPieces(batch.id); if (alive.current) setSt(r.state); } catch { /* shown as it was */ }
    } finally { if (alive.current) { setGoing(false); reloadLedgers(); } }
  }, [batch.id, company, reloadLedgers]);

  const isOpen = tally.state === 'open' && tally.companies.some((c) => c.name.trim().toLowerCase() === company.trim().toLowerCase());
  // the button that made this batch already said "Send": it starts by itself the first time, never when opened again later
  useEffect(() => {
    if (started.current || !st || !isOpen) return;
    started.current = true;
    if (st.done === 0 && !st.failed.length && !st.unsure.length && Date.now() - new Date(batch.created_at).getTime() < 120000) go();
  }, [st, isOpen, go, batch.created_at]);

  async function act(name, work, say) {
    setBusy(name);
    try { const r = await work(); setSt(r); if (say) toast.success(say); if (r.empty) onReopened(); return r; } catch (e) { toast.error(errText(e)); return null; } finally { setBusy(''); }
  }
  const total = st?.total || batch.count;
  const all = st && st.done === total;

  return (
    <div className="space-y-4" data-testid="db-tally-send">
      <Card padded={false} title={all ? <span className="text-green-700">✓ All {total} entries are in Tally</span> : going ? `Sending to Tally… ${st?.done || 0} of ${total}` : 'Send to Tally'} right={<span>Company <b>{company}</b> · {batch.count} entries · {inrRs(batch.total)}</span>}>
        <div className="space-y-4 p-4">
          <div className="h-2.5 w-full bg-slate-200"><div className="h-2.5 bg-[#16A34A] transition-all" style={{ width: `${Math.round(((st?.done || 0) / Math.max(1, total)) * 100)}%` }} /></div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat value={st?.done ?? '–'} label="In Tally" tone="green" /><Stat value={st?.left ?? '–'} label="Still to send" tone="blue" />
            <Stat value={st?.failed.length ?? '–'} label="Refused by Tally" tone="red" /><Stat value={st?.masters?.made ?? 0} label={`New ledgers made · ${st?.masters?.there ?? 0} were there`} tone="navy" />
          </div>
          {stopped && <Note tone="amber">{stopped}</Note>}
          {st?.left > 0 && !going && !isOpen && (
            <>
              <TallyStatus tally={tally} prefer={company} />
              {tally.state === 'open' && tally.companies.length > 0 && <Note tone="amber">These entries are for “{company}”, which is not open in Tally. Open it there, then press Check again.</Note>}
            </>
          )}
          {st?.left > 0 && (
            <div className="flex flex-wrap gap-2">
              {going ? <Btn onClick={() => { stop.current = true; }}>Stop after this lot</Btn> : <Btn kind="green" disabled={!isOpen} onClick={go}>{st.done || st.failed.length ? `Send the other ${st.left}` : `Send ${st.left} entries`}</Btn>}
            </div>
          )}
          {all && <p className="text-[13.5px] text-slate-700">Open the Day Book in Tally to see them. They are marked as exported here, so they are not sent a second time.</p>}
        </div>
      </Card>

      {st?.unsure.length > 0 && (
        <Card title="Please look in Tally" right={<Chip tone="amber">No answer came</Chip>}>
          <div className="space-y-2 text-[13.5px] text-slate-700">
            <p>Tally did not say whether it took {st.unsure.length === 1 ? 'this entry' : 'these entries'}. Look in the Day Book first, so nothing is entered twice.</p>
            {st.unsure.map((x) => (
              <div key={x.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2"><b>{x.label}</b>
                <span className="flex gap-2"><Btn small disabled={!!busy} onClick={() => act('found', () => dbApi.sendFound(batch.id, [x.id]))}>It is in Tally</Btn><Btn small disabled={!!busy} onClick={() => act('again', () => dbApi.sendAgain(batch.id, [x.id]))}>It is not there: send again</Btn></span></div>
            ))}
          </div>
        </Card>
      )}

      {(st?.failed.length > 0 || st?.masters?.failed?.length > 0) && (
        <Card padded={false} title="Refused by Tally" right={<span>Nothing was entered for these</span>}>
          <div className="max-h-[360px] overflow-auto">
            <table className="w-full min-w-[640px] text-sm" data-testid="db-tally-refused">
              <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Entry</Th><Th>What Tally said</Th></tr></thead>
              <tbody>
                {(st.masters?.failed || []).map((x) => <tr key={`m${x.name}`} className="border-b border-slate-100"><td className="px-3 py-2 font-semibold">Ledger or item: {x.name}</td><td className="px-3 py-2 text-red-700">{x.message}</td></tr>)}
                {st.failed.map((x) => <tr key={x.id} className="border-b border-slate-100"><td className="px-3 py-2 font-semibold">{x.label}</td><td className="px-3 py-2 text-red-700">{x.message}</td></tr>)}
              </tbody>
            </table>
          </div>
          {st.failed.length > 0 && !going && (
            <div className="flex flex-wrap gap-2 border-t border-slate-200 px-4 py-3">
              <Btn kind="navy" disabled={!!busy} busy={busy === 'again'} onClick={async () => { if (await act('again', () => dbApi.sendAgain(batch.id, st.failed.map((x) => x.id)))) go(); }}>I corrected it in Tally: send again</Btn>
              <Btn disabled={!!busy} busy={busy === 'back'} onClick={() => act('back', () => dbApi.sendGiveBack(batch.id), 'These entries can be edited and exported again.')}>Correct them in Databridge</Btn>
            </div>
          )}
        </Card>
      )}
      <Btn icon={ArrowLeft} disabled={going} onClick={onDone}>Back to Databridge</Btn>
    </div>
  );
}
