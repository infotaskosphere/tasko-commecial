'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const util = require('../modules/computerActivity/util');
const apps = require('../modules/computerActivity/apps');
const idleMod = require('../modules/computerActivity/idle');
const historyMod = require('../modules/computerActivity/history');
const filesMod = require('../modules/computerActivity/files');
const sessionMod = require('../modules/computerActivity/session');
const securityMod = require('../modules/computerActivity/security');
const { createOutbox, createLocalLog } = require('../modules/computerActivity/outbox');
const platform = require('../modules/platform');

const tmp = (p) => fs.mkdtempSync(path.join(os.tmpdir(), `tsa-${p}-`));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 3000) { const end = Date.now() + ms; while (Date.now() < end) { if (fn()) return true; await wait(40); } return fn(); }

// ── helpers ──────────────────────────────────────────────────────────────────
test('web addresses lose the query, the #part, login details and token-like path parts', () => {
  const c = util.cleanUrl('https://user:pw@www.Example.com/reset/ab12cd34ef56ab12cd34ef56ab12cd34/profile?token=SECRET&q=pan+number#frag');
  assert.deepEqual(c, { url: 'https://example.com/reset/…/profile', domain: 'example.com' });
  assert.equal(util.cleanUrl('chrome://settings'), null);
  assert.equal(util.cleanUrl('file:///C:/secret.pdf'), null);
  assert.equal(util.cleanUrl('not a url'), null);
  assert.ok(util.isInternalDomain('newtab'));
});

test('system, temporary and cache locations are skipped, real work folders are not', () => {
  assert.ok(util.isNoisePath('C:\\Users\\md\\AppData\\Local\\Google\\Chrome\\Cache\\f_00001', '\\'));
  assert.ok(util.isNoisePath('C:\\Users\\md\\Documents\\~$Budget.xlsx', '\\'));
  assert.ok(util.isNoisePath('/home/md/proj/node_modules/x/index.js', '/'));
  assert.ok(util.isNoisePath('D:\\Work\\report.docx.tmp', '\\'));
  assert.ok(!util.isNoisePath('C:\\Users\\md\\Documents\\CA Work\\Balance Sheet.xlsx', '\\'));
  assert.ok(!util.isNoisePath('D:\\Clients\\Sharma Traders\\GST Dec', '\\'));
});

test('a file name that looks sensitive is flagged from the NAME only', () => {
  for (const n of ['PAN card scan.jpg', 'Aadhaar front.pdf', 'passport.pdf', 'Salary Dec.xlsx', 'Form 16 2025.pdf', 'ITR acknowledgement.pdf', 'client.pfx']) assert.ok(util.isSensitiveName(n), n);
  for (const n of ['Balance Sheet.xlsx', 'Invoice 24.pdf', 'Holiday list.docx', 'itrain.txt', 'panther.png']) assert.ok(!util.isSensitiveName(n), n);
});

test('programs show the name people know, with their group', () => {
  const r = (a, t) => apps.resolveApp(a, t);
  assert.deepEqual(r('WINWORD', ''), { name: 'Microsoft Word', group: 'Microsoft Office' });
  assert.equal(r('EXCEL', '').name, 'Microsoft Excel');
  assert.deepEqual(r('AcroRd32', ''), { name: 'Adobe Acrobat', group: 'Adobe' });
  assert.equal(r('Photoshop', '').group, 'Adobe');
  assert.deepEqual(r('tallyprime', ''), { name: 'Tally Prime', group: 'Accounting & Tax' });
  assert.equal(r('javaw', 'Company Law Genius - ABC Pvt Ltd').name, 'Company Law Genius');
  assert.equal(r('Genius', 'GST Genius 2026').name, 'GST Genius');
  assert.equal(r('Genius', 'Welcome').name, 'Genius');
  assert.equal(r('mystery_tool.exe', '').name, 'Mystery Tool');
  assert.equal(apps.pageTitleOf('Inbox (3) - user@gmail.com - Gmail - Google Chrome'), 'Inbox (3) - user@gmail.com - Gmail');
  assert.equal(apps.pageTitleOf('GST Portal - Personal - Microsoft\u200b Edge'), 'GST Portal');
  assert.ok(apps.isPrivateWindow('New tab - InPrivate - Microsoft Edge'));
  assert.ok(apps.isPrivateWindow('Google - Incognito'));
  assert.ok(!apps.isPrivateWindow('Inbox - Gmail'));
});

