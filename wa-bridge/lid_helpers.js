/**
 * Helpers for WhatsApp's two kinds of person ids.
 *
 *   phone id  1234567890@s.whatsapp.net
 *   LID       98765432109@lid          (a private id WhatsApp uses instead of the phone number)
 *
 * The 7.x line of the WhatsApp library reports a contact, a group member or a message sender under either kind of id,
 * and says the other one in a second field. These functions read both shapes (the old 6.x one too) so the bridge can
 * always turn a LID back into the phone number the Hub shows.
 */

const PN_SUFFIX = "@s.whatsapp.net";
const LID_SUFFIX = "@lid";

const isPn = (jid) => typeof jid === "string" && jid.endsWith(PN_SUFFIX);
const isLid = (jid) => typeof jid === "string" && jid.endsWith(LID_SUFFIX);

// WhatsApp sometimes adds a device number ("123:7@s.whatsapp.net"). The person is the part before the colon.
function withoutDevice(jid) {
  if (typeof jid !== "string") return jid;
  const at = jid.indexOf("@");
  if (at < 0) return jid;
  const user = jid.slice(0, at).split(":")[0];
  return `${user}${jid.slice(at)}`;
}

/** [lid, phoneJid] if this contact, group member or similar object tells us both, else null. */
function lidPairFromContact(c) {
  if (!c || typeof c !== "object") return null;
  const id = typeof c.id === "string" ? c.id.trim() : "";
  const lid = typeof c.lid === "string" ? c.lid.trim() : "";
  const phone = typeof c.phoneNumber === "string" ? c.phoneNumber.trim() : "";
  // 7.x: the id is the LID and the phone number sits beside it.
  if (isLid(id) && isPn(phone)) return [withoutDevice(id), withoutDevice(phone)];
  // 6.x and 7.x: the id is the phone number and the LID sits beside it.
  if (isPn(id) && isLid(lid)) return [withoutDevice(lid), withoutDevice(id)];
  return null;
}

/** [lid, phoneJid] pairs from the library's history-sync list of { lid, pn }. */
function lidPairsFromMappings(mappings) {
  const out = [];
  for (const m of Array.isArray(mappings) ? mappings : []) {
    const lid = m && typeof m.lid === "string" ? m.lid.trim() : "";
    const pn = m && typeof m.pn === "string" ? m.pn.trim() : "";
    if (isLid(lid) && isPn(pn)) out.push([withoutDevice(lid), withoutDevice(pn)]);
  }
  return out;
}

/**
 * The best phone id for a group member. `resolve` is the bridge's own LID -> phone lookup, used when the member
 * object does not carry the phone number itself.
 */
function memberJid(member, resolve) {
  if (!member) return "";
  if (isPn(member.phoneNumber)) return withoutDevice(member.phoneNumber);
  const id = member.id || "";
  return typeof resolve === "function" ? resolve(id) || id : id;
}

module.exports = { isPn, isLid, withoutDevice, lidPairFromContact, lidPairsFromMappings, memberJid };
