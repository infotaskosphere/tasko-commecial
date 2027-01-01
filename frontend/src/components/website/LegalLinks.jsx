import React from "react";
import { Link } from "react-router-dom";
import { LEGAL_LINKS } from "@/legal/pages";

/** Terms · Privacy · Refunds · Support, for the foot of a public page. */
export default function LegalLinks({ className = "" }) {
  return (
    <nav aria-label="Terms and policies" className={`flex flex-wrap items-center gap-x-4 gap-y-1 ${className}`}>
      {LEGAL_LINKS.map((l) => <Link key={l.key} to={l.path} className="underline-offset-2 hover:text-slate-800 hover:underline">{l.label}</Link>)}
    </nav>
  );
}
