'use strict';

/**
 * secureStore.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Encrypts what the agent keeps on disk (device credential, offline queue,
 * cached settings, local logs) with AES-256-GCM.
 *
 *   - A random 256-bit key is created on first use and stored next to the data.
 *   - Windows: the key is wrapped with DPAPI for the signed-in user, so a copy
 *     of the folder is useless on another account or computer.
 *   - Elsewhere: the key file is readable only by the user (mode 0600).
 *   - Files written by older versions (plain JSON) are read as before and
 *     re-written encrypted on the next save.
 *
 * File format:  "TSAENC1:" + base64( iv[12] | authTag[16] | ciphertext )
 */

const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');

const MAGIC = 'TSAENC1:';
let keyCache = null;
let keyCacheDir = null;

function dataDir() {
  const dir = process.env.TASKOSPHERE_AGENT_DATA_DIR || (process.platform === 'win32'
    ? path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'TaskosphereAgent')
    : path.join(os.homedir(), '.taskosphere-agent'));
  try { fs.mkdirSync(dir, { recursive: true }); } catch { /* exists */ }
  return dir;
}

// ── DPAPI (Windows) ──────────────────────────────────────────────────────────
function ps(script) {
  const enc = Buffer.from(script, 'utf16le').toString('base64');
  return execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc],
    { timeout: 15000, windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
}
function dpapi(op, b64) {
  const fn = op === 'wrap' ? 'Protect' : 'Unprotect';
  return ps(`Add-Type -AssemblyName System.Security; ` +
    `$b=[Convert]::FromBase64String('${b64}'); ` +
    `[Convert]::ToBase64String([System.Security.Cryptography.ProtectedData]::${fn}($b,$null,'CurrentUser'))`);
}

function loadKey() {
  const dir = dataDir();
  if (keyCache && keyCacheDir === dir) return keyCache;
  const file = path.join(dir, 'store.key');
  try {
    const meta = JSON.parse(fs.readFileSync(file, 'utf8'));
    const raw = meta.wrapped === 'dpapi' ? dpapi('unwrap', meta.key) : meta.key;
    const key = Buffer.from(raw, 'base64');
    if (key.length === 32) { keyCache = key; keyCacheDir = dir; return key; }
  } catch { /* create below */ }
  const key = crypto.randomBytes(32);
  let meta = { v: 1, wrapped: 'none', key: key.toString('base64') };
  if (process.platform === 'win32') {
    try { meta = { v: 1, wrapped: 'dpapi', key: dpapi('wrap', key.toString('base64')) }; } catch { /* keep plain, file is in the user's profile */ }
  }
  fs.writeFileSync(file, JSON.stringify(meta), { mode: 0o600 });
  keyCache = key; keyCacheDir = dir;
  return key;
}

function encrypt(text) {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', loadKey(), iv);
  const enc = Buffer.concat([cipher.update(String(text), 'utf8'), cipher.final()]);
  return MAGIC + Buffer.concat([iv, cipher.getAuthTag(), enc]).toString('base64');
}

function decrypt(blob) {
  const raw = Buffer.from(String(blob).slice(MAGIC.length), 'base64');
  const decipher = crypto.createDecipheriv('aes-256-gcm', loadKey(), raw.subarray(0, 12));
  decipher.setAuthTag(raw.subarray(12, 28));
  return Buffer.concat([decipher.update(raw.subarray(28)), decipher.final()]).toString('utf8');
}

function isEncrypted(text) { return String(text).startsWith(MAGIC); }

/** Read a JSON file written by this store (or an older plain one). Returns fallback if missing or unreadable. */
function readJson(file, fallback = null) {
  try {
    const text = fs.readFileSync(file, 'utf8');
    return JSON.parse(isEncrypted(text) ? decrypt(text) : text);
  } catch { return fallback; }
}

/** Write JSON encrypted, atomically, owner-only. */
function writeJson(file, value) {
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, encrypt(JSON.stringify(value)), { mode: 0o600 });
  fs.renameSync(tmp, file);
}

function _resetForTests() { keyCache = null; keyCacheDir = null; }

module.exports = { dataDir, encrypt, decrypt, isEncrypted, readJson, writeJson, _resetForTests };
