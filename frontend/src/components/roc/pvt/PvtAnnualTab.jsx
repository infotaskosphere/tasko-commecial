// ROC Sphere → Pvt Annual Compliance. 1. upload the year's papers, 2. check what was read, 3. make the documents.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ClipboardCheck, FileSpreadsheet, FileText, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api, { upload } from '@/lib/api';
import { AUDITOR, FIGURES, belongs, emptyForm, errMsg, fromCompany, lastFyStart } from '../AnnualDocsTab';
import NewClientButton from '../NewClientButton';
import EntityFrame from '../EntityFrame';
import UploadStep from './UploadStep';
import CheckStep, { DirectoryStep } from './CheckStep';
import DoubtPopup from './DoubtPopup';
import DocumentsStep from './DocumentsStep';
import { NO_DATES } from './DateFields';
import { interestsFrom } from './SidePanel';
import { backFromDocuments, keepTyped, withCards, withFiled, withSavedCards } from './keep';
import { withMeetings } from './link';
import useRocDraft, { DraftNote } from '../useRocDraft';
import { agmYear, auditorDue, firstYear } from './applies';
import { NAVY, styles } from './ui';

const READER = '/roc-sphere/reader';

// Kept outside the component so moving to another tab and back loses nothing.
const DRAFTS = {};

const blank = (form) => ({
  step: 1, files: {}, jobId: '', review: null, values: {}, directors: [], holders: [], dates: null, changes: [], linked: true, ticked: [],
  directory: false, form: form || null,
});

