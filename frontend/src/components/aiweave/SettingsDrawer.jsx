import React, { useEffect } from "react";
import { createPortal } from "react-dom";
import { Loader2, Upload, X } from "lucide-react";
import { PROVIDERS } from "@/lib/aiweaveConstants";
import { ACCEPTED, MAX_DOCS, Bubble, fmt, pname } from "./shared";

/** What the last real test of an account found; "healthy" without a test would only be a guess. */
function AccountsTab({ accounts, canTest, testing, onTest }) {
  const state = (a) => {
    if (a.enabled === false) return ["Switched off", "bg-slate-100 text-slate-600"];
    if (!a.check) return ["Not tested yet", "bg-slate-100 text-slate-600"];
    return a.check.ok ? ["Working", "bg-emerald-50 text-emerald-700"] : ["Not working", "bg-red-50 text-red-700"];
  };
  const when = (at) => new Date(at).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  const working = accounts.filter((a) => a.check?.ok).length;
  const tested = accounts.filter((a) => a.check).length;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Platform AI Accounts</h2>
          <p className="mt-1 text-xs text-slate-500">Keys are stored only on the server. {tested ? `${working} of ${tested} tested accounts gave a real answer.` : "No account has been tested with a real message yet."}</p>
        </div>
        {canTest && (
          <button type="button" onClick={onTest} disabled={testing || !accounts.length} className="flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">
            {testing && <Loader2 size={15} className="animate-spin" />}{testing ? "Testing, up to a minute or two…" : "Test all accounts"}
          </button>
        )}
      </div>
      <div className="space-y-2">
        {accounts.map((a) => {
          const [label, tone] = state(a);
          return (
            <div key={a.id} className="rounded-xl border p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <b className="text-sm">{a.name}</b>
                  <div className="text-xs text-slate-500">{pname(a.provider)} · {a.maskedIdentity || "server-managed credential"}</div>
                </div>
                <Bubble tone={tone}>{label}</Bubble>
              </div>
              {a.check && (
                <div className="mt-2 text-xs text-slate-600">
                  {a.check.ok ? `Answered with ${a.check.model} in ${(a.check.latencyMs / 1000).toFixed(1)} s` : a.check.reason}
                  <span className="text-slate-400"> · tested {when(a.check.at)}</span>
                </div>
              )}
              {!!a.retiredModels?.length && <div className="mt-1 text-xs text-slate-400">Retired models no longer tried: {a.retiredModels.join(", ")}</div>}
            </div>
          );
        })}
        {!accounts.length && <div className="rounded-xl border border-dashed p-8 text-center text-sm text-slate-500">No platform AI providers are currently enabled.</div>}
      </div>
    </div>
  );
}

/**
 * Provider, model, routing, history and document-workspace panels.
 * Provider credentials and routing are managed by the platform operator, so
 * everything here except the document workspace and the account test is read-only.
 */
