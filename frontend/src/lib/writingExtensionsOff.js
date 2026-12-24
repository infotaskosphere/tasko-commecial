// Grammarly and similar writing extensions attach to every field and slow OneNexa's large forms and tables.
// These attributes are how they are asked to stay off. Set as a field gets focus, before the extension hooks it.
const OFF = { 'data-gramm': 'false', 'data-gramm_editor': 'false', 'data-enable-grammarly': 'false' };
const mark = (el) => Object.entries(OFF).forEach(([k, v]) => el.setAttribute(k, v));

if (typeof document !== 'undefined') {
  if (document.body) mark(document.body);
  document.addEventListener('focusin', (e) => {
    const el = e.target;
    if (el && el.matches?.('input, textarea, [contenteditable]')) mark(el);
  }, true);
}
