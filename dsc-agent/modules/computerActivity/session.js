'use strict';

/**
 * session.js
 * ─────────────────────────────────────────────────────────────────────────────
 * When the computer was turned on, turned off, put to sleep, woken, locked and unlocked.
 *
 *   turned on / off   Windows writes these to its own System log (events 6005 start, 6006 clean stop, 6008 stop
 *                     after a power cut). The log can be read by an ordinary user. After a power cut Windows
 *                     does not know the exact moment, so the last time this agent was seen alive is used and
 *                     the event says approx. On macOS / Linux the start is worked out from uptime.
 *   sleep / wake      the agent notices it was not running for a few minutes in the middle of a session.
 *   lock / unlock     the Windows lock screen (LogonUI) being up.
 *
 * Needs no administrator rights. Persistent bits live in `state` (kept by the caller).
 */

const util = require('./util');

const GAP_MS = 3 * 60 * 1000;

function create({ emit, platformApi, now = Date.now, uptimeMs = () => require('os').uptime() * 1000, state = {}, onGap = () => {}, platform = process.platform }) {
  const s = state;
  s.seenPower = s.seenPower || [];
  let lastTick = null;
  let locked = null;

  /** Called often: remembers that the agent (and so the computer) is alive. */
  function heartbeat() { s.lastAlive = now(); }

  /** Sleep / wake / lock. Call every ~10 s. */
  function tick() {
    const t = now();
    if (lastTick != null && t - lastTick > GAP_MS) {
      onGap(lastTick);
      emit({ k: 'sleep', t: new Date(lastTick).toISOString(), end: new Date(t).toISOString(), seconds: Math.round((t - lastTick) / 1000) });
      emit({ k: 'wake', t: new Date(t).toISOString() });
      locked = null;                                   // the lock screen state before sleep is unknown now
    }
    lastTick = t;
    let now_locked = null;
    try { now_locked = platformApi.isScreenLocked(); } catch { now_locked = null; }
    if (now_locked === null || now_locked === undefined) return;
    if (locked !== null && now_locked !== locked) emit({ k: now_locked ? 'lock' : 'unlock', t: new Date(t).toISOString() });
    locked = now_locked;
  }

  /** Turned on / turned off, from the system log (Windows) or uptime (others). Call at start and every ~10 minutes. */
  function checkPower() {
    const t = now();
    if (platform === 'win32') {
      const since = new Date(s.lastPowerCheck ? s.lastPowerCheck - 5 * 60 * 1000 : util.localMidnight(t)).toISOString();
      let events = [];
      try { events = platformApi.getPowerLog(since) || []; } catch { events = []; }
      for (const ev of events) {
        const id = `${ev.id}|${ev.at}`;
        if (s.seenPower.includes(id)) continue;
        s.seenPower.push(id);
        if (ev.kind === 'on') emit({ k: 'power_on', t: ev.at });
        else if (ev.kind === 'off') emit({ k: 'power_off', t: ev.at, clean: true });
        else if (ev.kind === 'crash') {
          const last = s.lastAlive && s.lastAlive <= Date.parse(ev.at) ? s.lastAlive : Date.parse(ev.at);
          emit({ k: 'power_off', t: new Date(last).toISOString(), clean: false, approx: true });
        }
      }
      if (s.seenPower.length > 200) s.seenPower = s.seenPower.slice(-200);
      s.lastPowerCheck = t;
      return;
    }
    const boot = t - uptimeMs();
    if (s.lastBoot && Math.abs(boot - s.lastBoot) > 2 * 60 * 1000) {
      if (s.lastAlive) emit({ k: 'power_off', t: new Date(s.lastAlive).toISOString(), clean: false, approx: true });
      emit({ k: 'power_on', t: new Date(boot).toISOString() });
      s.lastBoot = boot;
    } else if (!s.lastBoot) {
      if (boot >= util.localMidnight(t)) emit({ k: 'power_on', t: new Date(boot).toISOString() });
      s.lastBoot = boot;
    }
  }

  return { tick, heartbeat, checkPower, _state: s };
}

module.exports = { create, GAP_MS };
