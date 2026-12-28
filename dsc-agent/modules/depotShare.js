'use strict';

/**
 * depotShare.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Lets Documents Depot send client documents straight from a folder on this
 * computer (for example an SSD at D:\Clients), without a Google Drive copy.
 *
 *   1. Someone at this computer picks the folder on the local page
 *      http://127.0.0.1:<port>/depot-share. The server can never choose or change
 *      the folder: it only ever sees file names inside it.
 *   2. The agent sends the list of files in that folder (names, sizes, dates;
 *      not the files) when it starts and whenever the list changes.
 *   3. Every 15 seconds it asks the server whether a file is wanted. When one is,
 *      it checks the file is really inside the shared folder, reads it and
 *      uploads only that file, and the server sends it to the WhatsApp group.
 *
 * If this computer, the agent or the SSD is off, nothing can be fetched: the
 * server keeps the request and it goes out as soon as the computer is back.
 *
 * Only a computer connected to an Admin or Super Admin may share. The server says so on every check-in
 * (share_allowed); on any other computer the agent only tracks activity, and a folder set earlier is cleared.
 */

const fs = require('fs');
const path = require('path');
const os = require('os');
const crypto = require('crypto');
const secureStore = require('./secureStore');

const POLL_EVERY_MS = 15 * 1000;
const INDEX_CHECK_EVERY_MS = 5 * 60 * 1000;
const INDEX_RESEND_EVERY_MS = 60 * 60 * 1000;   // send the list at least hourly even when unchanged
const MAX_FILES = 200000;            // files listed (sent to OneNexa in parts)
const PART_FILES = 10000;            // files in one request
const FOLDER_DEPTH = 3;              // client folders offered in OneNexa: top level and two levels down
const MAX_FOLDERS = 30000;
const MAX_DEPTH = 8;
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;       // hard stop on this side; the server asks for its own lower limit
const SKIP = new Set(['thumbs.db', 'desktop.ini', '.ds_store']);
const NOT_ADMIN = 'Only a computer connected to an Admin or Super Admin can share a folder for Documents Depot. On this computer the agent only tracks activity.';

function settingsFile() { return path.join(secureStore.dataDir(), 'depot-share.json'); }

function loadSettings() {
  try { return JSON.parse(fs.readFileSync(settingsFile(), 'utf8')) || {}; } catch { return {}; }
}

function saveSettings(s) {
  fs.writeFileSync(settingsFile(), JSON.stringify(s, null, 2));
}

/** Skip temporary and system files that are never client documents. */
function skipName(name) {
  const n = name.toLowerCase();
  return n.startsWith('~$') || n.startsWith('.') || n.endsWith('.tmp') || n.endsWith('.lnk') || SKIP.has(n);
}

/** Every file under root, as paths relative to root with "/" between folders. Links are not followed. */
function listFolder(root, { maxFiles = MAX_FILES, maxDepth = MAX_DEPTH } = {}) {
  const files = [];
  const counts = new Map();            // every client folder (to FOLDER_DEPTH) and how many files it holds
  let capped = false;
  const countFile = (r) => {
    const parts = r.split('/').slice(0, -1);
    for (let d = 1; d <= Math.min(parts.length, FOLDER_DEPTH); d++) {
      const k = parts.slice(0, d).join('/');
      counts.set(k, (counts.get(k) || 0) + 1);
    }
  };
  const walk = (dir, rel, depth) => {
    let entries;
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    entries.sort((a, b) => a.name.localeCompare(b.name));
    for (const e of entries) {
      if (skipName(e.name)) continue;
      const full = path.join(dir, e.name);
      const r = rel ? `${rel}/${e.name}` : e.name;
      if (e.isSymbolicLink()) continue;
      if (e.isDirectory()) {
        if (depth < FOLDER_DEPTH && !counts.has(r) && counts.size < MAX_FOLDERS) counts.set(r, 0);
        if (depth + 1 < maxDepth) walk(full, r, depth + 1); else capped = true;
      } else if (e.isFile()) {
        countFile(r);                    // counted even past the file limit, so every folder shows
        if (files.length >= maxFiles) { capped = true; continue; }
        try {
          const st = fs.statSync(full);
          files.push({ rel: r, size: st.size, mtime: st.mtime.toISOString() });
        } catch { /* vanished while listing */ }
      }
    }
  };
  walk(root, '', 0);
  const folders = [...counts].slice(0, MAX_FOLDERS).map(([rel, n]) => ({ rel, files: n }));
  return { files, folders, capped };
}

