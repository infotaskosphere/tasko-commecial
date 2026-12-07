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
