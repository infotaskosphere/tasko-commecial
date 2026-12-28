'use strict';

/**
 * WhatsApp chat history kept on the office computer (the server side is backend/desktop_wa_archive.py).
 *
 * - Messages older than 30 days are copied down into Documents\OneNexa WhatsApp Chats, one file per chat (one JSON
 *   message per line). Only after the file has been written and read back does this computer tell OneNexa which
 *   messages it has kept; OneNexa then removes just those from its database.
 * - When someone scrolls up past what OneNexa still holds, OneNexa asks this computer for the older messages.
 * - A chat deleted in OneNexa is deleted here too.
 *
 * Only the office computer (the one chosen in Documents Depot, connected to an Admin) does this. Any other computer is
 * told so by OneNexa, and then only checks again every half hour.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');

const ASK_EVERY_MS = 5000;              // someone waiting for older messages
const MOVE_EVERY_MS = 10 * 60 * 1000;   // copy down old messages
const NOT_OFFICE_WAIT_MS = 30 * 60 * 1000;
const MAX_BATCHES = 20;                 // per round, 300 messages each

function chatsFolder() {
  return process.env.TASKOSPHERE_AGENT_CHATS_DIR || path.join(os.homedir(), 'Documents', 'OneNexa WhatsApp Chats');
}

function fileFor(dir, jid) {
  return path.join(dir, crypto.createHash('sha1').update(String(jid)).digest('hex').slice(0, 20) + '.jsonl');
}

/** Every message kept for a chat, by id (a later copy of the same message wins). */
function readChat(dir, jid) {
  const out = new Map();
  let text = '';
  try { text = fs.readFileSync(fileFor(dir, jid), 'utf8'); } catch { return out; }
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    try {
      const m = JSON.parse(line);
      if (m && m._id && m.jid === jid) out.set(String(m._id), m);
    } catch { /* a half-written last line after a power cut: skip it */ }
  }
  return out;
}

/** Older messages of a chat: those before `before` (an id; ids grow with time), newest `limit`, oldest first. */
function olderThan(dir, jid, before, limit) {
  const all = [...readChat(dir, jid).values()].filter((m) => !before || String(m._id) < String(before));
  all.sort((a, b) => (String(a._id) < String(b._id) ? -1 : 1));
  const more = all.length > limit;
  return { messages: all.slice(-limit), more };
}

/** Append messages to their chats' files, then read them back: the ids really kept. */
function keep(dir, messages) {
  fs.mkdirSync(dir, { recursive: true });
  const byChat = new Map();
  for (const m of messages) {
    if (!m || !m._id || !m.jid) continue;
    if (!byChat.has(m.jid)) byChat.set(m.jid, []);
    byChat.get(m.jid).push(m);
  }
  const kept = [];
  for (const [jid, list] of byChat) {
    const file = fileFor(dir, jid);
    const fd = fs.openSync(file, 'a');
    try {
      fs.writeSync(fd, list.map((m) => JSON.stringify(m)).join('\n') + '\n');
      fs.fsyncSync(fd);
    } finally { fs.closeSync(fd); }
    const back = readChat(dir, jid);
    for (const m of list) {
      const b = back.get(String(m._id));
      if (b && JSON.stringify(b) === JSON.stringify(m)) kept.push(String(m._id));
    }
  }
  return kept;
}

function forget(dir, jid) {
  try { fs.unlinkSync(fileFor(dir, jid)); } catch { /* nothing kept */ }
}

function create({ apiClient, getToken, agentId, logger = console, dir = chatsFolder(),
  clock = { set: setInterval, clear: clearInterval } }) {
  let notOfficeUntil = 0;
  let asking = false;
  let moving = false;
  const timers = [];
  let watching = null;
  const q = `agent_id=${encodeURIComponent(agentId)}`;
  const office = (res) => {
    if (res && res.success) return true;
    notOfficeUntil = Date.now() + NOT_OFFICE_WAIT_MS;     // not the office computer (or not connected yet)
    return false;
  };
  const ready = () => !!getToken() && Date.now() >= notOfficeUntil;

  async function answerAsks() {
    if (!ready() || asking) return;
    asking = true;
    try {
      const res = await apiClient.get(`/api/desktop/wa-archive/work?${q}`, getToken());
      if (!office(res)) return;
      for (const a of res.asks || []) {
        const { messages, more } = olderThan(dir, a.jid, a.before, Math.max(1, Math.min(Number(a.limit) || 200, 500)));
        await apiClient.request('POST', `/api/desktop/wa-archive/asks/${encodeURIComponent(a.id)}/answer`,
          { agent_id: agentId, messages, more }, getToken(), { timeoutMs: 60000 });
      }
      if ((res.forget || []).length) {
        for (const jid of res.forget) forget(dir, jid);
        await apiClient.post('/api/desktop/wa-archive/forgot', { agent_id: agentId, jids: res.forget }, getToken());
      }
    } catch (e) {
      logger.warn('[wa-chats] ' + e.message);
    } finally { asking = false; }
  }

  async function moveOld() {
    if (!ready() || moving) return 0;
    moving = true;
    let moved = 0;
    try {
      for (let i = 0; i < MAX_BATCHES; i += 1) {
        const res = await apiClient.request('GET', `/api/desktop/wa-archive/batch?${q}`, undefined, getToken(), { timeoutMs: 60000 });
        if (!office(res)) break;
        const msgs = res.messages || [];
        if (!msgs.length) break;
        const ids = keep(dir, msgs);
        if (!ids.length) break;
        const done = await apiClient.post('/api/desktop/wa-archive/kept', { agent_id: agentId, ids }, getToken());
        moved += (done && done.removed) || 0;
        if (!done || !done.removed) break;          // nothing more could be removed: stop until next time
      }
      if (moved) logger.log(`[wa-chats] Kept ${moved} older WhatsApp messages on this computer.`);
    } catch (e) {
      logger.warn('[wa-chats] ' + e.message);
    } finally { moving = false; }
    return moved;
  }

  function start() {
    if (timers.length) return api;               // already running (signing in again starts nothing twice)
    watching = clock.set(answerAsks, ASK_EVERY_MS);
    timers.push(setTimeout(moveOld, 2 * 60 * 1000));
    timers.push(setInterval(moveOld, MOVE_EVERY_MS));
    return api;
  }
  function stop() {
    for (const t of timers) { clearInterval(t); clearTimeout(t); }
    if (watching) clock.clear(watching);
  }

  const api = { start, stop, answerAsks, moveOld };
  return api;
}

module.exports = { create, keep, olderThan, readChat, forget, fileFor, chatsFolder };
