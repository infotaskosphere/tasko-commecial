'use strict';

/**
 * agent.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Taskosphere Agent — Main Entry Point (Enterprise Edition)
 *
 * Integrates all modules into a unified agent:
 *
 *   1. EXPRESS SERVER — Local HTTP API (backward compatible with v3)
 *   2. ACTIVITY TRACKER — Active window monitoring (existing)
 *   3. BROWSER TRACKER — Chrome/Edge/Firefox tracking (new)
 *   4. DSC WATCHER — Smart card detection (existing, enhanced)
 *   5. USB MONITOR — Device connect/disconnect events (new)
 *   6. IDLE DETECTOR — User idle time detection (new)
 *   7. PRODUCTIVITY ENGINE — Metrics computation (new)
 *   8. HEALTH MONITOR — Heartbeat and health tracking (new)
 *   9. NOTIFICATION RECEIVER — Backend → Desktop notifications (new)
 *  10. OFFLINE QUEUE — SQLite queue for offline mode (new)
 *  11. AUTO UPDATER — Version check and silent update (new)
 *  12. SYSTEM TRAY — Windows tray icon and menu (new)
 *  13. WINDOWS SERVICE — Auto-start with Windows (new)
 *
 * Design principles:
 *   - Silent background execution
 *   - No console window, no splash, no taskbar
 *   - Low CPU (<2%), Low RAM (<100MB)
 *   - Automatic recovery after crash/sleep/hibernate/reconnect
 *   - All modules independently recoverable
 */

const express         = require('express');
const cors            = require('cors');
const os              = require('os');
const path            = require('path');
const crypto          = require('crypto');

// ── Command-line flag handling (for NSIS installer) ──────────────────────────
const args = process.argv.slice(2);

// The packaged .exe has no `node` on PATH, so call service.js in-process.
if (args.includes('--install-service') || args.includes('--uninstall-service')) {
  const service = require('./service');
  try {
    if (args.includes('--install-service')) service.installService();
    else service.removeService();
    process.exit(0);
  } catch (err) {
    console.error('[agent] Service command failed:', err.message);
    process.exit(1);
  }
}

// No console window in normal use: keep a log file for support.
require('./modules/logger').install();

const { readCertFromPcSc } = require('./pcscReader');
const dscWatcher           = require('./dscWatcher');
const activityTracker      = require('./activityTracker');
const config               = require('./config');
const apiClient            = require('./apiClient');

// ── New modules ──────────────────────────────────────────────────────────────
const browserTracker       = require('./modules/browserTracker');
const usbMonitor           = require('./modules/usbMonitor');
const idleDetector         = require('./modules/idleDetector');
const productivityEngine   = require('./modules/productivityEngine');
const healthMonitor        = require('./modules/healthMonitor');
const notificationReceiver = require('./modules/notificationReceiver');
const offlineQueue         = require('./modules/offlineQueue');
const autoUpdater          = require('./modules/autoUpdater');
const systemInfo           = require('./modules/systemInfo');
const tray                 = require('./modules/tray');
const credentials          = require('./modules/credentials');
const pairing              = require('./modules/pairing');
const platform             = require('./modules/platform');
const policy               = require('./modules/policy');
const controlModule        = require('./modules/control');
const consentPage          = require('./modules/consentPage');
const depotShareModule     = require('./modules/depotShare');
const setupWindowModule    = require('./modules/setupWindow');
const secureStore          = require('./modules/secureStore');
const { localDate }        = require('./modules/computerActivity/util');

// ── Constants ────────────────────────────────────────────────────────────────
const PORT         = config.AGENT_PORT;
const AGENT_VERSION = require('./package.json').version;
const AGENT_ID     = crypto
  .createHash('sha256')
  .update(os.hostname() + '|' + os.platform() + '|' + (os.cpus()[0]?.model || ''))
  .digest('hex')
  .slice(0, 16);

// ── Auth state (shared across modules) ───────────────────────────────────────
let authToken = null;
let authUserId = null;
// 'device' = this computer's own credential from pairing (survives restarts and
// new web logins); 'web' = a browser session pushed by the web app (legacy).
let authSource = null;
let monitoringStarted = false;

function getToken() { return authToken; }

// What the tray icon shows.
const connection = {
  state: 'starting',        // starting | connected | pairing | not_connected
  userName: null,
  pairUrl: null,
  notice: null,             // latest balloon { id, title, text }
};
let pairingRun = 0;         // increases to cancel an older pairing poll

function notify(title, text) {
  connection.notice = { id: String(Date.now()), title, text };
  // Windows shows it as a tray balloon; macOS and Linux have no tray icon, so use the system notification.
  if (process.platform !== 'win32') platform.notifyDesktop(title, text);
}

// The repeating checks below share one clock and one request (modules/inbox.js).
const inbox = require('./modules/inbox').create({ apiClient, getToken: () => authToken, agentId: AGENT_ID });
// Admin rules, consent, screenshots and remote commands (lock / sync now).
const control = controlModule.create({
  apiClient: inbox.api,
  clock: inbox.clock,
  getToken: () => authToken,
  getUserId: () => authUserId,
  agentId: AGENT_ID,
  notify: (t, x) => notify(t, x),
  syncNow: () => syncAll(),
  openUrl: (u) => pairing.openUrl(u),
  consentUrl: `http://127.0.0.1:${PORT}/consent`,
});

// Documents Depot: send client files from a folder on this computer (chosen here, never by the server).
const depotShare = depotShareModule.create({ apiClient: inbox.api, clock: inbox.clock, getToken: () => authToken, agentId: AGENT_ID });
// WhatsApp chat history older than 30 days, kept on the office computer (Documents\OneNexa WhatsApp Chats).
const waArchive = require('./modules/waArchive').create({ apiClient: inbox.api, clock: inbox.clock, getToken: () => authToken, agentId: AGENT_ID });
// History of ROC documents made, kept on the super admin's computer (Documents\OneNexa Document History).
const docHistory = require('./modules/docHistory').create({ apiClient: inbox.api, clock: inbox.clock, getToken: () => authToken, agentId: AGENT_ID });
const docmatic = require('./modules/docmatic').create({ apiClient: inbox.api, clock: inbox.clock, getToken: () => authToken, agentId: AGENT_ID });
// Nightly backup, saved on the super admin's computer (Documents\OneNexa Backups).
const tallyModule = require('./modules/tally');
const nightlyBackup = require('./modules/nightlyBackup').create({ apiClient, getToken: () => authToken, getUserId: () => authUserId, agentId: AGENT_ID });

