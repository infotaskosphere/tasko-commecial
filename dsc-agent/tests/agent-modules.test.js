'use strict';

// Unit tests for the cross-platform, encryption, update-signing, rules and control modules.
//   node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-test-'));
process.env.TASKOSPHERE_AGENT_DATA_DIR = tmp;

const platform = require('../modules/platform');
const secureStore = require('../modules/secureStore');
const policy = require('../modules/policy');
const control = require('../modules/control');

// ── 1. Mac / Linux parsing ───────────────────────────────────────────────────
test('macOS idle time is read from ioreg (nanoseconds)', () => {
  assert.equal(platform.parseMacIdle('| |   "HIDIdleTime" = 4500000000\n'), 4.5);
  assert.equal(platform.parseMacIdle('nothing'), 0);
});

test('Linux idle time from GNOME Mutter reply', () => {
  assert.equal(platform.parseMutterIdle('(uint64 12345,)'), 12.345);
  assert.equal(platform.parseMutterIdle('error'), null);
});

test('Linux X11 active window is parsed from xprop', () => {
  assert.equal(platform.parseXActiveWindow('_NET_ACTIVE_WINDOW(WINDOW): window id # 0x4a00007'), '0x4a00007');
  assert.equal(platform.parseXActiveWindow('_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0'), null);
  const props = platform.parseXProps([
    '_NET_WM_NAME(UTF8_STRING) = "Inbox - Gmail - Mozilla Firefox"',
    'WM_CLASS(STRING) = "Navigator", "firefox"',
    '_NET_WM_PID(CARDINAL) = 4242',
  ].join('\n'));
  assert.deepEqual(props, { title: 'Inbox - Gmail - Mozilla Firefox', cls: 'firefox', pid: 4242 });
});

test('Linux and macOS USB devices are listed, root hubs skipped', () => {
  const lsusb = [
    'Bus 001 Device 002: ID 8087:0024 Intel Corp. Integrated Rate Matching Hub',
    'Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub',
    'Bus 001 Device 007: ID 096e:0850 Feitian Technologies, Inc. ePass2003',
  ].join('\n');
  const l = platform.parseLsusb(lsusb);
  assert.deepEqual(l.map((d) => d.Name), ['Intel Corp. Integrated Rate Matching Hub', 'Feitian Technologies, Inc. ePass2003']);
  assert.equal(l[1].VendorId, '096E');
  const mac = platform.parseMacUsb(JSON.stringify({ SPUSBDataType: [{ _items: [
    { _name: 'USB Hub', vendor_id: '0x05e3', product_id: '0x0610', _items: [
      { _name: 'SanDisk Cruzer', vendor_id: '0x0781 (SanDisk)', product_id: '0x5567', serial_num: 'ABC123', location_id: '0x14100000' }] }] }] }));
  assert.deepEqual(mac.map((d) => d.Name), ['USB Hub', 'SanDisk Cruzer']);
  assert.equal(mac[1].Serial, 'ABC123');
  assert.equal(mac[1].VendorId, '0781');
});

test('active window on macOS and Linux goes through the right commands', () => {
  const real = Object.getOwnPropertyDescriptor(process, 'platform');
  const calls = [];
  const fake = (name) => Object.defineProperty(process, 'platform', { value: name });
  try {
    fake('darwin');
    platform.setRunner((file, args) => { calls.push(file); return 'Google Chrome|Gmail - Inbox'; });
    assert.deepEqual(platform.getActiveWindow(), { app: 'Google Chrome', title: 'Gmail - Inbox' });
    assert.equal(calls[0], 'osascript');

    fake('linux');
    platform.setRunner((file, args) => {
      if (file === 'xprop' && args[0] === '-root') return '_NET_ACTIVE_WINDOW(WINDOW): window id # 0x1';
      if (file === 'xprop') return '_NET_WM_NAME(UTF8_STRING) = "Tally"\nWM_CLASS(STRING) = "tally", "Tally"\n_NET_WM_PID(CARDINAL) = 99';
      if (file === 'ps') return 'tally\n';
      throw new Error('missing');
    });
    assert.deepEqual(platform.getActiveWindow(), { app: 'tally', title: 'Tally' });
    platform.setRunner(() => { throw new Error('no tools installed'); });
    assert.deepEqual(platform.getActiveWindow(), { app: 'Unknown', title: '' }); // never throws
    assert.equal(platform.getIdleSeconds(), 0);
    assert.deepEqual(platform.listUsbDevices().length >= 0, true);
  } finally {
    Object.defineProperty(process, 'platform', real);
    platform.setRunner(null);
  }
});

