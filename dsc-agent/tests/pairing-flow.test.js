'use strict';

// End-to-end: the real agent against a mock Taskosphere backend.
//   node --test tests/
const test   = require('node:test');
const assert = require('node:assert/strict');
const http   = require('http');
const fs     = require('fs');
const os     = require('os');
const path   = require('path');
const { spawn } = require('child_process');

const AGENT = path.join(__dirname, '..', 'agent.js');
const secureStore = require('../modules/secureStore');

function mockBackend() {
  const calls = [];
  const state = { approveAfter: 2, claims: 0, rejectDevice: false };
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const auth = req.headers.authorization || '';
      calls.push({ method: req.method, url: req.url, auth, body });
      const json = (status, data) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(data)); };
      if (req.url === '/api/desktop/pair/start') return json(200, { code: 'ABCD2345', claim_token: 'c'.repeat(43), expires_in: 60 });
      if (req.url === '/api/desktop/pair/claim') {
        state.claims += 1;
        if (state.claims < state.approveAfter) return json(200, { status: 'pending' });
        return json(200, { status: 'approved', token: 'tsa_device-token', user_id: 'u1', user_name: 'Manthan Desai', device_id: 'd1' });
      }
      if (req.url === '/api/desktop/signin') {
        const b = JSON.parse(body || '{}');
        if (b.password !== 'right') return json(401, { detail: 'The e-mail or password is not correct.' });
        return json(200, { status: 'signed_in', token: 'tsa_desktop-token', user_id: 'u2', user_name: 'Priya Shah', device_id: 'd2', role: 'user' });
      }
      if (req.url.startsWith('/api/desktop/depot-share/poll')) return json(200, { success: true, fetches: [], share_allowed: true });
      if (req.url === '/api/desktop/setup') return json(200, { role: 'user', role_label: 'User', user_name: 'Priya Shah', offer_drive: false, offer_details: false });
      if (auth === 'Bearer tsa_device-token' && state.rejectDevice) return json(401, { detail: 'Could not validate credentials' });
      return json(200, { ok: true });
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, calls, state, port: server.address().port })));
}

