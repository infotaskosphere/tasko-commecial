// The bullet and number styles offered next to Bullets / Numbering (the "library" of Word's list buttons).
// The ids are CSS list-style-type values; the ones starting with "tm-" are defined in LIST_CSS below, and the server
// (tm_doc_render.py) knows the same ids, so what is on the page is what ends up in the Word / PDF file.

export const NUMBER_FORMATS = [
  { id: 'decimal', label: '1.  2.  3.', sample: ['1.', '2.', '3.'] },
  { id: 'tm-paren', label: '1)  2)  3)', sample: ['1)', '2)', '3)'] },
  { id: 'tm-both', label: '(1)  (2)  (3)', sample: ['(1)', '(2)', '(3)'] },
  { id: 'lower-alpha', label: 'a.  b.  c.', sample: ['a.', 'b.', 'c.'] },
  { id: 'tm-alpha-paren', label: 'a)  b)  c)', sample: ['a)', 'b)', 'c)'] },
  { id: 'tm-alpha-both', label: '(a)  (b)  (c)', sample: ['(a)', '(b)', '(c)'] },
  { id: 'upper-alpha', label: 'A.  B.  C.', sample: ['A.', 'B.', 'C.'] },
  { id: 'lower-roman', label: 'i.  ii.  iii.', sample: ['i.', 'ii.', 'iii.'] },
  { id: 'upper-roman', label: 'I.  II.  III.', sample: ['I.', 'II.', 'III.'] },
];

export const BULLET_FORMATS = [
  { id: 'disc', label: 'Round bullet', sample: ['•', '•', '•'] },
  { id: 'circle', label: 'Hollow circle', sample: ['○', '○', '○'] },
  { id: 'square', label: 'Square', sample: ['■', '■', '■'] },
  { id: 'tm-dash', label: 'Dash', sample: ['–', '–', '–'] },
  { id: 'tm-arrow', label: 'Arrow', sample: ['→', '→', '→'] },
  { id: 'tm-check', label: 'Tick', sample: ['✓', '✓', '✓'] },
];

/** The numbers and bullets themselves. The app's base styles switch every list marker off, so they are put back here. */
export const LIST_CSS = `
@counter-style tm-paren{system:extends decimal;suffix:") "}
@counter-style tm-both{system:extends decimal;prefix:"(";suffix:") "}
@counter-style tm-alpha-paren{system:extends lower-alpha;suffix:") "}
@counter-style tm-alpha-both{system:extends lower-alpha;prefix:"(";suffix:") "}
@counter-style tm-dash{system:cyclic;symbols:"–";suffix:"  "}
@counter-style tm-arrow{system:cyclic;symbols:"→";suffix:"  "}
@counter-style tm-check{system:cyclic;symbols:"✓";suffix:"  "}
`;

/** Scope the marker rules to a parent selector ('.tm-page' on screen, '' when printing). */
export const markerCss = (scope = '') => {
  const s = scope ? `${scope} ` : '';
  return `${s}ol{list-style-type:decimal}${s}ul{list-style-type:disc}${s}ol ol{list-style-type:lower-alpha}${s}ul ul{list-style-type:circle}${s}li{display:list-item}`;
};

/** The format of the list the caret is in, as one of the ids above ('' when it is the plain default). */
export const listFormatOf = (el) => (el ? (el.style.listStyleType || '').trim() : '');
