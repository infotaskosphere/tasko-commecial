// Run with: node --test wa-bridge/
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { listPersistedSessions } = require("./session_dirs");

function makeVolume() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wa-sessions-"));
  fs.mkdirSync(path.join(dir, "wa_1797576491340"));
  fs.writeFileSync(path.join(dir, "wa_1797576491340", "creds.json"), "{}");
  fs.mkdirSync(path.join(dir, "session_1700000000000"));
  fs.writeFileSync(path.join(dir, "session_1700000000000", "creds.json"), "{}");
  fs.mkdirSync(path.join(dir, "lost+found"));            // made by the file system
  fs.mkdirSync(path.join(dir, ".trash"));                // hidden folder
  fs.mkdirSync(path.join(dir, "wa_never_started"));      // no creds.json: a login that never began
  fs.writeFileSync(path.join(dir, "notes.txt"), "x");    // a plain file
  return dir;
}

test("only folders that hold a saved login are started", () => {
  const dir = makeVolume();
  const { sessions, skipped } = listPersistedSessions(dir);
  assert.deepEqual(sessions.sort(), ["session_1700000000000", "wa_1797576491340"]);
  assert.deepEqual(skipped.sort(), [".trash", "lost+found", "wa_never_started"]);
  fs.rmSync(dir, { recursive: true, force: true });
});

test("a missing or empty sessions folder gives nothing and does not throw", () => {
  assert.deepEqual(listPersistedSessions("/nonexistent/path/xyz"), { sessions: [], skipped: [] });
  const empty = fs.mkdtempSync(path.join(os.tmpdir(), "wa-empty-"));
  assert.deepEqual(listPersistedSessions(empty), { sessions: [], skipped: [] });
  fs.rmSync(empty, { recursive: true, force: true });
});
