// Trademark Sphere — AI drafting: objection reply, notice of opposition, counter-statement.
// Pick a mark → paste the examination report (grounds are read from it) → draft → edit → approve → export to Word.
// Filing itself stays on IP India's portal.
import React, { useCallback, useEffect, useState } from 'react';
import { Check, Download, FileText, Loader2, Sparkles, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

const D = '/trademark-sphere/drafting';
const P = '/trademark-sphere/portfolio';
const NAVY = '#0D3B66';
const SUBS = [['objection', 'Objection reply'], ['opposition', 'Opposition filing (TM-O)'], ['opposition_reply', 'Opposition reply']];
const err = (e, f) => e?.response?.data?.detail || f;

export default function DraftingTab() {
  const dark = useDark();
  const [kind, setKind] = useState('objection');
  const [marks, setMarks] = useState([]);
  const [tmId, setTmId] = useState('');
  const [all, setAll] = useState([]);
  const [sel, setSel] = useState([]);
  const [report, setReport] = useState('');
  const [facts, setFacts] = useState('');
  const [other, setOther] = useState({ mark: '', no: '' });
  const [draft, setDraft] = useState(null);       // { id?, title, body, source, status }
  const [saved, setSaved] = useState([]);
  const [busy, setBusy] = useState('');

  const card = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const input = `px-3 text-[13px] border outline-none w-full ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300 text-slate-800'}`;
  const btn = 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border border-slate-300 disabled:opacity-50';
  const primary = 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50';

  useEffect(() => {
    api.get(`${P}/items`, { params: { limit: 200 } }).then(({ data }) => setMarks(data.items || [])).catch(() => {});
    api.get(`${D}/grounds`).then(({ data }) => setAll(data.grounds || [])).catch(() => {});
  }, []);
  const loadSaved = useCallback(async () => {
    try { const { data } = await api.get(`${D}/drafts`, { params: tmId ? { tm_id: tmId } : {} }); setSaved(data.items || []); } catch { /* list is optional */ }
  }, [tmId]);
  useEffect(() => { loadSaved(); }, [loadSaved]);

  const read = async () => {
    setBusy('read');
    try { const { data } = await api.post(`${D}/detect`, { report_text: report }); setSel(data.grounds.map((g) => g.code)); toast.success(data.grounds.length ? `${data.grounds.length} ground(s) found` : 'No grounds found — pick them below'); }
    catch (e) { toast.error(err(e, 'Could not read the report.')); } finally { setBusy(''); }
  };
  const generate = async () => {
    if (!tmId) { toast.error('Pick a mark first.'); return; }
    setBusy('gen');
    try {
      const { data } = await api.post(`${D}/generate`, { tm_id: tmId, kind, grounds: sel, report_text: report, facts, opponent_mark: other.mark, opponent_application_no: other.no });
      setDraft({ title: data.title, body: data.body, source: data.source, status: 'draft' }); setSel(data.grounds);
    } catch (e) { toast.error(err(e, 'Could not draft.')); } finally { setBusy(''); }
  };
  const save = async () => {
    setBusy('save');
    try { const { data } = await api.post(`${D}/drafts`, { id: draft.id, tm_id: tmId, kind, title: draft.title, body: draft.body, grounds: sel }); setDraft({ ...draft, id: data.id }); toast.success('Draft saved'); loadSaved(); return data.id; }
    catch (e) { toast.error(err(e, 'Could not save.')); } finally { setBusy(''); }
    return null;
  };
  const approve = async () => {
    const id = draft.id || await save(); if (!id) return;
    try { await api.put(`${D}/drafts/${id}/approve`); setDraft((d) => ({ ...d, id, status: 'approved' })); toast.success('Approved — ready to file on the IP India portal'); loadSaved(); }
    catch (e) { toast.error(err(e, 'Could not approve.')); }
  };
  const exportDoc = async () => {
    try {
      const res = await api.post(`${D}/export`, { title: draft.title, body: draft.body }, { responseType: 'blob' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = `${draft.title.replace(/[^A-Za-z0-9 ._-]+/g, '') || 'Draft'}.docx`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { toast.error(err(e, 'Could not export.')); }
  };
  const remove = async (id) => { try { await api.delete(`${D}/drafts/${id}`); if (draft?.id === id) setDraft(null); loadSaved(); } catch (e) { toast.error(err(e, 'Could not delete.')); } };
  const open = (d) => { setKind(d.kind); setTmId(d.tm_id); setSel(d.grounds || []); setDraft({ id: d.id, title: d.title, body: d.body, status: d.status, source: 'saved' }); };

  const stepDone = [!!tmId, sel.length > 0 || !!report, !!draft, draft?.status === 'approved'];
  const needsOther = kind !== 'objection';
  const groundList = kind === 'opposition' ? all.filter((g) => ['9(1)(a)', '9(1)(b)', '9(1)(c)', '9(2)(a)', '11(1)', '11(2)', '11(3)', '18(1)'].includes(g.code)) : all;

  return (
    <div className="space-y-3" data-testid="drafting-tab">
      <div className={`inline-flex border ${card}`} role="tablist">
        {SUBS.map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={kind === k} onClick={() => { setKind(k); setDraft(null); }}
            className={`px-4 h-10 text-[13px] font-semibold border-r last:border-r-0 ${line} ${kind === k ? 'text-white' : muted}`} style={kind === k ? { background: NAVY } : undefined}>{l}</button>
        ))}
      </div>
      <div className={`grid grid-cols-4 border ${card}`}>
        {['Pick mark', 'Read report', 'Review draft', 'Approve & export'].map((s, i) => (
          <div key={s} className={`px-3 py-2 text-center text-[12px] font-semibold ${i < 3 ? `border-r ${line}` : ''} ${stepDone[i] ? 'text-white' : muted}`} style={stepDone[i] ? { background: i === 3 ? '#16a34a' : NAVY } : undefined}>
            {stepDone[i] ? '✓ ' : ''}{i + 1} {s}
          </div>
        ))}
      </div>

      <div className="grid gap-3 lg:grid-cols-[1fr_2fr]">
        <div className={`border ${card}`}>
          <div className={`px-4 h-11 flex items-center font-bold border-b ${line}`} style={{ color: dark ? '#e2e8f0' : NAVY }}>{kind === 'objection' ? 'Examination report' : 'Matter details'}</div>
          <div className="p-4 space-y-3 text-[12px]">
            <label className="block font-semibold">{kind === 'opposition' ? 'Your mark (the opponent)' : 'Your application'}
              <select className={`${input} h-9 mt-1`} value={tmId} onChange={(e) => setTmId(e.target.value)} data-testid="draft-mark">
                <option value="">Select a mark…</option>
                {marks.map((m) => <option key={m.id} value={m.id}>{m.word_mark || '(no name)'} · {m.application_number} · Class {m.class_number || '-'}</option>)}
              </select>
            </label>
            {needsOther && (
              <div className="grid grid-cols-2 gap-2">
                <label className="block font-semibold">{kind === 'opposition' ? 'Opposed mark' : "Opponent's mark"}<input className={`${input} h-9 mt-1`} value={other.mark} onChange={(e) => setOther({ ...other, mark: e.target.value })} /></label>
                <label className="block font-semibold">{kind === 'opposition' ? 'Opposed app. no.' : "Opponent's app. no."}<input className={`${input} h-9 mt-1`} value={other.no} onChange={(e) => setOther({ ...other, no: e.target.value })} /></label>
              </div>
            )}
            <label className="block font-semibold">{kind === 'objection' ? 'Paste the examination report text' : 'Paste the notice or relevant text (optional)'}
              <textarea className={`${input} mt-1 py-2 h-28`} value={report} onChange={(e) => setReport(e.target.value)} data-testid="draft-report" placeholder="Copy the objections from the report here" />
            </label>
            <button type="button" className={btn} onClick={read} disabled={busy === 'read' || !report.trim()} data-testid="draft-read">{busy === 'read' ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileText className="w-4 h-4" />}Read grounds</button>
            <div>
              <div className="font-semibold mb-1">Grounds</div>
              <div className="flex flex-wrap gap-1.5">
                {groundList.map((g) => {
                  const on = sel.includes(g.code);
                  return <button key={g.code} type="button" title={g.label} onClick={() => setSel(on ? sel.filter((x) => x !== g.code) : [...sel, g.code])}
                    className={`px-2 py-1 text-[11px] font-bold border ${on ? 'text-white border-transparent' : `${line} ${muted}`}`} style={on ? { background: NAVY } : undefined} data-testid={`ground-${g.code}`}>{g.code}</button>;
                })}
              </div>
              {sel.length > 0 && <ul className={`mt-2 space-y-0.5 ${muted}`}>{sel.map((c) => <li key={c}>§{c} · {all.find((g) => g.code === c)?.label}</li>)}</ul>}
            </div>
            <label className="block font-semibold">Facts to include (use, sales, dates)
              <textarea className={`${input} mt-1 py-2 h-20`} value={facts} onChange={(e) => setFacts(e.target.value)} />
            </label>
            <button type="button" className={primary} style={{ background: NAVY }} onClick={generate} disabled={busy === 'gen'} data-testid="draft-generate">
              {busy === 'gen' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}Generate draft
            </button>
          </div>
        </div>

        <div className={`border ${card}`}>
          <div className={`flex flex-wrap items-center justify-between gap-2 px-4 min-h-[44px] py-1 border-b ${line}`}>
            <span className="font-bold" style={{ color: dark ? '#e2e8f0' : NAVY }}>Draft {draft?.source === 'ai' && <span className="ml-2 px-1.5 py-0.5 text-[10px] text-white bg-violet-600">AI-improved</span>}{draft?.status === 'approved' && <span className="ml-2 px-1.5 py-0.5 text-[10px] text-white bg-emerald-600">Approved</span>}</span>
            {draft && (
              <span className="flex gap-2">
                <button type="button" className={btn} onClick={save} disabled={!!busy} data-testid="draft-save">Save</button>
                <button type="button" className={`${primary} bg-emerald-600`} onClick={approve} data-testid="draft-approve"><Check className="w-4 h-4" />Approve</button>
                <button type="button" className={btn} onClick={exportDoc} data-testid="draft-export"><Download className="w-4 h-4" />Export Word</button>
              </span>
            )}
          </div>
          <div className="p-4">
            {draft ? (
              <>
                <textarea className={`${input} py-3 h-[420px] font-serif leading-relaxed`} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value, status: draft.status === 'approved' ? 'draft' : draft.status })} data-testid="draft-body" />
                <p className={`text-[11px] mt-2 ${muted}`}>First draft from the statutory template{draft.source === 'ai' ? ', improved by AI' : ''}. Fill every [bracket], check it against the report, then file it on IP India's e-filing portal yourself.</p>
              </>
            ) : <div className={`py-16 text-center text-[13px] ${muted}`}>Pick a mark and choose the grounds, then press Generate draft.</div>}
          </div>
        </div>
      </div>

      <div className={`border ${card}`}>
        <div className={`px-4 h-11 flex items-center font-bold border-b ${line}`} style={{ color: dark ? '#e2e8f0' : NAVY }}>Saved drafts</div>
        {saved.length ? saved.map((d) => (
          <div key={d.id} className={`flex items-center gap-3 px-4 py-2 border-t first:border-t-0 ${line}`}>
            <button type="button" className="min-w-0 flex-1 text-left" onClick={() => open(d)}>
              <div className="text-[13px] font-bold truncate">{d.title}</div>
              <div className={`text-[11px] ${muted}`}>{(d.updated_at || '').slice(0, 10)} · {d.status}</div>
            </button>
            <button type="button" title="Delete" onClick={() => remove(d.id)} className="text-red-600"><Trash2 className="w-4 h-4" /></button>
          </div>
        )) : <div className={`px-4 py-4 text-[12px] ${muted}`}>No saved drafts yet.</div>}
      </div>
    </div>
  );
}
