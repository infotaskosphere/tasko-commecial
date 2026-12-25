'use strict';

/**
 * platform.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Everything that differs between Windows, macOS and Linux lives here:
 *   - the foreground application and window title
 *   - seconds since the last keyboard / mouse input
 *   - the USB devices that are plugged in
 *   - locking the screen and taking a screenshot
 *
 * Each function returns a safe "nothing known" value when the computer cannot
 * answer (for example Linux on Wayland has no portable "active window"); the
 * agent then simply records less, it never fails.
 *
 * Parsers are pure functions (exported for tests); `run` is injectable.
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const PLATFORM = () => process.platform;

function defaultRun(file, args, opts = {}) {
  return execFileSync(file, args, {
    timeout: opts.timeout || 3000,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'ignore'],
    maxBuffer: opts.maxBuffer || 8 * 1024 * 1024,
    encoding: opts.encoding === undefined ? 'utf8' : opts.encoding,
  });
}
let run = defaultRun;
function setRunner(fn) { run = fn || defaultRun; }

function tryRun(file, args, opts) {
  try { return run(file, args, opts); } catch { return null; }
}

// ── Parsers (pure) ───────────────────────────────────────────────────────────

/** `ioreg -c IOHIDSystem` → idle seconds (HIDIdleTime is in nanoseconds). */
function parseMacIdle(text) {
  const m = /"HIDIdleTime"\s*=\s*(\d+)/.exec(String(text || ''));
  return m ? Number(m[1]) / 1e9 : 0;
}

/** gdbus Mutter IdleMonitor reply "(uint64 1234,)" (milliseconds) → seconds. */
function parseMutterIdle(text) {
  const m = /uint64\s+(\d+)/.exec(String(text || ''));
  return m ? Number(m[1]) / 1000 : null;
}

/** "name|title" printed by the macOS script. */
function parsePipePair(text) {
  const out = String(text || '').trim();
  const i = out.indexOf('|');
  if (i === -1) return { app: out || 'Unknown', title: '' };
  return { app: out.slice(0, i).trim() || 'Unknown', title: out.slice(i + 1).trim() };
}

/** `xprop -root _NET_ACTIVE_WINDOW` → window id or null. */
function parseXActiveWindow(text) {
  const m = /#\s*(0x[0-9a-fA-F]+)/.exec(String(text || ''));
  return m && Number(m[1]) !== 0 ? m[1] : null;
}

/** `xprop -id ID _NET_WM_NAME WM_CLASS _NET_WM_PID` → { title, cls, pid } */
function parseXProps(text) {
  const t = String(text || '');
  const title = (/_NET_WM_NAME\(\w+\)\s*=\s*"((?:[^"\\]|\\.)*)"/.exec(t) || [])[1] || '';
  const clsMatch = /WM_CLASS\(\w+\)\s*=\s*"([^"]*)"(?:,\s*"([^"]*)")?/.exec(t);
  const cls = clsMatch ? (clsMatch[2] || clsMatch[1]) : '';
  const pid = Number((/_NET_WM_PID\(\w+\)\s*=\s*(\d+)/.exec(t) || [])[1]) || null;
  return { title: title.replace(/\\"/g, '"'), cls, pid };
}

/** `lsusb` → devices. Root hubs (Linux Foundation, 1d6b) are skipped. */
function parseLsusb(text) {
  const out = [];
  for (const line of String(text || '').split('\n')) {
    const m = /^Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)$/.exec(line.trim());
    if (!m) continue;
    const [, bus, dev, vid, pid, name] = m;
    if (vid.toLowerCase() === '1d6b') continue;
    out.push({
      DeviceId: `usb-${bus}-${dev}-${vid}:${pid}`.toLowerCase(),
      Name: name.trim() || `USB device ${vid}:${pid}`,
      VendorId: vid.toUpperCase(),
      ProductId: pid.toUpperCase(),
      Serial: null,
      Class: 'USB',
    });
  }
  return out;
}

/** `system_profiler SPUSBDataType -json` → devices (walks the nested hub tree). */
function parseMacUsb(jsonText) {
  let data;
  try { data = JSON.parse(jsonText); } catch { return []; }
  const out = [];
  const hex = (v) => (String(v || '').match(/0x([0-9a-fA-F]{1,4})/) || [])[1];
  const walk = (items) => {
    for (const it of items || []) {
      if (it.vendor_id || it.product_id) {
        const vid = (hex(it.vendor_id) || '').toUpperCase().padStart(4, '0') || null;
        const pid = (hex(it.product_id) || '').toUpperCase().padStart(4, '0') || null;
        out.push({
          DeviceId: `usb-${it.location_id || it._name}-${vid}:${pid}-${it.serial_num || ''}`.toLowerCase(),
          Name: it._name || 'USB device',
          VendorId: vid,
          ProductId: pid,
          Serial: it.serial_num || null,
          Class: 'USB',
        });
      }
      walk(it._items);
    }
  };
  walk((data.SPUSBDataType || []).flatMap((c) => c._items || []));
  return out;
}

// ── Windows (PowerShell) ─────────────────────────────────────────────────────

function psRun(script, timeout) {
  // -EncodedCommand (base64 UTF-16LE) avoids every quoting / newline / comment problem.
  const encoded = Buffer.from(script, 'utf16le').toString('base64');
  return execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded], {
    timeout: timeout || 3000, windowsHide: true, maxBuffer: 8 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'],
  }).toString().trim();
}

