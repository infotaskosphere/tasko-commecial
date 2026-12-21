'use strict';

// The desktop app's own first-run window: the key guard, desktop sign-in (and choosing an account), the window for
// each role, sharing the drive and saving details.   node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('http');
const express = require('express');

process.env.TASKOSPHERE_AGENT_NO_BROWSER = '1';
const setupWindow = require('../modules/setupWindow');

function req(port, method, path, { body, key, host } = {}) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? '' : JSON.stringify(body);
    const r = http.request({ host: '127.0.0.1', port, path, method, headers: {
      Host: host || `127.0.0.1:${port}`, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data),
      ...(key ? { 'X-Setup-Key': key } : {}) } }, (res) => {
      let buf = ''; res.on('data', (c) => { buf += c; });
      res.on('end', () => { let j = null; try { j = JSON.parse(buf); } catch {} resolve({ status: res.statusCode, body: j, text: buf }); });
    });
    r.on('error', reject); if (data) r.write(data); r.end();
  });
}

function build(port, state, setup) {
  return setupWindow.create({
    port, frontendUrl: 'https://onenexa.in',
    agentInfo: () => ({ agent_id: 'agent-test-1', machine_name: 'PC-1', agent_version: '4.5.0', os_user: 'x' }),
    requestJson: async (m, p, b) => {
      state.calls.push([m, p, b]);
      if (b.password !== 'right') return { status: 401, data: { detail: 'The e-mail or password is not correct.' } };
      if (b.email === 'two@firm.in' && !b.user_id) return { status: 200, data: { requires_account_choice: true, accounts: [{ user_id: 'u1', name: 'A' }, { user_id: 'u2', name: 'B' }] } };
      return { status: 200, data: { status: 'signed_in', token: 'tsa_abc', user_id: b.user_id || 'u9', user_name: 'Manthan Desai', role: setup.role } };
    },
    apiGet: async (p) => { state.calls.push(['GET', p]); return setup; },
    apiPost: async (p, b) => { state.calls.push(['POST', p, b]); return { ok: true }; },
    getToken: () => state.token,
    getConnection: () => state.conn,
    onSignedIn: (r) => { state.signedIn = r; state.token = r.token; state.conn = { state: 'connected', userName: r.user_name }; },
    depotShare: { getFolder: () => state.folder, setFolder: async (f) => { if (!String(f).startsWith('D:')) throw new Error('That folder was not found on this computer.'); state.folder = f; return f; } },
    openUrl: (u) => state.opened.push(u),
    startBrowserPairing: () => state.opened.push('pairing'),
    logger: { log() {}, warn() {} },
  });
}

async function serve(setup) {
  const probe = http.createServer(); await new Promise((r) => probe.listen(0, '127.0.0.1', r));
  const port = probe.address().port; await new Promise((r) => probe.close(r));
  const state = { token: null, conn: { state: 'not_connected', userName: null }, folder: '', opened: [], signedIn: null, calls: [] };
  const sw = build(port, state, setup);
  const app = express(); app.use(express.json()); sw.mount(app);
  const server = await new Promise((r) => { const x = app.listen(port, '127.0.0.1', () => r(x)); });
  return { port, state, key: sw._key(), server };
}

const SA = { role: 'super_admin', role_label: 'Super Admin', user_name: 'Manthan Desai', offer_drive: true, can_skip_drive: true, offer_details: true,
             drive: {}, details: { phone: '', departments: [], dsc_held: [] } };

test('signing in on the desktop keeps the device key and shows the role window', async () => {
  const { port, state, key, server } = await serve(SA);
  try {
    const bad = await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'm@firm.in', password: 'wrong' } });
    assert.equal(bad.status, 400);
    assert.match(bad.body.error, /not correct/);
    assert.equal(state.token, null);
    const ok = await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'm@firm.in', password: 'right' } });
    assert.equal(ok.status, 200);
    assert.equal(ok.body.signed_in, true);
    assert.equal(state.signedIn.token, 'tsa_abc');
    const sent = state.calls.find((c) => c[1] === '/api/desktop/signin');
    assert.equal(sent[2].agent_id, 'agent-test-1');
    const st = await req(port, 'GET', '/setup/api/state', { key });
    assert.equal(st.body.connected, true);
    assert.equal(st.body.setup.role, 'super_admin');
    assert.ok(Array.isArray(st.body.drives));
  } finally { server.close(); }
});

