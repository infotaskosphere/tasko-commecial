// ROC Sphere → LLP Compliance. The same four steps and layout as the company tabs: 1. upload the year's papers,
// 2. check what was read, 3. the documents (annual papers or a deed), 4. the drafts of Form 8 and Form 11.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ClipboardCheck, FileSpreadsheet, FileText, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import EntityFrame from '../EntityFrame';
import NewClientButton from '../NewClientButton';
import useRocDraft, { DraftNote } from '../useRocDraft';
import { AUDITOR, belongs, emptyForm, errMsg, fromCompany, lastFyStart } from '../AnnualDocsTab';
import { interestsFrom } from '../pvt/SidePanel';
import { styles } from '../pvt/ui';
import LlpUploadStep, { useLlpRead } from './LlpUploadStep';
import LlpCheckStep from './LlpCheckStep';
import LlpDocumentsStep from './LlpDocumentsStep';

const BASE = '/roc-sphere/compliance';

// Kept outside the component so moving to another tab and back loses nothing.
const DRAFTS = {};

export default function LlpAnnualTab({ companies, onReload, onSync, syncing, isDark }) {
  const s = styles(isDark);
  const [form, setForm] = useState(() => DRAFTS.llp?.form || emptyForm('llp'));
  const [companyId, setCompanyId] = useState(() => DRAFTS.llp?.companyId || '');
  const [step, setStep] = useState(() => DRAFTS.llp?.step || 1);
  const [catalog, setCatalog] = useState([]);
  const [missing, setMissing] = useState([]);
  const [done, setDone] = useState({});                   // LLPs whose papers for this year are marked done
  const edited = useRef(DRAFTS.llp?.edited || {});
  const reader = useLlpRead(companyId, DRAFTS.llp?.files, errMsg);
  useEffect(() => { DRAFTS.llp = { form, companyId, step, edited: edited.current, files: reader.files }; }, [form, companyId, step, reader.files]);

  useEffect(() => {
    let live = true;
    api.get(`${BASE}/config`, { params: { entity: 'llp' }, _silent: true }).then(({ data }) => {
      if (!live) return;
      setCatalog(data.documents || []);
      setForm((f) => ({
        ...f,
        documents: f.documents || (data.documents || []).filter((d) => d.group !== 'deed' && d.group !== 'form').map((d) => d.key),
        auditor: f.auditor.name ? f.auditor : { ...AUDITOR, ...data.auditor },
        report_date: f.report_date || data.today,
      }));
    }).catch((e) => toast.error(errMsg(e, 'Could not load the annual compliance settings.')));
    return () => { live = false; };
  }, []);

  useEffect(() => {
    let on = true;
    setDone({});
    api.get(`/roc-sphere/drafts/done/llp/${form.fy_start}`, { _silent: true, cache: false }).then(({ data }) => on && setDone(data.done || {})).catch(() => {});
    return () => { on = false; };
  }, [form.fy_start]);

  const mine = useMemo(() => companies.filter((c) => belongs('llp', c)).sort((a, b) => String(a.company_name).localeCompare(String(b.company_name))), [companies]);
  const company = companies.find((c) => String(c.id) === companyId);

  const draft = useRocDraft({
    entity: 'llp', companyId, fy: form.fy_start, form, edited,
    onRestore: (d) => {
      edited.current = { ...d.edited };
      setForm((f) => ({ ...f, ...d.form, documents: d.form.documents?.length ? d.form.documents : f.documents }));
      setStep((x) => (x === 1 ? 3 : x));
    },
  });
  // every change made by a person goes through this, so it is saved
  const change = (next) => { draft.touch(); setForm(next); };

  // what is still needed, for the checks beside step 2 (steps 3 and 4 ask for their own papers)
  useEffect(() => {
    if (step !== 2 || !companyId || !catalog.length) return undefined;
    let on = true;
    const documents = catalog.filter((d) => d.group !== 'deed').map((d) => d.key);
    const id = setTimeout(() => {
      api.post(`${BASE}/preview`, { ...form, paper: 'annual', documents }, { _silent: true })
        .then(({ data }) => on && setMissing(data.missing || [])).catch(() => {});
    }, 500);
    return () => { on = false; clearTimeout(id); };
  }, [form, step, companyId, catalog]);

  // a finished reading is shown for checking
  useEffect(() => { if (reader.result) setStep(2); }, [reader.result]);

  const pick = async (id, added) => {
    const c = added || companies.find((x) => String(x.id) === id);
    setCompanyId(id);
    setStep(1); setMissing([]);
    // a new LLP: drop the pages edited for the previous one
    Object.keys(edited.current).forEach((k) => delete edited.current[k]);
    if (!c) return;
    const patch = fromCompany('llp', c);
    // Form 11 lists each partner's other companies and LLPs: taken from the client directory by DPIN
    patch.people = patch.people.map((p) => ({ ...p, interests: interestsFrom(companies, c, p.din) }));
    // filled from Clients, nothing typed yet; nothing typed for the previous LLP is carried over
    setForm((f) => ({ ...emptyForm('llp'), fy_start: f.fy_start, documents: f.documents, auditor: f.auditor, report_date: f.report_date, ...patch }));
    if (c.client_id && (!patch.email || !patch.office)) {
      try {
        const { data } = await api.get(`/clients/${c.client_id}`, { _silent: true });
        setForm((f) => ({ ...f, email: f.email || data.email || '', office: f.office || [data.address, data.city, data.state, data.pincode].filter(Boolean).join(', ') }));
      } catch { /* this login may not open Clients; the details can be typed */ }
    }
  };

  const startAgain = async () => {
    if (!window.confirm('Remove the saved details for this company and year?')) return;
    try {
      await draft.startAgain();
      pick(companyId);
    } catch (e) { toast.error(errMsg(e, 'Could not remove the saved details.')); }
  };

  const finish = async (needed) => {
    if (needed?.length && !window.confirm(`Still needed: ${needed.join('; ')}.\n\nMark this LLP as done anyway?`)) return;
    try {
      const { data } = await api.post(`/roc-sphere/drafts/${companyId}/llp/${form.fy_start}/done`, { done: true }, { _silent: true });
      setDone((x) => ({ ...x, [companyId]: { at: data.done_at, by: data.done_by } }));
      toast.success(`${company.company_name} is marked done for FY ${form.fy_start}-${String((form.fy_start + 1) % 100).padStart(2, '0')}.`);
      setCompanyId(''); setStep(1);                       // closed: the list is ready for the next LLP
    } catch (e) { toast.error(errMsg(e, 'Could not mark it done. Please try again.')); }
  };
  const reopen = async () => {
    try {
      await api.post(`/roc-sphere/drafts/${companyId}/llp/${form.fy_start}/done`, { done: false }, { _silent: true });
      setDone((x) => { const next = { ...x }; delete next[companyId]; return next; });
    } catch (e) { toast.error(errMsg(e, 'Could not reopen it. Please try again.')); }
  };

  const applyRead = (items) => {
    change((f) => items.reduce((acc, it) => it.apply(acc), f));
    reader.setResult(null);
    toast.success('Filled in. Please check the details.');
  };

  const STEPS = [{ id: 1, label: '1. Upload documents', icon: Upload }, { id: 2, label: '2. Check the details', icon: ClipboardCheck }, { id: 3, label: '3. Documents', icon: FileText }, { id: 4, label: '4. Forms', icon: FileSpreadsheet }];
  const at = company ? step : 1;
  const years = (
    <select className={`${s.input} !h-9 !w-32`} value={form.fy_start} onChange={(e) => setForm((f) => ({ ...f, fy_start: Number(e.target.value) }))} aria-label="Financial year">
      {[0, 1, 2, 3, 4].map((k) => { const y = lastFyStart() + 1 - k; return <option key={y} value={y}>FY {y}-{String((y + 1) % 100).padStart(2, '0')}</option>; })}
    </select>
  );

  return (
    <div data-testid="roc-annual-llp">
      <EntityFrame isDark={isDark} heading="LLPs" noun="LLP" note="LLPs from your Clients" items={mine} selectedId={companyId} onSelect={(id) => pick(id)}
        disabled={reader.reading} company={company} right={years} onSync={onSync} syncing={syncing}
        addButton={<NewClientButton compact llp onReload={onReload} onAdded={(c) => pick(String(c.id), c)} isDark={isDark} />}
        tabs={STEPS} tab={at} onTab={(n) => company && setStep(n)} done={done}>

        {company && done[companyId] && (
          <div role="status" className="flex flex-wrap items-center gap-2 border border-green-600 bg-green-50 text-green-900 px-2.5 py-1.5 text-[12px]">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span className="mr-auto">Marked done by {done[companyId].by || 'your team'} on {new Date(done[companyId].at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}.</span>
            <button type="button" className="font-semibold underline" onClick={reopen}>Reopen</button>
            <button type="button" className="h-7 px-3 font-semibold border border-green-700" onClick={() => { setCompanyId(''); setStep(1); }}>Close company</button>
          </div>
        )}
        {company && <DraftNote draft={draft} onStartAgain={startAgain} isDark={isDark} />}

        {at === 1 && (
          <LlpUploadStep reader={reader} chosen={!!company} isDark={isDark} onByHand={() => setStep(3)}
            onRead={() => reader.read(form.people.map((p) => p.name).filter(Boolean), form.fy_start)} />
        )}
        {at === 2 && (
          <LlpCheckStep form={form} change={change} result={reader.result} onApply={applyRead} missing={missing}
            onBack={() => setStep(1)} onNext={() => setStep(3)} isDark={isDark} />
        )}
        {at >= 3 && (
          <LlpDocumentsStep key={at} what={at === 4 ? 'forms' : 'documents'} form={form} change={change} catalog={catalog} edited={edited}
            onTouch={draft.touch} isDark={isDark} done={!!done[companyId]} onDone={finish} onNext={() => setStep(4)} />
        )}
      </EntityFrame>
    </div>
  );
}
