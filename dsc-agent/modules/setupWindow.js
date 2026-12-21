/**
 * The desktop app's own window on first run: sign in, then the next step for the person's role.
 *
 *   1. Sign in to Taskosphere: the e-mail and password the firm created (POST /api/desktop/signin). One e-mail with
 *      several accounts: pick the account. "Sign in using the browser instead" falls back to the browser pairing.
 *   2. The window for the role the server reports (GET /api/desktop/setup):
 *        Super Admin: choose the drive (or skip it), complete your details, team computers, Finish.
 *        Admin:       the same, but the drive only while no Super Admin has shared one.
 *        User:        what the app does on this computer, Finish.
 *
 * It is a page this agent serves on 127.0.0.1, opened as an app window (Microsoft Edge --app, which every Windows 10
 * and 11 PC has; Chrome, then the default browser, if not), so it looks and works like desktop software.
 *
 * Safety: the page and its calls need this run's random key (in the window's address and in an X-Setup-Key header).
 * Other websites can't read the key, and a page from another site can't send that header at all (CORS allows only
 * Content-Type and Authorization). The Host must be this computer (blocks DNS rebinding). The password goes from
 * here straight to Taskosphere over HTTPS; only the device credential is kept (Windows-encrypted).
 */
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { spawn, execFile } = require('child_process');

const WINDOW_W = 540;
const WINDOW_H = 900;

function browserForAppWindow() {
  const pf = process.env['ProgramFiles'] || 'C:\\Program Files';
  const pf86 = process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)';
  const local = process.env.LOCALAPPDATA || '';
  const candidates = [
    path.join(pf86, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    path.join(pf, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    path.join(local, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    path.join(pf, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    path.join(pf86, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    path.join(local, 'Google', 'Chrome', 'Application', 'chrome.exe'),
  ];
  return candidates.find((p) => { try { return p && fs.existsSync(p); } catch { return false; } }) || null;
}

/** Ask Windows for the fixed drives: [{letter, label, size, free}]. */
function listDrives() {
  if (process.platform !== 'win32') return Promise.resolve([]);
  const ps = 'Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | Select-Object DeviceID,VolumeName,Size,FreeSpace | ConvertTo-Json -Compress';
  return new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', ps], { windowsHide: true, timeout: 15000 }, (err, out) => {
      if (err) return resolve([]);
      try {
        let rows = JSON.parse(String(out || '[]'));
        if (!Array.isArray(rows)) rows = [rows];
        resolve(rows.filter((r) => r && r.DeviceID).map((r) => ({
          letter: String(r.DeviceID), label: String(r.VolumeName || ''), size: Number(r.Size) || 0, free: Number(r.FreeSpace) || 0,
        })));
      } catch { resolve([]); }
    });
  });
}

/** Windows' own "choose a folder" box, on top of the setup window. Resolves the path, or '' if cancelled. */
function pickFolder(start) {
  if (process.platform !== 'win32') return Promise.resolve('');
  const safe = String(start || '').replace(/'/g, "''");
  const ps = [
    'Add-Type -AssemblyName System.Windows.Forms',
    '$f = New-Object System.Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false; WindowState="Minimized"}',
    '$d = New-Object System.Windows.Forms.FolderBrowserDialog',
    "$d.Description = 'Choose the folder that holds your client folders'",
    '$d.ShowNewFolderButton = $false',
    safe ? `$d.SelectedPath = '${safe}'` : '',
    "if ($d.ShowDialog($f) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }",
  ].filter(Boolean).join('; ');
  return new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-STA', '-NonInteractive', '-Command', ps], { windowsHide: true, timeout: 600000 }, (err, out) => {
      resolve(err ? '' : String(out || '').trim());
    });
  });
}

