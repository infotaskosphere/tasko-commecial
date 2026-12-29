// Step 4: the report on screen, editable in the Word editor, then downloaded in the theme picked.
import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeft, FileText, Loader2, Printer, RefreshCw, Save } from 'lucide-react';
import { toast } from 'sonner';
import WordEditor, { printPages } from '@/components/trademark/wordEditor/WordEditor';
import { PAGE_SETUP } from '@/lib/pageFiles';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { downloadReport, reason, THEMES, themeOf } from './api';
import { watermarkOf } from './BrandingCard';
import CloseButton from './CloseButton';

const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const SETUP = { ...PAGE_SETUP, margins: 'moderate', base_size: 10 };
// beside the client list the toolbar goes onto a second row instead of squeezing its groups
const RIBBON_CSS = '.tm-doc .tmw-ribbon{flex-wrap:wrap;row-gap:6px;overflow-x:visible}.tm-doc .tmw-styles{flex:1 1 220px!important}';

export const fileName = (studies) => `Trademark search report - ${studies.map((x) => x.name).join(', ')}`.replace(/[\\/:*?"<>|]+/g, ' ').slice(0, 100).trim();

/** The top of the page as HTML: the letterhead picture, or the logo with the firm's name and address. */
function topHtml(brand, branding, firm, theme) {
  if (brand.header === 'letterhead' && brand.letterhead) return `<img src="${brand.letterhead}" alt="" style="display:block;width:100%;max-height:5cm;object-fit:contain">`;
  if (brand.header === 'none' || (!branding.logo && !firm)) return '';
  return `<div style="display:flex;justify-content:space-between;align-items:center;gap:12pt;border-bottom:2px solid ${theme.accent};padding-bottom:4pt;margin-bottom:8pt">`
    + `<div>${branding.logo ? `<img src="${branding.logo}" alt="" style="height:1.7cm;max-width:6.5cm;object-fit:contain">` : ''}</div>`
    + `<div style="text-align:right"><b style="color:${theme.main};font-size:13pt">${esc(firm)}</b><br><span style="font-size:8.5pt;color:#4B5563">${esc(brand.address)}</span></div></div>`;
}

// shown on the screen page only: the download puts the same top on every page itself
const shownTop = (top) => (top ? `<div data-brandtop="1" contenteditable="false">${top}</div>` : '');

function withoutTop(html) {
  const box = document.createElement('template');
  box.innerHTML = html;
  box.content.querySelectorAll('[data-brandtop]').forEach((n) => n.remove());
  return box.innerHTML;
}

/** For the print window, which has no page headers of its own: the top repeats as a table head. */
function forPrint(pages, top, brand, theme, client) {
  const foot = `<div style="margin-top:14pt;border-top:1px solid ${theme.accent};font-size:7.5pt">${brand.services ? `<b style="color:${theme.main}">OUR SERVICES&nbsp;&nbsp;</b>${esc(brand.services)}<br>` : ''}Confidential.${client ? ` Prepared for ${esc(client)}.` : ''}</div>`;
  return pages.map((html) => `${top ? `<div data-running-head="1">${top}<hr style="border:0"></div>` : ''}${html}${foot}`);
}

export default function ReportStep({ isDark, studies, pages, theme, onTheme, alternatives, onAlternatives, brand, branding, firm, who, edited, busy, onBack, onRefresh, onSave,
  downloaded, onDownloaded, onClose }) {
  const s = styles(isDark);
  const editor = useRef(null);
  const [options, setOptions] = useState(SETUP);
  const [making, setMaking] = useState('');
  const th = themeOf(theme);
  useEffect(() => { setOptions((o) => ({ ...o, base_font: th.font })); }, [th.font]);
  if (!pages?.length) return null;
  const top = topHtml(brand, branding, firm, th);
  // pages kept from before carry the firm's top as it is now
  const kept = Object.fromEntries(Object.entries(edited.current).map(([k, v]) => [k, shownTop(top) + withoutTop(v)]));
  const docs = pages.map((p) => ({ key: p.key, title: p.title, html: shownTop(top) + p.html }));
  // what is on the screen now, without the top that is only shown there
  const written = () => {
    const live = Object.fromEntries((editor.current?.getPages() || []).map((p) => [p.key, withoutTop(p.html)]));
    return pages.map((p) => ({ html: live[p.key] ?? p.html, running: p.running || '' }));
  };

  const download = async (format) => {
    setMaking(format);
    try {
      const sent = written();
      await downloadReport(format, {
        pages: sent,
        theme, paper: options.paper === 'Letter' ? 'Letter' : 'A4', file_name: fileName(studies),
        brand: {
          header: brand.header, firm: firm || '', address: brand.address, services: brand.services, client: who.client_name,
          logo: brand.header === 'logo' ? branding.logo || '' : '', letterhead: brand.header === 'letterhead' ? brand.letterhead : '',
          watermark: watermarkOf(branding),
        },
      });
      onDownloaded(JSON.stringify(sent));
    } catch (e) {
      toast.error(await reason(e, `The ${format === 'pdf' ? 'PDF' : 'Word file'} could not be made.`));
    } finally { setMaking(''); }
  };

  const print = () => printPages(forPrint(written().map((p) => p.html), top, brand, th, who.client_name), { ...options, base_font: th.font }, fileName(studies));

  const save = () => {
    onSave(Object.fromEntries((editor.current?.getPages() || []).map((p) => [p.key, withoutTop(p.html)])
      .filter(([key]) => editor.current.isEdited(key))));
  };

  const close = () => {
    if (JSON.stringify(written()) !== downloaded && !window.confirm('The report has changed since you downloaded it. Close without downloading it again?')) return;
    onClose();
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={s.btn} disabled={!!busy} onClick={onBack}><ChevronLeft className="w-3.5 h-3.5" />Back to found marks</button>
        <label className={`flex items-center gap-2 text-[12.5px] font-semibold cursor-pointer ${s.text}`}>
          <input type="checkbox" checked={alternatives} disabled={!!busy} onChange={(e) => onAlternatives(e.target.checked)} />Include alternative names
        </label>
        {busy && <span role="status" className={`inline-flex items-center gap-1.5 text-[12.5px] ${s.muted}`}><Loader2 className="w-3.5 h-3.5 animate-spin" />{busy}</span>}
        <button type="button" className={`${s.btn} ml-auto`} disabled={!!busy} onClick={onRefresh}><RefreshCw className="w-3.5 h-3.5" />Write the report again</button>
      </div>

      <section className={`border rounded-xl ${s.card}`}>
        <h3 className={`px-3 py-2 border-b text-[13px] font-semibold ${s.line} ${s.text}`}>Report theme <span className={`ml-1 text-[11.5px] font-normal ${s.muted}`}>pick one, then download</span></h3>
        <div className="grid gap-2 grid-cols-2 xl:grid-cols-4 p-2" role="radiogroup" aria-label="Report theme">
          {THEMES.map((t) => (
            <label key={t.id} title={t.note} className={`block border-2 p-2 cursor-pointer ${theme === t.id ? 'border-blue-600 bg-blue-50 dark:bg-blue-950/30' : s.line}`}>
              <input type="radio" name="study-theme" className="sr-only" checked={theme === t.id} disabled={!!busy} onChange={() => onTheme(t.id)} />
              <span aria-hidden="true" className="block border border-slate-200 bg-white px-1 py-1">
                <span className="block h-[3px]" style={{ background: t.main }} />
                <span className="block h-[2px] mt-1" style={{ background: t.accent }} />
                <span className="block h-2 mt-1" style={{ background: t.head }} />
                <span className="block h-[2px] mt-1" style={{ background: t.accent }} />
              </span>
              <span className={`block mt-1.5 text-[12px] font-semibold ${theme === t.id ? 'text-blue-800 dark:text-blue-300' : s.text}`}>{t.label}</span>
            </label>
          ))}
        </div>
      </section>

      <div className="tm-doc min-w-0">
      <style>{RIBBON_CSS}</style>
      <WordEditor ref={editor} docs={docs} initialEdited={kept} onEditedChange={(m) => { edited.current = { ...m }; }}
        options={options} onOptions={setOptions}
        note={{ text: 'You have changed this page by hand. It is not rewritten when the marks or theme change.', action: 'Write it again' }}
        actions={<>
          <button type="button" data-testid="study-save" className={s.primary} style={{ background: '#16a34a' }} onClick={save}><Save className="w-3.5 h-3.5" />Save</button>
          <button type="button" className={s.btn} onClick={print}><Printer className="w-3.5 h-3.5" />Print</button>
          <button type="button" data-testid="study-pdf" className={s.btn} disabled={!!making || !!busy} onClick={() => download('pdf')}>
            {making === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}PDF
          </button>
          <button type="button" data-testid="study-word" className={s.primary} style={{ background: NAVY }} disabled={!!making || !!busy} onClick={() => download('docx')}>
            {making === 'docx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}Word
          </button>
          {downloaded && <CloseButton className={s.btn} disabled={!!making || !!busy} onClick={close} />}
        </>} />
      </div>
    </div>
  );
}