test('browsers are recognised on every platform', () => {
  const bt = require('../modules/browserTracker');
  for (const [app, want] of [['chrome.exe', 'chrome'], ['Google Chrome', 'chrome'], ['msedge', 'edge'], ['firefox', 'firefox'],
    ['Safari', 'safari'], ['brave-browser', 'brave'], ['Arc', 'arc'], ['excel', null], ['tally', null]]) {
    assert.equal(bt.browserOf(app), want, app);
  }
});

// ── 2. Encrypted storage ─────────────────────────────────────────────────────
test('queue, credential and logs are encrypted on disk and unreadable without the key', () => {
  const file = path.join(tmp, 'secret.json');
  secureStore.writeJson(file, [{ token: 'tsa_super-secret', endpoint: '/api/desktop/activity' }]);
  const raw = fs.readFileSync(file, 'utf8');
  assert.ok(raw.startsWith('TSAENC1:'));
  assert.ok(!raw.includes('tsa_super-secret') && !raw.includes('activity'));
  assert.deepEqual(secureStore.readJson(file)[0].token, 'tsa_super-secret');
  // tampering is detected (GCM tag), not silently accepted
  const buf = Buffer.from(raw.slice(8), 'base64'); buf[buf.length - 1] ^= 1;
  fs.writeFileSync(file, 'TSAENC1:' + buf.toString('base64'));
  assert.equal(secureStore.readJson(file, 'bad'), 'bad');
});

test('an older plain-JSON queue is still read, then saved encrypted', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-queue-'));
  process.env.TASKOSPHERE_AGENT_DATA_DIR = dir;
  fs.writeFileSync(path.join(dir, 'offline_queue.json'), JSON.stringify([{
    dedup_key: 'k1', endpoint: '/api/desktop/activity', payload: { user_id: 'u' }, token: 'tsa_old', priority: 1,
    retries: 0, maxRetries: 10, created_at: new Date().toISOString(), next_retry: new Date(0).toISOString() }]));
  delete require.cache[require.resolve('../modules/offlineQueue')];
  const q = require('../modules/offlineQueue');
  q.init();
  assert.equal(q.getQueueLength(), 1);
  assert.ok(fs.readFileSync(path.join(dir, 'offline_queue.json'), 'utf8').startsWith('TSAENC1:'));
  q.enqueue('/api/desktop/browser', { user_id: 'u2' }, 'tsa_new');
  assert.ok(!fs.readFileSync(path.join(dir, 'offline_queue.json'), 'utf8').includes('tsa_new'));
  process.env.TASKOSPHERE_AGENT_DATA_DIR = tmp;
  secureStore._resetForTests();
});

// ── 3. Signed updates ────────────────────────────────────────────────────────
test('an update is accepted only with a valid publisher signature', () => {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  process.env.TASKOSPHERE_UPDATE_PUBKEY = publicKey.export({ type: 'spki', format: 'pem' });
  const updater = require('../modules/autoUpdater');
  const installer = path.join(tmp, 'setup.exe');
  fs.writeFileSync(installer, 'real installer bytes');
  const good = crypto.sign(null, fs.readFileSync(installer), privateKey).toString('base64');
  assert.equal(updater.verifySignature(installer, good), true);
  assert.equal(updater.verifySignature(installer, null), false);          // unsigned
  assert.equal(updater.verifySignature(installer, 'AAAA'), false);        // garbage
  fs.writeFileSync(installer, 'tampered installer bytes');
  assert.equal(updater.verifySignature(installer, good), false);          // file changed after signing
  const other = crypto.generateKeyPairSync('ed25519').privateKey;
  assert.equal(updater.verifySignature(installer, crypto.sign(null, fs.readFileSync(installer), other).toString('base64')), false);
  delete process.env.TASKOSPHERE_UPDATE_PUBKEY;
});

// ── 4. Per-employee rules ────────────────────────────────────────────────────
test('rules decide what is tracked, and when', () => {
  policy.apply({ policy: { track_browser: false, work_hours_only: true, work_start: '09:00', work_end: '18:00', work_days: [0, 1, 2, 3, 4],
    unproductive_apps: ['netflix'], productive_apps: ['tally'] }, consent: { required: false, accepted: false } });
  const mondayNoon = new Date(2026, 11, 14, 12, 0);   // Mon 14 Dec 2026
  const mondayNight = new Date(2026, 11, 14, 22, 0);
  const sundayNoon = new Date(2026, 11, 13, 12, 0);
  assert.equal(policy.allows('activity', mondayNoon), true);
  assert.equal(policy.allows('browser', mondayNoon), false);   // switched off for this employee
  assert.equal(policy.allows('activity', mondayNight), false); // after hours
  assert.equal(policy.allows('activity', sundayNoon), false);  // not a work day
  assert.equal(policy.classifyApp('Netflix.exe'), 'unproductive');
  assert.equal(policy.classifyApp('Tally Prime'), 'productive');
  assert.equal(policy.classifyApp('chrome'), 'neutral');
  assert.ok(fs.readFileSync(path.join(tmp, 'policy.json'), 'utf8').startsWith('TSAENC1:')); // cached rules are encrypted too
  policy.apply({ policy: policy.DEFAULTS, consent: {} });
});

