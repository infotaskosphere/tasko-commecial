// The applicants of Trademark Document are the firm's clients: the same list as the Clients page, as this person may see it.
import { useCallback, useEffect, useState } from 'react';
import api from '@/lib/api';

export const TYPE_LABELS = { company: 'Company', llp: 'LLP', firm: 'Partnership firm', proprietor: 'Individual / Proprietor', other: 'Other' };

// client types on the Clients page: proprietor, pvt_ltd, public_ltd, section_8, llp, partnership, huf, trust, other
export function guessType(clientType) {
  const t = String(clientType || '').toLowerCase();
  if (/llp/.test(t)) return 'llp';
  if (/partner|firm/.test(t)) return 'firm';
  if (/propri|individual|person/.test(t)) return 'proprietor';          // an individual and a proprietor are one choice
  if (/compan|pvt|private|limited|ltd|public|section/.test(t)) return 'company';
  return '';                                              // HUF, trust, other: the person chooses
}

export function joinAddress(c) {
  const main = String(c?.address || '').trim();
  const [base, ...rest] = main
    ? [main, c.city, c.state, c.pincode]
    : [String(c?.gst_address || '').trim(), c?.gst_city, c?.gst_state, c?.gst_pin];
  const extra = rest.map((x) => String(x || '').trim()).filter((x) => x && !base.toLowerCase().includes(x.toLowerCase()));
  return [base, ...extra].filter(Boolean).join(', ');
}

const listOf = (data) => (Array.isArray(data) ? data : data?.clients || []);

/** Loaded once the tab is open. A login without the client list gets an empty one, and the details are typed. */
export function useApplicants(on) {
  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/clients', { _silent: true });
      setClients(listOf(data));
    } catch { /* without the client list the names are typed */ }
    setLoading(false);
    setLoaded(true);
  }, []);
  useEffect(() => { if (on && !loaded) reload(); }, [on, loaded, reload]);

  const add = useCallback((c) => setClients((all) => (all.some((x) => x.id === c.id) ? all : [...all, c])), []);
  return { clients, loading: loading || (on && !loaded), reload, add };
}
