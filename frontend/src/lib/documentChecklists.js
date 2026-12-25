// documentChecklists.js — the standard Document Checklists (LeadSense > Document Checklist).
//
// The documents a client has to share for each service, taken from the firm's own checklist PDFs (only the document
// lists: no letterheads or footers; the page draws those from the company's invoice / quotation design).
// Each checklist: sections -> items. An item can carry a note (shown beside it), `options` (the choices, with `pick`
// saying how many are needed) and `optional`.
//
// These are the STANDARD lists and are never changed. A firm's edits (and the checklists it adds) are saved on the
// server, one small document per firm (backend/document_checklists.py), and merged over these by mergeChecklists().

export const CHECKLIST_CATEGORIES = ['Registrations', 'Tax', 'Trust & NGO', 'Licences & IP'];


const I = (text, extra = {}) => ({ text, ...extra });

export const STANDARD_CHECKLISTS = [
  {
    id: 'company-formation', name: 'Private Limited Company, LLP & Section 8 formation', short: 'Company / LLP / Section 8',
    category: 'Registrations',
    sections: [
      { title: 'Details of the company (WOS, company under incorporation)', items: [
        I('Authorised capital'), I('Paid-up capital'), I('Per share value (share price)'), I('Number of shareholders'),
        I('Registered office address'), I('Email ID of the company'), I('Mobile number of the company'),
        I('Copy of utility bill for the place of business', { note: 'Not older than 2 months' }),
      ] },
      { title: 'Documents required for each Director & Shareholder', items: [
        I('Proof of identity', { note: 'Self-attested driving licence, voter ID or passport' }),
        I('Proof of residential address', { note: 'Bank statement not older than 2 months' }),
        I('PAN & Aadhaar'), I('Passport-size photo'), I('Email ID'), I('Phone number'),
        I('Educational qualification'), I('Occupation'), I('Duration of stay at present address'),
      ] },
      { title: 'Other details of the company', items: [
        I('Suggested names for the company', { note: '2 names, in priority order' }), I('Address (place of business)'),
      ] },
    ],
  },
  {
    id: 'trademark', name: 'Trademark registration', short: 'Trademark', category: 'Licences & IP',
    sections: [{ title: '', items: [
      I('Aadhaar card of partners / directors'), I('PAN card of firm / company / directors'), I('Email'), I('Mobile'),
      I('Logo', { optional: true, note: 'If any' }), I('Date of commencement of business'),
      I('A few bills from the date of commencement', { optional: true, note: 'If any' }), I('Office address'), I('Passport-size photo'),
      I('MSME certificate', { note: 'In case of partnership, private limited company or LLP' }),
    ] }],
  },
  {
    id: 'gst-registration', name: 'GST registration', short: 'GST registration', category: 'Tax',
    sections: [{ title: '', items: [
      I('Photograph of the applicant'),
      I('Photograph of the office premises', { note: 'Entrance, staff sitting, boss cabin' }),
      I('ID proof', { pick: 'Any two', options: ['PAN card (compulsory)', 'Aadhaar card', 'Election card', 'Passport'] }),
      I('Constitution document', { options: [
        'Proprietor: Shop Act registration / intimation',
        'Partnership firm: partnership deed (certificate of incorporation in case of LLP)',
        'Company (Private Ltd / OPC / Public company): certificate of incorporation'] }),
      I('Proof of principal place of business', { options: [
        'Owned: property tax paid receipt, light bill, sale deed or Index II (any one)',
        'Rented: rent agreement (notarised) and light bill'] }),
      I('Bank account of the business', { pick: 'Any one', options: ['Cancelled cheque', 'Copy of bank statement', 'First page of passbook'] }),
      I('Address proof of residence', { pick: 'Any one', options: ['Light bill', 'Telephone bill', 'Property tax paid receipt'] }),
    ] }],
  },
  {
    id: 'rof', name: 'Register of Firms (ROF), partnership firm', short: 'Register of Firms (ROF)', category: 'Registrations',
    sections: [{ title: '', items: [
      I('Partnership deed', { note: 'Notarised original, setting out the terms and conditions of the partnership' }),
      I('Identification and address proof', { options: [
        'Partners: PAN cards, Aadhaar cards and passport-size photos of all partners',
        'Firm: PAN card of the partnership firm',
        'Address proof: utility bill (electricity, water etc.), rent agreement if the premises are rented, or any other document proving the firm\u2019s business address'] }),
      I('Cancelled cheque of the partnership firm'),
      I('If the premises are rented', { optional: true, note: 'A notarised rent agreement and a No Objection Certificate (NOC) from the owner may be required' }),
    ] }],
  },
  {
    id: 'udyam', name: 'Udyam (MSME) registration', short: 'Udyam registration', category: 'Registrations',
    sections: [{ title: '', items: [
      I('Copy of the Aadhaar card', { note: 'Individual / Proprietor / Partners / Directors, duly linked with an active mobile number' }),
      I('Copy of the PAN card', { note: 'Individual / Proprietor / Partners / Directors (linked with Aadhaar)' }),
      I('MSME certification', { note: 'If already registered' }),
      I('PAN card', { note: 'Of the company' }), I('GST number', { note: 'Of the company' }),
      I('Contact information of the company', { note: 'Phone number, email ID etc.' }),
      I('Details of the bank account', { note: 'Of the company or the individual; either savings or current account' }),
      I('ITR statements', { note: 'Including losses and profits' }),
      I('Information on the units of the company', { note: 'Whether the company registration and the name of its units are the same or different. If different, details to be included' }),
      I('Category of the individual', { note: 'SC, ST, OBC etc.' }),
      I('Specify the disability', { optional: true, note: 'If there is any' }),
      I('Information on the desired status', { note: 'Manufacturing unit, service provider or both' }),
      I('Information on employees', { note: 'Number, details on their gender etc.' }),
      I('Information on the willingness to participate', { note: 'In the GeM portal' }),
    ] }],
  },
  {
    id: 'startup-india', name: 'Startup India registration (DPIIT recognition)', short: 'Startup India (DPIIT)', category: 'Registrations',
    sections: [
      { title: 'Business entity documents', items: [
        I('Certificate of incorporation / registration', { options: [
          'Private Limited Company: certificate from the Ministry of Corporate Affairs (MCA)',
          'LLP: certificate from MCA',
          'Partnership firm: registration certificate from the Registrar of Firms'] }),
        I('PAN card of the entity'),
      ] },
      { title: 'Details of the authorised representative', items: [
        I('PAN card and Aadhaar card of the Director / Partner / authorised person'),
        I('Contact number and email ID', { note: 'For OTP and communication' }),
      ] },
      { title: 'Business information', items: [
        I('Brief write-up on the business idea / innovation', { note: 'The problem being solved, uniqueness, solution offered and market potential' }),
        I('Proof of concept', { optional: true, pick: 'Any one', note: 'If available, not mandatory', options: [
          'Pitch deck / presentation', 'Website or app links', 'Patent / trademark details (if any)', 'Video or demo link',
          'Product sample / MVP screenshots', 'Tech documentation / white paper'] }),
      ] },
      { title: 'Supporting documents', items: [
        I('MOA and AOA', { note: 'For a company' }), I('Partnership deed', { note: 'For a partnership firm' }), I('LLP agreement', { note: 'For an LLP' }),
      ] },
      { title: 'Additional (optional but recommended)', items: [
        I('Startup pitch deck or business plan', { optional: true }), I('Funding proof', { optional: true, note: 'If already raised' }),
        I('Income tax return / financials', { optional: true, note: 'If applicable' }),
        I('Letter of recommendation', { optional: true, note: 'From an incubator, industry association or angel investor / VC. Earlier mandatory, now mostly waived for online self-certification' }),
      ] },
      { title: 'Website / social media presence (optional but useful)', items: [
        I('Company website or product page', { optional: true }), I('LinkedIn / Instagram / YouTube handles', { optional: true, note: 'If relevant' }),
      ] },
    ],
    notes: ['DPIIT recognition is issued within 2 to 7 working days after the application.',
      'Once approved the startup gets the Startup India recognition certificate, tax exemptions (Sec 80-IAC, Sec 56 Angel Tax) and access to government tenders, funding and incubators.'],
  },
  {
    id: 'gem', name: 'GeM registration (Private Limited company)', short: 'GeM registration', category: 'Registrations',
    sections: [
      { title: 'Company documents', items: [
        I('Certificate of incorporation (COI)', { note: 'Issued by MCA' }), I('PAN card of the company'), I('Memorandum & Articles of Association (MOA & AOA)'),
        I('Company GST registration certificate', { optional: true, note: 'Optional, but mandatory for sellers dealing in taxable goods / services' }),
      ] },
      { title: 'Authorised person\u2019s documents', items: [
        I('Aadhaar card of the authorised signatory'), I('PAN card of the authorised signatory'),
        I('Mobile number and email ID linked with Aadhaar', { note: 'For OTP verification' }),
      ] },
      { title: 'Bank details', items: [
        I('Cancelled cheque or bank statement', { pick: 'Any one', options: ['Cancelled cheque with the company\u2019s name printed', 'Recent bank statement showing the company name and account number'] }),
      ] },
      { title: 'Tax & compliance', items: [
        I('Income tax return (ITR) acknowledgement', { optional: true, note: 'Preferably last 1 to 2 years. Optional, but helps in verification' }),
        I('MSME / Udyam certificate', { optional: true, note: 'If applicable. Helps in availing MSE benefits' }),
      ] },
      { title: 'Business details', items: [
        I('Product / service catalogue with a clear description'), I('Price list', { optional: true, note: 'Optional, but advisable' }),
        I('Past experience / work orders / invoices', { optional: true, note: 'If available. To qualify for bidding in certain categories' }),
      ] },
      { title: 'Digital Signature Certificate (DSC)', items: [
        I('Class 3 DSC of the authorised signatory', { optional: true, note: 'Optional, but may be required for bidding' }),
      ] },
      { title: 'Company logo & product images', items: [
        I('High-quality images for product listings', { note: 'JPEG / PNG, maximum 2 MB per image' }),
      ] },
      { title: 'Other registrations (if applicable)', items: [
        I('ISO certificate', { optional: true }), I('FSSAI licence', { optional: true, note: 'For food-related sellers' }),
        I('Trade licence / Shop & Establishment certificate', { optional: true }), I('Import-Export Code (IEC)', { optional: true, note: 'For import-export sellers' }),
      ] },
    ],
    notes: ['All documents should be in PDF / JPEG format and clear / properly scanned.',
      'The mobile number and email must be unique and not used for another GeM account.',
      'Registration is free, but only authorised personnel can represent the company.'],
  },
  {
    id: 'gift-city', name: 'GIFT City (IFSC) unit set-up, documents with Form F', short: 'GIFT City unit set-up', category: 'Registrations',
    sections: [{ title: 'Annexures to Form F (application to the Office of the Development Commissioner)', items: [
      I('Provisional Letter of Allotment (PLOA)', { note: 'Issued after the office space agreement with the SEZ developer' }),
      I('Detailed project report'), I('Entity ID documents'), I('Board resolution'),
      I('Certificate of incorporation'), I('Financial statements'),
    ] }],
  },
  {
    id: '12a-80g', name: '12A & 80G registration (NGO / Trust)', short: '12A & 80G registration', category: 'Trust & NGO',
    sections: [{ title: '', items: [
      I('Copy of the PAN card of the registered applicant NGO'), I('Certificate of incorporation of the NGO'),
      I('Trust deed (in case of a Trust) or MOA & AOA of the company', { note: 'MOA & AOA in case of a Society / Section 8 company' }),
      I('Complete list of welfare activities'), I('Photos of welfare activities'),
      I('List of trustees, or directors in case of a Section 8 company'), I('Email ID and mobile numbers of the trustees'),
      I('Email ID and mobile number of the company'), I('Address proof of the business', { note: 'Light bill or rent agreement' }),
    ] }],
  },
  {
    id: 'trust-audit', name: 'Audit of a trust', short: 'Audit of a trust', category: 'Trust & NGO',
    sections: [{ title: '', items: [
      I('Bank statement for the financial year'), I('Trust deed'), I('KYC documents of the trustees'), I('12A certificate'), I('80G certificate'),
      I('PAN card'), I('Previous year audit report'), I('Income Tax portal login', { note: 'ID and password' }),
      I('Digital signature of the trustee registered on the portal'), I('Statements of income and all accounts of expenditure'),
      I('Balance sheet of the trust'), I('All reports of payments and receipts'), I('Business reports along with proof of profit and loss'),
      I('List of the top 10 donors'),
    ] }],
  },
  {
    id: 'drug-licence', name: 'Drug licence', short: 'Drug licence', category: 'Licences & IP',
    sections: [
      { title: 'For both', items: [I('Mobile number'), I('Email ID')] },
      { title: 'In case of Distributorship', items: [
        I('Aadhaar card'), I('PAN card'), I('Rent agreement'), I('Photo'),
        I('Photos of the place of business', { note: 'Minimum area 130 sq ft, minimum height 8.5 ft' }), I('Experience certificate'),
      ] },
      { title: 'In case of Pharmacy', items: [
        I('Aadhaar card'), I('PAN card'), I('Rent agreement'), I('Photo'),
        I('Photos of the place of business', { note: 'Minimum area 130 sq ft, minimum height 8.5 ft' }),
        I('Name of the person handling operations, with his / her degree'),
      ] },
    ],
  },
];