// ── 5. Consent-gated screenshots and remote commands ─────────────────────────
test('screenshots need rule + consent + work hours + someone at the computer + the interval', () => {
  const p = { screenshots_enabled: true, screenshot_interval_min: 10, idle_threshold_sec: 60 };
  const base = { now: 1_000_000_000, lastAt: 0, p, consentAccepted: true, idleSec: 5, inHours: true };
  assert.equal(control.shouldTakeScreenshot(base), true);
  assert.equal(control.shouldTakeScreenshot({ ...base, consentAccepted: false }), false);
  assert.equal(control.shouldTakeScreenshot({ ...base, p: { ...p, screenshots_enabled: false } }), false);
  assert.equal(control.shouldTakeScreenshot({ ...base, inHours: false }), false);
  assert.equal(control.shouldTakeScreenshot({ ...base, idleSec: 600 }), false);
  assert.equal(control.shouldTakeScreenshot({ ...base, lastAt: base.now - 5 * 60000 }), false);
  assert.equal(control.shouldTakeScreenshot({ ...base, lastAt: base.now - 11 * 60000 }), true);
});

function fakeControl(overrides = {}) {
  const posts = []; const notices = []; let locked = 0; let synced = 0;
  const api = {
    post: async (url, body) => { posts.push({ url, body }); return { success: true }; },
    get: async () => ({ success: true, commands: [] }),
  };
  const c = control.create({
    apiClient: api, getToken: () => 'tsa_x', getUserId: () => 'u1', agentId: 'agent-1',
    notify: (t, x) => notices.push(t), syncNow: async () => { synced += 1; }, openUrl: () => {}, consentUrl: 'http://127.0.0.1:7432/consent',
    logger: { warn() {}, log() {} }, ...overrides,
  });
  return { c, posts, notices, get synced() { return synced; } };
}

test('remote lock obeys the employee rule and reports back; sync_now syncs', async () => {
  policy.apply({ policy: { allow_remote_lock: false }, consent: {} });
  const t = fakeControl();
  const denied = await t.c.runCommand({ id: 'c1', type: 'lock' });
  assert.equal(denied.ok, false);
  assert.deepEqual(t.posts.at(-1).body.ok, false);
  const sync = await t.c.runCommand({ id: 'c2', type: 'sync_now' });
  assert.equal(sync.ok, true);
  assert.equal(t.synced, 1);
  assert.ok(t.posts.some((x) => x.url === '/api/desktop/commands/c2/result'));
  const unknown = await t.c.runCommand({ id: 'c3', type: 'format_disk' });
  assert.equal(unknown.ok, false);
  policy.apply({ policy: policy.DEFAULTS, consent: {} });
});

test('no screenshot is taken or uploaded without consent', async () => {
  policy.apply({ policy: { screenshots_enabled: true }, consent: { required: true, accepted: false } });
  const t = fakeControl();
  const res = await t.c.takeScreenshot(null);
  assert.equal(res.ok, false);
  assert.equal(t.posts.filter((x) => x.url.includes('screenshot')).length, 0);
  policy.apply({ policy: policy.DEFAULTS, consent: { accepted: false } });
});

test('consent page escapes server text and names the rules', () => {
  const page = require('../modules/consentPage');
  policy.apply({ policy: { screenshots_enabled: true, screenshot_interval_min: 20, retention_days: 14 },
    consent: { required: true, accepted: false, version: '1', text: { title: '<script>x</script>', points: ['<b>bold</b>'] } } });
  const html = page.renderPage({ userName: 'Priya <b>' });
  assert.ok(!html.includes('<script>x</script>') && !html.includes('<b>bold</b>') && !html.includes('Priya <b>'));
  assert.ok(html.includes('about every 20 minutes') && html.includes('kept 14 days'));
  assert.ok(html.includes('I accept') && html.includes('Withdraw my consent'));
  policy.apply({ policy: policy.DEFAULTS, consent: { accepted: false, text: null } });
});
