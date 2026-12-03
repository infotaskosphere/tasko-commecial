// Fonts for Website Studio text: the Microsoft Office fonts plus popular web fonts.
//
// Office fonts are installed on Windows/Mac machines with Office but not on every phone,
// so each Office font falls back to a free web font with the same look (several are
// metric-compatible: Carlito = Calibri, Caladea = Cambria, Arimo = Arial, Tinos = Times
// New Roman, Cousine = Courier New). Web fonts load from Google Fonts only when a page
// actually uses them.

const g = (family, weights = "400;700") => `${family.replace(/ /g, "+")}:ital,wght@0,${weights.split(";").join(";0,")};1,${weights.split(";").join(";1,")}`;

export const OFFICE_FONTS = [
  { name: "Aptos", stack: "Aptos, 'Segoe UI', Carlito, Calibri, sans-serif", google: g("Carlito") },
  { name: "Calibri", stack: "Calibri, Carlito, 'Segoe UI', sans-serif", google: g("Carlito") },
  { name: "Calibri Light", stack: "'Calibri Light', Calibri, Carlito, sans-serif", google: g("Carlito") },
  { name: "Cambria", stack: "Cambria, Caladea, Georgia, serif", google: g("Caladea") },
  { name: "Arial", stack: "Arial, Arimo, Helvetica, sans-serif", google: g("Arimo") },
  { name: "Arial Black", stack: "'Arial Black', 'Archivo Black', Arial, sans-serif", google: "Archivo+Black" },
  { name: "Arial Narrow", stack: "'Arial Narrow', 'Archivo Narrow', Arial, sans-serif", google: g("Archivo Narrow") },
  { name: "Times New Roman", stack: "'Times New Roman', Tinos, Times, serif", google: g("Tinos") },
  { name: "Georgia", stack: "Georgia, Gelasio, serif", google: g("Gelasio") },
  { name: "Garamond", stack: "Garamond, 'EB Garamond', 'Times New Roman', serif", google: g("EB Garamond") },
  { name: "Book Antiqua", stack: "'Book Antiqua', 'Palatino Linotype', Palatino, 'Libre Baskerville', serif", google: g("Libre Baskerville") },
  { name: "Palatino Linotype", stack: "'Palatino Linotype', Palatino, 'Libre Baskerville', serif", google: g("Libre Baskerville") },
  { name: "Bookman Old Style", stack: "'Bookman Old Style', Bookman, 'Libre Baskerville', serif", google: g("Libre Baskerville") },
  { name: "Century Gothic", stack: "'Century Gothic', 'Questrial', 'Avant Garde', sans-serif", google: "Questrial" },
  { name: "Century Schoolbook", stack: "'Century Schoolbook', 'Old Standard TT', serif", google: g("Old Standard TT") },
  { name: "Segoe UI", stack: "'Segoe UI', 'Open Sans', Tahoma, sans-serif", google: g("Open Sans") },
  { name: "Tahoma", stack: "Tahoma, Verdana, 'PT Sans', sans-serif", google: g("PT Sans") },
  { name: "Verdana", stack: "Verdana, 'DejaVu Sans', 'PT Sans', sans-serif", google: g("PT Sans") },
  { name: "Trebuchet MS", stack: "'Trebuchet MS', 'Fira Sans', sans-serif", google: g("Fira Sans") },
  { name: "Franklin Gothic", stack: "'Franklin Gothic Medium', 'Franklin Gothic', 'Libre Franklin', sans-serif", google: g("Libre Franklin") },
  { name: "Gill Sans MT", stack: "'Gill Sans MT', 'Gill Sans', 'Cabin', sans-serif", google: g("Cabin") },
  { name: "Lucida Sans", stack: "'Lucida Sans Unicode', 'Lucida Sans', 'Lucida Grande', 'PT Sans', sans-serif", google: g("PT Sans") },
  { name: "Candara", stack: "Candara, 'Nunito Sans', sans-serif", google: g("Nunito Sans") },
  { name: "Constantia", stack: "Constantia, 'Crimson Text', Georgia, serif", google: g("Crimson Text") },
  { name: "Corbel", stack: "Corbel, 'Source Sans 3', sans-serif", google: g("Source Sans 3") },
  { name: "Rockwell", stack: "Rockwell, 'Roboto Slab', serif", google: "Roboto+Slab:wght@400;700" },
  { name: "Impact", stack: "Impact, 'Anton', 'Arial Black', sans-serif", google: "Anton" },
  { name: "Consolas", stack: "Consolas, 'Inconsolata', 'Courier New', monospace", google: "Inconsolata:wght@400;700" },
  { name: "Courier New", stack: "'Courier New', Cousine, Courier, monospace", google: g("Cousine") },
  { name: "Comic Sans MS", stack: "'Comic Sans MS', 'Comic Neue', cursive", google: g("Comic Neue") },
  { name: "Brush Script MT", stack: "'Brush Script MT', 'Dancing Script', cursive", google: "Dancing+Script:wght@400;700" },
  { name: "Lucida Handwriting", stack: "'Lucida Handwriting', 'Caveat', cursive", google: "Caveat:wght@400;700" },
];