// ── idle periods ─────────────────────────────────────────────────────────────
test('an idle period starts when the input really stopped and ends when it came back', () => {
  const ev = [];
  const idle = idleMod.create({ emit: (e) => ev.push(e), threshold: () => 60, activeApp: () => 'Tally Prime' });
  const T = Date.parse('2026-12-25T05:00:00Z');
  idle.sample(2, T);                         // typing
  idle.sample(30, T + 28000);                // quiet for 30 s: not yet
  idle.sample(65, T + 63000);                // 65 s quiet -> started at T-2s+... = the moment input stopped
  assert.equal(ev.length, 0);
  idle.sample(400, T + 398000);              // still quiet
  idle.sample(3, T + 405000);                // back, 3 s ago
  assert.equal(ev.length, 1);
  assert.equal(ev[0].k, 'idle');
  assert.equal(ev[0].app, 'Tally Prime');
  assert.equal(ev[0].t, new Date(T - 2000).toISOString());          // the moment the input stopped, not when it was noticed
  assert.equal(Date.parse(ev[0].end), T + 402000);                  // the moment it came back
  assert.equal(ev[0].seconds, 404);
});

test('short pauses are not idle periods, and sleep closes an open one', () => {
  const ev = [];
  const idle = idleMod.create({ emit: (e) => ev.push(e), threshold: () => 30 });   // the floor is 60 s
  const T = Date.parse('2026-12-25T05:00:00Z');
  idle.sample(45, T); idle.sample(2, T + 5000);
  assert.equal(ev.length, 0);
  idle.sample(70, T + 100000);               // idle since T+30000
  assert.ok(idle._open());
  idle.interrupt(T + 160000);                // the computer went to sleep
  assert.equal(ev.length, 1);
  assert.equal(ev[0].seconds, 130);
  assert.equal(idle._open(), null);
});

// ── browser history ──────────────────────────────────────────────────────────
async function makeChromeHistory(file, rows) {
  const initSqlJs = require('sql.js');
  const SQL = await initSqlJs({ wasmBinary: fs.readFileSync(path.join(path.dirname(require.resolve('sql.js')), 'sql-wasm.wasm')) });
  const db = new SQL.Database();
  db.run('CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER)');
  db.run('CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, visit_duration INTEGER)');
  rows.forEach((r, i) => {
    db.run('INSERT INTO urls VALUES (?,?,?,1)', [i + 1, r.url, r.title]);
    db.run('INSERT INTO visits VALUES (?,?,?,?)', [i + 1, i + 1, historyMod.msToChrome(r.ms), (r.secs || 0) * 1e6]);
  });
  fs.writeFileSync(file, Buffer.from(db.export()));
  db.close();
}

