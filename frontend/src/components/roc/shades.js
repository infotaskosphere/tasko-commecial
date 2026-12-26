// The colour shade of each ROC Sphere page (the blue header card is the same on all of them).
const shade = (dark, mid, tint) => ({ '--onx-shade': dark, '--onx-shade-mid': mid, '--onx-shade-tint': tint });

export const SHADES = {
  yearly: shade('#0D3B66', '#1F6FB2', '#e3eaf2'),   // blue (as before)
  pvt: shade('#312E81', '#4F46E5', '#e7e7fb'),      // indigo
  s8: shade('#064E3B', '#047857', '#dff1e9'),       // green
  llp: shade('#4C1D5F', '#7E22A8', '#f0e4f6'),      // plum
  history: shade('#334155', '#475569', '#e6eaf0'),  // slate
};