// Everything done on this computer: folders and files, websites, idle periods, turned on / off, printing ... The full
// detail stays on this computer (Documents is not touched; the log lives in the agent's own data folder); OneNexa
// receives a capped summary in batches.
const computerActivity = require('./modules/computerActivity').create({
  agentId: AGENT_ID,
  policy,
  platformApi: platform,
  dataDir: secureStore.dataDir(),
  secure: secureStore,
  ready: () => !!(authToken && authUserId),
  send: async (payload) => {
    const res = await apiClient.post('/api/desktop/computer-activity', {
      agent_id: AGENT_ID, user_id: authUserId, machine_name: os.hostname(), agent_version: AGENT_VERSION, ...payload,
    }, authToken);
    return !!(res && res.success);
  },
});
activityTracker.onSample((s) => computerActivity.noteWindow(s));
idleDetector.onSample((idleSec, at) => computerActivity.noteIdleSample(idleSec, at));
browserTracker.setDomainResolver((title) => computerActivity.lookupDomain(title));

// First run: the app's own window (sign in, then the next step for the person's role). Windows only; elsewhere the
// browser pairing is used as before.
const setupWindow = setupWindowModule.create({
  port: PORT,
  frontendUrl: config.FRONTEND_URL,
  agentInfo: () => ({ agent_id: AGENT_ID, machine_name: os.hostname(), agent_version: AGENT_VERSION,
                      os_user: (() => { try { return os.userInfo().username; } catch { return ''; } })() }),
  requestJson: (m, p, b) => pairing.requestJson(m, p, b),
  apiGet: (p, t) => apiClient.get(p, t),
  apiPost: (p, b, t) => apiClient.post(p, b, t),
  getToken: () => authToken,
  getConnection: () => connection,
  onSignedIn: (r) => signedInOnDesktop(r),
  depotShare,
  openUrl: (u) => pairing.openUrl(u),
  startBrowserPairing: () => { startPairing({ openBrowser: true }).catch(() => {}); },
});
const useSetupWindow = () => (process.platform === 'win32' || process.env.TASKOSPHERE_AGENT_SETUP_WINDOW === '1')
  && process.env.TASKOSPHERE_AGENT_BROWSER_PAIRING !== '1';

/** The person signed in on the app's own window: keep the device credential and start working. */
function signedInOnDesktop(r) {
  if (!r || !r.token || !String(r.token).startsWith('tsa_')) throw new Error('Taskosphere did not send this computer\'s key.');
  pairingRun++;                                     // a browser pairing still waiting is no longer needed
  credentials.save({ token: r.token, user_id: r.user_id, user_name: r.user_name, device_id: r.device_id, agent_id: AGENT_ID, role: r.role });
  applyAuth(r.token, r.user_id, 'device');
  connection.state = 'connected';
  connection.userName = r.user_name || null;
  connection.pairUrl = null;
  credentials.saveState({ setup_signed_in_at: Date.now() });
  try { tray.update && tray.update(trayState()); } catch {}
}

/** Not connected yet: the app's window on Windows, the browser pairing elsewhere. */
// Embedded: running inside the OneNexa computer software, which has its own window and tray, connects this agent
// with the person's sign-in, and updates the whole software at once.
const EMBEDDED = process.env.TASKOSPHERE_AGENT_EMBEDDED === '1';
const FULL_SYNC_EVERY_MS = 10 * 60 * 1000;

function askToConnect({ open }) {
  if (EMBEDDED) {                     // the software approves the code with the person's sign-in: no browser
    startPairing({ openBrowser: false }).catch(() => {});
    return;
  }
  if (useSetupWindow()) {
    // Set up inside OneNexa: open it, and its pop-up connects this computer and shows the next step.
    startPairing({ openBrowser: false }).catch(() => {});
    if (open) pairing.openUrl(config.FRONTEND_URL);
    return;
  }
  startPairing({ openBrowser: open }).catch((e) => console.error('[pairing] Failed:', e.message));
}

/** Give every module the credential and start the ones that need it. */
function applyAuth(token, userId, source) {
  authToken  = token;
  authUserId = userId;
  authSource = source;

  activityTracker.setAuth(token, userId);
  notificationReceiver.setAuth(token, userId);
  autoUpdater.setAuth(token);
  try { control.start(); } catch (e) { console.warn('[agent] Control channel could not start:', e.message); }
  try { depotShare.start(); } catch (e) { console.warn('[agent] Documents Depot folder sharing could not start:', e.message); }
  try { waArchive.start(); } catch (e) { console.warn('[agent] WhatsApp chat keeping could not start:', e.message); }
  try { docHistory.start(); } catch (e) { console.warn('[agent] Document history could not start:', e.message); }
  try { docmatic.start(); } catch (e) { console.warn('[agent] DocMatic copies could not start:', e.message); }
  try { nightlyBackup.start(); } catch (e) { console.warn('[agent] Nightly backup could not start:', e.message); }

  if (!monitoringStarted) {
    monitoringStarted = true;
    try {
      healthMonitor.start(AGENT_ID, os.hostname(), AGENT_VERSION, getToken, () => authUserId, 60000);   // online = heard from in the last 2 minutes
    } catch (e) {
      console.warn('[agent] Health monitor could not start:', e.message);
    }
    try {
      notificationReceiver.start(60000);
    } catch (e) {
      console.warn('[agent] Notification receiver could not start:', e.message);
    }
    try {
      computerActivity.start();
    } catch (e) {
      console.warn('[agent] Computer activity could not start:', e.message);
    }
    try {
      if (!EMBEDDED) autoUpdater.start(3600000); // check every hour (inside the software, the software updates)
    } catch (e) {
      console.warn('[agent] Auto updater could not start:', e.message);
    }
  }

  try {
    const sysInfo = systemInfo.getSystemInfo(AGENT_VERSION);
    apiClient.post('/api/desktop/system', { agent_id: AGENT_ID, ...sysInfo }, token).catch(() => {});
  } catch {}
  console.log(`[agent] Connected (${source}) — monitoring active`);
}

