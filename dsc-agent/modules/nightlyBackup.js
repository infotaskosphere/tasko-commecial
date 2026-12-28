'use strict';

/**
 * Nightly backup, saved on the super admin's computer (the server side is backend/desktop_backup.py).
 *
 * - Turned on from OneNexa's Backup & Restore page on this computer, with a backup password. The password is kept here
 *   only (encrypted by secureStore), and is sent with each request so the server can encrypt the file with it.
 * - Every night after 9 pm, or the next time the computer is on, the server builds the backup and this computer saves
 *   it as Documents\OneNexa Backups\onenexa-backup-YYYY-MM-DD.onx, keeping the newest few.
 * - The file is the same kind the Backup & Restore page makes, so it is restored there with the same password.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');
const secureStore = require('./secureStore');

const NIGHT_HOUR = 21;
const LOOK_EVERY_MS = 10 * 60 * 1000;
const FIRST_LOOK_MS = 3 * 60 * 1000;
const RETRY_AFTER_MS = 60 * 60 * 1000;
const ASK_EVERY_MS = 5000;
const BUILD_LIMIT_MS = 45 * 60 * 1000;
const DEFAULT_KEEP = 7;
const NAME = /^onenexa-backup-\d{4}-\d{2}-\d{2}\.onx$/;

function backupFolder() {
  return process.env.TASKOSPHERE_AGENT_BACKUP_DIR || path.join(os.homedir(), 'Documents', 'OneNexa Backups');
}

const pad = (n) => String(n).padStart(2, '0');
const fileName = (when) => `onenexa-backup-${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}.onx`;

/** The most recent 9 pm (this computer's clock). A backup older than this is due again. */
function lastNight(now) {
  const slot = new Date(now);
  slot.setHours(NIGHT_HOUR, 0, 0, 0);
  if (slot > now) slot.setDate(slot.getDate() - 1);
  return slot;
}

/** Keep the newest `keep` backups. Only files this module names are ever removed. */
function prune(dir, keep) {
  let names = [];
  try { names = fs.readdirSync(dir).filter((n) => NAME.test(n)).sort(); } catch { return []; }
  const old = names.slice(0, Math.max(0, names.length - keep));
  for (const n of old) { try { fs.unlinkSync(path.join(dir, n)); } catch { /* in use: next time */ } }
  return old;
}

function create({ apiClient, getToken, getUserId, agentId, logger = console, dir = backupFolder(),
  now = () => new Date(), wait = (ms) => new Promise((r) => setTimeout(r, ms)), settingsFile = null }) {
  let running = null;
  const timers = [];
  const file = () => settingsFile || path.join(secureStore.dataDir(), 'nightly-backup.json');

  const read = () => secureStore.readJson(file(), {}) || {};
  const write = (patch) => { const next = { ...read(), ...patch }; secureStore.writeJson(file(), next); return next; };
  // A password chosen by one person is never used after the computer is connected to someone else.
  const mine = (s) => !!s.user_id && s.user_id === String(getUserId() || '');

  function status() {
    const s = read();
    const own = mine(s);
    return {
      enabled: !!(own && s.enabled && s.password), has_password: !!(own && s.password), folder: dir,
      keep: s.keep || DEFAULT_KEEP, night_hour: NIGHT_HOUR, running: !!running,
      last_ok_at: (own && s.last_ok_at) || null, last_file: (own && s.last_file) || null,
      last_size: (own && s.last_size) || 0, last_error: (own && s.last_error) || null,
    };
  }

  function configure({ enabled, password, keep } = {}) {
    const userId = String(getUserId() || '');
    if (!getToken() || !userId) throw new Error('This computer is not connected to your account yet.');
    const before = read();
    const same = mine(before);
    const next = { user_id: userId, enabled: !!enabled, keep: Math.min(60, Math.max(2, Number(keep) || DEFAULT_KEEP)),
      password: password ? String(password) : (same ? before.password : '') };
    if (next.enabled && (!next.password || next.password.length < 8)) throw new Error('Choose a backup password of at least 8 characters.');
    if (!same) Object.assign(next, { last_ok_at: null, last_file: null, last_size: 0 });
    write({ ...next, last_error: null, last_try_at: null });
    return status();
  }

  function due() {
    const s = read();
    if (!mine(s) || !s.enabled || !s.password || !getToken()) return false;
    const at = now();
    if (s.last_ok_at && new Date(s.last_ok_at) >= lastNight(at)) return false;
    return !(s.last_try_at && at - new Date(s.last_try_at) < RETRY_AFTER_MS);
  }

  async function fetchOne() {
    const s = read();
    const q = `agent_id=${encodeURIComponent(agentId)}`;
    const ask = async (method, url, body) => {
      const res = await apiClient.request(method, url, body, getToken(), { timeoutMs: 60000 });
      if (!res || !res.success) throw new Error((res && typeof res.detail === 'string' && res.detail) || 'The server did not accept the request.');
      return res;
    };
    const { job_id: id } = await ask('POST', '/api/desktop/backup/start', { agent_id: agentId, password: s.password });
    const job = encodeURIComponent(id);
    const until = Date.now() + BUILD_LIMIT_MS;
    let state;
    for (;;) {
      state = await ask('GET', `/api/desktop/backup/job/${job}?${q}`);
      if (state.phase === 'ready') break;
      if (state.phase === 'error') throw new Error(state.error || 'The server could not build the backup.');
      if (Date.now() > until) throw new Error('The server took too long to build the backup.');
      await wait(ASK_EVERY_MS);
    }
    fs.mkdirSync(dir, { recursive: true });
    const name = fileName(now());
    const part = path.join(dir, `${name}.part`);
    try {
      const got = await apiClient.download(`/api/desktop/backup/file/${job}?${q}`, getToken(), part);
      if (got.status !== 200) throw new Error(`The backup could not be downloaded (${got.status}).`);
      if (!got.size || (state.size && got.size !== state.size)) throw new Error('The downloaded backup is incomplete.');
      fs.renameSync(part, path.join(dir, name));     // only a whole file ever gets the backup name
      write({ last_ok_at: now().toISOString(), last_file: name, last_size: got.size, last_error: null });
      prune(dir, s.keep || DEFAULT_KEEP);
      await ask('POST', `/api/desktop/backup/saved/${job}`, { agent_id: agentId, file_name: name, size: got.size })
        .catch((e) => logger.warn('[backup] saved, but OneNexa could not be told: ' + e.message));
      logger.log(`[backup] Saved ${name} (${got.size} bytes) in ${dir}`);
    } finally {
      try { fs.unlinkSync(part); } catch { /* renamed, or never written */ }
    }
  }

  /** Make a backup now. A second call while one is running waits for the same one. */
  function run() {
    if (running) return running;
    running = (async () => {
      try {
        write({ last_try_at: now().toISOString() });
        await fetchOne();
        return true;
      } catch (e) {
        logger.warn('[backup] ' + e.message);
        write({ last_error: e.message });
        return false;
      } finally { running = null; }
    })();
    return running;
  }

  const look = () => (due() ? run() : Promise.resolve(false));

  function start() {
    if (timers.length) return api;
    timers.push(setTimeout(look, FIRST_LOOK_MS));
    timers.push(setInterval(look, LOOK_EVERY_MS));
    return api;
  }
  function stop() { for (const t of timers) { clearInterval(t); clearTimeout(t); } timers.length = 0; }

  const api = { start, stop, run, look, due, status, configure };
  return api;
}

module.exports = { create, prune, lastNight, fileName, backupFolder };
