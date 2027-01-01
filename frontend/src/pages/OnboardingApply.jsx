// Public onboarding application (the link shared from Commercial Console → Onboarding Approval).
// Creates a pending application only; the platform owner reviews and issues the licence.
import React, { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Building2, CheckCircle2, ClipboardCheck, Loader2, MapPin, ShieldCheck, UserRound } from "lucide-react";
import api from "@/lib/api";
import { getPublicWebsiteConfig } from "@/lib/websiteApi";
import { lighter } from "@/lib/lightImage";

const CONSTITUTIONS = ["Proprietorship", "Partnership firm", "LLP", "Private Limited Company", "Public Limited Company", "One Person Company", "Trust / Society / Section 8", "HUF", "Other"];
const BUSINESS_TYPES = ["CA / CS / CMA firm", "Consultancy / professional services", "Trading", "Manufacturing", "IT / software", "Services", "Other"];
const STATES = ["Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"];
const APPS = [
  { id: "taskosphere", label: "Task Management" }, { id: "finix", label: "Finix (accounting)" },
  { id: "compliance", label: "CompliGenie (compliance)" }, { id: "records", label: "ClientSync (client records)" },
  { id: "proposals", label: "LeadSense (leads & proposals)" }, { id: "people_matrix", label: "People Matrix (HR & payroll)" },
  { id: "aiweave", label: "AIWeave (AI tools)" }, { id: "engagex", label: "EngageX (WhatsApp & email)" },
  { id: "meetrix", label: "Meetrix (meetings & voice typing)" },
];
const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const STEPS = [
  { key: "business", label: "Business", icon: Building2 },
  { key: "address", label: "Address", icon: MapPin },
  { key: "contact", label: "Contact", icon: UserRound },
  { key: "needs", label: "Requirements", icon: ClipboardCheck },
];

const EMPTY = {
  legal_name: "", trade_name: "", constitution: "", pan: "", gstin: "", business_type: "", business_description: "",
  address: "", city: "", state: "", pin: "", website: "",
  contact_name: "", designation: "", email: "", mobile: "", alternate_contact: "",
  user_count: "5", client_count: "", modules: [], go_live_date: "", notes: "", declaration: false, company_fax: "",
};

function validate(step, f) {
  const e = {};
  const need = (k, msg) => { if (!String(f[k] || "").trim()) e[k] = msg; };
  if (step === 0) {
    need("legal_name", "Enter the registered name of the business.");
    need("constitution", "Choose the type of entity.");
    if (!PAN_RE.test(String(f.pan || "").trim().toUpperCase())) e.pan = "Enter a valid PAN (e.g. ABCDE1234F).";
    if (f.gstin && !GSTIN_RE.test(f.gstin.trim().toUpperCase())) e.gstin = "Enter a valid GSTIN or leave it empty.";
    need("business_type", "Choose what the business does.");
    if (String(f.business_description || "").trim().length < 3) e.business_description = "Tell us briefly what the business does.";
  }
  if (step === 1) {
    if (String(f.address || "").trim().length < 5) e.address = "Enter the full address.";
    need("city", "Enter the city.");
    need("state", "Choose the state.");
    if (!/^[0-9]{6}$/.test(String(f.pin || "").trim())) e.pin = "Enter a 6-digit PIN code.";
  }
  if (step === 2) {
    need("contact_name", "Enter the contact person's name.");
    need("designation", "Enter their designation.");
    if (!EMAIL_RE.test(String(f.email || "").trim())) e.email = "Enter a valid email address.";
    if (String(f.mobile || "").replace(/\D/g, "").length < 10) e.mobile = "Enter a 10-digit mobile number.";
  }
  if (step === 3) {
    const n = Number(f.user_count);
    if (!Number.isFinite(n) || n < 1) e.user_count = "Enter how many people will use the software.";
    if (!f.declaration) e.declaration = "Please confirm the declaration.";
  }
  return e;
}

function Field({ label, error, hint, required, children }) {
  return (
    <label className="block">
      <span className="text-xs font-bold text-slate-700">{label}{required && <span className="text-rose-500"> *</span>}</span>
      <div className="mt-1">{children}</div>
      {error ? <span className="mt-1 block text-[11px] font-semibold text-rose-600">{error}</span> : hint ? <span className="mt-1 block text-[11px] text-slate-400">{hint}</span> : null}
    </label>
  );
}

const input = (bad) => `w-full rounded-xl border px-3.5 py-2.5 text-sm outline-none transition focus:ring-2 ${bad ? "border-rose-300 focus:border-rose-400 focus:ring-rose-100" : "border-slate-200 focus:border-[#1769ff] focus:ring-blue-100"}`;

