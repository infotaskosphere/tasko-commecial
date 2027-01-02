// Databridge: Purchase and Sales tabs. Upload many files, see what was read, tick what to export.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Download, FileSpreadsheet, Landmark, RefreshCw, Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, downloadInvoiceReport, errText, fmtDate, inBatches, inr, inrRs } from './api';
import { useDb } from './DbContext';
import { Btn, Card, Chip, Empty, Note, SquareSwitch, Seg, Stat, Th, Tick, cx, inputBase } from './ui';
import { unzip } from '@/lib/unzip';
import useDebouncedValue from '@/hooks/useDebouncedValue';

const SHEET = /\.(xlsx|xls|xlsm|csv)$/i;
const ZIP = /\.zip$/i;
const INVOICE = /\.(pdf|docx?|jpe?g|png|webp|tiff?|bmp)$/i;
const MAX_ZIP_FILES = 1000; const MAX_FILE = 15 * 1024 * 1024;
const holes = (g) => g.missing.map((m) => (m.count === 1 ? m.from : `${m.from} to ${m.to} (${m.count})`));
const ISSUE = {
  pos_gst_mismatch: 'Place of supply and GST',
  duplicate: 'Duplicate invoice', wrong_kind: 'Looks like the other side', no_items_read: 'Add the items', no_items: 'Add the items',
  totals_mismatch: 'Totals do not add up', words_mismatch: 'Total in words differs', not_balanced: 'Does not balance',
  date_outside_fy: 'Date outside the year', party_missing: 'Party missing', missing_supplier: 'Party missing',
  missing_invoice_no: 'Invoice no. missing', number_missing: 'Invoice no. missing', missing_total: 'Total missing',
  missing_date: 'Date missing', bad_date: 'Date not understood', date_missing: 'Date missing', low_confidence: 'Low confidence',
  gstin_checksum: 'Check the GSTIN', bad_gstin: 'Check the GSTIN', same_gstin: 'Buyer and seller are the same',
  gst_split_mismatch: 'Check the GST split', inter_state_cgst: 'Check the GST type', intra_state_igst: 'Check the GST type',
  taxable_worked_out: 'Check the taxable value', discount_after_tax: 'Check the discount', order_number_used: 'Order no. used',
  unreadable: 'Could not be read', read_failed: 'Could not be read', rate_mismatch: 'Check the GST rate', lines_not_total: 'Items do not add up', proforma: 'Proforma invoice',
  item_qty: 'Item quantity missing', ledger_missing: 'Ledger missing', reverse_charge: 'Reverse charge', itc_not_available: 'ITC not available',
};
// What a return is called on each side, in Tally's words.
export const NOTE = { sales: ['credit note', 'Credit notes', 'sales return'], purchase: ['debit note', 'Debit notes', 'purchase return'] };

export function StatusChip({ d }) {
  if (d.status === 'exported') {
    const last = (d.exports || []).slice(-1)[0];
    return <Chip tone="blue">↑ Exported to {last?.target === 'finix' ? 'Finix' : 'Tally'}</Chip>;
  }
  if (d.status === 'ready') return <Chip tone="green">✓ Ready</Chip>;
  if (!d.party_name && !Number(d.total)) return <Chip tone="red">! Unreadable: enter by hand</Chip>;
  const first = (d.issues || [])[0];
  const label = first ? (ISSUE[first.code] || 'Check the fields') : 'Needs a look';
  return <Chip tone={first?.severity === 'error' ? 'red' : 'amber'}>{first?.severity === 'error' ? '! ' : ''}Review: {label}</Chip>;
}

