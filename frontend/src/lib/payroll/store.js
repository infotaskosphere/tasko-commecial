// store.js — what the Payroll module remembers.
//
// Employees are NOT a separate payroll-only list — the roster is the firm's real Users collection (GET /users, the
// same list People Matrix → Users manages). Payroll keeps one small record per person for the fields Users has no
// concept of: PAN/Aadhaar, PF (UAN/EPS/VPF), ESI, bank details, salary structure and monthly TDS. Name, DOB, date of
// joining, department and active/inactive status are always read live from Users, so the two never drift apart.
//
// Everything is saved on the server with the firm's other records (backend/payroll_data.py, /payroll/data), so every
// computer shows the same payroll. Earlier versions kept it only in this browser: moveOldPayroll() sends what is
// left there once, for people of this firm only, and then removes it from the browser.

import api from '@/lib/api';
import { DEFAULT_SETTINGS } from './statutory.js';
import { isOldDefault, ptForState, stateFromCompany } from './professionalTax.js';

const URL = '/payroll/data';
const OLD_KEY = 'taskosphere.payroll.v1';
const blank = () => ({ settings: {}, settingsUpdatedAt: null, overlays: {}, runs: [], companyState: null, loaded: false });

let state = blank();
const read = () => state;

/** What went wrong, in words for the screen. */
export const payrollError = (e, fallback) => e?.response?.data?.detail && typeof e.response.data.detail === 'string'
  ? e.response.data.detail : fallback;

/** Reads the firm's payroll from the server. Everything below works on what this brought. */
export async function loadPayroll() {
  const { data } = await api.get(URL, { cache: false });
  state = {
    settings: data.settings || {}, settingsUpdatedAt: data.settingsUpdatedAt || null,
    overlays: data.people || {}, runs: data.runs || [], companyState: data.companyState || null, loaded: true,
  };
  return state;
}

function oldPayroll() {
  try { return JSON.parse(localStorage.getItem(OLD_KEY) || 'null'); } catch { return null; }
}

/** Sends payroll details an earlier version left in this browser to the server. What the server already has stays.
 * Returns how many people and months were taken (0 when there was nothing of this firm). */
export async function moveOldPayroll() {
  const old = oldPayroll();
  const people = Object.fromEntries(Object.entries(old?.overlays || {}).filter(([, v]) => v?.configured));
  const runs = old?.runs || [];
  if (!Object.keys(people).length && !runs.length) return 0;
  const settings = old.settings || {};
  if (isOldDefault(settings.pt)) delete settings.pt;
  const { data } = await api.post(`${URL}/import`, { people, runs, settings });
  // Another firm may use the same browser: only what was taken is removed from it.
  const taken = new Set(data.people); const months = new Set(data.runs);
  const left = {
    ...old,
    overlays: Object.fromEntries(Object.entries(old.overlays || {}).filter(([id]) => !taken.has(id))),
    runs: runs.filter((r) => !months.has(`${r.year}-${String(r.month).padStart(2, '0')}`)),
  };
  if (Object.values(left.overlays).some((v) => v?.configured) || left.runs.length) localStorage.setItem(OLD_KEY, JSON.stringify(left));
  else localStorage.removeItem(OLD_KEY);
  return data.people.length + data.runs.length;
}

export function deepMerge(base, override) {
  const out = Array.isArray(base) ? [...base] : { ...base };
  Object.entries(override || {}).forEach(([k, v]) => {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) ? deepMerge(base?.[k] || {}, v) : v;
  });
  return out;
}

/** The firm's settings over the standard ones. Until a state is chosen, professional tax follows the state of the
 * firm's own company (its GST number). */
export function getSettings() {
  const merged = deepMerge(DEFAULT_SETTINGS, read().settings);
  if (!merged.pt.state || isOldDefault(read().settings.pt)) {
    merged.pt = { ...ptForState(stateFromCompany(read().companyState), merged.pt), auto: true };
  }
  return merged;
}

export async function saveSettings(settings) {
  const { auto, ...pt } = settings.pt || {};
  const data = { ...settings, pt };
  const res = await api.put(`${URL}/settings`, { data, base: state.settingsUpdatedAt });
  state = { ...state, settings: data, settingsUpdatedAt: res.data.updatedAt };
  return getSettings();
}

// ── Users bridge ────────────────────────────────────────────────────────

