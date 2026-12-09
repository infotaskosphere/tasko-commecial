// Export a report table to Excel, Word or PDF.
// A report is { title, subtitle, columns: ['A','B'], rows: [[...], ...], boldRows?: Set<rowIndex> }.
// Figures are written exactly as they are on screen — nothing is recalculated here.
import * as XLSX from 'xlsx';
import { jsPDF } from 'jspdf';
import autoTable from 'jspdf-autotable';

const safe = (s) => String(s || 'Report').replace(/[^a-z0-9]+/gi, '_').replace(/^_|_$/g, '');
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const fmt = (v) => (isNum(v) ? v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : (v == null ? '' : String(v)));

function save(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Read the first table inside an element into a report (used for tabs that render their own table). */
export function reportFromTable(el, title, subtitle) {
  const table = el?.querySelector?.('table');
  if (!table) return null;
  const text = (c) => (c.innerText || '').replace(/\s+/g, ' ').trim();
  const head = [...table.querySelectorAll('thead tr:last-child th')].map(text);
  const rows = [...table.querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(text));
  if (!rows.length) return null;
  return { title, subtitle, columns: head.length ? head : rows[0].map((_, i) => `Col ${i + 1}`), rows };
}

export function exportReport(format, report) {
  const { title, subtitle = '', columns, rows } = report;
  const base = `${safe(title)}${subtitle ? `_${safe(subtitle)}` : ''}`;

  if (format === 'xlsx') {
    const aoa = [[title], [subtitle], [], columns, ...rows];
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    ws['!cols'] = columns.map((_, i) => ({ wch: Math.min(48, Math.max(12, ...rows.map((r) => String(r[i] ?? '').length), String(columns[i]).length)) }));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, safe(title).slice(0, 31) || 'Report');
    XLSX.writeFile(wb, `${base}.xlsx`);
    return;
  }

  if (format === 'pdf') {
    const doc = new jsPDF({ orientation: columns.length > 5 ? 'landscape' : 'portrait', unit: 'pt', format: 'a4' });
    doc.setFontSize(14); doc.text(String(title), 40, 40);
    doc.setFontSize(9); doc.text(String(subtitle), 40, 56);
    autoTable(doc, {
      startY: 70,
      head: [columns],
      body: rows.map((r) => r.map(fmt)),
      styles: { fontSize: 8, cellPadding: 3 },
      headStyles: { fillColor: [13, 59, 102] },
      columnStyles: Object.fromEntries(columns.map((_, i) => [i, { halign: rows.some((r) => isNum(r[i])) ? 'right' : 'left' }])),
    });
    doc.save(`${base}.pdf`);
    return;
  }

  if (format === 'doc') {
    const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const html = `<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word"><head><meta charset="utf-8"><title>${esc(title)}</title>
<style>body{font-family:Calibri,Arial,sans-serif}table{border-collapse:collapse;width:100%}th{background:#0d3b66;color:#fff;text-align:left}th,td{border:1px solid #999;padding:4px 6px;font-size:10pt}td.n{text-align:right}</style></head>
<body><h2>${esc(title)}</h2><p>${esc(subtitle)}</p><table><thead><tr>${columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead>
<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td class="${isNum(c) ? 'n' : ''}">${esc(fmt(c))}</td>`).join('')}</tr>`).join('')}</tbody></table></body></html>`;
    save(new Blob(['﻿', html], { type: 'application/msword' }), `${base}.doc`);
  }
}
