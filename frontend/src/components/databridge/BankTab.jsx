// Databridge: bank statements. Read once, decide once per party, then export. Built for statements with hundreds of lines.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Download, FileUp, Link2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, downloadBankExcel, errText, fmtDate, inr, inrRs } from './api';
import { BillsDialog, LineMarks, SplitDialog } from './BankLineDialogs';
import { useDb } from './DbContext';
import LedgerSelect from './LedgerSelect';
import { Btn, Card, Chip, Empty, Field, Note, Seg, SquareSwitch, Stat, Th, Tick, cx, inputBase, inputCls, monoCls } from './ui';
import useDebouncedValue from '@/hooks/useDebouncedValue';

const MODE = /\b(NEFT|RTGS|IMPS|UPI|ECS|NACH|CHQ|CHEQUE|ATM|POS|CASH|INT|CHG|FT)\b/i;
const modeOf = (t) => { const m = MODE.exec(t || ''); return m ? m[1].toUpperCase().replace('CHEQUE', 'CHQ') : ''; };

function HowChip({ how, status }) {
  if (how === 'rule') return <Chip tone="green">✓ Rule</Chip>;
  if (how === 'bill') return <Chip tone="green">✓ By its bill</Chip>;
  if (how === 'you') return <Chip tone="green">✓ You chose</Chip>;
  if (how === 'guess' || status === 'guessed') return <Chip tone="amber">✎ Guess</Chip>;
  if (how === 'mixed') return <Chip tone="amber">Mixed</Chip>;
  return <Chip tone="red">! Needs you</Chip>;
}
const voucherOf = (debit, credit, vtype) => (vtype === 'Contra' ? 'Contra' : debit > 0 && credit > 0 ? 'Mixed' : debit > 0 ? 'Payment' : credit > 0 ? 'Receipt' : '—');
// Money between your own accounts settles no bill and cannot be split.
function LineActions({ line, onSplit, onBills }) {
  if (line.exported) return <LineMarks line={line} />;
  const own = line.vtype === 'Contra';
  return (
    <span className="inline-flex gap-1">
      <Btn small className="!h-7 !px-2" disabled={own} title={own ? 'Money between your own accounts' : 'Share this line over two or more ledgers'} onClick={() => onSplit(line)}>Split</Btn>
      <Btn small className="!h-7 !px-2" disabled={own} title={own ? 'Money between your own accounts' : 'Choose which bills this line settles'} onClick={() => onBills(line)}>Bills</Btn>
    </span>
  );
}
const VTONE = { Payment: 'bg-[#0D3B66]', Receipt: 'bg-[#0D3B66]', Contra: 'bg-[#0D3B66]', Mixed: 'bg-slate-500', '—': 'bg-slate-400' };

