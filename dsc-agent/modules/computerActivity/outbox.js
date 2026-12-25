'use strict';

/**
 * outbox.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Two small stores for the computer-activity events:
 *
 *   outbox    what has not reached OneNexa yet (no internet, not signed in). Kept on disk, encrypted, capped.
 *   localLog  the FULL detail, one encrypted file per day, on this computer only, deleted after the retention days.
 *             OneNexa's database keeps a capped summary; the complete record stays on the office computer.
 */

const fs = require('fs');
const path = require('path');

function createOutbox({ file, read, write, max = 3000 }) {
  let items = [];
  let dropped = 0;
  let dirty = false;
  try { const d = read(file, null); if (d && Array.isArray(d.items)) { items = d.items; dropped = d.dropped || 0; } } catch { /* start empty */ }

  function push(ev) {
    items.push(ev);
    if (items.length > max) { items.splice(0, items.length - max); dropped += 1; }
    dirty = true;
  }
  function peek(n) { return items.slice(0, n); }
  function ack(n) { items.splice(0, n); dirty = true; }
  function persist() { if (!dirty) return; try { write(file, { items, dropped }); dirty = false; } catch { /* try again later */ } }
  return { push, peek, ack, persist, size: () => items.length, takeDropped: () => { const d = dropped; dropped = 0; if (d) dirty = true; return d; } };
}

function createLocalLog({ dir, encrypt, decrypt, now = Date.now, retentionDays = () => 30, maxBytesPerDay = 20 * 1024 * 1024, localDate }) {
  const sizes = new Map();
  try { fs.mkdirSync(dir, { recursive: true }); } catch { /* exists */ }

  const fileFor = (day) => path.join(dir, `${day}.log`);

  function append(ev) {
    const day = localDate(now());
    let size = sizes.get(day);
    if (size == null) { try { size = fs.statSync(fileFor(day)).size; } catch { size = 0; } }
    if (size >= maxBytesPerDay) return false;
    const line = `${encrypt(JSON.stringify(ev))}\n`;
    try { fs.appendFileSync(fileFor(day), line); } catch { return false; }
    sizes.set(day, size + Buffer.byteLength(line));
    return true;
  }

  function prune() {
    const keep = Math.max(1, Number(retentionDays()) || 30);
    const cutoff = localDate(now() - keep * 86400000);
    let names = [];
    try { names = fs.readdirSync(dir); } catch { return 0; }
    let n = 0;
    for (const f of names) {
      const m = /^(\d{4}-\d{2}-\d{2})\.log$/.exec(f);
      if (m && m[1] < cutoff) { try { fs.unlinkSync(path.join(dir, f)); n += 1; sizes.delete(m[1]); } catch { /* in use */ } }
    }
    return n;
  }

  function read(day) {
    let text = '';
    try { text = fs.readFileSync(fileFor(day), 'utf8'); } catch { return []; }
    const out = [];
    for (const line of text.split('\n')) {
      if (!line) continue;
      try { out.push(JSON.parse(decrypt(line))); } catch { /* a damaged line is skipped */ }
    }
    return out;
  }

  return { append, prune, read, _file: fileFor };
}

module.exports = { createOutbox, createLocalLog };
