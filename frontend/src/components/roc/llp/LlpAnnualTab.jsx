// ROC Sphere → LLP Compliance. The same four steps and layout as the company tabs: 1. upload the year's papers,
// 2. check what was read, 3. the documents (annual papers or a deed), 4. the drafts of Form 8 and Form 11.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ClipboardCheck, FileSpreadsheet, FileText, RefreshCw, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import EntityFrame from '../EntityFrame';
import MeetingsRead from '../MeetingsRead';
import NewClientButton from '../NewClientButton';
import useRocDraft, { DraftNote } from '../useRocDraft';
import { AUDITOR, belongs, emptyForm, errMsg, fromCompany, lastFyStart } from '../AnnualDocsTab';
import { interestsFrom } from '../pvt/SidePanel';
import { styles } from '../pvt/ui';
import LlpUploadStep, { SLOTS, said, secondReading, useLlpRead } from './LlpUploadStep';
import Rectify, { Rectified } from '../pvt/Rectify';
import { allRead, listPapers, mainChanged, newBase, paperId, papersAfter, toRead } from '../pvt/rectify';
import { forgetPapers, loadPapers, paperKey, savePapers } from '../pvt/papers';
import LlpCheckStep from './LlpCheckStep';
import LlpDocumentsStep from './LlpDocumentsStep';

const BASE = '/roc-sphere/compliance';

// Kept outside the component so moving to another tab and back loses nothing.
const DRAFTS = {};

const STEPS = [{ id: 1, label: '1. Upload documents', icon: Upload }, { id: 2, label: '2. Check the details', icon: ClipboardCheck },
  { id: 3, label: '3. Documents', icon: FileText }, { id: 4, label: '4. Forms', icon: FileSpreadsheet },
  { id: 5, label: 'Rectification of documents', icon: RefreshCw }];
const CARDS = SLOTS.map((slot) => ({ ...slot, single: !slot.many }));

