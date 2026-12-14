'use strict';

/**
 * offlineQueue.js
 * ─────────────────────────────────────────────────────────────────────────────
 * SQLite-based offline queue for the Taskosphere Agent.
 *
 * When the backend is unreachable, data is stored in an encrypted file
 * (AES-256-GCM, see secureStore.js). Files from older versions are read and
 * re-saved encrypted. When connectivity returns, pending items are synced.
 *
 * Features:
 *   - AES-256-GCM encrypted queue, settings and logs
 *   - Queue with priority
 *   - Duplicate prevention (dedup key based on payload hash)
 *   - Automatic retry with exponential backoff
 *   - Max retry limit
 *   - Automatic sync on reconnect
 */

const fs     = require('fs');
const path   = require('path');
const os     = require('os');
const crypto = require('crypto');
const secureStore = require('./secureStore');

// ── Storage ──────────────────────────────────────────────────────────────────
// A JSON file, encrypted by secureStore (no native dependencies needed).

const DATA_DIR  = process.env.TASKOSPHERE_AGENT_DATA_DIR || path.join(os.homedir(), '.taskosphere-agent');
const QUEUE_FILE = path.join(DATA_DIR, 'offline_queue.json');
const SETTINGS_FILE = path.join(DATA_DIR, 'cached_settings.json');
const LOCAL_LOG_FILE = path.join(DATA_DIR, 'local_logs.json');

// Ensure data dir exists
if (!fs.existsSync(DATA_DIR)) {
  try { fs.mkdirSync(DATA_DIR, { recursive: true }); } catch {}
}

// ── Queue ────────────────────────────────────────────────────────────────────

let queue = [];

function loadQueue() {
  const data = secureStore.readJson(QUEUE_FILE, []);
  queue = Array.isArray(data) ? data : [];
}

function saveQueue() {
  try {
    secureStore.writeJson(QUEUE_FILE, queue);
  } catch (e) {
    console.error('[offline] Failed to save queue:', e.message);
  }
}

/**
 * Generate a dedup key for a payload.
 */
function dedupKey(endpoint, payload) {
  const str = JSON.stringify({ endpoint, user_id: payload.user_id || '', agent_id: payload.agent_id || '', date: payload.date || '' });
  return crypto.createHash('sha256').update(str).digest('hex').slice(0, 16);
}

/**
 * Enqueue a payload for later sync.
 * @param {string} endpoint - API path (e.g. '/api/desktop/activity')
 * @param {Object} payload  - request body
 * @param {string} token    - JWT token
 * @param {number} priority - higher = sent first (default: 1)
 */
function enqueue(endpoint, payload, token, priority = 1) {
  const key = dedupKey(endpoint, payload);

  // Duplicate check
  if (queue.some(item => item.dedup_key === key)) {
    return; // already queued
  }

  queue.push({
    dedup_key:  key,
    endpoint,
    payload,
    token,
    priority,
    retries:    0,
    maxRetries: 10,
    created_at: new Date().toISOString(),
    next_retry: new Date().toISOString(),
  });

  // Sort by priority (descending)
  queue.sort((a, b) => b.priority - a.priority);
  saveQueue();
}

/**
 * Get items ready for retry (past their next_retry time).
 */
function getReadyItems(limit = 20) {
  const now = new Date().toISOString();
  return queue
    .filter(item => item.next_retry <= now && item.retries < item.maxRetries)
    .slice(0, limit);
}

/**
 * Mark an item as successfully sent (remove from queue).
 */
function markSent(dedupKey) {
  queue = queue.filter(item => item.dedup_key !== dedupKey);
  saveQueue();
}

/**
 * Mark an item as failed (increment retries, set exponential backoff).
 */
function markFailed(dedupKey) {
  const item = queue.find(i => i.dedup_key === dedupKey);
  if (!item) return;

  item.retries += 1;
  // Exponential backoff: 30s, 1m, 2m, 4m, 8m, 16m, 32m, 1h, 2h, 4h
  const delays = [30, 60, 120, 240, 480, 960, 1920, 3600, 7200, 14400];
  const delaySec = delays[Math.min(item.retries - 1, delays.length - 1)];
  item.next_retry = new Date(Date.now() + delaySec * 1000).toISOString();
  saveQueue();
}

/**
 * Remove items that have exceeded max retries.
 */
function pruneExpired() {
  const before = queue.length;
  queue = queue.filter(item => item.retries < item.maxRetries);
  if (queue.length !== before) saveQueue();
}

function getQueueLength() {
  return queue.length;
}

// ── Cached Settings ──────────────────────────────────────────────────────────

function saveCachedSettings(settings) {
  try { secureStore.writeJson(SETTINGS_FILE, settings); } catch {}
}

function loadCachedSettings() {
  return secureStore.readJson(SETTINGS_FILE, null);
}

// ── Local Logs ───────────────────────────────────────────────────────────────

function addLocalLog(level, message, meta = {}) {
  let logs = secureStore.readJson(LOCAL_LOG_FILE, []);
  if (!Array.isArray(logs)) logs = [];

  logs.push({
    level,
    message,
    ...meta,
    timestamp: new Date().toISOString(),
  });

  // Keep last 1000 logs
  if (logs.length > 1000) logs = logs.slice(-1000);

  try { secureStore.writeJson(LOCAL_LOG_FILE, logs); } catch {}
}

// ── Public API ───────────────────────────────────────────────────────────────

function init() {
  loadQueue();
  saveQueue(); // migrates a plain file from an older version to the encrypted format
  pruneExpired();
  console.log(`[offline] Queue initialized (${queue.length} pending items)`);
}

module.exports = {
  init,
  enqueue,
  getReadyItems,
  markSent,
  markFailed,
  pruneExpired,
  getQueueLength,
  saveCachedSettings,
  loadCachedSettings,
  addLocalLog,
};