function clearAuth() {
  try { control.stop(); } catch {}
  try { depotShare.stop(); } catch {}
  authToken = null;
  authUserId = null;
  authSource = null;
  try { activityTracker.setAuth(null, null); } catch {}
  try { notificationReceiver.setAuth(null, null); } catch {}
  try { autoUpdater.setAuth(null); } catch {}
}

/** Use the credential saved by an earlier pairing, if any. */
function connectFromSavedCredential() {
  const saved = credentials.load();
  if (!saved) return false;
  applyAuth(saved.token, saved.user_id, 'device');
  connection.state = 'connected';
  connection.userName = saved.user_name || null;
  return true;
}

/**
 * Connect this computer to a Taskosphere account (no login in the agent):
 * opens the browser on the confirmation page and waits for the user's click.
 */
let pairingStarting = null;           // the code being asked for right now (asked for once, however many callers)
async function startPairing({ openBrowser }) {
  if (connection.state === 'pairing' && connection.pairUrl) {
    if (openBrowser) pairing.openUrl(connection.pairUrl);
    return;
  }
  if (pairingStarting) {
    await pairingStarting.catch(() => {});
    if (openBrowser && connection.pairUrl) pairing.openUrl(connection.pairUrl);
    return;
  }
  const run = ++pairingRun;
  connection.state = 'pairing';
  connection.pairUrl = null;
  let started;
  let doneStarting;
  pairingStarting = new Promise((r) => { doneStarting = r; });
  try {
    started = await pairing.begin({
      agentId: AGENT_ID, machineName: os.hostname(), version: AGENT_VERSION,
      osUser: (() => { try { return os.userInfo().username; } catch { return ''; } })(),
    });
  } catch (e) {
    console.warn('[pairing] Could not reach Taskosphere:', e.message);
    pairingStarting = null; doneStarting();
    connection.state = 'not_connected';
    notify('Taskosphere Agent is not connected', 'Could not reach Taskosphere. Check the internet connection, then click here to try again.');
    return;
  }
  if (run !== pairingRun) { pairingStarting = null; doneStarting(); return; }
  connection.pairUrl = pairing.pairUrl(started.code);
  pairingStarting = null; doneStarting();
  console.log('[pairing] Waiting for approval:', connection.pairUrl);
  if (openBrowser) {
    pairing.openUrl(connection.pairUrl);
    credentials.saveState({ last_auto_open_at: Date.now() });
  }
  if (openBrowser) notify('Connect Taskosphere Agent', 'Click Connect on the Taskosphere page in your browser. Click here if it did not open.');
  else notify('Taskosphere is installed', 'Go back to OneNexa in your browser: it connects this computer by itself. Click here to open it.');

  const result = await pairing.waitForApproval(started, { isCancelled: () => run !== pairingRun });
  if (run !== pairingRun) return;
  if (!result) {
    connection.state = 'not_connected';
    connection.pairUrl = null;
    notify('Taskosphere Agent is not connected', 'The connection link expired. Click here to connect this computer.');
    return;
  }
  credentials.save({ token: result.token, user_id: result.user_id, user_name: result.user_name,
                     device_id: result.device_id, agent_id: AGENT_ID });
  applyAuth(result.token, result.user_id, 'device');
  connection.state = 'connected';
  connection.userName = result.user_name || null;
  connection.pairUrl = null;
  notify('Taskosphere Agent connected', `Running in the background for ${result.user_name || 'your account'}. It starts with Windows from now on.`);
}

apiClient.setOnUnauthorized(() => onCredentialRejected());
healthMonitor.setOnUnauthorized(() => onCredentialRejected());

/** The backend no longer accepts this computer's credential (disconnected in Settings). */
function onCredentialRejected() {
  if (authSource !== 'device') return;
  console.warn('[agent] This computer was disconnected from Taskosphere; asking to connect again.');
  credentials.clear();
  clearAuth();
  connection.state = 'not_connected';
  connection.userName = null;
  notify('Taskosphere Agent was disconnected', 'This computer is no longer connected to Taskosphere. Open OneNexa to connect it again.');
  // No window on the desktop: get a code ready, so OneNexa's pop-up reconnects this computer by itself.
  if (EMBEDDED || useSetupWindow()) startPairing({ openBrowser: false }).catch(() => {});
}

// ── Sync orchestrator ────────────────────────────────────────────────────────

