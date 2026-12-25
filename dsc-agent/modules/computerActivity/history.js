'use strict';

/**
 * history.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Which websites were visited, and when, read from the browsers' own history files
 * (Chrome, Edge, Brave, Vivaldi, Opera and Firefox).
 *
 * Why: the window title alone cannot tell the real address, and a page seen in a background tab or a
 * window that was not in front was never counted. The history file has the address, the page name and the time.
 *
 * What is kept: website name, page name, time, and (where the browser knows it) time on the page.
 * What is removed before anything leaves this module: the part of the address after "?" and "#", login details and
 * anything that looks like a token. Private / incognito windows are not in a browser's history, so they are not here.
 *
 * The history file is copied first (the browser keeps it open), read with sql.js (SQLite compiled to WebAssembly, so
 * there is nothing native to install), and the copy is deleted straight away.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');
const util = require('./util');

const WEBKIT_EPOCH_MS = 11644473600000;       // Chrome counts microseconds from 1601-01-01
const chromeToMs = (us) => Math.round(Number(us) / 1000) - WEBKIT_EPOCH_MS;
const msToChrome = (ms) => (ms + WEBKIT_EPOCH_MS) * 1000;

/** Where each browser keeps its history, for this operating system. Pure: takes the environment. */
function historyFiles({ platform = process.platform, env = process.env, home = os.homedir(), fsx = fs }) {
  const out = [];
  const exists = (f) => { try { return fsx.statSync(f).isFile(); } catch { return false; } };
  const dirs = (d) => { try { return fsx.readdirSync(d, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name); } catch { return []; } };

  const chromium = (browser, base) => {
    for (const prof of dirs(base).filter((n) => n === 'Default' || /^Profile \d+$/.test(n))) {
      const f = path.join(base, prof, 'History');
      if (exists(f)) out.push({ browser, profile: prof, file: f, kind: 'chromium' });
    }
  };
  const flat = (browser, base) => {            // Opera keeps History straight in its folder
    const f = path.join(base, 'History');
    if (exists(f)) out.push({ browser, profile: 'Default', file: f, kind: 'chromium' });
  };
  const firefox = (base) => {
    for (const prof of dirs(base)) {
      const f = path.join(base, prof, 'places.sqlite');
      if (exists(f)) out.push({ browser: 'firefox', profile: prof, file: f, kind: 'firefox' });
    }
  };

  if (platform === 'win32') {
    const local = env.LOCALAPPDATA || path.join(home, 'AppData', 'Local');
    const roam = env.APPDATA || path.join(home, 'AppData', 'Roaming');
    chromium('chrome', path.join(local, 'Google', 'Chrome', 'User Data'));
    chromium('edge', path.join(local, 'Microsoft', 'Edge', 'User Data'));
    chromium('brave', path.join(local, 'BraveSoftware', 'Brave-Browser', 'User Data'));
    chromium('vivaldi', path.join(local, 'Vivaldi', 'User Data'));
    flat('opera', path.join(roam, 'Opera Software', 'Opera Stable'));
    flat('opera', path.join(roam, 'Opera Software', 'Opera GX Stable'));
    firefox(path.join(roam, 'Mozilla', 'Firefox', 'Profiles'));
  } else if (platform === 'darwin') {
    const base = path.join(home, 'Library', 'Application Support');
    chromium('chrome', path.join(base, 'Google', 'Chrome'));
    chromium('edge', path.join(base, 'Microsoft Edge'));
    chromium('brave', path.join(base, 'BraveSoftware', 'Brave-Browser'));
    firefox(path.join(base, 'Firefox', 'Profiles'));
  } else {
    chromium('chrome', path.join(home, '.config', 'google-chrome'));
    chromium('chrome', path.join(home, '.config', 'chromium'));
    chromium('edge', path.join(home, '.config', 'microsoft-edge'));
    chromium('brave', path.join(home, '.config', 'BraveSoftware', 'Brave-Browser'));
    firefox(path.join(home, '.mozilla', 'firefox'));
  }
  return out;
}

const CHROMIUM_SQL = `SELECT u.url AS url, u.title AS title, v.visit_time AS at, v.visit_duration AS dur
  FROM visits v JOIN urls u ON u.id = v.url WHERE v.visit_time > ? ORDER BY v.visit_time ASC LIMIT 2000`;
const FIREFOX_SQL = `SELECT p.url AS url, p.title AS title, v.visit_date AS at, 0 AS dur
  FROM moz_historyvisits v JOIN moz_places p ON p.id = v.place_id WHERE v.visit_date > ? ORDER BY v.visit_date ASC LIMIT 2000`;

