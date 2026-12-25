'use strict';

/**
 * activityTracker.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Tracks active window / application usage (Windows, macOS, Linux/X11).
 * Accumulates per-app time and pushes a report to the Taskosphere backend
 * at a configurable interval.
 *
 * Works silently in the background. No keylogging — only window titles and
 * process names are captured for productivity monitoring.
 */

const os           = require('os');
const platform     = require('./modules/platform');
const policy       = require('./modules/policy');
const config       = require('./config');
const apiClient    = require('./apiClient');
const idleDetector = require('./modules/idleDetector');
const appCatalog   = require('./modules/computerActivity/apps');
const { localDate } = require('./modules/computerActivity/util');

// ── State ─────────────────────────────────────────────────────────────────────
const appSeconds = {};   // { [friendly name]: { name, process, group, windowTitle, titles, seconds, count } }
let day          = localDate();   // the computer's own day the numbers above belong to
const listeners  = [];   // fn({ app, title, idle, at }) for every look at the front window
let lastTick     = Date.now();
let isRunning    = false;
let token        = null;
let userId       = null;
let collectTimer = null;
let pushTimer    = null;

// ── Helpers ───────────────────────────────────────────────────────────────────
function formatSeconds(s) {
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

// ── Foreground app + title (Windows, macOS, Linux/X11: see modules/platform.js) ─
function getActiveWindowInfo() {
  return platform.getActiveWindow();
}

// ── Collect one tick ──────────────────────────────────────────────────────────
function collectTick() {
  const now     = Date.now();
  const elapsed = (now - lastTick) / 1000;
  lastTick      = now;

  const { app, title } = getActiveWindowInfo();
  const isIdle = idleDetector.isIdleNow();
  listeners.forEach((fn) => { try { fn({ app, title, idle: isIdle, at: now }); } catch { /* a listener never stops the tracker */ } });

  if (!policy.allows('activity')) return; // firm's rule for this employee: not tracked now
  if (isIdle) return;                      // time with no keyboard or mouse use is idle time, not time in an app

  // "WINWORD" and "Acrobat" are shown as what people call them ("Microsoft Word", "Adobe Acrobat").
  const { name, group } = appCatalog.resolveApp(app, title);
  const key = name.toLowerCase();
  if (!appSeconds[key]) {
    appSeconds[key] = { name, process: app, group, windowTitle: title, titles: {}, seconds: 0, count: 0 };
  }
  const a = appSeconds[key];
  a.seconds += elapsed;
  a.count   += 1;
  a.windowTitle = title; // keep most recent title
  if (group !== 'Browser' && title) {            // which document / Tally company was open (the page title of a browser is in the history instead)
    const t = appCatalog.keepTitle(title);
    if (a.titles[t] !== undefined || Object.keys(a.titles).length < 40) a.titles[t] = (a.titles[t] || 0) + elapsed;
  }
}

// ── Build report object ───────────────────────────────────────────────────────
function getReport() {
  const withTitles = policy.get().track_titles === true;
  const topApps = Object.values(appSeconds)
    .filter(a => a.seconds > 2)
    .sort((a, b) => b.seconds - a.seconds)
    .map(a => {
      // the firm's lists may name the program either way ("winword" or "word")
      const byProcess = policy.classifyApp(a.process);
      const entry = {
        name:    a.name,
        process: a.process,
        group:   a.group,
        category: byProcess !== 'neutral' ? byProcess : policy.classifyApp(a.name),
        seconds: Math.round(a.seconds),
        human:   formatSeconds(a.seconds),
      };
      if (withTitles && a.group !== 'Browser') {
        entry.titles = Object.entries(a.titles).sort((x, y) => y[1] - x[1]).slice(0, 5)
          .filter(([, secs]) => secs >= 10).map(([title, secs]) => ({ title, seconds: Math.round(secs) }));
      }
      return entry;
    });

  const activeSeconds = topApps.reduce((s, a) => s + a.seconds, 0);

  return {
    date:          day,
    machine:       os.hostname(),
    totalActive:   formatSeconds(activeSeconds),
    activeSeconds,
    topApps,
    source:        'taskosphere-agent',
  };
}

/** A new day on this computer: start counting from zero (the old day was already sent). */
function reset(newDay) {
  Object.keys(appSeconds).forEach((k) => delete appSeconds[k]);
  day = newDay || localDate();
  lastTick = Date.now();
}
function getDay() { return day; }
/** Kept on disk by the agent, so restarting it (an update) does not lose the morning's numbers. */
function exportState() { return { day, apps: appSeconds }; }
function importState(st) {
  if (!st || st.day !== localDate() || !st.apps) return false;
  Object.keys(appSeconds).forEach((k) => delete appSeconds[k]);
  Object.assign(appSeconds, st.apps);
  day = st.day;
  return true;
}
function onSample(fn) { listeners.push(fn); }

// ── Push report to backend ────────────────────────────────────────────────────
async function pushReport() {
  if (!token || !userId) {
    console.log('[activity] No auth — skipping push (run /activity/auth first)');
    return;
  }

  const report = getReport();
  if (report.topApps.length === 0) {
    console.log('[activity] Nothing to push yet');
    return;
  }

  try {
    const result = await apiClient.post('/api/activity/report', {
      user_id: userId,
      ...report,
    }, token);
    console.log('[activity] Report pushed:', report.topApps.length, 'apps,', result?.message || '');
  } catch (err) {
    console.error('[activity] Push failed:', err.message);
  }
}

// ── Public API ────────────────────────────────────────────────────────────────
function setAuth(t, uid) {
  token  = t;
  userId = uid;
  console.log('[activity] Auth set for user:', uid);
}

function start() {
  if (isRunning) return;
  isRunning   = true;
  lastTick    = Date.now();
  collectTimer = setInterval(collectTick, config.ACTIVITY_COLLECT_INTERVAL);
  pushTimer    = setInterval(pushReport,  config.ACTIVITY_PUSH_INTERVAL);
  console.log('[activity] Tracker started (collect every', config.ACTIVITY_COLLECT_INTERVAL / 1000, 's, push every', config.ACTIVITY_PUSH_INTERVAL / 1000, 's)');
}

function stop() {
  if (collectTimer) clearInterval(collectTimer);
  if (pushTimer)    clearInterval(pushTimer);
  isRunning = false;
  console.log('[activity] Tracker stopped');
}

module.exports = { start, stop, setAuth, getReport, pushReport, reset, getDay, exportState, importState, onSample, _tick: collectTick };
