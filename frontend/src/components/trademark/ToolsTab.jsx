// Trademark Sphere — Tools: bulk renewals (TM-R preparation sheet and fees), class finder, logo match, domain check.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Globe, Image as ImageIcon, Loader2, Search } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

const T = '/trademark-sphere/tools';
const NAVY = '#0D3B66';
const STATE = { renew: ['Renewal', '#16a34a'], late: ['With surcharge', '#d97706'], restore: ['Restoration', '#dc2626'] };
const err = (e, f) => e?.response?.data?.detail || f;
const inr = (n) => `₹${Number(n || 0).toLocaleString('en-IN')}`;

export default function ToolsTab() {
  const dark = useDark();
  const [e, setE] = useState(true);
  const [ren, setRen] = useState(null);
  const [text, setText] = useState('');
  const [cls, setCls] = useState(null);
  const [logo, setLogo] = useState(null);
  const [busy, setBusy] = useState('');
  const [brand, setBrand] = useState('');
  const [dom, setDom] = useState(null);
  const file = useRef(null);

  const card = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const input = `h-9 px-3 text-[13px] border outline-none w-full ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`;
  const head = `px-4 h-11 flex items-center justify-between border-b font-bold ${line} ${dark ? 'bg-slate-800' : 'bg-slate-50'}`;
  const btn = 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50';

  const loadRen = useCallback(async () => {
    try { const { data } = await api.get(`${T}/renewals`, { params: { efiling: e } }); setRen(data); } catch (x) { toast.error(err(x, 'Could not load renewals.')); setRen({ rows: [], total: 0 }); }
  }, [e]);
  useEffect(() => { loadRen(); }, [loadRen]);

  const exportSheet = async () => {
    try { const res = await api.get(`${T}/renewals/export`, { params: { efiling: e }, responseType: 'blob' }); const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = 'TM-R-preparation.xlsx'; a.click(); URL.revokeObjectURL(a.href); }
    catch (x) { toast.error(err(x, 'Could not export.')); }
  };
  const classify = async () => { setBusy('cls'); try { const { data } = await api.post(`${T}/classify`, { text }); setCls(data); } catch (x) { toast.error(err(x, 'Could not suggest.')); } finally { setBusy(''); } };
  const fillMissing = async () => { setBusy('fill'); try { const { data } = await api.post(`${T}/classify-missing`); toast.success(`${data.suggested} mark(s) got a suggested class`); } catch (x) { toast.error(err(x, 'Failed.')); } finally { setBusy(''); } };
  const pick = (f) => {
    if (!f) return;
    if (f.size > 2_000_000) { toast.error('Use an image under 2 MB.'); return; }
    const r = new FileReader();
    r.onload = async () => { setBusy('logo'); try { const { data } = await api.post(`${T}/logo-match`, { image_base64: r.result }); setLogo({ ...data, preview: r.result }); } catch (x) { toast.error(err(x, 'Could not compare.')); } finally { setBusy(''); } };
    r.readAsDataURL(f);
  };
  const domains = async () => { setBusy('dom'); try { const { data } = await api.get(`${T}/domains`, { params: { name: brand } }); setDom(data); } catch (x) { toast.error(err(x, 'Could not check.')); } finally { setBusy(''); } };

  return (
    <div className="space-y-3" data-testid="tools-tab">
      <div className={`border ${card}`}>
        <div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>
          Bulk renewals (Form TM-R)
          <span className="flex items-center gap-2 text-[12px] font-semibold">
            <select className={`${input} !w-40`} value={e ? 'e' : 'p'} onChange={(x) => setE(x.target.value === 'e')} aria-label="Filing mode"><option value="e">E-filing</option><option value="p">Physical filing</option></select>
            <button type="button" className={btn} style={{ background: NAVY }} onClick={exportSheet} disabled={!ren?.rows?.length} data-testid="renewal-export"><Download className="w-4 h-4" />Excel sheet</button>
          </span>
        </div>
        {!ren ? <div className="p-6 text-center"><Loader2 className="w-5 h-5 animate-spin inline" /></div> : ren.rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]" data-testid="renewal-table">
              <thead><tr className={dark ? 'bg-slate-800 text-slate-300' : 'bg-slate-50 text-slate-500'}>{['Mark', 'Application', 'Class', 'Valid upto', 'Filing', 'Fee'].map((h) => <th key={h} className="text-left px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
              <tbody>
                {ren.rows.map((r) => (
                  <tr key={r.id} className={`border-t ${line}`}>
                    <td className="px-3 py-2 font-bold">{r.word_mark}</td><td className="px-3 py-2">{r.application_number}</td><td className="px-3 py-2">{r.class_number || '-'}</td>
                    <td className="px-3 py-2">{r.valid_upto}{r.estimated && <span className={muted}> (est.)</span>}</td>
                    <td className="px-3 py-2"><span className="px-1.5 py-0.5 text-[10px] font-bold text-white" style={{ background: STATE[r.state][1] }}>{STATE[r.state][0]}</span></td>
                    <td className="px-3 py-2 font-mono font-bold">{inr(r.total)}</td>
                  </tr>))}
                <tr className={`border-t-2 ${line} font-bold`}><td className="px-3 py-2" colSpan={5}>Total government fee ({ren.rows.length} marks)</td><td className="px-3 py-2 font-mono" data-testid="renewal-total">{inr(ren.total)}</td></tr>
              </tbody>
            </table>
          </div>
        ) : <div className={`px-4 py-6 text-[12px] ${muted}`}>No registered mark is within a year of expiry, or in its grace period.</div>}
        <p className={`px-4 py-2 text-[11px] border-t ${line} ${muted}`}>Renewal is filed on Form TM-R on IP India's portal, up to a year before expiry and up to 6 months after with a surcharge; after that the mark is removed and needs restoration. The sheet lists the details to type into the form. Check the fee on IP India's fee schedule before you pay.</p>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className={`border ${card}`}>
          <div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Class finder</div>
          <div className="p-4 space-y-3">
            <textarea className={`${input} h-20 py-2`} placeholder="Describe the goods or services, e.g. cotton shirts and footwear" value={text} onChange={(x) => setText(x.target.value)} data-testid="class-text" />
            <div className="flex gap-2 flex-wrap">
              <button type="button" className={btn} style={{ background: NAVY }} onClick={classify} disabled={busy === 'cls' || text.trim().length < 2} data-testid="class-go">{busy === 'cls' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}Suggest classes</button>
              <button type="button" className="inline-flex items-center h-9 px-3 text-[12px] font-semibold border border-slate-300 disabled:opacity-50" onClick={fillMissing} disabled={busy === 'fill'}>Suggest for marks with no class</button>
            </div>
            {cls && (cls.suggestions.length ? cls.suggestions.map((s) => <div key={s.class} className={`border px-3 py-2 text-[12px] ${line}`} data-testid="class-result"><b>Class {s.class}</b> · {s.name}<div className={muted}>matched: {s.matched.join(', ')}</div></div>) : <div className={`text-[12px] ${muted}`}>No class matched. Try more specific words.</div>)}
            {cls && <p className={`text-[11px] ${muted}`}>{cls.note}</p>}
          </div>
        </div>

        <div className={`border ${card}`}>
          <div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Domain check</div>
          <div className="p-4 space-y-3">
            <div className="flex gap-2"><input className={input} placeholder="Brand name" value={brand} onChange={(x) => setBrand(x.target.value)} data-testid="domain-name" /><button type="button" className={btn} style={{ background: NAVY }} onClick={domains} disabled={busy === 'dom' || brand.trim().length < 2} data-testid="domain-go">{busy === 'dom' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Globe className="w-4 h-4" />}Check</button></div>
            {dom && <div className="grid grid-cols-2 gap-2">{dom.domains.map((d) => <div key={d.domain} className={`border px-3 py-2 text-[12px] ${line}`}><b>{d.domain}</b><div style={{ color: d.in_use ? '#b91c1c' : '#15803d' }} className="font-semibold">{d.in_use ? 'In use' : 'No site found'}</div></div>)}</div>}
            {dom && <p className={`text-[11px] ${muted}`}>{dom.note}</p>}
          </div>
        </div>
      </div>

      <div className={`border ${card}`}>
        <div className={head} style={{ color: dark ? '#e2e8f0' : NAVY }}>Logo match</div>
        <div className="p-4 space-y-3">
          <input ref={file} type="file" accept="image/png,image/jpeg" className="hidden" onChange={(x) => pick(x.target.files?.[0])} data-testid="logo-file" />
          <button type="button" className={btn} style={{ background: NAVY }} onClick={() => file.current?.click()} disabled={busy === 'logo'}>{busy === 'logo' ? <Loader2 className="w-4 h-4 animate-spin" /> : <ImageIcon className="w-4 h-4" />}Upload a logo</button>
          {logo && (
            <div className="flex gap-4 flex-wrap items-start">
              <img src={logo.preview} alt="Uploaded logo" className="w-24 h-24 object-contain border" />
              <div className="flex-1 min-w-[260px] space-y-1.5">
                {logo.matches.length ? logo.matches.map((m) => (
                  <div key={m.id} className={`flex items-center gap-3 border px-3 py-1.5 text-[12px] ${line}`} data-testid="logo-result">
                    {m.image && <img src={m.image} alt="" className="w-10 h-10 object-contain" />}<div className="flex-1"><b>{m.word_mark}</b> <span className={muted}>· {m.application_number} · Class {m.class_number || '-'}</span></div>
                    <span className="px-1.5 py-0.5 text-[11px] font-bold text-white" style={{ background: m.similarity >= 85 ? '#dc2626' : '#d97706' }}>{m.similarity}%</span>
                  </div>)) : <div className={`text-[12px] ${muted}`}>No look-alike among {logo.checked} logos checked.</div>}
                <p className={`text-[11px] ${muted}`}>{logo.note}</p>
              </div>
            </div>)}
        </div>
      </div>
    </div>
  );
}
