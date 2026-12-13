// Trademark Sphere — Client status: every client's marks, stage and next date; PDF status report, email update, weekly/monthly digest.
import React, { useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Download, Loader2, Mail, Send, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

const C = '/trademark-sphere/clients';
const NAVY = '#0D3B66';
const STAGE = { Registered: '#16a34a', Objected: '#d97706', Opposed: '#dc2626', Advertised: '#1d5fa0', Pending: '#64748b', Closed: '#94a3b8' };
const err = (e, f) => e?.response?.data?.detail || f;
const when = (n) => (n == null ? '' : n < 0 ? `${-n}d overdue` : n === 0 ? 'today' : `in ${n}d`);

export default function ClientsTab({ reloadKey = 0 }) {
  const dark = useDark();
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState('');
  const [modal, setModal] = useState(null);       // client row being emailed / configured
  const [mode, setMode] = useState('');            // 'email' | 'digest'
  const [email, setEmail] = useState('');
  const [freq, setFreq] = useState('off');
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState('');
  const [msg, setMsg] = useState('');

  const card = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const input = `h-9 px-3 text-[13px] border outline-none w-full ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`;
  const ghost = 'inline-flex items-center gap-1.5 h-8 px-2.5 text-[12px] font-semibold border border-slate-300';

  const load = useCallback(async () => {
    try { const { data } = await api.get(C); setRows(data.clients); } catch (e) { toast.error(err(e, 'Could not load clients.')); setRows([]); }
  }, []);
  useEffect(() => { load(); }, [load, reloadKey]);

  const pdf = async (c) => {
    try {
      const res = await api.get(`${C}/report`, { params: { client: c.client }, responseType: 'blob' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(res.data); a.download = `Status-${c.client.replace(/[^A-Za-z0-9 ._-]+/g, '')}.pdf`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { toast.error(err(e, 'Could not build the report.')); }
  };
  const act = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); setModal(null); load(); } catch (e) { toast.error(err(e, 'Something went wrong.')); } finally { setBusy(false); } };
  const start = (c, m) => { setModal(c); setMode(m); setMsg(m === 'wa' ? `Trademark status — ${c.client}\n${c.marks.map((x) => `• ${x.word_mark || x.application_number} (Class ${x.class_number || '-'}): ${x.stage}${x.next ? `, ${x.next.kind.replace('_', ' ')} ${x.next.date}` : ''}`).join('\n')}` : ''); setEmail(m === 'digest' ? (c.settings.emails || []).join(', ') : ''); setFreq(c.settings.frequency || 'off'); };

  if (!rows) return <div className="py-16 text-center"><Loader2 className="w-6 h-6 animate-spin inline" /></div>;
  const shown = rows.filter((r) => r.client.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="space-y-3" data-testid="clients-tab">
      <input className={`${input} !w-72`} placeholder="Search clients" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search clients" />
      <div className={`border ${card}`}>
        <div className={`grid grid-cols-[1fr_90px_1fr_190px_330px] px-4 h-10 items-center text-[11px] font-bold tracking-wider uppercase ${muted} ${dark ? 'bg-slate-800' : 'bg-slate-50'} border-b ${line}`}>
          <div>Client</div><div>Marks</div><div>Stages</div><div>Next date</div><div className="text-right">Actions</div>
        </div>
        {shown.length === 0 && <div className={`px-4 py-8 text-center text-[13px] ${muted}`}>No clients yet. Marks are grouped by their client name, or the proprietor.</div>}
        {shown.map((c) => (
          <div key={c.client} className={`border-t first:border-t-0 ${line}`} data-testid={`client-${c.client}`}>
            <div className="grid grid-cols-[1fr_90px_1fr_190px_330px] px-4 py-2.5 items-center text-[13px]">
              <button type="button" className="flex items-center gap-1.5 font-bold text-left min-w-0" onClick={() => setOpen(open === c.client ? '' : c.client)}>
                {open === c.client ? <ChevronDown className="w-4 h-4 shrink-0" /> : <ChevronRight className="w-4 h-4 shrink-0" />}<span className="truncate">{c.client}</span>
              </button>
              <div className="font-mono font-bold">{c.count}</div>
              <div className="flex flex-wrap gap-1">{Object.entries(c.stages).map(([s, n]) => <span key={s} className="px-1.5 py-0.5 text-[10px] font-bold text-white" style={{ background: STAGE[s] }}>{s} {n}</span>)}</div>
              <div className="text-[12px]">{c.next ? <><span className="font-semibold capitalize">{c.next.kind.replace('_', ' ')}</span> <span className={c.next.days_left < 0 ? 'text-red-600 font-bold' : muted}>{c.next.date} · {when(c.next.days_left)}</span></> : <span className={muted}>—</span>}</div>
              <div className="flex justify-end gap-1.5">
                <button type="button" className={ghost} onClick={() => pdf(c)} title="Download status report"><Download className="w-3.5 h-3.5" />PDF</button>
                <button type="button" className={ghost} onClick={() => start(c, 'email')} title="Email the status" data-testid={`email-${c.client}`}><Mail className="w-3.5 h-3.5" />Email</button>
                <button type="button" className={ghost} onClick={() => start(c, 'wa')} title="Send on WhatsApp" data-testid={`wa-${c.client}`}>WhatsApp</button>
                <button type="button" className={ghost} onClick={() => start(c, 'digest')} title="Weekly or monthly digest">{c.settings.frequency !== 'off' ? `Digest: ${c.settings.frequency}` : 'Digest'}</button>
              </div>
            </div>
            {open === c.client && (
              <div className={`border-t ${line} ${dark ? 'bg-slate-800/40' : 'bg-slate-50'}`}>
                {c.marks.map((m) => (
                  <div key={m.id} className={`grid grid-cols-[1fr_90px_1fr_190px_330px] px-4 pl-10 py-1.5 text-[12px] border-t first:border-t-0 ${line}`}>
                    <div className="font-semibold truncate">{m.word_mark || '(no name)'} <span className={`font-normal ${muted}`}>· {m.application_number}</span></div>
                    <div className={muted}>Class {m.class_number || '-'}</div>
                    <div><span className="px-1.5 py-0.5 text-[10px] font-bold text-white" style={{ background: STAGE[m.stage] }}>{m.stage}</span> <span className={muted}>{m.status}</span></div>
                    <div className={muted}>{m.next ? `${m.next.kind.replace('_', ' ')} ${m.next.date}` : '—'}</div><div />
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      {modal && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" role="dialog" aria-label={mode === 'email' ? 'Email status' : mode === 'wa' ? 'WhatsApp' : 'Digest'}>
          <div className={`w-full max-w-md border ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`}>
            <div className="flex items-center justify-between px-4 py-3 text-white font-bold text-sm" style={{ background: NAVY }}>{mode === 'email' ? 'Email status update' : mode === 'wa' ? 'WhatsApp status' : 'Status digest'} · {modal.client}<button type="button" onClick={() => setModal(null)} aria-label="Close"><X className="w-4 h-4" /></button></div>
            <div className="p-4 space-y-3 text-[12px] font-semibold">
              {mode === 'digest' && (
                <label className="block">How often
                  <select className={`${input} mt-1`} value={freq} onChange={(e) => setFreq(e.target.value)} data-testid="digest-freq"><option value="off">Off</option><option value="weekly">Every week</option><option value="monthly">Every month</option></select>
                </label>
              )}
              {mode === 'wa' && <label className="block">Message<textarea className={`${input} mt-1 py-2 h-32`} value={msg} onChange={(e) => setMsg(e.target.value)} data-testid="wa-msg" /></label>}
              <label className="block">{mode === 'wa' ? 'WhatsApp number (with country code)' : mode === 'email' ? 'Send to' : 'Send to (up to 5, comma separated)'}
                <input className={`${input} mt-1`} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="client@example.com" data-testid="client-email" />
              </label>
              <p className={`font-normal ${muted}`}>{mode === 'wa' ? 'Sent through your connected WhatsApp session, now.' : mode === 'email' ? 'Sends the current stage and next date of every mark for this client, now.' : 'Sent automatically with the daily check, only to these addresses.'}</p>
              <button type="button" disabled={busy || (mode === 'wa' ? !email.trim() || !msg.trim() : mode === 'email' ? !email.trim() : freq !== 'off' && !email.trim())} data-testid="client-send"
                className="inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50" style={{ background: NAVY }}
                onClick={() => (mode === 'wa'
                  ? act(() => api.post('/trademark-sphere/tools/whatsapp', { to: email.trim(), message: msg }), 'WhatsApp message sent')
                  : mode === 'email'
                  ? act(() => api.post(`${C}/email`, { client: modal.client, to_email: email.trim() }), 'Status email sent')
                  : act(() => api.put(`${C}/settings`, { client: modal.client, emails: email.split(',').map((x) => x.trim()).filter(Boolean), frequency: freq }), 'Digest saved'))}>
                {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}{mode === 'digest' ? 'Save' : 'Send now'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
