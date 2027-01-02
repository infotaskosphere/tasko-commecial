// Taskosphere Desktop Agent: the small Windows program that reads DSC tokens
// and reports desktop activity. It listens on 127.0.0.1:7432 on the user's PC.

export const AGENT_URL = (import.meta.env?.VITE_DSC_AGENT_URL || 'http://127.0.0.1:7432').replace(/\/+$/, '');

// One install gives everything: the OneNexa software for Windows, with the desktop agent built in.
const REPO = 'infotaskosphere/onenexa_Offline-Software';
export const AGENT_DOWNLOAD_URL =
  import.meta.env?.VITE_AGENT_DOWNLOAD_URL ||
  `https://github.com/${REPO}/releases/latest/download/OneNexaSetup.exe`;

// Set once the user has installed/connected the agent on this browser. Only
// then does the app contact 127.0.0.1 automatically (at login): probing it for
// everyone would make Chrome ask every user for local-network permission.
const ENABLED_KEY = 'taskosphere_desktop_agent_enabled';

export function agentEnabledInThisBrowser() {
  try { return localStorage.getItem(ENABLED_KEY) === '1'; } catch { return false; }
}

export function setAgentEnabledInThisBrowser(enabled) {
  try {
    if (enabled) localStorage.setItem(ENABLED_KEY, '1');
    else localStorage.removeItem(ENABLED_KEY);
  } catch { /* storage unavailable */ }
}

// Connect on sign-in: the first time someone signs in on a computer with the agent, that computer is connected to
// them without the "Connect this computer" click. Only Windows browsers ask (the agent is a Windows program), and a
// browser where no agent answered is not asked again for a week, so other people are not asked for local access
// over and over.
const PROBE_MISS_KEY = 'onenexa_agent_probe_miss_at';
const PROBE_GAP_MS = 7 * 24 * 3600 * 1000;

function isWindowsDesktop() {
  const ua = (typeof navigator !== 'undefined' && navigator.userAgent) || '';
  return /Windows/i.test(ua) && !/Mobile|Android|iPhone|iPad/i.test(ua);
}

/**
 * Connect this computer's agent to the signed-in person, if it is not connected yet.
 * Returns 'connected' (already), 'paired' (just now), or null (no agent here / not possible). Never throws.
 */
// One attempt at a time across the whole page (the sign-in, the layout and the pop-up all ask), and each code is
// approved once: two approvals racing used to leave the computer with a cancelled key.
let connecting = null;
const approvedCodes = new Set();
export function autoConnectThisComputer(apiClient, opts = {}) {
  if (!connecting) connecting = connectOnce(apiClient, opts).finally(() => { connecting = null; });
  return connecting;
}

async function connectOnce(apiClient, { force = false } = {}) {
  if (!apiClient || !isWindowsDesktop()) return null;
  try {
    const miss = Number(localStorage.getItem(PROBE_MISS_KEY) || 0);
    // force: the "please download" pop-up is open, so the app is about to be installed here: always ask.
    if (!force && !agentEnabledInThisBrowser() && miss && Date.now() - miss < PROBE_GAP_MS) return null;
  } catch { /* storage unavailable: ask anyway */ }
  let state;
  try {
    const res = await fetch(`${AGENT_URL}/pair/pending`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    if (!res.ok) throw new Error(String(res.status));
    state = await res.json();
  } catch {
    try { localStorage.setItem(PROBE_MISS_KEY, String(Date.now())); } catch { /* ignore */ }
    return null;
  }
  try { localStorage.removeItem(PROBE_MISS_KEY); } catch { /* ignore */ }
  if (state?.connected) { setAgentEnabledInThisBrowser(true); return 'connected'; }
  if (!state?.code || approvedCodes.has(state.code)) return null;
  approvedCodes.add(state.code);
  try {
    await apiClient.post(`/desktop/pair/${encodeURIComponent(state.code)}/approve`, null, { _silent: true });
    setAgentEnabledInThisBrowser(true);
    return 'paired';
  } catch {
    return null;
  }
}

/** Agent /health, or null when it is not running / not reachable. */
export async function getAgentHealth(timeoutMs = 2500) {
  try {
    const res = await fetch(`${AGENT_URL}/health`, { cache: 'no-store', signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) return null;
    const data = await res.json();
    return data && data.status === 'ok' ? data : null;
  } catch {
    return null;
  }
}

/** Give the agent this user's login so it can report to the backend. */
export async function connectAgent(token, userId) {
  const res = await fetch(`${AGENT_URL}/api/auth`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, user_id: userId }),
    signal: AbortSignal.timeout(5000),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.success) throw new Error(data.error || `Agent answered ${res.status}`);
  setAgentEnabledInThisBrowser(true);
  return data;
}

/** Clear the agent's login (on logout). Never throws. */
export async function disconnectAgent() {
  try {
    await fetch(`${AGENT_URL}/api/logout`, { method: 'POST', signal: AbortSignal.timeout(2000) });
  } catch { /* agent not running */ }
}

/** Latest published agent version, e.g. "4.1.0", or null. */
export async function getLatestAgentVersion() {
  try {
    const res = await fetch('https://api.github.com/repos/infotaskosphere/tasko-commecial/releases/latest', { signal: AbortSignal.timeout(5000) });
    if (!res.ok) return null;
    const data = await res.json();
    const tag = String(data.tag_name || '');
    return tag.startsWith('agent-v') ? tag.slice('agent-v'.length) : null;
  } catch {
    return null;
  }
}

export function compareVersions(a, b) {
  const pa = String(a || '0').split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b || '0').split('.').map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d) return d > 0 ? 1 : -1;
  }
  return 0;
}


/** For the web app's "set up this computer" pop-up: talk to the app on this computer (onenexa.in only). */
export async function agentWeb(path, body, waitMs = 0) {
  const res = await fetch(`${AGENT_URL}${path}`, {
    method: body === undefined ? 'GET' : 'POST', cache: 'no-store', signal: AbortSignal.timeout(waitMs || (body && path === '/web/pick-folder' ? 600000 : 15000)),
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = {};
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok || data.ok === false) throw new Error(data.error || 'The Taskosphere app on this computer did not answer.');
  return data;
}

/** Chrome and Edge ask before a website may reach apps on this computer ("local network access"). True once the
 *  person (or a policy) has said no, so the pop-up can say how to allow it. False when allowed, asked or unknown. */
export async function localAccessBlocked() {
  if (typeof navigator === 'undefined' || !navigator.permissions?.query) return false;
  for (const name of ['loopback-network', 'local-network-access', 'local-network']) {
    try {
      const st = await navigator.permissions.query({ name });
      if (st?.state === 'denied') return true;
      if (st?.state) return false;
    } catch { /* this browser doesn't know that name */ }
  }
  return false;
}