/**
 * The real path of `rel` inside `root`, or null when it is not a plain file inside
 * the shared folder (blocks "..", absolute paths, drive letters and links that lead out).
 */
function resolveInside(root, rel) {
  if (typeof rel !== 'string' || !rel || rel.length > 1000 || rel.includes('\0')) return null;
  const parts = rel.split('/');
  if (parts.some((p) => !p || p === '.' || p === '..' || /[\\:]/.test(p))) return null;
  let realRoot;
  try { realRoot = fs.realpathSync(root); } catch { return null; }
  let real;
  try { real = fs.realpathSync(path.join(realRoot, ...parts)); } catch { return null; }
  const prefix = realRoot.endsWith(path.sep) ? realRoot : realRoot + path.sep;
  const same = process.platform === 'win32' ? real.toLowerCase().startsWith(prefix.toLowerCase()) : real.startsWith(prefix);
  if (!same) return null;
  try { if (!fs.statSync(real).isFile()) return null; } catch { return null; }
  return real;
}

function hashList(list) {
  const h = crypto.createHash('sha256');
  for (const f of list.files) h.update(`${f.rel}\t${f.size}\t${f.mtime}\n`);
  h.update(list.capped ? 'capped' : '');
  return h.digest('hex');
}

/** Where this computer keeps WhatsApp photos and files: Documents\OneNexa WhatsApp Media. */
function mediaFolder() {
  return process.env.TASKOSPHERE_AGENT_MEDIA_DIR || path.join(os.homedir(), 'Documents', 'OneNexa WhatsApp Media');
}
function safeMediaName(n) { return /^[\w.\-]{1,200}$/.test(String(n || '')) && !String(n).startsWith('.') ? String(n) : null; }

