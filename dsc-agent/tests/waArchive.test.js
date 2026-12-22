'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const wa = require('../modules/waArchive');

const msg = (id, jid, body) => ({ _id: id, jid, body, timestamp: '2026-10-01T10:00:00Z', direction: 'in' });

test('old chats are written and read back before OneNexa is told; older pages come back in order', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-'));
  const a = 'a@s.whatsapp.net', g = 'g@g.us';
  const ids = wa.keep(dir, [msg('6a0000000000000000000001', a, 'hi'), msg('6a0000000000000000000002', g, 'group'), msg('6a0000000000000000000003', a, 'there')]);
  assert.deepEqual(ids.sort(), ['6a0000000000000000000001', '6a0000000000000000000002', '6a0000000000000000000003']);
  wa.keep(dir, [msg('6a0000000000000000000003', a, 'there')]);                 // sent twice: kept once
  fs.appendFileSync(wa.fileFor(dir, a), '{"_id":"6a00000');                    // half a line after a power cut
  const r = wa.olderThan(dir, a, '6a0000000000000000000009', 1);
  assert.deepEqual(r.messages.map((m) => m.body), ['there']);
  assert.equal(r.more, true);
  assert.deepEqual(wa.olderThan(dir, a, '6a0000000000000000000003', 10).messages.map((m) => m.body), ['hi']);
  wa.forget(dir, a);
  assert.equal(wa.olderThan(dir, a, null, 10).messages.length, 0);
  assert.equal(wa.olderThan(dir, g, null, 10).messages.length, 1);
});

test('only what OneNexa confirms leaves its database; a computer that is not the office one stops asking', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-'));
  const calls = [];
  let batches = [[msg('6a0000000000000000000001', 'a@s.whatsapp.net', 'old')], []];
  const apiClient = {
    request: async (m, p) => { calls.push(p); return { success: true, messages: batches.shift() || [] }; },
    post: async (p, body) => { calls.push(p); return { success: true, removed: body.ids.length }; },
    get: async (p) => { calls.push(p); return { detail: 'Only the office computer keeps WhatsApp files.' }; },
  };
  const k = wa.create({ apiClient, getToken: () => 't', agentId: 'ag', dir, logger: { log() {}, warn() {} } });
  assert.equal(await k.moveOld(), 1);
  assert.ok(calls.includes('/api/desktop/wa-archive/kept'));
  await k.answerAsks();                                    // refused: not the office computer
  const n = calls.length;
  await k.answerAsks();
  assert.equal(calls.length, n);                           // waits half an hour before asking again
});
