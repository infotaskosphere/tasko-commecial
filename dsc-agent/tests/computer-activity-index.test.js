'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

function setup({ rules = {}, ready = true, sendOk = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-ca-'));
  process.env.TASKOSPHERE_AGENT_DATA_DIR = dir;
  const secure = require('../modules/secureStore');
  secure._resetForTests();
  let p = { track_activity: true, track_browser: true, track_usb: true, track_files: true, track_security: true, track_titles: true, idle_threshold_sec: 60, retention_days: 30, ...rules };
  const policy = {
    get: () => p,
    allows: (kind) => ({ activity: p.track_activity, browser: p.track_browser, files: p.track_files, security: p.track_security, usb: p.track_usb }[kind]),
  };
  const sent = [];
  let clock = Date.parse('2026-12-25T05:00:00Z');
  const state = { ready, sendOk };
  const ca = require('../modules/computerActivity').create({
    agentId: 'agent1', policy, secure, dataDir: dir, now: () => clock, platform: 'linux', env: {}, home: dir,
    platformApi: { isScreenLocked: () => null, getPowerLog: () => [], listDrives: () => [], watchPrintJobs: () => () => {}, getAntivirus: () => null, listVpnAdapters: () => [], listInstalledSoftware: () => [] },
    ready: () => state.ready,
    send: async (payload) => { if (!state.sendOk) throw new Error('offline'); sent.push(payload); return true; },
    timers: { set: () => ({}), clear: () => {} }, logger: { warn() {}, log() {} },
  });
  return { ca, sent, state, secure, dir, advance: (ms) => { clock += ms; }, setRules: (r) => { p = { ...p, ...r }; }, now: () => clock };
}

test('events are sent in batches with an id, and only removed once OneNexa has them', async () => {
  const s = setup();
  s.ca.emit({ k: 'file_create', path: '/a/b.pdf', name: 'b.pdf', where: 'disk' });
  s.ca.emit({ k: 'visit', domain: 'gst.gov.in', url: 'https://gst.gov.in/x', title: 'GST', seconds: 60 });
  s.state.sendOk = false;
  assert.equal(await s.ca.flush(), false);
  assert.equal(s.ca.status().pending, 2);                       // kept
  s.state.sendOk = true;
  assert.equal(await s.ca.flush(), true);
  assert.equal(s.sent.length, 1);
  assert.equal(s.sent[0].events.length, 2);
  assert.ok(s.sent[0].batch_id.startsWith('agent1-'));
  assert.ok(s.sent[0].events.every((e) => e.id && e.t));
  assert.equal(s.ca.status().pending, 0);
});

test('nothing is sent while the computer is not connected, and it is all sent afterwards', async () => {
  const s = setup({ ready: false });
  s.ca.emit({ k: 'file_delete', path: '/a/x.txt', name: 'x.txt', where: 'disk' });
  assert.equal(await s.ca.flush(), false);
  assert.equal(s.sent.length, 0);
  s.state.ready = true;
  await s.ca.flush();
  assert.equal(s.sent[0].events[0].k, 'file_delete');
});

test('each kind of event follows the firm\'s switch for it', async () => {
  const s = setup({ rules: { track_files: false, track_security: false } });
  s.ca.emit({ k: 'file_create', path: '/a', name: 'a', where: 'disk' });
  s.ca.emit({ k: 'print', document: 'x.pdf', printer: 'HP' });
  s.ca.emit({ k: 'visit', domain: 'a.com', url: 'https://a.com', title: 't', seconds: 1 });
  s.ca.emit({ k: 'power_on' });
  assert.deepEqual(s.ca._parts.outbox.peek(10).map((e) => e.k), ['visit', 'power_on']);
  s.setRules({ track_activity: false, track_browser: false });
  s.ca.emit({ k: 'visit', domain: 'b.com', url: 'https://b.com', title: 't', seconds: 1 });
  s.ca.emit({ k: 'idle', seconds: 100 });
  s.ca.emit({ k: 'power_on' });                                    // turned on / off follows the activity switch too
  assert.equal(s.ca._parts.outbox.size(), 2);
});

test('window titles are left out when the firm turns them off', () => {
  const s = setup({ rules: { track_titles: false } });
  s.ca.emit({ k: 'app_focus', app: 'Tally Prime', title: 'Tally Prime - Sharma Traders', seconds: 90 });
  const e = s.ca._parts.outbox.peek(1)[0];
  assert.equal(e.app, 'Tally Prime');
  assert.equal(e.title, undefined);
});

test('OneNexa is sent a capped amount; the computer keeps everything', async () => {
  const s = setup();
  const { DAILY_CAP } = require('../modules/computerActivity');
  for (let i = 0; i < DAILY_CAP.file_modify + 25; i++) s.ca.emit({ k: 'file_modify', path: `/w/f${i}.txt`, name: `f${i}.txt`, where: 'disk' });
  assert.equal(s.ca._parts.outbox.size(), DAILY_CAP.file_modify);
  assert.equal(s.ca.status().dropped.file_modify, 25);
  const local = s.ca._parts.localLog.read(require('../modules/computerActivity/util').localDate(s.now()));
  assert.equal(local.length, DAILY_CAP.file_modify + 25);          // the full record is on the office computer
  await s.ca.flush();
  assert.equal(s.sent[0].dropped.file_modify, 25);                 // and OneNexa is told how many were left out
  s.advance(26 * 3600 * 1000);                                      // next day: the counts start again
  s.ca.emit({ k: 'file_modify', path: '/w/new.txt', name: 'new.txt', where: 'disk' });
  assert.equal(s.ca.status().today.file_modify, 1);
});

test('the program in front is recorded as time segments with its document, and idle time ends a segment', () => {
  const s = setup();
  const t0 = s.now();
  s.ca.noteWindow({ app: 'tallyprime', title: 'Tally Prime - Sharma Traders', at: t0 });
  s.ca.noteWindow({ app: 'tallyprime', title: 'Tally Prime - Sharma Traders', at: t0 + 5000 });
  s.ca.noteWindow({ app: 'WINWORD', title: 'Notice.docx - Word', at: t0 + 600000 });          // 10 minutes in Tally
  s.ca.noteWindow({ app: 'WINWORD', title: 'Notice.docx - Word', idle: true, at: t0 + 700000 });  // then the keyboard went quiet
  s.ca.noteWindow({ app: 'chrome', title: 'Inbox - Gmail - Google Chrome', at: t0 + 705000 });
  s.ca.noteWindow({ app: 'chrome', title: 'GST Portal - Google Chrome', at: t0 + 710000 });      // 5 s in the browser: too short to list
  s.ca.noteWindow({ app: 'notepad', title: 'x', at: t0 + 730000 });
  const out = s.ca._parts.outbox.peek(10);
  assert.deepEqual(out.map((e) => `${e.app}|${e.title || ''}|${e.seconds}`), ['Tally Prime|Tally Prime - Sharma Traders|600', 'Microsoft Word|Notice.docx - Word|100', 'Google Chrome||25']);
  assert.equal(out[2].group, 'Browser');
});

test('idle readings from the idle detector become idle periods', () => {
  const s = setup();
  const t0 = s.now();
  s.ca.noteIdleSample(2, t0);
  s.ca.noteIdleSample(120, t0 + 118000);
  s.ca.noteIdleSample(500, t0 + 498000);
  s.ca.noteIdleSample(1, t0 + 520000);
  const e = s.ca._parts.outbox.peek(5).filter((x) => x.k === 'idle');
  assert.equal(e.length, 1);
  assert.equal(e[0].seconds, 521);                     // from 2 s before the first reading to 1 s before the last
});

test('start() runs without trouble and registers its timers', () => {
  const s = setup();
  const handles = [];
  const dir = s.dir;
  const secure = s.secure;
  const ca = require('../modules/computerActivity').create({
    agentId: 'a', policy: { get: () => ({ track_activity: true, track_files: true, track_security: true, track_titles: true }), allows: () => true },
    secure, dataDir: dir, platform: 'linux', env: {}, home: dir, ready: () => false, send: async () => true,
    platformApi: { isScreenLocked: () => false, getPowerLog: () => [], listDrives: () => [], watchPrintJobs: () => () => {}, getAntivirus: () => null, listVpnAdapters: () => [], listInstalledSoftware: () => [] },
    timers: { set: (fn, ms) => { handles.push(ms); return { unref() {} }; }, clear: () => {} }, logger: { warn() {} },
  });
  ca.start();
  assert.ok(handles.length >= 8);
  return ca.stop();
});