function create({ apiClient, getToken, agentId, logger = console, clock = { set: setInterval, clear: clearInterval } }) {
  let timers = [];
  let asking = null;
  let lastHash = null;
  let lastSentAt = 0;
  let busy = false;
  let allowed = null;                 // true / false once the server has said; null until then
  const authed = () => !!getToken();

  function getFolder() { return loadSettings().folder || ''; }

  /** Ask the server whether this computer may share (it may only if connected to an Admin or Super Admin). */
  async function checkAllowed() {
    if (!authed()) return allowed;
    const res = await apiClient.get(`/api/desktop/depot-share/poll?agent_id=${encodeURIComponent(agentId)}&sharing=0`, getToken());
    if (res && typeof res.share_allowed === 'boolean') allowed = res.share_allowed;
    return allowed;
  }

  /** Not an Admin's computer: stop sharing here, and tell the server the list is empty. */
  async function stopNotAllowed() {
    if (!getFolder()) return;
    logger.warn('[depot-share] ' + NOT_ADMIN + ' Sharing stopped.');
    saveSettings({ ...loadSettings(), folder: '', changed_at: new Date().toISOString(), stopped_reason: 'not_admin' });
    lastHash = null;
    await pushIndex(true).catch(() => {});
  }

  /** Set (or clear, with '') the shared folder. Only the local page calls this. */
  async function setFolder(folder) {
    const value = String(folder || '').trim();
    if (value) {
      if (allowed !== true) { try { await checkAllowed(); } catch { /* offline: handled below */ } }
      if (allowed === false) throw new Error(NOT_ADMIN);
      if (allowed !== true) throw new Error('Could not check with Taskosphere whether this computer may share. Make sure it is connected and online, then try again.');
      if (!path.isAbsolute(value)) throw new Error('Type the full folder path, for example D:\\Clients');
      let st;
      try { st = fs.statSync(value); } catch { throw new Error('That folder was not found on this computer.'); }
      if (!st.isDirectory()) throw new Error('That is a file, not a folder.');
      if (path.parse(value).root === path.resolve(value)) throw new Error('Choose a folder, not a whole drive.');
    }
    saveSettings({ ...loadSettings(), folder: value, changed_at: new Date().toISOString(), ever_shared: loadSettings().ever_shared || !!value });
    lastHash = null;
    await pushIndex(true);
    return value;
  }

  async function pushIndex(force = false) {
    if (!authed()) return null;
    const folder = getFolder();
    if (!folder && !loadSettings().ever_shared) return null;       // never shared here: nothing to tell the server
    if (folder && allowed === false) return null;                   // not an Admin's computer
    const list = folder ? listFolder(folder) : { files: [], folders: [], capped: false };
    const hash = hashList(list) + '|' + list.folders.length + '|' + folder;
    if (!force && hash === lastHash && Date.now() - lastSentAt < INDEX_RESEND_EVERY_MS) return null;
    // Only what changed, once OneNexa has the whole list: a big folder (150,000 files) is not sent again for one new file.
    if (!force && sent && sent.folder === folder && folder) {
      const res = await sendChanges(list, folder);
      if (res && res.success && !res.want_index) { lastHash = hash; lastSentAt = Date.now(); return res; }
      if (res && !res.success) return res;
      // OneNexa's count differs from ours: send the whole list once below.
    }
    const parts = Math.max(1, Math.ceil(list.files.length / PART_FILES));
    let res = null;
    for (let part = 0; part < parts; part++) {
      res = await apiClient.request('POST', '/api/desktop/depot-share/index', {
        agent_id: agentId, folder_label: folder, files: list.files.slice(part * PART_FILES, (part + 1) * PART_FILES),
        capped: list.capped, part, parts, folders: part === 0 ? list.folders : [],
      }, getToken(), { timeoutMs: 120000 });
      if (!res || !res.success) return res;
    }
    if (res && res.success) { lastHash = hash; lastSentAt = Date.now(); remember(list, folder); }
    return res;
  }

  /** What OneNexa has now (in memory only: after a restart the whole list goes once). */
  let sent = null;
  const key = (f) => `${f.size}\t${f.mtime}`;
  const foldersKey = (list) => list.folders.map((d) => `${d.rel}\t${d.files}`).join('\n');
  function remember(list, folder) {
    sent = { folder, files: new Map(list.files.map((f) => [f.rel, key(f)])), folders: foldersKey(list) };
  }

  async function sendChanges(list, folder) {
    const now = new Map(list.files.map((f) => [f.rel, f]));
    const upsert = list.files.filter((f) => sent.files.get(f.rel) !== key(f));
    const remove = [...sent.files.keys()].filter((rel) => !now.has(rel));
    const fk = foldersKey(list);
    const parts = Math.max(1, Math.ceil(Math.max(upsert.length, remove.length) / PART_FILES));
    let res = null;
    for (let part = 0; part < parts; part++) {
      const last = part === parts - 1;
      res = await apiClient.request('POST', '/api/desktop/depot-share/index-changes', {
        agent_id: agentId, folder_label: folder, capped: list.capped,
        upsert: upsert.slice(part * PART_FILES, (part + 1) * PART_FILES),
        remove: remove.slice(part * PART_FILES, (part + 1) * PART_FILES),
        folders: last && fk !== sent.folders ? list.folders : null,
        expect_count: last ? list.files.length : null,
      }, getToken(), { timeoutMs: 120000 });
      if (!res || !res.success) return res;
    }
    remember(list, folder);
    return res;
  }

  async function serve(fetch) {
    const folder = getFolder();
    const fail = (message) => apiClient.post(`/api/desktop/depot-share/fail/${encodeURIComponent(fetch.id)}`,
      { agent_id: agentId, message }, getToken()).catch(() => {});
    if (!folder) return fail('No folder is shared on this computer.');
    const real = resolveInside(folder, fetch.rel);
    if (!real) return fail('The file is no longer in the shared folder (moved, renamed or deleted), or the drive is not connected.');
    const limit = Math.min(Number(fetch.max_bytes) || MAX_UPLOAD_BYTES, MAX_UPLOAD_BYTES);
    let data;
    try {
      if (fs.statSync(real).size > limit) return fail('The file is bigger than the WhatsApp limit.');
      data = fs.readFileSync(real);
    } catch (e) {
      return fail('The file could not be read: ' + e.message);
    }
    await apiClient.request('POST', `/api/desktop/depot-share/upload/${encodeURIComponent(fetch.id)}`, {
      agent_id: agentId, name: path.basename(real), data_b64: data.toString('base64'),
    }, getToken(), { timeoutMs: 180000 });
    return true;
  }

  // ── WhatsApp photos and files kept on this computer (the office computer) ──
  function mediaDir() { return mediaFolder(); }
  async function keepMedia(res) {
    const dir = mediaDir();
    fs.mkdirSync(dir, { recursive: true });
    for (const m of res.media_out || []) {                 // copy down, check, then OneNexa removes its copy
      const name = safeMediaName(m.name);
      if (!name) continue;
      const r = await apiClient.getBinary(`/api/desktop/depot-share/media/${encodeURIComponent(name)}?agent_id=${encodeURIComponent(agentId)}`, getToken());
      if (r.status !== 200 || !r.data.length) continue;
      const sha = crypto.createHash('sha256').update(r.data).digest('hex');
      if (r.headers['x-sha256'] && r.headers['x-sha256'] !== sha) continue;          // damaged on the way: try again later
      const file = path.join(dir, name);
      fs.writeFileSync(file + '.part', r.data);
      fs.renameSync(file + '.part', file);
      const again = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
      if (again !== sha) continue;
      try { fs.writeFileSync(file + '.type', String(r.headers['x-content-type'] || '')); } catch { /* the type is only a hint */ }
      await apiClient.post(`/api/desktop/depot-share/media/${encodeURIComponent(name)}/kept`, { agent_id: agentId, sha256: sha }, getToken());
    }
    for (const raw of res.media_in || []) {                // someone opened an older photo in OneNexa: send it up
      const name = safeMediaName(raw);
      if (!name) continue;
      const file = path.join(dir, name);
      if (!fs.existsSync(file)) {
        await apiClient.post(`/api/desktop/depot-share/media/${encodeURIComponent(name)}/missing`, { agent_id: agentId }, getToken());
        continue;
      }
      let type = 'application/octet-stream';
      try { type = fs.readFileSync(file + '.type', 'utf8').trim() || type; } catch { /* unknown */ }
      await apiClient.request('POST', `/api/desktop/depot-share/media/${encodeURIComponent(name)}/upload`, {
        agent_id: agentId, data_b64: fs.readFileSync(file).toString('base64'), content_type: type,
      }, getToken(), { timeoutMs: 180000 });
    }
  }

  async function poll() {
    if (!authed() || busy) return;
    busy = true;
    try {
      const res = await apiClient.get(`/api/desktop/depot-share/poll?agent_id=${encodeURIComponent(agentId)}&sharing=${getFolder() ? 1 : 0}`, getToken());
      if (res && typeof res.share_allowed === 'boolean') allowed = res.share_allowed;
      if (allowed === false) { await stopNotAllowed(); return; }
      for (const f of (res && res.fetches) || []) {
        try { await serve(f); } catch (e) { logger.warn('[depot-share] Could not send a file:', e.message); }
      }
      if (res && res.want_index) await pushIndex(true);
      if (res && (res.media_out || res.media_in)) await keepMedia(res).catch((e) => logger.warn('[media] ' + e.message));
    } catch (e) {
      logger.warn('[depot-share] Could not check for file requests:', e.message);
    } finally {
      busy = false;
    }
  }

  function start() {
    stop();
    timers = [
      setInterval(() => pushIndex().catch((e) => logger.warn('[depot-share] Could not send the file list:', e.message)), INDEX_CHECK_EVERY_MS),
    ];
    timers.forEach((t) => t.unref && t.unref());
    asking = clock.set(poll, POLL_EVERY_MS);
    if (asking && asking.unref) asking.unref();
    pushIndex(true).catch(() => {});
    poll();
  }

  function stop() {
    timers.forEach(clearInterval); timers = [];
    if (asking) clock.clear(asking);
    asking = null;
  }

  return { start, stop, poll, pushIndex, serve, getFolder, setFolder, checkAllowed, isAllowed: () => allowed };
}