async function syncAll() {
  if (!authToken || !authUserId) {
    console.log('[agent] No auth — skipping sync');
    return;
  }

  console.log('[agent] Running full sync...');

  // 1. Activity
  try {
    const actReport = activityTracker.getReport();
    const idleMetrics = idleDetector.getMetrics();
    // Websites go with the activity report: the Activity Tracker's Web tab reads them from here.
    const topWebsites = browserTracker.getReport().topDomains.map((d) => ({ domain: d.domain, seconds: d.seconds, title: d.title }));
    await apiClient.post('/api/desktop/activity', {
      agent_id:     AGENT_ID,
      user_id:      authUserId,
      machine_name: os.hostname(),
      ...actReport,
      date:         actReport.date,
      topWebsites,
      idleSeconds:  idleMetrics.idleSeconds,
      focusSeconds: idleMetrics.activeSeconds,
    }, authToken);
  } catch (e) {
    offlineQueue.enqueue('/api/desktop/activity', {
      agent_id: AGENT_ID, user_id: authUserId, machine_name: os.hostname(),
      ...activityTracker.getReport(),
      topWebsites: browserTracker.getReport().topDomains.map((d) => ({ domain: d.domain, seconds: d.seconds, title: d.title })),
      idleSeconds: idleDetector.getMetrics().idleSeconds, focusSeconds: idleDetector.getMetrics().activeSeconds,
    }, authToken, 5);
    console.error('[agent] Activity sync failed:', e.message);
  }

  // 2. Browser
  try {
    const browserReport = browserTracker.getReport();
    await apiClient.post('/api/desktop/browser', {
      agent_id:     AGENT_ID,
      user_id:      authUserId,
      machine_name: os.hostname(),
      ...browserReport,
    }, authToken);
  } catch (e) {
    offlineQueue.enqueue('/api/desktop/browser', {
      agent_id: AGENT_ID, user_id: authUserId,
      ...browserTracker.getReport(),
    }, authToken, 4);
  }

  // 3. DSC
  try {
    const dscStatus = dscWatcher.getStatus();
    await apiClient.post('/api/desktop/dsc', {
      agent_id:     AGENT_ID,
      user_id:      authUserId,
      machine_name: os.hostname(),
      plugged:      dscStatus.plugged,
      cert:         dscStatus.cert,
      reader:       dscStatus.reader,
      connected_at: dscStatus.insertedAt,
    }, authToken);
  } catch (e) {
    offlineQueue.enqueue('/api/desktop/dsc', {
      agent_id: AGENT_ID, user_id: authUserId,
      ...dscWatcher.getStatus(),
    }, authToken, 3);
  }

  // 4. USB
  try {
    const usbEvents = usbMonitor.getPendingEvents();
    if (usbEvents.length > 0) {
      await apiClient.post('/api/desktop/usb', {
        agent_id:     AGENT_ID,
        user_id:      authUserId,
        machine_name: os.hostname(),
        events:       usbEvents,
      }, authToken);
    }
  } catch (e) {
    console.error('[agent] USB sync failed:', e.message);
  }

  // 5. Productivity
  try {
    const actReport    = activityTracker.getReport();
    const browserReport = browserTracker.getReport();
    const prodMetrics  = productivityEngine.computeMetrics(actReport, browserReport);
    await apiClient.post('/api/desktop/productivity', {
      agent_id:     AGENT_ID,
      user_id:      authUserId,
      machine_name: os.hostname(),
      ...prodMetrics,
    }, authToken);
  } catch (e) {
    offlineQueue.enqueue('/api/desktop/productivity', {
      agent_id: AGENT_ID, user_id: authUserId,
      ...productivityEngine.computeMetrics(activityTracker.getReport(), browserTracker.getReport()),
    }, authToken, 2);
  }

  // 6. Folders, files, websites visited, idle periods, power, printing ...
  try {
    await computerActivity.flush();
  } catch (e) {
    console.error('[agent] Computer activity sync failed:', e.message);
  }

  // 7. Process offline queue
  try {
    await processOfflineQueue();
  } catch (e) {
    console.error('[agent] Offline queue processing failed:', e.message);
  }

  console.log('[agent] Sync complete');
}

// ── Today's numbers survive a restart and start again at midnight ────────────
// The counters used to start from zero whenever the agent restarted (an update) and never started a new day, so a
// computer left on for days reported all of it under today's date. Now: saved every minute, restored if it is still
// the same day, and a new day starts from zero after the old one is sent.
const DAY_FILE = () => require('path').join(secureStore.dataDir(), 'day-counters.json');
function saveDayCounters() {
  secureStore.writeJson(DAY_FILE(), {
    day: localDate(), activity: activityTracker.exportState(), browser: browserTracker.exportState(), idle: idleDetector.exportState(),
  });
}
function restoreDayCounters() {
  const st = secureStore.readJson(DAY_FILE(), null);
  if (!st || st.day !== localDate()) return false;
  activityTracker.importState(st.activity);
  browserTracker.importState(st.browser);
  idleDetector.importState(st.idle);
  return true;
}
let countersDay = localDate();
async function rolloverIfNewDay() {
  const today = localDate();
  if (today === countersDay) return;
  console.log(`[agent] New day (${today}): sending ${countersDay} and starting again from zero`);
  try { await syncAll(); } catch (e) { console.warn('[agent] Could not send the finished day:', e.message); }
  activityTracker.reset(today);
  browserTracker.resetReport(today);
  idleDetector.reset();
  countersDay = today;
  try { saveDayCounters(); } catch {}
}

async function processOfflineQueue() {
  const items = offlineQueue.getReadyItems(10);
  for (const item of items) {
    try {
      await apiClient.post(item.endpoint, item.payload, item.token || authToken);
      offlineQueue.markSent(item.dedup_key);
      console.log(`[offline] Synced: ${item.endpoint}`);
    } catch (e) {
      offlineQueue.markFailed(item.dedup_key);
      console.error(`[offline] Retry failed: ${item.endpoint} (attempt ${item.retries + 1})`);
    }
  }
}

// ── Express Server (backward compatible) ─────────────────────────────────────

const app = express();

// Chrome asks before a public HTTPS website may call a program on the user's
// own computer (Private Network Access / Local Network Access): the preflight
// carries Access-Control-Request-Private-Network and the answer must allow it,
// or every request from the Taskosphere website is blocked. Runs before cors()
// because cors() answers the preflight itself. The origin is still checked by
// the allowlist below.
app.use((req, res, next) => {
  if (req.headers['access-control-request-private-network'] === 'true') {
    res.setHeader('Access-Control-Allow-Private-Network', 'true');
  }
  next();
});
app.use('/web/tally', express.json({ limit: '30mb' }));       // a lot of vouchers is larger than the usual request
app.use(express.json());

