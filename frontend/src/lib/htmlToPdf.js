// htmlToPdf.js — turns a finished HTML document (an invoice-design page) into an A4 PDF in the browser.
//
// The same approach Invoicing.jsx uses for invoice PDFs (a hidden A4-width frame, html2canvas, jsPDF), with two
// differences: the page is cut between table rows instead of through the middle of one, and the pages are JPEG so a
// PDF that is sent on WhatsApp stays small. Nothing is sent to a server from here.
import { getHtml2Canvas, getJsPDF } from './lazyLibs';

const PAGE_W = 794;     // A4 width at 96 dpi
const PAGE_H = 1123;    // A4 height at 96 dpi

/** Where each page ends (in CSS px): the last row bottom that fits, else the page edge. */
export function pageBreaks(totalHeight, rowBottoms, pageHeight = PAGE_H, minFill = 0.55) {
  const breaks = [];
  let start = 0;
  while (totalHeight - start > pageHeight + 1) {
    const limit = start + pageHeight;
    let cut = limit;
    for (let i = rowBottoms.length - 1; i >= 0; i -= 1) {
      const b = rowBottoms[i];
      if (b <= limit && b > start + pageHeight * minFill) { cut = b; break; }
    }
    breaks.push(cut);
    start = cut;
  }
  breaks.push(totalHeight);
  return breaks;
}

function waitForImages(doc) {
  const imgs = Array.from(doc.querySelectorAll('img'));
  return Promise.all(imgs.map((img) => (img.complete ? Promise.resolve() : new Promise((res) => {
    img.onload = res; img.onerror = res; setTimeout(res, 5000);
  }))));
}

/**
 * @returns {Promise<{ base64: string, blob: Blob, pages: number }>}
 */
export async function htmlToPdf(html, { scale = 2, quality = 0.92 } = {}) {
  const jsPDF = await getJsPDF();
  const html2canvas = await getHtml2Canvas();
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }));
  const iframe = document.createElement('iframe');
  iframe.style.cssText = `position:fixed;top:-9999px;left:-9999px;width:${PAGE_W}px;height:${PAGE_H}px;border:none;visibility:hidden`;
  try {
    await new Promise((resolve, reject) => {
      iframe.onload = resolve;
      iframe.onerror = () => reject(new Error('The checklist could not be prepared.'));
      iframe.src = url;
      document.body.appendChild(iframe);
    });
    const doc = iframe.contentDocument || iframe.contentWindow.document;
    doc.documentElement.style.width = `${PAGE_W}px`;
    doc.body.style.width = `${PAGE_W}px`;
    doc.body.style.margin = '0';
    await waitForImages(doc);
    await new Promise((r) => setTimeout(r, 250));

    const total = Math.max(doc.body.scrollHeight, doc.documentElement.scrollHeight, 200);
    const top = doc.documentElement.getBoundingClientRect().top;
    const bottoms = Array.from(doc.querySelectorAll('tr'))
      .map((tr) => Math.ceil(tr.getBoundingClientRect().bottom - top))
      .filter((b) => b > 0)
      .sort((a, b) => a - b);
    const canvas = await html2canvas(doc.body, {
      scale, useCORS: true, allowTaint: false, logging: false, width: PAGE_W, height: total,
      windowWidth: PAGE_W, windowHeight: total, scrollX: 0, scrollY: 0, backgroundColor: '#ffffff', imageTimeout: 8000,
    });

    const pdf = new jsPDF('p', 'mm', 'a4');
    const mmPerPx = 210 / PAGE_W;
    const breaks = pageBreaks(total, bottoms);
    let from = 0;
    breaks.forEach((to, i) => {
      const slice = document.createElement('canvas');
      slice.width = canvas.width;
      slice.height = Math.max(1, Math.round((to - from) * scale));
      const ctx = slice.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, slice.width, slice.height);
      ctx.drawImage(canvas, 0, Math.round(from * scale), canvas.width, slice.height, 0, 0, slice.width, slice.height);
      if (i > 0) pdf.addPage();
      pdf.addImage(slice.toDataURL('image/jpeg', quality), 'JPEG', 0, 0, 210, (to - from) * mmPerPx);
      from = to;
    });
    const uri = pdf.output('datauristring');
    return { base64: uri.slice(uri.indexOf(',') + 1), blob: pdf.output('blob'), pages: breaks.length };
  } finally {
    if (iframe.parentNode) iframe.parentNode.removeChild(iframe);
    URL.revokeObjectURL(url);
  }
}

/** A name safe to use as a file name: no slashes, colons, quotes or other characters Windows refuses. */
export function safeFileTitle(title) {
  return String(title || '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 120);
}

/** Puts <title> into an HTML document (replacing an empty or existing one). */
export function withDocumentTitle(html, title) {
  const t = String(title).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const tag = `<title>${t}</title>`;
  if (/<title[^>]*>[\s\S]*?<\/title>/i.test(html)) return html.replace(/<title[^>]*>[\s\S]*?<\/title>/i, tag);
  if (/<head[^>]*>/i.test(html)) return html.replace(/<head[^>]*>/i, (m) => `${m}${tag}`);
  if (/<html[^>]*>/i.test(html)) return html.replace(/<html[^>]*>/i, (m) => `${m}<head>${tag}</head>`);
  return `<!doctype html><html><head><meta charset="utf-8">${tag}</head><body>${html}</body></html>`;
}

/**
 * Prints a finished HTML document through the browser's print window (which also saves it as a PDF).
 * Uses a hidden frame instead of a pop-up, so a pop-up blocker or the desktop app cannot stop it.
 *
 * `title` is the name the saved PDF starts with. The print window takes the file name from the title of what is
 * being printed, and a hidden frame has none, so the "Save as" box came up empty. The title is set on the printed
 * page and, while the print window is open, on the app's own window (some print windows read that one instead).
 */
export function printHtml(html, { title } = {}) {
  const name = safeFileTitle(title);
  const page = name ? withDocumentTitle(html, name) : html;
  return new Promise((resolve, reject) => {
    const iframe = document.createElement('iframe');
    iframe.setAttribute('aria-hidden', 'true');
    iframe.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;opacity:0';
    const appTitle = document.title;
    let restored = false;
    const restoreTitle = () => { if (!restored) { restored = true; document.title = appTitle; } };
    const cleanup = () => setTimeout(() => { restoreTitle(); if (iframe.parentNode) iframe.parentNode.removeChild(iframe); }, 60000);
    iframe.onload = async () => {
      try {
        const doc = iframe.contentDocument;
        await waitForImages(doc);
        if (name) {
          document.title = name;
          iframe.contentWindow.addEventListener('afterprint', restoreTitle);
          window.addEventListener('afterprint', restoreTitle, { once: true });
        }
        iframe.contentWindow.focus();
        iframe.contentWindow.print();
        cleanup();
        resolve();
      } catch (e) {
        restoreTitle();
        cleanup();
        reject(e);
      }
    };
    iframe.srcdoc = page;
    document.body.appendChild(iframe);
  });
}
