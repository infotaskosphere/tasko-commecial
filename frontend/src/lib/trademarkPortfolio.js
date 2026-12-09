// Small helpers for Trademark Sphere's portfolio screens (kept here so node tests can import them).

// Indian TM application numbers are 5–9 digits; pick them out of pasted text or an exported sheet.
export function extractApplicationNumbers(text) {
  const found = String(text || '').match(/\b\d{5,9}\b/g) || [];
  return [...new Set(found)];
}

// Colour for a status pill.
export function statusTone(status = '') {
  const v = String(status).toLowerCase();
  if (/regist/.test(v)) return 'green';
  if (/oppos|object/.test(v)) return 'amber';
  if (/refus|abandon|withdraw|remov/.test(v)) return 'red';
  if (/advert|accept|publish/.test(v)) return 'blue';
  return 'slate';
}

const APP_HEADER = /(application|appl?n?\.?)\s*(no|number|#)|app\.?\s*no/i;
const isFormCode = (v) => /^(TM|MIS|SCH)[-A-Z0-9]*$/i.test(String(v || '').trim());
const digits = (v) => {
  const s = String(v ?? '').trim().replace(/\.0+$/, '');
  return /^\d{5,9}$/.test(s) ? s : '';
};

// Excel dates arrive as Date objects, serial numbers or text; the server wants YYYY-MM-DD or DD/MM/YYYY.
export function sheetDate(v) {
  if (v == null || v === '') return '';
  if (v instanceof Date && !Number.isNaN(v.getTime())) {
    const p = (n) => String(n).padStart(2, '0');
    return `${v.getFullYear()}-${p(v.getMonth() + 1)}-${p(v.getDate())}`;
  }
  if (typeof v === 'number' && v > 20000 && v < 80000) {
    // Excel day number → calendar date, worked out in UTC so the reader's time zone can't shift the day
    const d = new Date(Date.UTC(1899, 11, 30) + Math.round(v) * 86400000);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`;
  }
  const text = String(v).trim();
  const m = text.match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/); // Indian day-first dates: 12/11/2026
  if (m) return `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`;
  return text;
}

/**
 * Read application numbers (and whatever details the sheet carries) from spreadsheet rows (arrays of cells).
 *
 *  • IP India eFiling filing history (Sr | form TM-A/TM-R/MIS-R… | transaction no. | application no. | class |
 *    date | APPLICATION/Other Forms | related application | status): the transaction number is NOT an
 *    application number — take the application on TM-A rows (with class, date, status) plus the
 *    applications that later forms refer to.
 *  • A sheet with a header such as "Application No": that column (and Class / Status / Mark / Date if present).
 *  • Anything else: every 5–9 digit number.
 */
export function parseApplicationSheet(rows) {
  const data = (rows || []).filter((r) => Array.isArray(r) && r.some((c) => c != null && c !== ''));
  if (!data.length) return { kind: 'empty', numbers: [], details: [] };

  const efiling = data.filter((r) => isFormCode(r[1]) && digits(r[3]));
  if (efiling.length >= Math.max(3, data.length * 0.6)) {
    const details = new Map();
    const refs = new Map(); // related application no. -> { forms, reply_date }
    for (const r of efiling) {
      const kind = String(r[6] || '').trim().toUpperCase();
      const form = String(r[1]).trim().toUpperCase();
      if (form === 'TM-A' || kind === 'APPLICATION') {
        const no = digits(r[3]);
        details.set(no, {
          application_number: no,
          class_number: r[4] == null ? '' : String(r[4]).trim(),
          filing_date: sheetDate(r[5]),
          tm_status: r[8] == null ? '' : String(r[8]).trim(),
          relation: 'own',
        });
      }
      const ref = digits(r[7]);
      if (ref) {
        const cur = refs.get(ref) || { forms: [], reply_date: '' };
        if (!cur.forms.includes(form)) cur.forms.push(form);
        // MIS-R: reply to the examination report (Trade Marks Rules 2017, rule 33(4))
        const when = sheetDate(r[5]);
        if (form === 'MIS-R' && when > cur.reply_date) cur.reply_date = when;
        refs.set(ref, cur);
      }
    }
    // A number only other forms refer to is the agent's own (an older paper filing), unless a TM-O refers to it:
    // then it is someone else's mark in an opposition / rectification matter.
    for (const [no, ref] of refs) {
      const own = details.get(no);
      const row = own || { application_number: no, relation: ref.forms.includes('TM-O') ? 'opposition' : 'own' };
      row.ref_forms = ref.forms;
      if (ref.reply_date) { row.exam_reply_date = ref.reply_date; row.exam_reply_form = 'MIS-R'; }
      details.set(no, row);
    }
    return { kind: 'efiling-history', numbers: [...details.keys()], details: [...details.values()] };
  }

  const headerAt = data.slice(0, 10).findIndex((r) => r.some((c) => APP_HEADER.test(String(c || ''))));
  if (headerAt >= 0) {
    const head = data[headerAt].map((c) => String(c || '').toLowerCase());
    const col = (re) => head.findIndex((h) => re.test(h));
    const ci = { no: head.findIndex((h) => APP_HEADER.test(h)), cls: col(/class/), st: col(/status/), mark: [/word\s*mark|trade\s*mark|^\s*mark\s*(name)?\s*$/, /mark/, /^(brand|name)$/].map(col).find((i) => i >= 0) ?? -1,
      date: head.findIndex((h) => /date/.test(h) && !/exam|report|reply|hearing|renew|valid/.test(h)),
      exam: col(/exam.*(report|date)|report\s*date|fer/), reply: col(/reply/) };
    const details = new Map();
    for (const r of data.slice(headerAt + 1)) {
      const no = digits(r[ci.no]);
      if (!no) continue;
      const d = { application_number: no };
      if (ci.cls >= 0 && r[ci.cls] != null) d.class_number = String(r[ci.cls]).trim();
      if (ci.st >= 0 && r[ci.st] != null) d.tm_status = String(r[ci.st]).trim();
      if (ci.mark >= 0 && r[ci.mark] != null && ci.mark !== ci.no) d.word_mark = String(r[ci.mark]).trim();
      if (ci.date >= 0) d.filing_date = sheetDate(r[ci.date]);
      if (ci.exam >= 0 && r[ci.exam] != null && r[ci.exam] !== '') d.exam_report_date = sheetDate(r[ci.exam]);
      if (ci.reply >= 0 && r[ci.reply] != null && r[ci.reply] !== '') d.exam_reply_date = sheetDate(r[ci.reply]);
      details.set(no, d);
    }
    return { kind: 'header', numbers: [...details.keys()], details: [...details.values()] };
  }

  return { kind: 'loose', numbers: extractApplicationNumbers(data.map((r) => r.join(' ')).join('\n')), details: [] };
}
