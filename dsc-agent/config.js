'use strict';

// The server moved from Render to Railway (December 2026) and the web app to onenexa.in. Agents built before that
// kept talking to the old Render server, so they never appeared in the app. An old address given through the
// environment is moved too, the same way the web app does it (frontend/src/lib/api.js).
const MOVED = {
  'tasko-commercial-backend.onrender.com': 'tasko-commercial-backend-production.up.railway.app',
  'tasko-commecial-frontend.vercel.app': 'onenexa.in',
  'tasko-commercial-frontend.vercel.app': 'onenexa.in',
};
function moved(url) {
  try {
    const u = new URL(url);
    const to = MOVED[u.host.toLowerCase()];
    if (to) { u.host = to; u.protocol = 'https:'; }
    return u.toString().replace(/\/+$/, '');
  } catch { return url; }
}

module.exports = {
  BACKEND_URL: moved(process.env.TASKOSPHERE_BACKEND_URL || 'https://tasko-commercial-backend-production.up.railway.app'),
  // The Taskosphere web app: the agent opens <FRONTEND_URL>/agent/pair to be
  // connected to an account, and the tray's "Open Taskosphere" goes here.
  FRONTEND_URL: moved(process.env.TASKOSPHERE_FRONTEND_URL || 'https://onenexa.in'),
  // Ed25519 public key (PEM) that every auto-update must be signed with.
  // Generate the pair once with: node scripts/sign-update.js --keygen
  // Paste the PUBLIC key here (or set TASKOSPHERE_UPDATE_PUBKEY). Keep the
  // private key offline. Empty = only Authenticode-signed installers update.
  UPDATE_PUBLIC_KEY: process.env.TASKOSPHERE_UPDATE_PUBKEY ||
    '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAMoNb9Wr7s6494PvMtVxstGM6N/sHUrC5lBSS03H9v3Q=\n-----END PUBLIC KEY-----\n',
  AGENT_PORT: 7432,
  ACTIVITY_COLLECT_INTERVAL: 5000,
  ACTIVITY_PUSH_INTERVAL: 60000,
  _moved: moved,
};
