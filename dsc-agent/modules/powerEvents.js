'use strict';

/**
 * "This computer was turned on" — the desktop app tells OneNexa when its computer was switched on (the time Windows
 * started, worked out from how long the computer has been up) and when it woke from sleep. OneNexa sends the
 * e-mail and WhatsApp alerts.
 *
 * Each start is reported once: the boot time is remembered on disk, so restarting or updating the app during the day
 * does not report it again. An app installed or first started long after the computer came on (more than an hour)
 * does not report that start, because "turned on at" would then be news to nobody. Events wait in a small queue on
 * disk until OneNexa confirms them, so a computer that starts before the internet is up still reports.
 *
 * Self-contained, with the computer as the source of truth: it can move unchanged into the full desktop software.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');

const TICK_MS = 30 * 1000;
const WAKE_GAP_MS = 3 * 60 * 1000;          // a tick more than 3 minutes late: the computer was asleep
const REPORT_IF_UP_LESS_THAN_MS = 60 * 60 * 1000;
const SAME_BOOT_MS = 2 * 60 * 1000;         // the boot time drifts by a few seconds between readings
const MAX_QUEUE = 50;

function stateFile() {
  const dir = process.env.TASKOSPHERE_AGENT_DATA_DIR || (process.platform === 'win32'
    ? path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'TaskosphereAgent')
    : path.join(os.homedir(), '.taskosphere-agent'));
  try { fs.mkdirSync(dir, { recursive: true }); } catch { /* read-only: nothing is remembered */ }
  return path.join(dir, 'power.json');
}

function load() {
  try { return JSON.parse(fs.readFileSync(stateFile(), 'utf8')); } catch { return { lastBootAt: null, queue: [] }; }
}
function save(s) {
  try { fs.writeFileSync(stateFile(), JSON.stringify({ lastBootAt: s.lastBootAt, queue: (s.queue || []).slice(-MAX_QUEUE) })); } catch { /* best effort */ }
}

/**
 * @param {object} o
 * @param {(event: object) => Promise<boolean>} o.send   resolves true once OneNexa has the event
 * @param {() => boolean} o.ready                        signed in and able to send
 * @param {() => number} [o.now]                         for tests
 * @param {() => number} [o.uptimeMs]                    for tests
 */
function create({ send, ready, agentId, now = Date.now, uptimeMs = () => os.uptime() * 1000, logger = console }) {
  const state = load();
  state.queue = Array.isArray(state.queue) ? state.queue : [];
  let lastTick = now();
  let timer = null;
  let flushing = false;

  function queue(kind, atMs) {
    state.queue.push({ agent_id: agentId, kind, at: new Date(atMs).toISOString(), machine_name: os.hostname(), os_user: os.userInfo().username });
    save(state);
  }

  /** The start of this Windows session: report it once. */
  function checkBoot() {
    const up = uptimeMs();
    const bootAt = now() - up;
    if (state.lastBootAt && Math.abs(bootAt - state.lastBootAt) < SAME_BOOT_MS) return false;   // already reported
    state.lastBootAt = bootAt;
    if (up > REPORT_IF_UP_LESS_THAN_MS) { save(state); return false; }                       // app started much later
    queue('boot', bootAt);
    logger.log(`[power] This computer was turned on at ${new Date(bootAt).toLocaleString()}`);
    return true;
  }

  async function flush() {
    if (flushing || !state.queue.length || !ready()) return;
    flushing = true;
    try {
      while (state.queue.length) {
        const ev = state.queue[0];
        let ok = false;
        try { ok = await send(ev); } catch { ok = false; }
        if (!ok) break;                                    // offline or refused: keep it and try at the next tick
        state.queue.shift();
        save(state);
      }
    } finally { flushing = false; }
  }

  async function tick() {
    const t = now();
    if (t - lastTick > WAKE_GAP_MS) {
      // A new boot (the computer was off, not asleep) shows as a new boot time; anything else is waking up.
      if (!checkBoot()) queue('wake', t);
    }
    lastTick = t;
    await flush();
  }

  return {
    start() {
      checkBoot();
      flush();
      timer = setInterval(() => { tick().catch(() => {}); }, TICK_MS);
      if (timer.unref) timer.unref();
    },
    stop() { if (timer) clearInterval(timer); timer = null; },
    tick, flush, checkBoot,
    _state: () => state,
  };
}

module.exports = { create, _stateFile: stateFile };
