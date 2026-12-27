// What each tool asks for. One list per tool; the same lists serve the workflow steps.
import React from 'react';

const sel = (k, label, choices, extra) => ({ k, label, type: 'select', choices, value: choices[0][0], ...extra });
const txt = (k, label, placeholder, extra) => ({ k, label, type: 'text', placeholder, value: '', ...extra });
const num = (k, label, value, min, max, extra) => ({ k, label, type: 'number', value, min, max, ...extra });
const tick = (k, label, value = false) => ({ k, label, type: 'check', value });
const pwd = (k, label) => ({ k, label, type: 'password', value: '' });

export const TRANSLATE_INTO = [['hi', 'Hindi'], ['gu', 'Gujarati'], ['mr', 'Marathi'], ['en', 'English'], ['bn', 'Bengali'],
  ['ta', 'Tamil'], ['te', 'Telugu'], ['kn', 'Kannada'], ['ml', 'Malayalam'], ['pa', 'Punjabi']];
const SCAN_LANGUAGES = [['eng', 'English'], ['hin', 'Hindi'], ['guj', 'Gujarati'], ['mar', 'Marathi']];
const PAPER = [['a4', 'A4'], ['letter', 'US Letter']];
const SIDE = [['portrait', 'Portrait'], ['landscape', 'Landscape']];
const MARGIN = [['none', 'No margin'], ['small', 'Small'], ['big', 'Big']];
const PAGES = txt('pages', 'Pages', 'All, or for example 1-3, 6');

export const SETTINGS = {
  split: [
    sel('mode', 'Split by', [['ranges', 'Page ranges'], ['every', 'Every page separately'], ['count', 'Every N pages']]),
    txt('ranges', 'Ranges, one file each', 'For example 1-3, 4-8', { when: (v) => v.mode === 'ranges' }),
    num('count', 'Pages in each file', 2, 1, 500, { when: (v) => v.mode === 'count' }),
  ],
  remove: [txt('pages', 'Pages to remove', 'For example 2, 5-7')],
  extract: [txt('pages', 'Pages to keep', 'For example 1-4'), tick('separate', 'Each page as its own file')],
  rotate: [sel('angle', 'Turn', [['90', 'Right 90°'], ['270', 'Left 90°'], ['180', 'Upside down']]), PAGES],
  numbers: [
    sel('position', 'Position', [['bottom-center', 'Bottom centre'], ['bottom-right', 'Bottom right'], ['bottom-left', 'Bottom left'],
      ['top-right', 'Top right'], ['top-center', 'Top centre'], ['top-left', 'Top left']]),
    sel('style', 'Reads as', [['n', '1'], ['page-n', 'Page 1'], ['n-of-N', '1 of 8'], ['page-n-of-N', 'Page 1 of 8']]),
    num('start', 'Start at', 1, 0, 100000), num('size', 'Text size', 11, 6, 48), num('margin', 'Distance from edge (points)', 28, 8, 144),
    { k: 'colour', label: 'Colour', type: 'color', value: '#000000' }, PAGES,
  ],
  watermark: [
    txt('text', 'Watermark text', 'For example DRAFT'),
    { k: 'image', label: 'Or a stamp picture', type: 'file', accept: '.png,.jpg,.jpeg', value: null },
    sel('place', 'Place', [['center', 'Across the middle'], ['top', 'Top'], ['bottom', 'Bottom'], ['tile', 'Repeated all over']]),
    num('opacity', 'Strength (%)', 25, 3, 100), num('angle', 'Slant (degrees)', 45, -180, 180, { when: (v) => v.place === 'center' || v.place === 'tile' }),
    { k: 'colour', label: 'Colour', type: 'color', value: '#787878' },
    sel('layer', 'Layer', [['over', 'Over the page'], ['under', 'Behind the text']]), PAGES,
  ],
  crop: [PAGES],
  scan: [sel('mode', 'Look', [['color', 'Colour'], ['grey', 'Grey'], ['bw', 'Black and white'], ['original', 'As photographed']]),
    tick('crop', 'Find the sheet and straighten it', true)],
  compress: [sel('level', 'Compression', [['recommended', 'Recommended'], ['smallest', 'Smallest file'], ['best', 'Best quality']])],
  ocr: [sel('language', 'Language of the scan', SCAN_LANGUAGES), tick('all_pages', 'Also read pages that already have text')],
  excel: [tick('sheet_per_page', 'Fit each sheet on one page')],
  jpg: [sel('orientation', 'Page orientation', [['auto', 'As the picture'], ...SIDE]), sel('size', 'Page size', [...PAPER, ['fit', 'Fit to picture']]), sel('margin', 'Margin', MARGIN)],
  html: [txt('url', 'Web page address (or add a saved .html file)', 'https://'), sel('size', 'Page size', PAPER), sel('orientation', 'Orientation', SIDE),
    sel('margin', 'Margin', MARGIN, { value: 'small' })],
  pdfword: [sel('language', 'Language, if the PDF is a scan', SCAN_LANGUAGES)],
  pdfjpg: [sel('mode', 'Make', [['pages', 'One picture of each page'], ['images', 'Take out the pictures inside']]),
    sel('quality', 'Quality', [['normal', 'Normal'], ['high', 'High (300 dpi)']])],
  pdfexcel: [sel('layout', 'Sheets', [['', 'One sheet for each page'], ['one-sheet', 'Everything on one sheet']])],
  pdfa: [sel('level', 'Standard', [['2', 'PDF/A-2b'], ['1', 'PDF/A-1b'], ['3', 'PDF/A-3b']])],
  unlock: [pwd('password', 'Its current password')],
  protect: [pwd('password', 'New password (at least 4 characters)'), pwd('again', 'Type it again'),
    tick('allow_print', 'Allow printing', true), tick('allow_copy', 'Allow copying of text')],
  summary: [sel('length', 'Length', [['normal', 'Up to 10 points'], ['short', 'Short'], ['detailed', 'Detailed']]),
    sel('language', 'Write in', [['en', 'English'], ...TRANSLATE_INTO.filter(([k]) => k !== 'en')])],
  translate: [sel('language', 'Into', TRANSLATE_INTO)],
};