export default function OnboardingApply() {
  const [params] = useSearchParams();
  const [brand, setBrand] = useState({ name: "ONENEXA", logo: "/onenexa-logo.png" });
  const [form, setForm] = useState(() => ({
    ...EMPTY,
    legal_name: params.get("company") || "",
    contact_name: params.get("name") || "",
    email: params.get("email") || "",
    mobile: params.get("mobile") || "",
    plan: params.get("plan") || "",
  }));
  const [step, setStep] = useState(0);
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [done, setDone] = useState(null);

  useEffect(() => {
    document.title = "Apply for your workspace";
    getPublicWebsiteConfig().then((c) => {
      if (c) setBrand({ name: c.site_name || "ONENEXA", logo: c.logo_url || "/onenexa-logo.png" });
    }).catch(() => {});
  }, []);

  const set = (k) => (e) => {
    const v = e?.target ? (e.target.type === "checkbox" ? e.target.checked : e.target.value) : e;
    setForm((f) => ({ ...f, [k]: v }));
    if (errors[k]) setErrors((x) => ({ ...x, [k]: undefined }));
  };
  const toggleApp = (id) => setForm((f) => ({ ...f, modules: f.modules.includes(id) ? f.modules.filter((m) => m !== id) : [...f.modules, id] }));

  const next = () => {
    const e = validate(step, form);
    setErrors(e);
    if (Object.keys(e).length) return;
    setStep((s) => Math.min(s + 1, STEPS.length - 1));
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const submit = async (ev) => {
    ev.preventDefault();
    if (step < STEPS.length - 1) { next(); return; } // Enter key on an earlier step moves on
    const e = validate(3, form);
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    setFailure("");
    try {
      const payload = {
        ...form,
        source: "web_form",
        pan: form.pan.trim().toUpperCase(),
        gstin: form.gstin.trim().toUpperCase() || null,
        user_count: Number(form.user_count),
        mobile: form.mobile.trim(),
        email: form.email.trim().toLowerCase(),
        trade_name: form.trade_name || null, website: form.website || null, alternate_contact: form.alternate_contact || null,
        client_count: form.client_count || null, go_live_date: form.go_live_date || null,
        notes: [form.plan ? `Plan of interest: ${form.plan}` : null, form.notes].filter(Boolean).join("\n") || null,
        country: "India",
      };
      const { data } = await api.post("/commercial-console/onboarding/submissions", payload, { _silent: true });
      setDone(data);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      const res = err?.response;
      const d = res?.data?.detail;
      if (res?.status === 409) setFailure(`${d?.message || "An application already exists for these details."}${d?.application_id ? ` Reference: ${d.application_id}` : ""}`);
      else if (res?.status === 429) setFailure("Too many attempts from this device. Please wait a minute and try again.");
      else if (res?.status === 422 && Array.isArray(d)) setFailure(d.map((x) => String(x.msg || "").replace(/^Value error, /, "")).filter(Boolean).join(" · ") || "Please check the details and try again.");
      else setFailure((typeof d === "string" && d) || "Could not send the application. Please check your connection and try again.");
    } finally {
      setBusy(false);
    }
  };

  const progress = useMemo(() => ((step + 1) / STEPS.length) * 100, [step]);

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-white to-blue-50/60">
      <header className="border-b border-slate-200/70 bg-white/80 backdrop-blur">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-5 py-4">
          <img src={lighter(brand.logo)} alt={brand.name} className="h-10 w-auto max-w-[180px] object-contain" />
          <Link to="/login" className="text-xs font-semibold text-slate-500 hover:text-slate-800">Already a customer? Sign in</Link>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-5 py-8">
        {done ? (
          <div className="rounded-3xl border border-emerald-200 bg-white p-8 text-center shadow-sm">
            <CheckCircle2 className="mx-auto h-14 w-14 text-emerald-500" />
            <h1 className="mt-4 text-2xl font-black text-slate-900">Application received</h1>
            <p className="mx-auto mt-2 max-w-md text-sm text-slate-600">Thank you. Our team will review your details and contact you at <b>{form.email}</b> to set up your workspace.</p>
            {done.application_id && (
              <p className="mt-5 inline-block rounded-xl bg-slate-100 px-4 py-2 font-mono text-sm font-bold text-slate-800">Reference: {done.application_id}</p>
            )}
          </div>
        ) : (
          <>
            <p className="text-[11px] font-bold uppercase tracking-[.22em] text-[#1769ff]">Workspace application</p>
            <h1 className="mt-2 text-3xl font-black tracking-tight text-slate-900">Get started with {brand.name}</h1>
            <p className="mt-2 text-sm text-slate-600">Takes about 3 minutes. We review every application and set up your workspace after approval.</p>
            {form.plan && (
              <div className="mt-3 inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-800">
                Selected plan: {form.plan}
                <button type="button" title="Remove" onClick={() => setForm((f) => ({ ...f, plan: "" }))} className="text-blue-500 hover:text-blue-800">×</button>
              </div>
            )}

            <div className="mt-6 flex items-center gap-2">
              {STEPS.map((s, i) => {
                const Icon = s.icon;
                const state = i < step ? "done" : i === step ? "now" : "next";
                return (
                  <button key={s.key} type="button" disabled={i > step} onClick={() => i < step && setStep(i)}
                    className={`flex items-center justify-center gap-1.5 whitespace-nowrap rounded-xl px-2 py-2 text-[11px] font-bold transition sm:text-xs ${state === "now" ? "flex-[3] tablet:flex-1" : "flex-1"} ${state === "now" ? "bg-[#102f62] text-white" : state === "done" ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100" : "bg-slate-100 text-slate-400"}`}>
                    {state === "done" ? <CheckCircle2 size={14} /> : <Icon size={14} />}<span className={state === "now" ? "inline" : "hidden tablet:inline"}>{s.label}</span>
                  </button>
                );
              })}
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-slate-200"><div className="h-full bg-[#1769ff] transition-all" style={{ width: `${progress}%` }} /></div>

            <form onSubmit={submit} noValidate className="mt-6 space-y-4 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
              {/* Hidden from people; bots fill it. */}
              <input type="text" name="company_fax" tabIndex={-1} autoComplete="off" value={form.company_fax} onChange={set("company_fax")}
                className="absolute -left-[9999px] h-0 w-0 opacity-0" aria-hidden="true" />

              {step === 0 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="sm:col-span-2"><Field label="Registered business name" required error={errors.legal_name}><input className={input(errors.legal_name)} value={form.legal_name} onChange={set("legal_name")} autoComplete="organization" /></Field></div>
                  <Field label="Trade / brand name" hint="If different from the registered name"><input className={input()} value={form.trade_name} onChange={set("trade_name")} /></Field>
                  <Field label="Type of entity" required error={errors.constitution}>
                    <select className={input(errors.constitution)} value={form.constitution} onChange={set("constitution")}><option value="">Choose…</option>{CONSTITUTIONS.map((c) => <option key={c}>{c}</option>)}</select>
                  </Field>
                  <Field label="PAN" required error={errors.pan}><input className={`${input(errors.pan)} uppercase`} maxLength={10} value={form.pan} onChange={set("pan")} placeholder="ABCDE1234F" /></Field>
                  <Field label="GSTIN" error={errors.gstin} hint="Optional"><input className={`${input(errors.gstin)} uppercase`} maxLength={15} value={form.gstin} onChange={set("gstin")} placeholder="24ABCDE1234F1Z5" /></Field>
                  <div className="sm:col-span-2"><Field label="What does the business do?" required error={errors.business_type}>
                    <select className={input(errors.business_type)} value={form.business_type} onChange={set("business_type")}><option value="">Choose…</option>{BUSINESS_TYPES.map((c) => <option key={c}>{c}</option>)}</select>
                  </Field></div>
                  <div className="sm:col-span-2"><Field label="Short description" required error={errors.business_description}><textarea rows={3} className={input(errors.business_description)} value={form.business_description} onChange={set("business_description")} placeholder="e.g. CA firm with 3 partners handling GST, audit and ROC work for 200 clients" /></Field></div>
                </div>
              )}

              {step === 1 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="sm:col-span-2"><Field label="Address" required error={errors.address}><textarea rows={3} className={input(errors.address)} value={form.address} onChange={set("address")} autoComplete="street-address" /></Field></div>
                  <Field label="City" required error={errors.city}><input className={input(errors.city)} value={form.city} onChange={set("city")} autoComplete="address-level2" /></Field>
                  <Field label="State" required error={errors.state}>
                    <select className={input(errors.state)} value={form.state} onChange={set("state")}><option value="">Choose…</option>{STATES.map((c) => <option key={c}>{c}</option>)}</select>
                  </Field>
                  <Field label="PIN code" required error={errors.pin}><input className={input(errors.pin)} inputMode="numeric" maxLength={6} value={form.pin} onChange={set("pin")} autoComplete="postal-code" /></Field>
                  <Field label="Website" hint="Optional"><input className={input()} value={form.website} onChange={set("website")} placeholder="www.example.com" /></Field>
                </div>
              )}

              {step === 2 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Contact person" required error={errors.contact_name}><input className={input(errors.contact_name)} value={form.contact_name} onChange={set("contact_name")} autoComplete="name" /></Field>
                  <Field label="Designation" required error={errors.designation}><input className={input(errors.designation)} value={form.designation} onChange={set("designation")} placeholder="Partner, Director, Owner…" /></Field>
                  <Field label="Email" required error={errors.email} hint="Your workspace login will be sent here"><input type="email" className={input(errors.email)} value={form.email} onChange={set("email")} autoComplete="email" /></Field>
                  <Field label="Mobile" required error={errors.mobile}><input type="tel" className={input(errors.mobile)} value={form.mobile} onChange={set("mobile")} autoComplete="tel" placeholder="98765 43210" /></Field>
                  <div className="sm:col-span-2"><Field label="Alternate contact" hint="Optional: another person or number"><input className={input()} value={form.alternate_contact} onChange={set("alternate_contact")} /></Field></div>
                </div>
              )}

              {step === 3 && (
                <div className="space-y-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="How many people will use it?" required error={errors.user_count}><input type="number" min={1} className={input(errors.user_count)} value={form.user_count} onChange={set("user_count")} /></Field>
                    <Field label="How many clients do you handle?" hint="Optional"><input className={input()} value={form.client_count} onChange={set("client_count")} placeholder="e.g. 200" /></Field>
                  </div>
                  <div>
                    <span className="text-xs font-bold text-slate-700">Which apps are you interested in?</span>
                    <span className="ml-1 text-[11px] text-slate-400">Optional; we'll confirm with you</span>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2">
                      {APPS.map((a) => (
                        <label key={a.id} className={`flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-2 text-sm transition ${form.modules.includes(a.id) ? "border-[#1769ff] bg-blue-50 text-[#102f62]" : "border-slate-200 text-slate-600 hover:border-slate-300"}`}>
                          <input type="checkbox" className="h-4 w-4 shrink-0 accent-[#1769ff]" checked={form.modules.includes(a.id)} onChange={() => toggleApp(a.id)} />{a.label}
                        </label>
                      ))}
                    </div>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="When would you like to start?" hint="Optional"><input type="date" className={input()} value={form.go_live_date} onChange={set("go_live_date")} /></Field>
                  </div>
                  <Field label="Anything else we should know?" hint="Optional"><textarea rows={3} className={input()} value={form.notes} onChange={set("notes")} /></Field>
                  <label className={`flex items-start gap-2.5 rounded-xl border p-3 text-xs leading-relaxed ${errors.declaration ? "border-rose-300 bg-rose-50" : "border-slate-200 bg-slate-50"} text-slate-600`}>
                    <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0 accent-[#1769ff]" checked={form.declaration} onChange={set("declaration")} />
                    <span>I confirm these details are correct and I am authorised to apply on behalf of this business. I understand the workspace is set up only after approval. I accept the <Link to="/terms" target="_blank" className="font-semibold text-[#1769ff] underline">Terms of Service</Link> and have read the <Link to="/privacy" target="_blank" className="font-semibold text-[#1769ff] underline">Privacy Policy</Link>.</span>
                  </label>
                  {errors.declaration && <p className="text-[11px] font-semibold text-rose-600">{errors.declaration}</p>}
                </div>
              )}

              {failure && <p className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{failure}</p>}

              <div className="flex items-center justify-between gap-3 pt-2">
                {step > 0 ? (
                  <button type="button" onClick={() => setStep((s) => s - 1)} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-bold text-slate-600 hover:bg-slate-50"><ArrowLeft size={16} /> Back</button>
                ) : <span />}
                {/* keys: without them Continue becomes Submit during the same click, and the form is sent at once */}
                {step < STEPS.length - 1 ? (
                  <button key="next" type="button" onClick={next} className="inline-flex items-center gap-1.5 rounded-xl bg-[#102f62] px-5 py-2.5 text-sm font-bold text-white hover:bg-[#0c2550]">Continue <ArrowRight size={16} /></button>
                ) : (
                  <button key="send" type="submit" disabled={busy} className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-emerald-700 disabled:opacity-60">
                    {busy ? <Loader2 size={16} className="animate-spin" /> : <CheckCircle2 size={16} />} Submit application
                  </button>
                )}
              </div>
            </form>
            <p className="mt-4 flex items-center justify-center gap-1.5 text-[11px] text-slate-400"><ShieldCheck size={13} /> Your details are used only to review your application and set up your workspace.</p>
          </>
        )}
      </main>
    </div>
  );
}