// ── local page ───────────────────────────────────────────────────────────────

const esc = (v) => String(v == null ? '' : v)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function renderPage(folder, allowed = true) {
  if (allowed === false) {
    return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Taskosphere Agent - Documents Depot folder</title>
<style>*{border-radius:0}body{margin:0;font-family:"Segoe UI",system-ui,Arial,sans-serif;background:#f4f6f9;color:#1b2430}
header{background:#0D3B66;color:#fff;padding:22px 32px}header h1{margin:0;font-size:20px;font-weight:600}
main{max-width:760px;margin:24px auto;padding:0 16px}.box{background:#fff;border:1px solid #d5dce6;padding:20px 24px}p{font-size:14px;line-height:1.6}</style></head><body>
<header><h1>Documents Depot - shared folder on this computer</h1></header>
<main><div class="box"><p><b>This computer only tracks activity.</b></p><p>${esc(NOT_ADMIN)}</p></div></main></body></html>`;
  }
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Taskosphere Agent - Documents Depot folder</title>
<style>
*{box-sizing:border-box;border-radius:0}body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;background:#f4f6f9;color:#1b2430}
header{background:#0D3B66;color:#fff;padding:22px 32px}header h1{margin:0;font-size:20px;font-weight:600}header p{margin:6px 0 0;font-size:13px;opacity:.85}
main{max-width:760px;margin:24px auto;padding:0 16px}.box{background:#fff;border:1px solid #d5dce6;padding:20px 24px;margin-bottom:16px}
h2{font-size:15px;margin:0 0 10px;color:#0D3B66}p,li{font-size:14px;line-height:1.6}input{font:inherit;font-size:14px;width:100%;padding:9px 10px;border:1px solid #b9c3d0;margin:6px 0 12px}
button{font:inherit;font-size:14px;padding:10px 22px;border:1px solid #0D3B66;cursor:pointer;margin-right:10px}.yes{background:#0D3B66;color:#fff}.no{background:#fff;color:#0D3B66}
#msg{margin-top:14px;font-size:13px;min-height:18px}
</style></head><body>
<header><h1>Documents Depot - shared folder on this computer</h1><p>Only this computer can change this setting.</p></header>
<main>
<div class="box"><h2>${folder ? 'Shared folder' : 'No folder is shared yet'}</h2>
<p>${folder ? esc(folder) : 'Type the folder that holds your client folders, for example D:\\Clients.'}</p>
<label for="f">Folder</label><input id="f" value="${esc(folder)}" placeholder="D:\\Clients">
<button class="yes" id="save">Share this folder</button><button class="no" id="stop" ${folder ? '' : 'disabled'}>Stop sharing</button><div id="msg"></div></div>
<div class="box"><h2>What this does</h2><ul>
<li>Your firm's Taskosphere sees the names, sizes and dates of the files in this folder, not their contents.</li>
<li>A file leaves this computer only when Documents Depot sends it to a client's WhatsApp group, and only from this folder.</li>
<li>While this computer, the agent or the drive is off, nothing can be sent from here. Requests wait and go out when it is back.</li>
</ul></div>
</main>
<script>
async function act(folder){const m=document.getElementById('msg');m.textContent='Please wait...';
try{const r=await fetch('/depot-share/folder',{method:'POST',headers:{'Content-Type':'application/json','X-Depot-Page':'1'},body:JSON.stringify({folder})});
const j=await r.json();if(!r.ok||!j.success)throw new Error(j.error||'Failed');m.textContent=j.message;setTimeout(()=>location.reload(),900)}
catch(e){m.textContent='Could not save: '+e.message}}
document.getElementById('save').onclick=()=>act(document.getElementById('f').value);
document.getElementById('stop').onclick=()=>act('');
</script></body></html>`;
}

/** Mount /depot-share routes. Only a page served by this agent on this computer may change the folder. */
function mount(app, { port, share }) {
  const hostOk = (req) => {
    const h = String(req.headers.host || '').toLowerCase();
    return h === `127.0.0.1:${port}` || h === `localhost:${port}`;
  };
  app.get('/depot-share', async (req, res) => {
    if (!hostOk(req)) return res.status(403).send('Forbidden');
    if (share.isAllowed && share.isAllowed() !== true) { try { await share.checkAllowed(); } catch { /* offline */ } }
    const allowed = share.isAllowed ? share.isAllowed() : true;
    res.set('Cache-Control', 'no-store').type('html').send(renderPage(share.getFolder(), allowed));
  });
  // X-Depot-Page is not an allowed CORS header, so no web page from another site can send it.
  app.post('/depot-share/folder', async (req, res) => {
    if (!hostOk(req) || req.headers['x-depot-page'] !== '1' || !req.is('application/json')) {
      return res.status(403).json({ success: false, error: 'Forbidden' });
    }
    try {
      const folder = await share.setFolder((req.body || {}).folder);
      res.json({ success: true, message: folder ? 'Shared. The file list is being sent to Documents Depot.' : 'Sharing stopped.' });
    } catch (e) {
      res.status(400).json({ success: false, error: e.message });
    }
  });
}

module.exports = { create, mount, listFolder, mediaFolder, resolveInside, skipName, renderPage, NOT_ADMIN, _settingsFile: settingsFile };
