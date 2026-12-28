// ROC Sphere — Annual Filing assistant: upload financials (Excel) + board report / auditor's report (Word); see the figures, the
// Schedule III / board report / audit report flags, prior-year differences with reasons, and download an AOC-4 / MGT-7 data sheet.
import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download, Loader2, Pencil, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api, { upload } from '@/lib/api';
import BoardReportEditor, { editedReport, reportFile, reportUrl } from './BoardReportEditor';

const NAVY = '#0D3B66';
const err = (e, f) => e?.response?.data?.detail || f;
const fmt = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN'));
const SEV = { error: '#dc2626', warning: '#d97706' };

export default function ROCAnnualTab({ company, isDark, text, muted }) {
  const [files, setFiles] = useState({ financials: null, board_report: null, auditor_report: null });
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState('');
  const [reasons, setReasons] = useState({});
  const [draft, setDraft] = useState('');          // the draft board report, while it is open in the Word editor
  const line = isDark ? 'border-slate-700' : 'border-slate-200';
  const card = isDark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const head = `px-4 h-11 flex items-center justify-between border-b font-bold ${line} ${isDark ? 'bg-slate-800 text-slate-200' : 'bg-slate-50'}`;

  const load = useCallback(async () => {
    if (!company?.id) return;
    try { const { data: d } = await api.get(`/roc-sphere/companies/${company.id}/annual`); setData(d.analysis); setReasons(d.analysis?.reasons || {}); } catch { setData(null); }
  }, [company?.id]);
  useEffect(() => { load(); }, [load]);

  const analyze = async () => {
    const fd = new FormData();
    Object.entries(files).forEach(([k, f]) => f && fd.append(k, f));
    setBusy('run');
    try { const { data: d } = await upload(`/roc-sphere/companies/${company.id}/annual/analyze`, fd, { timeout: 180000 }); setData(d); setReasons(d.reasons || {}); toast.success('Analysis ready'); }
    catch (e) { toast.error(err(e, 'Could not read the files.')); } finally { setBusy(''); }
  };
  const saveReasons = async () => {
    setBusy('reasons');
    try { await api.put(`/roc-sphere/companies/${company.id}/annual/reasons`, { reasons }); toast.success('Reasons saved'); } catch (e) { toast.error(err(e, 'Could not save.')); } finally { setBusy(''); }
  };
  const sheet = async () => {
    try {
      const res = await api.get(`/roc-sphere/companies/${company.id}/annual/datasheet`, { responseType: 'blob' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = `${(company.company_name || 'Company').replace(/[^A-Za-z0-9 ._-]+/g, '')} AOC-4 MGT-7 data sheet.xlsx`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { toast.error(err(e, 'Could not build the sheet.')); }
  };
  const download = async (path, name) => {
    try {
      const res = await api.get(`/roc-sphere/companies/${company.id}/annual/${path}`, { responseType: 'blob' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = name; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { toast.error(err(e, 'Could not build the file.')); }
  };
  const editReport = async () => {
    setBusy('edit');
    try { const { data: html } = await api.get(reportUrl(company.id), { params: { preview: true }, responseType: 'text' }); setDraft(html); }
    catch (e) { toast.error(err(e, 'Could not open the draft.')); } finally { setBusy(''); }
  };
  // a draft changed by hand is what gets downloaded
  const boardReport = async () => {
    const mine = editedReport(company.id);
    if (!mine) return download('board-report', 'Board Report draft.docx');
    try { await reportFile(company, mine, 'docx'); } catch { toast.error('Could not build the file.'); }
    return null;
  };
  const Pick = ({ k, label, accept }) => (
    <label className={`block border p-3 text-[12px] ${line}`}>
      <div className={`font-semibold mb-1 ${text}`}>{label}</div>
      <input type="file" accept={accept} data-testid={`annual-${k}`} onChange={(e) => setFiles({ ...files, [k]: e.target.files?.[0] || null })} className="text-[12px] w-full" />
    </label>
  );
  const missingBoard = (data?.board || []).filter((b) => !b.found).length;
  const missingAudit = (data?.audit || []).filter((b) => !b.found).length;
  if (draft) return <BoardReportEditor company={company} draft={draft} onClose={() => setDraft('')} line={line} text={text} />;
  return (
    <div className="space-y-3" data-testid="annual-tab">
      <div className={`border ${card}`}>
        <div className={head}>Annual filing documents · {company?.company_name}</div>
        <div className="p-4 grid gap-3 md:grid-cols-3">
          <Pick k="financials" label="Financial statements (Excel)" accept=".xlsx,.xlsm" />
          <Pick k="board_report" label="Board report (Word)" accept=".docx" />
          <Pick k="auditor_report" label="Auditor's report (Word)" accept=".docx" />
        </div>
        <div className="px-4 pb-4 flex flex-wrap items-center gap-3">
          <button type="button" onClick={analyze} disabled={busy === 'run' || !(files.financials || files.board_report || files.auditor_report)} data-testid="annual-run"
            className="whitespace-nowrap inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }}>
            {busy === 'run' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}Read and check
          </button>
          <button type="button" onClick={boardReport} data-testid="annual-board-draft"
            className={`whitespace-nowrap inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border ${line} ${text}`}><Download className="w-4 h-4" />Draft board report (Word)</button>
          <button type="button" onClick={editReport} disabled={busy === 'edit'} data-testid="annual-board-edit"
            className={`whitespace-nowrap inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border disabled:opacity-50 ${line} ${text}`}>
            {busy === 'edit' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Pencil className="w-4 h-4" />}Edit board report
          </button>
          <span className={`text-[11px] ${muted}`}>Upload any of the three. Files are read on the server and not shared.</span>
        </div>
      </div>

      {data && (
        <>
          <div className={`border ${card}`}>
            <div className={head}>Flags to review <span className="text-[12px] font-semibold">{data.checks.length ? `${data.checks.length} found` : 'none found'}</span></div>
            {data.checks.length ? (
              <div className="max-h-[320px] overflow-auto" data-testid="annual-flags">
                {data.checks.map((c, i) => (
                  <div key={i} className={`flex gap-2 px-4 py-2 text-[12px] border-t first:border-t-0 ${line}`}>
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" style={{ color: SEV[c.severity] }} />
                    <div><span className="font-bold">{c.area}</span> · <span className={text}>{c.message}</span></div>
                  </div>))}
              </div>
            ) : <div className={`px-4 py-4 text-[12px] flex items-center gap-2 ${muted}`}><CheckCircle2 className="w-4 h-4 text-emerald-600" />No flags from the rules. This is not an audit; review the documents yourself.</div>}
          </div>

          {Object.keys(data.figures || {}).length > 0 && (
            <div className={`border ${card}`}>
              <div className={head}>Figures read from the financial statements
                <button type="button" onClick={sheet} className="inline-flex items-center gap-1.5 h-8 px-3 text-[12px] font-semibold text-white" style={{ background: NAVY }} data-testid="annual-sheet"><Download className="w-4 h-4" />AOC-4 / MGT-7 data sheet</button>
              </div>
              <table className="w-full text-[12px]">
                <thead><tr className={isDark ? 'bg-slate-800 text-slate-300' : 'bg-slate-50 text-slate-500'}><th className="text-left px-4 py-2">Item</th><th className="text-right px-4 py-2">Current year</th><th className="text-right px-4 py-2">Previous year</th></tr></thead>
                <tbody>{Object.entries(data.figures).map(([k, v]) => (
                  <tr key={k} className={`border-t ${line}`}><td className="px-4 py-1.5 font-semibold">{v.label}</td><td className="px-4 py-1.5 text-right font-mono">{fmt(v.current)}</td><td className="px-4 py-1.5 text-right font-mono">{fmt(v.previous)}</td></tr>))}</tbody>
              </table>
            </div>
          )}

          {data.ratios?.some((r) => Object.keys(r).length > 2) && (
            <div className={`border ${card}`} data-testid="annual-ratios">
              <div className={head}>Key ratios (Schedule III)</div>
              <table className="w-full text-[12px]">
                <thead><tr className={isDark ? 'bg-slate-800 text-slate-300' : 'bg-slate-50 text-slate-500'}><th className="text-left px-4 py-2">Ratio</th>{data.ratios.map((r) => <th key={r.period} className="text-right px-4 py-2">{r.period}</th>)}</tr></thead>
                <tbody>{[['net_worth', 'Net worth'], ['debt_equity', 'Debt-equity (times)'], ['net_profit_margin_pct', 'Net profit margin %'], ['return_on_equity_pct', 'Return on equity %'], ['return_on_assets_pct', 'Return on assets %'], ['receivables_turnover', 'Receivables turnover (times)']]
                  .filter(([k]) => data.ratios.some((r) => r[k] != null)).map(([k, l]) => (
                    <tr key={k} className={`border-t ${line}`}><td className="px-4 py-1.5 font-semibold">{l}</td>{data.ratios.map((r) => <td key={r.period} className="px-4 py-1.5 text-right font-mono">{fmt(r[k])}</td>)}</tr>))}</tbody>
              </table>
            </div>
          )}

          {data.prior_year_diffs?.length > 0 && (
            <div className="border border-amber-300 bg-amber-50 text-amber-900" data-testid="annual-diffs">
              <div className="px-4 h-11 flex items-center font-bold border-b border-amber-200">Previous-year figures differ from the last filed AOC-4. State a reason for each.</div>
              <div className="p-4 space-y-3">
                {data.prior_year_diffs.map((d) => (
                  <div key={d.key} className="text-[12px]">
                    <div className="font-semibold">{d.label}: statements show {fmt(d.previous_in_statements)}, last filed {fmt(d.last_filed)} (difference {fmt(d.difference)})</div>
                    <input className="mt-1 h-9 px-3 w-full border border-amber-300 bg-white text-slate-800 text-[13px]" placeholder="Reason for the change" value={reasons[d.key] || ''} onChange={(e) => setReasons({ ...reasons, [d.key]: e.target.value })} data-testid={`reason-${d.key}`} />
                  </div>))}
                <button type="button" onClick={saveReasons} disabled={busy === 'reasons'} className="h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }} data-testid="annual-save-reasons">Save reasons</button>
              </div>
            </div>
          )}

          {(data.board?.length > 0 || data.audit?.length > 0) && (
            <div className="grid gap-3 md:grid-cols-2">
              {[['Board report contents', data.board, missingBoard], ["Auditor's report contents", data.audit, missingAudit]].map(([title, rows, miss]) => rows?.length > 0 && (
                <div key={title} className={`border ${card}`}>
                  <div className={head}>{title}<span className="text-[12px] font-semibold">{miss ? `${miss} not found` : 'all found'}</span></div>
                  {rows.map((r) => <div key={r.item} className={`flex items-center gap-2 px-4 py-1.5 text-[12px] border-t first:border-t-0 ${line}`}>{r.found ? <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" /> : <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />}{r.item}</div>)}
                </div>))}
            </div>
          )}
          <p className={`text-[11px] ${muted}`}>{data.note} Nothing is sent to MCA: use the data sheet to complete AOC-4 and MGT-7 on the portal and attach the signed documents.</p>
        </>
      )}
    </div>
  );
}
