// Share a freshly issued license with the licensee: one message with the license key,
// modules, validity and an activation link that opens the login page on the
// "I have a license" tab with the company and key already filled in.
import React from "react";
import { Copy, Link2, Mail, MessageCircle, Share2 } from "lucide-react";
import { toast } from "sonner";

export function activationLink(companyName, licenseKey) {
  const url = new URL("/login", window.location.origin);
  url.searchParams.set("activate", "1");
  if (companyName) url.searchParams.set("company", companyName);
  if (licenseKey) url.searchParams.set("license", licenseKey);
  return url.toString();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

function formatDate(value) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function licenseMessage(license, moduleLabels = {}) {
  const customer = license.customer || {};
  const company = customer.company_name || license.company_name || license.customer_name || "";
  const contact = license.admin_name || customer.contact_name || "";
  const modules = (license.modules || []).map((m) => moduleLabels[m] || m).join(", ");
  const expires = formatDate(license.expires_at);
  const invoice = license.invoice_no || license.invoice?.invoice_no || "";
  const link = activationLink(company, license.license_key);
  return [
    contact ? `Hello ${String(contact).split(" ")[0]},` : "Hello,",
    "",
    `Your ${company ? `${company} ` : ""}workspace license is ready.`,
    "",
    `License key: ${license.license_key}`,
    company ? `Company name: ${company}` : null,
    modules ? `Modules: ${modules}` : null,
    license.validity_months ? `Validity: ${license.validity_months} months${expires ? ` (until ${expires})` : ""}` : null,
    invoice ? `Tax invoice: ${invoice}` : null,
    "",
    "To activate, open this link, check your company details and create your administrator login:",
    link,
    "",
    "After that, sign in with the email and password you chose.",
  ].filter((line) => line !== null).join("\n");
}

export default function LicenseShareActions({ license, moduleLabels }) {
  if (!license?.license_key) return null;
  const customer = license.customer || {};
  const message = licenseMessage(license, moduleLabels);
  const company = customer.company_name || license.company_name || license.customer_name || "";
  const link = activationLink(company, license.license_key);
  const digits = String(customer.phone || license.phone || "").replace(/\D/g, "");
  const waNumber = digits.length === 10 ? `91${digits}` : digits;
  const email = customer.email || license.email || "";
  const whatsapp = `https://wa.me/${waNumber}?text=${encodeURIComponent(message)}`;
  const mailto = `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent(`Your ${company || "workspace"} license`)}&body=${encodeURIComponent(message)}`;

  const onCopy = async (text, what) => {
    if (await copyText(text)) toast.success(`${what} copied`);
    else toast.error("Could not copy. Please copy it manually.");
  };
  const onShare = async () => {
    try {
      await navigator.share({ title: `${company || "Workspace"} license`, text: message });
    } catch (error) {
      if (error?.name !== "AbortError") onCopy(message, "License details");
    }
  };

  const btn = "inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50";
  return (
    <div className="mt-4 border-t border-slate-100 pt-4">
      <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Share with licensee</p>
      <div className="flex flex-wrap gap-2">
        <a href={whatsapp} target="_blank" rel="noreferrer" className={`${btn} border-emerald-200 text-emerald-700 hover:bg-emerald-50`}>
          <MessageCircle size={14} /> WhatsApp{waNumber ? "" : "…"}
        </a>
        <a href={mailto} className={btn} title={email || "Choose a recipient in your mail app"}><Mail size={14} /> Email</a>
        <button type="button" onClick={() => onCopy(message, "License details")} className={btn}><Copy size={14} /> Copy details</button>
        <button type="button" onClick={() => onCopy(link, "Activation link")} className={btn}><Link2 size={14} /> Copy activation link</button>
        {typeof navigator !== "undefined" && navigator.share && (
          <button type="button" onClick={onShare} className={btn}><Share2 size={14} /> More…</button>
        )}
      </div>
      <p className="mt-2 text-[11px] text-slate-400">
        {waNumber || email ? `Goes to ${[waNumber && `+${waNumber}`, email].filter(Boolean).join(" · ")}. ` : ""}
        The activation link opens the login page with the company and license key filled in.
      </p>
    </div>
  );
}