/** The firm's full user roster, straight from the same endpoint People
 * Matrix → Users uses. Never throws — an unreachable backend just yields an
 * empty roster rather than crashing the Payroll page. */
export async function fetchUsers() {
  try {
    const { data } = await api.get('/users');
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

function overlayDefaults() {
  return {
    code: '',
    fatherName: '',
    gender: 'M',
    dol: '', // date of leaving — for the EPFO ECR leaver report; Users has no such field
    pan: '',
    aadhaar: '',
    monthlyTds: 0,
    structure: { basic: 0, da: 0, hra: 0, conveyance: 0, medical: 0, special: 0, otherAllowance: 0 },
    pf: {
      enabled: true, uan: '', memberId: '', epsEligible: true, vpfRate: 0,
      contributeOnActualWages: false, includeSpecialAllowance: false, exitReason: '',
    },
    esi: { enabled: true, ipNumber: '', dispensary: '', disabled: false, continueTillPeriodEnd: false },
    bank: { accountNumber: '', ifsc: '', bankName: '', accountHolder: '' },
    configured: false, // true once someone has actually filled in payroll details for this user
  };
}

function ageFromDob(dob) {
  if (!dob) return null;
  const d = new Date(dob);
  if (Number.isNaN(d.getTime())) return null;
  return Math.floor((Date.now() - d.getTime()) / (365.25 * 24 * 3600 * 1000));
}

/** Merge one backend User with their payroll details into the shape
 * statutory.js / PayrollRun / exports.js already expect. Personal &
 * employment fields (name, dob, doj, department, status) come straight from
 * the user record and are treated as read-only here. */
function mergeUserWithOverlay(user, overlay) {
  const ov = deepMerge(overlayDefaults(), overlay || {});
  const uid_ = user.id || user._id;
  const monthlySalaryOnFile = user.monthly_salary ?? null;

  // If nobody has broken this person's pay down into a Basic/DA/HRA/…
  // structure yet (Payroll → Employees), don't show ₹0 gross wages just
  // because the CTC split hasn't been configured. Fall back to the salary
  // that was already entered for them in Users (People Matrix → Users →
  // Monthly Salary), treated as the Basic component, so "Process payroll"
  // reflects the real, already-known salary immediately. The moment
  // someone does fill in a real structure (`configured: true`), that
  // takes over and this fallback is no longer used.
  const structureIsBlank = !ov.configured && Object.values(ov.structure || {}).every((v) => !Number(v));
  const structure = structureIsBlank && monthlySalaryOnFile
    ? { ...ov.structure, basic: Number(monthlySalaryOnFile) || 0 }
    : ov.structure;

  return {
    id: uid_,
    userId: uid_,
    code: ov.code,
    name: user.full_name || user.email || 'Unnamed user',
    email: user.email || '',
    mobile: user.phone || '',
    fatherName: ov.fatherName,
    gender: ov.configured ? ov.gender : (/^f/i.test(user.gender || '') ? 'F' : ov.gender),
    dob: user.birthday || '',
    doj: user.joining_date || '',
    dol: ov.dol,
    designation: (user.departments || [])[0] || '',
    department: (user.departments || [])[0] || '',
    pan: ov.pan,
    aadhaar: ov.aadhaar,
    age: ageFromDob(user.birthday),
    monthlyTds: ov.monthlyTds,
    status: user.is_active === false ? 'inactive' : 'active',
    structure,
    pf: ov.pf,
    esi: ov.esi,
    bank: { ...ov.bank, accountHolder: ov.bank.accountHolder || user.full_name || '' },
    configured: ov.configured,
    updatedAt: ov.updatedAt || null,
    monthlySalaryOnFile, // shown as a hint when structure isn't filled in yet
    usingSalaryFallback: structureIsBlank && !!monthlySalaryOnFile,
  };
}

/** Full employee roster for Payroll = every active-or-not User, merged with
 * whatever payroll overlay exists for them (blank defaults if none yet). */
export async function listEmployees() {
  const s = read();
  const users = await fetchUsers();
  return users.map((u) => mergeUserWithOverlay(u, s.overlays[u.id || u._id]));
}

/** Users who don't have payroll details filled in yet — this is what
 * "Add employee" now picks from, instead of creating a free-floating record
 * disconnected from Users. */
export async function listUnconfiguredUsers() {
  const s = read();
  const users = await fetchUsers();
  return users.filter((u) => !s.overlays[u.id || u._id]?.configured);
}

export function blankEmployee() {
  return { id: '', ...overlayDefaults() };
}

/** Saves only the payroll-specific fields of an existing user — name/dob/doj/department/status belong to Users.
 * `emp.id` must be a real Users id (see listUnconfiguredUsers). */
export async function upsertEmployee(emp) {
  if (!emp?.id) throw new Error('upsertEmployee requires an existing Users id');
  const { code, fatherName, gender, dol, pan, aadhaar, monthlyTds, structure, pf, esi, bank } = emp;
  const { data } = await api.put(`${URL}/people/${encodeURIComponent(emp.id)}`, {
    data: { code, fatherName, gender, dol, pan, aadhaar, monthlyTds, structure, pf, esi, bank },
    base: emp.updatedAt || null,
  });
  state = { ...state, overlays: { ...state.overlays, [emp.id]: data } };
  return data;
}

/** Clears the payroll details of a user (their Users account is untouched), e.g. to start again. */
export async function removeEmployee(id) {
  await api.delete(`${URL}/people/${encodeURIComponent(id)}`);
  const overlays = { ...state.overlays };
  delete overlays[id];
  state = { ...state, overlays };
}

/** Bulk import matches each sheet row to an existing user by email (primary
 * — Users always has one) then falls back to an exact full-name match, and
 * only ever writes the payroll details of that user. Rows that don't match
 * any existing user are skipped (create the person in Users first) — the
 * counts are returned so the UI can report what happened. */
export async function importEmployees(rows) {
  const s = read();
  const users = await fetchUsers();
  const people = {};
  let matched = 0;
  let skipped = 0;

  rows.forEach((r) => {
    const user =
      (r.email && users.find((u) => (u.email || '').toLowerCase() === String(r.email).trim().toLowerCase())) ||
      (r.name && users.find((u) => (u.full_name || '').trim().toLowerCase() === String(r.name).trim().toLowerCase()));
    if (!user) { skipped += 1; return; }
    const uid_ = user.id || user._id;
    const existing = people[uid_] || s.overlays[uid_] || {};
    people[uid_] = {
      ...existing,
      code: r.code || existing.code || '',
      fatherName: r.fatherName || existing.fatherName || '',
      gender: r.gender || existing.gender || 'M',
      pan: r.pan || existing.pan || '',
      aadhaar: r.aadhaar || existing.aadhaar || '',
      monthlyTds: r.monthlyTds ?? existing.monthlyTds ?? 0,
      structure: { ...existing.structure, ...r.structure },
      pf: { ...existing.pf, ...r.pf },
      esi: { ...existing.esi, ...r.esi },
      bank: { ...existing.bank, ...r.bank },
      configured: true,
    };
    matched += 1;
  });

  if (matched) await api.post(`${URL}/import`, { people, replace: true });
  return { matched, skipped, total: rows.length };
}

// ── Payroll runs ─────────────────────────────────────────────────────────

export function listRuns() {
  return read().runs.slice().sort((a, b) => `${b.year}${String(b.month).padStart(2, '0')}`.localeCompare(`${a.year}${String(a.month).padStart(2, '0')}`));
}

export function getRun(month, year) {
  return read().runs.find((r) => r.month === month && r.year === year) || null;
}

/** Saves a month. Refused when someone else saved that month after it was opened here. */
export async function saveRun(run) {
  const { month, year, status, inputs, lines, summary } = run;
  const { data } = await api.put(`${URL}/runs`, { month, year, status, inputs, lines, summary, base: run.updatedAt || null });
  state = { ...state, runs: [...state.runs.filter((r) => !(r.month === month && r.year === year)), data] };
  return data;
}

export function exportBackup() {
  const { settings, overlays, runs } = read();
  return JSON.stringify({ settings, overlays, runs }, null, 2);
}

export async function importBackup(json) {
  const parsed = typeof json === 'string' ? JSON.parse(json) : json;
  const people = Object.fromEntries(Object.entries(parsed?.overlays || {}).filter(([, v]) => v?.configured));
  const { data } = await api.post(`${URL}/import`, { people, runs: parsed?.runs || [], settings: parsed?.settings || {}, replace: true });
  if (!data.people.length && !data.runs.length && !data.settings) throw new Error('nothing in it');
  return data;
}
