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

// ── Idle seconds (Windows, macOS, Linux: see platform.js) ───────────────────

function getIdleSeconds() {
  return platform.getIdleSeconds();
}

// ── Tick ─────────────────────────────────────────────────────────────────────

function tick() {
  const now     = Date.now();
  const elapsed = (now - lastTickTime) / 1000;
  lastTickTime  = now;

  if (!policy.allows('activity')) return; // outside the firm's work hours / tracking switched off
  const idleSec = getIdleSeconds();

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

function reset() {
  totalIdleSeconds   = 0;
  totalActiveSeconds = 0;
  lastActiveTime     = Date.now();
  lastTickTime       = Date.now();
}

module.exports = { start, stop, getMetrics, reset };
