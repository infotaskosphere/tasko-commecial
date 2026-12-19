const test = require("node:test");
const assert = require("node:assert/strict");
const { isWhatsAppPictureHost, hasPicture, isNoPictureError, downloadPicture, profilePicture, MAX_BYTES } = require("./profile_picture");

const PIC = "https://pps.whatsapp.net/v/t61.24694-24/abc.jpg?ccb=11-4";
const reply = (body, { status = 200, type = "image/jpeg" } = {}) => async () => ({
  ok: status >= 200 && status < 300, status,
  headers: { get: (h) => (h.toLowerCase() === "content-type" ? type : null) },
  arrayBuffer: async () => Uint8Array.from(body).buffer,
});

test("only WhatsApp's own picture servers are ever followed", () => {
  assert.equal(isWhatsAppPictureHost(PIC), true);
  assert.equal(isWhatsAppPictureHost("https://media-bom1-1.cdn.whatsapp.net/x.jpg"), true);
  assert.equal(isWhatsAppPictureHost("http://pps.whatsapp.net/x.jpg"), false);              // not https
  assert.equal(isWhatsAppPictureHost("https://evil.example.com/whatsapp.net"), false);
  assert.equal(isWhatsAppPictureHost("https://pps.whatsapp.net.evil.example.com/x"), false);
  assert.equal(isWhatsAppPictureHost("https://notwhatsapp.net/x"), false);
  assert.equal(isWhatsAppPictureHost("https://user:pw@pps.whatsapp.net/x"), false);
  assert.equal(isWhatsAppPictureHost("http://169.254.169.254/latest/meta-data"), false);
  assert.equal(isWhatsAppPictureHost("not a url"), false);
});

test("only people, groups and hidden ids have a picture to ask for", () => {
  assert.equal(hasPicture("919825010001@s.whatsapp.net"), true);
  assert.equal(hasPicture("120363000001@g.us"), true);
  assert.equal(hasPicture("98765432109@lid"), true);
  assert.equal(hasPicture("120363165060081547@newsletter"), false);
  assert.equal(hasPicture("status@broadcast"), false);
  assert.equal(hasPicture(""), false);
});

test("'hidden' and 'none set' are answers; anything else is a failure to retry", () => {
  assert.equal(isNoPictureError({ output: { statusCode: 401 } }), true);
  assert.equal(isNoPictureError({ output: { statusCode: 404 } }), true);
  assert.equal(isNoPictureError({ message: "item-not-found" }), true);
  assert.equal(isNoPictureError({ message: "not-authorized" }), true);
  assert.equal(isNoPictureError({ message: "Timed Out" }), false);
  assert.equal(isNoPictureError({ output: { statusCode: 500 } }), false);
});

test("a picture is downloaded and handed over as text", async () => {
  const got = await downloadPicture(PIC, { fetchImpl: reply([1, 2, 3, 4]) });
  assert.deepEqual(got, { mime: "image/jpeg", b64: Buffer.from([1, 2, 3, 4]).toString("base64") });
});

test("a download that is not a small picture is refused", async () => {
  await assert.rejects(downloadPicture(PIC, { fetchImpl: reply([1], { type: "text/html" }) }), /unexpected picture type/);
  await assert.rejects(downloadPicture(PIC, { fetchImpl: reply([1], { type: "image/svg+xml" }) }), /unexpected picture type/);
  await assert.rejects(downloadPicture(PIC, { fetchImpl: reply([]) }), /empty or too large/);
  await assert.rejects(downloadPicture(PIC, { fetchImpl: reply(new Array(MAX_BYTES + 1).fill(1)) }), /empty or too large/);
  await assert.rejects(downloadPicture(PIC, { fetchImpl: reply([1], { status: 403 }) }), /answered 403/);
  await assert.rejects(downloadPicture("https://example.com/p.jpg", { fetchImpl: reply([1]) }), /unexpected picture address/);
});

test("a slow download is given up on", async () => {
  const hang = (url, { signal }) => new Promise((_, rej) => signal.addEventListener("abort", () => rej(new Error("aborted"))));
  await assert.rejects(downloadPicture(PIC, { fetchImpl: hang, timeoutMs: 20 }), /aborted/);
});

test("the redirect to another site is not followed", async () => {
  let seen;
  await downloadPicture(PIC, { fetchImpl: async (u, o) => { seen = o; return reply([1])(); } });
  assert.equal(seen.redirect, "error");
});

test("profilePicture: found, none set, hidden, failing and not-askable chats", async () => {
  const ok = { profilePictureUrl: async (jid, kind) => { assert.equal(kind, "preview"); return PIC; } };
  assert.equal((await profilePicture(ok, "919825010001@s.whatsapp.net", { fetchImpl: reply([9, 9]) })).found, true);
  assert.deepEqual(await profilePicture({ profilePictureUrl: async () => undefined }, "120363000001@g.us"), { found: false, reason: "none" });
  assert.deepEqual(await profilePicture({ profilePictureUrl: async () => { throw Object.assign(new Error("not-authorized"), { output: { statusCode: 401 } }); } }, "919825010001@s.whatsapp.net"), { found: false, reason: "none" });
  const failing = await profilePicture({ profilePictureUrl: async () => { throw new Error("Timed Out"); } }, "919825010001@s.whatsapp.net");
  assert.equal(failing.found, false); assert.equal(failing.reason, "error");
  const badDownload = await profilePicture(ok, "919825010001@s.whatsapp.net", { fetchImpl: reply([1], { type: "text/html" }) });
  assert.equal(badDownload.reason, "error");
  let asked = false;
  assert.deepEqual(await profilePicture({ profilePictureUrl: async () => { asked = true; } }, "120363165060081547@newsletter"), { found: false, reason: "none" });
  assert.equal(asked, false);
});
