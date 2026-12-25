'use strict';

/**
 * apps.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Turns what Windows calls a program ("WINWORD", "EXCEL", "Tally", "javaw") into the name a person knows
 * ("Microsoft Word", "Microsoft Excel", "Tally Prime"), with a group (Microsoft Office, Adobe, Accounting & Tax, ...).
 * Some programs can only be told apart by their window title (Genius, Company Law Genius, Java based tax tools), so
 * the title is also checked. Programs not in the list keep a tidy version of their own name.
 *
 * Pure functions; the same table can be reused by the server.
 */

// [regex on the program name (lower case, no .exe, letters and digits only), friendly name, group]
const BY_PROCESS = [
  [/^winword$/, 'Microsoft Word', 'Microsoft Office'],
  [/^excel$/, 'Microsoft Excel', 'Microsoft Office'],
  [/^powerpnt$/, 'Microsoft PowerPoint', 'Microsoft Office'],
  [/^outlook$|^olk$/, 'Microsoft Outlook', 'Microsoft Office'],
  [/^onenote/, 'Microsoft OneNote', 'Microsoft Office'],
  [/^msaccess$/, 'Microsoft Access', 'Microsoft Office'],
  [/^mspub$/, 'Microsoft Publisher', 'Microsoft Office'],
  [/^visio$/, 'Microsoft Visio', 'Microsoft Office'],
  [/^wps$|^et$|^wpp$/, 'WPS Office', 'Microsoft Office'],
  [/^soffice|^libreoffice|^swriter|^scalc/, 'LibreOffice', 'Microsoft Office'],
  [/^teams$|^mssteams$|^msteams$/, 'Microsoft Teams', 'Communication'],
  [/^acrord32$|^acrobat$|^acrobatreader|^adobeacrobat|^acrocef$/, 'Adobe Acrobat', 'Adobe'],
  [/^photoshop$/, 'Adobe Photoshop', 'Adobe'],
  [/^illustrator$/, 'Adobe Illustrator', 'Adobe'],
  [/^indesign$/, 'Adobe InDesign', 'Adobe'],
  [/^adobepremiere|^premiere/, 'Adobe Premiere Pro', 'Adobe'],
  [/^afterfx$/, 'Adobe After Effects', 'Adobe'],
  [/^lightroom|^lrcc$/, 'Adobe Lightroom', 'Adobe'],
  [/^tally$|^tallyprime$|^tallyerp9$|^tallyerp$|^tallyprimeserver$|^tallyprimeedit/, 'Tally Prime', 'Accounting & Tax'],
  [/^busy$|^busywin$/, 'Busy Accounting', 'Accounting & Tax'],
  [/^marg$|^margerp/, 'Marg ERP', 'Accounting & Tax'],
  [/^quickbooks|^qbw32$/, 'QuickBooks', 'Accounting & Tax'],
  [/^zohobooks|^zoho/, 'Zoho', 'Accounting & Tax'],
  [/^chrome$|^googlechrome$/, 'Google Chrome', 'Browser'],
  [/^msedge$|^microsoftedge$/, 'Microsoft Edge', 'Browser'],
  [/^firefox$/, 'Mozilla Firefox', 'Browser'],
  [/^brave$/, 'Brave', 'Browser'],
  [/^opera/, 'Opera', 'Browser'],
  [/^vivaldi$/, 'Vivaldi', 'Browser'],
  [/^safari$/, 'Safari', 'Browser'],
  [/^whatsapp/, 'WhatsApp', 'Communication'],
  [/^telegram/, 'Telegram', 'Communication'],
  [/^zoom$|^zoomit$/, 'Zoom', 'Communication'],
  [/^skype/, 'Skype', 'Communication'],
  [/^slack$/, 'Slack', 'Communication'],
  [/^explorer$/, 'File Explorer', 'Windows'],
  [/^notepad$/, 'Notepad', 'Utilities'],
  [/^notepadplusplus$|^notepad\+\+$/, 'Notepad++', 'Utilities'],
  [/^calculator|^calculatorapp$|^calc$/, 'Calculator', 'Utilities'],
  [/^mspaint$|^paintdotnet$/, 'Paint', 'Utilities'],
  [/^snippingtool$|^screenclippinghost$/, 'Snipping Tool', 'Utilities'],
  [/^cmd$|^powershell$|^windowsterminal$|^conhost$/, 'Command Prompt / PowerShell', 'Utilities'],
  [/^code$/, 'Visual Studio Code', 'Utilities'],
  [/^anydesk$/, 'AnyDesk', 'Remote access'],
  [/^teamviewer/, 'TeamViewer', 'Remote access'],
  [/^ultraviewer/, 'UltraViewer', 'Remote access'],
  [/^rustdesk$/, 'RustDesk', 'Remote access'],
  [/^mstsc$/, 'Remote Desktop', 'Remote access'],
  [/^vlc$/, 'VLC media player', 'Entertainment'],
  [/^spotify$/, 'Spotify', 'Entertainment'],
  [/^steam$/, 'Steam', 'Entertainment'],
  [/^lockapp$|^logonui$|^searchhost$|^searchapp$|^shellexperiencehost$|^startmenuexperiencehost$|^applicationframehost$|^textinputhost$|^systemsettings$|^taskmgr$|^dwm$|^idle$/, 'Windows system', 'Windows'],
];

