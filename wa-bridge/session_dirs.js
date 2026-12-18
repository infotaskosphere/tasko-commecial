const fs = require("fs");
const path = require("path");

/**
 * Which folders in the sessions volume are saved WhatsApp logins.
 *
 * A login folder always holds a creds.json (the library writes it as soon as a login starts). The volume itself also
 * contains folders that are not logins, most notably "lost+found" which the file system creates in every volume; the
 * bridge used to treat each of them as a number and keep trying to connect it to WhatsApp.
 *
 * Returns { sessions: [folder names to start], skipped: [folder names ignored] }. Plain files are not listed.
 */
function listPersistedSessions(dir) {
  const sessions = [];
  const skipped = [];
  let names = [];
  try {
    names = fs.readdirSync(dir);
  } catch (_) {
    return { sessions, skipped };
  }
  for (const name of names) {
    let isDir = false;
    try {
      isDir = fs.statSync(path.join(dir, name)).isDirectory();
    } catch (_) {}
    if (!isDir) continue;
    const looksLikeLogin =
      name !== "lost+found" && !name.startsWith(".") && fs.existsSync(path.join(dir, name, "creds.json"));
    (looksLikeLogin ? sessions : skipped).push(name);
  }
  return { sessions, skipped };
}

module.exports = { listPersistedSessions };
