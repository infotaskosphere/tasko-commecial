'use strict';

/**
 * idleDetector.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Detects user idle time (Windows GetLastInputInfo, macOS HIDIdleTime, Linux xprintidle / GNOME).
 *
 * Idle = no keyboard or mouse input for a configurable threshold (default: 60s).
 * Used by the productivity engine to separate active vs idle time.
 */

const platform = require('./platform');
const policy   = require('./policy');

let idleThreshold  = 60;  // seconds
let lastActiveTime = Date.now();
let totalIdleSeconds   = 0;
let totalActiveSeconds = 0;
let lastTickTime       = Date.now();
let isRunning          = false;
let tickTimer          = null;
let lastIdleSec        = 0;      // the latest reading, so others can ask "idle right now?" without asking the computer again
const listeners        = [];     // fn(idleSec, atMs) for every reading (the idle-period recorder listens here)

// ── Idle seconds (Windows, macOS, Linux: see platform.js) ───────────────────

function getIdleSeconds() {
  return platform.getIdleSeconds();
}

// ── Tick ─────────────────────────────────────────────────────────────────────

function tick() {
  const now     = Date.now();
  const elapsed = (now - lastTickTime) / 1000;
  lastTickTime  = now;

  const idleSec = getIdleSeconds();
  lastIdleSec = idleSec;
  listeners.forEach((fn) => { try { fn(idleSec, now); } catch { /* a listener never stops the detector */ } });
  if (!policy.allows('activity')) return; // outside the firm's work hours / tracking switched off

  if (idleSec >= threshold()) {
    totalIdleSeconds += elapsed;
  } else {
    totalActiveSeconds += elapsed;
    lastActiveTime = now;
  }
}

// ── Public API ───────────────────────────────────────────────────────────────

function start(thresholdSec = 60, intervalMs = 5000) {
  if (isRunning) return;
  idleThreshold = thresholdSec;
  isRunning     = true;
  lastTickTime  = Date.now();
  tickTimer     = setInterval(tick, intervalMs);
  console.log(`[idle] Detector started (threshold: ${thresholdSec}s, poll: ${intervalMs / 1000}s)`);
}

function stop() {
  if (tickTimer) clearInterval(tickTimer);
  isRunning = false;
}

/** The firm's idle limit for this employee (falls back to the start() value). */
function threshold() {
  return policy.get().idle_threshold_sec || idleThreshold;
}

function getMetrics() {
  const idleSec = getIdleSeconds();
  return {
    idleSeconds:       Math.round(totalIdleSeconds),
    activeSeconds:     Math.round(totalActiveSeconds),
    currentIdleSec:    Math.round(idleSec),
    isIdle:            idleSec >= threshold(),
    idleThreshold:     threshold(),
    lastActiveTime:    new Date(lastActiveTime).toISOString(),
  };
}

/** Idle right now, from the last reading (no new question to the computer). */
function isIdleNow() { return lastIdleSec >= threshold(); }
function onSample(fn) { listeners.push(fn); }

/** Today's totals, kept on disk so a restart of the agent does not lose the morning. */
function exportState() { return { idleSeconds: totalIdleSeconds, activeSeconds: totalActiveSeconds }; }
function importState(st) {
  if (!st) return;
  totalIdleSeconds   = Number(st.idleSeconds) || 0;
  totalActiveSeconds = Number(st.activeSeconds) || 0;
}

function reset() {
  totalIdleSeconds   = 0;
  totalActiveSeconds = 0;
  lastActiveTime     = Date.now();
  lastTickTime       = Date.now();
}

module.exports = { start, stop, getMetrics, reset, isIdleNow, onSample, exportState, importState, _tick: tick };
