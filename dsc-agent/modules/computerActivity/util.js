'use strict';

/**
 * Small helpers shared by the computer-activity modules: ids, address clean-up, file-name rules.
 * Everything here is pure (no disk, no network), so it is tested directly.
 */

const crypto = require('crypto');

/** A short stable id, so the same event sent twice (a retry) is stored once. */
function eventId(kind, t, key) {
  return crypto.createHash('sha1').update(`${kind}|${t}|${key || ''}`).digest('hex').slice(0, 16);
}

/** The computer's own calendar day (the office's day), not the UTC day: "2026-12-25". */
function localDate(ms = Date.now()) {
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function localMidnight(ms = Date.now()) {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

// A path part that looks like a secret or an id (a reset link, a session) is not worth keeping.
const TOKENISH = /^(?:[A-Za-z0-9_-]{24,}|[0-9a-fA-F]{16,}|[0-9]{10,})$/;

/**
 * A page address made safe to keep: no query ("?q=..."), no "#fragment", no user:password@, and path parts that look
 * like tokens replaced by "…". Returns { url, domain } or null for anything that is not a web page.
 */
function cleanUrl(raw) {
  let u;
  try { u = new URL(String(raw)); } catch { return null; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  const domain = u.hostname.toLowerCase().replace(/^www\./, '');
  if (!domain) return null;
  const parts = u.pathname.split('/').filter(Boolean).slice(0, 4)
    .map((seg) => (TOKENISH.test(seg) ? '…' : seg.slice(0, 60)));
  const path = parts.length ? `/${parts.join('/')}` : '';
  return { url: `${u.protocol}//${domain}${path}`.slice(0, 200), domain };
}

/** Pages the browser keeps for itself or that are not "a website" (new tab, settings, extensions). */
function isInternalDomain(domain) {
  return !domain || /^(newtab|extensions|settings|history|downloads|flags|chrome|edge|brave|about)$/i.test(domain)
    || domain === 'localhost';
}

// ── File names ───────────────────────────────────────────────────────────────

// A name that suggests an identity or secret document. This is a hint from the NAME only; contents are never read.
const SENSITIVE_NAME = /(?:^|[^a-z])(aadhaar|aadhar|passport|password|passwd|payslip|salary|itr|form[\s_-]?16|pan[\s_-]?card|bank[\s_-]?statement|private[\s_-]?key|dsc)(?:[^a-z]|$)|\.(pfx|p12|pem|key|kdbx)$/i;

function isSensitiveName(name) {
  return SENSITIVE_NAME.test(String(name || ''));
}

/** Names the user never made by hand: editor/Office scratch files, partial downloads, thumbnails. */
const NOISE_NAME = /^(~\$.*|.*\.(tmp|temp|crdownload|part|partial|download|swp|swx|bak~|lock)|thumbs\.db|desktop\.ini|\.ds_store|\.~lock\..*#|~.*\.tmp|[0-9a-f]{8}\.tmp)$/i;

/** Folders that are the computer's own business, not the person's work. */
const NOISE_DIRS = new Set([
  'appdata', 'application data', 'local settings', 'node_modules', '.git', '.svn', '.hg', '.idea', '.vscode',
  '$recycle.bin', 'system volume information', 'windows', 'program files', 'program files (x86)', 'programdata',
  'recovery', 'perflogs', 'msocache', 'config.msi', 'intel', 'temp', 'tmp', 'cache', 'cache2', 'code cache',
  'gpucache', 'crashpad', 'onenexa whatsapp media', 'taskosphereagent', '.taskosphere-agent', '__pycache__',
]);

function isNoisePath(fullPath, sep) {
  const s = sep || (String(fullPath).includes('\\') ? '\\' : '/');
  const parts = String(fullPath).split(s).filter(Boolean);
  if (!parts.length) return true;
  const base = parts[parts.length - 1];
  if (NOISE_NAME.test(base)) return true;
  for (let i = 0; i < parts.length; i++) {
    const seg = parts[i].toLowerCase();
    if (i === 0 && /^[a-z]:$/.test(seg)) continue;          // the drive letter
    if (NOISE_DIRS.has(seg)) return true;
  }
  return false;
}

function extOf(name) {
  const m = /\.([A-Za-z0-9]{1,8})$/.exec(String(name || ''));
  return m ? m[1].toLowerCase() : '';
}

module.exports = {
  eventId, localDate, localMidnight, cleanUrl, isInternalDomain, isSensitiveName, isNoisePath, extOf,
};
