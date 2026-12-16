// Databridge (CompliGenie): invoices and bank statements to Tally files or Finix entries, read on our own server with no paid APIs.
import React, { useCallback, useEffect, useState } from 'react';
import { Waypoints } from 'lucide-react';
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
import ExportDialog from '@/components/databridge/ExportDialog';
import ExportResult from '@/components/databridge/ExportResult';
import { Note, cx } from '@/components/databridge/ui';

const TABS = [
  ['purchase', 'Purchase'], ['sales', 'Sales'], ['bank', 'Bank statements'], ['masters', 'Masters'], ['history', 'Export history'], ['rules', 'Mapping rules'],
];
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
  const [view, setView] = useState('tabs');                 // tabs | review | excel | result
  const [review, setReview] = useState({ ids: [], index: 0 });
  const [excel, setExcel] = useState(null);                 // { kind, file }
  const [exportSpec, setExportSpec] = useState(null);
  const [result, setResult] = useState(null);
  const [bump, setBump] = useState(0);
  const [counts, setCounts] = useState({});

  useEffect(() => {
    let alive = true;
    dbApi.context().then((c) => {
      if (!alive) return;
      setCtx(c);
      const saved = store.get('databridge:client');
      setClientId(c.clients.some((x) => x.id === saved) ? saved : '');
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
      const [purchase, sales, bank, ledgers, items, history, rules] = await Promise.all([
        safe(dbApi.documents({ client_id: clientId, fy, kind: 'purchase', page_size: 1 }), (r) => r.counts.total),
        safe(dbApi.documents({ client_id: clientId, fy, kind: 'sales', page_size: 1 }), (r) => r.counts.total),
        safe(dbApi.statements(clientId), (r) => (r.statements || []).filter((s) => s.fy === fy).length),
        safe(dbApi.masters(clientId, 'ledger'), (r) => r.rows.length),
        safe(dbApi.masters(clientId, 'item'), (r) => r.rows.length),
        safe(dbApi.batches(clientId, 1), (r) => r.total),
        safe(dbApi.rules(clientId), (r) => r.rules.length),
      ]);
      if (alive) setCounts({ purchase, sales, bank, masters: ledgers + items, history, rules });
    })();
    return () => { alive = false; };
  }, [clientId, fy, bump]);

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
  const startExcel = (file, kind) => { setExcel({ kind, file }); setView('excel'); };
  const finishExcel = () => { const k = excel?.kind || 'purchase'; setExcel(null); setView('tabs'); setTab(k); changed(); };
  const exported = (r) => { setExportSpec(null); setResult(r); setView('result'); changed(); };

  const inReview = view === 'review';

  const selectors = ctx && !inReview ? (
    <div className="flex flex-wrap items-end gap-3 text-white">
      <label className="block min-w-0">
        <span className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-white/70">Client</span>
        <select aria-label="Client" value={clientId} onChange={(e) => pickClient(e.target.value)}
          className="h-9 w-[230px] max-w-full border border-white/40 bg-white px-2.5 text-sm font-semibold text-[#0D3B66] outline-none">
          <option value="">Choose a client…</option>
          {ctx.clients.map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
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
          {!clientId ? (
            <div className="border border-slate-200 bg-white px-6 py-12 text-center shadow-sm">
              <p className="text-base font-bold text-slate-800">Choose a client to begin</p>
              <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">Everything in Databridge is kept per client and financial year, so entries never mix between clients.</p>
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
            <ExcelFlow kind={excel?.kind} initialFile={excel?.file} onClose={() => { setExcel(null); setView('tabs'); }} onDone={finishExcel} />
          ) : view === 'result' && result ? (
            <ExportResult result={result} onDone={() => { setResult(null); setView('tabs'); setTab('history'); changed(); }} onReopened={() => { setResult(null); setView('tabs'); changed(); }} />
          ) : (
            <>
              <div role="group" aria-label="Databridge sections" className="flex flex-wrap border-b border-slate-200">
                {TABS.map(([id, label]) => (
                  <button
                    key={id} type="button" data-no-save="1" aria-pressed={tab === id} onClick={() => setTab(id)}
                    className={cx('-mb-px flex items-center gap-2 border-b-2 px-5 py-3 text-[13px] font-bold transition-colors',
                      tab === id ? 'border-[#1F6FB2] bg-white text-slate-900 shadow-[0_-2px_0_0_#1F6FB2_inset]' : 'border-transparent text-slate-500 hover:text-slate-800')}
                  >
                    {label}
                    <span className={cx('min-w-[22px] px-1.5 py-0.5 text-center text-[11px] font-bold', tab === id ? 'bg-blue-50 text-[#0D3B66]' : 'bg-slate-100 text-slate-500')}>{counts[id] ?? '–'}</span>
                  </button>
                ))}
              </div>

              {(tab === 'purchase' || tab === 'sales') && (
                <InvoicesTab key={tab} kind={tab} refreshKey={bump} onOpen={openReview} onChanged={changed}
                  onExport={setExportSpec} onExcel={startExcel} />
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
    </div>
  );
}
