'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

function fresh() {
  process.env.TASKOSPHERE_AGENT_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-power-'));
  delete require.cache[require.resolve('../modules/powerEvents')];
  return require('../modules/powerEvents');
}

test('the start of Windows is reported once, with the time the computer came on', async () => {
  const pe = fresh();
  let t = Date.parse('2026-12-22T03:45:00Z');
  const up = 3 * 60 * 1000;                              // Windows started 3 minutes ago
  const sent = [];
  const mk = () => pe.create({ agentId: 'a1', ready: () => true, send: async (e) => { sent.push(e); return true; },
    now: () => t, uptimeMs: () => up + (t - Date.parse('2026-12-22T03:45:00Z')), logger: { log() {} } });
  const p = mk();
  p.checkBoot(); await p.flush();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].kind, 'boot');
  assert.equal(sent[0].at, '2026-12-22T03:42:00.000Z');  // when it was turned on, not when the app started
  // The app is restarted (an update) an hour later: the same start is not reported again.
  t += 60 * 60 * 1000;
  const p2 = mk();
  p2.checkBoot(); await p2.flush();
  assert.equal(sent.length, 1);
});

test('an app first started long after the computer came on does not report that start', async () => {
  const pe = fresh();
  const sent = [];
  const p = pe.create({ agentId: 'a1', ready: () => true, send: async (e) => { sent.push(e); return true; },
    uptimeMs: () => 5 * 60 * 60 * 1000, logger: { log() {} } });
  p.checkBoot(); await p.flush();
  assert.equal(sent.length, 0);
});

test('waking from sleep is reported, and events wait until OneNexa can be reached', async () => {
  const pe = fresh();
  let t = Date.parse('2026-12-22T03:00:00Z');
  const boot = t - 10 * 60 * 1000;
  let online = false;
  const sent = [];
  const p = pe.create({ agentId: 'a1', ready: () => true, send: async (e) => { if (!online) throw new Error('offline'); sent.push(e); return true; },
    now: () => t, uptimeMs: () => t - boot, logger: { log() {} } });
  p.checkBoot();
  await p.flush();
  assert.equal(sent.length, 0);                          // no internet yet: kept
  assert.equal(p._state().queue.length, 1);
  t += 2 * 60 * 60 * 1000;                               // the computer slept for two hours (same boot)
  online = true;
  await p.tick();
  assert.deepEqual(sent.map((e) => e.kind), ['boot', 'wake']);
  assert.equal(p._state().queue.length, 0);
});