const WIN_ACTIVE = [
  "Add-Type -TypeDefinition '",
  'using System; using System.Runtime.InteropServices;',
  'public class Win32 {',
  '  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();',
  '  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder sb, int n);',
  '  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);',
  "}';",
  '$h = [Win32]::GetForegroundWindow();',
  '$sb = New-Object System.Text.StringBuilder(512);',
  '[Win32]::GetWindowText($h, $sb, 512) | Out-Null;',
  '$pid2 = [uint32]0;',
  '[Win32]::GetWindowThreadProcessId($h, [ref]$pid2) | Out-Null;',
  '$p = Get-Process -Id $pid2 -ErrorAction SilentlyContinue;',
  'Write-Output "$($p.Name)|$($sb.ToString())"',
].join(' ');

const WIN_IDLE = String.raw`
Add-Type -TypeDefinition '
using System;
using System.Runtime.InteropServices;
public class IdleTime {
    [DllImport("user32.dll")]
    public static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);
    [StructLayout(LayoutKind.Sequential)]
    public struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
    public static uint GetIdle() {
        LASTINPUTINFO lii = new LASTINPUTINFO();
        lii.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
        GetLastInputInfo(ref lii);
        return (uint)Environment.TickCount - lii.dwTime;
    }
}';
Write-Output ([IdleTime]::GetIdle() / 1000)
`;

const WIN_USB = String.raw`
$devices = @()
Get-CimInstance Win32_USBHub -ErrorAction SilentlyContinue | ForEach-Object {
    $devices += [PSCustomObject]@{ DeviceId = $_.DeviceId; Name = $_.Name; Status = $_.Status
        VendorId = if ($_.DeviceId -match 'VID_([0-9A-F]{4})') { $Matches[1] } else { $null }
        ProductId = if ($_.DeviceId -match 'PID_([0-9A-F]{4})') { $Matches[1] } else { $null }
        Serial = if ($_.DeviceId -match '(\w{8,})$') { $Matches[1] } else { $null }; Class = 'USB' }
}
Get-CimInstance Win32_DiskDrive | Where-Object { $_.InterfaceType -eq 'USB' } | ForEach-Object {
    $devices += [PSCustomObject]@{ DeviceId = $_.DeviceId; Name = $_.Model; Status = $_.Status
        VendorId = $null; ProductId = $null; Serial = $_.SerialNumber; Class = 'DiskDrive' }
}
Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match 'Smart Card|PCSC|CCID|eToken|ePass|DSC' } | ForEach-Object {
    $devices += [PSCustomObject]@{ DeviceId = $_.DeviceId; Name = $_.Name
        Status = if ($_.Status -eq 0) { 'OK' } else { $_.Status }
        VendorId = if ($_.DeviceId -match 'VID_([0-9A-F]{4})') { $Matches[1] } else { $null }
        ProductId = if ($_.DeviceId -match 'PID_([0-9A-F]{4})') { $Matches[1] } else { $null }
        Serial = $null; Class = 'SmartCard' }
}
if ($devices.Count -gt 0) { $devices | ConvertTo-Json -Compress -Depth 3 } else { Write-Output "[]" }
`;

