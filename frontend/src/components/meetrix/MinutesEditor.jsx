// Meeting minutes in the Word editor. The edited page is kept with the meeting; Word, PDF and Print use it.
import React, { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronLeft, Download, Printer } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import WordEditor from '@/components/trademark/wordEditor/WordEditor';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';
import { PAGE_SETUP, downloadPage, printPage } from '@/lib/pageFiles';

const NOTE = { text: 'You have changed the minutes document.', action: 'Undo my changes' };
const esc = (s) => String(s || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const list = (arr) => (arr?.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '<p>None.</p>');

/** The minutes laid out as a document, from what Meetrix prepared. */
export const minutesPage = (s, when) => {
  const m = s.minutes || {};
  const actions = (m.action_items || []).map((a) => `${a.text}${a.assignee ? ` - ${a.assignee}` : ''}${a.due ? ` (by ${a.due})` : ''}`);
  return `<h2>${esc(s.title)}</h2><p>${esc(when)}</p><h3>Summary</h3><p>${esc(m.summary) || '—'}</p><h3>Decisions</h3>${list(m.decisions)}<h3>Action items</h3>${list(actions)}${m.next_meeting ? `<h3>Next meeting</h3><p>${esc(m.next_meeting)}</p>` : ''}`;
};

export const minutesFile = (s, html, options, format) =>
  downloadPage(`/meetrix/sessions/${s.id}/minutes/file`, html, options, format, `Minutes - ${s.title}`);

export default function MinutesEditor({ session, when, onSaved, onClose }) {
  const editor = useRef(null);
  const [original] = useState(session.minutes_page || '');          // as it was saved when the editor was opened
  const [opened] = useState(() => session.minutes_page || minutesPage(session, when));
  const [options, setOptions] = useState(PAGE_SETUP);
  const [busy, setBusy] = useState(false);
  const saved = useRef(original);
  const now = () => editor.current?.getPages()[0]?.html || opened;

  const save = async () => {
    const page = editor.current?.isEdited('minutes') ? now() : original;
    if (page === saved.current) return true;
    setBusy(true);
    try {
      const next = await meetrixApi.saveSession(session.id, { minutes_page: page });
      saved.current = page;
      onSaved(next);
      toast.success('Minutes saved');
      return true;
    } catch (e) { toast.error(meetrixError(e)); return false; } finally { setBusy(false); }
  };
  const done = async () => { if (await save()) onClose(); };
  const file = async (format) => {
    try { await minutesFile(session, now(), options, format); } catch { toast.error('The file could not be made. Please try again.'); }
  };
  const button = (icon, text, onClick) => <Button size="sm" variant="outline" onClick={onClick} className="rounded-none">{icon}{text}</Button>;

  // over the whole window: the meeting's own column is too narrow for a page and its ribbon
  return createPortal(
    <div className="fixed inset-0 z-[60] overflow-auto space-y-2 p-3 bg-slate-50 dark:bg-slate-950" role="dialog" aria-modal="true" aria-label="Edit minutes">
      {button(<ChevronLeft className="h-3.5 w-3.5 mr-1" />, 'Back to meeting', done)}
      <WordEditor ref={editor} docs={[{ key: 'minutes', title: `Minutes - ${session.title}`, html: opened }]} note={NOTE}
        options={options} onOptions={setOptions}
        actions={<>
          <Button size="sm" onClick={done} disabled={busy} className="rounded-none text-white" style={{ background: '#16a34a' }}><Check className="h-3.5 w-3.5 mr-1" />Save and continue</Button>
          {button(<Printer className="h-3.5 w-3.5 mr-1" />, 'Print', () => printPage(now(), options, `Minutes - ${session.title}`))}
          {button(<Download className="h-3.5 w-3.5 mr-1" />, 'PDF', () => file('pdf'))}
          {button(<Download className="h-3.5 w-3.5 mr-1" />, 'Word', () => file('docx'))}
        </>} />
    </div>,
    document.body,
  );
}
