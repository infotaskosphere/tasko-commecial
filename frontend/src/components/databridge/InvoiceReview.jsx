// Databridge: check one invoice. The document on the left, what was read on the right, each field ticked or marked.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, ArrowLeft, Check, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, fmtDate, inr } from './api';
import { useDb } from './DbContext';
import LedgerSelect from './LedgerSelect';
import Modal from './Modal';
import { Btn, Card, Chip, Note, Seg, Th, Tick, cx, inputCls, monoCls } from './ui';

const num = (v) => { const n = parseFloat(String(v ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };
const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
const str = (n) => (n === null || n === undefined || n === 0 || n === '0' ? '' : String(n));

const FIELD_OF = {
  supplier_name: 'party', buyer_name: 'party', party_name: 'party', supplier_gstin: 'gstin', buyer_gstin: 'gstin', invoice_no: 'invoice',
  invoice_date: 'invoice', grand_total: 'total', taxable_amount: 'taxable', cgst_amount: 'tax', sgst_amount: 'tax', igst_amount: 'tax', total_gst: 'tax', cess_amount: 'tax', place_of_supply: 'pos', items: 'items',
};
const CODE_FIELD = {
  totals_mismatch: 'total', not_balanced: 'total', date_outside_fy: 'invoice', date_missing: 'invoice', party_missing: 'party', number_missing: 'invoice',
  no_items: 'items', item_qty: 'items', item_name_missing: 'items', duplicate: 'invoice', missing_invoice_no: 'invoice', missing_total: 'total',
};
const STATES = ['Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh', 'Chhattisgarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Goa', 'Gujarat',
  'Haryana', 'Himachal Pradesh', 'Jammu and Kashmir', 'Jharkhand', 'Karnataka', 'Kerala', 'Ladakh', 'Lakshadweep', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland',
  'Odisha', 'Puducherry', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand', 'West Bengal'];
const TAX_HEADS = [['cgst', 'CGST'], ['sgst', 'SGST'], ['igst', 'IGST'], ['cess', 'Cess']];

function formFromDoc(d) {
  const lines = (d.charges || []).map((c) => ({ kind: Number(c.amount) < 0 ? 'discount' : 'add', label: c.label || (Number(c.amount) < 0 ? 'Trade discount' : 'Freight and packing'), amount: String(Math.abs(c.amount)), ledger: c.ledger || '' }));
  if (d.tds && Number(d.tds.amount) > 0) lines.push({ kind: 'tds', label: `TDS${d.tds.rate ? ` @ ${d.tds.rate}%` : ''}`, amount: String(d.tds.amount), ledger: d.tds.ledger || '', rate: d.tds.rate || '' });
  return {
    party_name: d.party_name || '', party_gstin: d.party_gstin || '', invoice_no: d.invoice_no || '', invoice_date: (d.invoice_date || '').slice(0, 10),
    place_of_supply: d.place_of_supply || '', is_return: !!d.is_return, original_no: d.original_no || '', original_date: (d.original_date || '').slice(0, 10), mode: d.mode === 'item' ? 'item' : 'accounting',
    taxable: str(d.taxable), cgst: str(d.cgst), sgst: str(d.sgst), igst: str(d.igst), cess: str(d.cess), total: str(d.total),
    items: (d.items || []).map((i) => ({ name: i.name || '', hsn: i.hsn || '', qty: str(i.qty), unit: i.unit || 'Nos', rate: str(i.rate), amount: str(i.amount), gst_rate: str(i.gst_rate), ledger: i.ledger || '' })),
    lines, ledgers: { ...(d.ledgers || {}) },
  };
}

function bodyFromForm(f, purchase) {
  const charges = f.lines.filter((l) => l.kind !== 'tds' && num(l.amount)).map((l) => ({
    label: l.label, ledger: l.ledger, amount: l.kind === 'discount' ? -Math.abs(num(l.amount)) : Math.abs(num(l.amount)),
  }));
  const t = purchase && !f.is_return ? f.lines.find((l) => l.kind === 'tds' && num(l.amount)) : null;
  return {
    party_name: f.party_name, party_gstin: f.party_gstin, invoice_no: f.invoice_no, invoice_date: f.invoice_date, place_of_supply: f.place_of_supply, mode: f.mode,
    is_return: f.is_return, original_no: f.is_return ? f.original_no : '', original_date: f.is_return ? f.original_date : '',
    taxable: num(f.taxable), cgst: num(f.cgst), sgst: num(f.sgst), igst: num(f.igst), cess: num(f.cess), total: num(f.total),
    items: f.items.map((i) => ({ name: i.name, hsn: i.hsn, qty: num(i.qty), unit: i.unit, rate: num(i.rate), amount: num(i.amount), gst_rate: num(i.gst_rate), ledger: i.ledger })),
    charges, tds: t ? { rate: num(t.rate) || null, amount: num(t.amount), ledger: t.ledger } : null, ledgers: f.ledgers,
  };
}

function DocPreview({ doc }) {
  const [url, setUrl] = useState('');
  const [kind, setKind] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true; let made = '';
    setUrl(''); setFailed(false);
    if (!doc?.has_file) return undefined;
    dbApi.documentBlob(doc.id).then((b) => { if (!alive) return; made = URL.createObjectURL(b); setKind((b.type || '').includes('pdf') ? 'pdf' : 'image'); setUrl(made); }).catch(() => alive && setFailed(true));
    return () => { alive = false; if (made) URL.revokeObjectURL(made); };
  }, [doc?.id, doc?.has_file]);
  const how = { text: 'read from the file itself', text_layer: 'read from the PDF text', ocr: 'read by the local reader (OCR)', ai: 'read by the free AI reader', excel: 'from your Excel file', gstr2b: 'from the GSTR-2B', none: 'could not be read' }[doc?.extraction_method] || 'read locally';
  return (
    <Card padded={false} className="flex min-h-[520px] flex-col">
      <div className="min-h-[460px] flex-1 bg-slate-100">
        {url && kind === 'pdf' && <iframe title="Uploaded invoice" src={url} className="h-[620px] w-full border-0" data-testid="db-preview-pdf" />}
        {url && kind === 'image' && <img alt="Uploaded invoice" src={url} className="mx-auto max-h-[620px] max-w-full object-contain" />}
        {!url && !failed && doc?.has_file && <p className="p-6 text-sm text-slate-500">Loading the document…</p>}
        {(failed || (doc && !doc.has_file)) && (
          <div className="p-6 text-sm text-slate-600">
            <p className="font-bold text-slate-800">{doc?.source === 'excel' ? 'This invoice came from your Excel file' : doc?.source === 'gstr2b' ? 'This entry was made from the GSTR-2B' : 'The original file is not available'}</p>
            {doc?.source === 'gstr2b' && <p className="mt-1 text-xs">{doc.file_name}{doc.gstr2b?.itc === false ? ' · ITC not available' : ''}{doc.gstr2b?.rcm ? ' · reverse charge' : ''}. The bill itself is not uploaded, so its items are not known.</p>}
            {doc?.source === 'excel' && <p className="mt-1 text-xs">{doc.file_name}{doc.source_rows?.length ? ` · rows ${doc.source_rows[0]}${doc.source_rows.length > 1 ? ` to ${doc.source_rows[doc.source_rows.length - 1]}` : ''}` : ''}</p>}
          </div>
        )}
      </div>
      <p className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-4 py-2 text-xs text-slate-500">
        <span>Uploaded file: {doc?.file_name || '—'}{doc?.pages ? ` · ${doc.pages} page${doc.pages === 1 ? '' : 's'}` : ''} · {how}</span>
        {url && <a href={url} target="_blank" rel="noreferrer" className="font-semibold text-[#1F6FB2] hover:underline">Open the file in a new tab</a>}
      </p>
    </Card>
  );
}

function Row({ label, issues, children, wide }) {
  const bad = issues && issues.length > 0;
  return (
    <div className="grid grid-cols-[150px_minmax(0,1fr)_28px] items-center gap-3 border-b border-slate-100 px-4 py-2.5 last:border-0">
      <span className="text-[13px] font-semibold text-slate-700">{label}</span>
      <div className={cx('grid min-w-0 gap-2', wide)}>{children}</div>
      {bad
        ? <span title={issues.join(' ')} aria-label={`Check: ${issues.join(' ')}`}><AlertTriangle className="h-4 w-4 text-amber-500" /></span>
        : <Check className="h-4 w-4 text-green-600" aria-label="ok" />}
    </div>
  );
}

function CreateLedger({ open, onClose, initialName, onCreated }) {
  const { clientId, groups, reloadLedgers } = useDb();
  const [name, setName] = useState('');
  const [group, setGroup] = useState('Indirect Expenses');
  const [gstin, setGstin] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setName(initialName || ''); setGstin(''); } }, [open, initialName]);
  async function go() {
    setBusy(true);
    try {
      const r = await dbApi.mastersCreate({ client_id: clientId, ledgers: [{ name: name.trim(), group, gstin }], items: [] });
      if (!r.ledgers_created) { toast.error('That ledger could not be created. Check the name, group and GSTIN, or it already exists.'); return; }
      await reloadLedgers();
      toast.success(`Ledger ${name.trim()} created.`);
      onCreated(name.trim(), group);
      onClose();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Modal open={open} onClose={onClose} busy={busy} title="Create ledger" subtitle="It appears in every ledger list and in the next Tally masters file."
      footer={<><Btn kind="ghost" onClick={onClose} disabled={busy}>Cancel</Btn><Btn kind="green" busy={busy} disabled={!name.trim()} onClick={go}>✓ Create ledger</Btn></>}>
      <div className="space-y-3">
        <label className="block"><span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Ledger name</span>
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} aria-label="Ledger name" /></label>
        <label className="block"><span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Under (Tally group)</span>
          <select className={inputCls} value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Group">
            {(groups.length ? groups : ['Sundry Creditors', 'Sundry Debtors', 'Indirect Expenses']).map((g) => <option key={g}>{g}</option>)}
          </select></label>
        {['Sundry Creditors', 'Sundry Debtors'].includes(group) && (
          <label className="block"><span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">GSTIN (optional)</span>
            <input className={cx(inputCls, monoCls)} value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase())} aria-label="GSTIN" /></label>
        )}
      </div>
    </Modal>
  );
}

