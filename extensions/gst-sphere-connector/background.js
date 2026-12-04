/*
 * GST Sphere Connector — background worker.
 *
 * Two ways a portal file reaches us:
 *  1. a normal download from a *.gst.gov.in URL (chrome.downloads): we read the same URL again with the
 *     portal session already open in this browser;
 *  2. a file the page built in the browser (Blob), handed over by capture-main.js / capture-bridge.js.
 *
 * Every file goes to the paired Task-O-Sphere server, which recognises GSTR-1 / 3B / 2B by content,
 * keeps it in the company's portal inbox and files it into the matching GSTR-9 workspace.
 * Anything else (PDF challans, notices, other sites) is never sent.
 */
const LOG_MAX = 60;
const RETURN_EXT = /\.(json|zip|xlsx|xls)$/i;
const seen = new Map(); // sha256 → time, to skip the same file captured twice (download + blob)

async function settings() {
  const s = await chrome.storage.local.get(['server', 'key', 'enabled', 'log']);
  return { server: s.server || '', key: s.key || '', enabled: s.enabled !== false, log: s.log || [] };
}

async function addLog(entry) {
  const { log } = await settings();
  log.unshift({ at: new Date().toISOString(), ...entry });
  await chrome.storage.local.set({ log: log.slice(0, LOG_MAX) });
  const today = new Date().toISOString().slice(0, 10);
  const n = log.filter((x) => x.at.startsWith(today) && x.ok).length;
  chrome.action.setBadgeBackgroundColor({ color: '#1d4ed8' });
  chrome.action.setBadgeText({ text: n ? String(n) : '' });
}

async function sha256(buf) {
  const d = await crypto.subtle.digest('SHA-256', buf);
  return Array.from(new Uint8Array(d)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function upload(name, buf, mime, page) {
  const s = await settings();
  if (!s.enabled) return;
  if (!s.server || !s.key) {
    await addLog({ name, ok: false, error: 'Not paired — open the extension and paste the connector code from GST Sphere.' });
    return;
  }
  const h = await sha256(buf);
  const now = Date.now();
  for (const [k, t] of seen) if (now - t > 10 * 60 * 1000) seen.delete(k);
  if (seen.has(h)) return;
  seen.set(h, now);
  const fd = new FormData();
  fd.append('files', new Blob([buf], { type: mime || 'application/octet-stream' }), name || 'download');
  try {
    const url = `${s.server}/gst-annual/connector/upload?page_url=${encodeURIComponent((page || '').slice(0, 300))}`;
    const res = await fetch(url, { method: 'POST', headers: { 'X-Connector-Key': s.key }, body: fd });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      await addLog({ name, ok: false, error: (body && (body.detail?.message || body.detail)) || `Server answered ${res.status}` });
      return;
    }
    for (const r of body.results || []) {
      if (!r.ok) {
        // non-return files (challans, PDFs…) are skipped quietly unless they looked like returns
        if (/json|zip|xls/i.test(r.filename || '')) await addLog({ name: r.filename, ok: false, error: r.error });
        continue;
      }
      await addLog({ name: r.filename, ok: true, label: r.label, gstin: r.gstin, periods: r.periods, duplicate: r.duplicate,
        filed_to: (r.filed_to || []).map((f) => `${f.name} (FY ${f.fy})`) });
    }
  } catch (e) {
    seen.delete(h);
    await addLog({ name, ok: false, error: `Could not reach Task-O-Sphere: ${e.message}` });
  }
}

function fromB64(b64) {
  const bin = atob(b64);
  const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8.buffer;
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === 'captured' && sender.tab && /(^|\.)gst\.gov\.in$/.test(new URL(sender.tab.url || 'https://x').hostname)) {
    upload(msg.name, fromB64(msg.b64), msg.mime, msg.page);
  }
  if (msg && msg.type === 'status') {
    (async () => {
      const s = await settings();
      if (!s.server || !s.key) return reply({ paired: false });
      try {
        const q = new URLSearchParams({ gstin: msg.gstin || '', fy: msg.fy || '' });
        const res = await fetch(`${s.server}/gst-annual/connector/status?${q}`, { headers: { 'X-Connector-Key': s.key } });
        const body = await res.json().catch(() => ({}));
        reply(res.ok ? { paired: true, ...body } : { paired: true, error: body.detail || `Server answered ${res.status}` });
      } catch (e) { reply({ paired: true, error: `Could not reach Task-O-Sphere: ${e.message}` }); }
    })();
    return true;
  }
  return false;
});

async function fillLogin(gstin, tabId) {
  const s = await settings();
  if (!s.server || !s.key) return { ok: false, error: 'Not paired.' };
  const res = await fetch(`${s.server}/gst-annual/connector/credentials?gstin=${encodeURIComponent(gstin)}`, { headers: { 'X-Connector-Key': s.key } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) return { ok: false, error: (body.detail && (body.detail.message || body.detail)) || `Server answered ${res.status}` };
  let tab = tabId ? await chrome.tabs.get(tabId).catch(() => null) : null;
  if (!tab || !/^https:\/\/([a-z0-9-]+\.)*gst\.gov\.in\//.test(tab.url || '')) tab = await chrome.tabs.create({ url: body.login_url });
  // the portal renders its login form after load: try for up to ~12 seconds
  for (let i = 0; i < 24; i++) {
    await new Promise((r) => setTimeout(r, 500));
    try {
      const r = await chrome.tabs.sendMessage(tab.id, { type: 'gsc-fill', username: body.username, password: body.password });
      if (r && r.filled) {
        await chrome.tabs.update(tab.id, { active: true });
        return { ok: true, captcha: r.captcha, username: body.username, password_filled: !!body.password };
      }
    } catch (e) { /* page still loading */ }
  }
  return { ok: false, error: 'Could not find the login form. Open the GST portal login page and try again.' };
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'fill-login') {
    fillLogin(msg.gstin, msg.tabId).then(reply).catch((e) => reply({ ok: false, error: e.message }));
    return true;
  }
  return false;
});

chrome.downloads.onCreated.addListener(async (item) => {
  try {
    if (!item.url || !item.url.startsWith('https://')) return;
    if (!/(^|\.)gst\.gov\.in$/.test(new URL(item.url).hostname)) return;
    const guess = (item.filename || '').split(/[\\/]/).pop() || new URL(item.url).pathname.split('/').pop() || 'download';
    if (item.mime && /pdf|html|image/i.test(item.mime) && !RETURN_EXT.test(guess)) return;
    const res = await fetch(item.url, { credentials: 'include' });
    if (!res.ok) return;
    const buf = await res.arrayBuffer();
    if (buf.byteLength === 0 || buf.byteLength > 20 * 1024 * 1024) return;
    const cd = res.headers.get('content-disposition') || '';
    const m = cd.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
    await upload(m ? decodeURIComponent(m[1]) : guess, buf, res.headers.get('content-type') || item.mime, item.referrer || '');
  } catch (e) { /* the user's download itself is untouched */ }
});
