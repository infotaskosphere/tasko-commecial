// Commercial licence registry: one card-row per licence, four zones (organisation, licence, billing, status),
// so nothing scrolls sideways at any width. Used by the Customers and Licenses sections of the Master Console.
import React, { useEffect, useMemo, useState } from "react";
import { Check, Copy, Mail, Pause, Pencil, ReceiptText, Search, Trash2, X } from "lucide-react";
import { Panel } from "./consoleKit";

const PAGE = 20;
const DAY = 86400000;
const STATUS = {
  active: { label: "Active", icon: Check, fg: "#15803d", bg: "#f0fdf4", bd: "#86efac", bar: "#16a34a" },
  suspended: { label: "Suspended", icon: Pause, fg: "#b45309", bg: "#fffbeb", bd: "#fcd34d", bar: "#d97706" },
  expired: { label: "Expired", icon: X, fg: "#b91c1c", bg: "#fef2f2", bd: "#fca5a5", bar: "#dc2626" },
  revoked: { label: "Revoked", icon: X, fg: "#b91c1c", bg: "#fef2f2", bd: "#fca5a5", bar: "#dc2626" },
};
const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "active", label: "Active", test: (l) => l.status === "active" },
  { id: "suspended", label: "Suspended", test: (l) => l.status === "suspended" },
  { id: "ended", label: "Expired / revoked", test: (l) => l.status === "expired" || l.status === "revoked" },
];

const initials = (name) =>
  String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase() || "?";

function daysLeft(value) {
  if (!value) return null;
  const t = new Date(value).getTime();
  return Number.isFinite(t) ? Math.ceil((t - Date.now()) / DAY) : null;
}