export default function InvoiceReview({ docId, position, onBack, onNext }) {
  const { clientId, settings, ledgers } = useDb();
  const [doc, setDoc] = useState(null);
  const [f, setF] = useState(null);
  const [loadErr, setLoadErr] = useState('');
  const [state, setState] = useState('saved');         // saved | dirty | saving
  const [busy, setBusy] = useState('');
  const [remember, setRemember] = useState(true);
  const [mk, setMk] = useState(false);
  const [itemNames, setItemNames] = useState(new Set());
  const timer = useRef(null);
  const seq = useRef(0);
  const first = useRef(true);
  const fRef = useRef(null);
  fRef.current = f;

  const purchase = doc?.kind !== 'sales';
  const o = settings?.options || {};

  useEffect(() => {
    let alive = true;
    setDoc(null); setF(null); setLoadErr(''); setState('saved'); first.current = true;
    dbApi.document(docId).then((d) => { if (alive) { setDoc(d); setF(formFromDoc(d)); } }).catch((e) => alive && setLoadErr(errText(e, 'This invoice could not be opened.')));
    return () => { alive = false; clearTimeout(timer.current); };
  }, [docId]);

  useEffect(() => {
    if (!clientId) return;
    dbApi.masters(clientId, 'item').then((r) => setItemNames(new Set((r.rows || []).map((x) => String(x.name).toLowerCase())))).catch(() => {});
  }, [clientId]);

  const persist = useCallback(async (confirm) => {
    const cur = fRef.current;
    if (!cur) return null;
    const mine = ++seq.current;
    setState('saving');
    const res = await dbApi.patchDocument(docId, { ...bodyFromForm(cur, doc?.kind !== 'sales'), confirm: !!confirm, remember: !!(confirm && remember) });
    if (mine === seq.current) {
      setDoc((d) => ({ ...d, ...res }));
      setState(timer.current ? 'dirty' : 'saved');
    }
    return res;
  }, [docId, doc?.kind, remember]);

  // Save as you type: a moment after the last change.
  useEffect(() => {
    if (!f || !doc) return undefined;
    if (first.current) { first.current = false; return undefined; }
    setState('dirty');
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { timer.current = null; persist(false).catch((e) => { setState('dirty'); toast.error(errText(e, 'Could not save your changes.')); }); }, 700);
    return () => clearTimeout(timer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f]);

  async function flush() {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; await persist(false); }
  }
  const set = (patch) => setF((p) => ({ ...p, ...patch }));
  const setLed = (k, v) => setF((p) => ({ ...p, ledgers: { ...p.ledgers, [k]: v } }));

  // ------------------------------------------------------------------ live numbers
  const calc = useMemo(() => {
    if (!f) return {};
    const itemsSum = r2(f.items.reduce((s, i) => s + num(i.amount), 0));
    const charge = r2(f.lines.filter((l) => l.kind !== 'tds').reduce((s, l) => s + (l.kind === 'discount' ? -Math.abs(num(l.amount)) : Math.abs(num(l.amount))), 0));
    const tds = purchase && !f.is_return ? r2(f.lines.filter((l) => l.kind === 'tds').reduce((s, l) => s + Math.abs(num(l.amount)), 0)) : 0;
    const itemMode = f.mode === 'item' && f.items.length > 0;
    const taxable = itemMode ? r2(itemsSum + charge) : num(f.taxable);
    const gst = r2(num(f.cgst) + num(f.sgst) + num(f.igst) + num(f.cess));
    const expected = r2(taxable + gst);
    const total = num(f.total);
    return { itemsSum, charge, tds, itemMode, taxable, gst, expected, total, diff: r2(total - expected), net: r2(total - tds) };
  }, [f, purchase]);

  const issues = useMemo(() => {
    const out = [];
    (doc?.warnings || []).forEach((w) => { if (w.severity === 'error' || w.severity === 'warn') out.push({ field: FIELD_OF[w.field] || (w.field === 'file' ? 'file' : ''), message: w.message, severity: w.severity, code: w.code }); });
    (doc?.checks || []).forEach((c) => { if (c.severity === 'error' || c.severity === 'warn') out.push({ field: CODE_FIELD[c.code] || '', message: c.message.replace(/^[^:]*: /, ''), severity: c.severity, code: c.code }); });
    return out;
  }, [doc]);
  const forField = (k) => issues.filter((i) => i.field === k).map((i) => i.message);
  const issueCount = issues.length;
  const goodGstin = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test((f?.party_gstin || '').trim());
  const gstinWarn = issues.some((i) => i.field === 'gstin');

  async function saveNext() {
    setBusy('save');
    try {
      await flush();
      const res = await persist(true);
      if (!res?.saved_ok) { toast.error(`Still to fix: ${[...(res?.warnings || []), ...(res?.checks || [])].filter((w) => w.severity === 'error').slice(0, 2).map((w) => w.message.replace(/^[^:]*: /, '')).join(' ') || 'some fields are marked on this page.'}`); return; }
      toast.success('Saved. This invoice is ready to export.');
      onNext(true);
    } catch (e) { toast.error(errText(e, 'Could not save this invoice.')); } finally { setBusy(''); }
  }
  async function back(skip) {
    setBusy(skip ? 'skip' : 'back');
    try { await flush(); } catch (e) { toast.error(errText(e, 'Could not save your changes.')); setBusy(''); return; }
    setBusy('');
    if (skip) onNext(false); else onBack();
  }
  async function remove() {
    if (!window.confirm('Delete this invoice from Databridge? The uploaded file is removed too. This cannot be undone.')) return;
    try { await dbApi.deleteDocuments([docId]); toast.success('Deleted.'); onNext(false, true); } catch (e) { toast.error(errText(e)); }
  }

  if (loadErr) return (
    <div className="space-y-4"><Btn icon={ArrowLeft} onClick={onBack}>Back to list</Btn><Note tone="red">{loadErr}</Note></div>
  );
  if (!doc || !f) return (
    <div className="space-y-4"><Btn icon={ArrowLeft} onClick={onBack}>Back to list</Btn><p className="text-sm text-slate-500">Opening the invoice…</p></div>
  );

  const note = f.is_return ? (purchase ? 'Debit Note' : 'Credit Note') : '';
  const goods = purchase ? 'purchase' : 'sales';
  const goodsDefault = purchase ? o.purchase_ledger : o.sales_ledger;
  const defaultTax = (k) => o[`${k}_${purchase ? 'in' : 'out'}`] || '';
  const defaultFor = (l) => {
    if (l.kind === 'tds') return o.tds_ledger || '';
    if (l.kind === 'discount') return (purchase ? o.discount_purchase : o.discount_sales) || '';
    return /freight|carriage|transport|cartage|shipping|courier/i.test(l.label) ? ((purchase ? o.freight_purchase : o.freight_sales) || '') : (o.other_charge_ledger || '');
  };
  const setLine = (i, patch) => set({ lines: f.lines.map((l, k) => (k === i ? { ...l, ...patch } : l)) });
  const setItem = (i, patch) => set({ items: f.items.map((it, k) => {
    if (k !== i) return it;
    const n = { ...it, ...patch };
    if (('qty' in patch || 'rate' in patch) && num(n.qty) && num(n.rate)) n.amount = String(r2(num(n.qty) * num(n.rate)));
    return n;
  }) });
  const partyLedger = f.ledgers.party || f.party_name;
  const taxHeads = TAX_HEADS.filter(([k]) => num(f[k]) > 0);

  return (
    <div className="space-y-4" data-testid="db-review">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Btn icon={ArrowLeft} onClick={() => back(false)} busy={busy === 'back'}>Back to list</Btn>
        <p className="min-w-0 flex-1 truncate text-center text-[13px] font-bold text-slate-800">
          {position} · {doc.party_name || doc.file_name}{doc.invoice_no ? ` · ${doc.invoice_no}` : ''}
          <span className="ml-3 text-xs font-normal text-slate-400" aria-live="polite">{state === 'saving' ? 'Saving…' : state === 'dirty' ? 'Unsaved changes…' : '✓ All changes saved'}</span>
        </p>
        <div className="flex flex-wrap gap-2">
          <Btn kind="danger" icon={Trash2} onClick={remove} disabled={doc.status === 'exported'}>Delete</Btn>
          <Btn onClick={() => back(true)} busy={busy === 'skip'}>Skip</Btn>
          <Btn kind="green" onClick={saveNext} busy={busy === 'save'} disabled={doc.status === 'exported'}>✓ Save and next</Btn>
        </div>
      </div>

      {doc.status === 'exported' && <Note tone="blue">This invoice was already exported. To change it, re-open its batch under Export history first.</Note>}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <DocPreview doc={doc} />

        <div className="min-w-0 space-y-4">
          <Card title="Read from the invoice" padded={false}
            right={issueCount ? <Chip tone="amber">⚠ {issueCount} to check</Chip> : <Chip tone="green">✓ Nothing to check</Chip>}>
            <fieldset disabled={doc.status === 'exported'} className="min-w-0">
              <Row label={purchase ? 'Supplier' : 'Customer'} issues={forField('party')}>
                <input className={inputCls} aria-label="Party name" value={f.party_name} onChange={(e) => set({ party_name: e.target.value })} />
              </Row>
              <Row label="Party GSTIN" issues={forField('gstin')}>
                <input className={cx(inputCls, monoCls)} aria-label="Party GSTIN" value={f.party_gstin} onChange={(e) => set({ party_gstin: e.target.value.toUpperCase().replace(/\s/g, '') })} />
              </Row>
              <Row label="This is a">
                <Seg label="Invoice or return" small value={f.is_return ? 'return' : 'invoice'} onChange={(v) => set({ is_return: v === 'return' })}
                  options={[{ value: 'invoice', label: purchase ? 'Purchase bill' : 'Sales invoice' }, { value: 'return', label: purchase ? 'Purchase return (debit note)' : 'Sales return (credit note)' }]} />
              </Row>
              <Row label={note ? 'Note no. / date' : 'Invoice no. / date'} issues={forField('invoice')} wide="grid-cols-2">
                <input className={cx(inputCls, monoCls)} aria-label="Invoice number" value={f.invoice_no} onChange={(e) => set({ invoice_no: e.target.value })} />
                <input type="date" className={inputCls} aria-label="Invoice date" value={f.invoice_date} onChange={(e) => set({ invoice_date: e.target.value })} />
              </Row>
              {note && (
                <Row label="Against invoice" wide="grid-cols-2">
                  <input className={cx(inputCls, monoCls)} aria-label="Original invoice number" placeholder="Original invoice no." value={f.original_no} onChange={(e) => set({ original_no: e.target.value })} />
                  <input type="date" className={inputCls} aria-label="Original invoice date" value={f.original_date} onChange={(e) => set({ original_date: e.target.value })} />
                  {!f.original_no && <span className="col-span-2 text-[11.5px] text-slate-500">Without it the note stands on its own in the party's outstanding bills.</span>}
                </Row>
              )}
              <Row label="Place of supply" issues={forField('pos')}>
                <input className={inputCls} aria-label="Place of supply" list="db-states" placeholder="State printed on the invoice" value={f.place_of_supply} onChange={(e) => set({ place_of_supply: e.target.value })} />
                <datalist id="db-states">{STATES.map((s) => <option key={s} value={s} />)}</datalist>
              </Row>
              <Row label="Taxable value" issues={forField('taxable')}>
                <input className={cx(inputCls, 'text-right tabular-nums')} aria-label="Taxable value" inputMode="decimal"
                  value={calc.itemMode ? String(calc.taxable) : f.taxable} disabled={calc.itemMode} title={calc.itemMode ? 'Worked out from the items and charges below' : ''}
                  onChange={(e) => set({ taxable: e.target.value })} />
              </Row>
              <Row label="CGST / SGST / IGST" issues={forField('tax')} wide="grid-cols-4">
                {TAX_HEADS.map(([k, l]) => (
                  <input key={k} className={cx(inputCls, 'text-right tabular-nums')} aria-label={l} placeholder={l} inputMode="decimal" value={f[k]} onChange={(e) => set({ [k]: e.target.value })} />
                ))}
              </Row>
              <Row label={note ? 'Note total' : 'Invoice total'} issues={forField('total')}>
                <input className={cx(inputCls, 'text-right font-bold tabular-nums')} aria-label="Invoice total" inputMode="decimal" value={f.total} onChange={(e) => set({ total: e.target.value })} />
              </Row>
            </fieldset>
            <div className="space-y-1 border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-[13px]">
              {Math.abs(calc.diff) <= 1
                ? <p className="font-semibold text-green-700"><Check className="mr-1 inline h-3.5 w-3.5" />Taxable + tax {calc.diff ? 'is within ₹1 of' : 'equals'} the total{goodGstin && !gstinWarn ? ' · GSTIN looks right' : ''}</p>
                : <p className="font-semibold text-amber-700"><AlertTriangle className="mr-1 inline h-3.5 w-3.5" />Taxable + tax is {inr(calc.expected)} but the total says {inr(calc.total)} (difference {inr(Math.abs(calc.diff))}).</p>}
              {issues.map((i, k) => (
                <p key={k} className={cx('text-[12.5px]', i.severity === 'error' ? 'font-semibold text-red-700' : 'text-amber-700')}>
                  {i.severity === 'error' ? '! ' : '⚠ '}{i.message}
                </p>
              ))}
            </div>
          </Card>

          <Card title="Ledgers for the voucher" padded={false} right={<span className="flex items-center gap-2"><Tick checked={remember} onChange={setRemember} label="Remember these ledgers for this party" />Remember for this party next time</span>}>
            <fieldset disabled={doc.status === 'exported'} className="min-w-0">
              <Row label={purchase ? 'Party ledger (creditor)' : 'Party ledger (debtor)'}>
                <LedgerSelect ariaLabel="Party ledger" flagNew value={partyLedger} onChange={(v) => setLed('party', v)} group={purchase ? 'Sundry Creditors' : 'Sundry Debtors'} />
                {partyLedger && !ledgers.some((l) => (l.source === 'yours' || l.source === 'learned') && l.name.toLowerCase() === partyLedger.toLowerCase())
                  && <span className="text-[11.5px] font-semibold text-amber-700">New ledger: it will be created in the masters file.</span>}
              </Row>
              <Row label={purchase ? 'Purchase ledger' : 'Sales ledger'}>
                <LedgerSelect ariaLabel="Goods ledger" value={f.ledgers[goods] || goodsDefault || ''} onChange={(v) => setLed(goods, v)} group={purchase ? 'Purchase Accounts' : 'Sales Accounts'} />
              </Row>
              <Row label="Tax ledgers" wide={taxHeads.length > 2 ? 'grid-cols-2' : taxHeads.length === 2 ? 'grid-cols-2' : 'grid-cols-1'}>
                {taxHeads.length === 0 && <span className="text-xs text-slate-500">No GST on this invoice.</span>}
                {taxHeads.map(([k, l]) => <LedgerSelect key={k} ariaLabel={`${l} ledger`} value={f.ledgers[k] || defaultTax(k)} onChange={(v) => setLed(k, v)} group="Duties & Taxes" />)}
              </Row>
              <Row label="Voucher type / no." wide="grid-cols-2">
                <input className={inputCls} readOnly value={note || (purchase ? 'Purchase' : 'Sales')} aria-label="Voucher type" />
                <input className={cx(inputCls, monoCls)} readOnly value={f.invoice_no} aria-label="Voucher number" />
              </Row>
            </fieldset>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-4 py-2.5 text-[13px] text-slate-500">
              <span>Need a new ledger? Create it here and it is chosen for you.</span>
              <Btn small onClick={() => setMk(true)}>+ Create ledger</Btn>
            </div>
          </Card>
        </div>
      </div>

      <Card title="Items" padded={false}
        right={<Seg label="Invoice type" small value={f.mode} onChange={(m) => set({ mode: m })} options={[{ value: 'item', label: 'With items' }, { value: 'accounting', label: 'Accounting invoice' }]} />}>
        {f.mode === 'item' ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-sm">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr><Th>Item (stock item)</Th><Th>HSN</Th><Th right>Qty</Th><Th>Unit</Th><Th right>Rate</Th><Th right>Amount</Th><Th right>GST %</Th><Th>{purchase ? 'Purchase' : 'Sales'} ledger</Th><th className="w-8" /></tr>
              </thead>
              <tbody>
                {f.items.map((it, i) => (
                  <tr key={i} className="border-b border-slate-100">
                    <td className="min-w-[220px] px-3 py-2">
                      <div className="flex items-center gap-2">
                        <input className={inputCls} aria-label={`Item ${i + 1} name`} value={it.name} onChange={(e) => setItem(i, { name: e.target.value })} />
                        {it.name.trim() && <Chip tone={itemNames.has(it.name.trim().toLowerCase()) ? 'blue' : 'amber'}>{itemNames.has(it.name.trim().toLowerCase()) ? 'existing' : 'new item'}</Chip>}
                      </div>
                    </td>
                    <td className="w-24 px-3 py-2"><input className={inputCls} aria-label={`Item ${i + 1} HSN`} value={it.hsn} onChange={(e) => setItem(i, { hsn: e.target.value })} /></td>
                    <td className="w-24 px-3 py-2"><input className={cx(inputCls, 'text-right')} aria-label={`Item ${i + 1} quantity`} inputMode="decimal" value={it.qty} onChange={(e) => setItem(i, { qty: e.target.value })} /></td>
                    <td className="w-20 px-3 py-2"><input className={inputCls} aria-label={`Item ${i + 1} unit`} value={it.unit} onChange={(e) => setItem(i, { unit: e.target.value })} /></td>
                    <td className="w-28 px-3 py-2"><input className={cx(inputCls, 'text-right')} aria-label={`Item ${i + 1} rate`} inputMode="decimal" value={it.rate} onChange={(e) => setItem(i, { rate: e.target.value })} /></td>
                    <td className="w-32 px-3 py-2"><input className={cx(inputCls, 'text-right')} aria-label={`Item ${i + 1} amount`} inputMode="decimal" value={it.amount} onChange={(e) => setItem(i, { amount: e.target.value })} /></td>
                    <td className="w-20 px-3 py-2"><input className={cx(inputCls, 'text-right')} aria-label={`Item ${i + 1} GST rate`} inputMode="decimal" value={it.gst_rate} onChange={(e) => setItem(i, { gst_rate: e.target.value })} /></td>
                    <td className="min-w-[200px] px-3 py-2"><LedgerSelect ariaLabel={`Item ${i + 1} ledger`} value={it.ledger || f.ledgers[goods] || goodsDefault || ''} onChange={(v) => setItem(i, { ledger: v })} /></td>
                    <td className="px-2 py-2"><button type="button" data-no-save="1" aria-label={`Remove item ${i + 1}`} className="text-slate-400 hover:text-red-600" onClick={() => set({ items: f.items.filter((_, k) => k !== i) })}><Trash2 className="h-4 w-4" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {f.items.length === 0 && <p className="px-4 py-3 text-[13px] text-amber-700">⚠ No items were read. Add them below, or switch to Accounting invoice to post the whole bill to one ledger.</p>}
            <div className="px-4 py-2.5"><Btn small icon={Plus} onClick={() => set({ items: [...f.items, { name: '', hsn: '', qty: '', unit: 'Nos', rate: '', amount: '', gst_rate: '', ledger: '' }] })}>Add item</Btn></div>
          </div>
        ) : (
          <p className="px-4 py-3 text-[13px] text-slate-600">Accounting invoice: the whole taxable value goes to the {purchase ? 'purchase' : 'sales'} ledger above, with no stock items.</p>
        )}

        <div className="border-t border-slate-200">
          <div className="flex items-center justify-between px-4 py-3"><h3 className="text-sm font-bold text-slate-900">Discount, charges and deductions</h3><span className="text-xs text-slate-500">Each line goes to its own ledger</span></div>
          {f.lines.length > 0 && (
            <table className="w-full min-w-[760px] text-sm">
              <thead className="border-y border-slate-200 bg-slate-50"><tr><Th>Line</Th><Th>Added or taken off</Th><Th right>Amount</Th><Th>Ledger</Th><th className="w-8" /></tr></thead>
              <tbody>
                {f.lines.map((l, i) => (
                  <tr key={i} className="border-b border-slate-100">
                    <td className="min-w-[200px] px-3 py-2"><input className={inputCls} aria-label={`Line ${i + 1} name`} value={l.label} onChange={(e) => setLine(i, { label: e.target.value })} /></td>
                    <td className="w-64 px-3 py-2">
                      <select className={inputCls} aria-label={`Line ${i + 1} effect`} value={l.kind} onChange={(e) => setLine(i, { kind: e.target.value, ledger: '' })}>
                        <option value="discount">− Reduces taxable value</option>
                        <option value="add">+ Adds to taxable value</option>
                        {purchase && <option value="tds">− Deducted from what you pay (TDS)</option>}
                      </select>
                    </td>
                    <td className="w-36 px-3 py-2"><input className={cx(inputCls, 'text-right')} aria-label={`Line ${i + 1} amount`} inputMode="decimal" value={l.amount} onChange={(e) => setLine(i, { amount: e.target.value })} /></td>
                    <td className="min-w-[220px] px-3 py-2"><LedgerSelect ariaLabel={`Line ${i + 1} ledger`} value={l.ledger || defaultFor(l)} onChange={(v) => setLine(i, { ledger: v })} /></td>
                    <td className="px-2 py-2"><button type="button" data-no-save="1" aria-label={`Remove line ${i + 1}`} className="text-slate-400 hover:text-red-600" onClick={() => set({ lines: f.lines.filter((_, k) => k !== i) })}><Trash2 className="h-4 w-4" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="flex flex-wrap gap-2 px-4 py-2.5">
            <Btn small icon={Plus} onClick={() => set({ lines: [...f.lines, { kind: 'discount', label: 'Trade discount', amount: '', ledger: '' }] })}>Discount</Btn>
            <Btn small icon={Plus} onClick={() => set({ lines: [...f.lines, { kind: 'add', label: 'Freight and packing', amount: '', ledger: '' }] })}>Freight or other charge</Btn>
            {purchase && !note && !f.lines.some((l) => l.kind === 'tds') && <Btn small icon={Plus} onClick={() => set({ lines: [...f.lines, { kind: 'tds', label: 'TDS', amount: '', ledger: '', rate: '' }] })}>TDS</Btn>}
          </div>
        </div>

        <div className="grid border-t border-slate-200 md:grid-cols-[minmax(0,1fr)_320px]">
          <div className={cx('px-4 py-3 text-[13px] font-semibold', Math.abs(calc.diff) <= 1 ? 'bg-green-50 text-green-800' : 'bg-amber-50 text-amber-800')} data-testid="db-sum-line">
            {calc.itemMode ? `Items ${inr(calc.itemsSum)} ` : `Taxable ${inr(calc.taxable)} `}
            {calc.charge ? `${calc.charge < 0 ? '− charges/discount' : '+ charges'} ${inr(Math.abs(calc.charge))} ` : ''}
            = taxable {inr(calc.taxable)} · plus GST {inr(calc.gst)} = {inr(calc.expected)}
            {Math.abs(calc.diff) <= 1 ? <>, which matches the invoice total {inr(calc.total)}.</> : <>, but the invoice total says {inr(calc.total)}.</>}
            {calc.tds > 0 && <span className="mt-1 block font-normal">Net payable to {f.party_name || 'the supplier'} after TDS: {inr(calc.net)}</span>}
          </div>
          <dl className="space-y-1 px-4 py-3 text-[13px]">
            <div className="flex justify-between"><dt>Taxable value</dt><dd className="tabular-nums">{inr(calc.taxable)}</dd></div>
            {TAX_HEADS.filter(([k]) => num(f[k]) > 0).map(([k, l]) => <div key={k} className="flex justify-between"><dt>{l}</dt><dd className="tabular-nums">{inr(num(f[k]))}</dd></div>)}
            <div className="flex justify-between border-t border-slate-200 pt-1 font-bold"><dt>Invoice total</dt><dd className="tabular-nums">{inr(calc.total)}</dd></div>
          </dl>
        </div>
      </Card>

      <Card title="What will be posted" right={<span>Updates a moment after you stop typing · {doc.invoice_date ? fmtDate(doc.invoice_date) : 'no date'}</span>} padded={false}>
        <table className="w-full text-sm" data-testid="db-preview-lines">
          <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Ledger</Th><Th right>Debit</Th><Th right>Credit</Th></tr></thead>
          <tbody>
            {(doc.preview?.lines || []).map((l, i) => (
              <tr key={i} className="border-b border-slate-100"><td className="px-3 py-1.5 font-medium">{l.ledger}</td><td className="px-3 py-1.5 text-right tabular-nums">{l.dr ? inr(l.dr) : ''}</td><td className="px-3 py-1.5 text-right tabular-nums">{l.cr ? inr(l.cr) : ''}</td></tr>
            ))}
            {(doc.preview?.lines || []).length === 0 && <tr><td colSpan={3} className="px-3 py-4 text-center text-xs text-slate-500">Nothing to post yet. Fill the party and amounts above.</td></tr>}
          </tbody>
          {(doc.preview?.lines || []).length > 0 && (
            <tfoot className="bg-slate-50 font-bold"><tr><td className="px-3 py-1.5">Total</td>
              <td className="px-3 py-1.5 text-right tabular-nums">{inr(doc.preview.lines.reduce((s, l) => s + (l.dr || 0), 0))}</td>
              <td className="px-3 py-1.5 text-right tabular-nums">{inr(doc.preview.lines.reduce((s, l) => s + (l.cr || 0), 0))}</td></tr></tfoot>
          )}
        </table>
      </Card>

      <CreateLedger open={mk} onClose={() => setMk(false)} initialName={f.party_name}
        onCreated={(name) => setLed('party', name)} />
    </div>
  );
}
