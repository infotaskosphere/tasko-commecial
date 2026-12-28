'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');

process.env.TASKOSPHERE_AGENT_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'backup-data-'));
const { create, prune, lastNight } = require('../modules/nightlyBackup');

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'backup-'));
const PASSWORD = 'a long backup password';

function server({ answer = 'ok', content = 'ENCRYPTED' } = {}) {
  const calls = [];
  return {
    calls,
    async request(method, url, body) {
      calls.push([method, url.split('?')[0], body]);
      if (answer === 'not-ours') return { success: false, detail: 'The nightly backup is saved on the super admin\'s computer only.' };
      if (url.endsWith('/backup/start')) return { success: true, job_id: 'job1' };
      if (url.includes('/backup/job/')) return { success: true, phase: answer === 'fails' ? 'error' : 'ready', size: 9, error: 'no room' };
      return { success: true };
    },
    async download(url, token, file) {
      fs.writeFileSync(file, answer === 'short' ? content.slice(0, 3) : content);
      return { status: 200, size: fs.statSync(file).size };
    },
  };
}

function make(opts = {}) {
  const clock = { at: new Date(2026, 11, 28, 22, 0) };
  const user = { id: 'boss' };
  const dir = tmp();
  const api = opts.api || server(opts);
  const backup = create({ apiClient: api, getToken: () => 'tsa_token', getUserId: () => user.id, agentId: 'agent-1', dir,
    now: () => clock.at, wait: async () => {}, settingsFile: path.join(tmp(), 'settings.json'), logger: { log() {}, warn() {} } });
  return { backup, api, clock, user, dir };
}

test('night starts at 9 pm on this computer', () => {
  assert.equal(lastNight(new Date(2026, 11, 28, 22, 0)).getDate(), 28);
  assert.equal(lastNight(new Date(2026, 11, 28, 9, 0)).getDate(), 27);
});

test('saves one dated file, keeps the password on this computer only, and is due again the next night', async () => {
  const { backup, api, clock, dir } = make();
  assert.equal(backup.due(), false);
  const state = backup.configure({ enabled: true, password: PASSWORD });
  assert.equal(state.enabled, true);
  assert.ok(!JSON.stringify(state).includes(PASSWORD));
  assert.equal(backup.due(), true);
  assert.equal(await backup.run(), true);
  assert.deepEqual(fs.readdirSync(dir), ['onenexa-backup-2026-12-28.onx']);
  assert.equal(backup.status().last_file, 'onenexa-backup-2026-12-28.onx');
  assert.equal(api.calls[0][2].password, PASSWORD);
  assert.ok(api.calls.some((c) => c[1].endsWith('/backup/saved/job1')));
  assert.equal(backup.due(), false);
  clock.at = new Date(2026, 11, 29, 20, 59);
  assert.equal(backup.due(), false);
  clock.at = new Date(2026, 11, 29, 21, 0);
  assert.equal(backup.due(), true);
});

test('a computer that was off at night backs up when next switched on', async () => {
  const { backup, clock } = make();
  backup.configure({ enabled: true, password: PASSWORD });
  await backup.run();
  clock.at = new Date(2027, 0, 2, 10, 30);
  assert.equal(backup.due(), true);
});

test('a half download never gets the backup name, and it waits an hour before trying again', async () => {
  const { backup, clock, dir } = make({ answer: 'short' });
  backup.configure({ enabled: true, password: PASSWORD });
  assert.equal(await backup.run(), false);
  assert.deepEqual(fs.readdirSync(dir), []);
  assert.match(backup.status().last_error, /incomplete/);
  assert.equal(backup.due(), false);
  clock.at = new Date(clock.at.getTime() + 61 * 60 * 1000);
  assert.equal(backup.due(), true);
});

test('says why when the server cannot build it, or this is not the super admin computer', async () => {
  for (const [answer, why] of [['fails', /no room/], ['not-ours', /super admin/]]) {
    const { backup } = make({ answer });
    backup.configure({ enabled: true, password: PASSWORD });
    assert.equal(await backup.run(), false);
    assert.match(backup.status().last_error, why);
  }
});

test('the password is not used after the computer is connected to someone else', async () => {
  const { backup, user } = make();
  backup.configure({ enabled: true, password: PASSWORD });
  user.id = 'someone-else';
  assert.equal(backup.due(), false);
  assert.equal(backup.status().enabled, false);
  assert.equal(backup.status().has_password, false);
  assert.throws(() => backup.configure({ enabled: true }), /at least 8/);
});

test('keeps only the newest few and never touches other files', () => {
  const dir = tmp();
  for (const n of ['onenexa-backup-2026-12-01.onx', 'onenexa-backup-2026-12-02.onx', 'onenexa-backup-2026-12-03.onx', 'my own notes.txt']) {
    fs.writeFileSync(path.join(dir, n), 'x');
  }
  assert.deepEqual(prune(dir, 2), ['onenexa-backup-2026-12-01.onx']);
  assert.deepEqual(fs.readdirSync(dir).sort(), ['my own notes.txt', 'onenexa-backup-2026-12-02.onx', 'onenexa-backup-2026-12-03.onx']);
});

test('the download is written to a file and a cut-off one is refused', async () => {
  const srv = http.createServer((req, res) => {
    if (req.url === '/cut') { res.writeHead(200, { 'Content-Length': 100 }); res.write('abc'); setTimeout(() => res.socket.destroy(), 20); return; }
    if (req.url === '/no') { res.writeHead(403); return res.end('no'); }
    res.writeHead(200, { 'Content-Length': 5 }); res.end('hello');
  });
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  const config = require('../config');
  const before = config.BACKEND_URL;
  config.BACKEND_URL = `http://127.0.0.1:${srv.address().port}`;
  const { download } = require('../apiClient');
  const file = path.join(tmp(), 'f');
  try {
    assert.deepEqual(await download('/ok', 't', file), { status: 200, size: 5 });
    assert.equal(fs.readFileSync(file, 'utf8'), 'hello');
    assert.equal((await download('/no', 't', file)).status, 403);
    await assert.rejects(download('/cut', 't', file));
  } finally { config.BACKEND_URL = before; srv.close(); }
});
