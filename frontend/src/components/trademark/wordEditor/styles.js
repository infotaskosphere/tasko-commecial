// The Styles gallery of the Word-style editor. Block styles change the whole paragraph, character styles the selected words.
// Every style is written as plain inline CSS, so Word and PDF get exactly what the page shows.

export const BLOCK_STYLES = [
  { id: 'normal', label: 'Normal', mark: '¶', css: { fontSize: '', fontWeight: '', fontStyle: '', color: '', letterSpacing: '', margin: '0 0 8pt', lineHeight: '1.15', textTransform: '' }, chip: { fontSize: 12 } },
  { id: 'nospace', label: 'No Spacing', mark: '¶', css: { fontSize: '', fontWeight: '', fontStyle: '', color: '', letterSpacing: '', margin: '0', lineHeight: '1', textTransform: '' }, chip: { fontSize: 12 } },
  { id: 'h1', label: 'Heading 1', css: { fontSize: '16pt', fontWeight: '', fontStyle: '', color: '#2F5496', letterSpacing: '', margin: '12pt 0 0', lineHeight: '1.15' }, chip: { fontSize: 16, color: '#2F5496' } },
  { id: 'h2', label: 'Heading 2', css: { fontSize: '13pt', fontWeight: '', fontStyle: '', color: '#2F5496', letterSpacing: '', margin: '2pt 0 0', lineHeight: '1.15' }, chip: { fontSize: 13, color: '#2F5496' } },
  { id: 'title', label: 'Title', css: { fontSize: '28pt', fontWeight: '', fontStyle: '', color: '', letterSpacing: '-0.5pt', margin: '0 0 4pt', lineHeight: '1' }, chip: { fontSize: 24 } },
  { id: 'subtitle', label: 'Subtitle', css: { fontSize: '11pt', fontWeight: '', fontStyle: '', color: '#5A5A5A', letterSpacing: '0.75pt', margin: '0 0 8pt', lineHeight: '1.15' }, chip: { fontSize: 12, color: '#5A5A5A', letterSpacing: 1 } },
];

export const CHAR_STYLES = [
  { id: 'subtle', label: 'Subtle Em…', title: 'Subtle Emphasis', css: 'font-style:italic;color:#404040', chip: { fontStyle: 'italic', color: '#404040' } },
  { id: 'emphasis', label: 'Emphasis', title: 'Emphasis', css: 'font-style:italic', chip: { fontStyle: 'italic' } },
  { id: 'intense', label: 'Intense E…', title: 'Intense Emphasis', css: 'font-style:italic;color:#4472C4', chip: { fontStyle: 'italic', color: '#4472C4' } },
  { id: 'strong', label: 'Strong', title: 'Strong', css: 'font-weight:bold', chip: { fontWeight: 'bold' } },
];

export const CASES = [
  { id: 'sentence', label: 'Sentence case.' },
  { id: 'lower', label: 'lowercase' },
  { id: 'upper', label: 'UPPERCASE' },
  { id: 'title', label: 'Capitalize Each Word' },
  { id: 'toggle', label: 'tOGGLE cASE' },
];

export function applyCase(text, mode) {
  switch (mode) {
    case 'upper': return text.toUpperCase();
    case 'lower': return text.toLowerCase();
    case 'title': return text.toLowerCase().replace(/(^|[\s(“"'-])([a-z\u00C0-\u024F])/g, (_m, a, b) => a + b.toUpperCase());
    case 'sentence': return text.toLowerCase().replace(/(^|[.!?]\s+)([a-z\u00C0-\u024F])/g, (_m, a, b) => a + b.toUpperCase()).replace(/^([^A-Za-z\u00C0-\u024F]*)([a-z])/, (_m, a, b) => a + b.toUpperCase());
    case 'toggle': return [...text].map((c) => (c === c.toUpperCase() ? c.toLowerCase() : c.toUpperCase())).join('');
    default: return text;
  }
}

export const LINE_SPACINGS = [1, 1.15, 1.5, 2, 2.5, 3];

export const PAPERS = {
  A4: { w: 794, h: 1123, label: 'A4 (21 × 29.7 cm)' },
  Letter: { w: 816, h: 1056, label: 'Letter (8.5 × 11 in)' },
  Legal: { w: 816, h: 1344, label: 'Legal (8.5 × 14 in)' },
};
export const MARGINS = {
  normal: { x: 96, y: 96, label: 'Normal — 2.54 cm' },
  moderate: { x: 72, y: 96, label: 'Moderate — 1.91 cm sides' },
  narrow: { x: 48, y: 48, label: 'Narrow — 1.27 cm' },
  wide: { x: 192, y: 96, label: 'Wide — 5.08 cm sides' },
  form: { x: 46, y: 28, label: 'MCA form' },
};
