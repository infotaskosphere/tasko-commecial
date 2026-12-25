'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.TASKOSPHERE_AGENT_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-day-'));
const platform = require('../modules/platform');
const policy = require('../modules/policy');
const idleDetector = require('../modules/idleDetector');
const activityTracker = require('../activityTracker');
const browserTracker = require('../modules/browserTracker');
const { localDate } = require('../modules/computerActivity/util');

let clock = Date.now();
const realNow = Date.now;
test.before(() => { Date.now = () => clock; });
test.after(() => { Date.now = realNow; });

function front(app, title, idleSec) {
  platform.getActiveWindow = () => ({ app, title });
  platform.getIdleSeconds = () => idleSec;
  idleDetector._tick();                       // the idle detector looks first, as it does every 5 seconds
  clock += 5000;
  activityTracker._tick();
}

test('time with no keyboard or mouse use is not counted as time in a program, and names are the friendly ones', () => {
  activityTracker.reset(); idleDetector.reset();
  front('WINWORD', 'Notice.docx - Word', 3);
  front('WINWORD', 'Notice.docx - Word', 3);
  front('WINWORD', 'Notice.docx - Word', 3);
  front('WINWORD', 'Notice.docx - Word', 300);          // gone for coffee: idle
  front('WINWORD', 'Notice.docx - Word', 305);
  front('tallyprime', 'Tally Prime - Sharma Traders', 2);
  const r = activityTracker.getReport();
  const word = r.topApps.find((a) => a.name === 'Microsoft Word');
  assert.ok(word, JSON.stringify(r.topApps));
  assert.equal(word.process, 'WINWORD');
  assert.equal(word.group, 'Microsoft Office');
  assert.equal(Math.round(word.seconds), 15);            // three readings, not five
  assert.equal(r.date, localDate());
  assert.ok(r.activeSeconds <= 20 + 5);
});

test('today\'s numbers come back after the agent restarts, but yesterday\'s do not', () => {
  activityTracker.reset();
  front('EXCEL', 'Budget.xlsx - Excel', 1);
  front('EXCEL', 'Budget.xlsx - Excel', 1);
  front('EXCEL', 'Budget.xlsx - Excel', 1);
  const saved = JSON.parse(JSON.stringify(activityTracker.exportState()));
  activityTracker.reset();
  assert.equal(activityTracker.getReport().topApps.length, 0);
  assert.equal(activityTracker.importState(saved), true);
  assert.equal(activityTracker.getReport().topApps[0].name, 'Microsoft Excel');
  assert.equal(Math.round(activityTracker.getReport().topApps[0].seconds), 15);
  assert.equal(activityTracker.importState({ ...saved, day: '2020-01-01' }), false);
  idleDetector.importState(idleDetector.exportState());
  browserTracker.importState(JSON.parse(JSON.stringify(browserTracker.exportState())));
});

test('a new day starts from zero and is dated for that day', () => {
  front('EXCEL', 'Budget.xlsx - Excel', 1);
  activityTracker.reset('2026-12-26');
  const r = activityTracker.getReport();
  assert.equal(r.date, '2026-12-26');
  assert.equal(r.topApps.length, 0);
  browserTracker.resetReport('2026-12-26');
  assert.equal(browserTracker.getReport().date, '2026-12-26');
});

test('the browser tracker uses the history to find the website for a page title', () => {
  browserTracker.resetReport();
  browserTracker.setDomainResolver((t) => (/GST Returns/.test(t) ? 'gst.gov.in' : null));
  platform.getActiveWindow = () => ({ app: 'chrome', title: 'GST Returns Dashboard - Google Chrome' });
  browserTracker._tick();
  clock += 6000; browserTracker._tick();
  clock += 6000; browserTracker._tick();
  const r = browserTracker.getReport();
  assert.equal(r.topDomains[0].domain, 'gst.gov.in');
  assert.ok(r.topDomains[0].seconds >= 10);
  browserTracker.setDomainResolver(null);
});

test('the firm\'s new switches default to off and follow the rules sent to the agent', () => {
  assert.equal(policy.DEFAULTS.track_files, false);
  assert.equal(policy.DEFAULTS.track_security, false);
  assert.equal(policy.DEFAULTS.track_titles, false);
  policy.apply({ policy: { ...policy.DEFAULTS }, consent: {} });
  assert.equal(policy.allows('files'), false);               // nothing new is recorded until an Admin turns it on
  assert.equal(policy.allows('security'), false);
  assert.equal(policy.allows('activity'), true);              // the existing rules are unchanged
  policy.apply({ policy: { ...policy.DEFAULTS, track_files: true }, consent: {} });
  assert.equal(policy.allows('files'), true);
  assert.equal(policy.allows('security'), false);
  policy.apply({ policy: { ...policy.DEFAULTS }, consent: {} });
});
