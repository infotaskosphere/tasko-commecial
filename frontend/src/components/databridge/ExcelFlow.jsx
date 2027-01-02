// Databridge: Excel bulk upload. Upload, match the columns (remembered per client), check, then the normal review.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Check, FileSpreadsheet } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText, inr } from './api';
import { useDb } from './DbContext';
import LedgerSelect from './LedgerSelect';
import { Btn, Card, Chip, Field, Note, SquareSwitch, Th, cx, inputCls } from './ui';

const REQUIRED = ['invoice_no', 'invoice_date', 'party_name'];
const HOW = { saved: ['green', '✓ From last time'], auto: ['green', '✓ Auto'], check: ['amber', '✎ Check'], '': ['grey', 'Not used'] };

function Step({ n, title, sub, state }) {
  return (
    <div className={cx('min-w-0 border-b-[3px] px-4 py-3', state === 'on' ? 'border-[#1F6FB2] bg-blue-50' : 'border-transparent bg-white')}>
      <p className={cx('text-[13px] font-bold', state === 'done' ? 'text-green-700' : 'text-slate-900')}>{state === 'done' ? '✓ ' : ''}{n} {title}</p>
      <p className="truncate text-xs text-slate-500">{sub}</p>
    </div>
  );
}

export default function ExcelFlow({ kind, returns = false, initialFile, onClose, onDone }) {
  const { clientId, fy, ctx, client, settings, setSettings } = useDb();
  const noun = returns ? (kind === 'sales' ? 'sales return' : 'purchase return') : kind === 'sales' ? 'sales' : 'purchase';
  const [pre, setPre] = useState(null);                 // preview from the server
  const [fieldCol, setFieldCol] = useState({});         // field -> column
  const [how, setHow] = useState({});                   // field -> saved | auto | check
  const [rateLed, setRateLed] = useState({});
  const [check, setCheck] = useState(null);
  const [checking, setChecking] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saveIt, setSaveIt] = useState(true);
  const [name, setName] = useState('');
  const [importing, setImporting] = useState(false);
  const fileRef = useRef(null);
  const timer = useRef(null);
  const seq = useRef(0);

  const fields = (ctx?.fields || []).filter((f) => returns || !f.field.startsWith('original_'));
  const step = pre ? 2 : 1;

  const upload = useCallback(async (f) => {
    if (!f) return;
    setLoading(true);
    try {
      const r = await dbApi.excelPreview(f, clientId, kind, returns);
      const fc = {}; const hw = {};
      (r.mapping || []).forEach((m) => { if (m.field) { fc[m.field] = m.column; hw[m.field] = m.how; } });
      setPre(r); setFieldCol(fc); setHow(hw); setCheck(null);
      setName(`${client?.company_name || 'Client'} ${noun} sheet`);
      setRateLed(settings?.rate_ledgers?.[kind] || {});
    } catch (e) { toast.error(errText(e, 'This file could not be read.')); } finally { setLoading(false); }
  }, [clientId, kind, returns, client, noun, settings]);

  useEffect(() => { if (initialFile) upload(initialFile); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  const problems = useMemo(() => {
    const out = [];
    REQUIRED.forEach((f) => { if (!fieldCol[f]) out.push(`Choose a column for ${(fields.find((x) => x.field === f)?.label || f).toLowerCase()}.`); });
    if (!fieldCol.taxable && !fieldCol.total && !fieldCol.qty) out.push('Choose a taxable value or an invoice total column.');
    return out;
  }, [fieldCol, fields]);

  const body = useCallback((dry) => ({
    upload_id: pre.upload_id, client_id: clientId, kind, fy, mapping: fieldCol, rate_ledgers: rateLed,
    save_mapping: saveIt, mapping_name: name, dry_run: dry, is_return: returns,
  }), [returns, pre, clientId, kind, fy, fieldCol, rateLed, saveIt, name]);

  // Re-check the sheet a moment after the mapping changes.
  useEffect(() => {
    if (!pre || problems.length) { setCheck(null); return undefined; }
    clearTimeout(timer.current);
    const mine = ++seq.current;
    setChecking(true);
    timer.current = setTimeout(async () => {
      try { const r = await dbApi.excelImport(body(true)); if (mine === seq.current) setCheck(r); } catch (e) { if (mine === seq.current) { setCheck(null); toast.error(errText(e)); } } finally { if (mine === seq.current) setChecking(false); }
    }, 450);
    return () => clearTimeout(timer.current);
  }, [pre, problems.length, fieldCol, rateLed]); // eslint-disable-line react-hooks/exhaustive-deps

  async function go() {
    setImporting(true);
    try {
      const r = await dbApi.excelImport(body(false));
      if (settings) {
        try {
          const next = await dbApi.saveSettings(clientId, {
            options: settings.options, tally_version: settings.tally_version, tally_company: settings.tally_company, finix_company_id: settings.finix_company_id,
            bank_ledgers: settings.bank_ledgers, rate_ledgers: { ...(settings.rate_ledgers || {}), [kind]: rateLed },
          });
          setSettings(next);
        } catch { /* the import itself worked */ }
      }
      toast.success(`${r.summary.invoices} ${noun}${returns ? '' : ' invoice'}${r.summary.invoices === 1 ? '' : 's'} added${r.summary.skipped ? `, ${r.summary.skipped} skipped` : ''}.`);
      onDone(r);
    } catch (e) { toast.error(errText(e, 'The import failed.')); } finally { setImporting(false); }
  }

  const example = (f) => {
    const col = fieldCol[f]; if (!col || !pre) return '';
    const i = pre.headers.indexOf(col);
    const row = pre.sample.find((r) => r[i] !== null && r[i] !== '' && r[i] !== undefined);
    return row ? String(row[i]).slice(0, 28) : '';
  };
  const matched = Object.keys(fieldCol).length;
  const autoCount = Object.keys(how).filter((f) => how[f] === 'auto' || how[f] === 'saved').length;
  const rates = check?.summary?.rates || [];

  return (
    <div className="space-y-4" data-testid="db-excel-flow">
      <div className="grid overflow-hidden border border-slate-200 md:grid-cols-3">
        <Step n="1" title="Upload" state={step > 1 ? 'done' : 'on'} sub={pre ? `${pre.file_name} · ${pre.rows} rows` : `A ${noun} register or invoice list`} />
        <Step n="2" title="Match columns" state={step === 2 ? 'on' : 'off'} sub={pre ? (pre.used_saved ? 'Saved mapping found' : 'Check each column') : 'Columns are matched for you'} />
        <Step n="3" title="Review and export" state="off" sub="Same review screen as invoices" />
      </div>

      {!pre && (
        <Card title={`Upload your ${noun} Excel file`}>
          <div className="flex flex-wrap items-center gap-4 border-2 border-dashed border-blue-300 bg-[#F5F9FE] px-5 py-6">
            <div className="flex h-12 w-12 items-center justify-center bg-[#0D3B66] text-white"><FileSpreadsheet className="h-5 w-5" /></div>
            <div className="min-w-[220px] flex-1">
              <p className="text-[15px] font-bold text-slate-900">{loading ? 'Reading the sheet…' : 'Choose an Excel or CSV file'}</p>
              <p className="text-[13px] text-slate-500">One row per invoice, or one row per item. Rows of the same invoice number and party are joined into one invoice.</p>
            </div>
            <Btn kind="navy" busy={loading} onClick={() => fileRef.current?.click()}>Choose file</Btn>
            <input ref={fileRef} type="file" hidden data-testid="db-excel-input" accept=".xlsx,.xls,.xlsm,.csv" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) upload(f); }} />
          </div>
          <div className="mt-4"><Btn icon={ArrowLeft} onClick={onClose}>Back</Btn></div>
        </Card>
      )}

      {pre && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Card title="Match your Excel columns" padded={false} right={<Chip tone={autoCount >= matched ? 'green' : 'amber'}>✓ {autoCount} of {matched} matched automatically</Chip>}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-sm" data-testid="db-map-table">
                <thead className="border-b border-slate-200 bg-slate-50"><tr><Th>Databridge field</Th><Th>Your Excel column</Th><Th>Example</Th><Th>How</Th></tr></thead>
                <tbody>
                  {fields.map(({ field, label }) => {
                    const h = how[field] || (fieldCol[field] ? 'check' : '');
                    const required = REQUIRED.includes(field);
                    const [tone, text] = !fieldCol[field] ? (required ? ['red', 'Needed'] : HOW['']) : HOW[h] || HOW.check;
                    return (
                      <tr key={field} className="border-b border-slate-100">
                        <td className="px-3 py-2 font-semibold text-slate-800">{label}{required && <span className="text-red-600"> *</span>}</td>
                        <td className="px-3 py-1.5">
                          <select className={inputCls} aria-label={`Column for ${label}`} value={fieldCol[field] || ''}
                            onChange={(e) => { const v = e.target.value; setFieldCol((m) => { const n = { ...m }; if (v) n[field] = v; else delete n[field]; return n; }); setHow((m) => ({ ...m, [field]: v ? 'check' : '' })); }}>
                            <option value="">— none —</option>
                            {pre.headers.map((hd) => <option key={hd} value={hd}>{hd}</option>)}
                          </select>
                        </td>
                        <td className="px-3 py-2 font-mono text-[12px] text-slate-600">{example(field)}</td>
                        <td className="px-3 py-2"><Chip tone={tone}>{text}</Chip></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {pre.truncated && <p className="border-t border-slate-200 px-4 py-2 text-xs text-amber-700">⚠ Only the first 20,000 rows are read. Split the file for the rest.</p>}
          </Card>

          <div className="min-w-0 space-y-4">
            <Card title="Ledgers by GST rate" right={<span>{rates.length ? 'Pick a ledger for each rate, or leave blank' : 'Shown once the sheet is checked'}</span>} padded={false}>
              {rates.length === 0 && <p className="px-4 py-3 text-xs text-slate-500">Without this, the whole taxable value of each invoice goes to the {kind === 'sales' ? 'sales' : 'purchase'} ledger. Use it to post 5%, 12% or 18% sales or purchases to separate ledgers.</p>}
              {rates.map((r) => (
                <div key={r} className="grid grid-cols-[110px_minmax(0,1fr)] items-center gap-3 border-b border-slate-100 px-4 py-2">
                  <span className="text-[13px] font-semibold">{kind === 'sales' ? 'Sales' : 'Purchase'} @ {Number(r)}%</span>
                  <LedgerSelect ariaLabel={`Ledger for ${r}%`} value={rateLed[r] || ''} placeholder="Default ledger" onChange={(v) => setRateLed((m) => ({ ...m, [r]: v }))} group={kind === 'sales' ? 'Sales Accounts' : 'Purchase Accounts'} />
                </div>
              ))}
            </Card>

            <Card title="Save this mapping">
              <div className="space-y-3">
                <SquareSwitch on={saveIt} onChange={setSaveIt} label={`Remember it for ${client?.company_name || 'this client'}`} />
                {saveIt && (
                  <Field label="Name">
                    <input className={inputCls} aria-label="Mapping name" value={name} onChange={(e) => setName(e.target.value)} />
                  </Field>
                )}
                <p className="text-xs text-slate-500">Next time a file with the same columns is recognised and this step is skipped.</p>
              </div>
            </Card>

            <Card title="Check on the rows" right={checking ? <span>Checking…</span> : check ? <Chip tone={check.problem_count ? 'amber' : 'green'}>{check.problem_count ? `⚠ ${check.problem_count} to look at` : `✓ ${check.summary.invoices} of ${check.summary.invoices} invoices add up`}</Chip> : null} padded={false}>
              <div className="space-y-2 px-4 py-3 text-[13px]">
                {problems.length > 0 && <Note tone="amber">{problems.join(' ')}</Note>}
                {!problems.length && !check && !checking && <p className="text-slate-500">Choose the columns above and the sheet is checked for you.</p>}
                {check && (
                  <>
                    <p><b>{check.summary.invoices}</b> invoices from <b>{check.summary.rows_read}</b> rows · total <b>{inr(check.summary.total)}</b></p>
                    <p className="text-slate-600"><Check className="mr-1 inline h-3.5 w-3.5 text-green-600" />{check.summary.ready} ready · {check.summary.needs_review} need a look on the review screen{check.summary.skipped ? ` · ${check.summary.skipped} skipped (already in Databridge or no number)` : ''}</p>
                    {check.problems.length > 0 && (
                      <ul className="max-h-36 list-disc overflow-auto pl-5 text-xs text-amber-800">
                        {check.problems.slice(0, 12).map((p, i) => <li key={i}>Row {p.row}: {p.message}</li>)}
                        {check.problem_count > 12 && <li>…and {check.problem_count - 12} more</li>}
                      </ul>
                    )}
                  </>
                )}
              </div>
            </Card>
          </div>
        </div>
      )}

      {pre && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Btn icon={ArrowLeft} onClick={() => { setPre(null); setCheck(null); }}>Back</Btn>
          <div className="flex gap-2">
            <Btn onClick={onClose}>Cancel</Btn>
            <Btn kind="green" busy={importing} disabled={problems.length > 0 || !check || !check.summary.invoices || checking} onClick={go}>✓ Continue to review</Btn>
          </div>
        </div>
      )}
    </div>
  );
}