function startAgent(env) {
  const child = spawn(process.execPath, [AGENT], { env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'] });
  let out = '';
  child.stdout.on('data', (d) => { out += d; });
  child.stderr.on('data', (d) => { out += d; });
  return { child, output: () => out };
}

async function waitFor(fn, ms = 20000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const v = await fn();
    if (v) return v;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error('timed out');
}

async function stop(agent) {
  agent.child.kill('SIGTERM');
  await new Promise((r) => agent.child.once('exit', r));
}

test('pairs once, keeps working after a restart, and asks again when disconnected', { timeout: 150000 }, async () => {
  const backend = await mockBackend();
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-'));
  const env = {
    TASKOSPHERE_BACKEND_URL: `http://127.0.0.1:${backend.port}`,
    TASKOSPHERE_FRONTEND_URL: 'https://app.test',
    TASKOSPHERE_AGENT_DATA_DIR: dataDir,
    TASKOSPHERE_AGENT_NO_BROWSER: '1',
    TASKOSPHERE_AGENT_BROWSER_PAIRING: '1',          // this test covers the browser pairing; the setup window has its own test
    TASKOSPHERE_AGENT_TRAY_KEY: 'k'.repeat(48),
  };
  const trayState = () => fetch('http://127.0.0.1:7432/tray/state?format=lines', { headers: { 'X-Tray-Key': 'k'.repeat(48) } })
    .then((r) => r.text()).then((t) => Object.fromEntries(t.split('\n').map((l) => l.split('\t'))));
  const credFile = path.join(dataDir, 'credential.json');

  // 1. First start: no credential → pairing, browser page, approval, saved.
  let agent = startAgent(env);
  try {
    await waitFor(() => fs.existsSync(credFile), 60000);   // slow Windows runners: encryption goes through PowerShell
    const onDisk = fs.readFileSync(credFile, 'utf8');
    assert.ok(onDisk.startsWith('TSAENC1:') && !onDisk.includes('tsa_device-token'), 'credential is stored encrypted');
    process.env.TASKOSPHERE_AGENT_DATA_DIR = dataDir; secureStore._resetForTests();
    const saved = secureStore.readJson(credFile);
    assert.equal(saved.token, 'tsa_device-token');
    assert.equal(saved.user_id, 'u1');
    assert.match(agent.output(), /Would open: https:\/\/app\.test\/agent\/pair\?code=ABCD2345/);
    // Reports go out with the device credential.
    await waitFor(() => backend.calls.some((c) => c.url === '/api/desktop/system' && c.auth === 'Bearer tsa_device-token'));
    // The web app pushing a browser session does not replace the device credential.
    const pushed = await fetch('http://127.0.0.1:7432/api/auth', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: 'browser-jwt', user_id: 'u1' }),
    }).then((r) => r.json());
    assert.match(pushed.message, /own credential/);
    // Tray routes need the per-run key; with it the icon shows who is connected.
    assert.equal((await fetch('http://127.0.0.1:7432/tray/state')).status, 403);
    const shown = await trayState();
    assert.equal(shown.connected, 'true');
    assert.equal(shown.status_text, 'Connected as Manthan Desai');
    assert.equal(shown.notice_title, 'Taskosphere Agent connected');
    // A log file is written (the agent has no window).
    assert.ok(fs.readFileSync(path.join(dataDir, 'agent.log'), 'utf8').includes('Connected (device)'));
    // Connect on sign-in: the web app may ask whether this computer is connected; other websites may not.
    const pending = (origin) => fetch('http://127.0.0.1:7432/pair/pending', { headers: origin ? { Origin: origin } : {} });
    assert.equal((await (await pending('https://onenexa.in')).json()).connected, true);
    assert.equal((await pending()).status, 403);
    assert.notEqual((await pending('https://evil.example')).status, 200);
  } finally {
    await stop(agent);
  }

  // 2. Restart: uses the saved credential, no new pairing.
  const pairStarts = backend.calls.filter((c) => c.url === '/api/desktop/pair/start').length;
  const systemBefore = backend.calls.filter((c) => c.url === '/api/desktop/system').length;
  agent = startAgent(env);
  try {
    await waitFor(() => backend.calls.filter((c) => c.url === '/api/desktop/system').length > systemBefore);
    assert.equal(backend.calls.filter((c) => c.url === '/api/desktop/pair/start').length, pairStarts);

    // 3. Disconnected from Settings: the backend rejects the credential → it is
    //    cleared and the agent asks to connect again.
    backend.state.rejectDevice = true;
    backend.state.claims = -1000; // keep the new pairing pending
    await fetch('http://127.0.0.1:7432/sync', { method: 'POST' });
    await waitFor(() => !fs.existsSync(credFile));
    assert.match(agent.output(), /disconnected from Taskosphere/);
    const after = await trayState();
    assert.equal(after.connected, 'false');
    assert.equal(after.notice_title, 'Taskosphere Agent was disconnected');
    // "Connect to Taskosphere" in the tray starts pairing again and opens the browser.
    await fetch('http://127.0.0.1:7432/tray/command', { method: 'POST', headers: { 'X-Tray-Key': 'k'.repeat(48), 'Content-Type': 'application/json' }, body: JSON.stringify({ cmd: 'connect' }) });
    await waitFor(() => (agent.output().match(/Would open: https:\/\/app\.test\/agent\/pair/g) || []).length >= 1);
    assert.equal((await trayState()).connected, 'false');
    // While it waits to be connected, the signed-in web app gets the code (and approves it with the person's login).
    const waiting = await (await fetch('http://127.0.0.1:7432/pair/pending', { headers: { Origin: 'https://onenexa.in' } })).json();
    assert.deepEqual([waiting.connected, waiting.code], [false, 'ABCD2345']);
  } finally {
    await stop(agent);
    backend.server.close();
  }
});