export const DEFAULT_NOTE = 'Kindly share clear scans or photos of the documents listed above. Items marked Optional are needed only if they apply to you.';

const clean = (v) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim();

/** Number of documents in a checklist. */
export function countDocuments(cl) {
  return ((cl && cl.sections) || []).reduce((n, s) => n + ((s && s.items) || []).length, 0);
}

/** A deep copy that can be edited without touching the standard list. */
export function cloneChecklist(cl) {
  return JSON.parse(JSON.stringify(cl || {}));
}

/**
 * The standard checklists with the firm's saved versions laid over them.
 * `saved` is what GET /api/document-checklists returns. Each result has
 * { ...checklist, edited: true } when the firm changed a standard one and { custom: true } when the firm added it.
 */
export function mergeChecklists(saved) {
  const byId = new Map((saved || []).filter((c) => c && c.id).map((c) => [c.id, c]));
  const out = STANDARD_CHECKLISTS.map((std) => (byId.has(std.id) ? { ...byId.get(std.id), edited: true } : std));
  (saved || []).forEach((c) => {
    if (c && c.id && !STANDARD_CHECKLISTS.some((s) => s.id === c.id)) out.push({ ...c, custom: true });
  });
  return out;
}

export function standardChecklist(id) {
  return STANDARD_CHECKLISTS.find((c) => c.id === id) || null;
}

