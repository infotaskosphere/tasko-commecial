// Fonts for the Trademark Document editor.
// The Word file keeps whatever font name is chosen (Word shows it when the computer has it). The list below is the
// usual Word set; "Load every font on this computer" adds the rest through the browser's local-font permission.

export const FONT_GROUPS = [
  { label: 'Serif', kind: 'serif', fonts: ['Cambria', 'Times New Roman', 'Georgia', 'Garamond', 'Book Antiqua', 'Bookman Old Style', 'Palatino Linotype', 'Constantia', 'Century Schoolbook', 'Baskerville Old Face', 'Calisto MT', 'Rockwell', 'Perpetua', 'Sylfaen'] },
  { label: 'Sans-serif', kind: 'sans', fonts: ['Calibri', 'Arial', 'Arial Narrow', 'Segoe UI', 'Verdana', 'Tahoma', 'Trebuchet MS', 'Century Gothic', 'Candara', 'Corbel', 'Franklin Gothic Medium', 'Gill Sans MT', 'Lucida Sans', 'Helvetica', 'Impact', 'Comic Sans MS'] },
  { label: 'Fixed width', kind: 'mono', fonts: ['Courier New', 'Consolas', 'Lucida Console'] },
  { label: 'Hindi / Gujarati', kind: 'sans', fonts: ['Mangal', 'Kokila', 'Aparajita', 'Utsaah', 'Nirmala UI', 'Shruti', 'Noto Sans Gujarati', 'Noto Sans Devanagari'] },
];

export const COMMON_FONTS = FONT_GROUPS.flatMap((g) => g.fonts);
const KIND = Object.fromEntries(FONT_GROUPS.flatMap((g) => g.fonts.map((f) => [f, g.kind])));
const FALLBACK = {
  serif: 'Caladea, "Times New Roman", Georgia, serif',
  sans: 'Carlito, Arial, Helvetica, sans-serif',
  mono: '"Courier New", Consolas, monospace',
};

const SERIF_HINT = /(serif(?!.*sans)|times|georgia|garamond|palatino|bookman|cambria|century schoolbook|baskerville|didot|minion|caladea)/i;
const MONO_HINT = /(mono|courier|consolas|code|console|typewriter)/i;

export function kindOf(name) {
  if (KIND[name]) return KIND[name];
  if (MONO_HINT.test(name)) return 'mono';
  if (SERIF_HINT.test(name)) return 'serif';
  return 'sans';
}

const q = (name) => (/^[A-Za-z0-9_-]+$/.test(name) ? name : `"${name}"`);

/** CSS font-family for a chosen font: the font itself, then a look-alike, so the page still reads well where it is missing. */
export function stackFor(name) {
  return `${q(name)}, ${FALLBACK[kindOf(name)]}`;
}

export const SIZES = [8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72];

/** First font name of a computed font-family, without quotes. */
export function firstFamily(css) {
  return String(css || '').split(',')[0].replace(/["']/g, '').trim();
}

/** Every font installed on this computer (Chromium / Edge / the desktop app). Resolves to [] when the browser cannot. */
export async function loadLocalFonts() {
  if (typeof window === 'undefined' || typeof window.queryLocalFonts !== 'function') return null;
  const list = await window.queryLocalFonts();
  return [...new Set(list.map((f) => f.family))].sort((a, b) => a.localeCompare(b));
}
