'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const docmatic = require('../modules/docmatic');

const folder = () => fs.mkdtempSync(path.join(os.tmpdir(), 'docmatic-'));

function server(work) {
  const sent = [];
  return {
    sent,
    get: async () => work(),
    getBinary: async () => ({ status: 200, data: Buffer.from('%PDF-sample') }),
    post: async (url, body) => { sent.push({ url, body }); return { success: true }; },
    request: async (method, url, body) => { sent.push({ url, body }); return { success: true }; },
  };
}

test('names stay as uploaded but can never leave the folder', () => {
  assert.strictEqual(docmatic.safeName('Board report FY 2025-26.pdf'), 'Board report FY 2025-26.pdf');
  assert.strictEqual(docmatic.safeName('../../etc/passwd'), 'passwd');
  assert.strictEqual(docmatic.safeName('a:b*c?.pdf'), 'a b c .pdf');
  assert.strictEqual(docmatic.safeName('CON.pdf'), '_CON.pdf');
  assert.strictEqual(docmatic.safeName('अनुबंध.pdf'), 'अनुबंध.pdf');
});

test('a finished job is kept, never overwriting, then listed and sent back', async () => {
  const dir = folder();
  let next = { success: true, asks: [], jobs: [{ job: 'j1', at: 1798300000, user_id: 'u1', user_name: 'Asha Sample', tool: 'merge',
    files: [{ i: 0, name: 'Deed.pdf', size: 11 }, { i: 1, name: 'Deed.pdf', size: 11 }] }] };
  const api = server(() => next);
  const m = docmatic.create({ apiClient: api, getToken: () => 't', agentId: 'pc1', dir });
  await m.round();
  const rows = docmatic.savedRows(dir);
  assert.deepStrictEqual(rows.map((r) => r.name).sort(), ['Deed (2).pdf', 'Deed.pdf']);
  assert.ok(api.sent.some((s) => s.url === '/api/desktop/docmatic/kept/j1'));
  await m.round();                                        // told again (the answer got lost): nothing is doubled
  assert.strictEqual(docmatic.savedRows(dir).length, 2);

  next = { success: true, jobs: [], asks: [{ ask: 'a1', kind: 'list' }, { ask: 'a2', kind: 'file', id: rows[0].id },
    { ask: 'a3', kind: 'file', id: 'nothing' }] };
  api.sent.length = 0;
  await m.round();
  assert.strictEqual(api.sent[0].body.rows.length, 2);
  assert.strictEqual(Buffer.from(api.sent[1].body.data, 'base64').toString(), '%PDF-sample');
  assert.ok(api.sent[2].body.error);
});

test('a half downloaded file is not kept, and another computer backs off', async () => {
  const dir = folder();
  const api = server(() => ({ success: true, asks: [], jobs: [{ job: 'j2', at: 1798300000, files: [{ i: 0, name: 'x.pdf', size: 999 }] }] }));
  await docmatic.create({ apiClient: api, getToken: () => 't', agentId: 'pc1', dir }).round();
  assert.strictEqual(docmatic.savedRows(dir).length, 0);
  assert.strictEqual(api.sent.length, 0);

  let asked = 0;
  const other = server(() => { asked += 1; return { success: false }; });
  const m = docmatic.create({ apiClient: other, getToken: () => 't', agentId: 'pc2', dir });
  await m.round(); await m.round();
  assert.strictEqual(asked, 1);
});
