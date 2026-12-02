// "Share onboarding link": copy / WhatsApp / email / QR for the public application form,
// optionally pre-filled for one client.
import React, { useEffect, useMemo, useState } from "react";
import { Check, Copy, Download, ExternalLink, Link2, Mail, MessageCircle, QrCode, UserPlus, X } from "lucide-react";
import { toast } from "sonner";

const BASE_PATH = "/onboard";

function buildLink(fields) {
  const url = new URL(BASE_PATH, window.location.origin);
  Object.entries(fields).forEach(([k, v]) => { if (String(v || "").trim()) url.searchParams.set(k, String(v).trim()); });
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

export default function OnboardingLinkShare() {
  const [personal, setPersonal] = useState(false);
  const [who, setWho] = useState({ company: "", name: "", email: "", mobile: "" });
  const [copied, setCopied] = useState(false);
  const [qr, setQr] = useState("");
  const [showQr, setShowQr] = useState(false);

  const link = useMemo(() => buildLink(personal ? who : {}), [personal, who]);
  const greeting = who.name ? `Hello ${who.name.split(" ")[0]},` : "Hello,";
  const message = `${greeting}\n\nPlease fill in this short form to set up your workspace with us (about 3 minutes):\n${link}\n\nWe will review it and get back to you with your login.`;

  useEffect(() => {
    if (!showQr) return undefined;
    let alive = true;
    import("qrcode").then(({ default: QR }) => QR.toDataURL(link, { margin: 1, width: 480, color: { dark: "#102f62", light: "#ffffff" } }))
      .then((url) => { if (alive) setQr(url); })
      .catch(() => { if (alive) setQr(""); });
    return () => { alive = false; };
  }, [link, showQr]);

  const onCopy = async (text, what = "Link") => {
    if (await copyText(text)) {
      setCopied(true);
      toast.success(`${what} copied`);
      window.setTimeout(() => setCopied(false), 1800);
    } else {
      toast.error("Could not copy. Select the link and copy it manually.");
    }
  };

  const phone = who.mobile.replace(/\D/g, "");
  const waNumber = phone.length === 10 ? `91${phone}` : phone;
  const whatsapp = `https://wa.me/${personal && waNumber ? waNumber : ""}?text=${encodeURIComponent(message)}`;
  const mailto = `mailto:${personal ? encodeURIComponent(who.email) : ""}?subject=${encodeURIComponent("Set up your workspace")}&body=${encodeURIComponent(message)}`;

  const btn = "inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50";
  const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100";

  return (
    <div className="rounded-2xl border border-blue-100 bg-gradient-to-br from-blue-50/70 via-white to-emerald-50/50 p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-blue-600 p-2.5 text-white"><Link2 size={18} /></div>
          <div>
            <p className="text-sm font-bold text-slate-900">Share onboarding link</p>
            <p className="text-xs text-slate-500">Send this to a new client. Their application appears below as <b>Pending</b> for your approval.</p>
          </div>
        </div>
        <button type="button" onClick={() => setPersonal((v) => !v)} className={`${btn} ${personal ? "border-blue-300 bg-blue-50 text-blue-700" : ""}`}>
          {personal ? <X size={14} /> : <UserPlus size={14} />}{personal ? "General link" : "Pre-fill for a client"}
        </button>
      </div>

      {personal && (
        <div className="mt-4 grid gap-2 sm:grid-cols-4">
          <input className={field} placeholder="Company name" value={who.company} onChange={(e) => setWho({ ...who, company: e.target.value })} />
          <input className={field} placeholder="Contact name" value={who.name} onChange={(e) => setWho({ ...who, name: e.target.value })} />
          <input className={field} type="email" placeholder="Email" value={who.email} onChange={(e) => setWho({ ...who, email: e.target.value })} />
          <input className={field} type="tel" placeholder="Mobile (for WhatsApp)" value={who.mobile} onChange={(e) => setWho({ ...who, mobile: e.target.value })} />
        </div>
      )}

      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <div className="flex min-w-0 flex-1 items-center rounded-lg border border-slate-200 bg-white">
          <input readOnly value={link} onFocus={(e) => e.target.select()} aria-label="Onboarding link"
            className="min-w-0 flex-1 bg-transparent px-3 py-2 font-mono text-xs text-slate-700 outline-none" />
          <button type="button" onClick={() => onCopy(link)} className="m-1 inline-flex shrink-0 items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-blue-700">
            {copied ? <Check size={14} /> : <Copy size={14} />}{copied ? "Copied" : "Copy link"}
          </button>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <a href={whatsapp} target="_blank" rel="noreferrer" className={`${btn} border-emerald-200 text-emerald-700 hover:bg-emerald-50`}><MessageCircle size={14} /> WhatsApp</a>
        <a href={mailto} className={btn}><Mail size={14} /> Email</a>
        <button type="button" onClick={() => onCopy(message, "Message")} className={btn}><Copy size={14} /> Copy message</button>
        <button type="button" onClick={() => setShowQr((v) => !v)} className={`${btn} ${showQr ? "border-blue-300 bg-blue-50 text-blue-700" : ""}`}><QrCode size={14} /> QR code</button>
        <a href={link} target="_blank" rel="noreferrer" className={btn}><ExternalLink size={14} /> Open form</a>
      </div>

      {showQr && (
        <div className="mt-4 flex flex-wrap items-center gap-4 rounded-xl border border-slate-200 bg-white p-4">
          {qr ? <img src={qr} alt="QR code for the onboarding link" className="h-36 w-36" /> : <div className="h-36 w-36 animate-pulse rounded-lg bg-slate-100" />}
          <div className="text-xs text-slate-600">
            <p className="font-semibold text-slate-800">Scan to apply</p>
            <p className="mt-1 max-w-xs">Put it on a visiting card, brochure or your office desk. Scanning opens the same form.</p>
            {qr && <a href={qr} download={`onboarding-qr${personal && who.company ? `-${who.company.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}` : ""}.png`} className={`${btn} mt-3`}><Download size={14} /> Download PNG</a>}
          </div>
        </div>
      )}
    </div>
  );
}
