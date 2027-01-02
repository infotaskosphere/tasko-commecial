'use strict';
// A pretend Tally on a free port: it knows its companies and ledgers, and answers imports the way Tally does.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const express = require('express');
const tally = require('../modules/tally');

function pretendTally({ utf16 = false } = {}) {
  const t = { companies: ['Sample Books', 'Test & Co'], ledgers: new Map([['Sales', 'Sales Accounts'], ['Lotus (Surat)', 'Sundry Debtors']]), vouchers: [], asked: [], silent: false, drop: false };
  const list = (tag, rows) => `<ENVELOPE><BODY><DATA><COLLECTION>${rows.join('')}</COLLECTION></DATA></BODY></ENVELOPE>`;
  t.server = http.createServer((req, res) => {
    const parts = [];
    req.on('data', (c) => parts.push(c)).on('end', () => {
      const xml = Buffer.concat(parts).toString('utf8');
      t.asked.push(xml);
      const e = (s) => s.replace(/&/g, '&amp;');
      const company = (/<SVCURRENTCOMPANY>([^<]*)</.exec(xml) || [])[1];
      let out;
      if (xml.includes('<TYPE>Company</TYPE>')) out = list('COMPANY', t.companies.map((c) => `<COMPANY NAME="${e(c)}" RESERVEDNAME=""><BOOKSFROM TYPE="Date">20260401</BOOKSFROM><NAME TYPE="String">${e(c)}</NAME></COMPANY>`));
      else if (t.old && /LANGUAGENAME|PARTYGSTIN/.test(xml)) out = '<ENVELOPE><BODY><DESC><CMPINFO><LEDGER>0</LEDGER></CMPINFO></DESC></BODY></ENVELOPE>';
      else if (xml.includes('<TYPE>Ledger</TYPE>')) out = list('LEDGER', [...t.ledgers].map(([n, g]) => `<LEDGER NAME="${e(n)}" RESERVEDNAME=""><PARENT TYPE="String">${g}</PARENT><LANGUAGENAME.LIST><NAME.LIST TYPE="String"><NAME>${e(n)}</NAME>${n === 'Sales' ? '<NAME>Sales A/c</NAME>' : ''}</NAME.LIST></LANGUAGENAME.LIST></LEDGER>`));
      else if (/<TYPE>(Group|Unit|Stock Item)<\/TYPE>/.test(xml)) out = list('X', []);
      else if (xml.includes('<REPORTNAME>All Masters<')) {
        t.ledgers.set(/NAME="([^"]*)"/.exec(xml)[1].replace(/&amp;/g, '&'), 'x');
        out = '<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><ERRORS>0</ERRORS></RESPONSE>';
      } else if (t.silent) return;
      else if (t.drop) { t.vouchers.push('dropped'); req.socket.destroy(); return; } else {
        const missing = [...xml.matchAll(/<LEDGERNAME>([^<]*)</g)].map((m) => m[1].replace(/&amp;/g, '&')).find((n) => !t.ledgers.has(n));
        if (missing) out = `<RESPONSE><LINEERROR>Ledger '${e(missing)}' does not exist!</LINEERROR><CREATED>0</CREATED><ALTERED>0</ALTERED><ERRORS>1</ERRORS></RESPONSE>`;
        else { t.vouchers.push([company, (/<VOUCHERNUMBER>([^<]*)</.exec(xml) || [])[1]]); out = '<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><LASTVCHID>7</LASTVCHID><ERRORS>0</ERRORS></RESPONSE>'; }
      }
      res.end(utf16 ? Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from(out, 'utf16le')]) : out);
    });
  });
  return new Promise((r) => t.server.listen(0, '127.0.0.1', () => { t.port = t.server.address().port; t.stop = () => new Promise((d) => { t.server.closeAllConnections?.(); t.server.close(d); }); r(t); }));
}

const voucher = (no, ledger = 'Lotus (Surat)') => ({ id: `id-${no}`, label: `Sales ${no}`,
  xml: `<VOUCHER VCHTYPE="Sales" ACTION="Create"><VOUCHERNUMBER>${no}</VOUCHERNUMBER><LEDGERENTRIES.LIST><LEDGERNAME>${ledger}</LEDGERNAME></LEDGERENTRIES.LIST></VOUCHER>` });
