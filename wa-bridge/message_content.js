/**
 * What a WhatsApp message actually contains.
 *
 * WhatsApp wraps many messages in an envelope (disappearing-message chats, "view once", a document with a caption, an
 * edit). The bridge used to look only at the outer layer, so a photo sent in a disappearing-message chat was not
 * recognised as a photo, and everything it did not recognise (a reaction, a protocol notice, a pinned-message
 * update...) was stored as the text "[media]", often as a chat of its own with one unread message.
 *
 * classify() opens the envelope and says what is inside:
 *   skip       not something a person wrote (reaction, protocol notice, key exchange...): do not store it
 *   mediaType  "image" | "video" | "audio" | "document" | "sticker", with mediaMsg the part to download
 *   viewOnce   a photo/video meant to be opened once on the phone: it is not downloaded
 *   text       the words to show (message text, caption, or a readable line for a location, contact, poll...)
 */

const WRAPPERS = [
  "ephemeralMessage", "viewOnceMessage", "viewOnceMessageV2", "viewOnceMessageV2Extension",
  "documentWithCaptionMessage", "editedMessage", "associatedChildMessage", "groupStatusMessage", "groupStatusMessageV2",
];
const VIEW_ONCE = new Set(["viewOnceMessage", "viewOnceMessageV2", "viewOnceMessageV2Extension"]);

const MEDIA = [
  ["imageMessage", "image"],
  ["videoMessage", "video"],
  ["ptvMessage", "video"],
  ["audioMessage", "audio"],
  ["documentMessage", "document"],
  ["stickerMessage", "sticker"],
];

// Parts of a message that are never something a person wrote.
const NOT_CONTENT = new Set([
  "protocolMessage", "senderKeyDistributionMessage", "reactionMessage", "encReactionMessage", "pollUpdateMessage",
  "keepInChatMessage", "messageContextInfo", "peerDataOperationRequestMessage", "peerDataOperationRequestResponseMessage",
  "appStateSyncKeyShare", "appStateSyncKeyRequest", "historySyncNotification", "bcallMessage", "callLogMesssage",
  "pinInChatMessage", "requestPhoneNumberMessage", "scheduledCallCreationMessage", "scheduledCallEditMessage",
]);

function unwrap(message) {
  let m = message || null;
  let viewOnce = false;
  for (let i = 0; i < 5 && m; i++) {
    const key = WRAPPERS.find((k) => m[k] && m[k].message);
    if (!key) break;
    if (VIEW_ONCE.has(key)) viewOnce = true;
    m = m[key].message;
  }
  return { content: m, viewOnce };
}

const clean = (v) => (typeof v === "string" ? v.trim() : "");

function textOf(m) {
  return (
    clean(m.conversation) ||
    clean(m.extendedTextMessage?.text) ||
    clean(m.buttonsResponseMessage?.selectedDisplayText) ||
    clean(m.listResponseMessage?.title) ||
    clean(m.templateButtonReplyMessage?.selectedDisplayText) ||
    clean(m.interactiveResponseMessage?.body?.text) ||
    clean(m.buttonsMessage?.contentText) ||
    clean(m.templateMessage?.hydratedTemplate?.hydratedContentText) ||
    ""
  );
}

function describeOther(m) {
  const loc = m.locationMessage || m.liveLocationMessage;
  if (loc) {
    const where = [clean(loc.name), clean(loc.address)].filter(Boolean).join(" - ");
    const link = Number.isFinite(Number(loc.degreesLatitude)) && Number.isFinite(Number(loc.degreesLongitude))
      ? `\nhttps://maps.google.com/?q=${loc.degreesLatitude},${loc.degreesLongitude}` : "";
    return `📍 ${m.liveLocationMessage ? "Live location" : "Location"}${where ? ": " + where : ""}${link}`;
  }
  if (m.contactMessage) {
    const tel = (String(m.contactMessage.vcard || "").match(/TEL[^:]*:([+\d][\d\s-]{6,})/i) || [])[1];
    return `👤 Contact: ${clean(m.contactMessage.displayName) || "shared contact"}${tel ? ` ${tel.trim()}` : ""}`;
  }
  if (m.contactsArrayMessage) {
    const names = (m.contactsArrayMessage.contacts || []).map((c) => clean(c.displayName)).filter(Boolean);
    return `👤 Contacts: ${names.join(", ") || clean(m.contactsArrayMessage.displayName) || "shared contacts"}`;
  }
  const poll = m.pollCreationMessage || m.pollCreationMessageV2 || m.pollCreationMessageV3 || m.pollCreationMessageV5;
  if (poll) {
    const opts = (poll.options || []).map((o) => clean(o.optionName)).filter(Boolean);
    return `📊 Poll: ${clean(poll.name)}${opts.length ? " (" + opts.join(" / ") + ")" : ""}`;
  }
  if (m.groupInviteMessage) return `Group invitation: ${clean(m.groupInviteMessage.groupName) || "a group"}`;
  if (m.orderMessage) return "🛒 Order message";
  if (m.productMessage) return "🛍️ Product message";
  return "";
}

function mediaLabel(type, mediaMsg) {
  if (type === "audio") return mediaMsg?.ptt ? "[voice message]" : "[audio]";
  if (type === "document") return `[${clean(mediaMsg?.fileName) || "document"}]`;
  return `[${type}]`;
}

/** Open the envelope and say what is inside. See the notes at the top of this file. */
function classify(message) {
  const { content: m, viewOnce } = unwrap(message);
  if (!m || typeof m !== "object") return { skip: true, reason: "empty" };

  for (const [key, type] of MEDIA) {
    if (m[key]) {
      const mediaMsg = m[key];
      const caption = clean(mediaMsg.caption);
      if (viewOnce || mediaMsg.viewOnce) {
        return { skip: false, viewOnce: true, mediaType: null, mediaMsg: null,
          text: `[View-once ${type} - it can only be opened on the phone]` };
      }
      return { skip: false, viewOnce: false, mediaType: type, mediaMsg, caption, text: caption, label: mediaLabel(type, mediaMsg) };
    }
  }

  const text = textOf(m);
  if (text) return { skip: false, viewOnce: false, mediaType: null, mediaMsg: null, text };

  const other = describeOther(m);
  if (other) return { skip: false, viewOnce: false, mediaType: null, mediaMsg: null, text: other };

  const keys = Object.keys(m);
  if (keys.length === 0 || keys.every((k) => NOT_CONTENT.has(k))) return { skip: true, reason: keys.join(",") || "empty" };

  return { skip: false, viewOnce: false, mediaType: null, mediaMsg: null, unknown: keys, text: "[This type of message cannot be shown in the Hub]" };
}

/** The message a reply quotes ("reply to" in WhatsApp), and whether it was forwarded. */
function contextOf(message) {
  const { content: m } = unwrap(message);
  if (!m || typeof m !== "object") return { quotedText: null, quotedId: null, forwarded: false };
  let ctx = null;
  for (const v of Object.values(m)) {
    if (v && typeof v === "object" && v.contextInfo) { ctx = v.contextInfo; break; }
  }
  if (!ctx) return { quotedText: null, quotedId: null, forwarded: false };
  let quotedText = null;
  if (ctx.quotedMessage) {
    const q = unwrap(ctx.quotedMessage).content || {};
    quotedText = textOf(q) || clean(Object.values(q).find((x) => x && typeof x === "object" && x.caption)?.caption) || null;
  }
  return { quotedText: quotedText ? quotedText.slice(0, 1000) : null, quotedId: ctx.stanzaId || null, forwarded: !!ctx.isForwarded };
}

module.exports = { classify, unwrap, contextOf };
