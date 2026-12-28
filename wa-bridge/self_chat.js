/**
 * The "Message yourself" chat, for WorkBox (adding tasks, to-dos and leads by messaging your own number).
 *
 * Only a text the owner of a connected number wrote to that same number is passed on. Never passed on: messages to or
 * from anyone else, groups, forwarded messages (someone else's words), media, and anything this bridge sent itself
 * (WorkBox's own replies arrive in the same chat).
 */

const MAX_REMEMBERED = 500;
const MAX_AGE_SECONDS = 24 * 3600;
const sentByBridge = new Set();

/** Remember the id of a message this bridge sent. */
function rememberSent(id) {
  if (!id) return;
  sentByBridge.add(String(id));
  if (sentByBridge.size > MAX_REMEMBERED) sentByBridge.delete(sentByBridge.values().next().value);
}

const wasSentByBridge = (id) => sentByBridge.has(String(id));

/** "919800000001:12@s.whatsapp.net" -> "919800000001" */
const userOf = (jid) => String(jid || "").split("@")[0].split(":")[0];

/** The note in `msg`, or null when it is not a text the owner of `me` (the socket's user) wrote to themselves. */
function readSelfNote(me, msg, now = Math.floor(Date.now() / 1000)) {
  const key = msg?.key;
  if (!me?.id || !key?.fromMe || !key.id) return null;
  const own = new Set([userOf(me.id), userOf(me.lid), userOf(me.phoneNumber)].filter(Boolean));
  const chats = [key.remoteJid, key.remoteJidAlt].filter(Boolean);
  if (!chats.length || String(chats[0]).endsWith("@g.us") || chats[0] === "status@broadcast") return null;
  if (!chats.some((jid) => own.has(userOf(jid)))) return null;

  let m = msg.message;
  for (let i = 0; i < 3 && m; i++) {
    const inner = m.deviceSentMessage?.message || m.ephemeralMessage?.message;
    if (!inner) break;
    m = inner;
  }
  if (m?.extendedTextMessage?.contextInfo?.isForwarded) return null;
  const text = String(m?.conversation || m?.extendedTextMessage?.text || "").trim();
  if (!text) return null;

  const ts = msg.messageTimestamp;
  const timestamp = Number(ts && typeof ts === "object" ? ts.low : ts) || now;
  if (now - timestamp > MAX_AGE_SECONDS) return null;
  return { message_id: key.id, jid: `${userOf(me.id)}@s.whatsapp.net`, text: text.slice(0, 1000), timestamp };
}

module.exports = { readSelfNote, rememberSent, wasSentByBridge };
