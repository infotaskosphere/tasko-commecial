'use strict';

/**
 * computerActivity: the whole of "what was done on this computer".
 *
 * One module that puts together the pieces next to it and talks to OneNexa through one call:
 *   files.js     folders and files created / changed / deleted (this computer, USB, cloud folders)
 *   history.js   websites visited, from the browsers' history
 *   idle.js      periods when the keyboard and mouse were not used
 *   session.js   turned on / off, sleep / wake, lock / unlock
 *   security.js  printing, antivirus off, VPN, new software, private browsing
 *   apps.js      friendly names for programs (Word, Excel, Tally, Genius ...)
 *
 * Every event goes (1) to a full local log on this computer and (2) to a capped queue that is sent to OneNexa in
 * batches. Each kind of event is only recorded when the firm's rule for this employee allows it (policy.js).
 * Never recorded: what is typed, what is inside a file or a page, passwords, the clipboard, the screen.
 */

const os = require('os');
const path = require('path');
const crypto = require('crypto');
const util = require('./util');
const appsMod = require('./apps');
const filesMod = require('./files');
const historyMod = require('./history');
const idleMod = require('./idle');
const sessionMod = require('./session');
const securityMod = require('./security');
const { createOutbox, createLocalLog } = require('./outbox');

// How many of each kind OneNexa is sent per day. The local log keeps everything; OneNexa keeps a capped summary.
const DAILY_CAP = {
  file_create: 800, file_modify: 600, file_delete: 500, folder_create: 300, folder_delete: 300,
  visit: 600, idle: 300, app_focus: 700, print: 300, default: 200,
};

// Which of the firm's switches decides each kind.
const SWITCH_OF = {
  file_create: 'files', file_modify: 'files', file_delete: 'files', folder_create: 'files', folder_delete: 'files',
  visit: 'browser', incognito: 'browser',
  idle: 'activity', app_focus: 'activity', sleep: 'activity', wake: 'activity', lock: 'activity', unlock: 'activity',
  power_on: 'power', power_off: 'power',
  print: 'security', av_off: 'security', av_on: 'security', vpn: 'security', software_install: 'security',
};

const MIN_FOCUS_SEC = 15;

