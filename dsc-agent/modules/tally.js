'use strict';

/**
 * Tally on this computer (or on the office server): which companies are open, the ledger names of one of them, and
 * entries from Databridge put into it. The server side is backend/databridge_tally_send.py.
 *
 * Tally answers plain HTTP on port 9000 when "TallyPrime acts as" is set to Both (or Server). Only new things are ever
 * made: a piece that is not ACTION="Create" is refused, a ledger Tally already has is left as it is, and the company is
 * checked before every lot, because Tally would otherwise put entries into whichever company happens to be open.
 *
 * Vouchers go one at a time, so each has its own answer: made, refused with Tally's reason, or no answer. After "no answer"
 * sending stops: sending it again could enter it twice, so a person looks in Tally first.
 */

const http = require('http');

const DEFAULT = { host: '127.0.0.1', port: 9000 };
const ASK_MS = 8000;
const LIST_MS = 120000;                  // a company with many thousand ledgers
const MAKE_MS = 60000;
const MAX_ANSWER = 120 * 1024 * 1024;

const esc = (s) => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unesc = (s) => String(s || '')
  .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16) || 32)).replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d) || 32))
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, '&')
  .replace(/[\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').trim();
const key = (s) => unesc(esc(s)).toLowerCase();

/** Only this computer or one in the office network, never an address on the internet. */
function place(where = {}) {
  const host = String(where.host || DEFAULT.host).trim().toLowerCase();
  const port = Number(where.port || DEFAULT.port);
  const local = host === 'localhost' || /^127\.\d+\.\d+\.\d+$/.test(host) || /^10\.\d+\.\d+\.\d+$/.test(host)
    || /^192\.168\.\d+\.\d+$/.test(host) || /^172\.(1[6-9]|2\d|3[01])\.\d+\.\d+$/.test(host) || /^[a-z0-9][a-z0-9-]{0,62}$/.test(host);
  if (!local || /^\d+$/.test(host) || (/^[\d.]+$/.test(host) && !host.split('.').every((n) => Number(n) <= 255))) {
    throw new Error('Type the address of a computer in your own office, like 192.168.1.10.');
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('The Tally port is a number, normally 9000.');
  return { host: host === 'localhost' ? '127.0.0.1' : host, port };
}

/** Tally answers in UTF-8 or UTF-16, with or without saying so. */
function decode(buf) {
  if (buf.length > 1 && buf[0] === 0xff && buf[1] === 0xfe) return buf.toString('utf16le', 2);
  if (buf.length > 3 && buf[1] === 0 && buf[3] === 0) return buf.toString('utf16le');
  return buf.toString('utf8').replace(/^\uFEFF/, '');
}

class NotSent extends Error {}            // Tally was not reached: nothing happened there
class NoAnswer extends Error {}           // it was sent, but what Tally did with it is not known

function post(xml, where, ms = ASK_MS) {
  const at = place(where);
  const body = Buffer.from(xml, 'utf8');
  return new Promise((resolve, reject) => {
    let reached = false;
    const req = http.request({ ...at, method: 'POST', path: '/', agent: false, insecureHTTPParser: true,      // Tally's headers are not always by the book
      headers: { 'Content-Type': 'text/xml; charset=utf-8', 'Content-Length': body.length } }, (res) => {
      const parts = [];
      let size = 0;
      res.on('data', (c) => { size += c.length; if (size > MAX_ANSWER) req.destroy(new Error('too long')); else parts.push(c); });
      res.on('end', () => resolve(decode(Buffer.concat(parts))));
      res.on('error', () => reject(new NoAnswer('Tally stopped answering.')));
    });
    req.on('socket', (s) => { if (!s.connecting) reached = true; else s.once('connect', () => { reached = true; }); });
    req.setTimeout(ms, () => req.destroy(new Error('time')));
    req.on('error', () => reject(reached ? new NoAnswer('Tally did not answer in time.') : new NotSent('Tally is not open on this computer, or it does not accept connections.')));
    req.end(body);
  });
}

// ── asking Tally ─────────────────────────────────────────────────────────────

function question(id, type, fetchList, company) {
  return `<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Collection</TYPE><ID>${id}</ID></HEADER><BODY><DESC><STATICVARIABLES>`
    + `<SVEXPORTFORMAT>XML (Data Interchange)</SVEXPORTFORMAT>${company ? `<SVCURRENTCOMPANY>${esc(company)}</SVCURRENTCOMPANY>` : ''}</STATICVARIABLES><TDL><TDLMESSAGE>`
    + `<COLLECTION NAME="${id}" ISMODIFY="No"><TYPE>${type}</TYPE><FETCH>${fetchList}</FETCH></COLLECTION></TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>`;
}

const elements = (xml, tag) => String(xml).match(new RegExp(`<${tag}(?:\\s[^>]*)?>[\\s\\S]*?</${tag}>`, 'g')) || [];
const attrName = (el) => { const m = /^<[A-Z]+\s[^>]*?\bNAME="([^"]*)"/.exec(el); return m ? unesc(m[1]) : ''; };
const child = (el, tag) => { const m = new RegExp(`<${tag}(?:\\s[^>]*)?>([\\s\\S]*?)</${tag}>`).exec(el); return m ? unesc(m[1]) : ''; };

/** The companies open in Tally now. */
async function companies(where) {
  const xml = await post(question('OneNexaCompanies', 'Company', 'NAME, STARTINGFROM, BOOKSFROM'), where);
  const seen = new Map();
  for (const el of elements(xml, 'COMPANY')) {
    const name = attrName(el) || child(el, 'NAME');
    if (name && !seen.has(key(name))) seen.set(key(name), { name, from: child(el, 'BOOKSFROM') || child(el, 'STARTINGFROM') });
  }
  return [...seen.values()];
}

async function status(where) {
  const at = place(where);
  try {
    return { running: true, companies: await companies(where), ...at };
  } catch (e) {
    return { running: false, companies: [], message: e instanceof NoAnswer ? 'Something answers on this port, but it is not Tally, or Tally is busy.' : e.message, ...at };
  }
}

async function mustBeOpen(company, where) {
  const open = await companies(where);
  if (!open.some((c) => key(c.name) === key(company))) {
    throw new NotSent(open.length ? `The company "${company}" is not open in Tally. Open there now: ${open.map((c) => c.name).join(', ')}.` : 'No company is open in Tally. Open the company first.');
  }
}

/** One list from Tally. The longer question first; an older Tally that does not know all of it gets the short one. */
async function list(id, type, tag, full, short, company, where) {
  const named = (xml) => elements(xml, tag).filter((el) => attrName(el) || child(el, 'NAME'));
  const got = named(await post(question(id, type, full, company), where, LIST_MS));
  return got.length ? got : named(await post(question(id, type, short, company), where, LIST_MS));
}

const NO_LEDGERS = 'Tally did not give its list of ledgers. Close any message that is open in Tally, then try again.';

/** Groups, ledgers and stock items of a company as one XML text, for OneNexa to read. */
async function names(company, where) {
  await mustBeOpen(company, where);
  const parts = [];
  for (const [id, type, full, tag] of [['OneNexaGroups', 'Group', 'NAME, PARENT', 'GROUP'],
    ['OneNexaLedgers', 'Ledger', 'NAME, PARENT, PARTYGSTIN, LEDGSTREGDETAILS, GSTDUTYHEAD', 'LEDGER'], ['OneNexaItems', 'Stock Item', 'NAME, PARENT, BASEUNITS', 'STOCKITEM']]) {
    const got = await list(id, type, tag, full, 'NAME, PARENT', company, where);
    if (tag === 'LEDGER' && !got.length) throw new Error(NO_LEDGERS);          // every company has at least Cash
    parts.push(...got);
  }
  return `<ENVELOPE>${parts.join('\n')}</ENVELOPE>`;
}

const KINDS = { ledger: ['Ledger', 'LEDGER'], unit: ['Unit', 'UNIT'], item: ['Stock Item', 'STOCKITEM'] };

/** Every name and alias of one kind of master, in small letters. */
async function known(kind, company, where) {
  const [type, tag] = KINDS[kind];
  const got = await list(`OneNexa${tag}`, type, tag, 'NAME, LANGUAGENAME', 'NAME', company, where);
  if (kind === 'ledger' && !got.length) throw new NotSent(NO_LEDGERS);         // without the list a ledger could be made twice
  const out = new Set();
  for (const el of got) {
    out.add(key(attrName(el)));
    for (const m of el.matchAll(/<NAME(?:\s[^>]*)?>([\s\S]*?)<\/NAME>/g)) out.add(unesc(m[1]).toLowerCase());
  }
  out.delete('');
  return out;
}

// ── giving Tally something ───────────────────────────────────────────────────

function envelope(report, company, xml) {
  return `<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>${report}</REPORTNAME><STATICVARIABLES>`
    + `<SVCURRENTCOMPANY>${esc(company)}</SVCURRENTCOMPANY></STATICVARIABLES></REQUESTDESC><REQUESTDATA><TALLYMESSAGE xmlns:UDF="TallyUDF">${xml}</TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>`;
}

/** Only something new, one at a time, and nothing hidden behind it. */
function onlyCreates(xml, tags) {
  const text = String(xml || '').trim();
  const m = /^<([A-Z]+)(\s[^>]*)>/.exec(text);
  return !!m && tags.includes(m[1]) && /\sACTION="Create"/.test(m[2]) && text.endsWith(`</${m[1]}>`)
    && (text.match(/<[^>]*\bACTION\s*=/gi) || []).length === 1 && !/<(?:TALLYMESSAGE|ENVELOPE|TDL|HEADER|VOUCHER|LEDGER|UNIT|STOCKITEM)[\s>]/.test(text.slice(1));
}

/** Tally's answer in our words: { ok, message }. */
function readAnswer(text) {
  const n = (tag) => { const m = new RegExp(`<${tag}(?:\\s[^>]*)?>\\s*(\\d+)\\s*</${tag}>`).exec(text); return m ? Number(m[1]) : 0; };
  const errors = [...text.matchAll(/<(?:LINEERROR|ERRORMSG)(?:\s[^>]*)?>([\s\S]*?)<\/(?:LINEERROR|ERRORMSG)>/g)].map((m) => unesc(m[1])).filter(Boolean);
  const made = n('CREATED') + n('ALTERED') + n('COMBINED');
  if (made > 0 && !n('ERRORS') && !errors.length) return { ok: true, message: '' };
  if (/<STATUS>\s*0\s*<\/STATUS>/.test(text) && !errors.length && !made) {
    const said = unesc((/<DATA(?:\s[^>]*)?>([^<]+)</.exec(text) || [])[1]);
    return { ok: false, message: /DESC not found/i.test(said) ? 'Tally does not know a ledger or stock item used in this entry.' : said || 'Tally refused it without a reason.' };
  }
  if (!/<(?:CREATED|ERRORS|LINEERROR|RESPONSE|EXCEPTIONS)\b/.test(text)) return { ok: null, message: 'Tally gave an answer that could not be understood.' };
  const why = errors.join(' ') || (n('EXCEPTIONS') ? 'Tally kept this voucher under Exceptions. Open it there to see what is missing.' : '') || (n('IGNORED') ? 'Tally ignored it.' : '')
    || unesc((/<RESPONSE>([^<]+)<\/RESPONSE>/.exec(text) || [])[1]) || 'Tally refused it without a reason.';
  return { ok: false, message: why.slice(0, 400) };
}

const madeAlready = new Map();            // "batch:voucher" made since this computer was started: two open pages must not enter it twice
let busy = Promise.resolve();
const oneAtATime = (work) => { const turn = busy.then(work, work); busy = turn.catch(() => {}); return turn; };

async function sendMasters(company, list, where, out) {
  for (const kind of ['unit', 'ledger', 'item']) {
    const mine = list.filter((m) => m && m.kind === kind);
    if (!mine.length) continue;
    const have = await known(kind, company, where);
    for (const m of mine) {
      if (have.has(key(m.name))) { out.there += 1; out.names.push(m.name); continue; }
      if (!onlyCreates(m.xml, [KINDS[kind][1]])) { out.failed.push({ name: m.name, message: 'Not a new ledger, unit or stock item.' }); continue; }
      let a;
      try { a = readAnswer(await post(envelope('All Masters', company, m.xml), where, MAKE_MS)); } catch (e) {
        if (e instanceof NotSent) throw e;
        a = { ok: (await known(kind, company, where)).has(key(m.name)), message: e.message };     // a ledger can simply be looked up
      }
      if (a.ok) { out.made += 1; out.names.push(m.name); have.add(key(m.name)); } else out.failed.push({ name: m.name, message: a.message });
    }
  }
}

/**
 * { batch, company, masters: [{kind, name, xml}], vouchers: [{id, label, xml}], host, port } ->
 * { masters: {made, there, failed, names} | null, answers: [{id, label, ok, message}], stopped: '' | reason }
 */
function send(job) {
  return oneAtATime(async () => {
    const where = { host: job.host, port: job.port };
    const company = String(job.company || '').trim();
    if (!company) throw new Error('Choose the company that is open in Tally.');
    const answers = [];
    let masters = null;
    try {
      await mustBeOpen(company, where);
      if (Array.isArray(job.masters) && job.masters.length) {
        masters = { made: 0, there: 0, failed: [], names: [] };
        await sendMasters(company, job.masters, where, masters);
      }
      for (const v of Array.isArray(job.vouchers) ? job.vouchers : []) {
        const mark = `${job.batch}:${v.id}`;
        if (madeAlready.has(mark)) { answers.push({ id: v.id, label: v.label, ok: true, message: '' }); continue; }
        if (!onlyCreates(v.xml, ['VOUCHER'])) { answers.push({ id: v.id, label: v.label, ok: false, message: 'This is not a new voucher.' }); continue; }
        let a;
        try { a = readAnswer(await post(envelope('Vouchers', company, v.xml), where, MAKE_MS)); } catch (e) {
          if (e instanceof NotSent) throw e;
          a = { ok: null, message: e.message };
        }
        answers.push({ id: v.id, label: v.label, ...a });
        if (a.ok) { madeAlready.set(mark, 1); if (madeAlready.size > 50000) madeAlready.delete(madeAlready.keys().next().value); }
        if (a.ok === null) return { masters, answers, stopped: `Tally gave no clear answer for ${v.label || 'a voucher'}. Look in Tally whether it is there.` };
      }
      return { masters, answers, stopped: '' };
    } catch (e) {
      if (e instanceof NotSent || e instanceof NoAnswer) return { masters, answers, stopped: e.message };
      throw e;
    }
  });
}

/** /web/tally/...: called by the OneNexa page only (fromWebApp checks that). */
function mount(app, { fromWebApp }) {
  const route = (path, work) => app.post(path, async (req, res) => {
    if (!fromWebApp(req, res)) return;
    try { res.json({ ok: true, ...(await work(req.body || {})) }); } catch (e) { res.status(400).json({ ok: false, error: e.message }); }
  });
  route('/web/tally/status', (b) => status(b));
  route('/web/tally/names', async (b) => ({ company: b.company, xml: await names(String(b.company || ''), b) }));
  route('/web/tally/send', (b) => send(b));
}

module.exports = { mount, status, names, send, readAnswer, onlyCreates, place, decode };