// Exact allowlist. A wildcard such as *.onrender.com lets ANY site hosted on
// that platform read DSC/activity data from this machine and replace the
// agent's auth token, so only the real Taskosphere frontends are accepted.
// Extra origins: TASKOSPHERE_AGENT_ALLOWED_ORIGINS=https://a.com,https://b.com
const AGENT_ALLOWED_ORIGINS = new Set([
  'https://taskosphere.com',
  'https://www.taskosphere.com',
  'https://onenexa.in',                       // the web app since December 2026
  'https://www.onenexa.in',
  'https://tasko-commercial-frontend.vercel.app',
  'https://tasko-commecial-frontend.vercel.app',
  'https://final-taskosphere-frontend.onrender.com',
  'http://localhost:3000',
  'http://localhost:5173',
  'http://127.0.0.1:3000',
  'http://127.0.0.1:5173',
  ...String(process.env.TASKOSPHERE_AGENT_ALLOWED_ORIGINS || '')
    .split(',').map((o) => o.trim()).filter(Boolean),
]);

app.use(cors({
  origin: (origin, callback) => {
    // No Origin header = a local process (not a web page); browsers always
    // send Origin on cross-origin requests.
    if (!origin) return callback(null, true);
    if (AGENT_ALLOWED_ORIGINS.has(origin)) return callback(null, true);
    // This agent's own pages (Documents Depot folder, sign-in window): browsers label their requests with this origin.
    if (origin === `http://127.0.0.1:${PORT}` || origin === `http://localhost:${PORT}`) return callback(null, true);
    const err = new Error('CORS: origin not allowed: ' + origin);
    err.status = 403;
    callback(err);
  },
  methods: ['GET', 'POST', 'OPTIONS'],
  allowedHeaders: ['Content-Type', 'Authorization'],
  credentials: false,
}));

consentPage.mount(app, { port: PORT, control, getUserName: () => connection.userName, machineName: os.hostname() });
depotShareModule.mount(app, { port: PORT, share: depotShare });
setupWindow.mount(app);

// ── Existing endpoints (preserved) ───────────────────────────────────────────

app.get('/health', (req, res) => {
  res.json({
    status:   'ok',
    agent:    'taskosphere-agent',
    version:  AGENT_VERSION,
    agent_id: AGENT_ID,
    features: [
      'dsc-watch', 'dsc-autofill', 'dsc-read',
      'activity-tracking', 'browser-tracking', 'usb-monitor',
      'idle-detection', 'productivity', 'notifications',
      'offline-queue', 'auto-update', 'system-tray',
      'cross-platform', 'encrypted-storage', 'admin-rules', 'consent', 'screenshots', 'remote-commands',
      'computer-activity', 'nightly-backup', 'tally',
    ],
    platform: process.platform,
    computer_activity: computerActivity.status(),
    consent: { ...policy.getConsent(), text: undefined },
    health: healthMonitor.getStatus(),
  });
});

app.get('/dsc-status', (req, res) => {
  res.json(dscWatcher.getStatus());
});

app.get('/dsc-autofill', (req, res) => {
  res.json(dscWatcher.getAutofillFields());
});

app.get('/read-dsc', async (req, res) => {
  const pin = (req.query.pin || '').trim();
  if (!pin) return res.status(400).json({ success: false, error: 'PIN is required' });
  let pcscError = null;
  try {
    const cert = await readCertFromPcSc(pin);
    if (cert && cert.holder_name) return res.json({ success: true, cert });
  } catch (err) {
    pcscError = err;
    if (/PIN|blocked|attempt|Incorrect/i.test(err.message || '')) return res.json({ success: false, error: err.message });
  }
  // The Windows app has no smart-card library: ask the token which certificate is on it (needs no PIN).
  const cert = dscWatcher.readFromToken();
  if (cert) return res.json({ success: true, cert });
  res.json({ success: false, error: (pcscError && pcscError.message) || 'No certificate could be read from the plugged-in token.' });
});

// ── Web-app auth (optional, legacy) ──────────────────────────────────────────
// Older web-app builds push the browser session here. A computer connected by
// pairing keeps its own credential: a browser session is replaced at every
// login, which used to make the agent stop reporting without any sign.
function webAuth(req, res, message) {
  const { token, user_id } = req.body || {};
  if (!token || !user_id) return res.status(400).json({ success: false, error: 'token and user_id required' });
  if (authSource === 'device') {
    return res.json({ success: true, message: 'This computer is connected with its own credential', agent_id: AGENT_ID });
  }
  console.log(`[agent] Session received from the web app for user: ${user_id}`);
  applyAuth(token, user_id, 'web');
  connection.state = 'connected';
  res.json({ success: true, message, agent_id: AGENT_ID });
}

// ── Connect on sign-in ───────────────────────────────────────────────────────
// When someone signs in to the web app on this computer, the page asks whether this computer is connected. If not,
// the agent starts pairing and hands the page the code; the page approves it with the person's own sign-in, so no
// "Connect this computer" click is needed. Only the real web app may ask (exact Origin list, and the Host must be
// this computer, which blocks DNS-rebinding pages).
app.get('/pair/pending', async (req, res) => {
  const host = String(req.headers.host || '').toLowerCase();
  const origin = String(req.headers.origin || '');
  if ((host !== `127.0.0.1:${PORT}` && host !== `localhost:${PORT}`) || !AGENT_ALLOWED_ORIGINS.has(origin)) {
    return res.status(403).json({ error: 'forbidden' });
  }
  res.set('Cache-Control', 'no-store');
  if (connection.state === 'connected' && authSource === 'device') {
    return res.json({ connected: true, user_name: connection.userName || null, machine_name: os.hostname() });
  }
  if (connection.state !== 'pairing' || !connection.pairUrl) {
    startPairing({ openBrowser: false }).catch(() => {});
    const until = Date.now() + 8000;
    while (Date.now() < until && !connection.pairUrl && connection.state === 'pairing') await new Promise((r) => setTimeout(r, 200));
  }
  const code = connection.pairUrl ? new URL(connection.pairUrl).searchParams.get('code') : null;
  res.json({ connected: false, code, machine_name: os.hostname() });
});

