'use strict';

// Documents Depot folder sharing: listing, staying inside the folder, the local page, and serving a file.
//   node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-depot-'));
process.env.TASKOSPHERE_AGENT_DATA_DIR = path.join(tmp, 'data');

const depotShare = require('../modules/depotShare');

const root = path.join(tmp, 'Clients');
const put = (rel, body = 'pdf') => { const p = path.join(root, ...rel.split('/')); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, body); };
put('Sharma Traders/KYC/PAN Card.pdf', 'PAN-BYTES');
put('Sharma Traders/GST/GSTR3B Oct 2025.pdf');
put('Sharma Traders/GST/~$GSTR3B.xlsx');            // Office lock file
put('Sharma Traders/Thumbs.db');
fs.writeFileSync(path.join(tmp, 'secret.txt'), 'outside');
try { fs.symlinkSync(path.join(tmp, 'secret.txt'), path.join(root, 'Sharma Traders', 'link.txt')); } catch { /* no symlinks here */ }

function fakeApi() {
  const calls = [];
  return {
    calls,
    replies: {},
    async post(p, body) { calls.push(['POST', p, body]); return { success: true }; },
    async get(p) { calls.push(['GET', p]); return this.replies[p.split('?')[0]] || { success: true, fetches: [], share_allowed: true }; },
    async request(m, p, body) { calls.push([m, p, body]); return { success: true }; },
  };
}

test('the folder list has client files only: no lock files, system files or links', () => {
  const { files, capped } = depotShare.listFolder(root);
  assert.equal(capped, false);
  assert.deepEqual(files.map((f) => f.rel).sort(), ['Sharma Traders/GST/GSTR3B Oct 2025.pdf', 'Sharma Traders/KYC/PAN Card.pdf']);
  assert.ok(files.every((f) => typeof f.size === 'number' && f.mtime));
});

test('a file outside the shared folder can never be reached', () => {
  assert.ok(depotShare.resolveInside(root, 'Sharma Traders/KYC/PAN Card.pdf'));
  for (const bad of ['../secret.txt', 'Sharma Traders/../../secret.txt', '/etc/passwd', 'C:/Windows/win.ini', 'Sharma Traders\\..\\..\\secret.txt',
    '', 'Sharma Traders', 'Sharma Traders/link.txt', 'Sharma Traders/KYC/missing.pdf']) {
    assert.equal(depotShare.resolveInside(root, bad), null, bad);
  }
});

