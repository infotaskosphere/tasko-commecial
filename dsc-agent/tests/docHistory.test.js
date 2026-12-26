'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const hist = require('../modules/docHistory');

const row = (id, at, company) => ({ id, at, company, user_id: 'u1', user_name: 'Asha Sample', documents: ['Directors report'], how: 'Word' });
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'hist-'));
const quiet = { log() {}, warn() {} };

test('lines are kept once, survive a half-written line and are listed by company, latest first', () => {
  const dir = tmp();
  assert.equal(hist.keep(dir, [row('1', '2026-12-20T10:00:00+05:30', 'Sample Care Foundation'), row('2', '2026-12-21T10:00:00+05:30', 'Demo Foods')]), 2);
  fs.appendFileSync(path.join(dir, 'history.jsonl'), '{"id":"3","at":"202');        // power cut
  assert.equal(hist.keep(dir, [row('1', '2026-12-20T10:00:00+05:30', 'Sample Care Foundation'),
    row('3', '2026-12-22T10:00:00+05:30', 'SAMPLE CARE FOUNDATION')]), 1);
  const list = hist.byCompany(hist.readAll(dir).values());
  assert.deepEqual(list.map((c) => [c.company, c.times]), [['SAMPLE CARE FOUNDATION', 2], ['Demo Foods', 1]]);
  assert.equal(list[0].entries.length, 2);
});

test('the computer copies the new lines before answering, and another computer stops asking', async () => {
  const dir = tmp();
  const seen = [];
  let asks = ['ask1'];
  const apiClient = {
    get: async (p) => { seen.push(p); return { success: true, asks }; },
    request: async (method, p, body) => {
      seen.push(p);
      if (method === 'GET') return { success: true, rows: p.includes('after=&') || p.endsWith('after=') ? [row('1', '2026-12-20T10:00:00+05:30', 'Demo Foods')] : [] };
      assert.equal(body.companies[0].company, 'Demo Foods');
      return { success: true };
    },
  };
  const h = hist.create({ apiClient, getToken: () => 't', agentId: 'pc', dir, logger: quiet });
  await h.answerAsks();
  assert.ok(seen.some((p) => p.includes('/doc-history/answer/ask1')));
  assert.equal(hist.readAll(dir).size, 1);

  let calls = 0;
  const other = hist.create({ apiClient: { get: async () => { calls += 1; return { success: false }; }, request: async () => ({ success: false }) },
    getToken: () => 't', agentId: 'pc2', dir: tmp(), logger: quiet });
  await other.answerAsks();
  await other.answerAsks();
  assert.equal(calls, 1);
});
