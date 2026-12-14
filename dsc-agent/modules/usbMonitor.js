'use strict';

/**
 * usbMonitor.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Detects USB device connect/disconnect events on Windows.
 *
 * Tracked device types:
 *   - DSC tokens (smart card readers)
 *   - USB drives / flash drives
 *   - External HDDs
 *   - Phones (MTP/PTP)
 *   - Printers
 *
 * Stores:
 *   - Device type
 *   - Device name
 *   - Vendor ID
 *   - Product ID
 *   - Connection time
 *   - Removal time
 *
 * Uses PowerShell WMI event polling (no native modules required).
 */

const platform = require('./platform');
const policy   = require('./policy');

// ── State ────────────────────────────────────────────────────────────────────
const knownDevices = new Map();  // deviceId → { type, name, vid, pid, connectedAt }
const events       = [];         // { device_type, device_name, vendor_id, product_id, event, timestamp }
let   isRunning    = false;
let   pollTimer    = null;

// ── Known USB device type signatures ─────────────────────────────────────────
const DEVICE_SIGNATURES = [
  // Smart card readers (DSC tokens)
  { match: /smart\s*card|pcsc|ccid|etr|etoken|epass|dsc|token|feitian|watchdata|safenet|proxkey|scm|acs|hid\s*crescendo/i, type: 'dsc_token' },
  // Printers
  { match: /print|HP\s*DeskJet|HP\s*LaserJet|Canon|Epson|Brother/i, type: 'printer' },
  // Phones
  { match: /mtp|ptp|android|iphone|ipad|samsung|pixel|oneplus|redmi|mi\s*\d/i, type: 'phone' },
  // USB drives / external HDDs
  { match: /usb\s*(mass|storage|drive)|external|wd\s*my|seagate|toshiba|sandisk|kingston|transcend/i, type: 'usb_drive' },
];

function classifyDevice(name) {
  if (!name) return 'unknown';
  for (const sig of DEVICE_SIGNATURES) {
    if (sig.match.test(name)) return sig.type;
  }
  return 'usb_device';
}

// ── Enumerate connected USB devices (Windows, macOS, Linux: platform.js) ────
function enumerateUsbDevices() {
  return platform.listUsbDevices();
}

// ── Poll and detect changes ──────────────────────────────────────────────────

function pollDevices() {
  if (!policy.get().track_usb) return; // firm's rule for this employee
  const currentDevices = enumerateUsbDevices();
  const currentIds     = new Set(currentDevices.map(d => d.DeviceId));
  const now            = new Date().toISOString();

  // Detect new devices
  for (const dev of currentDevices) {
    if (!knownDevices.has(dev.DeviceId)) {
      const deviceType = classifyDevice(dev.Name);
      const evt = {
        device_type: deviceType,
        device_name: dev.Name || 'Unknown USB Device',
        vendor_id:   dev.VendorId || null,
        product_id:  dev.ProductId || null,
        serial:      dev.Serial || null,
        event:       'connected',
        timestamp:   now,
      };
      events.push(evt);
      knownDevices.set(dev.DeviceId, {
        ...evt,
        connectedAt: now,
      });
      console.log(`[usb] Device connected: ${dev.Name} (${deviceType})`);
    }
  }

  // Detect removed devices
  for (const [id, info] of knownDevices) {
    if (!currentIds.has(id)) {
      const evt = {
        device_type: info.device_type,
        device_name: info.device_name,
        vendor_id:   info.vendor_id,
        product_id:  info.product_id,
        serial:      info.serial,
        event:       'disconnected',
        timestamp:   now,
      };
      events.push(evt);
      knownDevices.delete(id);
      console.log(`[usb] Device disconnected: ${info.device_name}`);
    }
  }
}

// ── Get pending events (to be sent to backend) ───────────────────────────────

function getPendingEvents() {
  const pending = [...events];
  events.length = 0;  // clear after reading
  return pending;
}

function getAllEvents() {
  return [...events];
}

// ── Public API ───────────────────────────────────────────────────────────────

function start(intervalMs = 10000) {
  if (isRunning) return;
  isRunning = true;
  pollDevices();  // immediate scan
  pollTimer = setInterval(pollDevices, intervalMs);
  console.log('[usb] Monitor started (poll every', intervalMs / 1000, 's)');
}

function stop() {
  if (pollTimer) clearInterval(pollTimer);
  isRunning = false;
  console.log('[usb] Monitor stopped');
}

module.exports = { start, stop, getPendingEvents, getAllEvents };