const ledger = (name) => ({ kind: 'ledger', name, xml: `<LEDGER NAME="${name.replace(/&/g, '&amp;')}" ACTION="Create"><PARENT>Sundry Debtors</PARENT></LEDGER>` });

test('which companies are open, in both kinds of text, and when Tally is closed', async () => {
  for (const utf16 of [false, true]) {
    const t = await pretendTally({ utf16 });
    const s = await tally.status({ port: t.port });
    assert.deepEqual(s.companies.map((c) => c.name), ['Sample Books', 'Test & Co']);
    await t.stop();
    const shut = await tally.status({ port: t.port });
    assert.equal(shut.running, false);
    assert.match(shut.message, /not open/);
  }
});

test('ledgers Tally has stay as they are, new ones are made, and every voucher gets its own answer', async () => {
  const t = await pretendTally();
  const job = { batch: 'b1', company: 'Sample Books', port: t.port, masters: [ledger('sales a/c'), ledger('Marigold & Sons')],
    vouchers: [voucher('1'), voucher('2', 'Nobody'), voucher('3', 'Marigold &amp; Sons')] };
  const r = await tally.send(job);
  assert.deepEqual([r.masters.made, r.masters.there, r.masters.failed.length], [1, 1, 0]);
  assert.deepEqual(r.answers.map((a) => a.ok), [true, false, true]);
  assert.match(r.answers[1].message, /Ledger 'Nobody' does not exist/);
  assert.deepEqual(t.vouchers, [['Sample Books', '1'], ['Sample Books', '3']]);
  const again = await tally.send({ ...job, masters: [] });                       // a second page sends the same batch
  assert.deepEqual(again.answers.map((a) => a.ok), [true, false, true]);
  assert.equal(t.vouchers.length, 2);
  await t.stop();
});

test('nothing goes into another company, and a closed Tally leaves everything unsent', async () => {
  const t = await pretendTally();
  const r = await tally.send({ batch: 'b2', company: 'Other Books', port: t.port, vouchers: [voucher('1')] });
  assert.equal(r.answers.length, 0);
  assert.match(r.stopped, /"Other Books" is not open.*Sample Books/);
  assert.equal(t.vouchers.length, 0);
  await t.stop();
  const shut = await tally.send({ batch: 'b2', company: 'Sample Books', port: t.port, vouchers: [voucher('1')] });
  assert.deepEqual([shut.answers.length, /not open on this computer/.test(shut.stopped)], [0, true]);
});

test('no answer after sending: it stops there and is never counted as refused', async () => {
  const t = await pretendTally();
  t.drop = true;
  const r = await tally.send({ batch: 'b3', company: 'Sample Books', port: t.port, vouchers: [voucher('1'), voucher('2')] });
  assert.deepEqual(r.answers.map((a) => a.ok), [null]);
  assert.match(r.stopped, /Look in Tally/);
  assert.equal(t.vouchers.length, 1);
  await t.stop();
});

test('only new entries are accepted', () => {
  assert.equal(tally.onlyCreates(voucher('1').xml, ['VOUCHER']), true);
  assert.equal(tally.onlyCreates('<VOUCHER ACTION="Delete"></VOUCHER>', ['VOUCHER']), false);
  assert.equal(tally.onlyCreates('<VOUCHER ACTION="Create"></VOUCHER></TALLYMESSAGE><TALLYMESSAGE><VOUCHER ACTION="Delete"></VOUCHER>', ['VOUCHER']), false);
  assert.equal(tally.onlyCreates('<LEDGER NAME="a" ACTION="Create"></LEDGER>', ['VOUCHER']), false);
});