// ── Public: active window ────────────────────────────────────────────────────

/** @returns {{app:string,title:string}} app = process / application name */
function getActiveWindow() {
  const p = PLATFORM();
  try {
    if (p === 'win32') return parsePipePair(psRun(WIN_ACTIVE, 2500));

    if (p === 'darwin') {
      const script = [
        'tell application "System Events"',
        'set p to first application process whose frontmost is true',
        'set n to name of p',
        'set t to ""',
        'try',
        'set t to name of front window of p',
        'end try',
        'end tell',
        'return n & "|" & t',
      ];
      const out = tryRun('osascript', script.flatMap((l) => ['-e', l]));
      return out ? parsePipePair(out) : { app: 'Unknown', title: '' };
    }

    // Linux (X11): xprop; fallback xdotool. Wayland has no portable equivalent.
    const root = tryRun('xprop', ['-root', '_NET_ACTIVE_WINDOW']);
    const id = parseXActiveWindow(root);
    if (id) {
      const props = parseXProps(tryRun('xprop', ['-id', id, '_NET_WM_NAME', 'WM_NAME', 'WM_CLASS', '_NET_WM_PID']));
      let app = '';
      if (props.pid) app = String(tryRun('ps', ['-p', String(props.pid), '-o', 'comm=']) || '').trim();
      return { app: app || props.cls || 'Unknown', title: props.title };
    }
    const title = String(tryRun('xdotool', ['getactivewindow', 'getwindowname']) || '').trim();
    if (title) {
      const pid = String(tryRun('xdotool', ['getactivewindow', 'getwindowpid']) || '').trim();
      const app = pid ? String(tryRun('ps', ['-p', pid, '-o', 'comm=']) || '').trim() : '';
      return { app: app || 'Unknown', title };
    }
  } catch { /* fall through */ }
  return { app: 'Unknown', title: '' };
}

// ── Public: idle seconds ─────────────────────────────────────────────────────

function getIdleSeconds() {
  const p = PLATFORM();
  try {
    if (p === 'win32') return parseFloat(psRun(WIN_IDLE, 2500)) || 0;
    if (p === 'darwin') return parseMacIdle(tryRun('ioreg', ['-c', 'IOHIDSystem', '-d', '4'], { maxBuffer: 16 * 1024 * 1024 }));
    const xp = tryRun('xprintidle', []);
    if (xp && /^\d+/.test(String(xp).trim())) return Number(String(xp).trim()) / 1000;
    const mutter = parseMutterIdle(tryRun('gdbus', [
      'call', '--session', '--dest', 'org.gnome.Mutter.IdleMonitor',
      '--object-path', '/org/gnome/Mutter/IdleMonitor/Core',
      '--method', 'org.gnome.Mutter.IdleMonitor.GetIdletime']));
    if (mutter !== null) return mutter;
  } catch { /* fall through */ }
  return 0;
}

// ── Public: USB devices ──────────────────────────────────────────────────────

function listUsbDevices() {
  const p = PLATFORM();
  try {
    if (p === 'win32') {
      const out = psRun(WIN_USB, 15000);
      if (!out || out === '[]') return [];
      const parsed = JSON.parse(out);
      return Array.isArray(parsed) ? parsed : [parsed];
    }
    if (p === 'darwin') {
      return parseMacUsb(tryRun('system_profiler', ['SPUSBDataType', '-json'], { timeout: 15000, maxBuffer: 16 * 1024 * 1024 }));
    }
    const lsusb = tryRun('lsusb', [], { timeout: 8000 });
    if (lsusb) return parseLsusb(lsusb);
    return listLinuxSysfsUsb();
  } catch { /* fall through */ }
  return [];
}

/** No lsusb installed: read /sys/bus/usb/devices directly. */
function listLinuxSysfsUsb(root = '/sys/bus/usb/devices') {
  const out = [];
  let names = [];
  try { names = fs.readdirSync(root); } catch { return out; }
  const read = (dir, f) => { try { return fs.readFileSync(path.join(dir, f), 'utf8').trim(); } catch { return ''; } };
  for (const n of names) {
    const dir = path.join(root, n);
    const vid = read(dir, 'idVendor');
    const pid = read(dir, 'idProduct');
    if (!vid || vid === '1d6b') continue;
    out.push({
      DeviceId: `usb-${n}-${vid}:${pid}`,
      Name: read(dir, 'product') || `USB device ${vid}:${pid}`,
      VendorId: vid.toUpperCase(), ProductId: pid.toUpperCase(),
      Serial: read(dir, 'serial') || null, Class: 'USB',
    });
  }
  return out;
}

