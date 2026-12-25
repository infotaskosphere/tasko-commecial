'use strict';

/**
 * policy.js
 * ─────────────────────────────────────────────────────────────────────────────
 * The rules the firm set for THIS employee (what to track, idle threshold,
 * work hours, screenshots). Fetched from /api/desktop/policy/effective,
 * cached encrypted so the rules still apply while offline.
 */

const path = require('path');
const secureStore = require('./secureStore');

const DEFAULTS = {
  track_activity: true, track_browser: true, track_usb: true,
  track_files: false, track_security: false, track_titles: false,
  idle_threshold_sec: 60,
  work_hours_only: false, work_start: '09:00', work_end: '19:00', work_days: [0, 1, 2, 3, 4, 5],
  screenshots_enabled: false, screenshot_interval_min: 15, retention_days: 30,
  allow_remote_lock: true, productive_apps: [], unproductive_apps: [], report_interval_sec: 60,
};

let current = { ...DEFAULTS };
let consent = { required: false, accepted: false, version: '1', text: null };
let listeners = [];

function cacheFile() { return path.join(secureStore.dataDir(), 'policy.json'); }

function loadCached() {
  const c = secureStore.readJson(cacheFile(), null);
  if (c && c.policy) { current = { ...DEFAULTS, ...c.policy }; consent = { ...consent, ...(c.consent || {}) }; }
  return current;
}

function apply(response) {
  if (!response || !response.policy) return false;
  current = { ...DEFAULTS, ...response.policy };
  consent = { ...consent, ...(response.consent || {}) };
  try { secureStore.writeJson(cacheFile(), { policy: current, consent, saved_at: new Date().toISOString() }); } catch { /* best effort */ }
  listeners.forEach((fn) => { try { fn(current); } catch { /* listener errors never stop the agent */ } });
  return true;
}

/** Day index Mon=0..Sun=6 and minutes since midnight in the computer's local time. */
function localParts(now = new Date()) {
  return { day: (now.getDay() + 6) % 7, minutes: now.getHours() * 60 + now.getMinutes() };
}
function toMinutes(hhmm) { const [h, m] = String(hhmm).split(':').map(Number); return h * 60 + (m || 0); }

/** True when the rules allow tracking at this moment (work-hours rule). */
function inWorkHours(now = new Date(), p = current) {
  if (!p.work_hours_only) return true;
  const { day, minutes } = localParts(now);
  if (!p.work_days.includes(day)) return false;
  return minutes >= toMinutes(p.work_start) && minutes < toMinutes(p.work_end);
}

function allows(kind, now = new Date()) {
  const key = { activity: 'track_activity', browser: 'track_browser', usb: 'track_usb', files: 'track_files', security: 'track_security' }[kind];
  return (key ? current[key] : true) && inWorkHours(now);
}

/** productive | unproductive | neutral for an application name, from the firm's lists. */
function classifyApp(name) {
  const n = String(name || '').toLowerCase();
  if (!n) return 'neutral';
  if (current.unproductive_apps.some((a) => n.includes(a))) return 'unproductive';
  if (current.productive_apps.some((a) => n.includes(a))) return 'productive';
  return 'neutral';
}

function onChange(fn) { listeners.push(fn); }

module.exports = {
  DEFAULTS, loadCached, apply, inWorkHours, allows, classifyApp, onChange,
  get: () => current,
  getConsent: () => consent,
  screenshotsAllowed: () => !!(current.screenshots_enabled && consent.accepted && inWorkHours()),
  setConsentAccepted: (v) => { consent = { ...consent, accepted: !!v }; },
};
