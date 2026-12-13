// Trademark Sphere — Analytics: portfolio health score, tiles, charts, ranked risks and one-click PDF / Excel / PowerPoint reports.
import React, { useCallback, useEffect, useState } from 'react';
import { Download, ExternalLink, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

const A = '/trademark-sphere/analytics';
const NAVY = '#0D3B66';
const LEVEL = { Critical: '#b91c1c', High: '#ea580c', Medium: '#d97706', Low: '#16a34a' };
const err = (e, f) => e?.response?.data?.detail || f;

function Bars({ rows, labelKey, valueKey, color = NAVY, dark }) {
  const max = Math.max(1, ...rows.map((r) => r[valueKey]));
  return (
    <div className="space-y-1.5">
      {rows.map((r) => (
        <div key={r[labelKey]} className="flex items-center gap-2 text-[12px]">
          <div className={`w-20 truncate ${dark ? 'text-slate-300' : 'text-slate-600'}`} title={r[labelKey]}>{r[labelKey]}</div>
          <div className="flex-1 h-3.5 bg-slate-100"><div className="h-full" style={{ width: `${(r[valueKey] / max) * 100}%`, background: color }} /></div>
          <div className="w-8 text-right font-mono font-bold">{r[valueKey]}</div>
        </div>
      ))}
    </div>
  );
}

export default function AnalyticsTab({ reloadKey = 0 }) {
  const dark = useDark();
  const [data, setData] = useState(null);
  const [cls, setCls] = useState('');
  const [loading, setLoading] = useState(true);
  const [dl, setDl] = useState('');
  const card = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const head = `px-4 h-11 flex items-center justify-between border-b font-bold ${line} ${dark ? 'bg-slate-800' : 'bg-slate-50'}`;

  const load = useCallback(async () => {
    setLoading(true);
    try { const { data: d } = await api.get(A, { params: cls ? { nice_class: cls } : {} }); setData(d); }
    catch (e) { toast.error(err(e, 'Could not load analytics.')); } finally { setLoading(false); }
  }, [cls]);
  useEffect(() => { load(); }, [load, reloadKey]);

  const download = async (format) => {
    setDl(format);
    try {
      const res = await api.get(`${A}/report`, { params: { format, ...(cls ? { nice_class: cls } : {}) }, responseType: 'blob' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = `Trademark-report.${format}`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { toast.error(err(e, 'Could not build the report.')); } finally { setDl(''); }
  };

  if (!data) return <div className="py-16 text-center"><Loader2 className="w-6 h-6 animate-spin inline" /></div>;
  const t = data.tiles;
  const tiles = [['Marks', t.marks, NAVY], ['Active', t.active, '#15803d'], ['Objected', t.objected, '#b45309'], ['Opposed', t.opposed, '#b91c1c'], ['Renewals in 90 days', t.renewals_90, '#7c3aed'], ['Replies overdue', t.replies_overdue, '#b91c1c']];
  const hc = data.health >= 80 ? '#16a34a' : data.health >= 60 ? '#d97706' : '#dc2626';
  const f = data.health_factors;
  return (
    <div className="space-y-3" data-testid="analytics-tab">
      <div className="flex flex-wrap items-center gap-2">
        <select className={`h-9 px-3 text-[13px] border ${dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-300'}`} value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Class">
          <option value="">All classes</option>{Array.from({ length: 45 }, (_, i) => <option key={i + 1} value={i + 1}>Class {i + 1}</option>)}
        </select>
        {loading && <Loader2 className="w-4 h-4 animate-spin" />}
        <div className="ml-auto flex gap-2">
          {[['pdf', 'PDF'], ['xlsx', 'Excel'], ['pptx', 'PowerPoint']].map(([k, l]) => (
            <button key={k} type="button" disabled={!!dl} onClick={() => download(k)} data-testid={`report-${k}`}
              className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }}>
              {dl === k ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}{l} report
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-[220px_1fr]">
        <div className={`border p-4 text-center ${card}`} title={`Starts at 100. Minus 8 per overdue reply, 10 per overdue renewal, 3 per Critical/High risk, 2 per renewal due in 30 days.`}>
          <div className={`text-[10px] font-semibold tracking-widest uppercase ${muted}`}>Portfolio health</div>
          <div className="text-5xl font-extrabold font-mono my-2" style={{ color: hc }} data-testid="health">{data.health}</div>
          <div className="h-2 bg-slate-100"><div className="h-full" style={{ width: `${data.health}%`, background: hc }} /></div>
          <div className={`text-[11px] mt-2 leading-5 ${muted}`}>{f.overdue_replies} replies overdue · {f.overdue_renewals} renewals overdue<br />{f.serious_risks} serious risks · {f.renewals_due_30} renewals in 30 days</div>
        </div>
        <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
          {tiles.map(([l, v, c]) => (
            <div key={l} className={`border border-l-4 px-3 py-2 ${card}`} style={{ borderLeftColor: c }}>
              <div className="text-2xl font-extrabold font-mono" style={{ color: c }}>{v}</div>
              <div className={`text-[10px] font-semibold tracking-wider uppercase ${muted}`}>{l}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <div className={`border ${card}`}><div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Marks by class</div><div className="p-4 max-h-[260px] overflow-auto"><Bars rows={data.by_class.slice(0, 12)} labelKey="label" valueKey="count" dark={dark} /></div></div>
        <div className={`border ${card}`}><div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Marks by status</div><div className="p-4 max-h-[260px] overflow-auto"><Bars rows={data.by_status.slice(0, 10)} labelKey="label" valueKey="count" color="#1d5fa0" dark={dark} /></div></div>
        <div className={`border ${card}`}><div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Filings, last 12 months</div><div className="p-4"><Bars rows={data.trend.map((r) => ({ label: r.month, filed: r.filed }))} labelKey="label" valueKey="filed" color="#16a34a" dark={dark} /></div></div>
      </div>

      <div className={`border ${card}`}>
        <div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>
          Open risks
          <span className="flex gap-1.5">{Object.entries(data.risk_levels).map(([k, v]) => <span key={k} className="px-2 py-0.5 text-[11px] font-bold text-white" style={{ background: LEVEL[k] }}>{k} {v}</span>)}</span>
        </div>
        {data.top_risks.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]" data-testid="risks">
              <thead><tr className={dark ? 'bg-slate-800 text-slate-300' : 'bg-slate-50 text-slate-500'}>{['Level', 'Score', 'Your mark', 'Their mark', 'Class', 'Status', 'What to do', ''].map((h) => <th key={h} className="text-left px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
              <tbody>{data.top_risks.map((r) => (
                <tr key={`${r.source}-${r.id}`} className={`border-t ${line}`}>
                  <td className="px-3 py-2"><span className="px-1.5 py-0.5 text-[10px] font-bold text-white" style={{ background: LEVEL[r.level] }}>{r.level}</span></td>
                  <td className="px-3 py-2 font-mono font-bold">{r.score}</td><td className="px-3 py-2 font-semibold">{r.my_mark}</td><td className="px-3 py-2">{r.their_mark}</td>
                  <td className="px-3 py-2">{r.their_class}</td><td className="px-3 py-2">{r.their_status}</td><td className={`px-3 py-2 max-w-[320px] ${muted}`}>{r.action}</td>
                  <td className="px-3 py-2">{r.url && <a href={r.url} target="_blank" rel="noopener noreferrer" aria-label="Open record"><ExternalLink className="w-3.5 h-3.5" /></a>}</td>
                </tr>))}</tbody>
            </table>
          </div>
        ) : <div className={`px-4 py-6 text-[12px] ${muted}`}>No open risks. New look-alike and journal matches appear here with a score.</div>}
      </div>
      <p className={`text-[11px] ${muted}`}>Risk score 0–100: how alike the marks are (same name, sounds alike, contains, similar), +15 if the same class, ×0.3 if the other mark is dead. Critical 80+, High 60+, Medium 40+. A weekly digest of Critical and High risks is sent to the team.</p>
    </div>
  );
}