// ── Public: lock the screen ──────────────────────────────────────────────────

/** @returns {{ok:boolean,message:string}} */
function lockScreen() {
  const p = PLATFORM();
  try {
    if (p === 'win32') { run('rundll32.exe', ['user32.dll,LockWorkStation']); return { ok: true, message: 'Locked' }; }
    if (p === 'darwin') {
      // Sleeping the display locks the Mac when "Require password" is on (default).
      run('pmset', ['displaysleepnow']);
      return { ok: true, message: 'Display sleep requested' };
    }
    for (const [file, args] of [['loginctl', ['lock-session']], ['xdg-screensaver', ['lock']], ['gnome-screensaver-command', ['-l']]]) {
      if (tryRun(file, args) !== null) return { ok: true, message: 'Locked' };
    }
    return { ok: false, message: 'No screen locker found on this computer' };
  } catch (e) {
    return { ok: false, message: e.message };
  }
}

// ── Public: screenshot (JPEG buffer, ≤ ~1280px wide) ─────────────────────────

const WIN_SHOT = (file) => String.raw`
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
$w = [Math]::Min(1280, $b.Width); $h = [int]($b.Height * $w / $b.Width)
$small = New-Object System.Drawing.Bitmap $w, $h
$g2 = [System.Drawing.Graphics]::FromImage($small)
$g2.DrawImage($bmp, 0, 0, $w, $h)
$enc = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }
$ep = New-Object System.Drawing.Imaging.EncoderParameters(1)
$ep.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::Quality, 55L)
$small.Save('${file.replace(/'/g, "''")}', $enc, $ep)
$g.Dispose(); $g2.Dispose(); $bmp.Dispose(); $small.Dispose()
`;

function captureScreen() {
  const p = PLATFORM();
  const tmp = path.join(os.tmpdir(), `tsa-shot-${process.pid}-${Date.now()}.jpg`);
  const png = tmp.replace(/\.jpg$/, '.png');
  try {
    if (p === 'win32') {
      psRun(WIN_SHOT(tmp), 20000);
    } else if (p === 'darwin') {
      run('screencapture', ['-x', '-t', 'jpg', tmp], { timeout: 15000 });
      tryRun('sips', ['-Z', '1280', '-s', 'format', 'jpeg', '-s', 'formatOptions', '55', tmp, '--out', tmp], { timeout: 15000 });
    } else {
      const takers = [
        ['grim', ['-t', 'png', png]], ['gnome-screenshot', ['-f', png]],
        ['maim', [png]], ['scrot', ['-o', png]], ['import', ['-window', 'root', png]],
      ];
      let ok = false;
      for (const [file, args] of takers) { if (tryRun(file, args, { timeout: 15000 }) !== null && fs.existsSync(png)) { ok = true; break; } }
      if (!ok) return null;
      const conv = tryRun('convert', [png, '-resize', '1280x>', '-quality', '55', tmp], { timeout: 15000 })
        ?? tryRun('magick', [png, '-resize', '1280x>', '-quality', '55', tmp], { timeout: 15000 });
      if (conv === null) { fs.copyFileSync(png, tmp); }
    }
    if (!fs.existsSync(tmp)) return null;
    return fs.readFileSync(tmp);
  } catch {
    return null;
  } finally {
    for (const f of [tmp, png]) { try { fs.unlinkSync(f); } catch { /* none */ } }
  }
}

