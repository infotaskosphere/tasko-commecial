/**
 * Supplier follow-up for one annual return: suppliers whose invoices are missing from GSTR-2B
 * (or differ there), their contacts, one-click e-mail / WhatsApp, and tracking until they file.
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, Mail, MessageCircle, RefreshCw, Save, Search, Send, Settings2 } from 'lucide-react';
import api from '@/lib/api';

const compact = { minHeight: 0, height: 28 };
const card = 'bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 shadow-sm';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
const btnPrimary = `${btn} bg-indigo-600 hover:bg-indigo-700 text-white`;
const btnGhost = `${btn} border border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`;
const th = 'px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500 text-left whitespace-nowrap';
const td = 'px-2.5 py-2 text-xs text-slate-700 dark:text-slate-200 align-top';
const inp = 'w-full px-2 text-xs rounded-md border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40';
const money = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const when = (iso) => { try { return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }); } catch { return ''; } };
const err = (e, f) => { const d = e?.response?.data?.detail; return typeof d === 'string' ? d : d?.message || f; };
const STATUS = {
  open: ['Not contacted', 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300'],
  sent: ['Sent', 'bg-sky-50 text-sky-700 dark:bg-sky-500/10 dark:text-sky-300'],
  reminded: ['Reminded', 'bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300'],
  responded: ['Responded', 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300'],
  filed: ['Filed ✓', 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300'],
  closed: ['Closed', 'bg-slate-200 text-slate-600 dark:bg-slate-600 dark:text-slate-200'],
};

function ContactCell({ s, onSaved }) {
  const [c, setC] = useState(s.contact);
  const [busy, setBusy] = useState(false);
  useEffect(() => setC(s.contact), [s.contact]);
  const dirty = c.email !== s.contact.email || c.phone !== s.contact.phone;
  const save = async () => {
    setBusy(true);
    try { await api.put(`/gst-annual/vendors/contacts/${s.gstin}`, { name: s.name, email: c.email, phone: c.phone }); toast.success('Contact saved'); onSaved(); } catch (e) { toast.error(err(e, 'Not saved')); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-1 min-w-[190px]">
      <input style={compact} className={inp} placeholder="Email" value={c.email} onChange={(e) => setC({ ...c, email: e.target.value })} />
      <div className="flex gap-1">
        <input style={compact} className={inp} placeholder="Mobile (WhatsApp)" value={c.phone} onChange={(e) => setC({ ...c, phone: e.target.value })} />
        {dirty && <button className={btnPrimary} style={compact} disabled={busy} onClick={save}>{busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />}</button>}
      </div>
      {s.contact.source === 'ledger' && !dirty && <p className="text-[10px] text-slate-400">From the vendor ledger</p>}
    </div>
  );
}

export default function VendorFollowup({ rid }) {
  const [data, setData] = useState(null);
  const [sel, setSel] = useState({});
  const [open, setOpen] = useState({});
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('pending');
  const [tpl, setTpl] = useState(null);
  const [showTpl, setShowTpl] = useState(false);
  const [busy, setBusy] = useState('');
  const [links, setLinks] = useState([]);

  const load = useCallback(() => api.get(`/gst-annual/returns/${rid}/vendors`).then((r) => {
    setData(r.data);
    setTpl((t) => t || r.data.template);
  }).catch((e) => { toast.error(err(e, 'Could not load suppliers')); setData({ suppliers: [], totals: {} }); }), [rid]);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => (data?.suppliers || []).filter((s) => {
    const done = ['filed', 'closed'].includes(s.followup.status);
    if (filter === 'pending' && done) return false;
    if (filter === 'done' && !done) return false;
    return !q.trim() || `${s.name} ${s.gstin}`.toLowerCase().includes(q.toLowerCase());
  }), [data, filter, q]);
  const chosen = Object.keys(sel).filter((g) => sel[g]);

  const send = async (gstins, channel) => {
    setBusy(`${channel}:${gstins.length === 1 ? gstins[0] : 'all'}`);
    try {
      const { data: r } = await api.post(`/gst-annual/returns/${rid}/vendors/send`, { gstins, channel, subject: tpl.subject, message: tpl.message });
      const viaLink = r.results.filter((x) => x.link);
      const failed = r.results.filter((x) => !x.ok && !x.link);
      if (r.sent) toast.success(`${r.sent} ${channel === 'email' ? 'email(s)' : 'WhatsApp message(s)'} sent`);
      if (failed.length) toast.error(`${failed.length} not sent: ${failed[0].error}`);
      if (viaLink.length === 1) window.open(viaLink[0].link, '_blank', 'noopener');
      else if (viaLink.length > 1) setLinks(viaLink);
      setSel({});
      load();
    } catch (e) { toast.error(err(e, 'Not sent')); } finally { setBusy(''); }
  };
  const setStatus = async (g, status) => { await api.patch(`/gst-annual/returns/${rid}/vendors/${g}`, { status }); load(); };

  if (!data) return <div className={`${card} p-12 flex justify-center`}><Loader2 className="h-5 w-5 animate-spin text-indigo-500" /></div>;
  const t = data.totals || {};
  const by = t.by_status || {};
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 tablet-md:grid-cols-5 gap-3">
        {[['Suppliers to chase', t.suppliers ?? 0, 'text-slate-900 dark:text-white'], ['Invoices not in 2B', t.invoices ?? 0, 'text-slate-900 dark:text-white'],
          ['ITC at risk', money(t.tax_at_risk), 'text-rose-600'], ['Contacted', (by.sent || 0) + (by.reminded || 0) + (by.responded || 0), 'text-indigo-600'],
          ['Filed since', by.filed || 0, 'text-emerald-600']].map(([l, v, c]) => (
          <div key={l} className={`${card} px-4 py-3`}><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{l}</p><p className={`text-lg font-bold tabular-nums mt-0.5 ${c}`}>{v}</p></div>
        ))}
      </div>

      <div className={`${card} overflow-hidden`}>
        <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-700 flex flex-wrap items-center gap-2">
          {[['pending', 'To chase'], ['done', 'Filed / closed'], ['all', 'All']].map(([v, l]) => (
            <button key={v} onClick={() => setFilter(v)} className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${filter === v ? 'bg-slate-900 border-slate-900 text-white dark:bg-white dark:text-slate-900' : 'border-slate-200 dark:border-slate-600 text-slate-500'}`}>{l}</button>
          ))}
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2 text-slate-400" />
            <input style={compact} className="pl-8 pr-3 text-xs rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 dark:text-slate-200 w-48" placeholder="Supplier or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <div className="ml-auto flex flex-wrap gap-2">
            <button className={btnGhost} onClick={() => setShowTpl((v) => !v)}><Settings2 className="h-3.5 w-3.5" />Message</button>
            <button className={btnGhost} onClick={load}><RefreshCw className="h-3.5 w-3.5" /></button>
            <button className={btnPrimary} disabled={!chosen.length || !!busy} onClick={() => send(chosen, 'email')}>{busy === 'email:all' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5" />}Email {chosen.length || ''}</button>
            <button className={`${btn} bg-emerald-600 hover:bg-emerald-700 text-white`} disabled={!chosen.length || !!busy} onClick={() => send(chosen, 'whatsapp')}>{busy === 'whatsapp:all' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MessageCircle className="h-3.5 w-3.5" />}WhatsApp {chosen.length || ''}</button>
          </div>
        </div>
        {showTpl && tpl && (
          <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-700 bg-slate-50/60 dark:bg-slate-900/30 space-y-2">
            <input style={compact} className={inp} value={tpl.subject} onChange={(e) => setTpl({ ...tpl, subject: e.target.value })} />
            <textarea rows={7} style={{ minHeight: 0 }} className={`${inp} py-2 font-mono text-[11px]`} value={tpl.message} onChange={(e) => setTpl({ ...tpl, message: e.target.value })} />
            <p className="text-[10px] text-slate-500">Fills in: {'{supplier} {supplier_gstin} {company} {buyer_gstin} {fy} {count} {tax} {invoices}'}. Emails also attach the invoice list as CSV.</p>
          </div>
        )}
        {rows.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            {filter === 'pending' ? <><CheckCircle2 className="h-6 w-6 text-emerald-500 mx-auto mb-2" />No supplier needs a reminder — every purchase invoice is in GSTR-2B.</> : 'Nothing here.'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50/80 dark:bg-slate-900/40"><tr>
                <th className={th}><input type="checkbox" checked={rows.length > 0 && rows.every((s) => sel[s.gstin])} onChange={(e) => setSel(e.target.checked ? Object.fromEntries(rows.filter((s) => s.invoices.length).map((s) => [s.gstin, true])) : {})} /></th>
                <th className={th}>Supplier</th><th className={`${th} text-right`}>Invoices</th><th className={`${th} text-right`}>ITC at risk</th>
                <th className={th}>Contact</th><th className={th}>Status</th><th className={th}>Send</th>
              </tr></thead>
              <tbody>
                {rows.map((s) => (
                  <React.Fragment key={s.gstin}>
                    <tr className="border-t border-slate-100 dark:border-slate-700/60">
                      <td className={td}><input type="checkbox" disabled={!s.invoices.length} checked={!!sel[s.gstin]} onChange={(e) => setSel((x) => ({ ...x, [s.gstin]: e.target.checked }))} /></td>
                      <td className={td}>
                        <button className="flex items-start gap-1 text-left" onClick={() => setOpen((o) => ({ ...o, [s.gstin]: !o[s.gstin] }))}>
                          {open[s.gstin] ? <ChevronDown className="h-3.5 w-3.5 mt-0.5 text-slate-400" /> : <ChevronRight className="h-3.5 w-3.5 mt-0.5 text-slate-400" />}
                          <span><span className="block font-semibold">{s.name || 'Supplier'}</span><span className="block font-mono text-[10px] text-slate-400">{s.gstin}</span></span>
                        </button>
                      </td>
                      <td className={`${td} text-right tabular-nums`}>{s.invoices.length}{s.followup.chased > 0 && <div className="text-[10px] text-emerald-600">{s.followup.resolved}/{s.followup.chased} reached 2B</div>}</td>
                      <td className={`${td} text-right tabular-nums font-semibold text-rose-600`}>{money(s.tax_at_risk)}</td>
                      <td className={td}><ContactCell s={s} onSaved={load} /></td>
                      <td className={td}>
                        <select style={compact} value={s.followup.status} onChange={(e) => setStatus(s.gstin, e.target.value)} className={`text-[11px] font-semibold rounded-md px-1.5 border-0 ${STATUS[s.followup.status]?.[1]}`}>
                          {Object.entries(STATUS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}
                        </select>
                        {s.followup.last_sent_at && <div className="text-[10px] text-slate-400 mt-1">Last sent {when(s.followup.last_sent_at)} · {s.followup.sent_count}×</div>}
                      </td>
                      <td className={td}>
                        <div className="flex gap-1">
                          <button title="Email" disabled={!s.invoices.length || !!busy} onClick={() => send([s.gstin], 'email')} className="p-1.5 rounded-md border border-slate-200 dark:border-slate-600 hover:bg-indigo-50 disabled:opacity-40">
                            {busy === `email:${s.gstin}` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5 text-indigo-600" />}</button>
                          <button title="WhatsApp" disabled={!s.invoices.length || !!busy} onClick={() => send([s.gstin], 'whatsapp')} className="p-1.5 rounded-md border border-slate-200 dark:border-slate-600 hover:bg-emerald-50 disabled:opacity-40">
                            {busy === `whatsapp:${s.gstin}` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MessageCircle className="h-3.5 w-3.5 text-emerald-600" />}</button>
                        </div>
                      </td>
                    </tr>
                    {open[s.gstin] && (
                      <tr className="bg-slate-50/60 dark:bg-slate-900/30"><td />
                        <td colSpan={6} className="px-2.5 pb-3">
                          <table className="w-full text-[11px]"><tbody>
                            {s.invoices.map((i) => (
                              <tr key={i.inv_no} className="border-t border-slate-100 dark:border-slate-700/60">
                                <td className="py-1 font-medium">{i.inv_no}</td><td className="py-1 text-slate-500">{i.date}</td>
                                <td className="py-1 text-right tabular-nums">{money(i.txval)}</td><td className="py-1 text-right tabular-nums">{money(i.tax)}</td>
                                <td className="py-1 pl-3 text-amber-700 dark:text-amber-300">{i.issue}</td>
                              </tr>
                            ))}
                            {!s.invoices.length && <tr><td className="py-1 text-emerald-600">All chased invoices now appear in GSTR-2B.</td></tr>}
                          </tbody></table>
                          {s.followup.history.length > 0 && (
                            <p className="text-[10px] text-slate-500 mt-2">History: {s.followup.history.map((h) => `${when(h.at)} ${h.channel}${h.ok ? '' : ' (not sent)'}`).join(' · ')}</p>
                          )}
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="px-4 py-2 text-[11px] text-slate-500 border-t border-slate-100 dark:border-slate-700 flex items-center gap-1.5">
          <Send className="h-3 w-3" />Emails go from your organisation mailbox (Settings → Email). WhatsApp uses your connected number; without one, a WhatsApp link opens for you to send. A supplier is marked <b>Filed</b> automatically once the chased invoices appear in a later GSTR-2B.
        </p>
      </div>

      {links.length > 0 && (
        <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/40 p-4" onMouseDown={() => setLinks([])}>
          <div className={`${card} w-full max-w-md p-5`} onMouseDown={(e) => e.stopPropagation()}>
            <h3 className="text-sm font-semibold mb-1">Send on WhatsApp</h3>
            <p className="text-xs text-slate-500 mb-3">No WhatsApp number is connected, so open each chat and press send.</p>
            <ul className="space-y-1.5 max-h-[50vh] overflow-auto">{links.map((l) => (
              <li key={l.gstin}><a className="flex items-center gap-2 text-xs font-semibold text-emerald-700 hover:underline" href={l.link} target="_blank" rel="noopener noreferrer"><MessageCircle className="h-3.5 w-3.5" />{data.suppliers.find((s) => s.gstin === l.gstin)?.name || l.gstin} · {l.to}</a></li>
            ))}</ul>
            <div className="mt-4 flex justify-end"><button className={btnGhost} onClick={() => setLinks([])}>Done</button></div>
          </div>
        </div>
      )}
    </div>
  );
}