export const WEB_FONTS = [
  { name: "Plus Jakarta Sans", stack: "'Plus Jakarta Sans', sans-serif", google: g("Plus Jakarta Sans", "400;600;800") },
  { name: "Inter", stack: "Inter, sans-serif", google: "Inter:wght@400;600;800" },
  { name: "Poppins", stack: "Poppins, sans-serif", google: g("Poppins", "400;600;800") },
  { name: "Montserrat", stack: "Montserrat, sans-serif", google: g("Montserrat", "400;600;800") },
  { name: "Roboto", stack: "Roboto, sans-serif", google: g("Roboto", "400;700;900") },
  { name: "Open Sans", stack: "'Open Sans', sans-serif", google: g("Open Sans", "400;600;800") },
  { name: "Lato", stack: "Lato, sans-serif", google: g("Lato", "400;700;900") },
  { name: "Raleway", stack: "Raleway, sans-serif", google: g("Raleway", "400;600;800") },
  { name: "Outfit", stack: "Outfit, sans-serif", google: "Outfit:wght@400;600;800" },
  { name: "Playfair Display", stack: "'Playfair Display', serif", google: g("Playfair Display", "400;700;900") },
  { name: "Merriweather", stack: "Merriweather, serif", google: g("Merriweather", "400;700;900") },
  { name: "Lora", stack: "Lora, serif", google: g("Lora", "400;700") },
  { name: "Oswald", stack: "Oswald, sans-serif", google: "Oswald:wght@400;600;700" },
  { name: "Bebas Neue", stack: "'Bebas Neue', sans-serif", google: "Bebas+Neue" },
  { name: "Noto Sans Devanagari", stack: "'Noto Sans Devanagari', sans-serif", google: "Noto+Sans+Devanagari:wght@400;700" },
];

export const ALL_FONTS = [...OFFICE_FONTS, ...WEB_FONTS];
const BY_NAME = new Map(ALL_FONTS.map((f) => [f.name.toLowerCase(), f]));

export function findFont(name) {
  return name ? BY_NAME.get(String(name).toLowerCase()) || null : null;
}

/** CSS font-family for a font name (unknown names are used as given). */
export function fontStack(name) {
  if (!name) return undefined;
  const f = findFont(name);
  return f ? f.stack : `'${String(name).replace(/'/g, "")}', sans-serif`;
}

const loaded = new Set();
/** Load the web-font fallbacks for these fonts once per page. */
export function ensureFonts(names = []) {
  if (typeof document === "undefined") return;
  const families = [];
  names.forEach((n) => {
    const f = findFont(n);
    if (f?.google && !loaded.has(f.google)) {
      loaded.add(f.google);
      families.push(f.google);
    }
  });
  if (!families.length) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = `https://fonts.googleapis.com/css2?${families.map((f) => `family=${f}`).join("&")}&display=swap`;
  link.dataset.websiteFonts = "1";
  document.head.appendChild(link);
}

export const FONT_SIZES = [10, 11, 12, 14, 16, 18, 20, 22, 24, 28, 32, 36, 40, 48, 56, 64, 72, 80, 96];
export const LINE_SPACINGS = [["1", "1.0"], ["1.15", "1.15"], ["1.5", "1.5"], ["2", "2.0"]];

/** Inline CSS for a saved text style. */
export function textStyleCss(style) {
  if (!style) return {};
  const css = {};
  if (style.font) css.fontFamily = fontStack(style.font);
  if (style.size) css.fontSize = `${Number(style.size)}px`;
  if (style.bold === true) css.fontWeight = 800;
  if (style.bold === false) css.fontWeight = 400;
  if (style.italic) css.fontStyle = "italic";
  const deco = [style.underline && "underline", style.strike && "line-through"].filter(Boolean);
  if (deco.length) css.textDecoration = deco.join(" ");
  if (style.color) css.color = style.color;
  if (style.highlight) css.backgroundColor = style.highlight;
  if (style.align) { css.textAlign = style.align; css.display = "block"; }
  if (style.transform) css.textTransform = style.transform;
  if (style.lineHeight) css.lineHeight = style.lineHeight;
  if (style.letterSpacing != null && style.letterSpacing !== "") css.letterSpacing = `${Number(style.letterSpacing)}px`;
  return css;
}

/** Every font a builder uses (for preloading). */
export function fontsUsedBy(builder) {
  const names = new Set();
  const add = (styles) => Object.values(styles || {}).forEach((s) => s?.font && names.add(s.font));
  (builder?.pages || []).forEach((p) => (p.sections || []).forEach((s) => add(s.textStyles)));
  add(builder?.global?.header?.textStyles);
  add(builder?.global?.footer?.textStyles);
  if (builder?.global?.design?.font) names.add(builder.global.design.font);
  return [...names];
}
