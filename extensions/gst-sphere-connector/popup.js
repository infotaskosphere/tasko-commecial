const $ = (id) => document.getElementById(id);
const MONTHS = ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'];

function fyList() {
  const d = new Date();
  const end = d.getMonth() >= 3 ? d.getFullYear() + 1 : d.getFullYear();
  return [0, 1, 2, 3].map((i) => `${end - 1 - i}-${String(end - i).slice(2)}`);
}

function decodeCode(code) {
  const raw = (code || '').trim();
  if (!raw.startsWith('GSC1.')) throw new Error('This is not a GST Sphere connector code.');
  const b64 = raw.slice(5).replace(/-/g, '+').replace(/_/g, '/');
  const obj = JSON.parse(atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4)));
  if (!obj.u || !obj.k) throw new Error('The code is incomplete — copy it again.');
  return { server: obj.u.replace(/\/+$/, ''), key: obj.k };
}

async function render() {
  const s = await chrome.storage.local.get(['server', 'key', 'enabled', 'log', 'gstin', 'fy']);
  const paired = !!(s.server && s.key);
  $('unpaired').classList.toggle('hidden', paired);
  $('paired').classList.toggle('hidden', !paired);
  if (!paired) return;
  $('enabled').checked = s.enabled !== false;
  $('server').textContent = new URL(s.server).host;
  const fys = fyList();
  $('fy').innerHTML = fys.map((f) => `<option ${f === (s.fy || fys[1]) ? 'selected' : ''}>${f}</option>`).join('');
  renderLog(s.log || []);
  await refreshStatus(s.gstin || '', $('fy').value);
}

function renderLog(log) {
  $('log').innerHTML = log.length ? log.map((x) => {
    const color = x.ok ? '#059669' : '#e11d48';
    const what = x.ok
      ? `${x.label || 'Return'}${x.periods && x.periods.length ? ' · ' + x.periods.map((p) => p.slice(0, 2) + '/' + p.slice(2)).join(', ') : ''}${x.gstin ? ' · ' + x.gstin : ''}`
        + `<br><span class="muted">${x.duplicate ? 'Already received · ' : ''}${x.filed_to && x.filed_to.length ? 'Filed to ' + x.filed_to.join(', ') : 'Kept in the portal inbox'}</span>`
      : `<span class="err">${x.error || 'Not sent'}</span>`;
    return `<li><span class="dot" style="background:${color}"></span><b>${escapeHtml(x.name || '')}</b><br>${what}</li>`;
  }).join('') : '<li class="muted">Nothing yet. Download a return from the GST portal.</li>';
}

function escapeHtml(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

async function refreshStatus(gstin, fy) {
  const st = await chrome.runtime.sendMessage({ type: 'status', gstin, fy });
  $('statusErr').textContent = st && st.error ? (typeof st.error === 'string' ? st.error : JSON.stringify(st.error)) : '';
  if (!st || st.error) return;
  $('who').textContent = `Paired by ${st.paired_by || 'your team'}`;
  const latest = (st.recent || []).map((r) => r.gstin).filter(Boolean);
  const list = [...new Set([...latest, ...(st.gstins || [])])];
  const chosen = gstin || latest[0] || list[0] || '';
  $('gstin').innerHTML = list.length ? list.map((g) => `<option ${g === chosen ? 'selected' : ''}>${g}</option>`).join('')
    : '<option value="">No GSTINs yet — add clients or returns</option>';
  if (chosen && !gstin) return refreshStatus(chosen, fy);
  const cov = st.coverage;
  const cells = ['<div class="h"></div>', ...MONTHS.map((m) => `<div class="h">${m}</div>`)];
  for (const [k, label] of [['gstr1', 'GSTR-1'], ['gstr3b', 'GSTR-3B'], ['gstr2b', 'GSTR-2B']]) {
    cells.push(`<div class="h" style="text-align:left">${label}</div>`);
    for (const m of (cov ? cov.months : MONTHS.map(() => ({})))) cells.push(`<div class="${m[k] ? 'y' : 'n'}">${m[k] ? '✓' : '·'}</div>`);
  }
  $('grid').innerHTML = cells.join('');
}

$('pair').addEventListener('click', async () => {
  $('pairErr').textContent = '';
  try {
    const { server, key } = decodeCode($('code').value);
    const origin = new URL(server).origin + '/*';
    const granted = await chrome.permissions.request({ origins: [origin] });
    if (!granted) throw new Error('Allow access to your Task-O-Sphere server to continue.');
    await chrome.storage.local.set({ server, key, enabled: true });
    const st = await chrome.runtime.sendMessage({ type: 'status' });
    if (st && st.error) { await chrome.storage.local.remove(['server', 'key']); throw new Error(typeof st.error === 'string' ? st.error : 'The code was not accepted.'); }
    render();
  } catch (e) { $('pairErr').textContent = e.message; }
});

$('fill').addEventListener('click', async () => {
  const gstin = $('gstin').value;
  if (!gstin) { $('fillMsg').textContent = 'Choose a GSTIN in the year checklist first.'; return; }
  $('fillMsg').textContent = 'Filling…';
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const r = await chrome.runtime.sendMessage({ type: 'fill-login', gstin, tabId: tab && tab.id });
  $('fillMsg').textContent = r && r.ok
    ? `Filled ${r.username}${r.password_filled ? ' and the password' : ' (no password saved — type it)'}. Now type the captcha.`
    : (r && r.error) || 'Could not fill the login.';
});
$('enabled').addEventListener('change', (e) => chrome.storage.local.set({ enabled: e.target.checked }));
$('gstin').addEventListener('change', (e) => { chrome.storage.local.set({ gstin: e.target.value }); refreshStatus(e.target.value, $('fy').value); });
$('fy').addEventListener('change', (e) => { chrome.storage.local.set({ fy: e.target.value }); refreshStatus($('gstin').value, e.target.value); });
$('unpair').addEventListener('click', async () => { await chrome.storage.local.remove(['server', 'key', 'log']); chrome.action.setBadgeText({ text: '' }); render(); });
chrome.storage.onChanged.addListener((ch) => { if (ch.log) renderLog(ch.log.newValue || []); });

render();
