// What the Activity Tracker shows from the desktop app's computer log: the day strip, idle periods, folders and
// files, websites, print jobs, new software. Plain functions on the events the server gives (backend/activity_feed.py
// computer_event), so the page stays short and this can be checked without a browser.

const toMs = (v) => {
  const n = new Date(v).getTime();
  return Number.isNaN(n) ? null : n;
};

export const timeText = (v) => {
  const ms = toMs(v);
  return ms === null ? '—' : new Date(ms).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
};

/** 42 min, 9 min, 1h 05m: how long, in words a person reads at a glance. */
export const lengthText = (sec) => {
  const m = Math.round((sec || 0) / 60);
  if (m < 1) return (sec || 0) + ' sec';
  if (m < 60) return m + ' min';
  return Math.floor(m / 60) + 'h ' + String(m % 60).padStart(2, '0') + 'm';
};

// ── Session timeline ──────────────────────────────────────────────────────────
export const SESSION_LABEL = {
  power_on: 'Computer turned on', power_off: 'Computer turned off', sleep: 'Went to sleep', wake: 'Woke from sleep',
  lock: 'Locked', unlock: 'Unlocked',
};
export const SESSION_TONE = { power_on: 'green', power_off: 'slate', sleep: 'purple', wake: 'purple', lock: 'amber', unlock: 'amber' };
export const isSessionEvent = (e) => Boolean(SESSION_LABEL[e.type || e.event_type]);

/** "Computer turned off" after a power cut is the last time the agent was alive: say so. */
export const sessionText = (e) => {
  const t = e.type || e.event_type;
  const base = SESSION_LABEL[t] || String(t || 'event').replace(/_/g, ' ');
  return t === 'power_off' && /estimated/.test(e.details || '') ? base + ' (about)' : base;
};

// ── Idle periods ─────────────────────────────────────────────────────────────
export const idlePeriods = (events) =>
  events
    .filter((e) => (e.type || e.event_type) === 'idle' && e.timestamp)
    .map((e) => {
      const from = toMs(e.timestamp);
      const seconds = e.duration_seconds || 0;
      const to = e.until ? toMs(e.until) : null;
      return { from, to: to !== null && to >= from ? to : from + seconds * 1000, seconds, app: e.app_name || '' };
    })
    .filter((p) => p.from !== null)
    .sort((a, b) => a.from - b.from);

// ── The day strip: in use / not used / computer off, locked or not recorded ───
const ON = new Set(['power_on', 'wake', 'unlock']);
const OFF = new Set(['power_off', 'sleep', 'lock']);

const localMidnight = (day) => {
  const [y, m, d] = String(day).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1).getTime();
};

/**
 * Minute by minute from the computer's own events: 1 in use, 2 not used (keyboard and mouse idle), 0 off, locked or
 * nothing recorded. The segments are widths in percent of the strip, which runs from 7 AM to 9 PM or wider when the
 * day was longer.
 */
export function dayStrip(events, day, nowMs = Date.now()) {
  const comp = events.filter((e) => e.source === 'computer' && e.timestamp);
  if (!comp.length) return { hasData: false, segments: [], ticks: [] };
  const dayStart = localMidnight(day);
  const dayEnd = dayStart + 86400000;
  const endOf = (e) => (toMs(e.until) ?? (toMs(e.timestamp) + (e.type === 'app' ? (e.duration_seconds || 0) * 1000 : 0)));
  const starts = comp.map((e) => toMs(e.timestamp)).filter((x) => x !== null);
  const tmin = Math.min(...starts);
  const tmax = Math.max(...comp.map(endOf).filter((x) => x !== null));
  const live = nowMs >= dayStart && nowMs < dayEnd ? Math.max(nowMs, tmax) : tmax;

  const lo = Math.max(dayStart, Math.min(dayStart + 7 * 3600000, Math.floor(tmin / 3600000) * 3600000));
  const hi = Math.min(dayEnd, Math.max(dayStart + 21 * 3600000, Math.ceil(live / 3600000) * 3600000));
  const minutes = Math.max(1, Math.round((hi - lo) / 60000));
  const grid = new Uint8Array(minutes);
  const paint = (from, to, value, only) => {
    const a = Math.max(0, Math.floor((from - lo) / 60000));
    const b = Math.min(minutes, Math.ceil((to - lo) / 60000));
    for (let i = a; i < b; i++) if (only === undefined || grid[i] === only) grid[i] = value;
  };

  const marks = comp
    .filter((e) => ON.has(e.type) || OFF.has(e.type))
    .map((e) => ({ at: toMs(e.timestamp), on: ON.has(e.type) }))
    .filter((m) => m.at !== null)
    .sort((a, b) => a.at - b.at);
  if (!marks.length) {
    paint(tmin, tmax, 1);
  } else {
    let using = !marks[0].on;                 // the first thing seen was a lock or switch-off: it was in use before
    let since = tmin;
    for (const m of marks) {
      if (m.on && !using) { using = true; since = m.at; }
      else if (!m.on && using) { paint(since, m.at, 1); using = false; }
    }
    if (using) paint(since, live, 1);
  }
  for (const p of idlePeriods(comp)) paint(p.from, p.to, 2, 1);   // idle shows only while the computer was in use

  const segments = [];
  for (let i = 0; i < minutes;) {
    let j = i;
    while (j < minutes && grid[j] === grid[i]) j++;
    segments.push({ state: grid[i], left: (i / minutes) * 100, width: ((j - i) / minutes) * 100 });
    i = j;
  }
  const ticks = [];
  const step = (hi - lo) / 3600000 > 12 ? 2 : 1;
  for (let t = Math.ceil(lo / 3600000) * 3600000; t <= hi; t += step * 3600000) {
    ticks.push({ left: ((t - lo) / (hi - lo)) * 100, label: new Date(t).toLocaleTimeString('en-IN', { hour: 'numeric', hour12: true }).toUpperCase() });
  }
  return { hasData: true, segments, ticks };
}

