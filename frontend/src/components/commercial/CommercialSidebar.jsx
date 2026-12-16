import React from "react";
import {
  LayoutDashboard, Users, KeyRound, Layers, CreditCard,
  Globe, Sparkles, Activity, ShieldAlert, HeartPulse,
  ShieldCheck, Mail, FileText, Send, Lock, ClipboardCheck, CheckCircle2, AlertTriangle
} from "lucide-react";

export const SECTIONS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard, category: "core" },
  { id: "customers", label: "Customers", icon: Users, category: "core" },
  { id: "licenses", label: "Licenses", icon: KeyRound, category: "core" },
  { id: "onboarding-approval", label: "Onboarding Approval", icon: ClipboardCheck, category: "core" },
  { id: "plans", label: "Plans & Tiers", icon: CreditCard, category: "core" },
  { id: "modules", label: "Modules & Access", icon: Layers, category: "core" },

  { id: "website", label: "Website & Domains", icon: Globe, category: "experience" },
  { id: "aiweave", label: "AIWeave & Omni", icon: Sparkles, category: "experience" },

  { id: "email-config", label: "Email Settings", icon: Mail, category: "communication" },
  { id: "email-templates", label: "Email Templates", icon: FileText, category: "communication" },
  { id: "email-logs", label: "Delivery Logs", icon: Send, category: "communication" },
  { id: "auth-recovery", label: "Account Recovery", icon: Lock, category: "communication" },

  { id: "analytics", label: "Usage & Telemetry", icon: Activity, category: "operations" },
  { id: "audit", label: "Activity Audit", icon: ShieldAlert, category: "operations" },
  { id: "health", label: "System Health", icon: HeartPulse, category: "operations" },
];

const GROUPS = [
  { id: "core", title: "Core SaaS Management" },
  { id: "experience", title: "Customer Experience" },
  { id: "communication", title: "Email & Auth Security" },
  { id: "operations", title: "Operations & Health" },
];
const TAGS = {
  website: { label: "Studio", cls: "bg-blue-50 text-[#1F6FB2]" },
  aiweave: { label: "Omni", cls: "bg-purple-50 text-purple-700" },
};

export default function CommercialSidebar({ currentTab, setTab, stats, health }) {
  const services = Array.isArray(health?.services) ? health.services : [];
  const healthy = services.filter((s) => String(s.status).toLowerCase() === "healthy").length;
  const allGood = services.length > 0 && healthy === services.length;
  const countFor = (id) => (id === "customers" ? stats?.customers : id === "licenses" ? stats?.active : 0);

  return (
    <aside className="flex min-h-screen w-full shrink-0 flex-col border-r border-slate-200 bg-white lg:w-64">
      <div className="flex items-center gap-3 border-b border-slate-100 p-[18px]">
        <div className="flex h-10 w-10 items-center justify-center bg-[#0D3B66] text-[15px] font-black tracking-wider text-white shadow-[inset_0_-3px_0_#1F6FB2]">TS</div>
        <div>
          <div className="text-[10px] font-extrabold uppercase tracking-[0.12em] text-[#1F6FB2]">Master Console</div>
          <div className="text-sm font-black leading-tight text-slate-900">Commercial Control</div>
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-3">
        {GROUPS.map((group) => (
          <div key={group.id}>
            <div className="flex items-center gap-2 px-2.5 pb-1.5 text-[9.5px] font-extrabold uppercase tracking-[0.14em] text-slate-400">
              <span>{group.title}</span><span className="h-px flex-1 bg-slate-200" />
            </div>
            <nav>
              {SECTIONS.filter((s) => s.category === group.id).map((item) => {
                const Icon = item.icon;
                const active = currentTab === item.id;
                const count = countFor(item.id);
                const tag = TAGS[item.id];
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-no-save="1"
                    onClick={() => setTab(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`mb-0.5 flex w-full items-center justify-between gap-2 border-l-[3px] px-2.5 py-2.5 text-left text-xs font-semibold transition ${
                      active ? "border-l-blue-400 bg-[#0D3B66] text-white" : "border-l-transparent text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Icon size={16} className={active ? "shrink-0 text-white" : "shrink-0 text-slate-400"} />
                      <span className="whitespace-nowrap">{item.label}</span>
                    </span>
                    {count ? (
                      <span className={`min-w-[20px] shrink-0 px-1.5 text-center text-[10px] font-extrabold ${
                        active ? "bg-white/20 text-white" : item.id === "licenses" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600"
                      }`}>{count}</span>
                    ) : tag ? (
                      <span className={`shrink-0 px-1.5 py-px text-[9px] font-extrabold ${active ? "bg-white/20 text-white" : tag.cls}`}>{tag.label}</span>
                    ) : null}
                  </button>
                );
              })}
            </nav>
          </div>
        ))}
      </div>

      {services.length > 0 && (
        <div className={`m-3 flex items-start gap-2.5 border p-3 ${allGood ? "border-emerald-200 bg-emerald-50" : "border-amber-200 bg-amber-50"}`}>
          {allGood ? <CheckCircle2 size={16} className="mt-px text-emerald-600" /> : <AlertTriangle size={16} className="mt-px text-amber-600" />}
          <div>
            <b className={`block text-[11.5px] ${allGood ? "text-emerald-700" : "text-amber-700"}`}>{allGood ? "All systems operational" : "Some services need attention"}</b>
            <span className="text-[10.5px] text-slate-500">{healthy} of {services.length} services healthy</span>
          </div>
        </div>
      )}

      <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/60 px-4 py-3">
        <span className="flex items-center gap-2 text-xs text-slate-600"><ShieldCheck size={16} className="text-emerald-600" /><span className="font-semibold">Platform Owner</span></span>
        <span className="text-[10px] font-bold text-slate-400">v2.4.0</span>
      </div>
    </aside>
  );
}
