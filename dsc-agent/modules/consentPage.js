'use strict';

/**
 * consentPage.js
 * ─────────────────────────────────────────────────────────────────────────────
 * The consent screen shown to staff, served by the agent itself at
 * http://127.0.0.1:<port>/consent (opened automatically when the firm turns
 * screenshots on). Plain page, no external files. Text comes from the server so
 * the firm and Taskosphere control the wording; it is escaped here.
 */

const policy = require('./policy');

const esc = (v) => String(v == null ? '' : v)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function renderPage({ userName }) {
  const c = policy.getConsent();
  const text = c.text || { title: 'Taskosphere Agent - what this computer shares', points: [] };
  const p = policy.get();
  const rules = [
    p.track_activity ? 'Applications used' : null,
    p.track_browser ? 'Websites visited' : null,
    p.track_usb ? 'USB, DSC and smart-card devices' : null,
    p.track_activity ? 'When this computer is turned on and off, locked, and when the keyboard and mouse are not used' : null,
    p.track_files ? 'Folders and files created, changed or deleted (names and places only, never what is inside)' : null,
    p.track_security ? 'Printing, antivirus being switched off, VPN, and new software installed' : null,
    p.track_titles ? 'Window titles (which document or Tally company was open)' : null,
    p.screenshots_enabled ? `Screenshots about every ${p.screenshot_interval_min} minutes (kept ${p.retention_days} days)` : null,
    p.work_hours_only ? `Only during work hours ${p.work_start} - ${p.work_end}` : null,
  ].filter(Boolean);
  const state = c.accepted ? 'accepted' : 'pending';
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Taskosphere Agent - Privacy and consent</title>
<style>
*{box-sizing:border-box;border-radius:0}body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;background:#f4f6f9;color:#1b2430}
header{background:#0D3B66;color:#fff;padding:22px 32px}header h1{margin:0;font-size:20px;font-weight:600}header p{margin:6px 0 0;font-size:13px;opacity:.85}
main{max-width:760px;margin:24px auto;padding:0 16px}.box{background:#fff;border:1px solid #d5dce6;padding:20px 24px;margin-bottom:16px}
h2{font-size:15px;margin:0 0 10px;color:#0D3B66}ul{margin:0;padding-left:20px;line-height:1.7;font-size:14px}
.rules li{color:#0D3B66}.status{font-size:13px;padding:8px 12px;border:1px solid;display:inline-block;margin-bottom:12px}
.accepted{border-color:#1a7f37;color:#1a7f37;background:#eef8f0}.pending{border-color:#b26a00;color:#b26a00;background:#fff7e8}
button{font:inherit;font-size:14px;padding:10px 22px;border:1px solid #0D3B66;cursor:pointer;margin-right:10px}
.yes{background:#0D3B66;color:#fff}.no{background:#fff;color:#0D3B66}#msg{margin-top:14px;font-size:13px;min-height:18px}
</style></head><body>
<header><h1>${esc(text.title)}</h1><p>${userName ? 'Signed in on this computer as ' + esc(userName) : 'Taskosphere Agent'}</p></header>
<main>
<div class="box"><span class="status ${state}">${c.accepted ? 'You have accepted this notice' : 'Your decision is needed'}</span>
<h2>What your firm can see</h2><ul>${(text.points || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>
<div class="box rules"><h2>Rules currently set for you</h2>${rules.length ? `<ul>${rules.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '<p style="margin:0;font-size:14px">Nothing is being tracked right now.</p>'}</div>
<div class="box"><button class="yes" id="accept" ${c.accepted ? 'disabled' : ''}>I accept</button>
<button class="no" id="withdraw" ${c.accepted ? '' : 'disabled'}>Withdraw my consent</button><div id="msg"></div></div>
</main>
<script>
async function act(path){const m=document.getElementById('msg');m.textContent='Please wait...';
try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Consent-Page':'1'},body:'{}'});
const j=await r.json();if(!r.ok||!j.success)throw new Error(j.error||'Failed');m.textContent=j.message;setTimeout(()=>location.reload(),900)}
catch(e){m.textContent='Could not save: '+e.message}}
document.getElementById('accept').onclick=()=>act('/consent/accept');
document.getElementById('withdraw').onclick=()=>act('/consent/withdraw');
</script></body></html>`;
}

/** Mount /consent routes. Only the computer itself may use them (Host check blocks DNS-rebinding pages). */
function mount(app, { port, control, getUserName, machineName }) {
  const hostOk = (req) => {
    const h = String(req.headers.host || '').toLowerCase();
    return h === `127.0.0.1:${port}` || h === `localhost:${port}`;
  };
  app.get('/consent', (req, res) => {
    if (!hostOk(req)) return res.status(403).send('Forbidden');
    res.set('Cache-Control', 'no-store').type('html').send(renderPage({ userName: getUserName() }));
  });
  app.get('/consent/state', (req, res) => {
    if (!hostOk(req)) return res.status(403).json({ success: false });
    res.json({ success: true, consent: { ...policy.getConsent(), text: undefined }, policy: policy.get() });
  });
  const guard = (req, res) => {
    if (!hostOk(req) || req.headers['x-consent-page'] !== '1' || !req.is('application/json')) {
      res.status(403).json({ success: false, error: 'Forbidden' });
      return false;
    }
    return true;
  };
  app.post('/consent/accept', async (req, res) => {
    if (!guard(req, res)) return;
    try { await control.acceptConsent(machineName); res.json({ success: true, message: 'Thank you. Your consent is saved.' }); }
    catch (e) { res.status(502).json({ success: false, error: e.message }); }
  });
  app.post('/consent/withdraw', async (req, res) => {
    if (!guard(req, res)) return;
    try { await control.withdrawConsent(); res.json({ success: true, message: 'Consent withdrawn. Screenshots have stopped.' }); }
    catch (e) { res.status(502).json({ success: false, error: e.message }); }
  });
}

module.exports = { mount, renderPage };
