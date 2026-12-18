const fs = require("fs");
const path = require("path");

/**
 * Contact names the bridge has learned for one WhatsApp number, kept on the volume so a restart or a deploy does not
 * lose them.
 *
 * Where a name comes from:
 *   tier 2  the name saved in the phone's address book (what WhatsApp Web shows)
 *   tier 1  the name the person set for themselves (the "push name" on their messages)
 * A saved name always beats a self-set one; the same tier keeps the newest name.
 *
 * WhatsApp sometimes reports a contact only under its hidden id (a LID) before the phone number is known. Those names
 * are kept in `lidNames` and attached to the phone number as soon as the pair is learned.
 */

const FILE = "contact_names.json";

function isRealName(name, phone) {
  if (!name) return false;
  const n = String(name).trim();
  if (!n) return false;
  if (/^\+?[\d\s]+$/.test(n)) return false; // only digits: that is a phone number, not a name
  if (phone && n === phone) return false;
  return true;
}

function emptyStore() {
  return { names: {}, lidNames: {}, resyncedAt: null };
}

const asObject = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : {});

function loadStore(dir) {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(dir, FILE), "utf8"));
    return { names: asObject(raw.names), lidNames: asObject(raw.lidNames), resyncedAt: raw.resyncedAt || null };
  } catch (_) {
    return emptyStore();
  }
}

/** Write the store next to the login files. Never creates the folder: a deleted number must stay deleted. */
function saveStore(dir, store) {
  try {
    if (!fs.existsSync(dir)) return false;
    const file = path.join(dir, FILE);
    const tmp = `${file}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(store));
    fs.renameSync(tmp, file); // a crash half way never leaves a broken file behind
    return true;
  } catch (_) {
    return false;
  }
}

/** Remember `name` for `jid` in `map` unless something better is already there. True when the stored name changed. */
function rememberName(map, jid, name, tier) {
  const phone = String(jid || "").split("@")[0];
  if (!isRealName(name, phone)) return false;
  const clean = String(name).trim();
  const cur = map[jid];
  if (cur && isRealName(cur.name, phone)) {
    if (cur.tier > tier) return false;
    if (cur.tier === tier && cur.name === clean) return false;
  }
  map[jid] = { name: clean, tier };
  return true;
}

/**
 * The phone number for `lid` is now known: move any name kept under the LID onto the phone id.
 * Returns { jid, phone, name, tier } when a name was attached, else null.
 */
function promoteLidName(store, lid, phoneJid) {
  if (!lid || !phoneJid) return null;
  const entry = store.lidNames[lid];
  if (!entry) return null;
  delete store.lidNames[lid];
  if (!rememberName(store.names, phoneJid, entry.name, entry.tier)) return null;
  const stored = store.names[phoneJid];
  return { jid: phoneJid, phone: phoneJid.split("@")[0], name: stored.name, tier: stored.tier };
}

/** Every stored name as the list the backend takes. */
function allNames(store) {
  return Object.entries(store.names).map(([jid, v]) => ({ jid, phone: jid.split("@")[0], name: v.name, tier: v.tier }));
}

module.exports = { FILE, isRealName, emptyStore, loadStore, saveStore, rememberName, promoteLidName, allNames };
