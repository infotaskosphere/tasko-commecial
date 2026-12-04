/* Isolated world: passes files saved by gst.gov.in pages to the background worker. */
window.addEventListener('message', (event) => {
  if (event.source !== window || !event.data || event.data.__gstSphere !== 'file') return;
  const { name, type, bytes } = event.data;
  // the buffer comes from the page's JavaScript world: instanceof would be false here
  if (Object.prototype.toString.call(bytes) !== '[object ArrayBuffer]') return;
  // chrome.runtime messages are JSON: send the bytes as base64
  const u8 = new Uint8Array(bytes);
  let bin = '';
  for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  try {
    chrome.runtime.sendMessage({ type: 'captured', name, mime: type, b64: btoa(bin), page: location.href });
  } catch (e) { /* extension reloaded: the page needs a refresh */ }
});

/* Fill the gst.gov.in login form from the Password Vault (asked for from the popup). The captcha is left to the user. */
function setValue(el, value) {
  const proto = Object.getPrototypeOf(el);
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  if (setter) setter.call(el, value); else el.value = value;
  for (const t of ['input', 'change', 'blur']) el.dispatchEvent(new Event(t, { bubbles: true }));
}
function visible(el) { return el && el.offsetParent !== null && !el.disabled && el.type !== 'hidden'; }
function findLogin() {
  const pw = [...document.querySelectorAll('#user_pass, input[type=password]')].find(visible);
  if (!pw) return null;
  const scope = pw.form || document;
  const user = ['#username', 'input[name=user_name]', 'input[name=username]', 'input[autocomplete=username]']
    .map((q) => scope.querySelector(q)).find(visible)
    || [...scope.querySelectorAll('input[type=text], input:not([type])')].find((i) => visible(i) && !/captcha/i.test(`${i.id} ${i.name}`));
  const captcha = [...scope.querySelectorAll('input')].find((i) => visible(i) && /captcha/i.test(`${i.id} ${i.name} ${i.placeholder}`));
  return user ? { user, pw, captcha } : null;
}
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (!msg || msg.type !== 'gsc-fill') return false;
  const f = findLogin();
  if (!f) { reply({ filled: false }); return false; }
  setValue(f.user, msg.username || '');
  if (msg.password) setValue(f.pw, msg.password);
  (f.captcha || f.pw).focus();
  reply({ filled: true, captcha: !!f.captcha });
  return false;
});
