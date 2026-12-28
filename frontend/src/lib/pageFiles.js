// Word, PDF and Print for a page from the Word editor (backend/page_export.py makes the files).
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/purchase';
import { printPages } from '@/components/trademark/wordEditor/WordEditor';

export const PAGE_SETUP = { paper: 'A4', landscape: false, page_numbers: false, base_font: 'Calibri', base_size: 11, margins: 'normal' };

export async function downloadPage(url, html, options, format, name) {
  const res = await api.post(url, { html, options }, { params: { format }, responseType: 'blob' });
  downloadBlob(res.data, filenameFromDisposition(res.headers?.['content-disposition'], `${name}.${format}`));
}

export const printPage = (html, options, title) =>
  printPages([`<div style="font-family:'${options.base_font}',Carlito,Georgia,serif;font-size:${options.base_size}pt">${html}</div>`], options, title);