// Programs that can only be told apart by the window title (the program name is shared or generic).
const BY_TITLE = [
  [/company\s*law\s*genius/i, 'Company Law Genius', 'Accounting & Tax'],
  [/\b(tax|gst|audit|roc|mca|income\s*tax|tds|payroll|ledger)\s*genius\b/i, null, 'Accounting & Tax'],   // "<X> Genius"
  [/\bgenius\b/i, 'Genius', 'Accounting & Tax'],
  [/tally\s*prime|tally\.?erp/i, 'Tally Prime', 'Accounting & Tax'],
  [/\bmca\b.*(e-?form|v3)|\bspice\+?\b|\bincome\s*tax\s*(utility|return)\b|\bgst\s*offline\b/i, 'MCA / Tax utility', 'Accounting & Tax'],
];

const GROUP_OF_NAME = new Map();
BY_PROCESS.forEach(([, name, group]) => GROUP_OF_NAME.set(name, group));

function squash(name) {
  return String(name || '').toLowerCase().replace(/\.exe$/, '').replace(/[^a-z0-9+]/g, '');
}

function prettify(name) {
  const base = String(name || '').replace(/\.exe$/i, '').replace(/[_\-.]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim();
  if (!base) return 'Unknown';
  return base.replace(/\b([a-z])/g, (m) => m.toUpperCase());
}

/**
 * @param {string} app    program name as the system gives it ("WINWORD", "chrome.exe")
 * @param {string} title  window title (may be empty)
 * @returns {{name:string, group:string}}
 */
function resolveApp(app, title) {
  const key = squash(app);
  for (const [re, name, group] of BY_PROCESS) if (re.test(key)) return { name, group };
  const t = String(title || '');
  for (const [re, name, group] of BY_TITLE) {
    if (!re.test(t)) continue;
    if (name) return { name, group };
    const m = re.exec(t);                                   // "GST Genius" -> keep what the window calls itself
    return { name: m[0].replace(/\s+/g, ' ').replace(/\b([a-z])/g, (c) => c.toUpperCase()), group };
  }
  if (/genius/.test(key)) return { name: 'Genius', group: 'Accounting & Tax' };
  return { name: prettify(app), group: 'Other' };
}

/** Browser windows end in "- Google Chrome" etc.; the page title is what comes before. */
function pageTitleOf(windowTitle) {
  return String(windowTitle || '')
    // Edge puts the profile name before its own name: "Page - Personal - Microsoft Edge"
    .replace(/\s+[-–—]\s+(?:and\s+\d+\s+more\s+pages?\s+[-–—]\s+)?(?:[^-–—]+\s+[-–—]\s+)?Microsoft.{0,2}\s*Edge\s*$/i, '')
    .replace(/\s+[-–—]\s+(?:and\s+\d+\s+more\s+pages?\s+[-–—]\s+)?(?:Google Chrome|Mozilla Firefox|Brave|Opera|Vivaldi|Chromium)\s*$/i, '')
    .trim();
}

/** A browser window in private mode says so in its title. */
function isPrivateWindow(title) {
  return /\b(InPrivate|Incognito|Private Browsing|Private Window)\b/i.test(String(title || ''));
}

/** A title worth keeping alongside the app (document or Tally company), cut to a safe length. */
function keepTitle(title) {
  const t = String(title || '').replace(/\s+/g, ' ').trim();
  return t.length > 120 ? `${t.slice(0, 117)}...` : t;
}

module.exports = { resolveApp, prettify, pageTitleOf, isPrivateWindow, keepTitle, squash, GROUP_OF_NAME };
