'use strict';

/**
 * files.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Which folders and files were created, changed or deleted, and where (this computer, a USB drive, a cloud folder).
 *
 * How: the operating system tells us "something changed at <path>" (fs.watch, recursive on Windows and macOS). We
 * look at the path to see what happened: it exists now -> created or changed; it is gone -> deleted. A light index of
 * what exists (names only, no contents, no sizes) lets a delete be reported as a FOLDER or a FILE, because once it is
 * gone nobody can ask.
 *
 * Only names and places are recorded, never what is inside a file. Temporary and system files, browser caches,
 * AppData and program folders are skipped. Nothing is read from a USB stick except its names.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');
const util = require('./util');

const LIMITS = {
  maxIndex: 200000,          // names remembered
  maxDepth: 14,
  scanChunkMs: 12,
  maxLinuxWatchers: 1500,    // Linux has no recursive watch: one per folder
  modifyEveryMs: 10 * 60 * 1000,
  createdQuietMs: 60 * 1000,
  repeatMs: 2000,
  subtreeQuietMs: 5000,
};

const SKIP_PROFILE_DIRS = new Set([
  'appdata', 'application data', 'local settings', 'cookies', 'nethood', 'printhood', 'recent', 'sendto', 'start menu',
  'templates', 'microsoftedgebackups', 'intelgraphicsprofiles', 'ansel', 'ntuser.dat', 'onenexa whatsapp media',
]);
const SKIP_DRIVE_DIRS = new Set([
  'windows', 'program files', 'program files (x86)', 'programdata', 'users', '$recycle.bin', 'recovery', 'perflogs',
  'system volume information', 'documents and settings', 'msocache', 'config.msi', 'intel', 'amd', 'nvidia',
]);

/** Decide which folders to watch. Pure given the filesystem accessor and the drive list. */
function discoverRoots({ platform = process.platform, env = process.env, home = os.homedir(), drives = [], fsx = fs }) {
  const roots = [];
  const isDir = (p) => { try { return fsx.statSync(p).isDirectory(); } catch { return false; } };
  const list = (p) => { try { return fsx.readdirSync(p, { withFileTypes: true }); } catch { return []; } };
  const add = (p, where, label) => { if (p && isDir(p)) roots.push({ path: p, where, label: label || null }); };

  // 1. The person's own folders: everything directly under their profile except the system's own.
  for (const e of list(home)) {
    if (!e.isDirectory() || e.name.startsWith('.') || SKIP_PROFILE_DIRS.has(e.name.toLowerCase())) continue;
    const p = path.join(home, e.name);
    const isCloud = /^(onedrive|dropbox|google drive|icloud drive|box|mega|sync)(\b| -|$)/i.test(e.name);
    add(p, isCloud ? 'cloud' : 'disk', e.name);
  }
  // OneDrive can live elsewhere (a work account folder); the system says where.
  for (const k of ['OneDrive', 'OneDriveCommercial', 'OneDriveConsumer']) {
    if (env[k] && !roots.some((r) => samePath(r.path, env[k], platform))) add(env[k], 'cloud', path.basename(env[k]));
  }
  // 2. Other drives. The Windows drive: only its top-level data folders (C:\Tally, C:\Data ...), not Windows itself.
  const systemDrive = String(env.SystemDrive || 'C:').toUpperCase();
  for (const d of drives) {
    const id = String(d.id || '').toUpperCase();
    const root = platform === 'win32' ? (id.endsWith('\\') ? id : `${id}\\`) : String(d.mount || d.id || '');
    if (d.type === 5 || d.type === 4) continue;           // CD/DVD, network share: not watched
    if (d.usb || d.type === 2) { add(root, 'usb', d.label ? `${d.label} (${id})` : id); continue; }
    if (id === systemDrive) {
      for (const e of list(root)) {
        if (e.isDirectory() && !e.name.startsWith('.') && !e.name.startsWith('$') && !SKIP_DRIVE_DIRS.has(e.name.toLowerCase())) {
          add(path.join(root, e.name), 'disk', `${id}\\${e.name}`);
        }
      }
    } else if (d.type === 3) {
      add(root, 'disk', id);
    }
  }
  // An inner folder is already covered by the outer one.
  return roots.filter((r, i) => !roots.some((o, j) => j !== i && o.path.length < r.path.length && isInside(r.path, o.path, platform)));
}

function samePath(a, b, platform) {
  const n = (x) => (platform === 'win32' ? String(x).toLowerCase() : String(x)).replace(/[\\/]+$/, '');
  return n(a) === n(b);
}
function isInside(child, parent, platform) {
  const n = (x) => (platform === 'win32' ? String(x).toLowerCase() : String(x));
  const c = n(child); const p = n(parent).replace(/[\\/]+$/, '');
  return c.startsWith(p + '\\') || c.startsWith(p + '/');
}

