'use strict';

/**
 * History of ROC documents made, kept on the super admin's computer (the server side is backend/desktop_doc_history.py).
 *
 * - Every few minutes this computer copies the new lines of OneNexa's download log (company, document names, who, when:
 *   never the document itself) into Documents\OneNexa Document History\history.jsonl, one line each.
 * - When someone opens ROC Sphere → History, OneNexa asks this computer, which answers from that file, by company.
 *
 * Only the super admin's computer does this. Any other computer is told so by OneNexa, and then only checks again every
 * half hour.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');

const ASK_EVERY_MS = 5000;              // someone is waiting on the History screen
const COPY_EVERY_MS = 5 * 60 * 1000;
const NOT_OURS_WAIT_MS = 30 * 60 * 1000;
const MAX_ROUNDS = 50;                  // of 500 lines each
const SHOWN_PER_COMPANY = 20;
const MAX_COMPANIES = 3000;

function historyFolder() {
  return process.env.TASKOSPHERE_AGENT_HISTORY_DIR || path.join(os.homedir(), 'Documents', 'OneNexa Document History');
}

const fileIn = (dir) => path.join(dir, 'history.jsonl');

/** Every line kept, by id. */
function readAll(dir) {
  const out = new Map();
  let text = '';
  try { text = fs.readFileSync(fileIn(dir), 'utf8'); } catch (e) {
    if (e.code !== 'ENOENT') throw e;           // never treat an unreadable file as an empty one
    return out;
  }
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    try {
      const row = JSON.parse(line);
      if (row && row.id && row.at) out.set(String(row.id), row);
    } catch { /* a half-written last line after a power cut: it is copied again */ }
  }
  return out;
}

/** Add the lines not kept yet; returns how many were new. */
function keep(dir, rows, known = readAll(dir)) {
  const fresh = (rows || []).filter((r) => r && r.id && r.at && !known.has(String(r.id)));
  if (!fresh.length) return 0;
  fs.mkdirSync(dir, { recursive: true });
  const file = fileIn(dir);
  let lead = '';
  try { const text = fs.readFileSync(file, 'utf8'); if (text && !text.endsWith('\n')) lead = '\n'; } catch { /* new file */ }
  const fd = fs.openSync(file, 'a');
  try {
    fs.writeSync(fd, lead + fresh.map((r) => JSON.stringify(r)).join('\n') + '\n');
    fs.fsyncSync(fd);
  } finally { fs.closeSync(fd); }
  for (const r of fresh) known.set(String(r.id), r);
  return fresh.length;
}

const newest = (known) => [...known.values()].reduce((top, r) => (r.at > top ? r.at : top), '');

/** What the History screen shows: one row for each company, the latest first. */
function byCompany(rows) {
  const companies = new Map();
  for (const r of [...rows].sort((a, b) => String(b.at).localeCompare(String(a.at)))) {
    const name = String(r.company || '').trim() || 'No company named';
    const key = name.toLowerCase();
    if (!companies.has(key)) companies.set(key, { company: name, times: 0, last_at: r.at, entries: [] });
    const c = companies.get(key);
    c.times += 1;
    if (c.entries.length < SHOWN_PER_COMPANY) {
      c.entries.push({ at: r.at, user_id: String(r.user_id || ''), user_name: String(r.user_name || ''), documents: r.documents || [], how: String(r.how || '') });
    }
  }
  return [...companies.values()].slice(0, MAX_COMPANIES);
}

function create({ apiClient, getToken, agentId, logger = console, dir = historyFolder(),
  clock = { set: setInterval, clear: clearInterval } }) {
  let notOursUntil = 0;
  let asking = false;
  let copying = null;
  const timers = [];
  let watching = null;
  const q = `agent_id=${encodeURIComponent(agentId)}`;
  const ours = (res) => {
    if (res && res.success) return true;
    notOursUntil = Date.now() + NOT_OURS_WAIT_MS;        // not the super admin's computer (or not connected yet)
    return false;
  };
  const ready = () => !!getToken() && Date.now() >= notOursUntil;

  async function copyNew() {
    if (!ready()) return 0;
    if (copying) return copying;                         // a second caller waits for the same round
    copying = (async () => {
      let added = 0;
      try {
        const known = readAll(dir);
        for (let i = 0; i < MAX_ROUNDS; i += 1) {
          const res = await apiClient.request('GET', `/api/desktop/doc-history/new?${q}&after=${encodeURIComponent(newest(known))}`,
            undefined, getToken(), { timeoutMs: 60000 });
          if (!ours(res)) break;
          const n = keep(dir, res.rows, known);
          added += n;
          if (!n) break;
        }
        if (added) logger.log(`[doc-history] Kept ${added} new document history lines on this computer.`);
      } catch (e) {
        logger.warn('[doc-history] ' + e.message);
      } finally { copying = null; }
      return added;
    })();
    return copying;
  }

  async function answerAsks() {
    if (!ready() || asking) return;
    asking = true;
    try {
      const res = await apiClient.get(`/api/desktop/doc-history/asks?${q}`, getToken());
      if (!ours(res) || !(res.asks || []).length) return;
      await copyNew();                                   // so what was made a moment ago is in the list
      const companies = byCompany(readAll(dir).values());
      for (const id of res.asks) {
        await apiClient.request('POST', `/api/desktop/doc-history/answer/${encodeURIComponent(id)}`,
          { agent_id: agentId, companies }, getToken(), { timeoutMs: 60000 });
      }
    } catch (e) {
      logger.warn('[doc-history] ' + e.message);
    } finally { asking = false; }
  }

  function start() {
    if (timers.length) return api;                       // already running
    watching = clock.set(answerAsks, ASK_EVERY_MS);
    timers.push(setTimeout(copyNew, 60 * 1000));
    timers.push(setInterval(copyNew, COPY_EVERY_MS));
    return api;
  }
  function stop() {
    for (const t of timers) { clearInterval(t); clearTimeout(t); }
    timers.length = 0;
    if (watching) clock.clear(watching);
  }

  const api = { start, stop, answerAsks, copyNew };
  return api;
}

module.exports = { create, keep, readAll, byCompany, historyFolder };