test('the folder must be a real folder, typed in full, and not a whole drive', async () => {
  const share = depotShare.create({ apiClient: fakeApi(), getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await assert.rejects(share.setFolder('Clients'), /full folder path/);
  await assert.rejects(share.setFolder(path.join(tmp, 'nope')), /not found/);
  await assert.rejects(share.setFolder(path.join(root, 'Sharma Traders', 'KYC', 'PAN Card.pdf')), /not a folder/);
  await assert.rejects(share.setFolder(path.parse(tmp).root), /not a whole drive/);
  assert.equal(await share.setFolder(root), root);
  assert.equal(share.getFolder(), root);
});

test('sharing sends the file list (names only) and serving uploads just the asked file', async () => {
  const api = fakeApi();
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await share.setFolder(root);
  const index = api.calls.find((c) => c[1] === '/api/desktop/depot-share/index');
  assert.equal(index[2].folder_label, root);
  assert.equal(index[2].files.length, 2);
  assert.ok(!JSON.stringify(index[2]).includes('PAN-BYTES'));              // contents are never in the list
  api.replies['/api/desktop/depot-share/poll'] = { success: true, share_allowed: true, fetches: [{ id: 'f1', rel: 'Sharma Traders/KYC/PAN Card.pdf', max_bytes: 1000 }] };
  await share.poll();
  const up = api.calls.find((c) => c[1] === '/api/desktop/depot-share/upload/f1');
  assert.equal(Buffer.from(up[2].data_b64, 'base64').toString(), 'PAN-BYTES');
  assert.equal(up[2].name, 'PAN Card.pdf');
});

test('a moved file or one above the size limit is reported, not uploaded', async () => {
  const api = fakeApi();
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await share.serve({ id: 'f2', rel: 'Sharma Traders/KYC/Old PAN.pdf', max_bytes: 1000 });
  await share.serve({ id: 'f3', rel: 'Sharma Traders/KYC/PAN Card.pdf', max_bytes: 3 });
  await share.serve({ id: 'f4', rel: '../secret.txt', max_bytes: 1000 });
  const fails = api.calls.filter((c) => c[1].startsWith('/api/desktop/depot-share/fail/')).map((c) => c[1].split('/').pop());
  assert.deepEqual(fails, ['f2', 'f3', 'f4']);
  assert.ok(!api.calls.some((c) => c[1].includes('/upload/')));
});

test('stopping sharing sends an empty list', async () => {
  const api = fakeApi();
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await share.setFolder('');
  const index = api.calls.find((c) => c[1] === '/api/desktop/depot-share/index');
  assert.deepEqual([index[2].folder_label, index[2].files.length], ['', 0]);
  await share.setFolder(root);
});

test('only a page from this agent can change the folder', async () => {
  const express = require('express');
  const app = express();
  app.use(express.json());
  const share = depotShare.create({ apiClient: fakeApi(), getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  const server = app.listen(0, '127.0.0.1');
  await new Promise((r) => server.once('listening', r));
  const port = server.address().port;
  depotShare.mount(app, { port, share });
  const call = (headers, body) => fetch(`http://127.0.0.1:${port}/depot-share/folder`, { method: 'POST', headers, body: JSON.stringify(body) });
  try {
    // no page header (what another website's form or fetch would send)
    assert.equal((await call({ 'Content-Type': 'application/json' }, { folder: tmp })).status, 403);
    // wrong host (a DNS-rebinding page); fetch() cannot set Host, so use http.request
    const status = await new Promise((resolve, reject) => {
      const body = JSON.stringify({ folder: tmp });
      const r = require('http').request({ host: '127.0.0.1', port, path: '/depot-share/folder', method: 'POST',
        headers: { Host: `evil.test:${port}`, 'Content-Type': 'application/json', 'X-Depot-Page': '1', 'Content-Length': Buffer.byteLength(body) } },
      (res) => { res.resume(); resolve(res.statusCode); });
      r.on('error', reject); r.end(body);
    });
    assert.equal(status, 403);
    const ok = await call({ 'Content-Type': 'application/json', 'X-Depot-Page': '1' }, { folder: root });
    assert.equal(ok.status, 200);
    assert.equal(share.getFolder(), root);
    const page = await (await fetch(`http://127.0.0.1:${port}/depot-share`)).text();
    assert.ok(page.includes('Documents Depot') && page.includes('Clients'));
  } finally {
    server.close();
  }
});

test('a computer not connected to an Admin cannot share, and a folder set earlier is cleared', async () => {
  const api = fakeApi();
  api.replies['/api/desktop/depot-share/poll'] = { success: true, fetches: [], share_allowed: false };
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'staff1', logger: { warn() {} } });
  await assert.rejects(share.setFolder(root), /Admin or Super Admin/);
  // a folder shared before (older agent, or the person was an Admin then) is cleared on the next check-in
  const allowedApi = fakeApi();
  const before = depotShare.create({ apiClient: allowedApi, getToken: () => 'tok', agentId: 'staff1', logger: { warn() {} } });
  await before.setFolder(root);
  assert.equal(share.getFolder(), root);
  await share.poll();
  assert.equal(share.getFolder(), '');
  assert.equal(share.isAllowed(), false);
  const cleared = api.calls.filter((c) => c[1] === '/api/desktop/depot-share/index').pop();
  assert.deepEqual([cleared[2].folder_label, cleared[2].files.length], ['', 0]);
  assert.ok(!api.calls.some((c) => c[1].includes('/upload/')));
  assert.match(depotShare.renderPage('', false), /only tracks activity/);
  await before.setFolder(root);                                    // put back for the other tests
});

test('offline: sharing cannot be switched on until the server has said this computer may share', async () => {
  const api = fakeApi();
  api.get = async () => { throw new Error('offline'); };
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a9', logger: { warn() {} } });
  await assert.rejects(share.setFolder(root), /Could not check/);
});

test('every client folder is listed even past the file limit', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-many-'));
  for (const name of ['369 CAPITAL', 'Alpha Traders', 'Zeta Traders']) {
    fs.mkdirSync(path.join(root, name, 'GST'), { recursive: true });
    for (let i = 0; i < 4; i++) fs.writeFileSync(path.join(root, name, 'GST', `f${i}.pdf`), 'x');
  }
  fs.mkdirSync(path.join(root, 'Empty Client'));
  const list = depotShare.listFolder(root, { maxFiles: 5 });
  assert.equal(list.files.length, 5);
  assert.equal(list.capped, true);
  const by = Object.fromEntries(list.folders.map((f) => [f.rel, f.files]));
  assert.equal(by['Zeta Traders'], 4);                 // after the limit, still listed and counted
  assert.equal(by['Zeta Traders/GST'], 4);
  assert.equal(by['Empty Client'], 0);
});

test('after the whole list, only new, changed or deleted files are sent', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-chg-'));
  const add = (rel) => { fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true }); fs.writeFileSync(path.join(dir, rel), 'x'); };
  for (let i = 0; i < 30; i++) add(`Client ${i}/GST/f.pdf`);
  const api = fakeApi();
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await share.setFolder(dir);
  assert.equal(api.calls.filter((c) => c[1] === '/api/desktop/depot-share/index').length, 1);
  add('Client 3/GST/new.pdf');
  fs.rmSync(path.join(dir, 'Client 7/GST/f.pdf'));
  await share.pushIndex();
  const chg = api.calls.filter((c) => c[1] === '/api/desktop/depot-share/index-changes');
  assert.equal(chg.length, 1);
  assert.deepEqual(chg[0][2].upsert.map((f) => f.rel), ['Client 3/GST/new.pdf']);
  assert.deepEqual(chg[0][2].remove, ['Client 7/GST/f.pdf']);
  assert.equal(chg[0][2].expect_count, 30);
  assert.equal(api.calls.filter((c) => c[1] === '/api/desktop/depot-share/index').length, 1);   // not sent whole again
  await share.pushIndex();
  assert.equal(api.calls.filter((c) => c[1] === '/api/desktop/depot-share/index-changes').length, 1);   // nothing changed
});

