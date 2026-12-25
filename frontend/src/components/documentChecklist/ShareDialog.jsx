// ShareDialog.jsx — sends a Document Checklist to a client on WhatsApp.
//
// With a WhatsApp number connected (Settings > WhatsApp) the message and the checklist PDF go straight from that number:
// the text through POST /whatsapp/send, then the PDF through POST /whatsapp/send-media. The PDF is the same page the
// user sees, in the company's design. With no number connected, WhatsApp Web opens with the message ready and the PDF
// is downloaded to be attached by hand. Nothing is sent until the user presses the Send button.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { CheckCircle2, Download, Loader2, MessageCircle, Paperclip, TriangleAlert } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import api from '@/lib/api';
import { formatPhoneE164, openWhatsApp } from '@/hooks/useWhatsApp';
import { htmlToPdf } from '@/lib/htmlToPdf';
import { checklistFileName } from '@/lib/documentChecklistDoc';
import { checklistMessage, countDocuments } from '@/lib/documentChecklists';
import { cn } from '@/lib/utils';

const field = 'h-10 w-full border border-slate-300 bg-white px-3 text-sm text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-200';
const label = 'mb-1 block text-[10px] font-bold uppercase tracking-wider text-slate-500';

const sizeLabel = (bytes) => (bytes > 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);
const errorText = (e) => {
  const d = e && e.response && e.response.data && e.response.data.detail;
  return (typeof d === 'string' && d) || (e && e.message) || 'Something went wrong.';
};