export default function BankTab({ refreshKey, onExport, onChanged }) {
  const { clientId, client, fy, settings, ctx } = useDb();
  const [stmts, setStmts] = useState([]);
  const [sid, setSid] = useState('');
  const [detail, setDetail] = useState(null);       // { statement, counts }
  const [bankLedger, setBankLedger] = useState('');
  const [file, setFile] = useState(null);
  const [password, setPassword] = useState('');
  const [needPw, setNeedPw] = useState(false);
  const [useAi, setUseAi] = useState(false);
  const [reading, setReading] = useState(false);
  const [view, setView] = useState('party');         // party | lines
  const [status, setStatus] = useState('needs');     // '' | needs | guessed | matched
  const [q, setQ] = useState('');
  const settledQ = useDebouncedValue(q);
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState({ items: [], total: 0 });
  const [needParties, setNeedParties] = useState(0);
  const [picked, setPicked] = useState(() => new Set());
  const [remember, setRemember] = useState({});      // key -> false when unticked (default ticked)
  const [open, setOpen] = useState('');              // expanded party key
  const [openLines, setOpenLines] = useState([]);
  const [bulkLedger, setBulkLedger] = useState(null);
  const [busy, setBusy] = useState(false);
  const [splitting, setSplitting] = useState(null);  // the line in the split pop-up
  const [billing, setBilling] = useState(null);      // the line in the bills pop-up
  const [matching, setMatching] = useState(false);
  const fileRef = useRef(null);
  const PAGE = 50;

  const loadStatements = useCallback(async () => {
    if (!clientId) { setStmts([]); return; }
    try {
      const r = await dbApi.statements(clientId);
      const list = (r.statements || []).filter((s) => !fy || s.fy === fy);
      setStmts(list);
      setSid((cur) => (list.some((s) => s.id === cur) ? cur : (list[0]?.id || '')));
    } catch (e) { toast.error(errText(e, 'Could not load the statements.')); }
  }, [clientId, fy]);

  useEffect(() => { loadStatements(); }, [loadStatements, refreshKey]);
  useEffect(() => { if (!bankLedger && settings?.bank_ledgers?.length) setBankLedger(settings.bank_ledgers[0]); }, [settings, bankLedger]);

  const loadDetail = useCallback(async () => {
    if (!sid) { setDetail(null); return; }
    try { setDetail(await dbApi.statement(sid)); } catch { setDetail(null); }
  }, [sid]);

  const loadRows = useCallback(async () => {
    if (!sid) { setRows({ items: [], total: 0 }); return; }
    try {
      if (view === 'party') {
        const r = await dbApi.bankParties({ statement_id: sid, status, q: settledQ, page, page_size: PAGE });
        setRows({ items: r.parties, total: r.total, lines: r.lines });
      } else {
        const r = await dbApi.bankLines({ statement_id: sid, status, q: settledQ, page, page_size: PAGE });
        setRows({ items: r.lines, total: r.total, lines: r.total });
      }
    } catch (e) { toast.error(errText(e, 'Could not load the lines.')); }
  }, [sid, view, status, settledQ, page]);

  const loadNeeds = useCallback(async () => {
    if (!sid) { setNeedParties(0); return; }
    try { setNeedParties((await dbApi.bankParties({ statement_id: sid, status: 'needs', page: 1, page_size: 1 })).total); } catch { /* the figure is optional */ }
  }, [sid]);

  useEffect(() => { loadDetail(); loadNeeds(); }, [loadDetail, loadNeeds]);
  useEffect(() => { loadRows(); }, [loadRows]);
  useEffect(() => { setPage(1); setPicked(new Set()); setOpen(''); }, [sid, view, status, q]);
  useEffect(() => { setSid(''); setDetail(null); setRows({ items: [], total: 0 }); }, [clientId]);

  const refresh = useCallback(async () => { await Promise.all([loadDetail(), loadRows(), loadNeeds(), loadStatements()]); onChanged(); }, [loadDetail, loadRows, loadNeeds, loadStatements, onChanged]);

  async function read() {
    if (!file) { toast.error('Choose the statement file first.'); return; }
    if (!bankLedger.trim()) { toast.error('Choose the bank ledger this statement belongs to.'); return; }
    setReading(true);
    try {
      const r = await dbApi.readStatement(file, { client_id: clientId, fy, bank_ledger: bankLedger.trim(), password, use_ai: useAi });
      toast.success(`${r.statement.count} lines read.`);
      (r.statement.warnings || []).slice(0, 3).forEach((w) => toast.warning(w));
      setFile(null); setPassword(''); setNeedPw(false);
      if (fileRef.current) fileRef.current.value = '';
      await loadStatements();
      setSid(r.statement.id); setStatus('needs'); setView('party');
      onChanged();
    } catch (e) {
      const d = e?.response?.data?.detail;
      if (d && typeof d === 'object' && d.code === 'pdf_password_required') { setNeedPw(true); toast.error(d.message || 'This PDF needs its password.'); }
      else toast.error(errText(e, 'This statement could not be read.'));
    } finally { setReading(false); }
  }

  async function assign(body, okText) {
    setBusy(true);
    try {
      const r = await dbApi.bankAssign({ statement_id: sid, ...body });
      toast.success(okText ? okText(r) : `${r.updated} line${r.updated === 1 ? '' : 's'} updated${r.remembered ? `, ${r.remembered} remembered` : ''}.`);
      await refresh();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  }

  const reloadOpen = async () => { if (open) { try { setOpenLines((await dbApi.bankLines({ statement_id: sid, party_key: open, page: 1, page_size: 60 })).lines); } catch { /* the row still works */ } } };
  const lineSaved = async () => { setSplitting(null); setBilling(null); await Promise.all([refresh(), reloadOpen()]); };

  async function matchBills() {
    setMatching(true);
    try {
      const r = await dbApi.matchBills(sid);
      if (r.matched) toast.success(`${r.matched} line${r.matched === 1 ? '' : 's'} set against ${r.matched === 1 ? 'its bill' : 'their bills'}.`);
      else toast.info('No further line has one clear bill. Use Bills on a line to choose yourself.');
      await Promise.all([refresh(), reloadOpen()]);
    } catch (e) { toast.error(errText(e)); } finally { setMatching(false); }
  }

  const [excelBusy, setExcelBusy] = useState(false);
  async function excelOnly() {
    setExcelBusy(true);
    try { await downloadBankExcel(sid, `${(client?.company_name || 'Client').replace(/[^\p{L}\p{N} ._-]+/gu, ' ').trim()} ${fy} bank entries.xlsx`); toast.success('Excel downloaded. Yellow cells need a check.'); } catch (e) { toast.error(errText(e, 'The Excel file could not be made.')); } finally { setExcelBusy(false); }
  }

  async function removeStatement() {
    const s = detail?.statement;
    if (!s || !window.confirm(`Delete ${s.file_name} and its ${s.count} lines from Databridge? This cannot be undone.`)) return;
    try { await dbApi.deleteStatement(s.id); toast.success('Statement deleted.'); setSid(''); await loadStatements(); onChanged(); } catch (e) { toast.error(errText(e)); }
  }

  async function toggleOpen(key) {
    if (open === key) { setOpen(''); return; }
    setOpen(key); setOpenLines([]);
    try { setOpenLines((await dbApi.bankLines({ statement_id: sid, party_key: key, page: 1, page_size: 60 })).lines); } catch { /* the row still works */ }
  }

  const s = detail?.statement;
  const c = detail?.counts || { total: 0, needs: 0, guessed: 0, matched: 0, exported: 0, debit: 0, credit: 0 };
  const balanceOk = s && s.opening !== null && s.opening !== undefined && s.closing !== null && s.closing !== undefined
    && Math.abs(Number(s.opening) + Number(s.total_credit) - Number(s.total_debit) - Number(s.closing)) < 0.02 && !(s.check?.breaks > 0);
  const pages = Math.max(1, Math.ceil((rows.total || 0) / PAGE));
  const pickedKeys = [...picked];
  const pickedLines = useMemo(() => (view === 'party'
    ? rows.items.filter((g) => picked.has(g.key)).reduce((n, g) => n + g.count, 0)
    : picked.size), [rows.items, picked, view]);
  const toggle = (k, on) => setPicked((p) => { const n = new Set(p); if (on) n.add(k); else n.delete(k); return n; });
  const keyOf = (r) => (view === 'party' ? r.key : r.id);
  const allOnPage = rows.items.length > 0 && rows.items.every((r) => picked.has(keyOf(r)));
  const remembers = (k) => remember[k] !== false;
  const readyLines = c.matched + c.guessed;

  return (
    <div className="space-y-4">
      <Card title="Upload a bank statement" right={<span>PDF, Excel, CSV or XLS from any bank</span>}>
        <div className="grid items-end gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,0.8fr)_auto]">
          <Field label="Bank ledger (where entries are posted)">
            <LedgerSelect ariaLabel="Bank ledger" value={bankLedger} onChange={(v) => setBankLedger(v)} placeholder="e.g. HDFC Bank Current A/c 4521" group="Bank Accounts" />
          </Field>
          <Field label="Statement file">
            <button type="button" data-no-save="1" onClick={() => fileRef.current?.click()} className={cx(inputCls, 'flex h-10 items-center gap-2 text-left')} aria-label="Choose statement file">
              <FileUp className="h-4 w-4 shrink-0 text-slate-400" /><span className="truncate">{file ? file.name : 'Choose a file…'}</span>
            </button>
            <input ref={fileRef} type="file" hidden data-testid="db-statement-input" accept=".pdf,.csv,.xls,.xlsx,.xlsm,.txt,.tsv,.htm,.html" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </Field>
          <Field label={needPw ? 'PDF password (needed)' : 'PDF password (if any)'}>
            <input type="password" autoComplete="off" className={cx(inputCls, needPw && 'border-amber-400 bg-amber-50')} aria-label="PDF password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <Btn kind="navy" className="!h-10" busy={reading} onClick={read} disabled={!file}>Read statement</Btn>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-4">
          <SquareSwitch on={useAi} onChange={setUseAi} label="Also use free AI for scanned PDFs" hint={useAi ? '(on)' : '(off = read on your server)'} disabled={!ctx?.reader?.ai} />
        </div>
        {reading && <p className="mt-3 text-xs font-semibold text-slate-600">Reading the statement. A long PDF can take a minute…</p>}
      </Card>

      {stmts.length === 0 ? (
        <Card><Empty title="No bank statements yet" hint="Choose the bank ledger, pick the statement file and press Read statement. Lines are matched to ledgers using what you chose before." /></Card>
      ) : (
        <>
          <Card padded={false}>
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <label className="flex flex-wrap items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
                  <span>Statement</span>
                  <select className={cx(inputBase, 'h-8 w-auto max-w-[460px] text-[13px]')} aria-label="Statement" value={sid} onChange={(e) => setSid(e.target.value)}>
                    {stmts.map((x) => <option key={x.id} value={x.id}>{x.bank_ledger} · {x.period_from ? `${fmtDate(x.period_from)} to ${fmtDate(x.period_to)}` : x.file_name} · {x.count} lines</option>)}
                  </select>
                </label>
                {s && <p className="mt-1 text-xs text-slate-500">{s.file_name} · {c.total} lines · {c.matched} matched by your rules or choices · {c.guessed} guessed · {c.needs} need a ledger</p>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {s && (balanceOk
                  ? <Chip tone="green">✓ Balance check: opening {inrRs(s.opening)} + credits {inrRs(s.total_credit)} − debits {inrRs(s.total_debit)} = closing {inrRs(s.closing)}</Chip>
                  : <Chip tone="amber" title={(s.warnings || []).join(' ')}>⚠ Balance check could not confirm this statement{s.check?.breaks ? ` (${s.check.breaks} break${s.check.breaks === 1 ? '' : 's'})` : ''}</Chip>)}
                <Btn small icon={Link2} busy={matching} onClick={matchBills} data-testid="db-match-bills" title="Set receipts against open sales invoices and payments against open purchase bills, where there is only one answer">Match to bills</Btn>
                <Btn small kind="danger" icon={Trash2} onClick={removeStatement}>Delete statement</Btn>
              </div>
            </div>
            {s && (s.warnings || []).length > 0 && (
              <div className="space-y-1 border-t border-slate-200 px-4 py-2">{s.warnings.map((w, i) => <p key={i} className="text-xs text-amber-700">⚠ {w}</p>)}</div>
            )}
          </Card>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat value={c.total} label="Lines read" tone="blue" onClick={() => setStatus('')} active={status === ''} />
            <Stat value={c.matched} label="Matched by your rules" tone="green" onClick={() => setStatus('matched')} active={status === 'matched'} />
            <Stat value={c.guessed} label="Guessed: please check" tone="amber" onClick={() => setStatus('guessed')} active={status === 'guessed'} />
            <Stat value={`${needParties} part${needParties === 1 ? 'y' : 'ies'}`} label={`${c.needs} line${c.needs === 1 ? '' : 's'} need a ledger`} tone="red" onClick={() => setStatus('needs')} active={status === 'needs'} />
            <Stat value={c.exported} label="Already exported" tone="navy" />
          </div>

          <Card padded={false}
            title="Decide once per party"
            right={(
              <>
                <Seg label="View" value={view} onChange={setView} options={[{ value: 'party', label: 'Group by party' }, { value: 'lines', label: `All ${c.total} lines` }]} />
                <Seg label="Show" value={status} onChange={setStatus} options={[{ value: '', label: 'All' }, { value: 'needs', label: 'Needs you', count: c.needs }, { value: 'guessed', label: 'Guessed', count: c.guessed }, { value: 'matched', label: 'Matched', count: c.matched }]} />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search narration, party or amount" aria-label="Search lines" className={cx(inputBase, 'h-8 w-72 text-xs')} />
              </>
            )}
          >
            {rows.items.length === 0 ? (
              <Empty title={status === 'needs' ? 'Every line has a ledger.' : 'No lines match this view.'} hint={status === 'needs' ? 'Press Export to make the vouchers, or look at Guessed to double-check.' : 'Change the filter or the search.'} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[1100px] text-sm" data-testid="db-bank-table">
                  <colgroup>
                    {view === 'party' ? (
                      <>
                        <col style={{ width: 40 }} /><col /><col style={{ width: 62 }} /><col style={{ width: 72 }} /><col style={{ width: 100 }} /><col style={{ width: 114 }} />
                        <col style={{ width: 98 }} /><col style={{ width: 200 }} /><col style={{ width: 118 }} /><col style={{ width: 100 }} />
                      </>
                    ) : (
                      <>
                        <col style={{ width: 40 }} /><col style={{ width: 96 }} /><col /><col style={{ width: 114 }} /><col style={{ width: 100 }} />
                        <col style={{ width: 98 }} /><col style={{ width: 200 }} /><col style={{ width: 122 }} /><col style={{ width: 100 }} />
                      </>
                    )}
                  </colgroup>
                  <thead className="border-b border-slate-200 bg-slate-50">
                    {view === 'party' ? (
                      <tr><th className="w-10 px-3 py-2"><Tick checked={allOnPage} onChange={(on) => setPicked(on ? new Set(rows.items.map(keyOf)) : new Set())} label="Select all on this page" /></th>
                        <Th>Party (read from narration)</Th><Th>Mode</Th><Th right>Lines</Th><Th right>Deposits</Th><Th right>Withdrawals</Th><Th>Voucher</Th><Th>Ledger</Th><Th>How chosen</Th><Th>Remember</Th></tr>
                    ) : (
                      <tr><th className="w-10 px-3 py-2"><Tick checked={allOnPage} onChange={(on) => setPicked(on ? new Set(rows.items.map(keyOf)) : new Set())} label="Select all on this page" /></th>
                        <Th>Date</Th><Th>Narration</Th><Th right>Withdrawal</Th><Th right>Deposit</Th><Th>Voucher</Th><Th>Ledger</Th><Th>How chosen</Th><Th>Remember</Th></tr>
                    )}
                  </thead>
                  <tbody>
                    {view === 'party' && rows.items.map((g) => (
                      <React.Fragment key={g.key}>
                        <tr className="border-b border-slate-100 align-middle hover:bg-slate-50/70">
                          <td className="px-3 py-2"><Tick checked={picked.has(g.key)} onChange={(on) => toggle(g.key, on)} label={`Select ${g.party}`} /></td>
                          <td className="min-w-[220px] px-3 py-2">
                            <button type="button" data-no-save="1" onClick={() => toggleOpen(g.key)} className="flex w-full items-start gap-1 text-left" aria-expanded={open === g.key}>
                              {open === g.key ? <ChevronDown className="mt-0.5 h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0" />}
                              <span className="min-w-0"><span className="block truncate font-bold uppercase text-slate-900">{g.party}</span><span className={cx('block truncate text-[11.5px] text-slate-500', monoCls)}>{g.sample}</span></span>
                            </button>
                          </td>
                          <td className="px-3 py-2">{modeOf(g.sample) && <Chip tone="blue">{modeOf(g.sample)}</Chip>}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{g.count} {g.count === 1 ? 'line' : 'lines'}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{g.credit ? inr(g.credit) : ''}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{g.debit ? inr(g.debit) : ''}</td>
                          <td className="px-3 py-2"><span className={cx('inline-block px-2 py-0.5 text-[11.5px] font-bold text-white', VTONE[voucherOf(g.debit, g.credit, g.vtype)])}>{voucherOf(g.debit, g.credit, g.vtype)}</span></td>
                          <td className="min-w-[210px] px-3 py-2">
                            <LedgerSelect ariaLabel={`Ledger for ${g.party}`} value={g.ledger} placeholder={g.mixed ? 'Mixed: choose one' : 'Choose ledger'} disabled={busy}
                              onChange={(name, opt) => assign({ ledger: name, group: opt?.group || '', party_keys: [g.key], remember: remembers(g.key) })} />
                            {(g.split > 0 || g.billed > 0) && <span className="mt-1 flex flex-wrap gap-1">{g.split > 0 && <Chip tone="navy">{g.split} split</Chip>}{g.billed > 0 && <Chip tone="green">{g.billed} with bills</Chip>}</span>}
                          </td>
                          <td className="px-3 py-2"><HowChip how={g.how} status={g.status} /></td>
                          <td className="px-3 py-2"><label className="flex items-center gap-1.5 text-xs text-slate-600"><Tick checked={remembers(g.key)} onChange={(on) => setRemember((m) => ({ ...m, [g.key]: on }))} label={`Remember for ${g.party}`} />remember</label></td>
                        </tr>
                        {open === g.key && (
                          <tr className="border-b border-slate-100 bg-slate-50">
                            <td />
                            <td colSpan={9} className="px-3 py-2 text-xs text-slate-600">
                              {openLines.length === 0 ? 'Loading lines…' : openLines.map((l) => (
                                <div key={l.id} className="flex flex-wrap items-center gap-x-4 py-1"><span className="w-24 shrink-0">{fmtDate(l.date)}</span><span className={cx('min-w-0 flex-1 truncate', monoCls)}>{l.narration}</span>{!l.exported && <LineMarks line={l} />}<span className="w-28 text-right tabular-nums">{inr(l.debit || l.credit)} {l.debit ? 'Dr' : 'Cr'}</span><LineActions line={l} onSplit={setSplitting} onBills={setBilling} /></div>
                              ))}
                              {g.count > openLines.length && openLines.length > 0 && <p className="pt-1 text-slate-400">…and {g.count - openLines.length} more. Use "All lines" to see every one.</p>}
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    ))}
                    {view === 'lines' && rows.items.map((l) => (
                      <tr key={l.id} className="border-b border-slate-100 align-middle hover:bg-slate-50/70">
                        <td className="px-3 py-2"><Tick checked={picked.has(l.id)} onChange={(on) => toggle(l.id, on)} label={`Select line ${l.narration}`} disabled={l.exported} /></td>
                        <td className="whitespace-nowrap px-3 py-2 text-[13px]">{fmtDate(l.date)}</td>
                        <td className={cx('min-w-[240px] px-3 py-2 text-[12.5px]', monoCls)}>{l.narration}{l.exported && <Chip tone="blue" className="ml-2">exported</Chip>}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{l.debit ? inr(l.debit) : ''}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{l.credit ? inr(l.credit) : ''}</td>
                        <td className="px-3 py-2"><span className={cx('inline-block px-2 py-0.5 text-[11.5px] font-bold text-white', VTONE[voucherOf(l.debit, l.credit, l.vtype)])}>{voucherOf(l.debit, l.credit, l.vtype)}</span></td>
                        <td className="min-w-[210px] px-3 py-2">
                          <LedgerSelect ariaLabel={`Ledger for line ${l.narration}`} value={l.ledger} disabled={l.exported || busy}
                            onChange={async (name, opt) => {
                              try { await dbApi.patchLine(l.id, { ledger: name, group: opt?.group || '', remember: remembers(l.id) }); await refresh(); } catch (e) { toast.error(errText(e)); }
                            }} />
                          {!l.exported && <LineMarks line={l} />}
                        </td>

                        <td className="px-3 py-2"><HowChip how={l.how} status={l.status} />{!l.exported && <span className="mt-1.5 block"><LineActions line={l} onSplit={setSplitting} onBills={setBilling} /></span>}</td>
                        <td className="px-3 py-2"><label className="flex items-center gap-1.5 text-xs text-slate-600"><Tick checked={remembers(l.id)} onChange={(on) => setRemember((m) => ({ ...m, [l.id]: on }))} label="Remember" />remember</label></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0D3B66] px-4 py-3 text-[13px] text-white">
              <span>
                {picked.size
                  ? <><b>{view === 'party' ? `${picked.size} part${picked.size === 1 ? 'y' : 'ies'} selected` : `${picked.size} line${picked.size === 1 ? '' : 's'} selected`}</b> · {pickedLines} line{pickedLines === 1 ? '' : 's'}</>
                  : <><b>{c.total} lines</b> · {readyLines} ready · {c.needs} need a ledger</>}
              </span>
              <span className="flex flex-wrap items-center gap-2">
                <span className="w-56 text-slate-900"><LedgerSelect ariaLabel="Apply ledger to selected" placeholder="Apply ledger to selected" value={bulkLedger?.name || ''} onChange={(name, opt) => setBulkLedger({ name, group: opt?.group || '' })} /></span>
                <Btn small kind="white" disabled={!picked.size || !bulkLedger?.name || busy}
                  onClick={() => assign(view === 'party' ? { ledger: bulkLedger.name, group: bulkLedger.group, party_keys: pickedKeys, remember: true } : { ledger: bulkLedger.name, group: bulkLedger.group, line_ids: pickedKeys, remember: true })}>Apply</Btn>
                {rows.total > 0 && (
                  <Btn small kind="white" disabled={!bulkLedger?.name || busy}
                    title="Give every line in the current view this ledger"
                    onClick={() => { if (window.confirm(`Give all ${view === 'party' ? rows.lines : rows.total} lines in this view the ledger ${bulkLedger.name}?`)) assign({ ledger: bulkLedger.name, group: bulkLedger.group, all_matching: true, status, q: settledQ, remember: true }); }}>Apply to all {view === 'party' ? rows.lines : rows.total} shown</Btn>
                )}
                {pages > 1 && <span className="text-xs text-white/80">Page {page} of {pages}</span>}
                {pages > 1 && <Btn small kind="white" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Btn>}
                {pages > 1 && <Btn small kind="white" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Btn>}
                <Btn small kind="white" icon={Download} busy={excelBusy} disabled={!c.total} onClick={excelOnly} data-testid="db-bank-excel" title="Every line with its ledger, and the entries, in one Excel file. Nothing is marked as exported.">Excel only</Btn>
                <Btn small kind="green" disabled={!c.total} onClick={() => onExport({ source: 'bank', statement_id: sid, count: c.total - c.exported, needs: c.needs })}>✓ Export…</Btn>
              </span>
            </div>
          </Card>
          {c.needs > 0 && <Note tone="amber">{c.needs} line{c.needs === 1 ? '' : 's'} still need a ledger. They are left out of the export until you choose one.</Note>}
        </>
      )}
      <SplitDialog line={splitting} onClose={() => setSplitting(null)} onSaved={lineSaved} />
      <BillsDialog line={billing} onClose={() => setBilling(null)} onSaved={lineSaved} />
    </div>
  );
}
