// Databridge (CompliGenie): invoices and bank statements to Tally files or Finix entries, read on our own server with no paid APIs.
import React, { useCallback, useEffect, useState } from 'react';
import { Plus, Waypoints } from 'lucide-react';
import { PageHeader } from '@/components/layout/PageHeader';
import { DbProvider } from '@/components/databridge/DbContext';
import { dbApi, errText } from '@/components/databridge/api';
import InvoicesTab from '@/components/databridge/InvoicesTab';
import InvoiceReview from '@/components/databridge/InvoiceReview';
import BankTab from '@/components/databridge/BankTab';
import MastersTab from '@/components/databridge/MastersTab';
import HistoryTab from '@/components/databridge/HistoryTab';
import RulesTab from '@/components/databridge/RulesTab';
import ExcelFlow from '@/components/databridge/ExcelFlow';
import Gstr2bFlow from '@/components/databridge/Gstr2bFlow';
import ExportDialog from '@/components/databridge/ExportDialog';
import ExportResult from '@/components/databridge/ExportResult';
import ClientDialog from '@/components/databridge/ClientDialog';
import { Chip, Note, cx } from '@/components/databridge/ui';

const TABS = [
  ['purchase', 'Purchase'], ['sales', 'Sales'], ['bank', 'Bank statements'], ['masters', 'Masters'], ['history', 'Export history'], ['rules', 'Mapping rules'],
];
const ADD_CLIENT = '__add_client__';      // first entry of the client picker: opens the "add a client not in your list" popup
const store = {
  get: (k) => { try { return window.localStorage.getItem(k) || ''; } catch { return ''; } },
  set: (k, v) => { try { window.localStorage.setItem(k, v); } catch { /* storage may be blocked */ } },
};