function create({
  send, ready = () => true, agentId, policy, platformApi, now = Date.now, dataDir, secure, logger = console,
  loadSql, fsx, watchFn, platform = process.platform, env = process.env, home = os.homedir(), intervals = {},
  timers = { set: setInterval, clear: clearInterval },
}) {
  const stateFile = path.join(dataDir, 'computer-activity-state.json');
  const state = secure.readJson(stateFile, {}) || {};
  state.session = state.session || {};
  state.security = state.security || {};
  state.history = state.history || {};
  const every = { drives: 30000, history: 60000, tick: 10000, beat: 30000, flush: 20000, av: 300000, vpn: 120000, software: 3600000, power: 600000, ...intervals };

  const outbox = createOutbox({ file: path.join(dataDir, 'computer-activity-outbox.json'), read: secure.readJson, write: secure.writeJson });
  const localLog = createLocalLog({
    dir: path.join(dataDir, 'activity-log'), encrypt: secure.encrypt, decrypt: secure.decrypt, now,
    retentionDays: () => (policy.get().retention_days || 30), localDate: util.localDate,
  });

  const counts = {};                                  // today, kind -> number accepted
  let countDay = util.localDate(now());
  const droppedToday = {};
  let sentCounter = 0;

  const allowedNow = (sw) => {
    if (sw === 'power') return !!policy.get().track_activity;                // turned on/off matters outside work hours too
    return policy.allows(sw);
  };

  function emit(ev) {
    const day = util.localDate(now());
    if (day !== countDay) { countDay = day; Object.keys(counts).forEach((k) => delete counts[k]); Object.keys(droppedToday).forEach((k) => delete droppedToday[k]); }
    const sw = SWITCH_OF[ev.k];
    if (!sw || !allowedNow(sw)) return;
    const t = ev.t || new Date(now()).toISOString();
    const full = { ...ev, t };
    if (full.title !== undefined && !policy.get().track_titles) delete full.title;
    full.id = util.eventId(full.k, t, full.path || full.url || full.document || full.name || full.app || full.adapter || full.product || '');
    localLog.append(full);
    const cap = DAILY_CAP[full.k] != null ? DAILY_CAP[full.k] : DAILY_CAP.default;
    if ((counts[full.k] || 0) >= cap) { droppedToday[full.k] = (droppedToday[full.k] || 0) + 1; return; }
    counts[full.k] = (counts[full.k] || 0) + 1;
    outbox.push(full);
  }

  // ── pieces ─────────────────────────────────────────────────────────────────
  const files = filesMod.create({ emit, fsx, watchFn, platform, logger, now });
  const history = historyMod.create({ platform, env, home, fsx, now, loadSql, state: state.history, logger });
  const sessionState = state.session;
  const idle = idleMod.create({ emit, threshold: () => policy.get().idle_threshold_sec || 60, now, activeApp: () => (focus ? focus.app : null) });
  const session = sessionMod.create({ emit, platformApi, now, state: sessionState, platform, onGap: (at) => { idle.interrupt(at); closeFocus(at); } });
  const security = securityMod.create({ emit, platformApi, now, state: state.security, isPrivateWindow: appsMod.isPrivateWindow });

  // ── foreground program segments ("when was Tally in front") ────────────────
  let focus = null;      // { app, group, title, key, start }
  function closeFocus(endMs) {
    if (!focus) return;
    const seconds = Math.round((endMs - focus.start) / 1000);
    if (seconds >= MIN_FOCUS_SEC) {
      emit({ k: 'app_focus', t: new Date(focus.start).toISOString(), app: focus.app, group: focus.group, title: focus.group === 'Browser' ? undefined : focus.title || undefined, seconds });
    }
    focus = null;
  }

  /** The foreground window, as seen by the activity tracker every few seconds. */
  function noteWindow({ app, title, idle: isIdle = false, at = now() }) {
    const r = appsMod.resolveApp(app, title);
    security.noteWindow({ app, title, browser: r.group === 'Browser' ? r.name : null });
    if (isIdle || !app || /^unknown$/i.test(app)) { closeFocus(at); return; }
    const t = r.group === 'Browser' ? '' : appsMod.keepTitle(title);
    const key = `${r.name}|${t}`;
    if (focus && focus.key === key) return;
    closeFocus(at);
    focus = { app: r.name, group: r.group, title: t, key, start: at };
  }

  /** Called with every "seconds since last key or mouse use" reading from the idle detector. */
  function noteIdleSample(idleSec, at = now()) { idle.sample(idleSec, at); }

  // ── delivery ───────────────────────────────────────────────────────────────
  let flushing = false;
  async function flush() {
    if (flushing || !ready()) return false;
    const batch = outbox.peek(100);
    if (!batch.length && !Object.keys(droppedToday).length) return true;
    flushing = true;
    try {
      const ok = await send({
        batch_id: `${agentId}-${Date.now()}-${(sentCounter += 1)}-${crypto.randomBytes(3).toString('hex')}`,
        events: batch, dropped: { ...droppedToday }, outbox_dropped: outbox.takeDropped(), date: countDay,
      });
      if (ok) { outbox.ack(batch.length); Object.keys(droppedToday).forEach((k) => delete droppedToday[k]); outbox.persist(); return outbox.size() === 0; }
    } catch (e) { logger.warn && logger.warn('[computer-activity] Could not send yet:', e.message); }
    finally { flushing = false; }
    return false;
  }

  function persistState() {
    try { secure.writeJson(stateFile, state); } catch { /* best effort */ }
    outbox.persist();
  }

  // ── schedule ───────────────────────────────────────────────────────────────
  const handles = [];
  const every_ = (fn, ms) => { const h = timers.set(() => { try { const r = fn(); if (r && r.catch) r.catch(() => {}); } catch (e) { logger.warn && logger.warn('[computer-activity]', e.message); } }, ms); if (h && h.unref) h.unref(); handles.push(h); return h; };

  function refreshRoots() {
    if (!allowedNow('files')) { files.setRoots([]); return; }
    let drives = [];
    try { drives = platformApi.listDrives() || []; } catch { drives = []; }
    files.setRoots(filesMod.discoverRoots({ platform, env, home, drives, fsx: fsx || require('fs') }));
  }

  async function pollHistory() {
    if (!allowedNow('browser')) return;
    const visits = await history.poll();
    for (const v of visits) emit(v);
  }

  function start() {
    try { session.checkPower(); } catch (e) { logger.warn && logger.warn('[computer-activity] power check:', e.message); }
    session.heartbeat();
    every_(() => { session.tick(); }, every.tick);
    every_(() => { session.heartbeat(); persistState(); localLog.prune(); }, every.beat);
    every_(() => session.checkPower(), every.power);
    every_(refreshRoots, every.drives);
    every_(pollHistory, every.history);
    every_(flush, every.flush);
    if (platformApi.watchPrintJobs) every_(() => { if (allowedNow('security')) security.startPrint(); else security.stopPrinting(); }, 60000);
    every_(() => { if (allowedNow('security')) security.checkAntivirus(); }, every.av);
    every_(() => { if (allowedNow('security')) security.checkVpn(); }, every.vpn);
    every_(() => { if (allowedNow('security')) security.checkSoftware(); }, every.software);
    // first look soon after start, not only after the first interval
    setTimeout(() => { try { refreshRoots(); } catch { /* next time */ } }, 3000).unref();
    setTimeout(() => { pollHistory().catch(() => {}); }, 8000).unref();
    setTimeout(() => { try { if (allowedNow('security')) { security.startPrint(); security.checkAntivirus(); security.checkVpn(); } } catch { /* next time */ } }, 15000).unref();
    setTimeout(() => { try { if (allowedNow('security')) security.checkSoftware(); } catch { /* next time */ } }, 45000).unref();
  }

  async function stop() {
    handles.forEach((h) => timers.clear(h));
    handles.length = 0;
    closeFocus(now());
    idle.interrupt(now());
    session.heartbeat();
    files.stop();
    security.stopPrinting();
    persistState();
  }

  return {
    start, stop, flush, emit, noteWindow, noteIdleSample, persistState,
    lookupDomain: (windowTitle) => history.lookupDomain(windowTitle, appsMod.pageTitleOf(windowTitle)),
    status: () => ({ pending: outbox.size(), today: { ...counts }, dropped: { ...droppedToday }, files: files.stats() }),
    _parts: { files, history, idle, session, security, outbox, localLog, state },
  };
}

module.exports = { create, DAILY_CAP, SWITCH_OF };