export default function SettingsDrawer({
  settings, setSettings, tab, setTab, providers, accounts, models, routing, provider,
  modelSearch, setModelSearch, auditSearch, setAuditSearch, visibleModels, visibleExec,
  docFiles, setDocFiles, docQuestion, setDocQuestion, docAnswer, docBusy, docRef, analyzeDocs, askDocs,
  canTest, testing, onTest,
}) {
  useEffect(() => {
    if (!settings) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setSettings(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [settings, setSettings]);
  if (!settings) return null;
  // Portalled to <body>: inside the page wrapper (which is transformed) a
  // fixed panel was positioned under the app header, hiding its close button.
  return createPortal(<div className="fixed inset-0 z-[300] flex bg-slate-900/30" onMouseDown={(e)=>{ if (e.target === e.currentTarget) setSettings(false); }} role="dialog" aria-modal="true" aria-label="AIWeave settings"><div className="ml-auto flex h-full w-full max-w-5xl flex-col bg-white shadow-2xl"><div className="flex items-center justify-between border-b px-5 py-4"><div><b>AIWeave Settings</b><div className="text-xs text-slate-500">Platform-managed providers, models, routing, audit and documents</div></div><button type="button" onClick={()=>setSettings(false)} aria-label="Close" title="Close (Esc)" className="flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50"><X size={16}/>Close</button></div><div className="flex min-h-0 flex-1"><nav className="hidden w-48 shrink-0 border-r bg-slate-50 p-3 sm:block">{[["providers","Providers"],["accounts","Accounts"],["models","Models"],["routing","Routing"],["audit","Audit"],["documents","Documents"]].map(x=><button key={x[0]} onClick={()=>setTab(x[0])} className={`mb-1 w-full rounded-lg px-3 py-2 text-left text-sm ${tab===x[0]?"bg-white font-semibold shadow-sm":""}`}>{x[1]}</button>)}</nav><div className="min-w-0 flex-1 overflow-y-auto p-4 sm:p-6">
      {tab==="providers"&&<div><div className="mb-4"><h2 className="text-lg font-semibold">AI Providers</h2><p className="mt-1 text-xs text-slate-500">AI providers are configured centrally by the software operator. Customer users only sign in with their Taskosphere account; they never enter provider API keys here.</p></div><div className="mb-4 rounded-xl border border-blue-100 bg-blue-50 p-4 text-xs text-blue-800"><b>Platform-managed AI infrastructure</b><div className="mt-1">OpenAI, Gemini, Claude, Grok and other enabled providers are supplied from the backend environment and can be used automatically according to the platform routing policy.</div></div><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{PROVIDERS.map(p=>{const x=providers.find(y=>y.id===p.id);return <div key={p.id} className="rounded-xl border p-4"><div className="flex justify-between"><b className="text-sm">{p.name}</b><span className={x?.healthyCount?"text-emerald-600":"text-slate-300"}>●</span></div><div className="mt-1 text-[11px] text-slate-500">{x?.connectedCount||0} available · {x?.healthyCount||0} healthy</div><div className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">Managed by platform administrator</div></div>})}</div></div>}
      {tab==="accounts"&&<AccountsTab accounts={accounts} canTest={canTest} testing={testing} onTest={onTest} />}
      {tab==="models"&&<div><div className="mb-4 flex items-center justify-between"><h2 className="text-lg font-semibold">Model Registry</h2><input value={modelSearch} onChange={e=>setModelSearch(e.target.value)} placeholder="Search models" className="rounded-lg border px-3 py-2 text-xs"/></div><div className="space-y-2">{visibleModels.map(m=><div key={m.provider+m.id} className="flex flex-wrap justify-between gap-2 rounded-xl border p-3"><div><b className="text-sm">{m.name}</b><div className="text-xs text-slate-500">{pname(m.provider)} · {m.availability||"catalog"}</div></div><div className="flex flex-wrap gap-1">{(m.capabilities||[]).slice(0,6).map(c=><Bubble key={c} tone="bg-slate-100 text-slate-500">{c}</Bubble>)}</div></div>)}</div></div>}
      {tab==="routing"&&<div><h2 className="mb-2 text-lg font-semibold">AIWeave Routing</h2><p className="mb-4 text-xs text-slate-500">Routing is controlled by the platform administrator. Customer users cannot change provider credentials or routing policies.</p><div className="grid gap-4 md:grid-cols-2"><div className="rounded-xl border p-4"><span className="text-xs text-slate-500">Strategy</span><b className="mt-1 block text-sm">{routing?.strategy||"PRIORITY"}</b></div><div className="rounded-xl border p-4"><span className="text-xs text-slate-500">Cost policy</span><b className="mt-1 block text-sm">{routing?.costPolicy||"FREE_FIRST"}</b></div><div className="rounded-xl border p-4"><span className="text-xs text-slate-500">Maximum attempts</span><b className="mt-1 block text-sm">{routing?.maxTotalAttempts||5}</b></div><div className="rounded-xl border p-4"><span className="text-xs text-slate-500">Automatic fallback</span><b className="mt-1 block text-sm">{routing?.retryOnRateLimit?"Enabled":"Disabled"}</b></div></div></div>}
      {tab==="audit"&&<div><div className="mb-4 flex items-center justify-between"><h2 className="text-lg font-semibold">Execution History</h2><input value={auditSearch} onChange={e=>setAuditSearch(e.target.value)} placeholder="Search" className="rounded-lg border px-3 py-2 text-xs"/></div><div className="space-y-2">{visibleExec.map(e=><div key={e.execution_id||e.id} className="rounded-xl border p-4"><div className="flex justify-between"><div><b className="text-sm">{e.modelName||e.model}</b><div className="text-xs text-slate-500">{e.providerName} · {e.accountName}</div></div><Bubble tone="bg-emerald-50 text-emerald-700">{e.status}</Bubble></div><p className="mt-2 text-xs text-slate-500">{e.prompt}</p>{e.fallbackTrail?.length?<p className="mt-1 text-[11px] text-amber-700">Fallbacks: {e.fallbackTrail.map(x=>x.provider).join(" → ")}</p>:null}<p className="mt-1 text-[10px] text-slate-400">{fmt(e.timestamp)}</p></div>)}</div></div>}
      {tab==="documents"&&<div><h2 className="mb-4 text-lg font-semibold">Document Workspace</h2><input ref={docRef} type="file" multiple accept={ACCEPTED} className="hidden" onChange={e=>setDocFiles(Array.from(e.target.files||[]).slice(0,MAX_DOCS))}/><button onClick={()=>docRef.current?.click()} className="w-full rounded-2xl border border-dashed p-8 text-center hover:bg-slate-50"><Upload className="mx-auto mb-2 text-slate-400"/><b className="text-sm">Upload documents</b><div className="text-xs text-slate-500">PDF, Excel, CSV and images</div></button>{docFiles.length>0&&<div className="mt-3">{docFiles.map((f,i)=><div key={i} className="flex justify-between bg-slate-50 p-2 text-xs">{f.name}<button onClick={()=>setDocFiles(x=>x.filter((_,n)=>n!==i))}><X size={14}/></button></div>)}<button disabled={docBusy} onClick={analyzeDocs} className="mt-2 rounded-lg bg-[#0D3B66] px-3 py-2 text-xs text-white">{docBusy?"Analysing...":"Analyse documents"}</button></div>}<div className="mt-6 rounded-xl border p-4"><b className="text-sm">Ask document memory</b><textarea value={docQuestion} onChange={e=>setDocQuestion(e.target.value)} rows={3} className="mt-2 w-full rounded-lg border p-2 text-sm"/><button onClick={askDocs} disabled={docBusy} className="mt-2 rounded-lg border px-3 py-2 text-xs">Ask AIWeave</button>{docAnswer&&<div className="mt-4 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 text-sm">{docAnswer}</div>}</div></div>}
    </div></div></div></div>, document.body);
}
