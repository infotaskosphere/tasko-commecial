import React, { useState } from "react";
import { KeyRound, Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Bubble, pname } from "./shared";

/** Where to get each kind of key; the office pastes it here once. */
const OFFICE_PROVIDERS = [
  ["gemini", "Google Gemini", "aistudio.google.com"],
  ["groq", "Groq", "console.groq.com"],
  ["openrouter", "OpenRouter", "openrouter.ai"],
  ["openai", "OpenAI (ChatGPT)", "platform.openai.com"],
  ["claude", "Anthropic (Claude)", "console.anthropic.com"],
  ["mistral", "Mistral", "console.mistral.ai"],
  ["deepseek", "DeepSeek", "platform.deepseek.com"],
];

function OwnKeys({ hasOwn, onAdd }) {
  const [providerId, setProvider] = useState("gemini");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const site = OFFICE_PROVIDERS.find((p) => p[0] === providerId)?.[2];
  const add = async (e) => {
    e.preventDefault();
    if (!key.trim()) return;
    setBusy(true);
    try {
      if (await onAdd({ providerId, credentialSecret: key.trim() })) setKey("");
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={add} className="mb-5 rounded-xl border border-blue-200 bg-blue-50/60 p-4">
      <b className="flex items-center gap-2 text-sm"><KeyRound size={15} />Your office's own AI key</b>
      <p className="mt-1 text-xs text-slate-600">
        {hasOwn
          ? "AIWeave and AI Search are using only your office's keys. Remove them all to go back to the shared keys."
          : "Add a key and AIWeave and AI Search will use only your office's keys, not the shared ones."}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <select value={providerId} onChange={(e) => setProvider(e.target.value)} aria-label="Provider" className="rounded-lg border bg-white px-3 py-2 text-sm">
          {OFFICE_PROVIDERS.map((p) => <option key={p[0]} value={p[0]}>{p[1]}</option>)}
        </select>
        <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="new-password" spellCheck={false}
          placeholder="Paste the API key" aria-label="API key" className="min-w-0 flex-1 rounded-lg border bg-white px-3 py-2 text-sm" />
        <button type="submit" disabled={busy || !key.trim()} className="flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">
          {busy && <Loader2 size={15} className="animate-spin" />}{busy ? "Checking…" : "Add key"}
        </button>
      </div>
      <p className="mt-2 text-xs text-slate-500">Get the key from {site}. It is stored encrypted and is not shown again.</p>
      <p className="mt-2 text-xs text-amber-800">
        For client papers use a paid (billing switched on) key. On Google's free Gemini tier, what you send may be used to
        improve Google's products and read by its reviewers.
      </p>
    </form>
  );
}

/** What the last real test of an account found; "healthy" without a test would only be a guess. */
export default function AccountsTab({ accounts, canTest, testing, onTest, onAdd, onRemove }) {
  const hasOwn = accounts.some((a) => a.ownKey && a.enabled !== false);
  const state = (a) => {
    if (a.enabled === false) return ["Switched off", "bg-slate-100 text-slate-600"];
    if (hasOwn && !a.ownKey) return ["Not used", "bg-slate-100 text-slate-500"];
    if (!a.check) return ["Not tested yet", "bg-slate-100 text-slate-600"];
    return a.check.ok ? ["Working", "bg-emerald-50 text-emerald-700"] : ["Not working", "bg-red-50 text-red-700"];
  };
  const when = (at) => new Date(at).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  const working = accounts.filter((a) => a.check?.ok).length;
  const tested = accounts.filter((a) => a.check).length;
  const ordered = [...accounts].sort((a, b) => Number(!!b.ownKey) - Number(!!a.ownKey));
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">AI Accounts</h2>
          <p className="mt-1 text-xs text-slate-500">Keys are stored only on the server. {tested ? `${working} of ${tested} tested accounts gave a real answer.` : "No account has been tested with a real message yet."}</p>
        </div>
        {canTest && (
          <button type="button" onClick={onTest} disabled={testing || !accounts.length} className="flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">
            {testing && <Loader2 size={15} className="animate-spin" />}{testing ? "Testing, up to a minute or two…" : "Test all accounts"}
          </button>
        )}
      </div>
      {canTest && <OwnKeys hasOwn={hasOwn} onAdd={onAdd} />}
      <div className="space-y-2">
        {ordered.map((a) => {
          const [label, tone] = state(a);
          return (
            <div key={a.id} className="rounded-xl border p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <b className="text-sm">{a.name}</b>
                  <div className="text-xs text-slate-500">{pname(a.provider)} · {a.maskedIdentity || "server-managed credential"}</div>
                </div>
                <div className="flex items-center gap-2">
                  <Bubble tone={tone}>{label}</Bubble>
                  {canTest && a.ownKey && (
                    <button type="button" aria-label={`Remove ${a.name}`} title="Remove this key" className="rounded-lg border p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-600"
                      onClick={() => { if (window.confirm(`Remove "${a.name}" (${a.maskedIdentity})?`)) onRemove(a.id).catch(() => toast.error("The key could not be removed.")); }}>
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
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
        {!accounts.length && <div className="rounded-xl border border-dashed p-8 text-center text-sm text-slate-500">No AI account is set up yet.</div>}
      </div>
    </div>
  );
}
