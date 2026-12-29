// Trademark Search & Report in four steps, laid out like ROC Annual Filing: the client list on the left, then
// the applicant's header and figures, the steps, and the work below.
import React, { useState } from 'react';
import { ChevronDown, X } from 'lucide-react';
import { toast } from 'sonner';
import AddClient from '@/components/lexdraft/AddClient';
import EntityFrame from '@/components/roc/EntityFrame';
import { styles } from '@/components/roc/pvt/ui';
import { joinAddress } from '../applicants';
import { asUtc, makePages, openSaved, reason, searchName } from './api';
import BrandingCard from './BrandingCard';
import BrandStep, { MAX_NAMES } from './BrandStep';
import ClientStep, { CLIENT_TYPES } from './ClientStep';
import MarksStep from './MarksStep';
import ReportStep from './ReportStep';

// the full names where there is room for them, one word each on a narrow window
const step = (n, full, short) => <><span className="hidden xl:inline">{n}. {full}</span><span className="xl:hidden">{n}. {short}</span></>;
const STEPS = [{ id: 'client', label: step(1, 'Client details', 'Client') }, { id: 'brand', label: step(2, 'Brand and classes', 'Brand') },
  { id: 'marks', label: step(3, 'Check found marks', 'Marks') }, { id: 'report', label: step(4, 'Report', 'Report') }];
const typeOf = (c) => CLIENT_TYPES.find(([id]) => id === c?.client_type)?.[1] || 'Other';
const dateOf = (v) => {
  const d = new Date(asUtc(v));
  return v && !Number.isNaN(d.getTime()) ? d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '—';
};

// report pages changed by hand stay on this computer (the last five reports)
const KEPT = 'tm_study_pages_v1';
const readKept = () => { try { return JSON.parse(window.localStorage.getItem(KEPT)) || {}; } catch { return {}; } };
const keyOf = (studies) => studies.map((x) => x.id).sort().join('+');

