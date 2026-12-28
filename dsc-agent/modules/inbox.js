// One check for everything this computer waits for (server side: backend/desktop_inbox.py).
//
// Commands, file requests, WhatsApp chat asks, History asks and DocMatic work each had their own timer and their own
// request. The modules still ask as before; their timers run on one shared clock here, and the questions that fall
// due together go to the server as one request. When nobody has wanted anything for a while the clock slows down, and
// it speeds up again the moment there is work. A server without /api/desktop/inbox is asked the old way.
'use strict';

const TICK_MS = 5000;
const QUIET_AFTER_MS = 10 * 60 * 1000;   // nothing wanted for this long: ask half as often
const OLD_SERVER_WAIT_MS = 60 * 60 * 1000;
const GATHER_MS = 250;                   // the checks of one tick arrive within this

const PARTS = {
  '/api/desktop/commands/pending': 'commands',
  '/api/desktop/depot-share/poll': 'depot',
  '/api/desktop/wa-archive/work': 'wa',
  '/api/desktop/doc-history/asks': 'history',
  '/api/desktop/docmatic/work': 'docmatic',
};
const WORK = ['commands', 'fetches', 'media_out', 'media_in', 'asks', 'forget', 'jobs', 'want_index'];

const hasWork = (res) => !!res && WORK.some((k) => (Array.isArray(res[k]) ? res[k].length > 0 : !!res[k]));

function create({ apiClient, getToken, agentId, logger = console, now = Date.now,
  every = setInterval, later = setTimeout }) {
  const jobs = new Set();
  let queue = [];
  let ticker = null;
  let ticks = 0;
  let lastWork = now();
  let oldServerUntil = 0;

  const quiet = () => now() - lastWork >= QUIET_AFTER_MS;

  function tick() {
    ticks += 1;
    if (quiet() && ticks % 2) return;                    // every other tick while nothing is happening
    const t = now();
    for (const job of jobs) {
      if (t < job.due - TICK_MS / 2) continue;
      job.due = t + job.ms;
      try { job.fn(); } catch (e) { logger.warn('[inbox] ' + e.message); }
    }
  }

  const clock = {
    set(fn, ms) {
      const job = { fn, ms, due: now() + ms };
      jobs.add(job);
      if (!ticker) {
        ticker = every(tick, TICK_MS);
        if (ticker && ticker.unref) ticker.unref();
      }
      return job;
    },
    clear(job) { jobs.delete(job); },
  };

  const noted = (res) => { if (hasWork(res)) lastWork = now(); return res; };
  const alone = (item) => apiClient.get(item.path, item.token).then(noted).then(item.resolve, item.reject);

  async function flush() {
    const batch = queue;
    queue = [];
    // One question on its own, or two of the same kind: ask its own route.
    const names = new Set(batch.map((i) => i.part));
    if (batch.length === 1 || names.size !== batch.length) { batch.forEach(alone); return; }
    const q = new URLSearchParams({ agent_id: agentId, want: [...names].join(',') });
    const depot = batch.find((i) => i.part === 'depot');
    if (depot && depot.params.get('sharing')) q.set('sharing', depot.params.get('sharing'));
    try {
      const res = await apiClient.get(`/api/desktop/inbox?${q}`, getToken());
      if (!res || !res.success || !res.parts) {
        if (res && res.detail === 'Not Found') {           // a server without the combined check
          oldServerUntil = now() + OLD_SERVER_WAIT_MS;
          batch.forEach(alone);
        } else {                                           // refused: each module reads it as before
          batch.forEach((i) => i.resolve(res));
        }
        return;
      }
      if (res.busy) lastWork = now();
      for (const item of batch) {
        const part = res.parts[item.part];
        // A part that was refused answers as its own route would have: { detail }.
        if (!part) alone(item);
        else item.resolve(part.error ? { detail: part.error.detail } : part);
      }
    } catch (e) {
      batch.forEach((i) => i.reject(e));
    }
  }

  function get(path, token) {
    const [base, query] = String(path).split('?');
    const part = PARTS[base];
    if (!part || now() < oldServerUntil) return apiClient.get(path, token).then(part ? noted : (r) => r);
    return new Promise((resolve, reject) => {
      queue.push({ part, path, token, params: new URLSearchParams(query || ''), resolve, reject });
      if (queue.length === 1) later(flush, GATHER_MS);
    });
  }

  // Everything else (posts, uploads, downloads) goes straight through.
  const api = { ...apiClient, get };
  return { api, clock, tick, flush, quiet };
}

module.exports = { create, hasWork, PARTS, TICK_MS, QUIET_AFTER_MS };