test('WhatsApp files are copied to this computer, checked, and sent up when someone opens one', async () => {
  const crypto = require('crypto');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-media-'));
  process.env.TASKOSPHERE_AGENT_MEDIA_DIR = dir;
  const photo = Buffer.from('\x89PNG a client photo');
  const sha = crypto.createHash('sha256').update(photo).digest('hex');
  const api = fakeApi();
  let n = 0;
  api.get = async (p) => {
    api.calls.push(['GET', p]);
    n += 1;
    if (n === 1) return { success: true, fetches: [], share_allowed: true, media_out: [{ name: 'S__PHOTO1.png', size: photo.length }, { name: '../evil.png' }] };
    return { success: true, fetches: [], share_allowed: true, media_in: ['S__PHOTO1.png', 'S__GONE.png'] };
  };
  api.getBinary = async (p) => { api.calls.push(['BIN', p]); return { status: 200, headers: { 'x-sha256': sha, 'x-content-type': 'image/png' }, data: photo }; };
  const share = depotShare.create({ apiClient: api, getToken: () => 'tok', agentId: 'a1', logger: { warn() {} } });
  await share.poll();
  assert.deepEqual(fs.readFileSync(path.join(dir, 'S__PHOTO1.png')), photo);
  const kept = api.calls.find((c) => c[1] === '/api/desktop/depot-share/media/S__PHOTO1.png/kept');
  assert.equal(kept[2].sha256, sha);                       // the database copy goes only after an exact copy is here
  assert.ok(!api.calls.some((c) => String(c[1]).includes('evil')));   // a name with a path in it is never used
  await share.poll();
  const up = api.calls.find((c) => c[1] === '/api/desktop/depot-share/media/S__PHOTO1.png/upload');
  assert.equal(Buffer.from(up[2].data_b64, 'base64').toString(), photo.toString());
  assert.equal(up[2].content_type, 'image/png');
  assert.ok(api.calls.some((c) => c[1] === '/api/desktop/depot-share/media/S__GONE.png/missing'));
  delete process.env.TASKOSPHERE_AGENT_MEDIA_DIR;
});