function create({ port, frontendUrl, agentInfo, requestJson, apiGet, apiPost, getToken, getConnection, onSignedIn, depotShare, openUrl,
                  startBrowserPairing, logger = console }) {
  const key = crypto.randomBytes(18).toString('base64url');
  let windowOpenedAt = 0;

  function url() { return `http://127.0.0.1:${port}/setup?k=${key}`; }

  /** Open the setup window. A second call within a few seconds does nothing (no double windows). */
  function open() {
    if (Date.now() - windowOpenedAt < 4000) return;
    windowOpenedAt = Date.now();
    if (process.env.TASKOSPHERE_AGENT_NO_BROWSER === '1') { logger.log('[setup] Would open:', url()); return; }
    const exe = process.platform === 'win32' ? browserForAppWindow() : null;
    if (exe) {
      try {
        const profile = path.join(os.tmpdir(), 'taskosphere-setup-window');
        spawn(exe, [`--app=${url()}`, `--window-size=${WINDOW_W},${WINDOW_H}`, `--user-data-dir=${profile}`,
                    '--no-first-run', '--no-default-browser-check', '--disable-features=Translate'],
              { detached: true, stdio: 'ignore', windowsHide: false }).unref();
        return;
      } catch (e) { logger.warn('[setup] Could not open the app window:', e.message); }
    }
    openUrl(url());
  }

  function mount(app) {
    const hostOk = (req) => {
      const h = String(req.headers.host || '').toLowerCase();
      return h === `127.0.0.1:${port}` || h === `localhost:${port}`;
    };
    const keyOk = (req) => {
      const given = String(req.headers['x-setup-key'] || '');
      return given.length === key.length && crypto.timingSafeEqual(Buffer.from(given), Buffer.from(key));
    };
    const guard = (req, res, next) => {
      if (!hostOk(req) || !keyOk(req)) return res.status(403).json({ ok: false, error: 'Open this window from the Taskosphere tray icon.' });
      res.set('Cache-Control', 'no-store');
      next();
    };

    app.get('/setup', (req, res) => {
      if (!hostOk(req)) return res.status(403).send('Forbidden');
      if (String(req.query.k || '') !== key) {
        return res.status(403).type('html').send('<!doctype html><meta charset="utf-8"><title>Taskosphere</title><body style="font-family:Segoe UI,sans-serif;padding:40px">This link has expired. Right-click the Taskosphere icon next to the clock and choose <b>Connect to Taskosphere</b>.</body>');
      }
      res.set('Cache-Control', 'no-store').set('Referrer-Policy', 'no-referrer').type('html').send(renderPage(key));
    });
    app.get('/setup/logo.png', (req, res) => {
      if (!hostOk(req)) return res.status(403).end();
      try { res.type('png').send(fs.readFileSync(path.join(__dirname, '..', 'assets', 'taskosphere.png'))); } catch { res.status(404).end(); }
    });

    app.get('/setup/api/state', guard, async (req, res) => {
      const conn = getConnection();
      const out = { ok: true, connected: !!getToken() && conn.state === 'connected', machine_name: os.hostname(), user_name: conn.userName || null };
      if (out.connected) {
        try {
          const s = await apiGet('/api/desktop/setup', getToken());
          if (s && s.role) out.setup = s;
        } catch (e) { out.offline = true; }
        if (out.setup && out.setup.offer_drive) {
          out.drives = await listDrives();
          out.folder = depotShare.getFolder();
        }
      }
      res.json(out);
    });

    app.post('/setup/api/signin', guard, async (req, res) => {
      const b = req.body || {};
      const email = String(b.email || '').trim();
      const password = String(b.password || '');
      if (!email || !password) return res.status(400).json({ ok: false, error: 'Type your e-mail and password.' });
      let r;
      try {
        r = await requestJson('POST', '/api/desktop/signin', { email, password, user_id: b.user_id || undefined, ...agentInfo() });
      } catch (e) {
        return res.status(502).json({ ok: false, error: 'Could not reach Taskosphere. Check the internet connection and try again.' });
      }
      if (r.status !== 200 || !r.data) {
        const detail = r.data && (typeof r.data.detail === 'string' ? r.data.detail : null);
        return res.status(r.status === 429 ? 429 : 400).json({ ok: false, error: detail || (r.status === 429 ? 'Too many tries. Wait a minute and try again.' : 'Could not sign in. Try again.') });
      }
      if (r.data.requires_account_choice) return res.json({ ok: true, choose: r.data.accounts || [] });
      try { onSignedIn(r.data); } catch (e) { return res.status(500).json({ ok: false, error: 'Signed in, but the app could not start: ' + e.message }); }
      res.json({ ok: true, signed_in: true, role: r.data.role, user_name: r.data.user_name });
    });

    app.post('/setup/api/details', guard, async (req, res) => {
      try {
        const r = await apiPost('/api/desktop/setup/details', req.body || {}, getToken());
        if (r && r.ok) return res.json({ ok: true });
        res.status(400).json({ ok: false, error: (r && r.detail) || 'Could not save.' });
      } catch { res.status(502).json({ ok: false, error: 'Could not reach Taskosphere.' }); }
    });

    app.post('/setup/api/browse', guard, async (req, res) => {
      res.json({ ok: true, folder: await pickFolder((req.body || {}).start) });
    });

    app.post('/setup/api/folder', guard, async (req, res) => {
      try {
        const folder = await depotShare.setFolder((req.body || {}).folder);
        res.json({ ok: true, folder });
      } catch (e) { res.status(400).json({ ok: false, error: e.message }); }
    });

    app.post('/setup/api/browser-signin', guard, (req, res) => {
      try { startBrowserPairing(); } catch {}
      res.json({ ok: true });
    });

    app.post('/setup/api/finish', guard, (req, res) => {
      const where = (req.body || {}).open === 'team' ? `${frontendUrl}/settings/desktop-agent` : frontendUrl;
      openUrl(where);
      res.json({ ok: true });
    });
  }

  return { open, mount, url, _key: () => key };
}

