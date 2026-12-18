// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const { createQueue } = require("./push_queue");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test("only one job runs at a time and they run in the order they were added", async () => {
  const q = createQueue({ concurrency: 1 });
  let active = 0, maxActive = 0;
  const order = [];
  const job = (n) => q.run(async () => {
    active++; maxActive = Math.max(maxActive, active);
    await sleep(15);
    order.push(n);
    active--;
    return n * 2;
  });
  const results = await Promise.all([job(1), job(2), job(3), job(4)]);
  assert.deepEqual(results, [2, 4, 6, 8]);
  assert.deepEqual(order, [1, 2, 3, 4]);
  assert.equal(maxActive, 1);
});

test("a job that fails does not stop the ones behind it", async () => {
  const q = createQueue({ concurrency: 1 });
  const a = q.run(async () => { throw new Error("boom"); });
  const b = q.run(async () => "fine");
  await assert.rejects(a, /boom/);
  assert.equal(await b, "fine");
});

test("with concurrency 2 two jobs overlap but never three", async () => {
  const q = createQueue({ concurrency: 2 });
  let active = 0, maxActive = 0;
  const job = () => q.run(async () => { active++; maxActive = Math.max(maxActive, active); await sleep(15); active--; });
  await Promise.all([job(), job(), job(), job(), job()]);
  assert.equal(maxActive, 2);
});

test("a pause is kept between jobs", async () => {
  const q = createQueue({ concurrency: 1, gapMs: 40 });
  const starts = [];
  const job = () => q.run(async () => { starts.push(Date.now()); });
  await Promise.all([job(), job(), job()]);
  assert.ok(starts[1] - starts[0] >= 35, `gap was ${starts[1] - starts[0]} ms`);
  assert.ok(starts[2] - starts[1] >= 35, `gap was ${starts[2] - starts[1]} ms`);
});

test("when too many are waiting, the extra one is refused with QUEUE_FULL and the others still run", async () => {
  const q = createQueue({ concurrency: 1, maxQueued: 2 });
  const slow = q.run(() => sleep(30));        // running
  const w1 = q.run(async () => 1);            // waiting 1
  const w2 = q.run(async () => 2);            // waiting 2
  await assert.rejects(q.run(async () => 3), (e) => e.code === "QUEUE_FULL");
  await slow;
  assert.equal(await w1, 1);
  assert.equal(await w2, 2);
  assert.equal(q.size(), 0);
});
