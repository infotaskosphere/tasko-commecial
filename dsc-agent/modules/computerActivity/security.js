'use strict';

/**
 * security.js
 * ─────────────────────────────────────────────────────────────────────────────
 * Signals a firm cares about: documents sent to a printer, antivirus switched off, a VPN connected, new software
 * installed (remote-access tools are flagged), and a private / incognito browser window opened.
 *
 * Reads only what Windows already publishes to any user (print queue, Security Center, network adapters, the list of
 * installed programs). The text of a print job is never read: only its document name, printer and page count.
 * "Not known" is never reported as "off": a computer with no Security Center simply says nothing.
 */

const REMOTE_TOOL = /anydesk|teamviewer|ultraviewer|rustdesk|ammyy|supremo|splashtop|logmein|chrome remote desktop|vnc|radmin|zoho assist/i;
const JOB_MEMORY_MS = 30 * 60 * 1000;

function create({ emit, platformApi, now = Date.now, state = {}, isPrivateWindow }) {
  const s = state;
  s.vpn = s.vpn || [];
  const seenJobs = new Map();
  let lastPrivate = 0;
  let stopPrint = null;

  function startPrint() {
    if (stopPrint) return;
    stopPrint = platformApi.watchPrintJobs((jobs) => {
      const t = now();
      for (const j of jobs) {
        const key = `${j.printer}|${j.jobId}|${j.document}`;
        if (seenJobs.has(key) && t - seenJobs.get(key) < JOB_MEMORY_MS) continue;
        seenJobs.set(key, t);
        emit({ k: 'print', t: new Date(t).toISOString(), document: j.document, printer: j.printer, pages: j.pages || undefined, owner: j.owner || undefined });
      }
      if (seenJobs.size > 500) for (const [k, v] of seenJobs) if (t - v > JOB_MEMORY_MS) seenJobs.delete(k);
    }) || null;
  }
  function stopPrinting() { if (stopPrint) { try { stopPrint(); } catch { /* stopped */ } stopPrint = null; } }

  function checkAntivirus() {
    let list = null;
    try { list = platformApi.getAntivirus(); } catch { list = null; }
    if (!list || !list.length) return;                       // this computer cannot say
    const anyOn = list.some((a) => a.enabled);
    const names = list.map((a) => a.name).join(', ').slice(0, 120);
    if (anyOn && s.avOn === false) emit({ k: 'av_on', t: new Date(now()).toISOString(), product: names });
    if (!anyOn && s.avOn !== false) emit({ k: 'av_off', t: new Date(now()).toISOString(), product: names });
    s.avOn = anyOn;
  }

  function checkVpn() {
    let adapters = [];
    try { adapters = platformApi.listVpnAdapters() || []; } catch { adapters = []; }
    for (const a of adapters) {
      if (!s.vpn.includes(a)) emit({ k: 'vpn', t: new Date(now()).toISOString(), adapter: a });
    }
    s.vpn = adapters;
  }

  function checkSoftware() {
    let list = [];
    try { list = platformApi.listInstalledSoftware() || []; } catch { list = []; }
    if (!list.length) return;
    const known = new Set((s.software || []).map((n) => n.toLowerCase()));
    if (!s.software) {                                      // first look: this is what was already there
      s.software = list.map((x) => x.name).slice(0, 3000);
      return;
    }
    for (const x of list) {
      if (known.has(x.name.toLowerCase())) continue;
      emit({ k: 'software_install', t: new Date(now()).toISOString(), name: x.name, version: x.version || undefined,
        publisher: x.publisher || undefined, remote_tool: REMOTE_TOOL.test(`${x.name} ${x.publisher}`) || undefined });
      s.software.push(x.name);
    }
    if (s.software.length > 3000) s.software = s.software.slice(-3000);
  }

  /** A browser window titled "... InPrivate" / "Incognito": reported at most every 30 minutes, with no page detail. */
  function noteWindow({ app, title, browser }) {
    if (!browser || !isPrivateWindow(title)) return;
    const t = now();
    if (t - lastPrivate < 30 * 60 * 1000) return;
    lastPrivate = t;
    emit({ k: 'incognito', t: new Date(t).toISOString(), browser });
  }

  return { startPrint, stopPrinting, checkAntivirus, checkVpn, checkSoftware, noteWindow, _state: s };
}

module.exports = { create, REMOTE_TOOL };
