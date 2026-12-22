// "Download" in the website's header: the OneNexa software for Windows and Mac, and the mobile app.
// The links can be changed without a code change through VITE_DOWNLOAD_WINDOWS_URL / _MAC_URL / _MOBILE_URL.
import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, Download, Monitor, Smartphone, Apple } from "lucide-react";

const RELEASES = "https://github.com/infotaskosphere/onenexa_Offline-Software/releases/latest/download";
const env = (typeof import.meta !== "undefined" && import.meta.env) || {};

export const DOWNLOADS = [
  { key: "windows", label: "Download for Windows", note: "Windows 10 or 11", Icon: Monitor,
    href: env.VITE_DOWNLOAD_WINDOWS_URL || `${RELEASES}/OneNexaSetup.exe` },
  { key: "mac", label: "Download for Mac", note: "macOS 12 or newer, Apple chip or Intel", Icon: Apple,
    href: env.VITE_DOWNLOAD_MAC_URL || `${RELEASES}/OneNexa-mac.dmg` },
  { key: "mobile", label: "Download for Mobile", note: env.VITE_DOWNLOAD_MOBILE_URL ? "Android and iPhone" : "Coming soon", Icon: Smartphone,
    href: env.VITE_DOWNLOAD_MOBILE_URL || "" },
];

export default function DownloadMenu({ inert = false, className = "" }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  return (
    <div ref={box} className={`relative ${className}`}>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={(e) => { if (inert) { e.preventDefault(); return; } setOpen((v) => !v); }}
        className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950"
      >
        Download <ChevronDown size={14} className={`transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 top-full z-50 mt-2 w-72 overflow-hidden rounded-xl border border-slate-200 bg-white p-1.5 shadow-[0_18px_40px_rgba(15,23,42,.14)]">
          {DOWNLOADS.map(({ key, label, note, Icon, href }) => {
            const body = (
              <>
                <span className="flex h-9 w-9 flex-none items-center justify-center rounded-lg bg-slate-100 text-[#102A56]"><Icon size={17} /></span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold text-slate-900">{label}</span>
                  <span className="block text-xs text-slate-500">{note}</span>
                </span>
                {href ? <Download size={15} className="ml-auto flex-none text-slate-400" /> : null}
              </>
            );
            return href ? (
              <a key={key} role="menuitem" href={href} rel="noopener" onClick={() => setOpen(false)}
                className="flex items-center gap-3 rounded-lg px-2.5 py-2 hover:bg-slate-50">{body}</a>
            ) : (
              <span key={key} role="menuitem" aria-disabled="true" className="flex cursor-default items-center gap-3 rounded-lg px-2.5 py-2 opacity-60">{body}</span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