/**
 * The watcher. `emit(event)` gets { k, path, name, dir, ext, where, label, size?, sensitive?, guess? }.
 * k = file_create | file_modify | file_delete | folder_create | folder_delete.
 */
function create({ emit, fsx = fs, watchFn = fs.watch, now = Date.now, platform = process.platform, logger = console,
  limits = {}, schedule = (fn, ms) => setTimeout(fn, ms) } = {}) {
  const L = { ...LIMITS, ...limits };
  const win = platform === 'win32';
  const key = (p) => (win ? p.toLowerCase() : p);
  const recursiveOk = platform === 'win32' || platform === 'darwin';

  const index = new Map();           // key -> isDir
  const roots = new Map();           // root path -> { info, closers: [] }
  const lastModify = new Map();      // key -> ms
  const createdAt = new Map();       // key -> ms
  const repeat = new Map();          // 'kind|key' -> ms
  let quietUnder = [];               // [{ prefix, until }]
  let watchers = 0;
  let indexFull = false;

  // Judged on the part below the watched folder, so the folder itself may live anywhere (even under a "temp" name).
  function ignored(full, rootPath) {
    const rel = path.relative(rootPath, full);
    if (!rel || rel.startsWith('..')) return true;
    return util.isNoisePath(rel, path.sep);
  }

  function describe(kind, full, info, extra = {}) {
    const name = path.basename(full);
    return {
      k: kind, path: full.slice(0, 300), name: name.slice(0, 160), dir: path.dirname(full).slice(0, 260),
      ext: kind.startsWith('file') ? util.extOf(name) : '', where: info.where, label: info.label || undefined,
      sensitive: util.isSensitiveName(name) || undefined, ...extra,
    };
  }

  function publish(kind, full, info, extra) {
    const k = `${kind}|${key(full)}`;
    const t = now();
    if (repeat.has(k) && t - repeat.get(k) < L.repeatMs) return;
    repeat.set(k, t);
    if (repeat.size > 5000) { for (const [kk, v] of repeat) if (t - v > 60000) repeat.delete(kk); }
    emit(describe(kind, full, info, extra));
  }

  // ── index of names ─────────────────────────────────────────────────────────
  function scanSync(start, depthLeft = L.maxDepth, budget = { ms: Infinity }, rootPath = start) {
    const queue = [[start, depthLeft]];
    const began = Date.now();
    while (queue.length) {
      if (Date.now() - began > budget.ms) return queue;
      const [dir, depth] = queue.shift();
      let entries;
      try { entries = fsx.readdirSync(dir, { withFileTypes: true }); } catch { continue; }
      for (const e of entries) {
        const full = path.join(dir, e.name);
        if (ignored(full, rootPath)) continue;
        if (index.size >= L.maxIndex) { indexFull = true; return []; }
        const isDir = e.isDirectory();
        index.set(key(full), isDir);
        if (isDir && depth > 0) queue.push([full, depth - 1]);
      }
    }
    return [];
  }

  function scanInBackground(start) {
    const rootPath = start;
    let pending = [[start, L.maxDepth]];
    const step = () => {
      const next = [];
      const began = Date.now();
      while (pending.length && Date.now() - began < L.scanChunkMs) {
        const [dir, depth] = pending.shift();
        scanSync(dir, 0, undefined, rootPath);          // this one level
        let entries = [];
        try { entries = fsx.readdirSync(dir, { withFileTypes: true }); } catch { /* gone */ }
        for (const e of entries) {
          if (e.isDirectory() && depth > 0) {
            const full = path.join(dir, e.name);
            if (!ignored(full, rootPath)) next.push([full, depth - 1]);
          }
        }
      }
      pending = pending.concat(next);
      if (pending.length && !indexFull) schedule(step, 25);
    };
    schedule(step, 25);
  }

  function forgetSubtree(prefixKey) {
    const p = prefixKey + (win ? '\\' : '/');
    for (const k of index.keys()) if (k.startsWith(p)) index.delete(k);
  }

  // ── what a notification means ──────────────────────────────────────────────
  function inQuiet(fullKey, t) {
    quietUnder = quietUnder.filter((q) => q.until > t);
    return quietUnder.some((q) => fullKey.startsWith(q.prefix));
  }

  function handle(info, eventType, full) {
    if (ignored(full, info.path)) return;
    const t = now();
    const k = key(full);
    if (inQuiet(k, t)) return;
    let st = null;
    try { st = fsx.statSync(full); } catch { st = null; }

    if (eventType === 'rename') {
      if (st) {
        const known = index.has(k);
        const isDir = st.isDirectory();
        index.set(k, isDir);
        if (known) {
          if (!isDir) noteModify(info, full, k, t, st);        // saved by replacing the file: that is a change
          return;
        }
        createdAt.set(k, t);
        if (createdAt.size > 5000) { for (const [kk, v] of createdAt) if (t - v > 120000) createdAt.delete(kk); }
        publish(isDir ? 'folder_create' : 'file_create', full, info, isDir ? {} : { size: st.size });
        if (isDir) schedule(() => scanSync(full, L.maxDepth, undefined, info.path), 5000);
      } else {
        const wasKnown = index.has(k);
        const isDir = wasKnown ? index.get(k) : !path.extname(full);
        index.delete(k);
        if (isDir) {
          forgetSubtree(k);
          quietUnder.push({ prefix: k + (win ? '\\' : '/'), until: t + L.subtreeQuietMs });
        }
        publish(isDir ? 'folder_delete' : 'file_delete', full, info, wasKnown ? {} : { guess: true });
      }
    } else if (st && !st.isDirectory()) {
      if (!index.has(k)) index.set(k, false);
      noteModify(info, full, k, t, st);
    }
  }

  function noteModify(info, full, k, t, st) {
    if (t - (createdAt.get(k) || 0) < L.createdQuietMs) return;            // still being written after creation
    if (t - (lastModify.get(k) || 0) < L.modifyEveryMs) return;
    lastModify.set(k, t);
    if (lastModify.size > 5000) { for (const [kk, v] of lastModify) if (t - v > L.modifyEveryMs) lastModify.delete(kk); }
    publish('file_modify', full, info, { size: st.size });
  }

  // ── watching ───────────────────────────────────────────────────────────────
  function watchOne(info, dir, recursive) {
    let w;
    try { w = watchFn(dir, { recursive, persistent: false }, (eventType, filename) => {
      if (!filename) return;
      handle(info, eventType, path.join(dir, String(filename)));
      if (!recursive && eventType === 'rename') maybeWatchNew(info, path.join(dir, String(filename)));
    }); } catch (e) { return null; }
    if (w && w.on) w.on('error', () => { try { w.close(); } catch { /* closed */ } });
    watchers += 1;
    return () => { try { w.close(); } catch { /* closed */ } watchers -= 1; };
  }

  function maybeWatchNew(info, full) {
    let st;
    try { st = fsx.statSync(full); } catch { return; }
    if (!st.isDirectory() || ignored(full, info.path) || watchers >= L.maxLinuxWatchers) return;
    const rec = roots.get(info.path);
    if (rec) { const c = watchOne(info, full, false); if (c) rec.closers.push(c); }
  }

  function addRoot(info) {
    if (roots.has(info.path)) return;
    const rec = { info, closers: [] };
    roots.set(info.path, rec);
    if (recursiveOk) {
      const c = watchOne(info, info.path, true);
      if (c) rec.closers.push(c);
    } else {
      // No recursive watch here (Linux): one watcher per folder, up to a limit.
      const dirs = [info.path];
      const walk = (d, depth) => {
        let entries = [];
        try { entries = fsx.readdirSync(d, { withFileTypes: true }); } catch { return; }
        for (const e of entries) {
          const full = path.join(d, e.name);
          if (e.isDirectory() && depth > 0 && !ignored(full, info.path)) { dirs.push(full); walk(full, depth - 1); }
        }
      };
      walk(info.path, 6);
      for (const d of dirs) {
        if (watchers >= L.maxLinuxWatchers) break;
        const c = watchOne(info, d, false);
        if (c) rec.closers.push(c);
      }
    }
    scanInBackground(info.path);
  }

  function removeRoot(p) {
    const rec = roots.get(p);
    if (!rec) return;
    rec.closers.forEach((c) => c());
    roots.delete(p);
    const prefix = key(p);
    for (const k of index.keys()) if (k.startsWith(prefix)) index.delete(k);
  }

  /** Make the watched folders equal to `wanted` (drives come and go). */
  function setRoots(wanted) {
    const want = new Map(wanted.map((r) => [r.path, r]));
    for (const p of [...roots.keys()]) if (!want.has(p)) removeRoot(p);
    for (const r of wanted) addRoot(r);
  }

  function stop() { for (const p of [...roots.keys()]) removeRoot(p); }

  return {
    setRoots, addRoot, removeRoot, stop, handle,
    _index: index, _scanSync: scanSync, stats: () => ({ roots: roots.size, names: index.size, watchers, indexFull }),
  };
}

module.exports = { create, discoverRoots, LIMITS };
