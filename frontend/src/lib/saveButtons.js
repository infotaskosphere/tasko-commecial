// Marks every "Save", "Create", "Update" and "Submit" button in the app so one stylesheet (save-buttons.css) can paint it green.
// Buttons are matched by their visible text (or aria-label for icon-only ones), so pages, popups
// and drawers are all covered without touching each component. "Saved" or "Save as draft"-style
// labels that do not start with the word Save are left alone on purpose.
const SAVE_RE = /^\s*(save|saving|create|creating|update|updating|submit|submitting)\b/i;
const SKIP_ROLES = new Set(['switch', 'tab', 'checkbox', 'radio', 'menuitem', 'option']);

function isSaveButton(el) {
  const role = el.getAttribute('role');
  if (role && SKIP_ROLES.has(role)) return false;
  // Column headings and table-cell controls (e.g. a "Create" column in a permission table) are not action buttons.
  if (el.closest('th, [role="columnheader"], [data-no-save]')) return false;
  const text = (el.textContent || '').trim();
  if (text) return text.length <= 40 && SAVE_RE.test(text);
  // Icon-only buttons: only an explicit "Save" label counts.
  return /^\s*save\b/i.test(el.getAttribute('aria-label') || el.getAttribute('title') || '');
}

function mark(root) {
  root.querySelectorAll('button, input[type="submit"]').forEach((el) => {
    const on = el.tagName === 'INPUT' ? SAVE_RE.test(el.value || '') : isSaveButton(el);
    if (on) { if (el.getAttribute('data-save-btn') !== '1') el.setAttribute('data-save-btn', '1'); }
    else if (el.hasAttribute('data-save-btn')) el.removeAttribute('data-save-btn');
  });
}

export function watchSaveButtons() {
  if (typeof document === 'undefined' || !document.body) return () => {};
  let frame = 0;
  const run = () => { frame = 0; try { mark(document.body); } catch { /* never break the page */ } };
  const schedule = () => { if (!frame) frame = requestAnimationFrame(run); };
  const obs = new MutationObserver(schedule);
  obs.observe(document.body, { childList: true, subtree: true, characterData: true });
  schedule();
  return () => { obs.disconnect(); if (frame) cancelAnimationFrame(frame); };
}
