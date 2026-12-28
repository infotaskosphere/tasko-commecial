// Every condition written inside `:has(...)` in the app's CSS (and in Tailwind `[&:has(...)]` classes).
//
// Why: the browser re-checks `:has` rules against the whole page on almost every change. With 129 such rules,
// each change cost over 100 ms on the Lead Management page, so pop-ups froze for seconds. At build time
// (postcss-has-marks.js) `:has(x)` becomes "the element is marked as having x", and lib/hasMarks.js keeps the
// marks up to date. The CSS is written as before; only add the new condition here when you use one.
export const HAS_CONDITIONS = [
  'h1',
  'h1, p',
  'a[href="https://myaccount.google.com/apppasswords"]',
  'a[href="https://myaccount.google.com/security"]',
  '#general-settings-tab-profile',
  '#top-module-switcher-bar #nav-tab-accounts.font-semibold',
  '#top-module-switcher-bar #nav-tab-core.font-semibold',
  '#top-module-switcher-bar #nav-tab-people-matrix.font-semibold',
  '.master-data-company-section',
  '.master-data-page-shell',
  '.roles-page-shell',
  '.login-shell',
  '[aria-selected]',
  '[aria-selected].day-outside',
  '[aria-selected].day-range-end',
  '[style*="max-width: 1400px"]',
  '[role=checkbox]',
  'input[autocomplete="email"]',
  'button',
  'table',
  'svg:only-child',
  ':disabled',
  '> button',
  '> button:nth-child(5)',
  '> button[id^="nav-tab-"]',
  '> button[aria-label="Refresh"]',
  '> button[title="Refresh"]',
  '> button.flex-1',
  '> button ~ button',
  '> button, > a, > [role="button"]',
  '> h1',
  '> p',
  '> div > div > h2',
  '> div > button',
  '> div.relative.flex-1.group[class*="min-w-[220px]"]',
  '> .day-range-end',
  '> .day-range-start',
  '> :nth-child(1):last-child',
  '> :nth-child(2):last-child',
  '> :nth-child(3):last-child',
];

/** The same condition however it is spaced or quoted. */
export const conditionKey = (text) => String(text)
  .replace(/["']/g, '')
  .replace(/\s*([>~+,=])\s*/g, '$1')
  .replace(/\s+/g, ' ')
  .trim();
