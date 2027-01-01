// The public Terms, Privacy, Refund and Support pages. Their words are in src/legal.
import React, { useEffect } from "react";
import { Link } from "react-router-dom";
import { LEGAL_LINKS, LEGAL_PAGES } from "@/legal/pages";
import { DETAILS, fill } from "@/legal/details";

const COLUMNS = { 2: "tablet:grid-cols-2", 3: "tablet:grid-cols-[2fr_3fr_3fr]" };
const idOf = (heading) => heading.toLowerCase().replace(/[^a-z0-9]+/g, "-");

/** The text with the business details in it; one that is still to be filled in is highlighted. */
function Words({ children }) {
  return fill(children).split(/(\[[^\]]+\])/).map((part, i) =>
    (part.startsWith("[") ? <mark key={i} className="bg-amber-200 px-1 text-slate-900">{part}</mark> : part));
}

function Section({ section }) {
  const { h, p = [], list = [], table, after = [] } = section;
  const [head, ...rows] = table || [];
  return (
    <section id={idOf(h)} className="scroll-mt-6 border-t border-slate-200 pt-7">
      <h2 className="text-lg font-bold text-[#102f62]">{h}</h2>
      <div className="mt-3 space-y-3 text-[15px] leading-7 text-slate-700">
        {p.map((x) => <p key={x}><Words>{x}</Words></p>)}
        {list.length > 0 && <ul className="list-disc space-y-1.5 pl-5 marker:text-[#1769ff]">{list.map((x) => <li key={x}><Words>{x}</Words></li>)}</ul>}
        {table && (
          // plain rows, not a <table>: the app's own table styling keeps every cell on one line
          <div role="table" className="border border-slate-200 text-sm leading-6">
            <div role="row" className={`hidden bg-slate-100 font-semibold text-slate-800 tablet:grid ${COLUMNS[head.length]}`}>{head.map((c) => <div key={c} role="columnheader" className="px-3 py-2">{c}</div>)}</div>
            {rows.map((r) => (
              <div key={r[0]} role="row" className={`border-t border-slate-200 py-2 first:border-t-0 tablet:grid tablet:py-0 ${COLUMNS[head.length]}`}>
                {r.map((c, i) => <div key={i} role="cell" className={`px-3 tablet:py-2 ${i ? "" : "font-semibold text-slate-800"}`}><Words>{c}</Words></div>)}
              </div>
            ))}
          </div>
        )}
        {after.map((x) => <p key={x}><Words>{x}</Words></p>)}
      </div>
    </section>
  );
}

export default function LegalPage({ page }) {
  const { title, lead, sections } = LEGAL_PAGES[page];
  useEffect(() => {
    document.title = `${title} | OneNexa`;
    window.scrollTo(0, 0);
  }, [title]);

  return (
    <div className="min-h-screen bg-white text-slate-800">
      <div className="border-b border-slate-200">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4">
          <Link to="/" aria-label="OneNexa home"><img src="/onenexa-logo.png" alt="OneNexa" className="h-9 w-auto object-contain" /></Link>
          <Link to="/login" className="border border-[#102f62] px-4 py-2 text-xs font-bold text-[#102f62] hover:bg-slate-50">Sign in</Link>
        </div>
      </div>
      <div className="bg-gradient-to-r from-[#0D3B66] to-[#1F6FB2] text-white">
        <div className="mx-auto max-w-6xl px-5 py-9">
          <h1 className="text-2xl font-bold text-white tablet:text-3xl">{title}</h1>
          <p className="mt-2 max-w-2xl text-[15px] leading-7 text-blue-50"><Words>{lead}</Words></p>
          {page !== "support" && <p className="mt-3 text-xs text-blue-100">In force from <Words>{DETAILS.effective}</Words></p>}
        </div>
      </div>
      <nav aria-label="Policies" className="border-b border-slate-200 bg-slate-50">
        <div className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-5">
          {LEGAL_LINKS.map((l) => (
            <Link key={l.key} to={l.path} aria-current={l.key === page ? "page" : undefined}
              className={`border-b-2 px-3 py-3 text-sm font-semibold ${l.key === page ? "border-[#1769ff] text-[#102f62]" : "border-transparent text-slate-500 hover:text-slate-800"}`}>{l.label}</Link>
          ))}
        </div>
      </nav>
      <div className="mx-auto grid max-w-6xl gap-10 px-5 py-9 lg:grid-cols-[230px_minmax(0,1fr)]">
        <nav aria-label="On this page" className="hidden self-start text-sm lg:sticky lg:top-6 lg:block">
          <p className="mb-2 font-bold text-slate-800">On this page</p>
          <ul className="space-y-1.5">{sections.map((s) => <li key={s.h}><a href={`#${idOf(s.h)}`} className="text-slate-500 hover:text-[#1769ff]">{s.h}</a></li>)}</ul>
        </nav>
        <div className="max-w-3xl space-y-8 [&>section:first-child]:border-t-0 [&>section:first-child]:pt-0">
          {sections.map((s) => <Section key={s.h} section={s} />)}
        </div>
      </div>
      <div className="border-t border-slate-200 py-6 text-center text-xs text-slate-500">© 2027 OneNexa. All rights reserved.</div>
    </div>
  );
}
