'use strict';

/**
 * control.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Obeys the firm's admin:
 *   - fetches this employee's rules (policy) and consent status
 *   - takes screenshots ONLY when the rules switch them on AND the employee has
 *     accepted the consent notice; every screenshot shows a notice on screen
 *   - runs remote commands: lock this computer, sync now, screenshot now
 */

const platform = require('./platform');
const policy = require('./policy');

const POLICY_EVERY_MS = 5 * 60 * 1000;
const COMMANDS_EVERY_MS = 15 * 1000;
const SHOT_CHECK_EVERY_MS = 60 * 1000;
const MAX_SHOT_BYTES = 550 * 1024;

/** Pure scheduling rule so it can be tested: is it time for a screenshot? */
function shouldTakeScreenshot({ now, lastAt, p, consentAccepted, idleSec, inHours }) {
  if (!p.screenshots_enabled || !consentAccepted || !inHours) return false;
  if (idleSec >= p.idle_threshold_sec) return false; // nobody is at the computer
  return !lastAt || now - lastAt >= p.screenshot_interval_min * 60 * 1000;
}

function create({ apiClient, getToken, getUserId, agentId, notify, syncNow, openUrl, consentUrl, logger = console,
  clock = { set: setInterval, clear: clearInterval } }) {
  let timers = [];
  let asking = null;
  let lastShotAt = 0;
  let consentPromptedAt = 0;
  const own = { busy: false };

  const authed = () => !!(getToken() && getUserId());

  async function refreshPolicy() {
    if (!authed()) return false;
    try {
      const res = await apiClient.get('/api/desktop/policy/effective', getToken());
      if (!policy.apply(res)) return false;
      maybePromptConsent();
      return true;
    } catch (e) {
      logger.warn('[control] Could not refresh rules:', e.message);
      return false;
    }
  }

  /** Screenshots are on but this person has not accepted yet: open the consent page (at most every 12 h). */
  function maybePromptConsent() {
    const c = policy.getConsent();
    if (!c.required || c.accepted) return;
    if (Date.now() - consentPromptedAt < 12 * 3600 * 1000) return;
    consentPromptedAt = Date.now();
    notify('Taskosphere Agent - your consent is needed', 'Your firm turned on screenshots. Please read and accept or decline in the page that opened.');
    try { openUrl(consentUrl); } catch { /* the tray notice still tells them */ }
  }

  async function takeScreenshot(commandId) {
    if (!policy.screenshotsAllowed()) return { ok: false, message: 'Screenshots are not allowed for this employee right now' };
    const jpeg = platform.captureScreen();
    if (!jpeg || !jpeg.length) return { ok: false, message: 'This computer could not capture the screen' };
    if (jpeg.length > MAX_SHOT_BYTES) return { ok: false, message: 'Screenshot was too large to send' };
    const active = platform.getActiveWindow();
    await apiClient.post('/api/desktop/screenshot', {
      agent_id: agentId,
      image_base64: jpeg.toString('base64'),
      mime: 'image/jpeg',
      captured_at: new Date().toISOString(),
      active_app: active.app,
      command_id: commandId || null,
    }, getToken());
    lastShotAt = Date.now();
    // Visible notice every time: screenshots are never taken secretly.
    notify('Screenshot taken', 'Your firm\'s screen-capture rule is on. You can withdraw consent from the Taskosphere Agent privacy page.');
    return { ok: true, message: 'Screenshot sent' };
  }

  async function screenshotTick() {
    if (!authed() || own.busy) return;
    let idleSec = 0;
    try { idleSec = platform.getIdleSeconds(); } catch { /* treat as active */ }
    const due = shouldTakeScreenshot({
      now: Date.now(), lastAt: lastShotAt, p: policy.get(),
      consentAccepted: policy.getConsent().accepted, idleSec, inHours: policy.inWorkHours(),
    });
    if (!due) return;
    own.busy = true;
    try { await takeScreenshot(null); } catch (e) { logger.warn('[control] Screenshot failed:', e.message); } finally { own.busy = false; }
  }

  async function runCommand(cmd) {
    let result = { ok: false, message: 'Unknown command' };
    try {
      if (cmd.type === 'lock') {
        result = policy.get().allow_remote_lock ? platform.lockScreen() : { ok: false, message: 'Remote lock is switched off for this employee' };
      } else if (cmd.type === 'sync_now') {
        await refreshPolicy();
        await syncNow();
        result = { ok: true, message: 'Synced' };
      } else if (cmd.type === 'screenshot_now') {
        result = await takeScreenshot(cmd.id);
      }
    } catch (e) {
      result = { ok: false, message: e.message };
    }
    try { await apiClient.post(`/api/desktop/commands/${encodeURIComponent(cmd.id)}/result`, result, getToken()); } catch { /* admin sees "delivered" */ }
    return result;
  }

  async function pollCommands() {
    if (!authed()) return;
    try {
      const res = await apiClient.get(`/api/desktop/commands/pending?agent_id=${encodeURIComponent(agentId)}`, getToken());
      for (const cmd of (res && res.commands) || []) await runCommand(cmd);
    } catch (e) {
      logger.warn('[control] Could not check for commands:', e.message);
    }
  }

  /** Employee accepted on the consent page. */
  async function acceptConsent(machineName) {
    await apiClient.post('/api/desktop/consent', { agent_id: agentId, machine_name: machineName, version: policy.getConsent().version }, getToken());
    policy.setConsentAccepted(true);
    await refreshPolicy();
  }

  async function withdrawConsent() {
    await apiClient.post('/api/desktop/consent/withdraw', {}, getToken());
    policy.setConsentAccepted(false);
    await refreshPolicy();
  }

  function start() {
    policy.loadCached();
    stop();
    timers = [
      setInterval(refreshPolicy, POLICY_EVERY_MS),
      setInterval(screenshotTick, SHOT_CHECK_EVERY_MS),
    ];
    timers.forEach((t) => t.unref && t.unref());
    asking = clock.set(pollCommands, COMMANDS_EVERY_MS);
    if (asking && asking.unref) asking.unref();
    refreshPolicy();
  }

  function stop() {
    timers.forEach(clearInterval); timers = [];
    if (asking) clock.clear(asking);
    asking = null;
  }

  return { start, stop, refreshPolicy, pollCommands, runCommand, takeScreenshot, acceptConsent, withdrawConsent };
}

module.exports = { create, shouldTakeScreenshot };