export default function Databridge() {
  const [ctx, setCtx] = useState(null);
  const [denied, setDenied] = useState('');
  const [clientId, setClientId] = useState('');
  const [fy, setFy] = useState('');
  const [tab, setTab] = useState('purchase');
  const [view, setView] = useState('tabs');                 // tabs | review | excel | gstr2b | result
  const [review, setReview] = useState({ ids: [], index: 0 });
  const [excel, setExcel] = useState(null);                 // { kind, file, returns }
  const [exportSpec, setExportSpec] = useState(null);
  const [result, setResult] = useState(null);
  const [bump, setBump] = useState(0);
  const [counts, setCounts] = useState({});
  const [clientDialog, setClientDialog] = useState(null);     // null | 'add' | 'edit'

  useEffect(() => {
    let alive = true;
    dbApi.context().then((c) => {
      if (!alive) return;
      setCtx(c);
      const saved = store.get('databridge:client');
      setClientId([...c.clients, ...(c.other_clients || [])].some((x) => x.id === saved) ? saved : '');
      const sfy = store.get('databridge:fy');
      setFy(c.fy_choices.includes(sfy) ? sfy : c.fy);
    }).catch((e) => { if (alive) setDenied(e?.response?.status === 403 ? 'You do not have access to Databridge. Ask your administrator to switch on CompliGenie for you.' : errText(e, 'Databridge could not be opened.')); });
    return () => { alive = false; };
  }, []);

  const changed = useCallback(() => setBump((b) => b + 1), []);

  useEffect(() => {
    if (!clientId || !fy) { setCounts({}); return undefined; }
    let alive = true;
    (async () => {
      const safe = (p, f) => p.then(f).catch(() => 0);
      const [purchase, sales, bank, masters, history, rules] = await Promise.all([
        safe(dbApi.documents({ client_id: clientId, fy, kind: 'purchase', page_size: 1 }), (r) => r.counts.total + (r.other_total || 0)),
        safe(dbApi.documents({ client_id: clientId, fy, kind: 'sales', page_size: 1 }), (r) => r.counts.total + (r.other_total || 0)),
        safe(dbApi.statements(clientId), (r) => (r.statements || []).filter((s) => s.fy === fy).length),
        safe(dbApi.mastersCount(clientId), (r) => r.count),
        safe(dbApi.batches(clientId, 1), (r) => r.total),
        safe(dbApi.rules(clientId), (r) => r.rules.length),
      ]);
      if (alive) setCounts({ purchase, sales, bank, masters, history, rules });
    })();
    return () => { alive = false; };
  }, [clientId, fy, bump]);

  const sortByName = (list) => [...list].sort((a, b) => (a.company_name || '').localeCompare(b.company_name || ''));
  const clientSaved = (c) => {
    setCtx((x) => ({ ...x, other_clients: sortByName([...(x.other_clients || []).filter((o) => o.id !== c.id), c]) }));
    setClientDialog(null);
    pickClient(c.id);
  };
  const clientRemoved = (id) => {
    setCtx((x) => ({ ...x, other_clients: (x.other_clients || []).filter((o) => o.id !== id) }));
    setClientDialog(null);
    pickClient('');
  };
  const pickClient = (id) => { setClientId(id); store.set('databridge:client', id); setView('tabs'); setReview({ ids: [], index: 0 }); };
  const pickFy = (v) => { setFy(v); store.set('databridge:fy', v); };

  const openReview = (id, ids) => { const list = ids.includes(id) ? ids : [id]; setReview({ ids: list, index: list.indexOf(id) }); setView('review'); };
  const nextReview = (saved, deleted) => {
    setReview((r) => {
      const ids = deleted ? r.ids.filter((_, i) => i !== r.index) : r.ids;
      const index = deleted ? r.index : r.index + 1;
      if (index >= ids.length) { setView('tabs'); changed(); return { ids: [], index: 0 }; }
      return { ids, index };
    });
    changed();
  };
  const startExcel = (file, kind, returns = false) => { setExcel({ kind, file, returns }); setView('excel'); };
  const finishExcel = () => { const k = excel?.kind || 'purchase'; setExcel(null); setView('tabs'); setTab(k); changed(); };
  const exported = (r) => { setExportSpec(null); setResult(r); setView('result'); changed(); };

  const inReview = view === 'review';
  const chosen = ctx ? (ctx.other_clients || []).find((c) => c.id === clientId) : null;     // set only for a client added inside Databridge

  const selectors = ctx && !inReview ? (
    <div className="flex flex-wrap items-end gap-3 text-white">
      <label className="block min-w-0">
        <span className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-white/70">Client</span>
        <select aria-label="Client" value={clientId} onChange={(e) => { if (e.target.value === ADD_CLIENT) setClientDialog('add'); else pickClient(e.target.value); }}
          className="h-9 w-[230px] max-w-full border border-white/40 bg-white px-2.5 text-sm font-semibold text-[#0D3B66] outline-none">
          <option value="">Choose a client…</option>
          <option value={ADD_CLIENT}>+ Add a client not in the list…</option>
          {(ctx.other_clients || []).length ? (
            <>
              <optgroup label="Your clients">{ctx.clients.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}</optgroup>
              <optgroup label="Not in your client list">{ctx.other_clients.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}</optgroup>
            </>
          ) : ctx.clients.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
        </select>
      </label>
      <label className="block">
        <span className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-white/70">Financial year</span>
        <select aria-label="Financial year" value={fy} onChange={(e) => pickFy(e.target.value)}
          className="h-9 w-[120px] border border-white/40 bg-white px-2.5 text-sm font-semibold text-[#0D3B66] outline-none">
          {(ctx.fy_choices || []).map((f) => <option key={f}>{f}</option>)}
        </select>
      </label>
    </div>
  ) : null;

  return (
    <div className="w-full min-w-0 space-y-4" data-testid="databridge-page">
      <PageHeader
        icon={Waypoints}
        eyebrow="CompliGenie › Databridge"
        title="Databridge"
        subtitle={inReview ? 'Check what was read from the invoice, then save. Anything doubtful is marked.' : 'Invoices and bank statements to Tally or Finix entries. Reads your files on your own server: no paid APIs.'}
      >
        {selectors}
      </PageHeader>

      {denied && <Note tone="red">{denied}</Note>}
      {!ctx && !denied && <p className="text-sm text-slate-500">Opening Databridge…</p>}

      {ctx && (
        <DbProvider ctx={ctx} clientId={clientId} fy={fy}>
          {chosen && !inReview && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 !mb-3 border border-amber-200 bg-amber-50 px-4 py-2 text-[13px] dark:border-amber-800 dark:bg-[#2a2310]" data-testid="db-adhoc-strip">
              <span className="min-w-0 font-bold text-slate-900 dark:text-slate-100">{chosen.company_name}</span>
              <Chip tone="amber">Not in your client list</Chip>
              <span className="text-slate-500 dark:text-slate-300">{chosen.gstin ? `GSTIN ${chosen.gstin}` : 'No GSTIN added'}</span>
              <button type="button" data-no-save="1" onClick={() => setClientDialog('edit')} data-testid="db-edit-client" className="ml-auto font-bold text-[#1F6FB2] hover:underline dark:text-sky-300">Edit details</button>
            </div>
          )}
          {!clientId ? (
            <div className="border border-slate-200 bg-white px-6 py-12 text-center shadow-sm">
              <p className="text-base font-bold text-slate-800">Choose a client to begin</p>
              <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">Everything in Databridge is kept per client and financial year, so entries never mix between clients.</p>
              <p className="mx-auto mt-4 max-w-md text-sm text-slate-500">Working for someone who is not in your client list?</p>
              <button type="button" data-no-save="1" onClick={() => setClientDialog('add')} data-testid="db-add-client-empty"
                className="mt-2 inline-flex h-9 items-center gap-1.5 border border-[#0D3B66] bg-white px-4 text-[13px] font-semibold text-[#0D3B66] transition-colors hover:bg-slate-50">
                <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Add a client not in your list
              </button>
            </div>
          ) : view === 'review' ? (
            <InvoiceReview
              key={review.ids[review.index]}
              docId={review.ids[review.index]}
              position={`Invoice ${review.index + 1} of ${review.ids.length}`}
              onBack={() => { setView('tabs'); changed(); }}
              onNext={nextReview}
            />
          ) : view === 'excel' ? (
            <ExcelFlow kind={excel?.kind} returns={excel?.returns} initialFile={excel?.file} onClose={() => { setExcel(null); setView('tabs'); }} onDone={finishExcel} />
          ) : view === 'gstr2b' ? (
            <Gstr2bFlow onClose={() => setView('tabs')} onDone={() => { setView('tabs'); setTab('purchase'); changed(); }} />
          ) : view === 'result' && result ? (
            <ExportResult result={result} onDone={() => { setResult(null); setView('tabs'); setTab('history'); changed(); }} onReopened={() => { setResult(null); setView('tabs'); changed(); }} />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div role="group" aria-label="Databridge sections" className="onx-tabs flex flex-wrap border-b border-slate-200">
                  {TABS.map(([id, label]) => (
                    <button data-on={tab === id}
                      key={id} type="button" data-no-save="1" aria-pressed={tab === id} onClick={() => setTab(id)}
                      className={cx('-mb-px flex items-center gap-2 border-b-2 px-5 py-3 text-[13px] font-bold transition-colors',
                        tab === id ? 'border-[#1F6FB2] bg-white text-slate-900 shadow-[0_-2px_0_0_#1F6FB2_inset]' : 'border-transparent text-slate-500 hover:text-slate-800')}
                    >
                      {label}
                      <span className={cx('min-w-[22px] px-1.5 py-0.5 text-center text-[11px] font-bold', tab === id ? 'bg-blue-50 text-[#0D3B66]' : 'bg-slate-100 text-slate-500')}>{counts[id] ?? '–'}</span>
                    </button>
                  ))}
                </div>
                <button type="button" data-no-save="1" onClick={() => setClientDialog('add')} data-testid="db-add-client" title="Work for someone who is not in your client list"
                  className="inline-flex h-10 items-center gap-1.5 whitespace-nowrap border border-[#0D3B66] bg-white px-4 text-[13px] font-semibold text-[#0D3B66] transition-colors hover:bg-slate-50 dark:border-sky-700 dark:bg-slate-900 dark:text-sky-200">
                  <Plus className="h-4 w-4" aria-hidden="true" /> Add new client
                </button>
              </div>

              {(tab === 'purchase' || tab === 'sales') && (
                <InvoicesTab key={tab} kind={tab} refreshKey={bump} onOpen={openReview} onChanged={changed}
                  onExport={setExportSpec} onExcel={startExcel} on2b={() => setView('gstr2b')} />
              )}
              {tab === 'bank' && <BankTab refreshKey={bump} onExport={setExportSpec} onChanged={changed} />}
              {tab === 'masters' && <MastersTab onChanged={changed} />}
              {tab === 'history' && <HistoryTab refreshKey={bump} onChanged={changed} onShow={(b) => { setResult({ batch: b }); setView('result'); }} />}
              {tab === 'rules' && <RulesTab onChanged={changed} />}
            </>
          )}
          <ExportDialog spec={exportSpec} onClose={() => setExportSpec(null)} onDone={exported} />
        </DbProvider>
      )}
      {ctx && (
        <ClientDialog open={!!clientDialog} mode={clientDialog} client={chosen} onClose={() => setClientDialog(null)} onSaved={clientSaved} onRemoved={clientRemoved} />
      )}
    </div>
  );
}