/** Rows from one history file -> visit events (clean address, in time order, reloads folded together). */
function toVisits(rows, { browser, kind }) {
  const out = [];
  for (const r of rows) {
    const cleaned = util.cleanUrl(r.url);
    if (!cleaned || util.isInternalDomain(cleaned.domain)) continue;
    const ms = kind === 'firefox' ? Math.round(Number(r.at) / 1000) : chromeToMs(r.at);
    if (!Number.isFinite(ms)) continue;
    const title = String(r.title || '').replace(/\s+/g, ' ').trim().slice(0, 140);
    const prev = out[out.length - 1];
    if (prev && prev.url === cleaned.url && Math.abs(ms - Date.parse(prev.t)) < 30000) continue;     // a reload / redirect
    const seconds = kind === 'firefox' ? 0 : Math.min(3600, Math.round(Number(r.dur || 0) / 1e6));
    out.push({ k: 'visit', t: new Date(ms).toISOString(), domain: cleaned.domain, url: cleaned.url, title, browser, seconds });
  }
  return out;
}

/** "Inbox (3) - Gmail - Google Chrome" and a history title "Inbox (3) - Gmail" are the same page. */
function norm(title) {
  return String(title || '').toLowerCase().replace(/\s+/g, ' ').trim();
}

function create({ platform = process.platform, env = process.env, home = os.homedir(), fsx = fs, now = Date.now,
  loadSql, state = {}, logger = console, tmpDir = os.tmpdir() } = {}) {
  let SQL = null;
  let sqlFailed = false;
  const cursors = state.cursors = state.cursors || {};          // { [file]: last visit time read (ms) }
  const recent = [];                                             // [{ title, domain, ms }] newest last
  let tmpCounter = 0;

  async function sql() {
    if (SQL || sqlFailed) return SQL;
    try { SQL = await (loadSql ? loadSql() : defaultLoadSql()); } catch (e) {
      sqlFailed = true;
      logger.warn && logger.warn('[history] Browser history could not be read on this computer:', e.message);
    }
    return SQL;
  }

  function readRows(S, file, sqlText, since, kind) {
    const copy = path.join(tmpDir, `tsa-hist-${process.pid}-${++tmpCounter}.db`);
    try {
      fsx.copyFileSync(file, copy);
      const db = new S.Database(fsx.readFileSync(copy));
      try {
        const res = db.exec(sqlText, [kind === 'firefox' ? since * 1000 : msToChrome(since)]);
        if (!res.length) return [];
        const cols = res[0].columns;
        return res[0].values.map((v) => Object.fromEntries(cols.map((c, i) => [c, v[i]])));
      } finally { db.close(); }
    } finally { try { fsx.unlinkSync(copy); } catch { /* already gone */ } }
  }

  /** New visits since the last call, from every browser profile found. */
  async function poll() {
    const S = await sql();
    if (!S) return [];
    const all = [];
    for (const src of historyFiles({ platform, env, home, fsx })) {
      const since = cursors[src.file] != null ? cursors[src.file] : util.localMidnight(now());
      let rows;
      try { rows = readRows(S, src.file, src.kind === 'firefox' ? FIREFOX_SQL : CHROMIUM_SQL, since, src.kind); } catch (e) {
        continue;                                               // locked or being written: the next poll will get it
      }
      const visits = toVisits(rows, src);
      if (rows.length) {
        const last = rows[rows.length - 1].at;
        cursors[src.file] = src.kind === 'firefox' ? Math.round(Number(last) / 1000) : chromeToMs(last);
      } else if (cursors[src.file] == null) {
        cursors[src.file] = since;
      }
      all.push(...visits);
    }
    all.sort((a, b) => (a.t < b.t ? -1 : 1));
    for (const v of all) {
      recent.push({ title: norm(v.title), domain: v.domain, ms: Date.parse(v.t) });
      if (recent.length > 300) recent.shift();
    }
    return all;
  }

  /** The website a browser window title belongs to, from pages seen in the last hours. null if unknown. */
  function lookupDomain(windowTitle, pageTitle) {
    const page = norm(pageTitle != null ? pageTitle : windowTitle);
    if (!page) return null;
    const cutoff = now() - 6 * 3600 * 1000;
    for (let i = recent.length - 1; i >= 0; i--) {
      const r = recent[i];
      if (r.ms < cutoff) break;
      if (r.title && (r.title === page || page.startsWith(r.title) || r.title.startsWith(page))) return r.domain;
    }
    return null;
  }

  return { poll, lookupDomain, _cursors: cursors, _recent: recent };
}

async function defaultLoadSql() {
  const initSqlJs = require('sql.js');
  const dist = path.dirname(require.resolve('sql.js'));
  const wasm = fs.readFileSync(path.join(dist, 'sql-wasm.wasm'));
  return initSqlJs({ wasmBinary: wasm });
}

module.exports = { create, historyFiles, toVisits, chromeToMs, msToChrome, norm, defaultLoadSql, CHROMIUM_SQL, FIREFOX_SQL };