/** All the categories in use, standard ones first. */
export function categoriesOf(list) {
  const extra = [];
  (list || []).forEach((c) => { if (c.category && !CHECKLIST_CATEGORIES.includes(c.category) && !extra.includes(c.category)) extra.push(c.category); });
  return [...CHECKLIST_CATEGORIES, ...extra];
}

let counter = 0;
/** A new id for a checklist the firm adds. */
export function newChecklistId(name) {
  const slug = clean(name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30) || 'checklist';
  counter += 1;
  return `custom-${slug}-${Date.now().toString(36).slice(-4)}${counter}`.slice(0, 60);
}

export function blankChecklist() {
  return {
    id: '', name: '', short: '', category: 'Registrations', custom: true,
    sections: [{ title: '', items: [{ text: '' }] }],
  };
}

/** What is sent to the server: only the fields it stores. */
export function toSavePayload(cl) {
  return {
    name: clean(cl.name), short: clean(cl.short), category: clean(cl.category),
    sections: (cl.sections || []).map((s) => ({
      title: clean(s.title),
      items: (s.items || []).map((it) => ({
        text: clean(it.text), note: clean(it.note), optional: !!it.optional,
        pick: clean(it.pick), options: (it.options || []).map(clean).filter(Boolean),
      })).filter((it) => it.text),
    })).filter((s) => s.items.length),
    notes: (cl.notes || []).map(clean).filter(Boolean),
    note: clean(cl.note),
    custom: !!cl.custom,
  };
}

