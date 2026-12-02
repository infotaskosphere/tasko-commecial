// One department list for the whole app (Admin → Departments).
//
// Every department has two codes, because records store departments in two ways:
//   code     – uppercase tag on staff, due dates, the password vault and the helpdesk ("IT")
//   task_key – lowercase category on tasks, to-dos, client and lead tasks ("income_tax")
//
// Pickers show only active departments (plus whatever value the record already has);
// labels resolve archived ones too, so old records keep a readable name.
import { useEffect, useMemo, useSyncExternalStore } from "react";
import api from "@/lib/api";

export const BUILTIN_DEPARTMENTS = [
  { code: "GST", task_key: "gst", name: "GST", full_name: "GST", color: "#1E3A8A", bg: "#EFF6FF" },
  { code: "IT", task_key: "income_tax", name: "IT", full_name: "Income Tax", color: "#374151", bg: "#F9FAFB" },
  { code: "ACC", task_key: "accounts", name: "ACC", full_name: "Accounts", color: "#065F46", bg: "#ECFDF5" },
  { code: "TDS", task_key: "tds", name: "TDS", full_name: "TDS", color: "#1F2937", bg: "#F9FAFB" },
  { code: "ROC", task_key: "roc", name: "ROC", full_name: "ROC", color: "#7C2D12", bg: "#FFF7ED" },
  { code: "TM", task_key: "trademark", name: "TM", full_name: "Trademark", color: "#0F766E", bg: "#F0FDFA" },
  { code: "MSME", task_key: "msme_smadhan", name: "MSME", full_name: "MSME Smadhan", color: "#92400E", bg: "#FFFBEB" },
  { code: "FEMA", task_key: "fema", name: "FEMA", full_name: "FEMA", color: "#334155", bg: "#F8FAFC" },
  { code: "DSC", task_key: "dsc", name: "DSC", full_name: "DSC", color: "#3F3F46", bg: "#FAFAFA" },
  { code: "OTHER", task_key: "other", name: "OTHER", full_name: "Other", color: "#475569", bg: "#F8FAFC" },
].map((d, i) => ({ ...d, builtin: true, is_active: true, sort_order: i, id: `builtin-${d.code.toLowerCase()}` }));

const FALLBACK = { color: "#475569", bg: "#F8FAFC" };
const STALE_MS = 60_000;

let state = { departments: BUILTIN_DEPARTMENTS, loaded: false, loading: false, error: null };
let fetchedAt = 0;
let fetchedFor = null;
let inflight = null;
const listeners = new Set();

function currentToken() {
  try {
    return sessionStorage.getItem("token") || localStorage.getItem("token") || "";
  } catch {
    return "";
  }
}

function emit(next) {
  state = { ...state, ...next };
  listeners.forEach((fn) => fn());
}

export function refreshDepartments({ force = false } = {}) {
  const token = currentToken();
  const fresh = fetchedFor === token && Date.now() - fetchedAt < STALE_MS;
  if (!force && fresh && state.loaded) return Promise.resolve(state.departments);
  if (inflight && !force) return inflight;
  emit({ loading: true });
  inflight = api
    .get("/departments", { params: { include_archived: true } })
    .then((res) => {
      const rows = Array.isArray(res?.data?.departments) ? res.data.departments : null;
      fetchedAt = Date.now();
      fetchedFor = token;
      emit({ departments: rows && rows.length ? rows : BUILTIN_DEPARTMENTS, loaded: true, loading: false, error: null });
      return state.departments;
    })
    .catch((error) => {
      // Keep the built-in list so pickers keep working if the API is unreachable.
      emit({ loading: false, error });
      return state.departments;
    })
    .finally(() => { inflight = null; });
  return inflight;
}

/** Replace the cached list after an admin change, so every open screen updates at once. */
export function setDepartmentsCache(rows) {
  fetchedAt = Date.now();
  fetchedFor = currentToken();
  emit({ departments: rows, loaded: true, loading: false, error: null });
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function snapshot() {
  return state;
}

export function useDepartments() {
  const snap = useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => { refreshDepartments(); }, []);
  return useMemo(() => buildHelpers(snap.departments, snap), [snap]);
}

export function buildHelpers(all, snap = {}) {
  const active = all.filter((d) => d.is_active !== false);
  const byCode = new Map(all.map((d) => [String(d.code).toUpperCase(), d]));
  const byKey = new Map(all.map((d) => [String(d.task_key).toLowerCase(), d]));
  const find = (value) => {
    if (value == null || value === "") return null;
    const s = String(value);
    return byCode.get(s.toUpperCase()) || byKey.get(s.toLowerCase()) || null;
  };
  // Keep a record's current (possibly archived or unknown) value selectable.
  const withValues = (list, selected, toOption) => {
    const values = (Array.isArray(selected) ? selected : [selected]).filter((v) => v != null && v !== "");
    const out = [...list];
    values.forEach((v) => {
      if (out.some((o) => String(o.value).toLowerCase() === String(v).toLowerCase())) return;
      const d = find(v);
      out.push(d ? { ...toOption(d), archived: d.is_active === false } : { value: v, label: String(v), full: String(v), ...FALLBACK, archived: false, unknown: true });
    });
    return out;
  };
  const staffOption = (d) => ({ value: d.code, label: d.name, full: d.full_name || d.name, color: d.color || FALLBACK.color, bg: d.bg || FALLBACK.bg });
  const taskOption = (d) => ({ value: d.task_key, label: String(d.full_name || d.name || "").toUpperCase(), full: d.full_name || d.name, color: d.color || FALLBACK.color, bg: d.bg || FALLBACK.bg });
  const staffOptions = active.map(staffOption);
  const taskOptions = active.map(taskOption);
  return {
    all,
    active,
    loaded: !!snap.loaded,
    loading: !!snap.loading,
    find,
    /** Uppercase codes of active departments: ["GST", "IT", …]. */
    codes: active.map((d) => d.code),
    /** [{value: code, label, full, color, bg}] for staff / due dates / vault / helpdesk. */
    staffOptions,
    /** [{value: task_key, label, full, color, bg}] for tasks / to-dos / client & lead tasks. */
    taskOptions,
    staffOptionsWith: (selected) => withValues(staffOptions, selected, staffOption),
    taskOptionsWith: (selected) => withValues(taskOptions, selected, taskOption),
    /** Short name for a code or task key ("IT"); unknown values come back unchanged. */
    label: (value) => find(value)?.name || (value ?? ""),
    /** Long name for a code or task key ("Income Tax"). */
    fullLabel: (value) => { const d = find(value); return d ? d.full_name || d.name : (value ?? ""); },
    style: (value) => { const d = find(value); return { color: d?.color || FALLBACK.color, bg: d?.bg || FALLBACK.bg }; },
    toCode: (value) => find(value)?.code || value,
    toTaskKey: (value) => find(value)?.task_key || value,
  };
}

let memo = { state: null, helpers: null };
/** Helpers for the current list, for module-level render helpers. The page component
 *  must call useDepartments() so it re-renders (and fetches) when the list changes. */
export function currentDepartments() {
  if (!state.loaded && !state.loading && !inflight && typeof queueMicrotask === "function") {
    queueMicrotask(() => { refreshDepartments(); });
  }
  if (memo.state !== state) memo = { state, helpers: buildHelpers(state.departments, state) };
  return memo.helpers;
}
