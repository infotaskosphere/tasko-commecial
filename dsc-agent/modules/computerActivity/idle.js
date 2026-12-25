'use strict';

/**
 * idle.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Records WHEN the keyboard and mouse were not being used, not only how long in total.
 *
 * The idle detector already asks the computer every few seconds "how long since the last key or mouse movement?".
 * Each answer is fed here. When that number passes the firm's idle limit a period starts (at the moment the
 * input really stopped, not when we noticed); when it drops again the period ends and is reported once.
 *
 * Only "was the keyboard or mouse used" is known. What was typed or clicked is never seen.
 */

const MIN_PERIOD_SEC = 60;

function create({ emit, threshold, now = Date.now, activeApp = () => null }) {
  let current = null;            // { start, app }
  let lastSample = null;         // { at, idleSec }

  function close(endMs) {
    if (!current) return;
    const seconds = Math.round((endMs - current.start) / 1000);
    if (seconds >= MIN_PERIOD_SEC) {
      emit({ k: 'idle', t: new Date(current.start).toISOString(), end: new Date(endMs).toISOString(), seconds, app: current.app || undefined });
    }
    current = null;
  }

  /** @param idleSec seconds since the last key/mouse use, as the computer says */
  function sample(idleSec, at = now()) {
    const limit = Math.max(threshold(), MIN_PERIOD_SEC);
    if (!current && idleSec >= limit) {
      current = { start: at - idleSec * 1000, app: activeApp() };
    } else if (current && idleSec < limit) {
      close(at - idleSec * 1000);          // input came back: it resumed `idleSec` ago
    }
    lastSample = { at, idleSec };
  }

  /** The computer slept, was switched off or the agent stopped: end any open period where it was last seen. */
  function interrupt(atMs) {
    close(atMs != null ? atMs : (lastSample ? lastSample.at : now()));
  }

  return { sample, interrupt, _open: () => current };
}

module.exports = { create, MIN_PERIOD_SEC };