export default function PvtAnnualTab({ section = 'pvt', companies, onReload, onSync, syncing, isDark }) {
  const s = styles(isDark);
  const [companyId, setCompanyId] = useState(() => DRAFTS[section]?.companyId || '');
  const [fy, setFy] = useState(() => DRAFTS[section]?.fy || lastFyStart());
  const [state, setState] = useState(() => DRAFTS[section]?.state || blank());
  const [switching, setSwitching] = useState('');       // another company picked while papers are loaded
  const [unmarked, setUnmarked] = useState([]);         // foundations in Clients not yet marked as Section 8
  const moved = useRef(false);
  const [config, setConfig] = useState(null);
  const [reading, setReading] = useState(false);
  const [progress, setProgress] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(null);          // index of the doubt the pop-up shows
  const poll = useRef(0);
  const [register, setRegister] = useState(null);      // meetings prepared in ROC Yearly Compliance for this company and year
  const edited = useRef(DRAFTS[section]?.edited || {});
  const [done, setDone] = useState({});                // companies whose papers for this year are marked done
  const patch = (p) => setState((x) => ({ ...x, ...p }));

  useEffect(() => { DRAFTS[section] = { companyId, fy, state, edited: edited.current }; }, [section, companyId, fy, state]);
  useEffect(() => {
    if (section !== 's8') return;
    api.get('/roc-sphere/clients-unmarked', { _silent: true, cache: false }).then(({ data }) => setUnmarked(data || [])).catch(() => {});
  }, [section, companies]);
  useEffect(() => () => { poll.current += 1; }, []);
  useEffect(() => {
    let on = true;
    setDone({});
    api.get(`/roc-sphere/drafts/done/pvt/${fy}`, { _silent: true, cache: false }).then(({ data }) => on && setDone(data.done || {})).catch(() => {});
    return () => { on = false; };
  }, [fy]);
  useEffect(() => {
    api.get('/roc-sphere/compliance/config', { params: { entity: 'pvt' }, _silent: true })
      .then(({ data }) => setConfig(data)).catch((e) => toast.error(errMsg(e, 'Could not load the annual compliance settings.')));
  }, []);

  const mine = useMemo(() => companies.filter((c) => belongs(section, c)).sort((a, b) => String(a.company_name).localeCompare(String(b.company_name))), [companies, section]);
  const company = companies.find((c) => String(c.id) === companyId);

  const draft = useRocDraft({
    entity: 'pvt', companyId, fy, form: state.form, edited,
    onRestore: (d) => {
      edited.current = { ...d.edited };
      // papers just moved here stay on screen; what this company had saved is merged in when the details are approved
      setState((x) => ({ ...x, step: moved.current ? x.step : 3, form: d.form }));
    },
  });
  // board meetings (and the AGM) prepared in Yearly Compliance fill the dates, on the check screen and beside the papers
  useEffect(() => {
    if (!companyId) return undefined;
    let on = true;
    setRegister(null);
    api.get(`/roc-sphere/meeting-link/${companyId}`, { params: { fy }, _silent: true, cache: false })
      .then(({ data }) => on && setRegister({ ...data, companyId })).catch(() => {});
    return () => { on = false; };
  }, [companyId, fy]);
  useEffect(() => {
    if (!register || register.companyId !== companyId || register.fy !== fy) return;
    setState((x) => {
      const dates = withMeetings(x.dates || { ...NO_DATES, report_date: config?.today || '' }, register, (x.directors || []).map((d) => d.name));
      const form = x.form && x.form.fy_start === fy ? withMeetings(x.form, register, (x.form.people || []).map((p) => p.name)) : x.form;
      const unchanged = form === x.form && (dates === x.dates || (!x.dates && !register.meetings.length && !register.agm_date));
      return unchanged ? x : { ...x, dates, form };
    });
  }, [register, companyId, fy, state.form, state.dates, state.directors, config]);

  const startAgain = async () => {
    if (!window.confirm('Remove the saved details for this company and year?')) return;
    try { await draft.startAgain(); choose(companyId); } catch (e) { toast.error(errMsg(e, 'Could not remove the saved details.')); }
  };

  const choose = (id) => {
    poll.current += 1;
    moved.current = false; setSwitching('');
    setCompanyId(id); setState(blank()); setReading(false); setError(''); setAsking(null);
    Object.keys(edited.current).forEach((k) => delete edited.current[k]);
  };

  const finish = async (missing) => {
    if (missing?.length && !window.confirm(`Still needed: ${missing.join('; ')}.\n\nMark this company as done anyway?`)) return;
    try {
      const { data } = await api.post(`/roc-sphere/drafts/${companyId}/pvt/${fy}/done`, { done: true }, { _silent: true });
      setDone((x) => ({ ...x, [companyId]: { at: data.done_at, by: data.done_by } }));
      toast.success(`${company.company_name} is marked done for FY ${fy}-${String((fy + 1) % 100).padStart(2, '0')}.`);
      // an auditor appointed at this AGM holds office for five years: remembered, so ADT-1 is not asked for till then
      const f = state.form;
      if (f) {
        const year = agmYear(f.agm_date, f.fy_start);
        const first = firstYear(f.details?.date_of_incorporation || company.date_of_incorporation, f.fy_start);
        if (auditorDue({ since: Number(f.auditor_since || company.auditor_since || 0), year, first, override: f.appointing })) {
          api.put(`/roc-sphere/compliance/companies/${companyId}/auditor-since`, { year }, { _silent: true }).then(() => onReload()).catch(() => {});
        }
      }
      choose('');                                      // closed: the list is ready for the next company
    } catch (e) { toast.error(errMsg(e, 'Could not mark it done. Please try again.')); }
  };
  const reopen = async () => {
    try {
      await api.post(`/roc-sphere/drafts/${companyId}/pvt/${fy}/done`, { done: false }, { _silent: true });
      setDone((x) => { const next = { ...x }; delete next[companyId]; return next; });
    } catch (e) { toast.error(errMsg(e, 'Could not reopen it. Please try again.')); }
  };

  // picking another company with papers loaded asks first, so a wrong pick costs nothing
  const hasPapers = !!state.review || Object.values(state.files).some((f) => [].concat(f || []).length);
  const pick = async (id) => {
    if (id && companyId && hasPapers) setSwitching(id); else choose(id);
  };
  const move = async (id) => {
    moved.current = true; setSwitching(''); setError(''); setAsking(null);
    Object.keys(edited.current).forEach((k) => delete edited.current[k]);
    setCompanyId(id);
    const next = companies.find((c) => String(c.id) === id);
    const known = fromCompany('pvt', next);
    // everything read and typed stays; only whose it is changes
    setState((x) => ({ ...x, ...backFromDocuments(x), step: x.review ? 2 : 1, directory: false, ticked: [], changes: [],
      form: x.form && { ...x.form, name: known.name, cin: known.cin, office: known.office, email: known.email,
        people: x.form.people.map((p) => ({ ...p, interests: interestsFrom(companies, next, p.din) })) } }));
    if (!state.jobId) return;
    try { await api.post(`${READER}/jobs/${state.jobId}/company`, { company_id: id }, { _silent: true }); } catch {
      setState((x) => ({ ...x, step: 1, jobId: '', review: null }));
      setError('The earlier reading has expired. Your files are still here: press “Read documents”.');
    }
  };
  const mark = async (clientId) => {
    const found = unmarked.find((c) => c.client_id === clientId);
    if (!found || !window.confirm(`Mark “${found.company_name}” as a Section 8 company in your Clients?`)) return;
    try {
      const { data } = await api.post('/roc-sphere/clients-mark', { client_id: clientId, client_type: 'section_8' }, { _silent: true });
      await onReload();
      if (data.company_id) { if (companyId && hasPapers) setSwitching(data.company_id); else choose(data.company_id); }
    } catch (e) { toast.error(errMsg(e, 'Could not change the client type.')); }
  };

  const baseForm = (extra) => ({
    ...emptyForm('pvt'), ...fromCompany('pvt', company), fy_start: fy,
    auditor: { ...AUDITOR, ...(config?.auditor || {}) }, certifier: config?.certifier, ...dates, documents: [], details: {}, statements: [], related: [], related_approval: '', report: {}, report_unsure: {}, accounts: {}, aoc: {},
    ...extra,
  });

  // is the auditor appointed at this AGM? then last year's ADT-1 number must not be carried over
  const freshAuditor = (form) => (since, adtYear) => {
    const year = agmYear(form.agm_date, form.fy_start);
    const from = since || Number(company.auditor_since || 0);
    if (adtYear === year || form.appointing === false) return false;      // the ADT-1 filed for this AGM, or none due
    return form.appointing === true || (!!from && auditorDue({ since: from, year, first: false }));
  };
  const tell = (filed) => (filed?.notes || []).forEach((n) => toast(n, { duration: 12000 }));

  const read = async () => {
    const data = new FormData();
    Object.entries(state.files).forEach(([k, f]) => [].concat(f || []).forEach((one) => data.append(k, one)));
    // only KYC cards or other documents: they are read on their own and filled into the details already on file
    const sideOnly = ![].concat(state.files.master || [], state.files.audit || []).length;
    if (sideOnly) {
      data.append('names', JSON.stringify([...(state.form?.people || []), ...(state.form?.members || [])].map((p) => p.name).filter(Boolean)));
      data.append('fy_start', fy);
      data.append('mem_no', state.form?.auditor?.mem_no || '');
      data.append('frn', state.form?.details?.frn || '');
    }
    const n = ++poll.current;
    setReading(true); setError(''); setProgress('Sending the files…');
    try {
      const send = async () => (await upload(`${READER}/companies/${companyId}/jobs`, data, { timeout: 180000, _silent: true })).data.job_id;
      let jobId = await send();
      let missed = 0;
      let resent = 0;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (n !== poll.current) return;
        let now;
        try {
          if (!jobId) jobId = await send();
          ({ data: now } = await api.get(`${READER}/jobs/${jobId}`, { _silent: true }));
          missed = 0;
        } catch (e) {
          // one slow answer must not lose a long reading; a refusal (expired, signed out) still ends it
          const code = e?.response?.status;
          if (code === 404 && jobId && resent < 2) {
            // the server restarted and forgot the reading: the files are still here, so send them again
            resent += 1;
            jobId = '';
            if (n !== poll.current) return;
            setProgress('The server restarted. Sending your files again…');
            continue;
          }
          if ((code >= 400 && code < 500) || (missed += 1) >= 20) throw e;
          if (n !== poll.current) return;
          setProgress('The connection is slow. Still reading…');
          continue;
        }
        if (n !== poll.current) return;
        if (now.status === 'failed') throw Object.assign(new Error(), { response: { data: { detail: now.error } } });
        if (now.status === 'done' && sideOnly) {
          const known = state.form || baseForm();
          const { form, filled } = withSavedCards(known, now.result.matched);
          const unread = now.result.kyc?.unmatched || [];
          const hadCards = data.has('kyc');
          draft.touch();
          setState((x) => ({ ...x, step: 3, form: withFiled(form, now.result.filed, freshAuditor(form)), files: { ...x.files, kyc: [], other: [] } }));
          if (filled.length) toast.success(`Filled from the cards: ${filled.join(', ')}. Please compare with the cards.`);
          else if (hadCards) toast.error('Nothing could be filled from these cards. Please type the details.');
          if (unread.length) toast.error(`Not matched to any director or shareholder: ${unread.join(', ')}`);
          tell(now.result.filed);
          break;
        }
        if (now.status === 'done') {
          const review = now.result;
          Object.keys(edited.current).forEach((k) => delete edited.current[k]);
          patch({ step: 2, jobId, review, values: {}, directors: withCards(review), holders: review.shareholders, directory: false, ticked: [] });     // what was typed for this company stays
          if (review.doubts.length) setAsking(0);
          break;
        }
        setProgress(now.progress);
      }
    } catch (e) {
      if (n === poll.current) setError(errMsg(e, 'The documents could not be read just now. Check your connection and try again.'));
    }
    if (n === poll.current) setReading(false);
  };

  const review = state.review;
  const bare = (name) => String(name || '').toLowerCase().replace(/private|pvt|limited|ltd|[^a-z0-9]/g, '');
  const readName = state.step >= 3 ? state.form?.name : review?.fields?.company_name?.value;
  const otherName = readName && company && bare(readName) !== bare(company.company_name) ? readName : '';
  const dates = state.dates || { ...NO_DATES, report_date: config?.today || '' };
  const setDates = (p) => setState((x) => ({ ...x, dates: { ...(x.dates || { ...NO_DATES, report_date: config?.today || '' }), ...p } }));
  const pending = review ? review.doubts.filter((d) => String(state.values[d.key] ?? '').trim() === '') : [];
  const setValue = (key, value) => setState((x) => ({ ...x, values: { ...x.values, [key]: value } }));

  const approval = (extra) => ({
    values: Object.fromEntries(Object.entries(state.values).map(([k, v]) => [k, String(v)])),
    directors: state.directors.filter((d) => String(d.name).trim()).map((d) => ({ name: d.name, din: d.din || '', designation: d.designation || 'Director', date_of_appointment: d.date_of_appointment || null, relative: d.relative || '', address: d.address || '' })),
    shareholders: state.holders.filter((h) => String(h.name).trim()).map((h) => ({ name: h.name, folio: String(h.folio || ''), shares: Number(String(h.shares).replace(/,/g, '')) || 0, address: h.address || '' })),
    ticked: state.ticked,
    ...extra,
  });

  const toDirectory = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(`${READER}/jobs/${state.jobId}/directory`, approval(), { _silent: true });
      patch({ directory: true, changes: data.changes, linked: data.linked });
    } catch (e) { toast.error(errMsg(e, 'Could not compare with the client directory.')); }
    setBusy(false);
  };

  const approve = async (update) => {
    setBusy(true);
    try {
      const { data } = await api.post(`${READER}/jobs/${state.jobId}/approve`, approval({ update_client: update, fy_start: fy }), { _silent: true });
      const p = data.prefill;
      draft.touch();
      const people = (p.people.length ? p.people : fromCompany('pvt', company).people)
        .map((x) => ({ ...x, interests: interestsFrom(companies, company, x.din) }));      // MBP-1: their other companies
      const fresh = baseForm({
          ...p, people, members: p.members.length ? p.members : fromCompany('pvt', company).members,
          auditor: { ...AUDITOR, ...(config?.auditor || {}), ...p.auditor }, figures: { ...FIGURES, ...p.figures }, previous: { ...FIGURES, ...p.previous },
          details: data.details, statements: data.statements, report: data.report || {}, report_unsure: data.report_unsure || {}, accounts: data.accounts || {},
          related: (data.prefill.related || []).map((r) => ({ ...r, read: r.amount, answered: false, include: true, arms_length: true, cin: '', terms: '', duration: '', approval_date: '', advance: '', justification: '', special_resolution: '' })),
      });
      fresh.read_figures = fresh.figures; fresh.read_previous = fresh.previous; fresh.read_fy = fy;
      // blanks only, so what was typed for this company stays over what last year's forms say
      setState((x) => { const next = keepTyped(x.form, fresh); return { ...x, step: 3, form: withFiled(next, data.filed, freshAuditor(next)) }; });
      tell(data.filed);
      onReload();                  // the card above shows the CIN, capital and shareholders just saved
      toast.success(data.client_updated.length ? 'Saved. The client directory is updated.' : 'Saved.');
    } catch (e) { toast.error(errMsg(e, 'Could not save the details. Please try again.')); }
    setBusy(false);
  };

  const openPage = (kind, page) => {
    const added = [].concat(state.files[kind] || []);
    // several files on one card were read as one: find which of them the page is in
    const parts = review?.files?.[kind]?.parts || [];
    let at = 0;
    let local = page;
    while (at < parts.length - 1 && local > parts[at]) { local -= parts[at]; at += 1; }
    const file = added[at];
    if (!file) return;
    const url = URL.createObjectURL(file);
    window.open(`${url}#page=${local}`, '_blank');
    setTimeout(() => URL.revokeObjectURL(url), 600000);
  };

  const STEPS = [{ id: 1, label: '1. Upload documents', icon: Upload }, { id: 2, label: '2. Check the details', icon: ClipboardCheck }, { id: 3, label: '3. Documents', icon: FileText }, { id: 4, label: '4. Forms', icon: FileSpreadsheet }];
  const go = (n) => {
    if (n === state.step || !companyId) return;
    const back = backFromDocuments(state);
    if (n === 1) patch({ step: 1, ...back });
    else if (n === 2 && review) patch({ step: 2, directory: false, ...back });
    else if (n >= 3 && state.form) patch({ step: n });
  };

  const years = (
    <select className={`${s.input} !h-9 !w-32`} value={fy} aria-label="Financial year"
      onChange={(e) => { const y = Number(e.target.value); setFy(y); setState((x) => (x.form ? { ...x, form: { ...x.form, fy_start: y } } : x)); }}>
      {[0, 1, 2, 3, 4].map((k) => { const y = lastFyStart() + 1 - k; return <option key={y} value={y}>FY {y}-{String((y + 1) % 100).padStart(2, '0')}</option>; })}
    </select>
  );
  const s8 = section === 's8';

  return (
    <div data-testid="roc-annual-pvt">
      <EntityFrame isDark={isDark} items={mine} selectedId={companyId} onSelect={pick} disabled={reading} company={company} right={years}
        note={s8 ? 'Section 8 companies from your Clients' : 'Private and public limited companies from your Clients'}
        types={s8 ? undefined : [['private', 'Pvt Ltd'], ['public', 'Public Ltd']]}
        extra={s8 ? { title: 'In your clients, not yet marked Section 8', items: unmarked.map((c) => ({ id: c.client_id, label: c.company_name })), onSelect: mark } : undefined}
        onSync={onSync} syncing={syncing}
        addButton={<NewClientButton compact section={section} onReload={onReload} onAdded={(c) => pick(String(c.id))} isDark={isDark} />}
        tabs={STEPS} tab={state.step} onTab={go} done={done}>

      {switching && (
        <div role="alertdialog" aria-label="Change company" className={`flex flex-wrap items-center gap-2 border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-2 text-[12px]`}>
          <span className="flex-1 min-w-[220px]">Change to <b>{companies.find((c) => String(c.id) === switching)?.company_name}</b>. What about the documents already here?</span>
          <button type="button" className="h-8 px-3 font-semibold text-white" style={{ background: NAVY }} onClick={() => move(switching)}>Keep the documents</button>
          <button type="button" className="h-8 px-3 font-semibold border border-amber-500" onClick={() => choose(switching)}>Start fresh</button>
          <button type="button" className="h-8 px-2 underline" onClick={() => setSwitching('')}>Cancel</button>
        </div>
      )}
      {company && ((review && state.step === 2) || state.step >= 3) && otherName && (
        <p className="border border-amber-400 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[12px]">The papers name <b>{otherName}</b>, but <b>{company.company_name}</b> is chosen. If that is wrong, pick the right company on the left and keep the documents.</p>
      )}

      {company && done[companyId] && (
        <div role="status" className="flex flex-wrap items-center gap-2 border border-green-600 bg-green-50 text-green-900 px-2.5 py-1.5 text-[12px]">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span className="mr-auto">Marked done by {done[companyId].by || 'your team'} on {new Date(done[companyId].at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}.</span>
          <button type="button" className="font-semibold underline" onClick={reopen}>Reopen</button>
          <button type="button" className="h-7 px-3 font-semibold border border-green-700" onClick={() => choose('')}>Close company</button>
        </div>
      )}
      {company && <DraftNote draft={draft} onStartAgain={startAgain} isDark={isDark} />}

      {(state.step === 1 || !company) && (
        <UploadStep files={state.files} saved={!!state.form?.people?.length} isDark={isDark} disabled={!company} reading={reading} progress={progress} error={error}
          onFile={(k, f) => patch({ files: { ...state.files, [k]: f } })} onRead={read}
          onByHand={() => patch({ step: 3, form: state.form || baseForm() })} />
      )}
      {company && state.step === 2 && review && !state.directory && (
        <CheckStep review={review} values={state.values} setValue={setValue} directors={state.directors} setDirectors={(d) => patch({ directors: d })}
          holders={state.holders} setHolders={(h) => patch({ holders: h })} dates={dates} setDates={setDates} fy={fy} pending={pending}
          onAsk={(key) => setAsking(review.doubts.findIndex((d) => d.key === key))} onBack={() => patch({ step: 1 })} onNext={toDirectory} busy={busy} isDark={isDark} />
      )}
      {company && state.step === 2 && review && state.directory && (
        <DirectoryStep changes={state.changes} linked={state.linked} ticked={state.ticked} setTicked={(t) => patch({ ticked: t })}
          onBack={() => patch({ directory: false })} onSkip={() => approve(false)} onSave={() => approve(true)} busy={busy} isDark={isDark} />
      )}
      {company && state.step >= 3 && state.form && (
        <DocumentsStep what={state.step === 4 ? 'forms' : 'documents'} section={section} company={company} companies={companies} form={state.form} setForm={(f) => setState((x) => ({ ...x, form: typeof f === 'function' ? f(x.form) : f }))}
          catalog={config?.documents || []} savedCertifier={config?.certifier} onCertifier={(c) => setConfig((x) => ({ ...x, certifier: c }))} edited={edited} onTouch={draft.touch} isDark={isDark}
          done={!!done[companyId]} onDone={finish} onNext={() => go(4)} />
      )}

      {asking !== null && review && (
        <DoubtPopup doubts={review.doubts} start={asking} values={state.values} unit={state.values.unit_name ?? review.unit_name} isDark={isDark}
          onAnswer={setValue} onClose={() => setAsking(null)} onOpenPage={openPage} />
      )}
      </EntityFrame>
    </div>
  );
}
