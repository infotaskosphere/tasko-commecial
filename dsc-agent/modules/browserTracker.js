'use strict';

/**
 * browserTracker.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Tracks browser tab activity for Chrome, Edge, and Firefox on Windows.
 *
 * Only captures:
 *   - Domain name (e.g. "google.com")
 *   - Page title
 *   - Visit duration (seconds)
 *   - Visit count
 *
 * Never captures page content, passwords, clipboard, or form data.
 *
 * Uses PowerShell to read browser window titles (which contain page titles).
 * Falls back to parsing browser history SQLite files for domains.
 */

const { execFileSync } = require('child_process');
const platform     = require('./platform');
const policy       = require('./policy');
const fs           = require('fs');
const path         = require('path');
const os           = require('os');
const { localDate } = require('./computerActivity/util');

// ── State ────────────────────────────────────────────────────────────────────
const visitLog      = {};   // { [domain]: { domain, title, seconds, count, lastTitle } }
let   lastDomain    = null;
let   lastTickTime  = Date.now();
let   day           = localDate();    // the computer's own day the numbers belong to
let   resolver      = null;           // fn(windowTitle) -> domain|null, from the browser history (computerActivity)
let   isRunning     = false;
let   collectTimer  = null;

// ── Helpers ──────────────────────────────────────────────────────────────────

/**
 * Extract domain from a window title.
 * Browser windows typically show: "Page Title - Google Chrome"
 * or "Page Title — Mozilla Firefox" or "Page Title - Microsoft​ Edge"
 * We can't reliably extract URL from title alone, so we use
 * the domain from the title or fall back to a generic tracker.
 */
function extractDomainFromTitle(title) {
  if (!title) return null;

  // Common patterns in browser titles that include the domain
  // e.g. "Gmail - Google Chrome", "youtube.com - Microsoft Edge"
  const domainPatterns = [
    /([a-zA-Z0-9][a-zA-Z0-9-]*\.(?:com|org|net|edu|gov|io|co|in|us|uk|dev|app|ai|me|tv|info|biz|xyz|tech|online|store|blog|shop|site|cloud|pro|app))\b/i,
  ];

  for (const pattern of domainPatterns) {
    const match = title.match(pattern);
    if (match) return match[1].toLowerCase();
  }
  return null;
}

const BROWSERS = [
  ['google-chrome', 'chrome'], ['google chrome', 'chrome'], ['chromium', 'chrome'], ['chrome', 'chrome'],
  ['msedge', 'edge'], ['microsoftedge', 'edge'], ['microsoft edge', 'edge'],
  ['firefox', 'firefox'], ['brave', 'brave'], ['opera', 'opera'], ['vivaldi', 'vivaldi'], ['safari', 'safari'], ['arc', 'arc'],
];

/** Which browser (if any) the active application is, from its process / app name. */
function browserOf(appName) {
  const n = String(appName || '').toLowerCase().replace(/\.exe$/, '');
  if (n === 'arc') return 'arc';
  const hit = BROWSERS.find(([key]) => key !== 'arc' && n.includes(key));
  return hit ? hit[1] : null;
}

/**
 * Detect if the active window is a known browser (Windows, macOS, Linux).
 * Returns { browser: 'chrome'|'edge'|...|null, title: string, app: string }
 */
function getActiveBrowserInfo() {
  const { app, title } = platform.getActiveWindow();
  return { browser: browserOf(app), title: String(title || '').trim(), app };
}

/**
 * The page address. Windows: UI Automation on the focused control (works when
 * the address bar is focused). macOS: asked from the browser itself. Elsewhere
 * the domain is read from the window title.
 */
function getActiveUrl(browser, app) {
  if (!browser) return null;
  if (process.platform === 'darwin') return platform.getBrowserUrl(app || browser);
  if (process.platform !== 'win32') return null;

  try {
    const ps = String.raw`
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$focused = [System.Windows.Automation.AutomationElement]::FocusedElement
if ($focused -ne $null) {
    $name = $focused.Current.Name
    if ($name -match '^https?://') { Write-Output $name } else { Write-Output "" }
} else { Write-Output "" }
`;
    const encoded = Buffer.from(ps, 'utf16le').toString('base64');
    const out = execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
      { timeout: 2500, windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
    if (out && out.match(/^https?:\/\//)) return out;
  } catch {}

  return null;
}

function extractDomain(url) {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./, '');
  } catch {
    return null;
  }
}

// ── Collect one tick ─────────────────────────────────────────────────────────

function collectTick() {
  const now     = Date.now();
  const elapsed = (now - lastTickTime) / 1000;
  lastTickTime  = now;

  if (!policy.allows('browser')) { lastDomain = null; return; }
  const { browser, title, app } = getActiveBrowserInfo();
  if (!browser) {
    lastDomain = null;
    return;
  }

  // The real address when the address bar was read; else the site the browser's own history says this page title
  // belongs to; else a guess from the words in the title.
  const url    = getActiveUrl(browser, app);
  let fromHistory = null;
  if (!url && resolver) { try { fromHistory = resolver(title); } catch { fromHistory = null; } }
  const domain = url ? extractDomain(url) : (fromHistory || extractDomainFromTitle(title));

  if (!domain) {
    lastDomain = null;
    return;
  }

  if (!visitLog[domain]) {
    visitLog[domain] = { domain, title: '', seconds: 0, count: 0, lastTitle: '' };
  }

  visitLog[domain].seconds   += elapsed;
  visitLog[domain].count     += 1;
  visitLog[domain].lastTitle  = title;
  lastDomain = domain;
}

// ── Build report ─────────────────────────────────────────────────────────────

function getReport() {
  const topDomains = Object.values(visitLog)
    .filter(v => v.seconds > 2)
    .sort((a, b) => b.seconds - a.seconds)
    .map(v => ({
      domain:  v.domain,
      seconds: Math.round(v.seconds),
      count:   v.count,
      title:   v.lastTitle,
    }));

  const totalBrowseSeconds = topDomains.reduce((s, v) => s + v.seconds, 0);

  return {
    date:               day,
    topDomains,
    totalBrowseSeconds: Math.round(totalBrowseSeconds),
    visits:             topDomains,
  };
}

function resetReport(newDay) {
  Object.keys(visitLog).forEach(k => delete visitLog[k]);
  lastDomain   = null;
  lastTickTime = Date.now();
  day          = newDay || localDate();
}

function setDomainResolver(fn) { resolver = fn; }
function exportState() { return { day, visitLog }; }
function importState(st) {
  if (!st || st.day !== localDate() || !st.visitLog) return false;
  Object.keys(visitLog).forEach(k => delete visitLog[k]);
  Object.assign(visitLog, st.visitLog);
  day = st.day;
  return true;
}

// ── Public API ───────────────────────────────────────────────────────────────

function start(intervalMs = 5000) {
  if (isRunning) return;
  isRunning    = true;
  lastTickTime = Date.now();
  collectTimer = setInterval(collectTick, intervalMs);
  console.log('[browser] Tracker started (collect every', intervalMs / 1000, 's)');
}

function stop() {
  if (collectTimer) clearInterval(collectTimer);
  isRunning = false;
  console.log('[browser] Tracker stopped');
}

module.exports = { start, stop, getReport, resetReport, browserOf, extractDomainFromTitle, setDomainResolver, exportState, importState, _tick: collectTick };
