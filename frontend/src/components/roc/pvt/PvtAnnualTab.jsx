// ROC Sphere → Pvt Annual Compliance. 1. upload the year's papers, 2. check what was read, 3. make the documents.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ClipboardCheck, FileSpreadsheet, FileText, RefreshCw, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api, { upload } from '@/lib/api';
import { WAIT_FOR_SERVER, awayText, sendWhenBack, serverIsAway } from '@/lib/serverWait';
import { AUDITOR, FIGURES, belongs, emptyForm, errMsg, fromCompany, lastFyStart } from '../AnnualDocsTab';
import NewClientButton from '../NewClientButton';
import EntityFrame from '../EntityFrame';
import UploadStep, { SLOTS } from './UploadStep';
import CheckStep, { DirectoryStep } from './CheckStep';
import DoubtPopup from './DoubtPopup';
import DocumentsStep from './DocumentsStep';
import MeetingsRead from '../MeetingsRead';
import { NO_DATES } from './DateFields';
import { interestsFrom } from './SidePanel';
import { backFromDocuments, keepTyped, newerDates, settledMembers, settledPeople, withCards, withFiled, withSavedCards } from './keep';
import { withMeetings } from './link';
import useRocDraft, { DraftNote } from '../useRocDraft';
import { agmYear, auditorDue, firstYear } from './applies';
import Rectify, { Rectified } from './Rectify';
import { allRead, answered, asDirector, asMember, asPerson, carried, checkRows, listPapers, mainChanged, newBase, needsMain, paperId, papersAfter, rectified, refiled, rowsChanged, toRead } from './rectify';
import { forgetPapers, loadPapers, paperKey, savePapers } from './papers';
import { NAVY, styles } from './ui';

const READER = '/roc-sphere/reader';

// Kept outside the component so moving to another tab and back loses nothing.
const DRAFTS = {};

const blank = (form) => ({
  step: 1, files: {}, jobId: '', review: null, values: {}, directors: [], holders: [], dates: null, changes: [], linked: true, ticked: [],
  directory: false, form: form || null, rectify: null, summary: null, unsaved: false,
});

/** The directors and shareholders as the papers give them, shaped like the form's rows. */
const saidRows = (review) => {
  const people = withCards(review).map(asPerson);
  const home = (name) => people.find((p) => p.name.trim().toUpperCase() === String(name).trim().toUpperCase())?.address || '';
  return { people, members: review.shareholders.map((h) => ({ ...asMember(h), address: h.address || home(h.name) })) };
};

