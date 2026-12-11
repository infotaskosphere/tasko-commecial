// "Request a demo" form on the ONENEXA front page. Sends the details to the ONENEXA team by email.
import React, { useState } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import api from "@/lib/api";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

const FIELDS = [
  { key: "name", label: "Full name", placeholder: "e.g. Rahul Shah", type: "text", autoComplete: "name" },
  { key: "company", label: "Company name", placeholder: "e.g. Shah & Associates", type: "text", autoComplete: "organization" },
  { key: "email", label: "Email", placeholder: "you@company.com", type: "email", autoComplete: "email" },
  { key: "mobile", label: "Mobile number", placeholder: "+91 98765 43210", type: "tel", autoComplete: "tel" },
];
const EMPTY = { name: "", company: "", email: "", mobile: "", website: "" };

export default function RequestDemo({ open, onOpenChange }) {
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const valid = form.name.trim().length > 1 && form.company.trim().length > 1 && /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(form.email.trim()) && form.mobile.replace(/\D/g, "").length >= 8;

  const close = (o) => { onOpenChange(o); if (!o) setTimeout(() => { setDone(false); setError(""); setForm(EMPTY); }, 250); };
  const submit = async (e) => {
    e.preventDefault();
    if (!valid || busy) return;
    setBusy(true); setError("");
    try {
      await api.post("/public/demo-request", form);
      setDone(true);
    } catch (err) {
      const d = err?.response?.data?.detail;
      setError(typeof d === "string" ? d : "We could not send your request. Please try again in a moment.");
    } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-md rounded-none sm:rounded-none p-0 overflow-hidden !flex flex-col max-h-[94dvh] gap-0" data-testid="request-demo-dialog">
        <DialogTitle className="sr-only">Request a demo</DialogTitle>
        <DialogDescription className="sr-only">Share your details and the ONENEXA team will get in touch.</DialogDescription>
        <div className="shrink-0 bg-gradient-to-br from-[#0d3b66] to-[#1769ff] px-6 py-5 pr-14 text-white">
          <p className="text-[10px] font-bold uppercase tracking-[0.22em] text-white/75">ONENEXA</p>
          <h2 className="mt-1 text-xl font-extrabold">Request a demo</h2>
          {!done && <p className="mt-1 text-[13px] text-white/85">Tell us who you are and we will get in touch.</p>}
        </div>
        {done ? (
          <div className="flex-1 overflow-y-auto px-6 py-9 text-center">
            <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center border-2 border-emerald-600 text-emerald-600"><CheckCircle2 size={30} /></div>
            <p className="text-lg font-extrabold text-slate-900">Thank you, {form.name.trim().split(" ")[0]}</p>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">Your request has reached the ONENEXA team. We will contact you on the email or mobile number you gave.</p>
            <button type="button" onClick={() => close(false)} className="mt-6 w-full border border-slate-300 px-4 py-2.5 text-sm font-bold text-slate-800 hover:bg-slate-50">Close</button>
          </div>
        ) : (
          <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col">
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              {FIELDS.map((f) => (
                <label key={f.key} className="block">
                  <span className="mb-1.5 block text-[11px] font-extrabold uppercase tracking-[0.12em] text-slate-600">{f.label}</span>
                  <Input type={f.type} value={form[f.key]} onChange={set(f.key)} placeholder={f.placeholder} autoComplete={f.autoComplete} required
                    maxLength={f.key === "company" ? 160 : 120} className="h-11 rounded-none" data-testid={`demo-${f.key}`} />
                </label>
              ))}
              {/* hidden from people; bots tend to fill it */}
              <input type="text" tabIndex={-1} autoComplete="off" aria-hidden="true" value={form.website} onChange={set("website")} className="absolute -left-[9999px] h-0 w-0 opacity-0" />
              <p className="text-[12px] text-slate-500">We will only use these details to arrange your demo.</p>
              {error && <p role="alert" className="border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-700">{error}</p>}
            </div>
            <div className="shrink-0 border-t border-slate-200 bg-slate-50 px-6 py-4">
              <button type="submit" disabled={!valid || busy} data-testid="demo-submit"
                className="flex w-full items-center justify-center gap-2 bg-[#1769ff] px-4 py-3 text-sm font-bold text-white transition hover:bg-[#0f57e0] disabled:cursor-not-allowed disabled:opacity-50">
                {busy ? <Loader2 size={16} className="animate-spin" /> : "✓ Send request"}
              </button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