test('an older Tally that does not know the longer question still gives its ledgers, and no list means nothing is made', async () => {
  const t = await pretendTally();
  t.old = true;
  assert.match(await tally.names('Sample Books', { port: t.port }), /Lotus \(Surat\)/);
  t.ledgers.clear();
  await assert.rejects(tally.names('Sample Books', { port: t.port }), /did not give its list/);
  const r = await tally.send({ batch: 'b7', company: 'Sample Books', port: t.port, masters: [ledger('New One')], vouchers: [voucher('1')] });
  assert.deepEqual([r.masters.made, r.answers.length, /did not give its list/.test(r.stopped)], [0, 0, true]);
  await t.stop();
});

test('Tally only on this computer or in the office network', () => {
  for (const host of ['', 'localhost', '192.168.1.20', '10.0.0.4', '172.20.1.1', 'office-server']) assert.ok(tally.place({ host }).host);
  for (const host of ['8.8.8.8', 'example.com', '172.40.1.1', '192.168.1.1/x', '2130706433', '192.168.1.999']) assert.throws(() => tally.place({ host }), /own office/);
  assert.throws(() => tally.place({ port: 99999 }), /port/);
});

test("what Tally's answers mean", () => {
  assert.equal(tally.readAnswer('<ENVELOPE><HEADER><STATUS>1</STATUS></HEADER><BODY><DESC><CMPINFO><LEDGER>0</LEDGER></CMPINFO></DESC><DATA><IMPORTRESULT><CREATED>1</CREATED><ERRORS>0</ERRORS></IMPORTRESULT></DATA></BODY></ENVELOPE>').ok, true);
  assert.equal(tally.readAnswer('<RESPONSE><CREATED>0</CREATED><ERRORS>0</ERRORS><EXCEPTIONS>1</EXCEPTIONS></RESPONSE>').ok, false);
  assert.equal(tally.readAnswer('<RESPONSE>Unknown Request, cannot be processed</RESPONSE>').message, 'Unknown Request, cannot be processed');
  assert.equal(tally.readAnswer('hello').ok, null);
  // the two refusals shown in Tally's own guide
  assert.match(tally.readAnswer('<ENVELOPE><HEADER><VERSION>1</VERSION><STATUS>0</STATUS></HEADER><BODY><DATA>DESC not found</DATA></BODY></ENVELOPE>').message, /does not know a ledger/);
  const uneven = tally.readAnswer('<ENVELOPE><HEADER><STATUS>0</STATUS></HEADER><BODY><DATA><LINEERROR>Voucher totals do not match! Dr: 20,394.00 Dr</LINEERROR><IMPORTRESULT><CREATED>0</CREATED><ERRORS>1</ERRORS></IMPORTRESULT></DATA></BODY></ENVELOPE>');
  assert.deepEqual([uneven.ok, /totals do not match/.test(uneven.message)], [false, true]);
});

test('the page asks over /web/tally, and only the OneNexa page may', async () => {
  const t = await pretendTally();
  const app = express();
  app.use('/web/tally', express.json({ limit: '30mb' }));
  app.use(express.json());
  let allowed = true;
  tally.mount(app, { fromWebApp: (req, res) => { if (!allowed) res.status(403).json({ ok: false }); return allowed; } });
  const srv = await new Promise((r) => { const s = app.listen(0, '127.0.0.1', () => r(s)); });
  const call = async (p, b) => { const r = await fetch(`http://127.0.0.1:${srv.address().port}/web/tally/${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }); return [r.status, await r.json()]; };
  assert.equal((await call('status', { port: t.port }))[1].running, true);
  const [, n] = await call('names', { company: 'Sample Books', port: t.port });
  assert.match(n.xml, /^<ENVELOPE>[\s\S]*<LEDGER NAME="Lotus \(Surat\)"/);
  const big = { ...voucher('9'), label: 'x'.repeat(400000) };                     // more than the usual 100 KB
  assert.equal((await call('send', { batch: 'b9', company: 'Sample Books', port: t.port, vouchers: [big] }))[1].answers[0].ok, true);
  assert.equal((await call('status', { host: 'example.com' }))[0], 400);
  allowed = false;
  assert.equal((await call('status', {}))[0], 403);
  await new Promise((r) => { srv.close(r); });
  await t.stop();
});