const STEPS = [{ id: 1, label: '1. Upload documents', icon: Upload }, { id: 2, label: '2. Check the details', icon: ClipboardCheck },
  { id: 3, label: '3. Documents', icon: FileText }, { id: 4, label: '4. Forms', icon: FileSpreadsheet },
  { id: 5, label: 'Rectification of documents', icon: RefreshCw }];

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
  const [register, setRegister] = useState(null);      // this company's meeting records for the year
  const [registerAt, setRegisterAt] = useState(0);        // read again after uploaded papers have added to them
  const edited = useRef(DRAFTS[section]?.edited || {});
  const [done, setDone] = useState({});                // companies whose papers for this year are marked done
  const [kept, setKept] = useState({ at: '', list: [] });   // the company papers this computer still has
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
  const paperAt = companyId ? paperKey('pvt', companyId, fy) : '';
  useEffect(() => {
    if (state.step !== 5 || !paperAt) return undefined;
    let on = true;
    loadPapers(paperAt).then((list) => on && setKept({ at: paperAt, list }));
    return () => { on = false; };
  }, [state.step, paperAt]);
  // the papers read for this company and year; another year's are not listed against this one
  const recorded = (state.form?.read_fy ?? fy) === fy ? state.form?.papers || [] : [];
  const entries = listPapers(recorded, state.files, kept.at === paperAt ? kept.list : [], !state.review);

  const draft = useRocDraft({
    entity: 'pvt', companyId, fy, form: state.form, edited,
    onRestore: (d) => {
      edited.current = { ...d.edited };
      // papers just moved here stay on screen; what this company had saved is merged in when the details are approved
      setState((x) => ({ ...x, step: moved.current ? x.step : 3, form: d.form }));
    },
  });
  // board meetings, EGMs and the AGM in the records fill the dates, on the check screen and beside the papers
  useEffect(() => {
    if (!companyId) return undefined;
    let on = true;
    setRegister(null);
    api.get(`/roc-sphere/meeting-link/${companyId}`, { params: { fy }, _silent: true, cache: false })
      .then(({ data }) => on && setRegister({ ...data, companyId })).catch(() => {});
    return () => { on = false; };
  }, [companyId, fy, registerAt]);
  useEffect(() => {
    if (!register || register.companyId !== companyId || register.fy !== fy) return;
    setState((x) => {
      const dates = withMeetings(x.dates || { ...NO_DATES, report_date: config?.today || '' }, register, (x.directors || []).map((d) => d.name));
      const form = x.form && x.form.fy_start === fy ? withMeetings(x.form, register, (x.form.people || []).map((p) => p.name)) : x.form;
      const unchanged = form === x.form && (dates === x.dates || (!x.dates && !register.meetings.length && !register.agm_date && !register.egms?.length));
      return unchanged ? x : { ...x, dates, form };
    });
  }, [register, companyId, fy, state.form, state.dates, state.directors, config]);

  const startAgain = async () => {
    if (!window.confirm('Remove the saved details for this company and year?')) return;
    try { await draft.startAgain(); await forgetPapers(paperAt); choose(companyId); } catch (e) { toast.error(errMsg(e, 'Could not remove the saved details.')); }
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
      rectify: null, summary: null,
      form: x.form && { ...x.form, name: known.name, cin: known.cin, office: known.office, email: known.email,
        read_base: {}, read_typed: {}, read_filed: {}, papers: [],
        people: x.form.people.map((p) => ({ ...p, interests: interestsFrom(companies, next, p.din) })) } }));
    if (!state.jobId) return;
    try {
      await api.post(`${READER}/jobs/${state.jobId}/company`, { company_id: id }, { _silent: true });
      const { data } = await api.get(`${READER}/jobs/${state.jobId}`, { _silent: true });
      keepRead(data.result, id);                  // the dates of the papers that name the right company
    } catch {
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
  // the meeting dates the papers gave are already in the records: show them, and bring them into the lists
  const keepRead = (result, id) => {
    patch({ meetingsRead: { companyId: id, list: result?.meetings || [], elsewhere: result?.meetings_elsewhere || [] } });
    setRegisterAt((n) => n + 1);
  };

  // meetings that only a paper taken out stated leave the records, once the corrected papers are read
  const unread = async (names, keep) => {
    if (!names.length) return;
    try {
      const { data } = await api.post(`/roc-sphere/meeting-link/${companyId}/unread`, { files: names, keep }, { _silent: true });
      if (data.removed.length) toast(`Taken off the meeting records: ${data.removed.map((m) => `${m.kind.toUpperCase()} ${m.date.split('-').reverse().join('/')}`).join(', ')}`, { duration: 12000 });
      setRegisterAt((n) => n + 1);
    } catch (e) { toast.error(errMsg(e, 'The meeting dates of the removed document could not be taken off. Please check them in ROC Yearly Compliance.')); }
  };

  // `fix`: from "Rectification of documents": which papers were taken out, and the files to read now
  const read = async (files = state.files, fix = null) => {
    const data = new FormData();
    Object.entries(files).forEach(([k, f]) => [].concat(f || []).forEach((one) => data.append(k, one)));
    // only KYC cards or other documents: they are read on their own and filled into the details already on file
    const sideOnly = ![].concat(files.master || [], files.audit || []).length;
    if (sideOnly) {
      data.append('names', JSON.stringify([...(state.form?.people || []), ...(state.form?.members || [])].map((p) => p.name).filter(Boolean)));
      data.append('fy_start', fy);
      data.append('mem_no', state.form?.auditor?.mem_no || '');
      data.append('frn', state.form?.details?.frn || '');
    }
    // a second reading of the same company and year changes only what the papers now say differently
    const second = !!state.form?.read_base && Object.keys(state.form.read_base).length > 0 && state.form.read_fy === fy;
    const removed = fix?.removed || [];
    const full = allRead(entries, files, removed);
    const merge = second ? { removed, full } : null;
    const n = ++poll.current;
    setReading(true); setError(''); setProgress('Sending the files…');
    try {
      const send = async () => (await upload(`${READER}/companies/${companyId}/jobs`, data, { timeout: 180000, _silent: true })).data.job_id;
      let jobId = await sendWhenBack(send, { onWait: setProgress, live: () => n === poll.current });
      let lastAnswer = Date.now();
      let resent = 0;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (n !== poll.current) return;
        let now;
        try {
          if (!jobId) jobId = await send();
          ({ data: now } = await api.get(`${READER}/jobs/${jobId}`, { _silent: true }));
          lastAnswer = Date.now();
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
          if ((code >= 400 && code < 500) || Date.now() - lastAnswer > WAIT_FOR_SERVER) throw e;
          if (n !== poll.current) return;
          setProgress(serverIsAway(e) ? awayText() : 'The connection is slow. Still reading…');
          continue;
        }
        if (n !== poll.current) return;
        if (now.status === 'failed') throw Object.assign(new Error(), { response: { data: { detail: now.error } } });
        if (now.status === 'done' && sideOnly) {
          const known = state.form || baseForm();
          const boxes = refiled(known.aoc, known.read_filed, now.result.filed?.boxes);
          const { form: carded, filled } = withSavedCards({ ...known, aoc: boxes.aoc }, now.result.matched);
          const unmatched = now.result.kyc?.unmatched || [];
          const hadCards = data.has('kyc');
          const form = {
            ...withFiled(carded, now.result.filed, freshAuditor(carded)),
            papers: papersAfter(known.papers, files, removed), read_filed: { ...known.read_filed, ...now.result.filed?.boxes },
          };
          draft.touch();
          setState((x) => ({ ...x, step: 3, form, files: { ...(fix ? files : x.files), kyc: [], other: [] },
            summary: fix ? { companyId, changed: [...boxes.changed, ...filled.map((name) => ({ what: name, from: '', to: 'updated from the KYC card' }))], pages: 0 } : null }));
          savePapers(paperAt, files, removed);
          if (filled.length) toast.success(`Filled from the cards: ${filled.join(', ')}. Please compare with the cards.`);
          else if (hadCards) toast.error('Nothing could be filled from these cards. Please type the details.');
          if (unmatched.length) toast.error(`Not matched to any director or shareholder: ${unmatched.join(', ')}`);
          tell(now.result.filed);
          keepRead(now.result, companyId);
          if (fix) unread(fix.names, now.result.meetings || []);
          break;
        }
        if (now.status === 'done') {
          const review = now.result;
          let directors = withCards(review);
          let holders = review.shareholders;
          const before = state.unsaved && state.review;          // a reading not approved yet
          // the answers given last time are not asked again, where the paper still says the same
          const values = carried(review, { ...state.form?.read_typed, ...(before ? answered(before, state.values) : {}) });
          if (before || merge) {
            // people typed in, corrected or removed by hand stay so
            const form = state.form;
            directors = checkRows(before ? state.directors.map(asPerson) : form.people || [], before ? withCards(before).map(asPerson) : form.read_base.people || [],
              directors.map(asPerson), 'people', full).map(asDirector);
            holders = checkRows(before ? state.holders.map(asMember) : form.members || [], before ? before.shareholders.map(asMember) : form.read_base.members || [],
              holders.map(asMember), 'members', full);
          }
          if (!merge) Object.keys(edited.current).forEach((k) => delete edited.current[k]);
          patch({ step: 2, jobId, review, values, directors, holders, directory: false, ticked: [], rectify: merge, summary: null, files, unsaved: true });     // what was typed for this company stays
          keepRead(review, companyId);
          if (fix) unread(fix.names, review.meetings || []);
          const ask = review.doubts.findIndex((d) => String(values[d.key] ?? '').trim() === '');
          if (ask >= 0) setAsking(ask);
          break;
        }
        setProgress(now.progress);
      }
    } catch (e) {
      if (n === poll.current) setError(errMsg(e, serverIsAway(e)
        ? 'OneNexa’s server is not answering. Your files are still here: try again in a few minutes.'
        : 'The documents could not be read just now. Please try again.'));
    }
    if (n === poll.current) setReading(false);
  };

  // "Proceed" on the rectification list
  const rectify = async (removed, added) => {
    const out = entries.filter((e) => removed.includes(paperId(e.kind, e)));
    const main = mainChanged(removed, added);
    const files = toRead(entries, removed, added);
    const names = out.map((e) => e.name).filter((name) => !Object.values(files).flat().some((f) => f.name === name));
    if (Object.keys(files).length) { await read(files, { removed, names }); return; }
    // only taking documents out: nothing to read
    draft.touch();
    setState((x) => ({
      ...x, files: Object.fromEntries(Object.entries(x.files).map(([k, f]) => [k, [].concat(f || []).filter((file) => !removed.includes(paperId(k, file)))])),
      form: x.form && { ...x.form, papers: papersAfter(x.form.papers, {}, removed) },
    }));
    await savePapers(paperAt, {}, removed);
    setKept({ at: paperAt, list: await loadPapers(paperAt) });
    await unread(out.map((e) => e.name), []);
    toast.success(main ? 'Removed. Details already read from it stay in the form until the correct document is read.' : 'Removed.');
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
          // what section 188 does not cover (a loan, shares) comes in unticked and is not asked about
          related: (data.prefill.related || []).map((r) => ({ ...r, read: r.amount, answered: r.include === false, include: r.include !== false, arms_length: true, cin: '', terms: '', duration: '', approval_date: '', advance: r.advance || '', justification: '', special_resolution: '' })),
      });
      fresh.read_figures = fresh.figures; fresh.read_previous = fresh.previous; fresh.read_fy = fy;
      setState((x) => {
        const merge = x.rectify && x.form?.read_base ? x.rectify : null;
        let next;
        let changed = [];
        if (merge) {
          const second = rectified(x.form, x.form.read_base, fresh, merge.full, ['people', 'members']);
          const boxes = refiled(second.form.aoc, x.form.read_filed, data.filed?.boxes);
          const people = settledPeople(x.form.people, fresh.people);
          const members = settledMembers(x.form.members, fresh.members);
          next = newerDates({ ...second.form, aoc: boxes.aoc, people, members }, fresh);
          changed = [...rowsChanged('people', x.form.people, people), ...rowsChanged('members', x.form.members, members), ...second.changed, ...boxes.changed];
        } else next = keepTyped(x.form, fresh);
        // blanks only, so what was typed for this company stays over what last year's forms say
        next = {
          ...withFiled(next, data.filed, freshAuditor(next)),
          read_fy: fy, read_figures: fresh.figures, read_previous: fresh.previous,
          // who the papers themselves name, not what was corrected on the check screen: so those corrections stay yours
          read_base: newBase(merge ? x.form.read_base : null, { ...fresh, ...saidRows(x.review) }, merge?.full),
          papers: papersAfter(x.form?.papers, x.files, merge?.removed), read_typed: answered(x.review, x.values),
          read_filed: { ...(merge ? x.form.read_filed : {}), ...data.filed?.boxes },
        };
        savePapers(paperAt, x.files, merge?.removed);
        return { ...x, step: 3, form: next, rectify: null, unsaved: false, summary: merge ? { companyId, changed, pages: Object.keys(edited.current).length } : null };
      });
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

  const go = (n) => {
    if (n === state.step || !companyId) return;
    const back = backFromDocuments(state);
    setError('');
    if (n === 1) patch({ step: 1, ...back });
    else if (n === 2 && review) patch({ step: 2, directory: false, ...back });
    else if (n === 5) patch({ step: 5, ...back });
    else if ((n === 3 || n === 4) && state.form) patch({ step: n });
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
      {company && state.step < 4 && state.meetingsRead?.companyId === companyId && (
        <MeetingsRead found={state.meetingsRead.list} elsewhere={state.meetingsRead.elsewhere} fy={fy} isDark={isDark} onClose={() => patch({ meetingsRead: null })} />
      )}

      {company && state.summary?.companyId === companyId && state.step >= 3 && (
        <Rectified summary={state.summary} isDark={isDark} onClose={() => patch({ summary: null })} />
      )}

      {(state.step === 1 || !company) && (
        <UploadStep files={state.files} saved={!!state.form?.people?.length} isDark={isDark} disabled={!company} reading={reading} progress={progress} error={error}
          onFile={(k, f) => patch({ files: { ...state.files, [k]: f } })} onRead={() => read()}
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
      {company && state.step === 5 && (
        <Rectify key={`${companyId}-${fy}-${entries.map((e) => paperId(e.kind, e)).join()}`} slots={SLOTS} entries={entries} isDark={isDark}
          needs={(files) => needsMain(files, !!state.form?.people?.length)} onProceed={rectify} reading={reading} progress={progress} error={error} />
      )}
      {company && (state.step === 3 || state.step === 4) && state.form && (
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
