import React, { useMemo } from "react";
import { AlertTriangle, ArrowUpRight, CheckCircle2, ClipboardCheck, Globe, KeyRound, Mail } from "lucide-react";
import { Link } from "react-router-dom";
import { Panel } from "./consoleKit";

const MODULE_TILES = [
  { id: "taskosphere", name: "Taskosphere", desc: "Core tasks, visits, attendance, actions" },
  { id: "finix", name: "Finix Accounting", desc: "Ledgers, invoices, vouchers, GST sync" },
  { id: "aiweave", name: "AIWeave", desc: "Universal Omni route, reader, multi-model" },
  { id: "compliance", name: "CompliGenie", desc: "GST reconciliation, ROC, trademark, salary" },
  { id: "records", name: "ClientSync", desc: "Client vault, DSC register, secure docs" },
  { id: "proposals", name: "LeadSense", desc: "CRM leads, quotations, discussions" },
  { id: "people_matrix", name: "People Matrix", desc: "Payroll, HR, staff directory, leaves" },
  { id: "website_studio", name: "Website Studio", desc: "Visual no-code site builder & branding" },
];
const DAY = 86400000;

// The Overview page. The banner and the figure strip above it live in MasterConsole; this is the body.
export default function OverviewTab({ health, licenses = [], onNavigate, onOpenCreateLicense }) {
  const services = Array.isArray(health?.services) ? health.services : [];

  // Needs attention: built only from real licences and service health, never placeholders.
  const attention = useMemo(() => {
    const items = [];
    const now = Date.now();
    licenses.forEach((l) => {
      const name = l.company_name || l.customer_name || "A licence";
      const left = l.expires_at ? Math.ceil((new Date(l.expires_at).getTime() - now) / DAY) : null;
      if (l.status === "active" && left !== null && left >= 0 && left <= 30) items.push({ tone: "amber", text: `${name}: licence expires in ${left} day${left === 1 ? "" : "s"}`, go: "licenses" });
      else if (l.status === "expired" || (l.status === "active" && left !== null && left < 0)) items.push({ tone: "red", text: `${name}: licence has expired`, go: "licenses" });
      else if (l.status === "suspended") items.push({ tone: "amber", text: `${name}: licence is suspended`, go: "licenses" });
    });
    services.filter((s) => String(s.status).toLowerCase() !== "healthy").forEach((s) => items.push({ tone: "red", text: `${s.name}: ${s.status}`, go: "health" }));
    return items;
  }, [licenses, services]);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1.9fr_1fr]">
        <Panel
          title="Core SaaS Modules in Production"
          subtitle="Modular entitlement boundaries governed centrally."
          action={<button type="button" onClick={() => onNavigate("modules")} className="text-xs font-bold text-[#1F6FB2] hover:underline">Manage Catalog →</button>}
        >
          <div className="grid grid-cols-1 gap-3 p-[18px] sm:grid-cols-2 2xl:grid-cols-3">
            {MODULE_TILES.map((m) => (
              <div key={m.id} className="flex gap-3 border border-slate-200 bg-slate-50/60 p-3">
                <span className="flex h-[34px] w-[34px] flex-none items-center justify-center bg-[#0D3B66] text-sm font-black text-white">{m.name[0]}</span>
                <span className="min-w-0">
                  <b className="block text-xs font-extrabold text-slate-900">{m.name}</b>
                  <span className="mt-0.5 block text-[10.5px] leading-snug text-slate-500">{m.desc}</span>
                  <em className="mt-1.5 inline-flex items-center gap-1 text-[10px] font-extrabold not-italic text-emerald-700"><CheckCircle2 size={11} strokeWidth={3} /> Available</em>
                </span>
              </div>
            ))}
          </div>
        </Panel>

        <div className="space-y-5">
          <Panel title="Needs attention" subtitle="From your licences and services">
            <div className="px-[18px] pb-3.5 pt-1.5">
              {attention.length === 0 && (
                <div className="flex items-center gap-2 py-3 text-xs font-bold text-emerald-700"><CheckCircle2 size={14} /> Nothing needs attention right now</div>
              )}
              {attention.slice(0, 6).map((a, i) => (
                <button key={i} type="button" onClick={() => onNavigate(a.go)} className="flex w-full items-center justify-between gap-3 border-b border-slate-100 py-2.5 text-left text-xs text-slate-700 last:border-0 hover:text-[#0D3B66]">
                  <span className="flex items-start gap-2"><AlertTriangle size={14} className={`mt-px shrink-0 ${a.tone === "red" ? "text-red-600" : "text-amber-600"}`} />{a.text}</span>
                  <ArrowUpRight size={13} className="shrink-0 text-slate-300" />
                </button>
              ))}
              {attention.length > 6 && <div className="pt-2 text-[11px] text-slate-500">and {attention.length - 6} more in Licenses</div>}
            </div>
          </Panel>

          <Panel
            title="Service status"
            action={<button type="button" onClick={() => onNavigate("health")} className="text-xs font-bold text-[#1F6FB2] hover:underline">Diagnostics →</button>}
          >
            <div className="px-[18px] pb-3 pt-1">
              {services.length === 0 && <p className="py-3 text-xs text-slate-500">Open System Health to run the diagnostics.</p>}
              {services.map((s, i) => {
                const ok = String(s.status).toLowerCase() === "healthy";
                return (
                  <div key={i} className="flex items-center justify-between border-b border-slate-100 py-2.5 text-xs text-slate-700 last:border-0">
                    <span>{s.name}</span>
                    <span className={`inline-flex items-center gap-1.5 text-[11px] font-extrabold ${ok ? "text-emerald-700" : "text-amber-600"}`}>
                      <span className={`h-1.5 w-1.5 ${ok ? "bg-emerald-500" : "bg-amber-500"}`} />{s.status}
                    </span>
                  </div>
                );
              })}
            </div>
          </Panel>

          <Panel title="Quick actions">
            <div className="flex flex-col gap-2 p-[18px]">
              <button type="button" onClick={onOpenCreateLicense} className="flex items-center justify-between border border-[#0D3B66] bg-[#0D3B66] px-3 py-2.5 text-xs font-bold text-white hover:bg-[#092f52]"><span className="flex items-center gap-2"><KeyRound size={14} /> Issue a licence</span><ArrowUpRight size={14} /></button>
              <button type="button" onClick={() => onNavigate("onboarding-approval")} className="flex items-center justify-between border border-slate-300 bg-white px-3 py-2.5 text-xs font-bold text-slate-700 hover:bg-slate-50"><span className="flex items-center gap-2"><ClipboardCheck size={14} /> Review onboarding approvals</span><ArrowUpRight size={14} /></button>
              <button type="button" onClick={() => onNavigate("email-config")} className="flex items-center justify-between border border-slate-300 bg-white px-3 py-2.5 text-xs font-bold text-slate-700 hover:bg-slate-50"><span className="flex items-center gap-2"><Mail size={14} /> Email settings</span><ArrowUpRight size={14} /></button>
              <Link to="/master-console/website" className="flex items-center justify-between border border-slate-300 bg-white px-3 py-2.5 text-xs font-bold text-slate-700 hover:bg-slate-50"><span className="flex items-center gap-2"><Globe size={14} /> Open Website Studio</span><ArrowUpRight size={14} /></Link>
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