// ── The web app's "set up this computer" pop-up ──────────────────────────────
// After installing, OneNexa itself shows the next step (connect a drive for Documents Depot, details, Finish), so no
// window opens on the desktop. These calls choose the drive on THIS computer: only the real web app may make them
// (exact Origin list) and the Host must be this computer. Whether this computer may share at all is still decided by
// Taskosphere for the account connected here (Admins and Super Admins only), inside depotShare.setFolder.
function fromWebApp(req, res) {
  const host = String(req.headers.host || '').toLowerCase();
  const origin = String(req.headers.origin || '');
  if ((host !== `127.0.0.1:${PORT}` && host !== `localhost:${PORT}`) || !AGENT_ALLOWED_ORIGINS.has(origin)) {
    res.status(403).json({ ok: false, error: 'forbidden' });
    return false;
  }
  res.set('Cache-Control', 'no-store');
  return true;
}
app.get('/web/setup', async (req, res) => {
  if (!fromWebApp(req, res)) return;
  const connected = connection.state === 'connected' && !!authToken;
  res.json({ ok: true, connected, machine_name: os.hostname(), user_name: connection.userName || null,
             folder: depotShare.getFolder(), drives: connected ? await setupWindowModule.listDrives() : [] });
});
app.post('/web/pick-folder', async (req, res) => {
  if (!fromWebApp(req, res)) return;
  res.json({ ok: true, folder: await setupWindowModule.pickFolder((req.body || {}).start) });
});
app.post('/web/depot-folder', async (req, res) => {
  if (!fromWebApp(req, res)) return;
  if (!(connection.state === 'connected' && authToken)) return res.status(409).json({ ok: false, error: 'This computer is not connected yet.' });
  try {
    const folder = await depotShare.setFolder((req.body || {}).folder);
    res.json({ ok: true, folder });
  } catch (e) { res.status(400).json({ ok: false, error: e.message }); }
});

// Backup & Restore page: the nightly backup of this computer. The password is stored here and never sent back.
app.get('/web/backup', (req, res) => {
  if (!fromWebApp(req, res)) return;
  res.json({ ok: true, machine_name: os.hostname(), user_name: connection.userName || null, ...nightlyBackup.status() });
});
app.post('/web/backup', (req, res) => {
  if (!fromWebApp(req, res)) return;
  try {
    const state = nightlyBackup.configure(req.body || {});
    if (state.enabled && (req.body || {}).run_now) nightlyBackup.run();
    res.json({ ok: true, ...nightlyBackup.status() });
  } catch (e) { res.status(400).json({ ok: false, error: e.message }); }
});
app.post('/web/backup/run', (req, res) => {
  if (!fromWebApp(req, res)) return;
  if (!nightlyBackup.status().enabled) return res.status(400).json({ ok: false, error: 'Turn on the nightly backup first.' });
  nightlyBackup.run();
  res.json({ ok: true, ...nightlyBackup.status() });
});

// Databridge: entries straight into Tally, and the client's ledger names out of it.
tallyModule.mount(app, { fromWebApp });

app.post('/api/auth', (req, res) => webAuth(req, res, 'Agent authenticated and monitoring'));
app.post('/activity/auth', (req, res) => webAuth(req, res, 'Auth set for all modules'));

// ── Disconnect (called by the web app on logout) ─────────────────────────────
// Only drops a browser session; a paired computer stays connected (disconnect
// it from Settings → Desktop Agent instead).
app.post('/api/logout', (req, res) => {
  if (authSource === 'web') {
    clearAuth();
    connection.state = credentials.load() ? connection.state : 'not_connected';
    console.log('[agent] Signed out by the web app');
  }
  res.json({ success: true });
});

app.get('/activity/report', (req, res) => {
  res.json({ success: true, report: activityTracker.getReport() });
});