// ── the window ─────────────────────────────────────────────────────────────

function renderPage(key) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Taskosphere</title>
<style>
*{box-sizing:border-box}html,body{margin:0;height:100%}body{font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;color:#0F172A;background:#fff;font-size:14px}
.top{background:linear-gradient(180deg,#0B2A4A,#16467E);color:#fff;padding:32px 36px 28px;text-align:center}
.logo{width:84px;height:84px;border-radius:22px;background:#fff;display:flex;align-items:center;justify-content:center;margin:0 auto 14px;box-shadow:0 8px 24px rgba(0,0,0,.25)}
.logo img{width:60px;height:60px;object-fit:contain}
h1{margin:0;font-size:24px;font-weight:700}h2{margin:0;font-size:21px;font-weight:700}
.sub{margin:8px 0 0;font-size:13.5px;opacity:.88;line-height:1.5}
main{padding:24px 36px}label{display:block;font-weight:600;font-size:13px;margin:0 0 14px}
input[type=email],input[type=password],input[type=text]{display:block;width:100%;height:44px;margin-top:6px;border:1px solid #CBD5E1;border-radius:10px;padding:0 14px;font:inherit;font-size:14px}
input:focus{outline:2px solid #1D4ED8;outline-offset:1px;border-color:#1D4ED8}
.btn{display:inline-flex;align-items:center;justify-content:center;height:46px;padding:0 22px;border-radius:10px;border:0;font:inherit;font-weight:700;font-size:15px;cursor:pointer}
.primary{background:#1D4ED8;color:#fff;width:100%}.row .ghost{white-space:nowrap;flex:none}.primary:hover{background:#1E40AF}.ghost{background:#fff;color:#0F172A;border:1px solid #CBD5E1}
.btn[disabled]{opacity:.6;cursor:default}
.links{display:flex;justify-content:space-between;margin-top:14px;font-size:12.5px}a,.link{color:#1D4ED8;background:none;border:0;padding:0;font:inherit;font-size:12.5px;cursor:pointer;text-decoration:underline}
.err{color:#B91C1C;font-size:13px;min-height:18px;margin:4px 0 10px}.ok{color:#15803D}
.head{display:flex;align-items:center;gap:16px;padding:24px 36px 18px;border-bottom:1px solid #E2E8F0}
.tick{width:52px;height:52px;border-radius:999px;background:#DCFCE7;display:flex;align-items:center;justify-content:center;flex:none}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-weight:700;font-size:11.5px}
.sa{background:#FEF3C7;color:#92400E}.ad{background:#DBEAFE;color:#1E3A8A}.us{background:#E2E8F0;color:#334155}
.cap{margin:0 0 8px;font-size:12px;font-weight:700;color:#475569;letter-spacing:.4px}
.card{border:1px solid #E2E8F0;border-radius:14px;padding:14px 16px;margin-bottom:10px}
.card.on{border:2px solid #1D4ED8;background:#EFF6FF}
.choice{display:flex;align-items:center;gap:12px;border:1px solid #E2E8F0;border-radius:12px;padding:11px 14px;margin-bottom:8px;cursor:pointer}
.choice.sel{border:2px solid #1D4ED8;background:#EFF6FF}.choice input{width:18px;height:18px;accent-color:#1D4ED8;margin:0}
.muted{color:#475569;font-size:12.5px;line-height:1.45}.row{display:flex;gap:8px}.row input{flex:1;margin-top:0}
.note{border-radius:12px;padding:11px 14px;font-size:12.5px;line-height:1.5;margin:10px 0}.green{background:#F0FDF4;border:1px solid #BBF7D0;color:#14532D}.amber{background:#FFFBEB;border:1px solid #FDE68A;color:#78350F}
.foot{display:flex;justify-content:flex-end;gap:10px;padding:16px 36px;border-top:1px solid #E2E8F0}
.list{margin:0;padding:0;list-style:none}.list li{display:flex;gap:12px;align-items:flex-start;border:1px solid #E2E8F0;border-radius:12px;padding:13px 14px;margin-bottom:10px}
.hidden{display:none}.spin{width:28px;height:28px;border-radius:999px;border:3px solid #DBEAFE;border-top-color:#1D4ED8;animation:s 1s linear infinite;margin:60px auto}
@keyframes s{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.spin{animation:none}}
</style></head><body>
<div id="loading"><div class="spin" role="status" aria-label="Loading"></div></div>

<section id="signin" class="hidden">
  <div class="top"><div class="logo"><img src="/setup/logo.png" alt="Taskosphere"></div><h1>Sign in to Taskosphere</h1>
  <p class="sub">Use the e-mail and password your firm created for you. This connects this computer to your firm.</p></div>
  <main><form id="f-signin" novalidate>
    <label>E-mail<input id="email" type="email" autocomplete="username" required placeholder="you@yourfirm.in"></label>
    <label>Password<input id="password" type="password" autocomplete="current-password" required placeholder="Password"></label>
    <div id="signin-err" class="err" role="alert"></div>
    <button class="btn primary" id="signin-btn" type="submit">Sign in</button>
    <div class="links"><a href="#" id="forgot">Forgot password?</a><button class="link" type="button" id="via-browser">Sign in using the browser instead</button></div>
  </form></main>
</section>

<section id="choose" class="hidden">
  <div class="top"><div class="logo"><img src="/setup/logo.png" alt="Taskosphere"></div><h1>Choose your account</h1><p class="sub">This e-mail opens more than one account.</p></div>
  <main><div id="accounts"></div><div id="choose-err" class="err" role="alert"></div></main>
</section>

<section id="role" class="hidden">
  <div class="head"><div class="tick"><svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#15803D" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg></div>
    <div><h2 id="hello">Welcome</h2><p class="muted" style="margin:4px 0 0"><span id="pill" class="pill"></span> · <span id="machine"></span> is connected</p></div></div>
  <main>
    <div id="drive-box" class="hidden">
      <p class="cap">CONNECT A DRIVE FOR DOCUMENTS DEPOT</p>
      <p class="muted" style="margin:0 0 10px">Pick the folder that holds your client folders. Documents Depot sends client files from it on WhatsApp.</p>
      <div id="drives"></div>
      <label style="margin-top:6px;margin-bottom:10px">Clients folder<span class="row" style="margin-top:6px"><input id="folder" type="text" placeholder="D:\\Clients"><button class="btn ghost" type="button" id="browse" style="height:44px">Browse…</button></span></label>
      <div id="drive-msg" class="err" role="status"></div>
      <div class="row"><button class="btn primary" type="button" id="share">Share this folder</button><button class="btn ghost" type="button" id="skip-drive">Skip</button></div>
      <div class="note amber">Files go out only while this computer is on. When it is off, requests wait and are sent when it is back.</div>
    </div>
    <div id="drive-done" class="note green hidden"></div>
    <div id="drive-by-sa" class="note green hidden"></div>

    <div id="details-box" class="hidden">
      <p class="cap" style="margin-top:14px">COMPLETE YOUR DETAILS</p>
      <label>Mobile number<input id="phone" type="text" inputmode="tel" placeholder="98250 12345"></label>
      <label>Department(s)<input id="departments" type="text" placeholder="GST, Audit"></label>
      <label>DSCs you hold (names on the certificates)<input id="dsc" type="text" placeholder="Your name, Client name"></label>
      <div id="details-msg" class="err" role="status"></div>
      <button class="btn ghost" type="button" id="save-details" style="width:100%">Save details</button>
    </div>

  </main>
  <div class="foot"><button class="btn ghost hidden" type="button" id="team">Team computers</button><button class="btn primary" type="button" id="finish" style="width:auto;padding:0 28px">Finish</button></div>
</section>

<section id="done" class="hidden"><div class="top" style="padding:60px 36px"><div class="logo"><img src="/setup/logo.png" alt="Taskosphere"></div><h1>All set</h1><p class="sub">OneNexa is opening in your browser. Taskosphere keeps working from the icon next to the clock. You can close this window.</p></div></section>

<script>
const KEY = ${JSON.stringify(key)};
const $ = (id) => document.getElementById(id);
const show = (id) => { for (const s of ['loading','signin','choose','role','done']) $(s).classList.toggle('hidden', s !== id); };
async function call(path, body) {
  const r = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers: { 'Content-Type': 'application/json', 'X-Setup-Key': KEY },
                                body: body === undefined ? undefined : JSON.stringify(body) });
  let j = {}; try { j = await r.json(); } catch {}
  if (!r.ok || j.ok === false) throw new Error(j.error || 'Something went wrong. Try again.');
  return j;
}
const gb = (n) => (n / 1073741824).toFixed(0) + ' GB';
let lastEmail = '', lastPassword = '';

async function load() {
  show('loading');
  let st;
  try { st = await call('/setup/api/state'); } catch (e) { show('signin'); $('signin-err').textContent = e.message; return; }
  if (!st.connected || !st.setup) { show('signin'); setTimeout(() => $('email').focus(), 50); return; }
  const s = st.setup, role = s.role;
  $('hello').textContent = (role === 'user' ? "You're all set, " : 'Welcome, ') + String(s.user_name || '').split(' ')[0];
  $('pill').textContent = s.role_label.toUpperCase();
  $('pill').className = 'pill ' + (role === 'super_admin' ? 'sa' : role === 'admin' ? 'ad' : 'us');
  $('machine').textContent = st.machine_name;
  $('details-box').classList.toggle('hidden', !s.offer_details);
  $('team').classList.toggle('hidden', role !== 'super_admin');
  const d = s.details || {};
  $('phone').value = d.phone || ''; $('departments').value = (d.departments || []).join(', '); $('dsc').value = (d.dsc_held || []).join(', ');
  const drive = s.drive || {};
  if (role === 'admin' && drive.shared_by_super_admin) {
    $('drive-by-sa').textContent = 'Your Super Admin has already connected a drive (' + (drive.super_admin_computer || 'their computer') + ') for Documents Depot. Nothing to do here.';
    $('drive-by-sa').classList.remove('hidden');
  }
  if (s.offer_drive) {
    if (st.folder) { $('drive-done').textContent = 'Shared for Documents Depot: ' + st.folder; $('drive-done').classList.remove('hidden'); }
    $('drive-box').classList.remove('hidden');
    $('skip-drive').textContent = st.folder ? 'Keep as it is' : 'Skip for now';
    $('folder').value = st.folder || '';
    const box = $('drives'); box.innerHTML = '';
    (st.drives || []).forEach((dr, i) => {
      const l = document.createElement('label'); l.className = 'choice'; l.style.margin = '0 0 8px';
      const inp = document.createElement('input'); inp.type = 'radio'; inp.name = 'drive'; inp.value = dr.letter;
      const txt = document.createElement('span'); txt.innerHTML = '<b></b><br><span class="muted"></span>';
      txt.querySelector('b').textContent = dr.letter + ' ' + (dr.label || 'Local disk');
      txt.querySelector('.muted').textContent = gb(dr.free) + ' free of ' + gb(dr.size);
      inp.onchange = () => { document.querySelectorAll('.choice').forEach((c) => c.classList.remove('sel')); l.classList.add('sel');
                             if (!$('folder').value.toUpperCase().startsWith(dr.letter.toUpperCase())) $('folder').value = dr.letter + '\\\\'; };
      l.append(inp, txt); box.append(l);
    });
  }
  show('role');
}

$('f-signin').onsubmit = async (e) => {
  e.preventDefault();
  const email = $('email').value.trim(), password = $('password').value;
  if (!email || !password) { $('signin-err').textContent = 'Type your e-mail and password.'; return; }
  $('signin-btn').disabled = true; $('signin-err').textContent = '';
  try {
    const r = await call('/setup/api/signin', { email, password });
    if (r.choose) { lastEmail = email; lastPassword = password; renderAccounts(r.choose); show('choose'); }
    else { $('password').value = ''; await load(); }
  } catch (err) { $('signin-err').textContent = err.message; }
  finally { $('signin-btn').disabled = false; }
};
function renderAccounts(list) {
  const box = $('accounts'); box.innerHTML = '';
  list.forEach((a) => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'card'; b.style.cssText = 'display:block;width:100%;text-align:left;background:#fff;font:inherit;cursor:pointer';
    b.innerHTML = '<b></b><div class="muted"></div>'; b.querySelector('b').textContent = a.name;
    b.querySelector('.muted').textContent = [a.company, a.role].filter(Boolean).join(' · ');
    b.onclick = async () => {
      try { await call('/setup/api/signin', { email: lastEmail, password: lastPassword, user_id: a.user_id }); lastPassword = ''; await load(); }
      catch (err) { $('choose-err').textContent = err.message; }
    };
    box.append(b);
  });
}
$('via-browser').onclick = async () => { try { await call('/setup/api/browser-signin', {}); $('signin-err').className = 'err ok'; $('signin-err').textContent = 'Click Connect on the page that opened in your browser.'; } catch {} };
$('forgot').onclick = (e) => { e.preventDefault(); call('/setup/api/finish', { open: 'login' }).catch(() => {}); };
$('browse').onclick = async () => { try { const r = await call('/setup/api/browse', { start: $('folder').value }); if (r.folder) $('folder').value = r.folder; } catch {} };
$('share').onclick = async () => {
  const m = $('drive-msg'); m.className = 'err'; m.textContent = 'Checking the folder…';
  try { const r = await call('/setup/api/folder', { folder: $('folder').value });
        m.className = 'err ok'; m.textContent = 'Shared. Documents Depot is reading the file list.';
        $('drive-done').textContent = 'Shared for Documents Depot: ' + r.folder; $('drive-done').classList.remove('hidden'); }
  catch (err) { m.textContent = err.message; }
};
$('skip-drive').onclick = () => { $('drive-box').classList.add('hidden'); };
$('save-details').onclick = async () => {
  const m = $('details-msg'); m.className = 'err';
  const split = (v) => v.split(',').map((x) => x.trim()).filter(Boolean);
  try { await call('/setup/api/details', { phone: $('phone').value, departments: split($('departments').value), dsc_held: split($('dsc').value) });
        m.className = 'err ok'; m.textContent = 'Saved.'; }
  catch (err) { m.textContent = err.message; }
};
$('team').onclick = () => call('/setup/api/finish', { open: 'team' }).catch(() => {});
$('finish').onclick = async () => { try { await call('/setup/api/finish', {}); } catch {} show('done'); setTimeout(() => window.close(), 2500); };
load();
</script></body></html>`;
}

module.exports = { create, renderPage, listDrives, pickFolder, browserForAppWindow };