test('after installing, no window opens on the desktop: the web app connects the computer and sets the drive', { timeout: 150000 }, async () => {
  const backend = await mockBackend();
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-'));
  const clients = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-clients-'));
  fs.mkdirSync(path.join(clients, 'Sharma Traders'));
  const env = {
    TASKOSPHERE_BACKEND_URL: `http://127.0.0.1:${backend.port}`,
    TASKOSPHERE_FRONTEND_URL: 'https://app.test',
    TASKOSPHERE_AGENT_DATA_DIR: dataDir,
    TASKOSPHERE_AGENT_NO_BROWSER: '1',
    TASKOSPHERE_AGENT_SETUP_WINDOW: '1',
    TASKOSPHERE_AGENT_TRAY_KEY: 'k'.repeat(48),
  };
  const web = (p, body) => fetch('http://127.0.0.1:7432' + p, { method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', Origin: 'https://onenexa.in' }, body: body ? JSON.stringify(body) : undefined });
  const credFile = path.join(dataDir, 'credential.json');
  const agent = startAgent(env);
  try {
    await waitFor(() => backend.calls.some((c) => c.url === '/api/desktop/pair/start'), 60000);    // ready for the browser
    assert.doesNotMatch(agent.output(), /Would open/);                                            // no desktop window, no tab
    const other = await fetch('http://127.0.0.1:7432/web/setup', { headers: { Origin: 'https://evil.example' } });
    assert.equal(other.status, 403);
    assert.equal((await (await web('/web/setup')).json()).connected, false);
    // the web app's pop-up asks for the code and approves it with the person's own sign-in (the mock approves)
    const pending = await (await web('/pair/pending')).json();
    assert.ok(pending.code);
    await waitFor(() => fs.existsSync(credFile), 60000);
    await waitFor(async () => (await (await web('/web/setup')).json()).connected, 30000);
    const bad = await web('/web/depot-folder', { folder: path.join(clients, 'nope') });
    assert.equal(bad.status, 400);
    const ok = await (await web('/web/depot-folder', { folder: clients })).json();
    assert.equal(ok.folder, clients);
    assert.equal((await (await web('/web/setup')).json()).folder, clients);
    // Databridge asks this computer about Tally: closed here, so it says so instead of failing. Another website gets nothing.
    assert.ok((await (await fetch('http://127.0.0.1:7432/health')).json()).features.includes('tally'));
    const t = await (await web('/web/tally/status', { port: 9 })).json();
    assert.deepEqual([t.ok, t.running], [true, false]);
    const stranger = await fetch('http://127.0.0.1:7432/web/tally/status', { method: 'POST', headers: { Origin: 'https://evil.example', 'Content-Type': 'application/json' }, body: '{}' });
    assert.equal(stranger.status, 403);
  } finally { await stop(agent); backend.server.close(); }
});

test("the agent's own Documents Depot page can save (browsers send the agent's own origin)", { timeout: 150000 }, async () => {
  const backend = await mockBackend();
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-'));
  const env = { TASKOSPHERE_BACKEND_URL: `http://127.0.0.1:${backend.port}`, TASKOSPHERE_FRONTEND_URL: 'https://app.test',
                TASKOSPHERE_AGENT_DATA_DIR: dataDir, TASKOSPHERE_AGENT_NO_BROWSER: '1', TASKOSPHERE_AGENT_BROWSER_PAIRING: '1',
                TASKOSPHERE_AGENT_TRAY_KEY: 'k'.repeat(48) };
  const agent = startAgent(env);
  try {
    await waitFor(() => /Agent server/i.test(agent.output()) || backend.calls.length > 0, 60000);
    const r = await fetch('http://127.0.0.1:7432/depot-share/folder', { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Depot-Page': '1', Origin: 'http://127.0.0.1:7432' }, body: JSON.stringify({ folder: 'Z:\\Nope' }) });
    const body = await r.json();                                   // JSON, not an HTML error page
    assert.notEqual(r.status, 500);
    assert.equal(body.success, false);
    const evil = await fetch('http://127.0.0.1:7432/depot-share/folder', { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Depot-Page': '1', Origin: 'https://evil.example' }, body: '{}' });
    assert.equal(evil.status, 403);
    assert.equal((await evil.json()).ok, false);
  } finally { await stop(agent); backend.server.close(); }
});

test('inside the OneNexa software (embedded): no browser, no own tray, a code is ready for the software to approve', { timeout: 150000 }, async () => {
  const backend = await mockBackend();
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tsa-emb-'));
  const env = { TASKOSPHERE_BACKEND_URL: `http://127.0.0.1:${backend.port}`, TASKOSPHERE_FRONTEND_URL: 'https://app.test',
                TASKOSPHERE_AGENT_DATA_DIR: dataDir, TASKOSPHERE_AGENT_EMBEDDED: '1', TASKOSPHERE_AGENT_TRAY_KEY: 'k'.repeat(48) };
  const agent = startAgent(env);
  try {
    await waitFor(() => backend.calls.some((c) => /pair\/start/.test(c.url)), 60000);
    const r = await fetch('http://127.0.0.1:7432/pair/pending', { headers: { Origin: 'https://onenexa.in' } });
    const body = await r.json();
    assert.ok(body.code, JSON.stringify(body));
    assert.doesNotMatch(agent.output(), /Would open/);           // never opens a browser
    assert.doesNotMatch(agent.output(), /\[tray\] (Started|Launch)/);
  } finally { await stop(agent); backend.server.close(); }
});
