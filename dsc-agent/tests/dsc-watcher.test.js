'use strict';

// DSC detection: only real DSC certificates count, only while a DSC token is plugged in, and nothing in the
// polling loop makes Windows show a smart-card prompt.
//   node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const w = require('../dscWatcher');

const cert = (subject, issuer, storeSource = 'CurrentUser/My') => ({ subject, issuer, storeSource, hasPrivateKey: true });

test('only a person or company DSC from an Indian DSC authority counts', () => {
  assert.equal(w._isDscCandidate(cert('CN=RAMESH SHARMA, O=Personal', 'CN=e-Mudhra Sub CA for Class 3 Individual 2022, O=eMudhra Limited')), true);
  assert.equal(w._isDscCandidate(cert('CN=ABCDE1234F-PRIYA PATEL', 'CN=Capricorn Sub CA for Individual DSC 2022')), true);
  for (const [s, i, st] of [
    ['CN=Microsoft Root Certificate Authority', 'CN=Microsoft Root Certificate Authority'],
    ['CN=onenexa.in', "CN=R11, O=Let's Encrypt"],
    ['CN=e-Mudhra Sub CA for Class 3 Individual 2022', 'CN=e-Mudhra CA 2019, O=eMudhra Limited'],
    ['CN=RAMESH', 'CN=Capricorn Sub CA', 'LocalMachine/Root'],
    ['O=No Common Name', 'CN=e-Mudhra Sub CA'],
  ]) assert.equal(w._isDscCandidate(cert(s, i, st)), false, s);
});

test('the token check lists DSC token makers but not pen-drive, hub or laptop card-reader chips', () => {
  const ps = w._tokenPresentScript();
  for (const vid of ['096E', '163C', '0529', '22CD']) assert.ok(ps.includes(`'${vid}'`), vid);    // ePass, Watchdata, SafeNet, ProxKey
  for (const vid of ['058F', '1FC9', '1D50', '0B97', '20A0']) assert.ok(!ps.includes(`'${vid}'`), vid);
  assert.ok(ps.includes("LIKE 'USB\\\\VID_%'"));
});

test('the polling loop never opens a private key or runs certutil -scinfo', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'dscWatcher.js'), 'utf8');
  const loop = src.slice(src.indexOf('function pollCertStore()'), src.indexOf('// ── Public API'));
  assert.ok(!/PS_FILE_SCINFO|-scinfo/.test(loop.replace(/\/\/.*$/gm, '')));
  assert.ok(!/\$c\.PrivateKey|\$_\.PrivateKey/.test(src.replace(/#.*$/gm, '')));
});

test('the "which certificate is on the plugged-in token" script runs on Windows and answers a list', { skip: process.platform !== 'win32' }, () => {
  const w = require('../dscWatcher');
  w._writePsFiles();
  const { execFileSync } = require('child_process');
  const out = execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', w._onTokenFile()],
    { timeout: 60000, windowsHide: true }).toString().trim();
  const parsed = JSON.parse(out || '[]');                 // no token on the build machine: an empty list, not an error
  assert.equal(parsed.compiled, true, out);              // the C# part really compiles on Windows
  assert.deepEqual([].concat(parsed.certs || []), []);
});

test('the token-driver (PKCS#11) script compiles and runs on Windows, 64- and 32-bit', { skip: process.platform !== 'win32' }, () => {
  const w = require('../dscWatcher');
  w._writePsFiles();
  const { execFileSync } = require('child_process');
  const ps32 = path.join(process.env.SystemRoot || 'C:\\Windows', 'SysWOW64', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  for (const exe of ['powershell', fs.existsSync(ps32) ? ps32 : null].filter(Boolean)) {
    const out = execFileSync(exe, ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', w._pkcs11File()],
      { timeout: 90000, windowsHide: true }).toString().trim();
    const r = JSON.parse(out);
    assert.equal(r.compiled, true, exe + ': ' + out);
    assert.deepEqual([].concat(r.certs || []), []);       // no token on the build machine
  }
});

test('the script asks token providers silently and skips software keys', () => {
  const s = require('../dscWatcher')._onTokenScript();
  assert.match(s, /0xF0000040/);                         // CRYPT_VERIFYCONTEXT | CRYPT_SILENT: never a PIN prompt
  assert.match(s, /NCryptEnumKeys\(h, null, out kn, ref state, 0x40\)/);   // NCRYPT_SILENT_FLAG
  assert.match(s, /Microsoft Software Key Storage Provider/);
  assert.doesNotMatch(s, /\$c\.PrivateKey\b/);           // never opens a key (that prompts "insert a smart card")
});

test('a token is noticed by its name or as an inserted smart card, not only by a known maker id', () => {
  const s = require('../dscWatcher')._tokenPresentScript();
  assert.match(s, /PNPClass -eq 'SmartCard'/);
  assert.match(s, /m-\?token/);
  assert.match(s, /-notmatch '\(\?i\)reader'/);          // a card reader with nothing in it is not a token
});

test('an Indian DSC subject is read field by field: e-mail alone, mobile kept as its hash', () => {
  const crypto = require('crypto');
  const hash = crypto.createHash('sha256').update('9876543210').digest('hex');
  const c = w._parseCertEntry({
    subject: `CN=PRIYA PATEL, E=PRIYA@EXAMPLE.COM, Phone=${hash}, OID.2.5.4.65=7f32bb69367ca8ae, PostalCode=380015, S=Gujarat, C=IN`,
    issuer: 'CN=PROXKey CA 2024, O=Proxkey', serialNumber: '72D8A1', notBefore: '2026-03-07', notAfter: '2029-03-07',
  });
  assert.equal(c.holder_name, 'PRIYA PATEL');
  assert.equal(c.email, 'PRIYA@EXAMPLE.COM');            // before: "PRIYA@EXAMPLE.COM, Phone=..., OID..."
  assert.equal(c.phone_hash, hash);
  assert.equal(c.postal_code, '380015');
  assert.equal(c.state, 'Gujarat');
});