test('websites are read from the browser history with clean addresses, and are read once', async () => {
  const home = tmp('home');
  const prof = path.join(home, '.config', 'google-chrome', 'Default');
  fs.mkdirSync(prof, { recursive: true });
  const t0 = Date.parse('2026-12-25T04:00:00Z');
  await makeChromeHistory(path.join(prof, 'History'), [
    { url: 'https://www.incometax.gov.in/iec/foportal/?token=abc#x', title: 'e-Filing portal - Dashboard', ms: t0, secs: 480 },
    { url: 'https://incometax.gov.in/iec/foportal/', title: 'e-Filing portal - Dashboard', ms: t0 + 5000 },        // a reload: folded
    { url: 'https://www.youtube.com/watch?v=SECRET', title: 'Budget highlights', ms: t0 + 600000, secs: 1020 },
    { url: 'chrome://settings/', title: 'Settings', ms: t0 + 700000 },
    { url: 'https://mail.google.com/mail/u/0/#inbox', title: 'Inbox (3) - Gmail', ms: t0 + 800000 },
  ]);
  const state = {};
  const h = historyMod.create({ platform: 'linux', env: {}, home, now: () => t0 + 3600000, state, tmpDir: tmp('t') });
  const first = await h.poll();
  assert.deepEqual(first.map((v) => v.domain), ['incometax.gov.in', 'youtube.com', 'mail.google.com']);
  assert.equal(first[0].url, 'https://incometax.gov.in/iec/foportal');
  assert.equal(first[0].seconds, 480);
  assert.equal(first[0].browser, 'chrome');
  assert.ok(first.every((v) => !/token|SECRET|#/.test(v.url)));
  assert.equal(first[1].t, new Date(t0 + 600000).toISOString());
  assert.deepEqual(await h.poll(), []);                                   // nothing twice
  // the window title of a browser belongs to the site the history says
  assert.equal(h.lookupDomain('Inbox (3) - Gmail - Google Chrome', 'Inbox (3) - Gmail'), 'mail.google.com');
  assert.equal(h.lookupDomain('A page nobody visited - Google Chrome', 'A page nobody visited'), null);
});

test('a history file that cannot be read is skipped, never fatal', async () => {
  const home = tmp('home2');
  const prof = path.join(home, '.config', 'google-chrome', 'Default');
  fs.mkdirSync(prof, { recursive: true });
  fs.writeFileSync(path.join(prof, 'History'), 'not a database');
  const h = historyMod.create({ platform: 'linux', env: {}, home, now: () => Date.now(), tmpDir: tmp('t2') });
  assert.deepEqual(await h.poll(), []);
  const broken = historyMod.create({ platform: 'linux', env: {}, home, loadSql: async () => { throw new Error('no wasm'); }, logger: { warn() {} } });
  assert.deepEqual(await broken.poll(), []);
});

test('history files are found in the right places on Windows', () => {
  const root = tmp('win');
  const local = path.join(root, 'Local'); const roam = path.join(root, 'Roaming');
  for (const f of [
    path.join(local, 'Google', 'Chrome', 'User Data', 'Default', 'History'),
    path.join(local, 'Google', 'Chrome', 'User Data', 'Profile 2', 'History'),
    path.join(local, 'Microsoft', 'Edge', 'User Data', 'Default', 'History'),
    path.join(roam, 'Mozilla', 'Firefox', 'Profiles', 'abc.default', 'places.sqlite'),
  ]) { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, ''); }
  const found = historyMod.historyFiles({ platform: 'win32', env: { LOCALAPPDATA: local, APPDATA: roam }, home: root });
  assert.deepEqual(found.map((f) => `${f.browser}:${f.profile}`).sort(), ['chrome:Default', 'chrome:Profile 2', 'edge:Default', 'firefox:abc.default']);
});

// ── folders and files (real files, real watching) ────────────────────────────
function newWatcher(extra = {}) {
  const ev = [];
  let clock = Date.parse('2026-12-25T05:00:00Z');
  const w = filesMod.create({ emit: (e) => ev.push(e), schedule: (fn) => fn(), platform: 'linux', now: () => clock, logger: { warn() {} }, ...extra });
  return { w, ev, advance: (ms) => { clock += ms; }, kinds: () => ev.map((e) => `${e.k}:${e.name}`) };
}

test('a created folder and file, a change, and a delete are each reported with what they are', async () => {
  const root = tmp('files');
  fs.mkdirSync(path.join(root, 'Clients'));
  fs.writeFileSync(path.join(root, 'Clients', 'old.txt'), 'x');
  const { w, ev, advance, kinds } = newWatcher();
  w.addRoot({ path: root, where: 'disk', label: 'Documents' });
  await wait(100);

  fs.mkdirSync(path.join(root, 'Clients', 'Sharma Traders GST Dec'));
  fs.writeFileSync(path.join(root, 'Clients', 'GSTR-3B Nov.pdf'), 'pdf');
  assert.ok(await until(() => kinds().includes('folder_create:Sharma Traders GST Dec') && kinds().includes('file_create:GSTR-3B Nov.pdf')), kinds().join());
  const fc = ev.find((e) => e.name === 'GSTR-3B Nov.pdf');
  assert.equal(fc.ext, 'pdf'); assert.equal(fc.where, 'disk'); assert.equal(fc.label, 'Documents'); assert.equal(fc.dir, path.join(root, 'Clients'));

  // an old file that changes is a change (once, not for every write)
  fs.appendFileSync(path.join(root, 'Clients', 'old.txt'), 'more');
  fs.appendFileSync(path.join(root, 'Clients', 'old.txt'), 'more');
  assert.ok(await until(() => kinds().includes('file_modify:old.txt')));
  await wait(200);
  assert.equal(kinds().filter((k) => k === 'file_modify:old.txt').length, 1);

  // deleting: a file is a file, a folder is a folder, and the index knew which
  fs.rmSync(path.join(root, 'Clients', 'old.txt'));
  fs.rmdirSync(path.join(root, 'Clients', 'Sharma Traders GST Dec'));
  assert.ok(await until(() => kinds().includes('file_delete:old.txt') && kinds().includes('folder_delete:Sharma Traders GST Dec')), kinds().join());
  assert.ok(!ev.find((e) => e.name === 'old.txt' && e.k === 'file_delete').guess);
  w.stop();
});

test('temporary files, caches and program folders are not reported', async () => {
  const root = tmp('noise');
  fs.mkdirSync(path.join(root, 'node_modules'));
  const { w, ev, kinds } = newWatcher();
  w.addRoot({ path: root, where: 'disk' });
  await wait(100);
  fs.writeFileSync(path.join(root, '~$Budget.xlsx'), '');
  fs.writeFileSync(path.join(root, 'draft.tmp'), '');
  fs.writeFileSync(path.join(root, 'node_modules', 'x.js'), '');
  fs.writeFileSync(path.join(root, 'Real work.docx'), 'ok');
  assert.ok(await until(() => kinds().includes('file_create:Real work.docx')));
  await wait(200);
  assert.deepEqual(ev.map((e) => e.name), ['Real work.docx']);
  w.stop();
});

test('files made on a USB drive are tagged usb, and a sensitive name is flagged', async () => {
  const stick = tmp('usb');
  const { w, ev, kinds } = newWatcher();
  w.addRoot({ path: stick, where: 'usb', label: 'SanDisk (E:)' });
  await wait(100);
  fs.writeFileSync(path.join(stick, 'PAN card scan.jpg'), 'img');
  assert.ok(await until(() => kinds().includes('file_create:PAN card scan.jpg')));
  const e = ev[0];
  assert.equal(e.where, 'usb'); assert.equal(e.label, 'SanDisk (E:)'); assert.equal(e.sensitive, true);
  w.stop();
});

test('a folder removed with its files is reported as a folder', async () => {
  const root = tmp('rm');
  fs.mkdirSync(path.join(root, 'Old Clients 2023', 'sub'), { recursive: true });
  fs.writeFileSync(path.join(root, 'Old Clients 2023', 'a.txt'), 'a');
  const { w, kinds } = newWatcher();
  w.addRoot({ path: root, where: 'disk' });
  await wait(100);
  fs.rmSync(path.join(root, 'Old Clients 2023'), { recursive: true });
  assert.ok(await until(() => kinds().includes('folder_delete:Old Clients 2023')), kinds().join());
  w.stop();
});

test('which folders are watched: the person\'s own folders, other drives, USB; not Windows or AppData', () => {
  const home = tmp('prof');
  for (const d of ['Desktop', 'Documents', 'Downloads', 'OneDrive - Firm', 'AppData', 'ClientFiles', '.config']) fs.mkdirSync(path.join(home, d));
  const drive = tmp('drv');                              // stands in for a data drive root
  const roots = filesMod.discoverRoots({
    platform: 'linux', env: {}, home,
    drives: [{ id: drive, type: 3, label: 'Data' }, { id: '/nonexistent/E:', type: 2, usb: true, label: 'Stick' }],
  });
  const names = roots.map((r) => `${path.basename(r.path)}:${r.where}`).sort();
  assert.ok(names.includes('Desktop:disk') && names.includes('Documents:disk') && names.includes('Downloads:disk') && names.includes('ClientFiles:disk'));
  assert.ok(names.includes('OneDrive - Firm:cloud'));
  assert.ok(!names.some((n) => /^AppData|^\.config/.test(n)));
  assert.ok(roots.some((r) => r.path === drive));        // the data drive (the USB stick does not exist here, so it is not added)
});

// ── power, sleep, lock ───────────────────────────────────────────────────────
test('turned on and off come from the Windows log, and a power cut shows the last time the agent was alive', () => {
  const ev = [];
  const state = { lastAlive: Date.parse('2026-12-24T13:10:00Z') };
  const s = sessionMod.create({
    emit: (e) => ev.push(e), state, platform: 'win32', now: () => Date.parse('2026-12-25T04:00:00Z'),
    platformApi: { getPowerLog: () => ([
      { id: 6006, kind: 'off', at: '2026-12-23T13:00:00.000Z' },
      { id: 6008, kind: 'crash', at: '2026-12-25T03:31:00.000Z' },
      { id: 6005, kind: 'on', at: '2026-12-25T03:30:00.000Z' },
    ]), isScreenLocked: () => null },
  });
  s.checkPower();
  assert.deepEqual(ev.map((e) => e.k), ['power_off', 'power_off', 'power_on']);
  assert.equal(ev[0].clean, true);
  assert.equal(ev[1].clean, false); assert.equal(ev[1].approx, true);
  assert.equal(ev[1].t, '2026-12-24T13:10:00.000Z');               // the last time it was seen alive, not the restart
  const n = ev.length;
  s.checkPower();                                                    // asked again: nothing is repeated
  assert.equal(ev.length, n);
});

test('a few quiet minutes in the middle is sleep; the lock screen coming and going is lock / unlock', () => {
  const ev = [];
  let t = Date.parse('2026-12-25T05:00:00Z');
  let locked = false;
  const gaps = [];
  const s = sessionMod.create({ emit: (e) => ev.push(e), now: () => t, onGap: (at) => gaps.push(at), platformApi: { isScreenLocked: () => locked, getPowerLog: () => [] } });
  s.tick();
  t += 10000; s.tick();
  locked = true; t += 10000; s.tick();
  locked = false; t += 10000; s.tick();
  assert.deepEqual(ev.map((e) => e.k), ['lock', 'unlock']);
  const before = t;
  t += 30 * 60 * 1000; s.tick();                                      // nothing ran for 30 minutes
  assert.deepEqual(ev.slice(2).map((e) => e.k), ['sleep', 'wake']);
  assert.equal(ev[2].t, new Date(before).toISOString());
  assert.equal(ev[2].seconds, 1800);
  assert.deepEqual(gaps, [before]);
});

// ── security signals ─────────────────────────────────────────────────────────
function newSecurity(api, extra = {}) {
  const ev = []; let t = Date.parse('2026-12-25T05:00:00Z');
  const sec = securityMod.create({ emit: (e) => ev.push(e), platformApi: api, now: () => t, isPrivateWindow: apps.isPrivateWindow, ...extra });
  return { sec, ev, advance: (ms) => { t += ms; } };
}

test('a print job is reported once, with its document, printer and pages', () => {
  let push;
  const { sec, ev } = newSecurity({ watchPrintJobs: (fn) => { push = fn; return () => {}; } });
  sec.startPrint();
  const job = { jobId: 7, document: 'Form 26AS.pdf', printer: 'HP LaserJet', owner: 'md', pages: 6 };
  push([job]); push([job]); push([{ ...job, jobId: 8, document: 'Notice.docx', pages: 2 }]);
  assert.deepEqual(ev.map((e) => `${e.k}:${e.document}:${e.pages}`), ['print:Form 26AS.pdf:6', 'print:Notice.docx:2']);
});

test('antivirus off is reported when it goes off, and "cannot tell" is never "off"', () => {
  let av = [{ name: 'Windows Defender', enabled: true }];
  const { sec, ev } = newSecurity({ getAntivirus: () => av });
  sec.checkAntivirus(); assert.equal(ev.length, 0);
  av = [{ name: 'Windows Defender', enabled: false }]; sec.checkAntivirus(); sec.checkAntivirus();
  assert.deepEqual(ev.map((e) => e.k), ['av_off']);
  av = [{ name: 'Windows Defender', enabled: true }]; sec.checkAntivirus();
  assert.deepEqual(ev.map((e) => e.k), ['av_off', 'av_on']);
  av = null; sec.checkAntivirus();                                    // a computer with no Security Center
  assert.equal(ev.length, 2);
});

test('a VPN connecting, and software installed after the first look (remote tools flagged)', () => {
  let vpn = []; let sw = [{ name: 'Tally Prime', version: '4', publisher: 'Tally' }];
  const { sec, ev } = newSecurity({ listVpnAdapters: () => vpn, listInstalledSoftware: () => sw });
  sec.checkVpn(); assert.equal(ev.length, 0);
  vpn = ['TAP-Windows Adapter V9']; sec.checkVpn(); sec.checkVpn();
  assert.deepEqual(ev.map((e) => e.k), ['vpn']);
  sec.checkSoftware(); assert.equal(ev.length, 1);                    // the first look only learns what is installed
  sw = [...sw, { name: 'AnyDesk', version: '8.0', publisher: 'AnyDesk Software' }, { name: 'Notepad++', version: '8', publisher: 'Don Ho' }];
  sec.checkSoftware(); sec.checkSoftware();
  assert.deepEqual(ev.slice(1).map((e) => `${e.k}:${e.name}:${e.remote_tool ? 'remote' : ''}`), ['software_install:AnyDesk:remote', 'software_install:Notepad++:']);
});

test('a private browser window is noted, with no page detail, at most every half hour', () => {
  const { sec, ev, advance } = newSecurity({});
  sec.noteWindow({ app: 'msedge', title: 'New tab - InPrivate - Microsoft Edge', browser: 'Microsoft Edge' });
  sec.noteWindow({ app: 'msedge', title: 'Secret site - InPrivate - Microsoft Edge', browser: 'Microsoft Edge' });
  assert.equal(ev.length, 1);
  assert.deepEqual(Object.keys(ev[0]).sort(), ['browser', 'k', 't']);
  advance(31 * 60 * 1000);
  sec.noteWindow({ app: 'msedge', title: 'x - InPrivate - Microsoft Edge', browser: 'Microsoft Edge' });
  assert.equal(ev.length, 2);
  sec.noteWindow({ app: 'notepad', title: 'InPrivate.txt', browser: null });
  assert.equal(ev.length, 2);
});

// ── stores ───────────────────────────────────────────────────────────────────
test('the outbox keeps what was not sent, is capped, and the local log is encrypted per line and pruned by age', () => {
  const dir = tmp('store');
  const mem = {};
  const ob = createOutbox({ file: 'f', read: (f, d) => mem[f] || d, write: (f, v) => { mem[f] = JSON.parse(JSON.stringify(v)); }, max: 3 });
  [1, 2, 3, 4, 5].forEach((n) => ob.push({ n }));
  assert.deepEqual(ob.peek(10).map((e) => e.n), [3, 4, 5]);
  assert.equal(ob.takeDropped(), 2);
  ob.persist();
  const ob2 = createOutbox({ file: 'f', read: (f, d) => mem[f] || d, write: () => {}, max: 3 });
  assert.deepEqual(ob2.peek(10).map((e) => e.n), [3, 4, 5]);
  ob.ack(2); assert.equal(ob.size(), 1);

  const secure = require('../modules/secureStore');
  process.env.TASKOSPHERE_AGENT_DATA_DIR = dir; secure._resetForTests();
  let clock = Date.parse('2026-12-25T10:00:00Z');
  const log = createLocalLog({ dir: path.join(dir, 'log'), encrypt: secure.encrypt, decrypt: secure.decrypt, now: () => clock, retentionDays: () => 30, localDate: util.localDate });
  log.append({ k: 'file_create', path: '/secret/Client list.xlsx' });
  const raw = fs.readFileSync(log._file(util.localDate(clock)), 'utf8');
  assert.ok(!raw.includes('Client list'));
  assert.deepEqual(log.read(util.localDate(clock)), [{ k: 'file_create', path: '/secret/Client list.xlsx' }]);
  clock += 40 * 86400000;
  assert.equal(log.prune(), 1);
});

// ── Windows readers (their text parsers) ─────────────────────────────────────
test('what Windows tells us is understood: lock screen, antivirus state, adapters, power log, jobs', () => {
  assert.equal(platform.parseTasklistLocked('LogonUI.exe   1234 Console   1   20,000 K'), true);
  assert.equal(platform.parseTasklistLocked('INFO: No tasks are running which match the specified criteria.'), false);
  assert.deepEqual(platform.parseAvState(266240), { enabled: true, upToDate: true });
  assert.equal(platform.parseAvState(262144).enabled, false);
  assert.deepEqual(platform.parseVpnAdapters('[{"Name":"Ethernet","InterfaceDescription":"Intel I219"},{"Name":"Wi-Fi 2","InterfaceDescription":"TAP-Windows Adapter V9"}]'), ['TAP-Windows Adapter V9']);
  assert.deepEqual(platform.parseVpnAdapters('{"Name":"Ethernet","InterfaceDescription":"Realtek"}'), []);
  assert.deepEqual(platform.parsePowerLog('[{"Id":6005,"at":"2026-12-25T03:30:00.0000000Z"},{"Id":6006,"at":"2026-12-24T13:00:00Z"},{"Id":9,"at":"2026-12-24T13:00:00Z"}]').map((e) => e.kind), ['off', 'on']);
  assert.deepEqual(platform.parsePrintJobs('{"JobId":7,"Document":"Form.pdf","Owner":"md","TotalPages":6,"printer":"HP"}'), [{ jobId: 7, document: 'Form.pdf', printer: 'HP', owner: 'md', pages: 6 }]);
  assert.deepEqual(platform.parseSoftware('[{"DisplayName":"A","DisplayVersion":"1"},{"DisplayName":"a"},{"DisplayName":""}]').map((s) => s.name), ['A']);
  assert.equal(platform.parseLockedHint('LockedHint=yes'), true);
  assert.deepEqual(platform.getPowerLog('2026-12-25T00:00:00Z'), []);          // not Windows here: nothing, no crash
});