/** macOS only: URL of the front tab in Chrome-family browsers or Safari. null elsewhere. */
function getBrowserUrl(browserProcessName) {
  if (PLATFORM() !== 'darwin') return null;
  const n = String(browserProcessName || '').toLowerCase();
  let script = null;
  if (n.includes('safari')) script = 'tell application "Safari" to return URL of front document';
  else if (n.includes('chrome')) script = 'tell application "Google Chrome" to return URL of active tab of front window';
  else if (n.includes('edge')) script = 'tell application "Microsoft Edge" to return URL of active tab of front window';
  else if (n.includes('brave')) script = 'tell application "Brave Browser" to return URL of active tab of front window';
  if (!script) return null;
  const out = String(tryRun('osascript', ['-e', script]) || '').trim();
  return /^https?:\/\//.test(out) ? out : null;
}

/** `df -k <mount>` → { totalGb, freeGb } for macOS and Linux. */
function parseDf(text) {
  const line = String(text || '').trim().split('\n').pop() || '';
  const cols = line.trim().split(/\s+/);
  const total = Number(cols[1]); const free = Number(cols[3]);
  if (!Number.isFinite(total) || !Number.isFinite(free)) return null;
  return { totalGb: +(total / 1048576).toFixed(1), freeGb: +(free / 1048576).toFixed(1) };
}

function getDiskInfo() {
  if (PLATFORM() === 'win32') {
    try {
      const d = JSON.parse(psRun('Get-PSDrive C | Select-Object Used, Free | ConvertTo-Json -Compress', 5000));
      return { totalGb: +((d.Used + d.Free) / 1073741824).toFixed(1), freeGb: +(d.Free / 1073741824).toFixed(1) };
    } catch { return null; }
  }
  return parseDf(tryRun('df', ['-k', '/']));
}

function getOsVersion() {
  try {
    if (PLATFORM() === 'win32') {
      return psRun('$o = Get-CimInstance Win32_OperatingSystem; "$($o.Caption) $($o.Version)"', 5000);
    }
    if (PLATFORM() === 'darwin') {
      const v = String(tryRun('sw_vers', ['-productVersion']) || '').trim();
      if (v) return `macOS ${v}`;
    } else {
      const m = /^PRETTY_NAME="?([^"\n]+)"?/m.exec(fs.existsSync('/etc/os-release') ? fs.readFileSync('/etc/os-release', 'utf8') : '');
      if (m) return m[1];
    }
  } catch { /* fall through */ }
  return `${os.type()} ${os.release()}`;
}

