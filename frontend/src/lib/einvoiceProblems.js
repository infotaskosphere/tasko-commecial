// E-invoice list: the kinds of problem people filter by (the server tags each document with problem_kinds),
// and the document types shown apart (credit / debit notes are not invoices).

export const PROBLEM_KINDS = [
  { id: 'hsn', label: 'HSN / SAC' },
  { id: 'buyer_address', label: 'Buyer address / pincode' },
  { id: 'buyer_gstin', label: 'Buyer GSTIN / place of supply' },
  { id: 'amounts', label: 'Rates / amounts' },
  { id: 'unit', label: 'Unit' },
  { id: 'date_number', label: 'Date / number' },
  { id: 'supplier', label: 'Supplier details' },
  { id: 'items', label: 'Items' },
  { id: 'portal', label: 'Portal error' },
  { id: 'other', label: 'Other' },
];

export const DOC_TYPES = [
  { id: 'INV', label: 'Invoices' },
  { id: 'CRN', label: 'Credit notes' },
  { id: 'DBN', label: 'Debit notes' },
];

// '' = everything, 'any' = any problem, 'none' = no problem, otherwise one kind
export function matchesProblem(doc, filter) {
  const kinds = doc?.problem_kinds || [];
  if (!filter) return true;
  if (filter === 'any') return kinds.length > 0;
  if (filter === 'none') return kinds.length === 0;
  return kinds.includes(filter);
}

export function problemCounts(docs) {
  const out = { any: 0, none: 0 };
  for (const d of docs || []) {
    const kinds = d?.problem_kinds || [];
    if (kinds.length) out.any += 1; else out.none += 1;
    for (const k of kinds) out[k] = (out[k] || 0) + 1;
  }
  return out;
}