export const defaults = (tool) => Object.fromEntries((SETTINGS[tool] || []).map((f) => [f.k, f.value]));

// what the server is sent, and a plain sentence when something is missing
export function prepare(tool, values, { files = 1 } = {}) {
  const v = { ...values };
  delete v.again;
  delete v.image;
  if (tool === 'protect') {
    if (String(values.password || '').length < 4) return { error: 'Choose a password of at least 4 characters.' };
    if (values.password !== values.again) return { error: 'The two passwords are not the same.' };
  }
  if ((tool === 'remove' || tool === 'extract') && !String(v.pages || '').trim()) return { error: 'Type or click the pages first.' };
  if (tool === 'split' && v.mode === 'ranges' && !String(v.ranges || '').trim()) return { error: 'Type the ranges, for example 1-3, 4-8.' };
  if (tool === 'watermark') {
    if (!String(v.text || '').trim() && !values.image) return { error: 'Type the watermark text, or choose a stamp picture.' };
    v.opacity = Number(v.opacity) / 100;
  }
  if (tool === 'html' && !String(v.url || '').trim() && !files) return { error: 'Type a web page address, or add a saved .html file.' };
  return { options: v };
}

export default function Settings({ tool, values, onChange, s }) {
  const list = (SETTINGS[tool] || []).filter((f) => !f.when || f.when(values));
  if (!list.length) return null;
  return (
    <div className={`p-2.5 border-b space-y-2 ${s.line}`}>
      {list.map((f) => {
        const set = (value) => onChange({ ...values, [f.k]: value });
        if (f.type === 'check') {
          return (
            <label key={f.k} className={`flex items-center gap-2 text-[12.5px] cursor-pointer ${s.text}`}>
              <input type="checkbox" aria-label={f.label} checked={!!values[f.k]} onChange={(e) => set(e.target.checked)} />{f.label}
            </label>
          );
        }
        return (
          <label key={f.k} className="block">
            <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>{f.label}</span>
            {f.type === 'select' ? (
              <select className={s.input} aria-label={f.label} value={values[f.k]} onChange={(e) => set(e.target.value)}>
                {f.choices.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            ) : f.type === 'file' ? (
              <input type="file" accept={f.accept} className={`block w-full text-[11.5px] ${s.text}`} onChange={(e) => set(e.target.files[0] || null)} />
            ) : f.type === 'color' ? (
              <input type="color" className="h-8 w-14 p-0.5 border border-slate-300" value={values[f.k]} onChange={(e) => set(e.target.value)} />
            ) : (
              <input className={s.input} aria-label={f.label} type={f.type} min={f.min} max={f.max} placeholder={f.placeholder} autoComplete={f.type === 'password' ? 'new-password' : 'off'}
                value={values[f.k]} onChange={(e) => set(e.target.value)} />
            )}
          </label>
        );
      })}
    </div>
  );
}