// ── Folders and files ─────────────────────────────────────────────────────────
export const FILE_TYPES = ['file_create', 'file_modify', 'file_delete', 'folder_create', 'folder_delete'];
export const isFileEvent = (e) => FILE_TYPES.includes(e.type || e.event_type) && e.source === 'computer';

export function fileAction(e) {
  const t = e.type || e.event_type;
  if (t === 'folder_create') return { label: 'Folder created', tone: 'green' };
  if (t === 'folder_delete') return { label: 'Folder deleted', tone: 'red' };
  if (t === 'file_delete') return { label: 'File deleted', tone: 'red' };
  if (t === 'file_modify') return { label: 'Modified', tone: 'blue' };
  if (e.where === 'usb') return { label: 'Copied to USB', tone: 'amber' };
  if (e.where === 'cloud') return { label: 'Saved to cloud folder', tone: 'cyan' };
  return { label: 'File created', tone: 'green' };
}

/** The folder without "C:\Users\<name>\" in front, which every row would repeat. */
export function shortFolder(e) {
  const dir = String(e.folder || '').replace(/^[A-Za-z]:\\Users\\[^\\]+\\?/, '').replace(/^\/(Users|home)\/[^/]+\/?/, '');
  const where = dir || String(e.folder || '');
  return e.where !== 'disk' && e.label ? `${where} (${e.label})` : where;
}

export const FILE_FILTERS = [
  ['all', 'All'], ['created', 'Created'], ['modified', 'Modified'], ['deleted', 'Deleted'],
  ['folders', 'Folders only'], ['usb', 'USB'], ['cloud', 'Cloud'],
];
export function filterFiles(rows, filter) {
  const t = (e) => e.type || e.event_type;
  switch (filter) {
    case 'created': return rows.filter((e) => t(e) === 'file_create' || t(e) === 'folder_create');
    case 'modified': return rows.filter((e) => t(e) === 'file_modify');
    case 'deleted': return rows.filter((e) => t(e) === 'file_delete' || t(e) === 'folder_delete');
    case 'folders': return rows.filter((e) => e.is_folder);
    case 'usb': return rows.filter((e) => e.where === 'usb');
    case 'cloud': return rows.filter((e) => e.where === 'cloud');
    default: return rows;
  }
}

/**
 * The six counters. The computer's own totals are used when the server has them (they stay right even when the day's
 * list was cut), otherwise they are counted from the events shown.
 */
export function fileCounters(computer, events) {
  const n = (type, pred = () => true) => events.filter((e) => (e.type || e.event_type) === type && pred(e)).length;
  if (computer) {
    return {
      created: computer.files_created + computer.folders_created, modified: computer.files_modified,
      deleted: computer.files_deleted + computer.folders_deleted, usb: computer.usb_files, cloud: computer.cloud_files,
      sensitive: computer.sensitive_files,
    };
  }
  return {
    created: n('file_create') + n('folder_create'), modified: n('file_modify'), deleted: n('file_delete') + n('folder_delete'),
    usb: n('file_create', (e) => e.where === 'usb') + n('usb_transfer'), cloud: n('file_create', (e) => e.where === 'cloud') + n('cloud_upload'),
    sensitive: events.filter((e) => e.sensitive === true || (e.event_type || e.type) === 'sensitive_access').length,
  };
}

// ── Websites, printing, software ──────────────────────────────────────────────
const pathOf = (url) => {
  try { const p = new URL(url).pathname; return p && p !== '/' ? p : ''; } catch { return ''; }
};

/** Pages visited and private windows, newest first. A private window is only known to have been open. */
export function visitRows(events) {
  const rows = [];
  for (const e of events) {
    const t = e.type || e.event_type;
    if (t === 'web' && e.source === 'computer' && e.website) {
      rows.push({ at: e.timestamp, site: e.website, page: e.window_title || pathOf(e.url) || '', browser: e.app_name || '', seconds: e.page_seconds || 0, private: false });
    } else if (t === 'incognito') {
      rows.push({ at: e.timestamp, site: 'Private window', page: '', browser: e.app_name || '', seconds: 0, private: true });
    }
  }
  return rows.sort((a, b) => (toMs(b.at) || 0) - (toMs(a.at) || 0));
}

export const printRows = (events) => events.filter((e) => (e.type || e.event_type) === 'print' && e.source === 'computer');
export const softwareRows = (events) => events.filter((e) => (e.type || e.event_type) === 'software_install' && e.source === 'computer');