export default function LlpAnnualTab({ companies, onReload, onSync, syncing, isDark }) {
  const s = styles(isDark);
  const [form, setForm] = useState(() => DRAFTS.llp?.form || emptyForm('llp'));
  const [companyId, setCompanyId] = useState(() => DRAFTS.llp?.companyId || '');
  const [step, setStep] = useState(() => DRAFTS.llp?.step || 1);
  const [catalog, setCatalog] = useState([]);
  const [missing, setMissing] = useState([]);
  const [done, setDone] = useState({});                   // LLPs whose papers for this year are marked done
  const edited = useRef(DRAFTS.llp?.edited || {});
  const [read, setRead] = useState(null);                 // meeting dates the last reading found
  const [held, setHeld] = useState([]);                   // partners' meetings of the year in the records
  const reader = useLlpRead(companyId, DRAFTS.llp?.files, errMsg);
  const fix = useRef(null);                               // a reading started from "Rectification of documents"
  const [summary, setSummary] = useState(null);           // what a second reading changed
  const [kept, setKept] = useState({ at: '', list: [] });   // the company papers this computer still has
  const [registerAt, setRegisterAt] = useState(0);        // the records are read again after a paper is taken out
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

  const paperAt = companyId ? paperKey('llp', companyId, form.fy_start) : '';
  useEffect(() => {
    if (step !== 5 || !paperAt) return undefined;
    let on = true;
    loadPapers(paperAt).then((list) => on && setKept({ at: paperAt, list }));
    return () => { on = false; };
  }, [step, paperAt]);
  const recorded = (form.read_fy ?? form.fy_start) === form.fy_start ? form.papers || [] : [];
  const entries = listPapers(recorded, reader.files, kept.at === paperAt ? kept.list : [], true);

  // meetings that only a paper taken out stated leave the records
  const unread = async (names, keep) => {
    if (!names?.length) return;
    try {
      const { data } = await api.post(`/roc-sphere/meeting-link/${companyId}/unread`, { files: names, keep }, { _silent: true });
      if (data.removed.length) toast(`Taken off the meeting records: ${data.removed.map((m) => m.date.split('-').reverse().join('/')).join(', ')}`, { duration: 12000 });
      setRegisterAt((n) => n + 1);
    } catch (e) { toast.error(errMsg(e, 'The meeting dates of the removed document could not be taken off. Please check them in ROC Yearly Compliance.')); }
  };

  // a reading that failed takes nothing out: what was marked is asked for again on the next try
  useEffect(() => { if (reader.error) fix.current = null; }, [reader.error]);

  // a finished reading is shown for checking
  useEffect(() => {
    const result = reader.result;
    if (!result || result.applied) return;
    setStep(2);
    setRead({ companyId, list: result.meetings || [], elsewhere: result.meetings_elsewhere || [] });
    const from = fix.current;
    fix.current = null;
    const sent = reader.files;
    const second = !!form.read_base && Object.keys(form.read_base).length > 0 && form.read_fy === form.fy_start;
    const full = allRead(form.papers, sent, from?.removed);
    const papers = papersAfter(form.papers, sent, from?.removed);
    const read_base = newBase(second ? form.read_base : null, said(result), full);
    if (second) {
      // what the corrected papers say differently is put in; the rest stays as it is on screen
      const merged = secondReading(form, result, full);
      change({ ...merged.form, papers, read_base, read_fy: form.fy_start });
      setSummary({ companyId, changed: merged.changed, pages: Object.keys(edited.current).length });
      reader.setResult({ ...result, applied: true });      // its warnings stay; nothing is left to tick
    } else change({ ...form, papers, read_base, read_fy: form.fy_start });
    savePapers(paperAt, sent, from?.removed);
    if (from) unread(from.names, result.meetings || []);
  }, [reader.result]);                                    // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let on = true;
    setHeld([]);
    if (companyId) {
      api.get(`/roc-sphere/meeting-link/${companyId}`, { params: { fy: form.fy_start }, _silent: true, cache: false })
        .then(({ data }) => on && setHeld(data.partner_meetings || [])).catch(() => {});
    }
    return () => { on = false; };
  }, [companyId, form.fy_start, read, registerAt]);

  const pick = async (id, added) => {
    const c = added || companies.find((x) => String(x.id) === id);
    setCompanyId(id);
    setStep(1); setMissing([]);
    fix.current = null;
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
      await forgetPapers(paperAt);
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

  const readNow = (files) => reader.read(form.people.map((p) => p.name).filter(Boolean), form.fy_start, files);

  // "Proceed" on the rectification list
  const rectify = async (removed, added) => {
    const out = entries.filter((e) => removed.includes(paperId(e.kind, e)));
    const files = toRead(entries, removed, added);
    const names = out.map((e) => e.name).filter((name) => !Object.values(files).flat().some((f) => f.name === name));
    setSummary(null);
    if (Object.keys(files).length) { fix.current = { removed, names }; await readNow(files); return; }
    // only taking documents out: nothing to read
    change({ ...form, papers: papersAfter(form.papers, {}, removed) });
    reader.setFiles((x) => Object.fromEntries(Object.entries(x).map(([k, f]) => [k, [].concat(f || []).filter((file) => !removed.includes(paperId(k, file)))])));
    await savePapers(paperAt, {}, removed);
    setKept({ at: paperAt, list: await loadPapers(paperAt) });
    await unread(out.map((e) => e.name), []);
    toast.success(mainChanged(removed, added) ? 'Removed. Details already read from it stay in the form until the correct document is read.' : 'Removed.');
  };

  const applyRead = (items) => {
    change((f) => items.reduce((acc, it) => it.apply(acc), f));
    reader.setResult(null);
    toast.success('Filled in. Please check the details.');
  };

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
        {company && read?.companyId === companyId && <MeetingsRead found={read.list} elsewhere={read.elsewhere} fy={form.fy_start} isDark={isDark} onClose={() => setRead(null)} />}
        {company && held.length > 0 && (
          <p className={`border px-2.5 py-1.5 text-[12px] ${s.card} ${s.text}`} data-testid="partner-meetings">
            <b>Partners’ meetings</b> in the records for this year: {held.map((d) => d.split('-').reverse().join('/')).join(', ')}
          </p>
        )}

        {company && summary?.companyId === companyId && at >= 2 && <Rectified summary={summary} isDark={isDark} onClose={() => setSummary(null)} />}

        {at === 1 && (
          <LlpUploadStep reader={reader} chosen={!!company} isDark={isDark} onByHand={() => setStep(3)} onRead={() => readNow()} />
        )}
        {at === 5 && (
          <Rectify key={`${companyId}-${form.fy_start}-${entries.map((e) => paperId(e.kind, e)).join()}`} slots={CARDS} entries={entries} isDark={isDark}
            onProceed={rectify} reading={reader.reading} progress={reader.progress} error={reader.error} />
        )}
        {at === 2 && (
          <LlpCheckStep form={form} change={change} result={reader.result} onApply={applyRead} missing={missing}
            onBack={() => setStep(1)} onNext={() => setStep(3)} isDark={isDark} />
        )}
        {(at === 3 || at === 4) && (
          <LlpDocumentsStep key={at} what={at === 4 ? 'forms' : 'documents'} form={form} change={change} catalog={catalog} edited={edited}
            onTouch={draft.touch} isDark={isDark} done={!!done[companyId]} onDone={finish} onNext={() => setStep(4)} />
        )}
      </EntityFrame>
    </div>
  );
}
