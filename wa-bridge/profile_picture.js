"use strict";
// A contact's or group's WhatsApp profile picture, fetched on behalf of the backend.
//
// WhatsApp hands out a short-lived link to the picture. The link is only ever followed from here, never from the
// browser: it expires, and it must not be a way to make this server fetch an address of someone else's choosing.

const MAX_BYTES = 400 * 1024;                 // a "preview" picture is a few kilobytes; this only stops something odd
const SHOWN = new Set(["image/jpeg", "image/png", "image/webp"]);

function isWhatsAppPictureHost(url) {
  let u;
  try { u = new URL(url); } catch { return false; }
  return u.protocol === "https:" && !u.username && !u.password && /(^|\.)whatsapp\.net$/i.test(u.hostname);
}

// Chats that have no picture to ask for.
function hasPicture(jid) {
  return /@(s\.whatsapp\.net|g\.us|lid)$/.test(String(jid || ""));
}

// Baileys says "not-authorized" (picture hidden from non-contacts) or "item-not-found" (no picture set) as an error.
// Those are answers, not failures, so they are remembered; anything else is tried again later.
function isNoPictureError(err) {
  const code = Number(err?.output?.statusCode ?? err?.data ?? err?.statusCode);
  if ([401, 403, 404].includes(code)) return true;
  return /not-authorized|item-not-found|forbidden|not found/i.test(String(err?.message || ""));
}

async function downloadPicture(url, { fetchImpl = globalThis.fetch, timeoutMs = 8000, maxBytes = MAX_BYTES } = {}) {
  if (!isWhatsAppPictureHost(url)) throw new Error("unexpected picture address");
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetchImpl(url, { signal: ctl.signal, redirect: "error" });
    if (!r.ok) throw new Error(`picture download answered ${r.status}`);
    const mime = String(r.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (!SHOWN.has(mime)) throw new Error(`unexpected picture type ${mime || "(none)"}`);
    const buf = Buffer.from(await r.arrayBuffer());
    if (!buf.length || buf.length > maxBytes) throw new Error("picture is empty or too large");
    return { mime, b64: buf.toString("base64") };
  } finally {
    clearTimeout(timer);
  }
}

// What the backend is told: { found:true, mime, b64 } | { found:false, reason:"none" } | { found:false, reason:"error" }
async function profilePicture(socket, jid, deps = {}) {
  if (!hasPicture(jid)) return { found: false, reason: "none" };
  let url;
  try {
    url = await socket.profilePictureUrl(jid, "preview");
  } catch (err) {
    return isNoPictureError(err) ? { found: false, reason: "none" } : { found: false, reason: "error", error: String(err?.message || err) };
  }
  if (!url) return { found: false, reason: "none" };
  try {
    return { found: true, ...(await downloadPicture(url, deps)) };
  } catch (err) {
    return { found: false, reason: "error", error: String(err?.message || err) };
  }
}

module.exports = { MAX_BYTES, isWhatsAppPictureHost, hasPicture, isNoPictureError, downloadPicture, profilePicture };
