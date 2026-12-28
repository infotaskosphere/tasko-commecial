'use strict';

/**
 * DocMatic files, kept on the super admin's computer (the server side is backend/desktop_docmatic.py).
 *
 * - When someone uses a DocMatic tool, this computer picks up a copy of the results and keeps it in
 *   Documents\OneNexa DocMatic\<year-month>, with one line each in index.jsonl.
 * - The Saved files tab asks this computer for that list, or for one of the files.
 *
 * Only the super admin's computer does this. Any other computer is told so by OneNexa, and then only checks again every
 * half hour.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');

const EVERY_MS = 5000;
const NOT_OURS_WAIT_MS = 30 * 60 * 1000;
const MAX_ROWS = 2000;
const MAX_SEND = 40 * 1024 * 1024;

function docmaticFolder() {
  return process.env.TASKOSPHERE_AGENT_DOCMATIC_DIR || path.join(os.homedir(), 'Documents', 'OneNexa DocMatic');
}

const indexIn = (dir) => path.join(dir, 'index.jsonl');

/** A file name Windows and macOS accept, never a path. */
function safeName(name) {
  let base = String(name || '').replace(/\\/g, '/').split('/').pop()
    // eslint-disable-next-line no-control-regex
    .replace(/[<>:"/\\|?*\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').replace(/^[ .]+|[ .]+$/g, '');
  if (/^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(base)) base = `_${base}`;
  const ext = path.extname(base).slice(0, 10);
  let stem = base.slice(0, base.length - path.extname(base).length);
  while (Buffer.byteLength(stem, 'utf8') > 150) stem = stem.slice(0, -1);
  return (stem + ext) || 'file';
}

function readIndex(dir) {
  const out = new Map();
  let text = '';
  try { text = fs.readFileSync(indexIn(dir), 'utf8'); } catch (e) {
    if (e.code !== 'ENOENT') throw e;
    return out;
  }
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    try {
      const row = JSON.parse(line);
      if (row && row.id && row.path) out.set(String(row.id), row);
    } catch { /* a half-written last line after a power cut */ }
  }
  return out;
}

function addToIndex(dir, row) {
  let lead = '';
  try { const text = fs.readFileSync(indexIn(dir), 'utf8'); if (text && !text.endsWith('\n')) lead = '\n'; } catch { /* new */ }
  fs.appendFileSync(indexIn(dir), `${lead}${JSON.stringify(row)}\n`);
}

/** Write under the uploaded name; a second file of the same name becomes "name (2)". Never overwrites. */
function saveFile(dir, month, name, data) {
  const folder = path.join(dir, month);
  fs.mkdirSync(folder, { recursive: true });
  const clean = safeName(name);
  const ext = path.extname(clean);
  const stem = clean.slice(0, clean.length - ext.length);
  for (let n = 1; n < 1000; n += 1) {
    const shown = n === 1 ? clean : `${stem} (${n})${ext}`;
    try {
      fs.writeFileSync(path.join(folder, shown), data, { flag: 'wx' });
      return `${month}/${shown}`;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
    }
  }
  throw new Error('Too many files of the same name');
}

/** The full path of a kept file, only if it is inside the folder. */
function within(dir, relative) {
  const full = path.resolve(dir, relative);
  return full.startsWith(path.resolve(dir) + path.sep) ? full : null;
}

function savedRows(dir) {
  return [...readIndex(dir).values()]
    .filter((r) => { const p = within(dir, r.path); return p && fs.existsSync(p); })
    .sort((a, b) => String(b.at).localeCompare(String(a.at)))
    .slice(0, MAX_ROWS)
    .map((r) => ({ id: r.id, at: r.at, user_id: r.user_id || '', user_name: r.user_name || '', tool: r.tool || '',
      name: path.basename(r.path), size: r.size || 0 }));
}

function create({ apiClient, getToken, agentId, logger = console, dir = docmaticFolder(),
  clock = { set: setInterval, clear: clearInterval } }) {
  let notOursUntil = 0;
  let busy = false;
  let timer = null;
  const q = `agent_id=${encodeURIComponent(agentId)}`;

  async function keepJob(job, known) {
    const month = new Date((job.at || Date.now() / 1000) * 1000).toISOString().slice(0, 7);
    let all = true;
    for (const f of job.files || []) {
      const id = `${job.job}-${f.i}`;
      if (known.has(id)) continue;
      const got = await apiClient.getBinary(`/api/desktop/docmatic/file/${encodeURIComponent(job.job)}/${f.i}?${q}`,
        getToken(), { timeoutMs: 180000 });
      if (got.status !== 200 || got.data.length !== f.size) { all = false; continue; }
      const row = { id, at: new Date((job.at || 0) * 1000).toISOString(), user_id: job.user_id, user_name: job.user_name,
        tool: job.tool, size: f.size, path: saveFile(dir, month, f.name, got.data) };
      addToIndex(dir, row);
      known.set(id, row);
    }
    if (all) await apiClient.post(`/api/desktop/docmatic/kept/${encodeURIComponent(job.job)}`, { agent_id: agentId }, getToken());
  }

  async function answer(ask) {
    const body = { agent_id: agentId };
    if (ask.kind === 'list') {
      body.rows = savedRows(dir);
    } else {
      const row = readIndex(dir).get(String(ask.id));
      const full = row && within(dir, row.path);
      if (!full || !fs.existsSync(full)) body.error = 'That file is no longer in the DocMatic folder.';
      else if (fs.statSync(full).size > MAX_SEND) body.error = 'That file is too large to send. Open it on the super admin\'s computer.';
      else {
        body.file = { id: row.id, user_id: row.user_id || '', name: path.basename(full) };
        body.data = fs.readFileSync(full).toString('base64');
      }
    }
    await apiClient.request('POST', `/api/desktop/docmatic/answer/${encodeURIComponent(ask.ask)}`, body, getToken(),
      { timeoutMs: 180000 });
  }

  async function round() {
    if (busy || !getToken() || Date.now() < notOursUntil) return;
    busy = true;
    try {
      const res = await apiClient.get(`/api/desktop/docmatic/work?${q}`, getToken());
      if (!res || !res.success) { notOursUntil = Date.now() + NOT_OURS_WAIT_MS; return; }
      for (const ask of res.asks || []) await answer(ask);       // someone is waiting on the screen
      if ((res.jobs || []).length) {
        fs.mkdirSync(dir, { recursive: true });
        const known = readIndex(dir);
        for (const job of res.jobs) await keepJob(job, known);
      }
    } catch (e) {
      logger.warn('[docmatic] ' + e.message);
    } finally { busy = false; }
  }

  function start() {
    if (!timer) timer = clock.set(round, EVERY_MS);
    return api;
  }
  function stop() { if (timer) clock.clear(timer); timer = null; }

  const api = { start, stop, round };
  return api;
}

module.exports = { create, safeName, saveFile, savedRows, readIndex, docmaticFolder };