/** Desktop notification where there is no tray icon (macOS, Linux). Windows uses the tray balloon. */
function notifyDesktop(title, text) {
  const clean = (v) => String(v || '').replace(/[\r\n"\\]/g, ' ').slice(0, 200);
  try {
    if (PLATFORM() === 'darwin') {
      run('osascript', ['-e', `display notification "${clean(text)}" with title "${clean(title)}"`]);
    } else if (PLATFORM() === 'linux') {
      tryRun('notify-send', [clean(title), clean(text)]);
    }
  } catch { /* notices are best effort */ }
}


// ── Computer-activity signals (Windows first; macOS / Linux where the system offers it) ──────────────────────────

/** `tasklist /FI "IMAGENAME eq LogonUI.exe"` prints the process only while the lock / sign-in screen is up. */
function parseTasklistLocked(text) {
  return /LogonUI\.exe/i.test(String(text || ''));
}

/** loginctl `LockedHint=yes` */
function parseLockedHint(text) {
  const m = /LockedHint=(\w+)/.exec(String(text || ''));
  return m ? m[1].toLowerCase() === 'yes' : null;
}

/** true / false, or null when this computer cannot say. */
function isScreenLocked() {
  const p = PLATFORM();
  try {
    if (p === 'win32') return parseTasklistLocked(run('tasklist', ['/FI', 'IMAGENAME eq LogonUI.exe', '/NH'], { timeout: 4000 }));
    if (p === 'linux') {
      const sid = process.env.XDG_SESSION_ID;
      return sid ? parseLockedHint(tryRun('loginctl', ['show-session', sid, '-p', 'LockedHint'])) : null;
    }
  } catch { /* unknown */ }
  return null;
}

const WIN_DRIVES = String.raw`
$usb = @{}
Get-CimInstance Win32_DiskDrive -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceType -eq 'USB' } | ForEach-Object {
  Get-CimAssociatedInstance -InputObject $_ -ResultClassName Win32_DiskPartition -ErrorAction SilentlyContinue | ForEach-Object {
    Get-CimAssociatedInstance -InputObject $_ -ResultClassName Win32_LogicalDisk -ErrorAction SilentlyContinue | ForEach-Object { $usb[$_.DeviceID] = $true } } }
$rows = @(Get-CimInstance Win32_LogicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
  [PSCustomObject]@{ id = $_.DeviceID; type = [int]$_.DriveType; label = $_.VolumeName; usb = [bool]($usb.ContainsKey($_.DeviceID) -or $_.DriveType -eq 2) } })
ConvertTo-Json -InputObject $rows -Compress
`;

function asArray(text) {
  let v;
  try { v = JSON.parse(String(text || '').trim() || '[]'); } catch { return []; }
  return Array.isArray(v) ? v : (v && typeof v === 'object' ? [v] : []);
}

/** [{ id: 'D:', type: 3, label, usb }] type: 2 removable, 3 fixed, 4 network, 5 CD */
function listDrives() {
  const p = PLATFORM();
  try {
    if (p === 'win32') return asArray(psRun(WIN_DRIVES, 15000)).filter((d) => d && d.id);
    if (p === 'darwin' || p === 'linux') {
      const base = p === 'darwin' ? '/Volumes' : `/media/${os.userInfo().username}`;
      return fs.readdirSync(base, { withFileTypes: true }).filter((e) => e.isDirectory() || e.isSymbolicLink())
        .map((e) => ({ id: path.join(base, e.name), type: 2, label: e.name, usb: true, mount: path.join(base, e.name) }));
    }
  } catch { /* none */ }
  return [];
}

/** Windows "System" log lines about the computer starting and stopping (readable without administrator rights). */
function parsePowerLog(text) {
  const out = [];
  for (const r of asArray(text)) {
    const at = Date.parse(r && r.at);
    if (!r || !Number.isFinite(at)) continue;
    const kind = { 6005: 'on', 6006: 'off', 6008: 'crash', 1074: 'off_requested' }[Number(r.Id)];
    if (kind) out.push({ id: Number(r.Id), kind, at: new Date(at).toISOString() });
  }
  return out.sort((a, b) => (a.at < b.at ? -1 : 1));
}

function getPowerLog(sinceIso) {
  if (PLATFORM() !== 'win32') return [];
  const since = String(sinceIso || '').replace(/[^0-9TZ:.\-+]/g, '');
  if (!since) return [];
  const script = String.raw`
$since = [datetime]::Parse('${since}', [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::RoundtripKind)
$ev = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 6005, 6006, 6008, 1074; StartTime = $since } -ErrorAction SilentlyContinue |
  ForEach-Object { [PSCustomObject]@{ Id = $_.Id; at = $_.TimeCreated.ToUniversalTime().ToString('o') } })
ConvertTo-Json -InputObject $ev -Compress
`;
  try { return parsePowerLog(psRun(script, 20000)); } catch { return []; }
}

/** Windows Security Center `productState` -> is the antivirus switched on? */
function parseAvState(productState) {
  const n = Number(productState);
  if (!Number.isFinite(n)) return { enabled: null, upToDate: null };
  const mid = (n >> 8) & 0xff;
  const low = n & 0xff;
  return { enabled: mid === 0x10 || mid === 0x11, upToDate: low === 0x00 };
}

function parseAntivirus(text) {
  return asArray(text).filter((r) => r && r.displayName).map((r) => ({ name: String(r.displayName), ...parseAvState(r.productState) }));
}

/** null when this computer has no Security Center (servers, macOS, Linux): not knowing is not "off". */
function getAntivirus() {
  if (PLATFORM() !== 'win32') return null;
  try {
    const out = psRun("ConvertTo-Json -InputObject @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | Select-Object displayName, productState) -Compress", 10000);
    const list = parseAntivirus(out);
    return list.length ? list : null;
  } catch { return null; }
}

const VPN_NAME = /vpn|tap-windows|openvpn|wireguard|wintun|anyconnect|fortinet|forticlient|globalprotect|nordlynx|nordvpn|protonvpn|expressvpn|surfshark|private internet access|cyberghost|tunnelbear|hotspot shield|windscribe|softether|zerotier|tailscale|hamachi|pulse secure|sonicwall|check point/i;

function parseVpnAdapters(text) {
  return asArray(text).filter((r) => r && VPN_NAME.test(`${r.Name || ''} ${r.InterfaceDescription || ''}`))
    .map((r) => String(r.InterfaceDescription || r.Name).slice(0, 80));
}

function listVpnAdapters() {
  if (PLATFORM() !== 'win32') return [];
  try {
    return parseVpnAdapters(psRun("ConvertTo-Json -InputObject @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | Select-Object Name, InterfaceDescription) -Compress", 10000));
  } catch { return []; }
}

function parseSoftware(text) {
  const seen = new Set();
  const out = [];
  for (const r of asArray(text)) {
    const name = String((r && r.DisplayName) || '').trim();
    if (!name || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    out.push({ name: name.slice(0, 120), version: String(r.DisplayVersion || '').slice(0, 40), publisher: String(r.Publisher || '').slice(0, 80) });
  }
  return out;
}

function listInstalledSoftware() {
  if (PLATFORM() !== 'win32') return [];
  const script = String.raw`
$paths = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
$rows = @(Get-ItemProperty $paths -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -and -not $_.SystemComponent -and -not $_.ParentKeyName } |
  Select-Object DisplayName, DisplayVersion, Publisher)
ConvertTo-Json -InputObject $rows -Compress
`;
  try { return parseSoftware(psRun(script, 30000)); } catch { return []; }
}

/** One line of JSON per look at the print queue. */
function parsePrintJobs(text) {
  return asArray(text).filter((r) => r && r.JobId != null).map((r) => ({
    jobId: Number(r.JobId), document: String(r.Document || '').slice(0, 160), printer: String(r.printer || '').slice(0, 80),
    owner: String(r.Owner || '').slice(0, 60), pages: Number(r.TotalPages) || 0,
  }));
}

/**
 * Windows: ONE background PowerShell looks at the print queue every 3 seconds (starting a new one every 3 seconds
 * would use far more of the computer). Calls onJobs(jobs[]) for each look that finds jobs. Returns a stop function.
 */
function watchPrintJobs(onJobs, spawnFn) {
  if (PLATFORM() !== 'win32') return () => {};
  const spawn = spawnFn || require('child_process').spawn;
  const script = String.raw`
while ($true) {
  try {
    $j = @(Get-CimInstance Win32_PrintJob -ErrorAction Stop | Select-Object JobId, Document, Owner, TotalPages, @{ n = 'printer'; e = { ($_.Name -split ',')[0] } })
    if ($j.Count -gt 0) { [Console]::Out.WriteLine((ConvertTo-Json -InputObject $j -Compress)); [Console]::Out.Flush() }
  } catch { }
  Start-Sleep -Seconds 3
}
`;
  let child = null;
  let stopped = false;
  let restarts = 0;
  const start = () => {
    if (stopped) return;
    const enc = Buffer.from(script, 'utf16le').toString('base64');
    child = spawn('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc], { windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] });
    let buf = '';
    child.stdout.on('data', (d) => {
      buf += d.toString();
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
        if (line) { try { const jobs = parsePrintJobs(line); if (jobs.length) onJobs(jobs); } catch { /* skip a bad line */ } }
      }
    });
    child.on('exit', () => { child = null; if (!stopped && restarts++ < 20) setTimeout(start, 30000).unref(); });
    child.on('error', () => { child = null; });
  };
  start();
  return () => { stopped = true; try { if (child) child.kill(); } catch { /* gone */ } };
}

function describe() {
  return { platform: PLATFORM(), tracking: PLATFORM() === 'win32' || PLATFORM() === 'darwin' || PLATFORM() === 'linux' };
}

module.exports = {
  getActiveWindow, getIdleSeconds, listUsbDevices, lockScreen, captureScreen, describe, setRunner,
  getBrowserUrl, notifyDesktop, getDiskInfo, getOsVersion, parseDf,
  parseMacIdle, parseMutterIdle, parsePipePair, parseXActiveWindow, parseXProps,
  parseLsusb, parseMacUsb, listLinuxSysfsUsb,
  isScreenLocked, listDrives, getPowerLog, getAntivirus, listVpnAdapters, listInstalledSoftware, watchPrintJobs,
  parseTasklistLocked, parseLockedHint, parsePowerLog, parseAvState, parseAntivirus, parseVpnAdapters, parseSoftware, parsePrintJobs,
};
