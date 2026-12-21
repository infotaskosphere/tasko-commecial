const test = require("node:test");
const assert = require("node:assert/strict");
const { classify } = require("./message_content");

test("plain text, in every common shape", () => {
  assert.equal(classify({ conversation: "Hello" }).text, "Hello");
  assert.equal(classify({ extendedTextMessage: { text: "A link https://x.y" } }).text, "A link https://x.y");
  assert.equal(classify({ buttonsResponseMessage: { selectedDisplayText: "Yes" } }).text, "Yes");
  // group messages arrive with a key-exchange part next to the text: the text wins
  assert.equal(classify({ senderKeyDistributionMessage: { groupId: "g" }, conversation: "Hi all" }).text, "Hi all");
});

test("a photo is a photo, with or without a caption", () => {
  const plain = classify({ imageMessage: { mimetype: "image/jpeg", mediaKey: "k" } });
  assert.deepEqual([plain.skip, plain.mediaType, plain.text, plain.label], [false, "image", "", "[image]"]);
  const cap = classify({ imageMessage: { caption: " GST challan " } });
  assert.deepEqual([cap.mediaType, cap.text], ["image", "GST challan"]);
});

test("a photo in a disappearing-message chat is still a photo", () => {
  const c = classify({ ephemeralMessage: { message: { imageMessage: { mimetype: "image/jpeg", caption: "Bill" } } } });
  assert.deepEqual([c.skip, c.mediaType, c.text, c.viewOnce], [false, "image", "Bill", false]);
});

test("a document with a caption is a document, named after its file", () => {
  const c = classify({ documentWithCaptionMessage: { message: { documentMessage: { fileName: "ITR 2025.pdf", caption: "Please check" } } } });
  assert.deepEqual([c.mediaType, c.text, c.label], ["document", "Please check", "[ITR 2025.pdf]"]);
});

test("voice messages, video notes and stickers", () => {
  assert.equal(classify({ audioMessage: { ptt: true } }).label, "[voice message]");
  assert.equal(classify({ audioMessage: {} }).label, "[audio]");
  assert.equal(classify({ ptvMessage: {} }).mediaType, "video");
  assert.equal(classify({ stickerMessage: {} }).mediaType, "sticker");
});

test("a view-once photo is not downloaded and says where to open it", () => {
  for (const msg of [{ viewOnceMessageV2: { message: { imageMessage: { mediaKey: "k" } } } }, { imageMessage: { viewOnce: true } }]) {
    const c = classify(msg);
    assert.deepEqual([c.skip, c.viewOnce, c.mediaType], [false, true, null]);
    assert.match(c.text, /View-once image/);
  }
});

test("location, contact, poll and group invitation are shown as readable lines", () => {
  assert.equal(classify({ locationMessage: { name: "Office", address: "Surat", degreesLatitude: 21.17, degreesLongitude: 72.83 } }).text,
    "📍 Location: Office - Surat\nhttps://maps.google.com/?q=21.17,72.83");
  assert.equal(classify({ contactMessage: { displayName: "Ramesh Sharma" } }).text, "👤 Contact: Ramesh Sharma");
  assert.equal(classify({ contactsArrayMessage: { contacts: [{ displayName: "A" }, { displayName: "B" }] } }).text, "👤 Contacts: A, B");
  assert.equal(classify({ pollCreationMessage: { name: "Lunch?", options: [{ optionName: "Yes" }, { optionName: "No" }] } }).text, "📊 Poll: Lunch? (Yes / No)");
  assert.equal(classify({ groupInviteMessage: { groupName: "Clients" } }).text, "Group invitation: Clients");
});

test("things nobody wrote are skipped, not stored as '[media]'", () => {
  for (const msg of [
    { reactionMessage: { text: "👍" } },
    { protocolMessage: { type: 0 } },
    { senderKeyDistributionMessage: { groupId: "g" } },
    { pollUpdateMessage: {} },
    { messageContextInfo: {}, senderKeyDistributionMessage: {} },
    { editedMessage: { message: { protocolMessage: { type: 14 } } } },
    {}, null, undefined,
  ]) {
    assert.equal(classify(msg).skip, true, JSON.stringify(msg));
  }
});

test("a message of a type we do not know is stored with a clear line, and says what it was", () => {
  const c = classify({ someNewKindOfMessage: { a: 1 } });
  assert.equal(c.skip, false);
  assert.deepEqual(c.unknown, ["someNewKindOfMessage"]);
  assert.match(c.text, /cannot be shown/);
});

test("a reply carries the text it quotes, and a shared contact its number", () => {
  const { contextOf } = require("./message_content");
  const reply = { extendedTextMessage: { text: "Ramesh Shah", contextInfo: { stanzaId: "ABC", quotedMessage: { conversation: "May I have your name, please?" } } } };
  assert.deepEqual(contextOf(reply), { quotedText: "May I have your name, please?", quotedId: "ABC", forwarded: false });
  assert.equal(contextOf({ extendedTextMessage: { text: "x@y.com", contextInfo: { isForwarded: true } } }).forwarded, true);
  assert.deepEqual(contextOf({ conversation: "hi" }), { quotedText: null, quotedId: null, forwarded: false });
  const card = { contactMessage: { displayName: "Anupama", vcard: "BEGIN:VCARD\nFN:Anupama\nTEL;type=CELL;waid=918209062932:+91 82090 62932\nEND:VCARD" } };
  assert.equal(classify(card).text, "👤 Contact: Anupama +91 82090 62932");
});