test('one e-mail with several accounts: the person picks one', async () => {
  const { port, state, key, server } = await serve(SA);
  try {
    const r = await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'two@firm.in', password: 'right' } });
    assert.deepEqual(r.body.choose.map((a) => a.user_id), ['u1', 'u2']);
    assert.equal(state.token, null);
    const r2 = await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'two@firm.in', password: 'right', user_id: 'u2' } });
    assert.equal(r2.body.signed_in, true);
    assert.equal(state.signedIn.user_id, 'u2');
  } finally { server.close(); }
});

test('the drive is shared from the window; a wrong folder says why; details and Finish', async () => {
  const { port, state, key, server } = await serve(SA);
  try {
    await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'm@firm.in', password: 'right' } });
    const bad = await req(port, 'POST', '/setup/api/folder', { key, body: { folder: 'Z:\\Nope' } });
    assert.equal(bad.status, 400);
    assert.match(bad.body.error, /not found/);
    const ok = await req(port, 'POST', '/setup/api/folder', { key, body: { folder: 'D:\\Clients' } });
    assert.equal(ok.body.folder, 'D:\\Clients');
    const st = await req(port, 'GET', '/setup/api/state', { key });
    assert.equal(st.body.folder, 'D:\\Clients');
    const d = await req(port, 'POST', '/setup/api/details', { key, body: { phone: '9825012345', departments: ['GST'] } });
    assert.equal(d.body.ok, true);
    assert.deepEqual(state.calls.find((c) => c[1] === '/api/desktop/setup/details')[2], { phone: '9825012345', departments: ['GST'] });
    await req(port, 'POST', '/setup/api/finish', { key, body: {} });
    await req(port, 'POST', '/setup/api/finish', { key, body: { open: 'team' } });
    assert.deepEqual(state.opened, ['https://onenexa.in', 'https://onenexa.in/settings/desktop-agent']);
  } finally { server.close(); }
});

test('a User is never offered the drive', async () => {
  const { port, key, server } = await serve({ ...SA, role: 'user', role_label: 'User', offer_drive: false, offer_details: false });
  try {
    await req(port, 'POST', '/setup/api/signin', { key, body: { email: 'u@firm.in', password: 'right' } });
    const st = await req(port, 'GET', '/setup/api/state', { key });
    assert.equal(st.body.setup.role, 'user');
    assert.equal(st.body.drives, undefined);
  } finally { server.close(); }
});

test('the window and its calls need this run\'s key, from this computer only', async () => {
  const { port, key, server } = await serve(SA);
  try {
    assert.equal((await req(port, 'GET', '/setup?k=wrong')).status, 403);
    const page = await req(port, 'GET', `/setup?k=${key}`);
    assert.equal(page.status, 200);
    assert.match(page.text, /Sign in to Taskosphere/);
    assert.equal((await req(port, 'GET', `/setup?k=${key}`, { host: 'evil.example:80' })).status, 403);   // DNS rebinding
    assert.equal((await req(port, 'GET', '/setup/api/state')).status, 403);                               // no key header
    assert.equal((await req(port, 'GET', '/setup/api/state', { key: 'x'.repeat(key.length) })).status, 403);
    assert.equal((await req(port, 'POST', '/setup/api/signin', { body: { email: 'm@firm.in', password: 'right' } })).status, 403);
    const ok = await req(port, 'GET', '/setup/api/state', { key });
    assert.equal(ok.status, 200);
    assert.equal(ok.body.connected, false);
  } finally { server.close(); }
  const other = await serve(SA);
  other.server.close();
  assert.notEqual(other.key, key);                                                                         // a new key every run
});
