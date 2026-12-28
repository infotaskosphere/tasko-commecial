const test = require('node:test');
const assert = require('node:assert');
const { create, QUIET_AFTER_MS } = require('../modules/inbox');

function setup(answer) {
  const calls = [];
  let t = 1000000;
  let pending = [];
  const apiClient = {
    get: async (path) => { calls.push(path); return answer(path); },
    post: async (path) => { calls.push('POST ' + path); return { success: true }; },
  };
  const inbox = create({ apiClient, getToken: () => 'tok', agentId: 'a1', now: () => t,
    every: () => ({}), later: (fn) => pending.push(fn), logger: { warn() {} } });
  const flush = async () => { const run = pending; pending = []; await Promise.all(run.map((fn) => fn())); await new Promise((r) => setImmediate(r)); };
  return { inbox, calls, flush, pass: (ms) => { t += ms; } };
}

const ask = (inbox, path) => inbox.api.get(`${path}?agent_id=a1`, 'tok');

test('checks that fall due together go as one request, and each gets its own answer', async () => {
  const { inbox, calls, flush } = setup(() => ({ success: true, busy: false, parts: {
    commands: { success: true, commands: [] }, depot: { success: true, fetches: [] }, wa: { error: { status: 404, detail: 'Computer not found' } } } }));
  const a = ask(inbox, '/api/desktop/commands/pending');
  const b = inbox.api.get('/api/desktop/depot-share/poll?agent_id=a1&sharing=1', 'tok');
  const c = ask(inbox, '/api/desktop/wa-archive/work');
  await flush();
  assert.deepStrictEqual(calls, ['/api/desktop/inbox?agent_id=a1&want=commands%2Cdepot%2Cwa&sharing=1']);
  assert.deepStrictEqual(await a, { success: true, commands: [] });
  assert.deepStrictEqual(await b, { success: true, fetches: [] });
  assert.deepStrictEqual(await c, { detail: 'Computer not found' });
});

test('one check on its own, and anything else, uses its own route', async () => {
  const { inbox, calls, flush } = setup(() => ({ success: true }));
  const a = ask(inbox, '/api/desktop/docmatic/work');
  await flush();
  await a;
  await inbox.api.get('/api/desktop/control/policy', 'tok');
  await inbox.api.post('/api/desktop/consent', {}, 'tok');
  assert.deepStrictEqual(calls, ['/api/desktop/docmatic/work?agent_id=a1', '/api/desktop/control/policy', 'POST /api/desktop/consent']);
});

test('a server without the combined check is asked the old way', async () => {
  const { inbox, calls, flush } = setup((path) => (path.startsWith('/api/desktop/inbox') ? { detail: 'Not Found' } : { success: true }));
  const first = [ask(inbox, '/api/desktop/wa-archive/work'), ask(inbox, '/api/desktop/docmatic/work')];
  await flush();
  await Promise.all(first);
  assert.strictEqual(calls.length, 3);
  const next = [ask(inbox, '/api/desktop/wa-archive/work'), ask(inbox, '/api/desktop/docmatic/work')];
  await Promise.all(next);
  assert.strictEqual(calls.filter((p) => p.startsWith('/api/desktop/inbox')).length, 1);
});

test('a lost connection reaches every module as before', async () => {
  const { inbox, flush } = setup(() => { throw new Error('offline'); });
  const a = ask(inbox, '/api/desktop/wa-archive/work');
  const b = ask(inbox, '/api/desktop/docmatic/work');
  const both = Promise.all([assert.rejects(a, /offline/), assert.rejects(b, /offline/)]);
  await flush();
  await both;
});

test('the shared clock runs jobs when due, half as often when nothing is wanted, and at once again after work', async () => {
  let reply = { success: true, asks: [] };
  const { inbox, pass, flush } = setup(() => reply);
  const ran = { fast: 0, slow: 0 };
  const fast = inbox.clock.set(() => { ran.fast += 1; }, 5000);
  inbox.clock.set(() => { ran.slow += 1; }, 15000);
  const minute = () => { for (let i = 0; i < 12; i += 1) { pass(5000); inbox.tick(); } };
  minute();
  assert.deepStrictEqual(ran, { fast: 12, slow: 4 });
  pass(QUIET_AFTER_MS);
  assert.strictEqual(inbox.quiet(), true);
  ran.fast = 0; ran.slow = 0;
  minute();
  assert.strictEqual(ran.fast, 6);
  assert.strictEqual(ran.slow, 3);
  reply = { success: true, asks: [{ id: 'x' }] };
  const a = ask(inbox, '/api/desktop/docmatic/work');
  await flush();
  await a;
  assert.strictEqual(inbox.quiet(), false);
  inbox.clock.clear(fast);
  ran.fast = 0;
  minute();
  assert.strictEqual(ran.fast, 0);
});