export default function InvoicesTab({ kind, refreshKey, onOpen, onExport, onExcel, on2b, onChanged }) {
  const { clientId, fy, ctx, client } = useDb();
  const [returns, setReturns] = useState(false);
  const noun = returns ? NOTE[kind][0] : kind === 'sales' ? 'sales invoice' : 'purchase invoice';
  const [mode, setModeRaw] = useState(() => { try { return localStorage.getItem('databridge:mode') === 'accounting' ? 'accounting' : 'item'; } catch { return 'item'; } });
  const setMode = (m) => { setModeRaw(m); try { localStorage.setItem('databridge:mode', m); } catch { /* storage is optional */ } };
  const [useAi, setUseAi] = useState(false);
  const [filter, setFilter] = useState('');
  const [q, setQ] = useState('');
  const settledQ = useDebouncedValue(q);
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ documents: [], total: 0, counts: { total: 0, needs_review: 0, ready: 0, exported: 0, attention: 0 } });
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(() => new Set());
  const [progress, setProgress] = useState(null);
  const [report, setReport] = useState(null);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState('');
  const fileRef = useRef(null);
  const cancelRef = useRef(false);
  const PAGE = 50;

  const load = useCallback(async (keepPicks = true) => {
    if (!clientId) return;
    setLoading(true);
    try {
      const r = await dbApi.documents({ client_id: clientId, fy, kind, returns, status: filter, q: settledQ, page, page_size: PAGE });
      setData(r);
      if (!keepPicks) setPicked(new Set());
      else setPicked((p) => new Set([...p].filter((id) => r.documents.some((d) => d.id === id))));
    } catch (e) { toast.error(errText(e, 'Could not load the invoices.')); } finally { setLoading(false); }
  }, [clientId, fy, kind, returns, filter, settledQ, page]);

  useEffect(() => { load(false); }, [load, refreshKey]);
  useEffect(() => { setPage(1); }, [clientId, fy, kind, returns, filter, q]);

  const docs = data.documents;
  const counts = data.counts;
  const pickedDocs = docs.filter((d) => picked.has(d.id));
  const pickedTotal = pickedDocs.reduce((s, d) => s + (Number(d.total) || 0), 0);
  const allOnPage = docs.length > 0 && docs.every((d) => picked.has(d.id));
  const missing = (data.gaps || []).reduce((s, g) => s + g.count, 0);
  const pages = Math.max(1, Math.ceil((data.total || 0) / PAGE));

  async function handleFiles(list) {
    const files = [...list];
    if (!files.length) return;
    if (!clientId) { toast.error('Choose a client first.'); return; }
    const sheets = files.filter((f) => SHEET.test(f.name));
    const invoices = files.filter((f) => !SHEET.test(f.name) && !ZIP.test(f.name)).map((f) => ({ name: f.name, get: async () => f }));
    const skipped = [];
    for (const z of files.filter((f) => ZIP.test(f.name))) {
      try {
        const inside = await unzip(z);
        inside.forEach((e) => {
          if (SHEET.test(e.name)) skipped.push(`${e.path}: a spreadsheet, use Upload Excel for it`);
          else if (!INVOICE.test(e.name)) skipped.push(`${e.path}: not an invoice file`);
          else if (e.size > MAX_FILE) skipped.push(`${e.path}: larger than 15 MB`);
          else invoices.push({ name: e.path, get: e.read });
        });
        if (!inside.length) skipped.push(`${z.name}: nothing inside`);
      } catch (e) { skipped.push(`${z.name}: ${e.message || 'could not be opened'}`); }
    }
    if (invoices.length > MAX_ZIP_FILES) { toast.error(`${invoices.length} files at once is too many. Upload up to ${MAX_ZIP_FILES} at a time.`); return; }
    if (sheets.length) {
      toast.info('Spreadsheets are matched column by column. Opening the Excel upload.');
      onExcel(sheets[0], kind, returns);
    }
    if (!invoices.length) {
      if (skipped.length) setReport({ added: 0, dup: 0, problems: skipped, split: [], cancelled: 0, total: skipped.length });
      return;
    }
    cancelRef.current = false;
    setReport(null);
    setProgress({ done: 0, total: invoices.length });
    const results = await inBatches(invoices, async (f) => {
      if (cancelRef.current) throw new Error('cancelled');
      let file;
      try { file = await f.get(); } catch (e) { throw Object.assign(new Error('zip'), { response: { data: { detail: e.message || 'could not be opened' } } }); }
      return dbApi.uploadDocument(file, { client_id: clientId, kind, fy, mode, use_ai: useAi, is_return: returns });
    }, {
      size: 3,
      onProgress: (done, total) => { setProgress({ done, total }); if (done % 8 === 0) load(); },
    });
    setProgress(null);
    const problems = [...skipped]; const split = [];
    let added = 0; let dup = 0; let notes = 0;
    results.forEach((r, i) => {
      if (!r.ok) { if (r.error?.message !== 'cancelled') problems.push(`${invoices[i].name}: ${errText(r.error, 'could not be uploaded')}`); return; }
      if (r.value.duplicate) { dup += 1; problems.push(r.value.message); return; }
      added += r.value.count || 1;
      if (!returns) notes += (r.value.documents || []).filter((d) => d.is_return).length;
      if (r.value.count > 1) split.push(`${invoices[i].name}: ${r.value.count} invoices found in this file`);
    });
    const cancelled = results.filter((r) => !r.ok && r.error?.message === 'cancelled').length;
    if (notes) split.push(`${notes} ${notes === 1 ? 'file is a credit note and was' : 'files are credit notes and were'} put under ${NOTE[kind][1]}`);
    setReport({ added, dup, problems, split, cancelled, total: invoices.length });
    if (added) toast.success(`${added} ${noun}${added === 1 ? '' : 's'} read.`);
    await load();
    onChanged();
  }

  async function markChecked() {
    setBusy('check');
    try {
      const r = await dbApi.confirmDocuments(pickedDocs.filter((d) => d.status === 'needs_review').map((d) => d.id));
      if (r.confirmed) toast.success(`${r.confirmed} marked as checked.`);
      if (r.held?.length) toast.error(`${r.held.length} still have a problem: ${r.held.slice(0, 3).map((h) => h.party_name || h.invoice_no || 'unnamed').join(', ')}${r.held.length > 3 ? '…' : ''}. Open them to fix.`);
      await load(); onChanged();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(''); }
  }

  async function remove() {
    if (!window.confirm(`Delete ${pickedDocs.length} ${noun}${pickedDocs.length === 1 ? '' : 's'} from Databridge? The uploaded files are removed too. This cannot be undone.`)) return;
    setBusy('delete');
    try {
      const r = await dbApi.deleteDocuments(pickedDocs.map((d) => d.id));
      toast.success(`${r.deleted} deleted${r.kept_because_exported ? `. ${r.kept_because_exported} kept because they were exported (re-open the batch first).` : '.'}`);
      await load(false); onChanged();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(''); }
  }

  async function readAgain() {
    const list = pickedDocs.filter((d) => d.status !== 'exported' && d.source === 'upload');
    setBusy('reread');
    try {
      const out = await inBatches(list, (d) => dbApi.rereadDocument(d.id, useAi), { size: 2 });
      const ok = out.filter((r) => r.ok);
      const more = ok.reduce((s, r) => s + (r.value.added || 0), 0);
      const clean = ok.filter((r) => !r.value.document.errors).length;
      if (ok.length) toast.success(`${ok.length} read again, ${clean} without errors${more ? `, ${more} more invoice${more === 1 ? '' : 's'} found` : ''}.`);
      const bad = out.find((r) => !r.ok);
      if (bad) toast.error(errText(bad.error, 'Some files could not be read again.'));
      await load(); onChanged();
    } finally { setBusy(''); }
  }

  async function getReport() {
    setBusy('report');
    try {
      const name = (client?.company_name || 'Client').replace(/[^\p{L}\p{N} ._-]+/gu, ' ').replace(/\s+/g, ' ').trim();
      await downloadInvoiceReport({ client_id: clientId, kind, fy, returns, ids: pickedDocs.map((d) => d.id) }, `${name} ${fy} ${returns ? NOTE[kind][1].toLowerCase() : `${kind} invoices`}.xlsx`);
      toast.success('Excel downloaded. Yellow cells need a check.');
    } catch (e) { toast.error(errText(e, 'The report could not be made.')); } finally { setBusy(''); }
  }

  const toggleAll = (on) => setPicked(on ? new Set(docs.map((d) => d.id)) : new Set());
  const toggle = (id, on) => setPicked((p) => { const n = new Set(p); if (on) n.add(id); else n.delete(id); return n; });
  const reviewable = useMemo(() => docs.filter((d) => d.status !== 'exported').map((d) => d.id), [docs]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="db-returns-switch">
        <Seg label="Invoices or returns" value={returns ? 'returns' : 'invoices'} onChange={(v) => { setReturns(v === 'returns'); setFilter(''); setPicked(new Set()); setReport(null); }}
          options={[{ value: 'invoices', label: 'Invoices', count: returns ? data.other_total : counts.total }, { value: 'returns', label: NOTE[kind][1], count: returns ? counts.total : data.other_total }]} />
        <span className="text-xs text-slate-500">{returns ? `A ${NOTE[kind][2]} becomes a ${kind === 'sales' ? 'Credit Note' : 'Debit Note'} voucher in Tally, set against the original invoice.` : `${NOTE[kind][2][0].toUpperCase()}${NOTE[kind][2].slice(1)}s are kept separately under ${NOTE[kind][1]}.`}</span>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat value={counts.total} label="Files uploaded" tone="blue" onClick={() => setFilter('')} active={filter === ''} />
        <Stat value={counts.needs_review} label="Need review" tone="amber" onClick={() => setFilter('needs_review')} active={filter === 'needs_review'} />
        <Stat value={counts.ready} label="Ready to export" tone="green" onClick={() => setFilter('ready')} active={filter === 'ready'} />
        <Stat value={counts.exported} label="Exported" tone="navy" onClick={() => setFilter('exported')} active={filter === 'exported'} />
        <Stat value={counts.attention} label="Need attention" tone="red" />
      </div>

      <Card title={`Upload ${noun}s`} right={<span>PDF, Word, JPG/PNG, Excel or ZIP · many files at once</span>}>
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); handleFiles(e.dataTransfer.files); }}
          className={cx('flex flex-wrap items-center gap-4 border-2 border-dashed px-5 py-5 transition-colors', drag ? 'border-[#1F6FB2] bg-blue-50' : 'border-blue-300 bg-[#F5F9FE]')}
          data-testid="db-dropzone"
        >
          <div className="flex h-12 w-12 shrink-0 items-center justify-center bg-[#0D3B66] text-white"><Upload className="h-5 w-5" /></div>
          <div className="min-w-[220px] flex-1">
            <p className="text-[15px] font-bold text-slate-900">Drop files here</p>
            <p className="text-[13px] text-slate-500">or choose them from your computer. A ZIP of invoices is opened by itself, and a PDF with several invoices is split. A spreadsheet opens the Excel upload.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {kind === 'purchase' && !returns && <Btn kind="ghost" icon={Landmark} onClick={on2b} data-testid="db-2b-open" title="Make purchase entries from the GSTR-2B of the GST portal">From GSTR-2B</Btn>}
            <Btn kind="ghost" icon={FileSpreadsheet} onClick={() => onExcel(null, kind, returns)}>Upload Excel</Btn>
            <Btn kind="navy" onClick={() => fileRef.current?.click()} disabled={!!progress}>Choose files</Btn>
          </div>
          <input
            ref={fileRef} type="file" multiple hidden data-testid="db-file-input"
            accept=".pdf,.doc,.docx,.jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,.zip,.xlsx,.xls,.csv"
            onChange={(e) => { handleFiles(e.target.files); e.target.value = ''; }}
          />
        </div>

        {progress && (
          <div className="mt-3" data-testid="db-progress">
            <div className="mb-1 flex items-center justify-between text-xs font-semibold text-slate-600">
              <span>Reading {progress.done} of {progress.total} files…</span>
              <button type="button" data-no-save="1" className="inline-flex items-center gap-1 text-red-700 hover:underline" onClick={() => { cancelRef.current = true; }}>
                <X className="h-3 w-3" />Stop
              </button>
            </div>
            <div className="h-2 w-full bg-slate-200"><div className="h-2 bg-[#16A34A] transition-all" style={{ width: `${Math.round((progress.done / progress.total) * 100)}%` }} /></div>
          </div>
        )}

        {report && (
          <Note tone={report.problems.length ? 'amber' : 'green'} className="mt-3">
            <div className="min-w-0 flex-1">
              <p>
                {report.added} {returns ? noun : 'invoice'}{report.added === 1 ? '' : 's'} read from {report.total} file{report.total === 1 ? '' : 's'}{report.dup ? ` · ${report.dup} already uploaded` : ''}{report.cancelled ? ` · ${report.cancelled} stopped` : ''}.
                {report.added > 0 && ' Use "Review" below for the ones that need a look.'}
              </p>
              {report.split?.length > 0 && <p className="mt-1 text-xs font-normal">{report.split.join(' · ')}</p>}
              {report.problems.length > 0 && (
                <ul className="mt-1 max-h-28 list-disc overflow-auto pl-5 text-xs font-normal">
                  {report.problems.slice(0, 20).map((p, i) => <li key={i}>{p}</li>)}
                  {report.problems.length > 20 && <li>…and {report.problems.length - 20} more</li>}
                </ul>
              )}
            </div>
            <button type="button" data-no-save="1" aria-label="Close" onClick={() => setReport(null)}><X className="h-4 w-4" /></button>
          </Note>
        )}

        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3">
          <div className="flex items-center gap-3">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Invoice type</span>
            <Seg label="Invoice type" value={mode} onChange={setMode} options={[{ value: 'item', label: 'With items' }, { value: 'accounting', label: 'Accounting invoice (ledgers only)' }]} />
          </div>
          <SquareSwitch
            on={useAi} onChange={setUseAi} label="Also use free AI for blurry files"
            hint={useAi ? '(on = unreadable files are also sent to the free AI reader)' : '(off = files stay on your server)'}
            disabled={!ctx?.reader?.ai}
          />
          {!ctx?.reader?.ai && <span className="text-xs text-slate-400">Free AI reader is not set up on this server.</span>}
        </div>
        {mode === 'item' && (
          <p className="mt-2 text-xs text-slate-500">With items: the rows are read from the table on the invoice and kept only when they add up to the taxable value. Otherwise add them on the review screen.</p>
        )}
      </Card>

      <Card
        title={returns ? `${NOTE[kind][1]} (${NOTE[kind][2]}s)` : `${kind === 'sales' ? 'Sales' : 'Purchase'} invoices`}
        padded={false}
        right={(
          <>
            <span className="flex items-center gap-1.5">
              Filter:
              {[['', 'All'], ['needs_review', 'Review'], ['ready', 'Ready'], ['exported', 'Exported']].map(([v, l], i) => (
                <React.Fragment key={v}>
                  {i > 0 && <span className="text-slate-300">·</span>}
                  <button type="button" data-no-save="1" aria-pressed={filter === v} onClick={() => setFilter(v)}
                    className={cx('hover:underline', filter === v ? 'font-bold text-slate-900 dark:text-white' : 'text-slate-500')}>{l}</button>
                </React.Fragment>
              ))}
            </span>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search party, invoice no., file" aria-label="Search invoices" className={cx(inputBase, 'h-8 w-56 text-xs')} />
          </>
        )}
      >
        {data.gaps?.length > 0 && (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-[13px] text-slate-800 dark:border-amber-800 dark:bg-[#2a2310] dark:text-slate-100" data-testid="db-gaps">
            <p className="font-bold">{missing === 1 ? '1 invoice number is missing' : `${missing} invoice numbers are missing`} in {fy}. Upload {missing === 1 ? 'it' : 'them'}, or check if cancelled.</p>
            <ul className="mt-1 max-h-24 space-y-0.5 overflow-auto">
              {data.gaps.map((g) => (
                <li key={g.series}><span className="text-slate-500 dark:text-slate-300">{g.first} to {g.last}:</span> <span className="break-words font-mono text-[12.5px] font-bold text-red-700 dark:text-red-300">{holes(g).join(', ')}</span></li>
              ))}
            </ul>
          </div>
        )}
        {docs.length === 0 ? (
          <Empty
            title={loading ? 'Loading…' : filter || q ? 'Nothing matches this filter.' : `No ${noun}s yet`}
            hint={filter || q ? 'Clear the filter or search to see everything.' : returns ? `Drop ${noun} files above, or use Upload Excel for a list of returns.` : 'Drop invoice files above, or use Upload Excel for a sales or purchase register.'}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1114px] text-sm" data-testid="db-docs-table">
              <colgroup>
                <col style={{ width: 44 }} /><col /><col style={{ width: 150 }} /><col style={{ width: 108 }} /><col style={{ width: 108 }} />
                <col style={{ width: 112 }} /><col style={{ width: 116 }} /><col style={{ width: 230 }} /><col style={{ width: 80 }} />
              </colgroup>
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th className="w-10 px-3 py-2"><Tick checked={allOnPage} onChange={toggleAll} label="Select all on this page" /></th>
                  <Th>Party / GSTIN</Th><Th>{returns ? 'Note no.' : 'Invoice no.'}</Th><Th>Date</Th><Th right>Taxable</Th><Th right>GST</Th><Th right>Total</Th><Th>Status</Th><th className="w-20" />
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} className="border-b border-slate-100 hover:bg-slate-50/70">
                    <td className="px-3 py-2.5"><Tick checked={picked.has(d.id)} onChange={(on) => toggle(d.id, on)} label={`Select ${d.party_name || d.file_name}`} /></td>
                    <td className="min-w-0 px-3 py-2.5">
                      <div className="truncate font-semibold text-slate-900">{d.party_name || d.file_name || '(no name)'}</div>
                      <div className="truncate font-mono text-[11.5px] text-slate-500">{d.party_gstin || (d.party_name ? 'no GSTIN' : '')}</div>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[12.5px]">{d.invoice_no || '—'}{returns && <div className={cx('truncate text-[11px]', d.original_no ? 'text-slate-500' : 'text-amber-700')}>{d.original_no ? `against ${d.original_no}` : 'no original invoice'}</div>}</td>
                    <td className="px-3 py-2.5 text-[13px]">{d.invoice_date ? fmtDate(d.invoice_date) : '—'}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{d.taxable ? inr(d.taxable) : '—'}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{d.gst ? inr(d.gst) : '—'}</td>
                    <td className="px-3 py-2.5 text-right font-bold tabular-nums">{d.total ? inr(d.total) : '—'}</td>
                    <td className="px-3 py-2.5"><StatusChip d={d} /></td>
                    <td className="px-3 py-2.5 text-right"><Btn small kind="ghost" onClick={() => onOpen(d.id, reviewable.includes(d.id) ? reviewable : [d.id])}>Open</Btn></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pages > 1 && (
          <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-4 py-2 text-xs text-slate-500">
            <Btn small kind="ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Btn>
            <span>Page {page} of {pages} · {data.total} {returns ? 'notes' : 'invoices'}</span>
            <Btn small kind="ghost" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Btn>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0D3B66] px-4 py-3 text-[13px] text-white">
          <span>
            {pickedDocs.length ? <><b>{pickedDocs.length} selected</b> · {inrRs(pickedTotal)}</> : <>{counts.ready} ready · {inrRs(counts.ready_amount || 0)} · tick {returns ? 'notes' : 'invoices'} to export them</>}
          </span>
          <span className="flex flex-wrap gap-2">
            <Btn small kind="white" icon={Download} disabled={!counts.total} busy={busy === 'report'} onClick={getReport}
              title="Invoices, items and ledger entries in one Excel file. Yellow cells need a check. Nothing is marked as exported.">Excel only{pickedDocs.length ? ` (${pickedDocs.length})` : ''}</Btn>
            {pickedDocs.some((d) => d.status !== 'exported' && d.source === 'upload') && <Btn small kind="white" icon={RefreshCw} busy={busy === 'reread'} onClick={readAgain} title="Read the uploaded file again. What you typed in is kept.">Read again</Btn>}
            {pickedDocs.some((d) => d.status === 'needs_review') && <Btn small kind="white" busy={busy === 'check'} onClick={markChecked}>Mark as checked</Btn>}
            <Btn small kind="white" disabled={!pickedDocs.length} busy={busy === 'delete'} onClick={remove}>Delete</Btn>
            <Btn small kind="green" disabled={!pickedDocs.length} onClick={() => onExport({ source: 'documents', kind, returns, ids: pickedDocs.map((d) => d.id) })}>✓ Export selected…</Btn>
          </span>
        </div>
      </Card>
    </div>
  );
}