export default function LicenseRegistry({
  licenses, allLicenses, customerFor, query, onQuery, loading,
  heading, subheading, moduleLabels, selectedFeatureCount, money, formatDate,
  canEditLicense, canDeleteLicensee, onOpen, onEmail, onStatus, onRemove, onCopy,
}) {
  const [filter, setFilter] = useState("all");
  const [moduleFilter, setModuleFilter] = useState("");
  const [page, setPage] = useState(0);

  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.id, (allLicenses || []).filter(f.test).length])), [allLicenses]);
  const moduleOptions = useMemo(() => {
    const seen = new Set();
    (allLicenses || []).forEach((l) => (l.modules || []).forEach((m) => seen.add(m)));
    return [...seen];
  }, [allLicenses]);

  const shown = useMemo(() => {
    const test = FILTERS.find((f) => f.id === filter)?.test || (() => true);
    return (licenses || []).filter((l) => test(l) && (!moduleFilter || (l.modules || []).includes(moduleFilter)));
  }, [licenses, filter, moduleFilter]);

  useEffect(() => { setPage(0); }, [filter, moduleFilter, query]);
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  const current = Math.min(page, pages - 1);
  const rows = shown.slice(current * PAGE, current * PAGE + PAGE);

  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 px-[18px] py-3.5">
        <div>
          <h2 className="text-sm font-extrabold text-slate-900">{heading}</h2>
          <p className="mt-0.5 text-[11px] text-slate-500">{subheading}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-row border border-slate-300" role="group" aria-label="Filter by status">
            {FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                aria-pressed={filter === f.id}
                data-no-save="1"
                onClick={() => setFilter(f.id)}
                className={`flex flex-none items-center gap-1.5 whitespace-nowrap border-r border-slate-300 px-3 py-1.5 text-[11.5px] font-bold last:border-r-0 ${filter === f.id ? "bg-[#0D3B66] text-white" : "bg-white text-slate-600 hover:bg-slate-50"}`}
              >
                {f.label}
                <em className={`px-1.5 text-[10px] not-italic ${filter === f.id ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600"}`}>{counts[f.id]}</em>
              </button>
            ))}
          </div>
          <div className="relative w-56 max-w-full">
            <Search size={14} className="pointer-events-none absolute left-2.5 top-2.5 text-slate-400" />
            <input
              value={query}
              onChange={(e) => onQuery(e.target.value)}
              placeholder="Search company, GSTIN, licence…"
              aria-label="Search licences"
              className="w-full border border-slate-300 py-1.5 pl-8 pr-2 text-xs outline-none focus:border-[#1F6FB2]"
            />
          </div>
          {moduleOptions.length > 0 && (
            <select
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value)}
              aria-label="Filter by module"
              className="border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 outline-none focus:border-[#1F6FB2]"
            >
              <option value="">All modules</option>
              {moduleOptions.map((m) => <option key={m} value={m}>{moduleLabels[m] || m}</option>)}
            </select>
          )}
        </div>
      </div>

      <div className="hidden gap-[18px] border-b border-slate-100 bg-slate-50 px-[18px] py-2 text-[9.5px] font-extrabold uppercase tracking-[0.12em] text-slate-500 min-[1500px]:grid min-[1500px]:grid-cols-[1.9fr_2.1fr_1.45fr_2.6fr]">
        <div>Organisation &amp; Super Admin</div><div>Licence &amp; modules</div><div>Billing</div><div>Status &amp; actions</div>
      </div>

      {rows.map((license) => {
        const customer = customerFor(license);
        const st = STATUS[license.status] || { label: license.status || "Unknown", icon: Pause, fg: "#475569", bg: "#f1f5f9", bd: "#cbd5e1", bar: "#64748b" };
        const StIcon = st.icon;
        const company = license.company_name || customer.company_name || "Unnamed company";
        const admin = license.admin_name || customer.admin_name || license.customer_name || "Unnamed admin";
        const left = daysLeft(license.expires_at);
        const mods = license.modules || [];
        const features = selectedFeatureCount(license);
        const barColor = left === null ? st.bar : left < 0 ? "#dc2626" : left <= 30 ? "#d97706" : "#16a34a";
        return (
          <div
            key={license.id}
            className="relative grid grid-cols-1 gap-4 border-b border-slate-100 px-[18px] py-4 pl-5 hover:bg-[#f8fbff] sm:grid-cols-2 min-[1500px]:grid-cols-[1.9fr_2.1fr_1.45fr_2.6fr] min-[1500px]:gap-[18px]"
          >
            <span aria-hidden="true" className="absolute bottom-0 left-0 top-0 w-[3px]" style={{ background: st.bar }} />

            {/* organisation */}
            <div className="flex min-w-0 gap-3">
              <span className="flex h-10 w-10 flex-none items-center justify-center bg-[#0D3B66] text-[13px] font-black text-white">{initials(company)}</span>
              <div className="min-w-0">
                <button type="button" onClick={() => onOpen(license)} className="block max-w-full truncate text-left text-[13px] font-extrabold text-slate-900 hover:text-[#1F6FB2]" title={company}>
                  {company}
                </button>
                <div className="mt-0.5 break-all font-mono text-[10.5px] text-slate-500">
                  GST: {customer.gstin || "Not provided"} · {license.licensee_uid || customer.licensee_uid || "—"}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-700">
                  <span className="bg-[#0D3B66] px-1.5 py-px text-[8.5px] font-extrabold tracking-[0.08em] text-white">SUPER ADMIN</span>
                  <b className="font-bold">{admin}</b>
                </div>
                <div className="mt-0.5 break-all text-[10.5px] text-slate-500">{customer.email || "No email"}</div>
              </div>
            </div>

            {/* licence */}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => onCopy(license.license_key)}
                  title="Copy licence key"
                  className="inline-flex max-w-full items-center gap-2 border border-slate-300 bg-slate-100 px-2.5 py-1 font-mono text-[11.5px] font-bold text-slate-900 hover:bg-slate-200"
                >
                  <span className="truncate">{license.license_key}</span>
                  <Copy size={12} className="shrink-0 text-slate-500" />
                </button>
                <span className="font-mono text-[10.5px] text-slate-400">{license.license_uid || ""}</span>
              </div>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {mods.slice(0, 4).map((m) => (
                  <span key={m} className="border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700">{moduleLabels[m] || m}</span>
                ))}
                {mods.length > 4 && (
                  <span className="border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-bold text-[#1F6FB2]" title={mods.slice(4).map((m) => moduleLabels[m] || m).join(", ")}>
                    +{mods.length - 4} more
                  </span>
                )}
                <span className="border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-bold text-[#1F6FB2]">{features} features</span>
              </div>
            </div>

            {/* billing */}
            <div className="text-[11px] text-slate-500">
              <div className="mb-1 flex justify-between gap-2 whitespace-nowrap"><span>Monthly</span><b className="font-extrabold text-slate-900">{money(license.monthly_module_price)}</b></div>
              <div className="mb-1 flex justify-between gap-2 whitespace-nowrap"><span>Charged</span><b className="font-extrabold text-slate-900">{money(license.amount_charged)}</b></div>
              <div className="mt-1.5 flex items-center gap-1.5 font-mono text-[10.5px] text-slate-600"><ReceiptText size={12} className="text-slate-400" />{license.invoice_no || "—"}</div>
            </div>

            {/* status + actions */}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span
                  className="inline-flex items-center gap-1.5 border px-2 py-0.5 text-[10.5px] font-extrabold uppercase tracking-[0.06em]"
                  style={{ background: st.bg, color: st.fg, borderColor: st.bd }}
                >
                  <StIcon size={11} strokeWidth={3.2} /> {st.label}
                </span>
                <span className="text-[11px] text-slate-500">
                  {license.expires_at ? <>Valid till <b className="text-slate-800">{formatDate(license.expires_at)}</b></> : "Lifetime licence"}
                </span>
              </div>
              {left !== null && (
                <div className="mt-1.5">
                  <div className="h-1 bg-slate-200"><i className="block h-full" style={{ width: `${Math.max(3, Math.min(100, (left / 365) * 100))}%`, background: barColor }} /></div>
                  <div className="mt-0.5 text-[10px] font-semibold" style={{ color: barColor }}>
                    {left < 0 ? `Expired ${Math.abs(left)} day${Math.abs(left) === 1 ? "" : "s"} ago` : `${left} day${left === 1 ? "" : "s"} left`}
                  </div>
                </div>
              )}
              <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                <button type="button" onClick={() => onOpen(license)} className="inline-flex items-center gap-1.5 border border-[#0D3B66] bg-[#0D3B66] px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-[#092f52]">
                  <Pencil size={11} /> Details
                </button>
                <button
                  type="button"
                  onClick={() => onEmail(license)}
                  title="Configure licensee email &amp; notifications"
                  aria-label="Licensee email settings"
                  className="inline-flex items-center gap-1.5 border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-bold text-slate-700 hover:bg-blue-50 hover:text-[#0D3B66]"
                >
                  <Mail size={12} /> Email
                </button>
                {canEditLicense && (
                  <select
                    aria-label="Change status"
                    value=""
                    onChange={(e) => e.target.value && onStatus(license, e.target.value)}
                    className="border border-slate-300 bg-white px-2 py-1.5 text-[11px] font-bold text-slate-700 outline-none"
                  >
                    <option value="">Status ▾</option>
                    <option value="active">Activate</option>
                    <option value="suspended">Suspend</option>
                    <option value="revoked">Revoke</option>
                  </select>
                )}
                {canDeleteLicensee && (
                  <button type="button" onClick={() => onRemove(license)} title="Remove customer" aria-label="Remove customer" className="border border-red-200 bg-white p-1.5 text-red-600 hover:bg-red-50">
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })}

      {!rows.length && (
        <div className="p-10 text-center text-xs text-slate-400">
          {loading ? "Loading commercial platform records…" : "No licenses found matching your filters."}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 bg-slate-50 px-[18px] py-2.5 text-[11px] text-slate-500">
        <span>Showing {rows.length} of {shown.length} licenses{shown.length !== (allLicenses || []).length ? ` (${(allLicenses || []).length} in total)` : ""}</span>
        <span className="flex items-center gap-2">
          <button type="button" data-no-save="1" disabled={current === 0} onClick={() => setPage(current - 1)} className="border border-slate-300 bg-white px-2.5 py-1 font-bold disabled:opacity-40">Previous</button>
          <span>Page {current + 1} of {pages}</span>
          <button type="button" data-no-save="1" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} className="border border-slate-300 bg-white px-2.5 py-1 font-bold disabled:opacity-40">Next</button>
        </span>
      </div>
    </Panel>
  );
}
