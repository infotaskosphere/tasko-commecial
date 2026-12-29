// What has been filled and found in the four steps. Held by the page, so changing to another tab and back keeps it.
import { useRef, useState } from 'react';

const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

export const blankWho = () => ({
  client_name: '', client_type: '', address: '', contact_person: '', client_mobile: '',
  report_date: today(), prepared_by: '', goods: '', mark_kind: 'Word', used_since: '',
});

export default function useStudy() {
  const [clientId, setClientId] = useState('');
  const [who, setWho] = useState(blankWho);
  const [names, setNames] = useState(['']);
  const [classes, setClasses] = useState([]);
  const [checks, setChecks] = useState(['sound', 'spelling', 'joined', 'containing']);
  const [alternatives, setAlternatives] = useState(false);
  const [studies, setStudies] = useState([]);
  const [choices, setChoices] = useState({});           // saved search id -> application number -> {use, risk, note}
  const [step, setStep] = useState('client');
  const [busy, setBusy] = useState('');
  const [theme, setTheme] = useState('classic');
  const [brand, setBrand] = useState({ company_id: '', header: 'logo', letterhead: '', address: '', services: '' });
  const [pages, setPages] = useState(null);
  const edited = useRef({});                            // report pages changed by hand
  const [downloaded, setDownloaded] = useState(null);   // the report last downloaded: which searches, and its pages

  // done with this applicant: a clean first step. Theme, branding and the ways of searching are kept.
  const reset = () => {
    setClientId(''); setWho(blankWho()); setNames(['']); setClasses([]); setStudies([]); setChoices({});
    setPages(null); setDownloaded(null); setStep('client');
    edited.current = {};
  };

  return {
    downloaded, setDownloaded, reset, clientId, setClientId, who, setWho, names, setNames, classes, setClasses, checks, setChecks, alternatives, setAlternatives,
    studies, setStudies, choices, setChoices, step, setStep, busy, setBusy, theme, setTheme, brand, setBrand, pages, setPages, edited,
  };
}