export default function StudyTab({ isDark, study, applicants, companies, users, branding, onBrandingChange, history, onSearched,
  historyPanel, saved, onCloseSaved, tools }) {
  const s = styles(isDark);
  const [docket, setDocket] = useState(false);
  const { clientId, setClientId, who, setWho, names, setNames, classes, setClasses, checks, setChecks, alternatives, setAlternatives,
    studies, setStudies, choices, setChoices, step, setStep, busy, setBusy, theme, setTheme, brand, setBrand, pages, setPages, edited,
    downloaded, setDownloaded, reset } = study;

  const firm = companies.find((c) => String(c.id) === brand.company_id)?.name || '';
  const client = applicants.clients.find((c) => String(c.id) === clientId);

  const chooseClient = (c) => {
    const contact = c.contact_persons?.[0] || {};
    setClientId(String(c.id));
    setWho((w) => ({ ...w, client_name: c.company_name || '', client_type: typeOf(c), address: joinAddress(c),
      contact_person: contact.name || '', client_mobile: c.phone || contact.phone || '' }));
    if (step === 'report' && studies.length) { setStep('client'); }
    setPages(null);
    edited.current = {};
  };

  const setName = (update) => {
    // a name typed by hand is no longer the client picked from the list
    setWho((w) => {
      const next = typeof update === 'function' ? update(w) : update;
      if (next.client_name !== w.client_name) setClientId('');
      return next;
    });
  };

  const particulars = () => ({ ...who });

  const search = async () => {
    if (busy) return;
    const list = [...new Map(names.map((n) => n.trim()).filter(Boolean).map((n) => [n.toLowerCase(), n])).values()].slice(0, MAX_NAMES);
    if (!list.length) return toast.error('Type the brand name to search.');
    const found = [];
    for (let i = 0; i < list.length; i += 1) {
      setBusy(list.length > 1 ? `Searching ${i + 1} of ${list.length}: ${list[i]}…` : `Searching ${list[i]}. This can take a minute…`);
      try {
        found.push(await searchName({ name: list[i], classes, checks, names_in_report: list.length, device_only: who.mark_kind === 'Logo', particulars: particulars() }));
      } catch (e) {
        toast.error(await reason(e, `${list[i]} could not be searched just now. Please try again.`));
        break;
      }
    }
    setBusy('');
    if (!found.length) return;
    setStudies(found);
    setChoices({});
    setPages(null);
    edited.current = {};
    setStep('marks');
    onSearched();
    if (found.length === list.length) toast.success(found.length > 1 ? `${found.length} names searched.` : `${found[0].name} searched.`);
  };

  const writeReport = async ({ nextTheme = theme, withAlternatives = alternatives, fresh = false } = {}) => {
    if (busy || !studies.length) return;
    setBusy('Writing the report…');
    try {
      const out = await makePages({ ids: studies.map((x) => x.id), theme: nextTheme, firm, alternatives: withAlternatives, particulars: particulars(), choices });
      if (fresh) {
        // cleared only now: the editor that was on the screen hands its pages back as it closes
        edited.current = {};
        forgetKept();
      } else if (!pages) edited.current = readKept()[keyOf(studies)]?.pages || {};
      setStudies(out.studies);
      setPages(out.pages);
      setStep('report');
    } catch (e) {
      toast.error(await reason(e, 'The report could not be written. Please try again.'));
    }
    setBusy('');
  };

  const keepPages = (changed) => {
    try {
      const all = Object.entries(readKept()).filter(([k]) => k !== keyOf(studies)).slice(-4);
      if (Object.keys(changed).length) all.push([keyOf(studies), { pages: changed }]);
      window.localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries(all)));
      toast.success(Object.keys(changed).length ? 'Saved on this computer. Your changes come back when this report is opened here.' : 'Nothing was changed by hand.');
    } catch {
      toast.error('This browser would not keep the changes. Download the report to keep them.');
    }
  };

  const forgetKept = () => {
    try { window.localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries(Object.entries(readKept()).filter(([k]) => k !== keyOf(studies))))); } catch { /* storage can be blocked */ }
  };

  // the hand changes, here and on this computer, are thrown away and the report is written from the marks again
  const writeAgain = () => {
    if (busy) return;
    setPages(null);
    writeReport({ fresh: true });
  };

  const reopen = async (item) => {
    setDocket(false);
    setBusy('Opening the saved search…');
    try {
      const view = await openSaved(item.id);
      setStudies([view]);
      setNames([view.name]);
      setClasses(view.classes || []);
      setChecks(view.checks || []);
      setChoices({});
      setPages(null);
      edited.current = {};
      setClientId('');
      setWho((w) => ({ ...w, ...Object.fromEntries(Object.entries(view.particulars || {}).filter(([, v]) => v)) }));
      setStep('marks');
      onCloseSaved();
    } catch (e) {
      toast.error(await reason(e, 'That saved search could not be opened.'));
    }
    setBusy('');
  };

  // the searches stay in History, so closing loses nothing
  const close = () => {
    reset();
    onCloseSaved();
    setDocket(false);
  };

  // Close beside Next: asks first when something filled in would be lost
  const closeFromStep = () => {
    const lost = studies.length ? Object.keys(choices).length > 0
      : names.some((n) => n.trim()) || classes.length > 0 || !!who.goods.trim() || !!who.used_since || (!clientId && !!who.client_name.trim());
    if (lost && !window.confirm(studies.length
      ? 'Close this work? Your choices on the found marks will be cleared. The searches stay in History.'
      : 'Close? What you have filled in here will be cleared.')) return;
    close();
  };

  const go = (id) => {
    onCloseSaved();
    setDocket(false);
    if (id === 'marks' && !studies.length) return toast.info('Search a name first.');
    if (id === 'report') {
      if (!studies.length) return toast.info('Search a name first.');
      if (!pages) return writeReport();
    }
    setStep(id);
  };

  const found = studies.reduce((n, x) => n + (x.counts?.all || 0), 0);
  const searched = [...new Set(studies.flatMap((x) => x.classes || []))].sort((a, b) => a - b);
  const header = { id: clientId || 'typed', company_name: who.client_name.trim() || 'New applicant', label: who.client_type || (client ? typeOf(client) : 'Applicant') };
  const subline = studies.length
    ? `${studies.length === 1 ? studies[0].name : `${studies.length} names searched`} · ${searched.length ? `Classes ${searched.join(', ')}` : 'All classes'}`
    : 'Pick a client or type the name, then search the brand names';

  return (
    <EntityFrame
      isDark={isDark} heading="Clients" noun="client" note="Clients from your Clients page"
      items={applicants.clients} selectedId={clientId} onSelect={(id) => chooseClient(applicants.clients.find((c) => String(c.id) === id))}
      labelOf={(c) => c.label || typeOf(c)} placeholder="Search client…"
      emptyText={applicants.loading ? 'Loading your clients…' : 'No clients to show. Type the applicant’s name in step 1.'}
      onSync={applicants.reload} syncing={applicants.loading}
      addButton={<AddClient clients={applicants.clients} isDark={isDark} onAdded={(c) => { applicants.add(c); chooseClient(c); }} />}
      company={header} subline={subline}
      figures={[['Searches', studies.length], ['Marks found', found], ['History', history.length], ['Last search', dateOf(history[0]?.created_at)]]}
      tabs={STEPS} tab={saved || docket ? '' : step} onTab={go}
      right={<button type="button" className={s.btn} aria-expanded={docket} onClick={() => setDocket((v) => !v)}><ChevronDown className={`w-3.5 h-3.5 ${docket ? 'rotate-180' : ''}`} />History ({history.length})</button>}
      >

      {docket ? historyPanel((item) => { if (item.has_study) reopen(item); else setDocket(false); }, () => setDocket(false)) : saved ? (
        <div className="space-y-3">
          <button type="button" className={s.btn} onClick={onCloseSaved}><X className="w-3.5 h-3.5" />Close report</button>
          {saved}
        </div>
      ) : (
        <>
          {step === 'client' && (
            <ClientStep isDark={isDark} who={who} setWho={setName} users={users} known={!!client} busy={busy}
              onClientSaved={(c) => { applicants.add(c); setClientId(String(c.id)); }} onNext={() => setStep('brand')} onClose={closeFromStep}
              brandingCard={<BrandingCard isDark={isDark} companies={companies} branding={branding} onBrandingChange={onBrandingChange}
                brand={brand} setBrand={setBrand} theme={theme} setTheme={setTheme} />} />
          )}
          {step === 'brand' && (
            <BrandStep isDark={isDark} names={names} setNames={setNames} who={who} setWho={setWho} classes={classes} setClasses={setClasses}
              checks={checks} setChecks={setChecks} alternatives={alternatives} setAlternatives={setAlternatives} busy={busy} onSearch={search} onClose={closeFromStep} tools={tools} />
          )}
          {step === 'marks' && studies.length > 0 && (
            <MarksStep isDark={isDark} studies={studies} choices={choices} setChoices={setChoices} busy={busy}
              onBack={() => setStep('brand')} onNext={() => writeReport()} onClose={closeFromStep} />
          )}
          {step === 'report' && !pages && <p role="status" className={`border px-3 py-6 text-center text-[13px] ${s.card} ${s.muted}`}>{busy || 'Open step 3 and press “Prepare the report”.'}</p>}
          {step === 'report' && pages && (
            <ReportStep isDark={isDark} studies={studies} pages={pages} who={who} brand={brand} branding={branding} firm={firm} edited={edited} busy={busy}
              theme={theme} onTheme={(id) => { setTheme(id); writeReport({ nextTheme: id }); }}
              alternatives={alternatives} onAlternatives={(on) => { setAlternatives(on); writeReport({ withAlternatives: on }); }}
              onBack={() => setStep('marks')} onRefresh={writeAgain} onSave={keepPages}
              downloaded={downloaded?.key === keyOf(studies) ? downloaded.pages : null}
              onDownloaded={(sent) => setDownloaded({ key: keyOf(studies), pages: sent })} onClose={close} />
          )}
        </>
      )}
    </EntityFrame>
  );
}