app.post('/activity/push', async (req, res) => {
  try {
    await syncAll();
    res.json({ success: true, message: 'Full sync completed' });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
});

// ── New endpoints ────────────────────────────────────────────────────────────

app.get('/browser/report', (req, res) => {
  res.json({ success: true, report: browserTracker.getReport() });
});

app.get('/usb/events', (req, res) => {
  res.json({ success: true, events: usbMonitor.getAllEvents() });
});

app.get('/idle/status', (req, res) => {
  res.json({ success: true, ...idleDetector.getMetrics() });
});

app.get('/productivity', (req, res) => {
  const actReport    = activityTracker.getReport();
  const browserReport = browserTracker.getReport();
  const metrics      = productivityEngine.computeMetrics(actReport, browserReport);
  res.json({ success: true, metrics });
});

app.get('/productivity/weekly', (req, res) => {
  // Return weekly aggregate from stored daily data
  const actReport    = activityTracker.getReport();
  const browserReport = browserTracker.getReport();
  const daily        = [productivityEngine.computeMetrics(actReport, browserReport)];
  const weekly       = productivityEngine.computeWeekly(daily);
  res.json({ success: true, weekly });
});

app.get('/productivity/monthly', (req, res) => {
  const actReport    = activityTracker.getReport();
  const browserReport = browserTracker.getReport();
  const daily        = [productivityEngine.computeMetrics(actReport, browserReport)];
  const monthly      = productivityEngine.computeMonthly(daily);
  res.json({ success: true, monthly });
});

app.get('/productivity/export', (req, res) => {
  const format       = req.query.format || 'json';
  const actReport    = activityTracker.getReport();
  const browserReport = browserTracker.getReport();
  const metrics      = productivityEngine.computeMetrics(actReport, browserReport);
  const exported     = productivityEngine.exportReport(metrics, format);
  res.json({ success: true, format, data: exported });
});

app.get('/system/info', (req, res) => {
  res.json({ success: true, info: systemInfo.getSystemInfo(AGENT_VERSION) });
});

app.get('/notifications', (req, res) => {
  res.json({ success: true, message: 'Notifications are received via backend polling' });
});

app.post('/sync', async (req, res) => {
  try {
    await syncAll();
    res.json({ success: true, message: 'Sync completed', pending: offlineQueue.getQueueLength() });
  } catch (err) {
    res.status(500).json({ success: false, error: err.message });
  }
});

app.get('/offline/queue', (req, res) => {
  res.json({ success: true, pending: offlineQueue.getQueueLength() });
});

app.get('/update/check', async (req, res) => {
  try {
    const info = await autoUpdater.checkForUpdate();
    res.json({ success: true, ...info });
  } catch (err) {
    res.json({ success: true, update_available: false });
  }
});

// ── Startup ──────────────────────────────────────────────────────────────────

function startAllModules() {
  policy.loadCached();
  try { restoreDayCounters(); } catch (e) { console.warn('[agent] Could not restore today\'s numbers:', e.message); }
  setInterval(() => { try { saveDayCounters(); } catch {} }, 60 * 1000).unref();
  setInterval(() => { rolloverIfNewDay().catch(() => {}); }, 30 * 1000).unref();
  // 1. Offline queue
  offlineQueue.init();

  // 2. DSC watcher
  try {
    dscWatcher.startWatcher();
    // "This computer was turned on" alerts: OneNexa sends the e-mail and WhatsApp.
    require('./modules/powerEvents').create({
      agentId: AGENT_ID,
      ready: () => !!(authToken && authUserId),
      send: async (ev) => {
        const res = await apiClient.post('/api/desktop/power-event', ev, authToken);
        // Accepted, or refused for good (a time OneNexa finds impossible): either way it is done.
        return !!(res && (res.success || res.detail));
      },
    }).start();
    // Tell OneNexa as soon as a DSC is plugged in or pulled out (not only at the next sync): the DSC Register reads it
    // from there when the browser may not reach this app directly.
    let lastDscKey = null;
    setInterval(async () => {
      if (!authToken || !authUserId) return;
      const st = dscWatcher.getStatus();
      const k = st.plugged && st.certs.length ? st.certs.map((c) => `${c.thumbprint || c.serial_number}|${c.uncertain ? 1 : 0}`).sort().join(',') : 'none';
      const pk = st.probe ? JSON.stringify(st.probe.providers) : '';
      if (k + pk === lastDscKey) return;
      try {
        await apiClient.post('/api/desktop/dsc', {
          agent_id: AGENT_ID, user_id: authUserId, machine_name: os.hostname(),
          plugged: st.plugged, cert: st.cert, certs: st.certs, reader: st.reader, connected_at: st.insertedAt, probe: st.probe,
        }, authToken);
        lastDscKey = k + pk;
      } catch (e) { console.warn('[dsc] Could not report the DSC:', e.message); }
    }, 5000).unref();
  } catch (e) {
    console.warn('[agent] DSC watcher could not start:', e.message);
  }

  // Send the full report (active and idle time, apps, websites, productivity) every 10 minutes, not only when
  // someone presses Sync: the Activity Tracker reads it.
  setTimeout(() => { syncAll().catch((e) => console.warn('[agent] Timed sync failed:', e.message)); }, 90 * 1000).unref();
  setInterval(() => { syncAll().catch((e) => console.warn('[agent] Timed sync failed:', e.message)); }, FULL_SYNC_EVERY_MS).unref();

  // 3. Activity tracker
  try {
    activityTracker.start();
  } catch (e) {
    console.warn('[agent] Activity tracker could not start:', e.message);
  }

  // 4. Browser tracker
  try {
    browserTracker.start();
  } catch (e) {
    console.warn('[agent] Browser tracker could not start:', e.message);
  }

  // 5. USB monitor
  try {
    usbMonitor.start();
  } catch (e) {
    console.warn('[agent] USB monitor could not start:', e.message);
  }

  // 6. Idle detector
  try {
    idleDetector.start(60, 5000);
  } catch (e) {
    console.warn('[agent] Idle detector could not start:', e.message);
  }

  // 7. Health monitor (starts after auth is set)
  // Will be activated by /activity/auth endpoint

  // 8. Notification receiver (starts after auth is set)

  // 9. Auto updater (starts after auth is set)

  // 10. System tray
  try {
    if (EMBEDDED) tray.create({ app, port: PORT, getState: trayState, onCommand: trayCommand, noIcon: true });
    else tray.create({ app, port: PORT, getState: trayState, onCommand: trayCommand });
  } catch (e) {
    console.warn('[agent] System tray could not start:', e.message);
  }

  // Push system info
  try {
    const info = systemInfo.getSystemInfo(AGENT_VERSION);
    if (authToken) {
      apiClient.post('/api/desktop/system', {
        agent_id: AGENT_ID,
        ...info,
      }, authToken).catch(() => {});
    }
  } catch {}

  console.log('[agent] All modules started');

  // Connect: saved credential from an earlier pairing, otherwise pair now.
  // The browser opens by itself at most twice a day; after that the tray
  // balloon offers to connect instead of opening tabs at every Windows login.
  if (!connectFromSavedCredential()) {
    if (EMBEDDED || useSetupWindow()) {
      // Straight after installing: no window on the desktop. OneNexa (open in the browser, showing "please download")
      // connects this computer by itself and shows the next step in its own pop-up. The tray's "Connect to
      // Taskosphere" still opens the app's sign-in window, for a computer where the browser can't do it.
      connection.state = 'not_connected';
      startPairing({ openBrowser: false }).catch(() => {});
    } else {
      const last = Number(credentials.loadState().last_auto_open_at || 0);
      const openBrowser = Date.now() - last > 12 * 60 * 60 * 1000;
      startPairing({ openBrowser }).catch((e) => console.error('[pairing] Failed:', e.message));
    }
  }
}

// ── Tray icon: what it shows and what its menu does ──────────────────────────
function trayState() {
  const name = connection.userName ? ` as ${connection.userName}` : '';
  const text = {
    connected:     `Connected${name}`,
    pairing:       'Waiting for you to click Connect in the browser',
    not_connected: 'Not connected — click Connect to Taskosphere',
    starting:      'Starting...',
  }[connection.state] || 'Running';
  return {
    connected:     connection.state === 'connected',
    status_text:   text,
    tooltip:       `Taskosphere Agent — ${connection.state === 'connected' ? 'connected' : connection.state === 'pairing' ? 'connecting' : 'not connected'}`,
    connect_label: connection.state === 'pairing' ? 'Open the connection page' : 'Connect to Taskosphere',
    notice:        connection.notice,
    version:       AGENT_VERSION,
    // "Documents Depot folder..." is shown only on a computer connected to an Admin or Super Admin.
    depot_share_allowed: connection.state === 'connected' && depotShare.isAllowed() === true,
  };
}

function isWindowsAdmin() {
  try { require('child_process').execSync('net session', { stdio: 'ignore', windowsHide: true }); return true; } catch { return false; }
}

function restartAgent() {
  console.log('[tray] Restarting agent...');
  const { spawn } = require('child_process');
  const fs = require('fs');
  const vbs = path.join(path.dirname(process.execPath), 'start-agent.vbs');
  stopAllModules();
  server.close();
  // Wait for the port to be released, then start the new copy hidden.
  setTimeout(() => {
    if (process.platform === 'win32' && fs.existsSync(vbs)) {
      spawn('wscript.exe', [vbs], { detached: true, stdio: 'ignore', windowsHide: true }).unref();
    } else {
      spawn(process.execPath, process.argv.slice(1), { detached: true, stdio: 'ignore', windowsHide: true }).unref();
    }
    process.exit(0);
  }, 1000);
}

function trayCommand(cmd) {
  switch (cmd) {
    case 'connect':
      if (connection.state === 'connected') pairing.openUrl(`${config.FRONTEND_URL}/settings/desktop-agent`);
      else askToConnect({ open: true });
      break;
    case 'balloon':
      if (connection.state === 'connected') pairing.openUrl(config.FRONTEND_URL);
      else askToConnect({ open: true });
      break;
    case 'open':
      if (connection.state === 'pairing' && connection.pairUrl) pairing.openUrl(connection.pairUrl);
      else pairing.openUrl(config.FRONTEND_URL);
      break;
    case 'sync':
      syncAll().catch((e) => console.error('[tray] Sync failed:', e.message));
      break;
    case 'depot_share':
      pairing.openUrl(`http://127.0.0.1:${PORT}/depot-share`);
      break;
    case 'restart':
      restartAgent();
      break;
    case 'exit':
      // The agent reports work activity for the company: only a Windows
      // administrator may stop it from the tray.
      if (process.platform === 'win32' && !isWindowsAdmin()) {
        notify('Taskosphere Agent keeps running', 'Only an administrator can exit the Taskosphere Agent.');
        break;
      }
      console.log('[tray] Exiting...');
      stopAllModules();
      process.exit(0);
      break;
    default:
      break;
  }
}

function stopAllModules() {
  try { saveDayCounters(); } catch {}
  try { computerActivity.stop(); } catch {}
  activityTracker.stop();
  browserTracker.stop();
  usbMonitor.stop();
  idleDetector.stop();
  healthMonitor.stop();
  notificationReceiver.stop();
  autoUpdater.stop();
  tray.destroy();
}

// ── Start HTTP server and all modules ────────────────────────────────────────

// Errors answer in JSON (a refused website gets 403, not an HTML error page that the agent's own pages can't read).
// eslint-disable-next-line no-unused-vars
app.use((err, req, res, next) => {
  const status = Number(err && err.status) || 500;
  if (status >= 500) console.error('[agent] Request failed:', err && err.message);
  res.status(status).json({ success: false, ok: false, error: status === 403 ? 'Not allowed from this website.' : (err && err.message) || 'Something went wrong.' });
});

const server = app.listen(PORT, '127.0.0.1', () => {
  console.log('');
  console.log('╔══════════════════════════════════════════════════════════════╗');
  console.log('║     Taskosphere Agent v' + AGENT_VERSION.padEnd(5) + ' — Enterprise Edition              ║');
  console.log('║     Listening on http://127.0.0.1:' + PORT + '                    ║');
  console.log('║                                                              ║');
  console.log('║  Modules:                                                    ║');
  console.log('║    ✓ DSC token auto-detection (all Indian CAs)               ║');
  console.log('║    ✓ Activity tracking → pushed to backend                   ║');
  console.log('║    ✓ Browser tracking (Chrome, Edge, Firefox)                ║');
  console.log('║    ✓ USB device monitoring                                   ║');
  console.log('║    ✓ Idle time detection                                     ║');
  console.log('║    ✓ Productivity engine                                     ║');
  console.log('║    ✓ Health monitor + heartbeat                              ║');
  console.log('║    ✓ Notification receiver                                   ║');
  console.log('║    ✓ Offline queue (auto-sync)                               ║');
  console.log('║    ✓ Auto-update system                                      ║');
  console.log('║    ✓ System tray                                             ║');
  console.log('║                                                              ║');
  console.log(`║  Agent ID: ${AGENT_ID}                              ║`);
  console.log('╚══════════════════════════════════════════════════════════════╝');
  console.log('');

  startAllModules();
});

// A second copy (for example started at login while one is already running)
// cannot bind the port: leave quietly instead of crashing.
server.on('error', (err) => {
  if (err && err.code === 'EADDRINUSE') {
    console.log(`[agent] Already running on port ${PORT}; exiting this copy.`);
    process.exit(0);
  }
  console.error('[agent] Server error:', err && err.message);
});

// ── Graceful shutdown ────────────────────────────────────────────────────────

process.on('SIGINT', () => {
  console.log('\n[agent] Shutting down...');
  stopAllModules();
  process.exit(0);
});

process.on('SIGTERM', () => {
  stopAllModules();
  process.exit(0);
});

// ── Crash recovery ───────────────────────────────────────────────────────────

process.on('uncaughtException', (err) => {
  console.error('[agent] Uncaught exception:', err.message);
  offlineQueue.addLocalLog('error', 'Uncaught exception: ' + err.message);
  // Don't exit — try to recover
});

process.on('unhandledRejection', (reason) => {
  console.error('[agent] Unhandled rejection:', reason);
  offlineQueue.addLocalLog('error', 'Unhandled rejection: ' + reason);
});

module.exports = { app, AGENT_ID, AGENT_VERSION };