/** The same checklist with the same content? (used to tell a real edit from an untouched copy) */
export function sameContent(a, b) {
  return JSON.stringify(toSavePayload(a)) === JSON.stringify(toSavePayload(b));
}

/** The document list as plain text for a WhatsApp message or "Copy text". */
export function checklistLines(cl) {
  const lines = [];
  let n = 0;
  ((cl && cl.sections) || []).forEach((s) => {
    if (clean(s.title)) lines.push(`*${clean(s.title)}*`);
    (s.items || []).forEach((it) => {
      n += 1;
      let line = `${n}. ${clean(it.text)}`;
      if (clean(it.pick) && it.options && it.options.length) line += ` (${clean(it.pick).toLowerCase()})`;
      if (it.optional) line += ' (optional)';
      if (clean(it.note)) line += ` - ${clean(it.note)}`;
      lines.push(line);
      (it.options || []).map(clean).filter(Boolean).forEach((o) => lines.push(`    - ${o}`));
    });
  });
  return lines;
}

export function checklistMessage(cl, { client, firm } = {}) {
  const who = clean(client);
  return [
    who ? `Hello ${who},` : 'Hello,',
    '',
    `For ${clean(cl.short || cl.name)}, please share these documents:`,
    ...checklistLines(cl),
    '',
    'The checklist is attached as a PDF.',
    '',
    'Thank you,',
    clean(firm) || '',
  ].join('\n').replace(/\n+$/, '');
}

let keyCounter = 0;
const newKey = () => `k${Date.now().toString(36)}${(keyCounter += 1)}`;

/** An editable copy: every group and document gets a key so the inputs keep focus while typing, moving and deleting. */
export function withKeys(cl) {
  const copy = cloneChecklist(cl);
  copy.sections = (copy.sections || []).map((s) => ({
    ...s, _k: newKey(), items: (s.items || []).map((it) => ({ ...it, _k: newKey(), options: [...(it.options || [])] })),
  }));
  if (!copy.sections.length) copy.sections = [{ _k: newKey(), title: '', items: [] }];
  copy.notes = [...(copy.notes || [])];
  return copy;
}

export const blankItem = () => ({ _k: newKey(), text: '' });
export const blankSection = () => ({ _k: newKey(), title: '', items: [blankItem()] });

/** What stops a checklist being saved ('' when it can be). */
export function checklistProblem(cl) {
  if (!clean(cl && cl.name)) return 'Give the checklist a name.';
  if (countDocuments(toSavePayload(cl)) === 0) return 'Add at least one document.';
  return '';
}
