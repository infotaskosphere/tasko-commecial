/**
 * Pull a GSTIN's registered name and address — the same sources as GST Sphere → E-Invoice → Party Master:
 * Cashfree, then GSTINCheck, then the GST portal's own search (the captcha window opens and the person types it).
 * Respects the "Pull from" choice. Found details are also saved to the party master.
 *
 * Resolves to { party: { lgl_nm, trd_nm, addr1, addr2, loc, pin }, status, source } or null when nothing was found
 * (or the person closed the captcha window). Throws with a readable message on errors.
 */
import api from '@/lib/api';

const API = '/gst-annual/einvoice';
const SOURCE_KEY = 'einv-pull-source';

export const GSTIN_RE = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

export function partyAddress(p) {
  return [p?.addr1, p?.addr2, p?.loc, p?.pin].map((x) => String(x || '').trim()).filter(Boolean).join(', ');
}

export async function pullGstinDetails(gstin) {
  const g = String(gstin || '').trim().toUpperCase();
  if (!GSTIN_RE.test(g)) throw new Error('Enter a valid 15-character GSTIN first.');
  let source = 'auto';
  try { source = localStorage.getItem(SOURCE_KEY) || 'auto'; } catch { /* ignore */ }
  let data;
  try {
    ({ data } = await api.post(`${API}/parties/pull`, { gstins: [g], source }, { timeout: 120000 }));
  } catch (e) {
    const d = e?.response?.data?.detail;
    throw new Error(typeof d === 'string' ? d : 'Could not reach the GSTIN lookup.');
  }
  window.dispatchEvent(new Event('einv-sources-changed'));
  const r = data?.results?.[0];
  if (r?.ok && r.party) return { party: r.party, status: r.status || '', source: r.source || '' };
  if ((data?.portal_queue || []).includes(g)) {
    // the GST portal search window (mounted on the GST Sphere page) asks for the captcha
    return new Promise((resolve) => {
      window.dispatchEvent(new CustomEvent('einv-portal-search', {
        detail: { gstins: [g], onDone: (_all, found) => resolve(found?.[g] ? { party: found[g], status: '', source: 'gst_portal' } : null) },
      }));
    });
  }
  throw new Error(r?.message || 'GSTIN not found.');
}