function download(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/**
 * Props: open, onClose, checklist, firmName, designLabel, buildHtml() -> the checklist HTML for this client,
 * defaults { name, phone } (optional). `buildHtml` receives the client { name, phone }.
 */
export default function ShareDialog({ open, onClose, checklist, firmName, designLabel, buildHtml, defaults }) {
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [alsoList, setAlsoList] = useState(true);
  const [message, setMessage] = useState('');
  const [edited, setEdited] = useState(false);
  const [sessions, setSessions] = useState(null);       // null = loading
  const [sessionId, setSessionId] = useState('');
  const [pdf, setPdf] = useState(null);                 // { base64, blob, pages }
  const [pdfError, setPdfError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);               // { textSent, pdfSent, error }
  const run = useRef(0);

  // fresh start every time the dialog opens
  useEffect(() => {
    if (!open) return;
    setName((defaults && defaults.name) || '');
    setPhone((defaults && defaults.phone) || '');
    setAlsoList(true); setEdited(false); setDone(null); setBusy(false);
  }, [open, checklist && checklist.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // the connected WhatsApp numbers
  useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    setSessions(null);
    api.get('/whatsapp/sessions')
      .then((res) => {
        if (!alive) return;
        const live = ((res.data && res.data.sessions) || []).filter((s) => s.status === 'connected');
        setSessions(live);
        setSessionId((cur) => (live.some((s) => s.sessionId === cur) ? cur : (live[0] && live[0].sessionId) || ''));
      })
      .catch(() => alive && setSessions([]));
    return () => { alive = false; };
  }, [open]);

  // the PDF is drawn once the dialog is open (and again when the client's name changes the "Prepared for" box)
  useEffect(() => {
    if (!open || !checklist) return undefined;
    const my = (run.current += 1);
    setPdf(null); setPdfError('');
    const timer = setTimeout(() => {
      htmlToPdf(buildHtml({ name, phone }))
        .then((res) => { if (run.current === my) setPdf(res); })
        .catch((e) => { if (run.current === my) setPdfError(errorText(e)); });
    }, 450);
    return () => clearTimeout(timer);
  }, [open, checklist, name, phone]); // eslint-disable-line react-hooks/exhaustive-deps

  // the message follows the name and the switch until the user types in it
  const suggested = useMemo(() => {
    if (!checklist) return '';
    if (alsoList) return checklistMessage(checklist, { client: name, firm: firmName });
    return [name.trim() ? `Hello ${name.trim()},` : 'Hello,', '',
      `Please find attached the document checklist for ${checklist.short || checklist.name}. Kindly share the documents listed in it.`,
      '', 'Thank you,', firmName || ''].join('\n').replace(/\n+$/, '');
  }, [checklist, name, alsoList, firmName]);
  useEffect(() => { if (!edited) setMessage(suggested); }, [suggested, edited]);

  if (!checklist) return null;
  const fileName = checklistFileName(checklist);
  const live = sessions && sessions.length > 0;
  const to = formatPhoneE164(phone);
  const phoneOk = to.length >= 11 && to.length <= 15;

  const send = async () => {
    if (!phoneOk) { toast.error('Enter the client\u2019s mobile number.'); return; }
    if (!message.trim()) { toast.error('The message is empty.'); return; }
    setBusy(true);
    const ctx = checklist.id || undefined;
    let textSent = done ? !!done.textSent : false;
    try {
      let file = pdf;
      if (!file) file = await htmlToPdf(buildHtml({ name, phone }));
      if (!textSent) {
        await api.post('/whatsapp/send', { to, message, session_id: sessionId || null, message_type: 'document_checklist', context_id: ctx });
        textSent = true;
      }
      await api.post('/whatsapp/send-media', {
        to, caption: `${checklist.short || checklist.name} - Document Checklist`, base64: file.base64, mime_type: 'application/pdf',
        filename: fileName, session_id: sessionId || null, message_type: 'document_checklist', context_id: ctx,
      });
      setDone({ textSent: true, pdfSent: true });
      toast.success('Checklist sent on WhatsApp.');
    } catch (e) {
      setDone({ textSent, pdfSent: false, error: errorText(e) });
    } finally {
      setBusy(false);
    }
  };

  const viaWeb = async () => {
    if (!phoneOk) { toast.error('Enter the client\u2019s mobile number.'); return; }
    try {
      const file = pdf || await htmlToPdf(buildHtml({ name, phone }));
      download(file.blob, fileName);
    } catch (e) {
      toast.error(`The PDF could not be prepared: ${errorText(e)}`);
    }
    openWhatsApp(phone, message);
    toast.message('WhatsApp Web opened with the message. The PDF is downloaded: attach it to the chat.');
    onClose();
  };

  const sent = done && done.pdfSent;
  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v && !busy) onClose(); }}>
      <DialogContent className="max-w-xl" data-testid="chk-share-dialog">
        <DialogHeader icon={MessageCircle}>
          <DialogTitle>Share on WhatsApp</DialogTitle>
          <DialogDescription>{checklist.short || checklist.name} · Document Checklist</DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-1">
          {sent ? (
            <div className="flex items-start gap-3 border border-emerald-200 bg-emerald-50 p-4" data-testid="chk-share-done">
              <CheckCircle2 className="mt-0.5 h-5 w-5 flex-none text-emerald-600" />
              <div className="text-sm text-emerald-900">
                <p className="font-bold">Sent to {name.trim() || `+${to}`}</p>
                <p className="mt-0.5">The message and the checklist PDF went from the connected WhatsApp number.</p>
              </div>
            </div>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className={label} htmlFor="chk-client">Client name</label>
                  <input id="chk-client" className={field} value={name} onChange={(e) => setName(e.target.value)} placeholder="Name of the client" data-testid="chk-client-name" />
                </div>
                <div>
                  <label className={label} htmlFor="chk-phone">Mobile number</label>
                  <input id="chk-phone" className={field} value={phone} inputMode="tel" onChange={(e) => setPhone(e.target.value)} placeholder="98765 43210" data-testid="chk-client-phone" />
                </div>
              </div>

              <div className={cn('flex flex-wrap items-center gap-x-3 gap-y-1 border px-3 py-2 text-xs', live ? 'border-emerald-200 bg-emerald-50' : 'border-amber-200 bg-amber-50')} data-testid="chk-wa-status">
                {sessions === null && <span className="inline-flex items-center gap-1.5 text-slate-600"><Loader2 className="h-3.5 w-3.5 animate-spin" />Checking WhatsApp…</span>}
                {live && (
                  <>
                    <span className="font-bold text-emerald-800"><span className="mr-1.5 inline-block h-2 w-2 bg-emerald-500" />WhatsApp connected</span>
                    <span className="text-emerald-800">sends straight to the client</span>
                    <label className="ml-auto inline-flex items-center gap-1.5 font-semibold text-slate-700">Send from
                      <select className="h-7 border border-slate-300 bg-white px-1.5 text-xs" value={sessionId} onChange={(e) => setSessionId(e.target.value)} data-testid="chk-session">
                        {sessions.map((s) => <option key={s.sessionId} value={s.sessionId}>{s.label || s.displayName || s.phoneNumber || s.sessionId}{s.phoneNumber ? ` · ${s.phoneNumber}` : ''}</option>)}
                      </select>
                    </label>
                  </>
                )}
                {sessions && !live && (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-amber-900"><TriangleAlert className="h-3.5 w-3.5" />No WhatsApp number is connected. WhatsApp Web will open with the message, and the PDF is downloaded to attach.</span>
                )}
              </div>

              <div>
                <label className={label} htmlFor="chk-message">Message (you can edit it)</label>
                <textarea id="chk-message" rows={9} className={cn(field, 'h-auto py-2 leading-relaxed')} value={message}
                  onChange={(e) => { setMessage(e.target.value); setEdited(true); }} data-testid="chk-message" />
              </div>

              <div className="flex items-center gap-3 border border-slate-200 bg-slate-50 px-3 py-2.5" data-testid="chk-pdf-chip">
                <Paperclip className="h-4 w-4 flex-none text-slate-500" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-bold text-slate-800">{fileName}</p>
                  <p className="text-xs text-slate-500">
                    {pdfError ? <span className="text-red-600">Could not prepare the PDF: {pdfError}</span>
                      : pdf ? `${pdf.pages} page${pdf.pages > 1 ? 's' : ''} · ${sizeLabel(pdf.blob.size)} · ${designLabel || 'your design'}`
                        : <span className="inline-flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" />Preparing the PDF…</span>}
                  </p>
                </div>
                {pdf && (
                  <button type="button" className="inline-flex items-center gap-1 text-xs font-bold text-blue-700 hover:underline" onClick={() => download(pdf.blob, fileName)}>
                    <Download className="h-3.5 w-3.5" />Download
                  </button>
                )}
              </div>

              <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" className="h-4 w-4" checked={alsoList} onChange={(e) => { setAlsoList(e.target.checked); setEdited(false); }} data-testid="chk-also-list" />
                Also write the document list in the message ({countDocuments(checklist)} documents)
              </label>

              {done && done.error && (
                <div className="flex items-start gap-2 border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert" data-testid="chk-share-error">
                  <TriangleAlert className="mt-0.5 h-4 w-4 flex-none" />
                  <div>
                    <p className="font-bold">{done.textSent ? 'The message was sent, but the PDF was not.' : 'Nothing was sent.'}</p>
                    <p className="mt-0.5">{done.error}</p>
                    <p className="mt-0.5 text-xs">{done.textSent ? 'Press Send again to send only the PDF.' : 'Check the number and WhatsApp connection, then press Send again.'}</p>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        <DialogFooter>
          {sent ? (
            <button type="button" className="h-10 bg-[#0D3B66] px-5 text-sm font-bold text-white hover:bg-[#0a2f52]" onClick={onClose}>Done</button>
          ) : (
            <>
              <button type="button" className="h-10 border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50" onClick={onClose} disabled={busy}>Cancel</button>
              {sessions && (
                <button type="button" className="h-10 border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50" onClick={viaWeb} disabled={busy} data-testid="chk-send-web">
                  {live ? 'Use WhatsApp Web instead' : 'Open WhatsApp Web'}
                </button>
              )}
              {live && (
                <button type="button" onClick={send} disabled={busy || !!pdfError}
                  className="inline-flex h-10 items-center gap-2 bg-[#25D366] px-5 text-sm font-bold text-white hover:bg-[#1fb857] disabled:opacity-60" data-testid="chk-send">
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <MessageCircle className="h-4 w-4" />}
                  {done && done.textSent ? 'Send the PDF' : 'Send on WhatsApp'}
                </button>
              )}
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
