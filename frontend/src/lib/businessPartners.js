// Business Partners (Admin → Business Partners): referrers and auditors, one list per company.
// Every "Referred By" and "Auditor" field reads it through usePartners(role); the old /referrers and /auditors
// endpoints are served from the same list, so the client form's dropdowns stay in step.
import { useEffect, useState } from 'react';
import api from '@/lib/api';

const ENDPOINT = { referrer: '/referrers', auditor: '/auditors' };
const cache = { referrer: null, auditor: null };
const pending = { referrer: null, auditor: null };
const listeners = new Set();

const emit = () => listeners.forEach((fn) => fn());

export async function loadPartners(role, { force = false } = {}) {
  if (!ENDPOINT[role]) return [];
  if (cache[role] && !force) return cache[role];
  if (!pending[role] || force) {
    pending[role] = api.get(ENDPOINT[role], { _silent: true })
      .then((r) => {
        cache[role] = (r.data || []).map((x) => (typeof x === 'string' ? { name: x } : x)).filter((x) => x && x.name);
        emit();
        return cache[role];
      })
      .catch(() => { cache[role] = cache[role] || []; return cache[role]; })
      .finally(() => { pending[role] = null; });
  }
  return pending[role];
}

export function invalidatePartners() {
  cache.referrer = null;
  cache.auditor = null;
  emit();
}

/** [{ id, name, firm_name, membership_no, firm_reg_no, phone }] for the role, kept fresh across the app. */
export function usePartners(role) {
  const [rows, setRows] = useState(cache[role] || []);
  useEffect(() => {
    let alive = true;
    const sync = () => {
      if (!alive) return;
      if (cache[role]) setRows(cache[role]);
      else loadPartners(role).then((r) => alive && setRows(r));
    };
    listeners.add(sync);
    sync();
    return () => { alive = false; listeners.delete(sync); };
  }, [role]);
  return rows;
}

/** Adds a name typed in a form to the partner list (anyone may; an admin fills the details later). */
export async function addPartner(name, role) {
  const n = String(name || '').trim();
  if (!n || !ENDPOINT[role] || n.toLowerCase() === 'our client') return null;
  const known = (cache[role] || []).find((p) => p.name.toLowerCase() === n.toLowerCase());
  if (known) return known;
  try {
    const { data } = await api.post(ENDPOINT[role], { name: n }, { _silent: true });
    await loadPartners(role, { force: true });
    return data;
  } catch {
    return null; // the name is still saved on the record; the partner list imports it on its next load
  }
}
