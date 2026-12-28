// EngageX · ChatPilot — automatic WhatsApp replies for people who message the firm's chosen number(s):
// pre-drafted messages, a question-and-answer flow, document checklists, quotations and new leads in LeadSense.
// Backend: backend/chatpilot.py (/api/engagex/whatsapp/chatpilot).
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowDown, ArrowUp, ArrowUpToLine, BellRing, Bot, Brain, Briefcase, Hash, CheckCircle2, ClipboardList, FileText, HelpCircle, IdCard, Inbox, ListChecks, Loader2, MessageSquareText,
  Pause, Pencil, Play, Plus, RefreshCw, RotateCcw, Save, Send, Smartphone, Sparkles, Trash2, UserPlus, Users,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import { Switch } from '@/components/ui/switch';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { EmptyState, GuidanceNote, LoadingState, PageBanner } from '@/components/ui/PageKit';
import api from '@/lib/api';
import { engagexApi, engagexError } from '@/lib/engagexApi';
import { normalizeCompanies } from '@/lib/companies';
import { BRAND, ExCard, fmtAgo } from '@/components/engagex/shared';
import WorkBox from '@/components/engagex/WorkBox';

const BASE = '/engagex/whatsapp/chatpilot';
const cp = {
  settings: () => api.get(`${BASE}/settings`, { timeout: 45000 }).then((r) => r.data),
  save: (settings) => api.put(`${BASE}/settings`, { settings }, { timeout: 45000 }).then((r) => r.data),
  chats: (status) => api.get(`${BASE}/chats`, { params: { status }, timeout: 45000 }).then((r) => r.data),
  stats: () => api.get(`${BASE}/stats`, { timeout: 45000 }).then((r) => r.data),
  edit: (id, body) => api.patch(`${BASE}/chats/${encodeURIComponent(id)}`, body, { timeout: 45000 }).then((r) => r.data),
  messages: (id) => api.get(`${BASE}/chats/${encodeURIComponent(id)}/messages`, { timeout: 45000 }).then((r) => r.data),
  learning: () => api.get(`${BASE}/learning`, { timeout: 45000 }).then((r) => r.data),
  teach: (body) => api.post(`${BASE}/learning`, body).then((r) => r.data),
  unlearn: (id) => api.delete(`${BASE}/learning/${encodeURIComponent(id)}`).then((r) => r.data),
  sendChecklist: (body) => api.post(`${BASE}/send-checklist`, body, { timeout: 60000 }).then((r) => r.data),
  checklistPdf: (service) => api.get(`${BASE}/checklist-pdf`, { params: { service }, responseType: 'blob', timeout: 60000 }).then((r) => r.data),
  pause: (id) => api.post(`${BASE}/chats/${encodeURIComponent(id)}/pause`).then((r) => r.data),
  resume: (id) => api.post(`${BASE}/chats/${encodeURIComponent(id)}/resume`).then((r) => r.data),
  simulate: (body) => api.post(`${BASE}/simulate`, body, { timeout: 60000 }).then((r) => r.data),
};

// The pre-drafted messages, grouped in the order a conversation meets them. Any message the server adds later
// and this list does not name still shows (under "Other"), so every message stays editable.
const MESSAGE_GROUPS = [
  { title: 'Start and menu', fields: [
    { key: 'welcome', label: 'Welcome (details asked only when needed)', hint: 'First reply to a new chat. {menu} adds the menu.', tags: ['{name_part}', '{firm_name}', '{menu}'] },
    { key: 'welcome_details', label: 'Welcome (details asked first)', hint: 'First reply when details are asked at the start. The first question follows it.', tags: ['{firm_name}'] },
    { key: 'details_done', label: 'After the details', hint: 'Sent once the details are in, when nothing else was asked yet.', tags: ['{name}', '{menu}'] },
    { key: 'menu', label: 'Menu', hint: 'Shown with the welcome and when someone types MENU.', tags: ['{menu_items}'] },
    { key: 'quick_options', label: 'Options after an answer', hint: 'Added under every automatic answer when "End answers with options" is on.', tags: ['{menu_items}'] },
    { key: 'menu_checklist', label: 'Menu option 1', tags: [] },
    { key: 'menu_quote', label: 'Menu option 2', tags: [] },
    { key: 'menu_requirement', label: 'Menu option 3', tags: [] },
    { key: 'menu_team', label: 'Menu option 4', tags: [] },
  ] },
  { title: 'Details (name, mobile, e-mail)', fields: [
    { key: 'ask_details_together', label: 'Ask for the details in one message', hint: 'When "Ask in one message" is on and two or more details are missing.', tags: ['{details_list}', '{details_example}', '{skip_hint}'] },
    { key: 'ask_name', label: 'Ask for the name', tags: ['{skip_hint}'] },
    { key: 'ask_mobile', label: 'Ask for the mobile number', hint: 'They can reply yes to use the WhatsApp number they wrote from.', tags: ['{name}', '{skip_hint}'] },
    { key: 'ask_email', label: 'Ask for the e-mail', tags: ['{name}', '{skip_hint}'] },
    { key: 'invalid_name', label: 'Name not understood', tags: ['{skip_hint}'] },
    { key: 'invalid_mobile', label: 'Mobile number not valid', tags: ['{skip_hint}'] },
    { key: 'invalid_email', label: 'E-mail not valid', tags: ['{skip_hint}'] },
    { key: 'skip_hint', label: 'The "reply skip" line', hint: 'Added for details that are not required, where {skip_hint} is written.', tags: [] },
  ] },
  { title: 'Checklist', fields: [
    { key: 'pick_service', label: 'Which service?', hint: 'Asked before a checklist or quotation when the service is not clear.', tags: ['{services_list}'] },
    { key: 'checklist_header', label: 'Checklist heading', tags: ['{service}'] },
    { key: 'checklist_empty', label: 'Service with no checklist', tags: ['{service}'] },
    { key: 'checklist_footer', label: 'After the checklist', tags: ['{name}'] },
  ] },
  { title: 'Quotation', fields: [
    { key: 'quote_sent', label: 'Quotation sent', hint: 'Sent after the quotation PDF.', tags: ['{name}', '{service}', '{total}', '{validity_days}'] },
    { key: 'quote_caption', label: 'Caption on the PDF', tags: ['{quotation_no}', '{service}'] },
    { key: 'quote_review', label: 'Quotation being prepared', hint: 'When the team checks quotations first.', tags: ['{name}', '{service}'] },
    { key: 'quote_no_price', label: 'No fixed fee', hint: 'When the service has no fee set, or no company is chosen for quotations.', tags: ['{name}', '{service}'] },
  ] },
  { title: 'Requirement, team and other replies', fields: [
    { key: 'ask_requirement', label: 'Ask for the requirement', tags: [] },
    { key: 'requirement_thanks', label: 'Requirement noted', tags: ['{name}'] },
    { key: 'handoff', label: 'Passed to the team', hint: 'After this, ChatPilot stays quiet in that chat.', tags: ['{name}'] },
    { key: 'owner_alert', label: 'Call alert to you', hint: 'Sent to your own WhatsApp (and alert numbers) when someone asks to be called.', tags: ['{person}', '{call_number}', '{details}', '{reason}', '{last_message}'] },
    { key: 'not_understood', label: "Didn't understand", hint: 'After three of these in a row the chat goes to the team.', tags: [] },
    { key: 'youre_welcome', label: 'Reply to ok / thanks', tags: [] },
    { key: 'file_received', label: 'Photo, document or location received', tags: [] },
    { key: 'voice_received', label: 'Voice message received', tags: [] },
    { key: 'other_received', label: "Message that can't be opened", tags: [] },
    { key: 'stopped', label: 'After STOP', tags: [] },
  ] },
];

const DETAIL_LABEL = { name: 'Name', mobile: 'Mobile number', email: 'E-mail' };

const STEP_LABEL = {
  new: 'Started', idle: 'Answered', menu: 'Menu', pick_service: 'Choosing a service', ask_name: 'Asked for name', ask_email: 'Asked for e-mail', ask_detail: 'Giving details',
  ask_requirement: 'Writing requirement', handoff: 'Waiting for the team', stopped: 'Said STOP',
};

const linesToList = (text) => String(text || '').split('\n').map((x) => x.trim()).filter(Boolean);
const csvToList = (text) => String(text || '').split(',').map((x) => x.trim()).filter(Boolean);

function Field({ label, hint, children }) {
  return (
    <label className="block min-w-0">
      <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">{label}</span>
      {hint ? <span className="mt-0.5 block text-[11px] leading-snug text-slate-500 dark:text-slate-400">{hint}</span> : null}
      <div className="mt-1.5">{children}</div>
    </label>
  );
}

function ToggleRow({ title, hint, checked, onChange, disabled }) {
  return (
    <div className="flex items-start justify-between gap-4 rounded-xl border border-slate-100 p-3 dark:border-slate-700/70">
      <div className="min-w-0"><p className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</p>{hint ? <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{hint}</p> : null}</div>
      <Switch checked={!!checked} onCheckedChange={onChange} disabled={disabled} />
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Try it — the same flow, nothing is sent
// ═════════════════════════════════════════════════════════════════════════════
function Simulator({ settings }) {
  const [log, setLog] = useState([]);
  const [asKnown, setAsKnown] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'nearest' }); }, [log]);

  const send = async (value, reset = false) => {
    const msg = (value ?? text).trim();
    if (!msg && !reset) return;
    setBusy(true);
    if (msg) setLog((l) => [...(reset ? [] : l), { from: 'them', text: msg }]);
    else setLog([]);
    setText('');
    try {
      const res = await cp.simulate({ text: msg, reset, settings, known: asKnown && settings?.answer !== 'everyone' });
      setLog((l) => [...l, ...res.replies.map((r) => ({ from: 'bot', ...r })), ...res.actions.map((a) => ({ from: 'action', text: a }))]);
    } catch (e) {
      toast.error(engagexError(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
      <div className="mx-auto w-full max-w-[360px] rounded-[2rem] border-[6px] border-slate-800 bg-slate-800 p-1 shadow-xl">
        <div className="flex h-[560px] flex-col overflow-hidden rounded-[1.5rem] bg-[#ECE5DD] dark:bg-[#0B141A]">
          <div className="flex items-center gap-2 bg-[#075E54] px-3 py-2.5 text-white">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-white/20"><Bot className="h-4 w-4" /></div>
            <div className="min-w-0 flex-1"><p className="truncate text-xs font-semibold">{settings?.firm_name || 'Your firm'}</p><p className="text-[10px] text-white/70">ChatPilot · test chat</p></div>
            <button type="button" onClick={() => send('', true)} className="rounded-md p-1 hover:bg-white/10" title="Start over" aria-label="Start over"><RotateCcw className="h-4 w-4" /></button>
          </div>
          <div className="flex-1 space-y-2 overflow-y-auto p-3">
            {!log.length ? <p className="mx-auto mt-10 max-w-[240px] rounded-lg bg-white/80 p-3 text-center text-[12px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">Type a message the way a customer would, e.g. <b>Hi</b> or <b>documents for GST registration</b>.</p> : null}
            {log.map((m, i) => (
              m.from === 'action' ? (
                <div key={i} className="mx-auto flex max-w-[92%] items-start gap-1.5 rounded-md bg-amber-50 px-2 py-1 text-[11px] text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"><Sparkles className="mt-0.5 h-3 w-3 shrink-0" />{m.text}</div>
              ) : (
                <div key={i} className={`max-w-[85%] whitespace-pre-wrap break-words rounded-lg p-2 text-[12.5px] leading-snug shadow-sm ${m.from === 'them' ? 'ml-auto rounded-tr-none bg-[#DCF8C6] text-slate-900' : 'rounded-tl-none bg-white text-slate-900 dark:bg-[#202C33] dark:text-slate-100'}`}>
                  {m.type === 'document' ? <div className="mb-1 flex items-center gap-2 rounded-md bg-black/5 p-1.5 dark:bg-white/10"><FileText className="h-4 w-4 text-rose-600" /><span className="truncate text-[11px]">{m.filename}</span></div> : null}
                  {m.type === 'document' && m.text === '(quotation PDF)' ? null : m.text?.replace(/\*(.+?)\*/g, '$1')}
                </div>
              )
            ))}
            {busy ? <div className="w-14 rounded-lg bg-white p-2 text-center text-slate-400 dark:bg-[#202C33]"><Loader2 className="mx-auto h-4 w-4 animate-spin" /></div> : null}
            <div ref={endRef} />
          </div>
          <form className="flex items-center gap-2 bg-[#F0F0F0] p-2 dark:bg-[#1F2C34]" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message" className="h-9 rounded-full bg-white text-sm dark:bg-[#2A3942]" disabled={busy} />
            <Button type="submit" size="icon" className="h-9 w-9 shrink-0 rounded-full bg-[#00A884] hover:bg-[#029272]" disabled={busy || !text.trim()} aria-label="Send"><Send className="h-4 w-4" /></Button>
          </form>
        </div>
      </div>
      <div className="space-y-3">
        {settings?.answer !== 'everyone' ? (
          <ToggleRow title="Test as a known client" hint="See what an existing client gets. Changing this starts the test chat over." checked={asKnown} onChange={(v) => { setAsKnown(v); setLog([]); cp.simulate({ text: '', reset: true, settings }).catch(() => {}); }} />
        ) : null}
        <GuidanceNote>This test chat uses the settings on this page, including changes you have not saved yet. Nothing is sent on WhatsApp, and no lead or quotation is created. Yellow notes show what would happen in a real chat.</GuidanceNote>
        <div>
          <p className="mb-2 text-xs font-semibold text-slate-600 dark:text-slate-300">Try these</p>
          <div className="flex flex-wrap gap-2">
            {['Hi', 'Name: Priya Mehta, priya@example.com', 'Ramesh Shah', 'yes', 'skip', '1', '#gst', '#checklist', 'What documents are required for GST registration?', 'What are your fees for trademark registration?', 'I want to start a private limited company with my brother next month', 'Please call me', 'MENU', 'STOP'].map((s) => (
              <button key={s} type="button" disabled={busy} onClick={() => send(s)} className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-700 hover:border-emerald-400 hover:text-emerald-700 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">{s}</button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Chats
// ═════════════════════════════════════════════════════════════════════════════
function EditChatDialog({ chat, services, onClose, onSaved }) {
  const [form, setForm] = useState({});
  const [msgs, setMsgs] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (!chat) return;
    setForm({ name: chat.name || '', mobile: chat.mobile ? `+${chat.mobile}` : '', email: chat.email || '', service: chat.service || '', note: chat.note || '' });
    setMsgs(null);
    cp.messages(chat.id).then((d) => setMsgs(d.messages || [])).catch(() => setMsgs([]));
  }, [chat]);
  const save = async () => {
    setSaving(true);
    try {
      const r = await cp.edit(chat.id, form);
      toast.success(r.lead_updated ? 'Saved. The lead in LeadSense is updated too.' : 'Saved.');
      onSaved();
    } catch (e) {
      toast.error(engagexError(e));
    } finally {
      setSaving(false);
    }
  };
  const by = { person: 'Customer', chatpilot: 'ChatPilot', team: 'Team', documents_depot: 'Documents Depot' };
  return (
    <Dialog open={!!chat} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Chat record · +{chat?.phone}</DialogTitle>
          <DialogDescription>Correct what ChatPilot saved. The lead in LeadSense, and a quotation still in draft, get the same changes.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-5 md:grid-cols-2">
          <div className="space-y-3">
            <Field label="Name"><Input value={form.name || ''} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder={chat?.wa_name ? `WhatsApp name: ${chat.wa_name}` : ''} /></Field>
            <Field label="Mobile to call" hint={`They wrote from +${chat?.phone || ''}.`}><Input value={form.mobile || ''} onChange={(e) => setForm({ ...form, mobile: e.target.value })} placeholder="98250 12345" /></Field>
            <Field label="E-mail"><Input type="email" value={form.email || ''} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
            <Field label="Service">
              <Select value={form.service || 'none'} onValueChange={(v) => setForm({ ...form, service: v === 'none' ? '' : v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="none">Not known</SelectItem>{services.map((x) => <SelectItem key={x.name} value={x.name}>{x.name}</SelectItem>)}{form.service && !services.some((x) => x.name === form.service) ? <SelectItem value={form.service}>{form.service}</SelectItem> : null}</SelectContent>
              </Select>
            </Field>
            <Field label="Note" hint="Also added to the lead's notes."><Textarea rows={3} value={form.note || ''} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
            {chat?.edited_at ? <p className="text-[11px] text-slate-500">Last corrected {fmtAgo(chat.edited_at)}{chat.edited_by ? ` by ${chat.edited_by}` : ''}.</p> : null}
          </div>
          <div className="min-w-0">
            <p className="mb-2 text-xs font-semibold text-slate-700 dark:text-slate-200">Conversation</p>
            <div className="max-h-[420px] space-y-2 overflow-y-auto rounded-xl bg-[#ECE5DD] p-3 dark:bg-[#0B141A]">
              {msgs === null ? <Loader2 className="mx-auto my-6 h-5 w-5 animate-spin text-slate-400" /> : !msgs.length ? <p className="py-6 text-center text-xs text-slate-500">No messages saved for this chat.</p> : msgs.map((m, i) => (
                <div key={i} className={`max-w-[88%] whitespace-pre-wrap break-words rounded-lg p-2 text-[12px] leading-snug shadow-sm ${m.direction === 'in' ? 'bg-white text-slate-900 dark:bg-[#202C33] dark:text-slate-100' : 'ml-auto bg-[#DCF8C6] text-slate-900'}`}>
                  <p className="mb-0.5 text-[10px] font-semibold text-slate-500">{by[m.by] || 'Team'} · {fmtAgo(m.at)}</p>
                  {m.filename ? <p className="mb-1 flex items-center gap-1 text-[11px]"><FileText className="h-3 w-3 text-rose-600" />{m.filename}</p> : null}
                  {String(m.body || '').replace(/\*(.+?)\*/g, '$1')}
                </div>
              ))}
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={saving} className="bg-emerald-600 hover:bg-emerald-700">{saving ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Save className="mr-1.5 h-4 w-4" />}Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const INTENT_LABEL = {
  checklist: 'Documents checklist', quote: 'Quotation', requirement: 'A requirement (save as a lead)', team: 'Talk to the team (alert me)',
  menu: 'A greeting (show the menu)', answer: 'Reply with my answer', ignore: 'Ignore it (no reply)',
};

function TeachRow({ item, services, onDone }) {
  const [intent, setIntent] = useState('');
  const [service, setService] = useState('');
  const [answer, setAnswer] = useState('');
  const [busy, setBusy] = useState(false);
  const teach = async () => {
    setBusy(true);
    try {
      await cp.teach({ phrase: item.text, meaning: { intent, service: service || undefined, answer: answer || undefined } });
      toast.success('Learned. ChatPilot will understand this from the next message.');
      onDone();
    } catch (e) {
      toast.error(engagexError(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-3 rounded-xl border border-slate-200 p-3 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)_auto] md:items-start dark:border-slate-700">
      <div className="min-w-0"><p className="break-words text-sm font-semibold">“{item.text}”</p><p className="mt-0.5 text-[11px] text-slate-500">{item.count > 1 ? `${item.count} times · ` : ''}{fmtAgo(item.last_at)}{item.from ? ` · ${item.from}` : ''}</p></div>
      <Select value={intent || 'none'} onValueChange={(v) => setIntent(v === 'none' ? '' : v)}>
        <SelectTrigger><SelectValue placeholder="This means…" /></SelectTrigger>
        <SelectContent><SelectItem value="none" disabled>This means…</SelectItem>{Object.entries(INTENT_LABEL).map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent>
      </Select>
      {intent === 'checklist' || intent === 'quote' ? (
        <Select value={service || 'none'} onValueChange={(v) => setService(v === 'none' ? '' : v)}>
          <SelectTrigger><SelectValue placeholder="For which service" /></SelectTrigger>
          <SelectContent><SelectItem value="none">Ask them which service</SelectItem>{services.map((x) => <SelectItem key={x.name} value={x.name}>{x.name}</SelectItem>)}</SelectContent>
        </Select>
      ) : intent === 'answer' ? <Textarea rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Your answer" /> : <div />}
      <Button size="sm" onClick={teach} disabled={busy || !intent || (intent === 'answer' && !answer.trim())} className="bg-indigo-600 hover:bg-indigo-700">{busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Brain className="mr-1.5 h-3.5 w-3.5" />}Teach</Button>
    </div>
  );
}

function LearningPanel({ services }) {
  const [data, setData] = useState(null);
  const load = useCallback(() => { cp.learning().then(setData).catch((e) => { setData({ learned: [], unknown: [] }); toast.error(engagexError(e)); }); }, []);
  useEffect(() => { load(); }, [load]);
  const forget = async (id) => {
    try { await cp.unlearn(id); toast.success('Removed.'); load(); } catch (e) { toast.error(engagexError(e)); }
  };
  if (!data) return <LoadingState label="Loading what ChatPilot learned…" />;
  return (
    <div className="space-y-5">
      <ExCard icon={HelpCircle} title="Messages ChatPilot did not understand" color={BRAND.amber} description="Tell ChatPilot what each one means. It uses it from the next message on - for anyone who writes the same thing, even worded a little differently."
        actions={<Button size="sm" variant="outline" onClick={load}><RefreshCw className="mr-1.5 h-3.5 w-3.5" />Refresh</Button>}>
        {!data.unknown.length ? <EmptyState icon={CheckCircle2} title="Nothing to teach" hint="Every recent message was understood." /> : (
          <div className="space-y-2">{data.unknown.map((u) => <TeachRow key={u.text} item={u} services={services} onDone={load} />)}</div>
        )}
      </ExCard>
      <ExCard icon={Brain} title="What ChatPilot has learned" color={BRAND.email} description="Taught by your team, or learned when someone rephrased a message ChatPilot did not understand. Remove anything that is wrong.">
        {!data.learned.length ? <EmptyState icon={Brain} title="Nothing learned yet" hint="It learns as people write in, and from what you teach above." /> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500"><tr><th className="py-2 pr-3">Message</th><th className="py-2 pr-3">Means</th><th className="py-2 pr-3">How</th><th className="py-2 pr-3">Used</th><th /></tr></thead>
              <tbody>
                {data.learned.map((l) => (
                  <tr key={l.id} className="border-t border-slate-100 align-top dark:border-slate-700/70">
                    <td className="max-w-[300px] py-2.5 pr-3"><p className="break-words">“{l.phrase}”</p></td>
                    <td className="py-2.5 pr-3 text-xs">{INTENT_LABEL[l.meaning?.intent] || l.meaning?.intent}{l.meaning?.service ? ` · ${l.meaning.service}` : ''}{l.meaning?.answer ? <p className="mt-0.5 line-clamp-2 text-slate-500">{l.meaning.answer}</p> : null}</td>
                    <td className="py-2.5 pr-3"><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${l.source === 'team' ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-200' : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'}`}>{l.source === 'team' ? `Taught${l.by ? ` by ${l.by}` : ''}` : 'Learned from a chat'}</span></td>
                    <td className="py-2.5 pr-3 text-xs text-slate-500">{l.hits || 0}×</td>
                    <td className="py-2.5 text-right"><Button size="icon" variant="ghost" className="text-rose-600" onClick={() => forget(l.id)} aria-label="Remove"><Trash2 className="h-4 w-4" /></Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </ExCard>
    </div>
  );
}

function SendChecklistCard({ services, sessions, defaultSession }) {
  const [form, setForm] = useState({ session_id: '', to: '', service: '', note: '' });
  const [busy, setBusy] = useState(false);
  const sessionId = form.session_id || defaultSession || sessions[0]?.session_id || '';
  const send = async () => {
    setBusy(true);
    try {
      const r = await cp.sendChecklist({ ...form, session_id: sessionId });
      toast.success(`Checklist for ${r.service} sent to +${r.to}.`);
      setForm({ ...form, to: '', note: '' });
    } catch (e) {
      toast.error(engagexError(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <ExCard icon={ClipboardList} title="Send a checklist now" color={BRAND.email} description="A shortcut for the team: send any service's documents checklist to a number at once. In WhatsApp Hub you can also reply with a shortcut such as #gst.">
      <div className="grid gap-3 md:grid-cols-[1fr_1fr_1.2fr_auto] md:items-end">
        <Field label="From">
          <Select value={sessionId || 'none'} onValueChange={(v) => setForm({ ...form, session_id: v })}>
            <SelectTrigger><SelectValue placeholder="WhatsApp number" /></SelectTrigger>
            <SelectContent>{sessions.length ? sessions.map((x) => <SelectItem key={x.session_id} value={x.session_id}>{x.label}</SelectItem>) : <SelectItem value="none" disabled>No number connected</SelectItem>}</SelectContent>
          </Select>
        </Field>
        <Field label="To (mobile)"><Input value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} placeholder="98250 12345" /></Field>
        <Field label="Service">
          <Select value={form.service || 'none'} onValueChange={(v) => setForm({ ...form, service: v === 'none' ? '' : v })}>
            <SelectTrigger><SelectValue placeholder="Choose a service" /></SelectTrigger>
            <SelectContent><SelectItem value="none" disabled>Choose a service</SelectItem>{services.map((x) => <SelectItem key={x.name} value={x.name}>{x.name}{x.shortcut ? `  ${x.shortcut}` : ''}</SelectItem>)}</SelectContent>
          </Select>
        </Field>
        <Button onClick={send} disabled={busy || !form.to.trim() || !form.service || !sessionId} className="bg-emerald-600 hover:bg-emerald-700">{busy ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Send className="mr-1.5 h-4 w-4" />}Send</Button>
        <div className="md:col-span-4"><Field label="Line above the checklist (optional)"><Input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="Hello Mr. Shah, as discussed:" /></Field></div>
      </div>
    </ExCard>
  );
}

function ChatsPanel({ services }) {
  const [filter, setFilter] = useState('all');
  const [rows, setRows] = useState(null);
  const [editing, setEditing] = useState(null);
  const load = useCallback(() => {
    cp.chats(filter).then((d) => setRows(d.chats || [])).catch((e) => { setRows([]); toast.error(engagexError(e)); });
  }, [filter]);
  useEffect(() => { setRows(null); load(); }, [load]);
  const act = async (fn, id, msg) => {
    try { await fn(id); toast.success(msg); load(); } catch (e) { toast.error(engagexError(e)); }
  };
  return (
    <ExCard icon={Inbox} title="Chats ChatPilot answered" description="Who wrote, the details they gave, and the lead it created. Edit a record to correct it; pause a chat to answer it yourself from WhatsApp Hub."
      actions={<>
        <Select value={filter} onValueChange={setFilter}><SelectTrigger className="h-8 w-[180px] text-xs"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">All chats</SelectItem><SelectItem value="handoff">Waiting for the team</SelectItem><SelectItem value="paused">Paused or stopped</SelectItem></SelectContent></Select>
        <Button size="sm" variant="outline" onClick={load}><RefreshCw className="mr-1.5 h-3.5 w-3.5" />Refresh</Button>
      </>} padded={false}>
      {rows === null ? <div className="p-6"><LoadingState label="Loading chats…" /></div> : !rows.length ? <div className="p-6"><EmptyState icon={MessageSquareText} title="No chats yet" hint="When someone messages a ChatPilot number, the conversation shows here." /></div> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wide text-slate-500 dark:bg-slate-900/40"><tr><th className="px-4 py-2.5">Person</th><th className="px-4 py-2.5">Service</th><th className="px-4 py-2.5">Status</th><th className="px-4 py-2.5">Last message</th><th className="px-4 py-2.5">Lead / quotation</th><th className="px-4 py-2.5 text-right">Action</th></tr></thead>
            <tbody>
              {rows.map((c) => {
                const off = c.paused || c.stopped;
                return (
                  <tr key={c.id} className="border-t border-slate-100 align-top dark:border-slate-700/70">
                    <td className="px-4 py-3"><p className="font-semibold text-slate-800 dark:text-slate-100">{c.name || 'Unknown'}</p><p className="text-xs text-slate-500">+{c.phone}</p>{c.mobile && c.mobile !== c.phone ? <p className="text-[11px] text-slate-500">Call: +{c.mobile}</p> : null}{c.email ? <p className="truncate text-[11px] text-slate-500">{c.email}</p> : null}</td>
                    <td className="px-4 py-3 text-xs">{c.service || '—'}{c.checklists?.length ? <p className="mt-0.5 text-[11px] text-emerald-700 dark:text-emerald-300">Checklist sent</p> : null}</td>
                    <td className="px-4 py-3"><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${c.step === 'handoff' ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200' : off ? 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300' : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'}`}>{c.paused ? 'Paused' : STEP_LABEL[c.step] || c.step}</span></td>
                    <td className="max-w-[260px] px-4 py-3 text-xs text-slate-600 dark:text-slate-300"><p className="line-clamp-2">{c.last_text}</p><p className="mt-0.5 text-[11px] text-slate-400">{fmtAgo(c.last_in_at)}</p></td>
                    <td className="px-4 py-3 text-xs">{c.lead_id ? <Link to="/leads" className="font-semibold text-emerald-700 hover:underline dark:text-emerald-300">In LeadSense</Link> : '—'}{c.quotation_no ? <p className="mt-0.5"><Link to="/quotations" className="text-indigo-600 hover:underline dark:text-indigo-300">{c.quotation_no}</Link></p> : null}</td>
                    <td className="space-x-1.5 whitespace-nowrap px-4 py-3 text-right">
                      <Button size="sm" variant="outline" onClick={() => setEditing(c)}><Pencil className="mr-1 h-3.5 w-3.5" />Edit</Button>
                      {off || c.step === 'handoff'
                        ? <Button size="sm" variant="outline" onClick={() => act(cp.resume, c.id, 'ChatPilot will answer this chat again.')}><Play className="mr-1 h-3.5 w-3.5" />Resume</Button>
                        : <Button size="sm" variant="outline" onClick={() => act(cp.pause, c.id, 'ChatPilot is paused for this chat.')}><Pause className="mr-1 h-3.5 w-3.5" />Pause</Button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <EditChatDialog chat={editing} services={services} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />
    </ExCard>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Page
// ═════════════════════════════════════════════════════════════════════════════
export default function EngageXChatPilot() {
  const [data, setData] = useState(null);
  const [s, setS] = useState(null);
  const [saved, setSaved] = useState('');
  const [sessions, setSessions] = useState([]);
  const [companies, setCompanies] = useState([]);
  const [stats, setStats] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('setup');

  const load = useCallback(async () => {
    setError('');
    try {
      const d = await cp.settings();
      setData(d);
      setS(d.settings);
      setSaved(JSON.stringify(d.settings));
    } catch (e) {
      setError(engagexError(e));
    }
    engagexApi.whatsappSessions().then((r) => setSessions(r.sessions || [])).catch(() => setSessions([]));
    api.get('/companies').then((r) => setCompanies(normalizeCompanies(r))).catch(() => setCompanies([]));
    cp.stats().then(setStats).catch(() => setStats(null));
  }, []);
  useEffect(() => { load(); }, [load]);

  const canManage = !!data?.can_manage;
  const dirty = s && JSON.stringify(s) !== saved;
  const set = (patch) => setS((prev) => ({ ...prev, ...patch }));
  const setMsg = (key, value) => setS((prev) => ({ ...prev, messages: { ...prev.messages, [key]: value } }));
  const moveService = (i, to) => setS((prev) => {
    const list = [...prev.services];
    if (to < 0 || to >= list.length || to === i) return prev;
    const [item] = list.splice(i, 1);
    list.splice(to, 0, item);
    return { ...prev, services: list };
  });
  const setService = (i, patch) => setS((prev) => ({ ...prev, services: prev.services.map((x, j) => (j === i ? { ...x, ...patch } : x)) }));
  const setFaq = (i, patch) => setS((prev) => ({ ...prev, faqs: prev.faqs.map((x, j) => (j === i ? { ...x, ...patch } : x)) }));

  const save = async () => {
    if (s.enabled && !s.session_ids.length) { toast.error('Choose at least one WhatsApp number first.'); setTab('setup'); return; }
    setSaving(true);
    try {
      const r = await cp.save(s);
      setS(r.settings);
      setSaved(JSON.stringify(r.settings));
      toast.success(r.settings.enabled ? 'Saved. ChatPilot is answering on the chosen number(s).' : 'Saved. ChatPilot is off.');
    } catch (e) {
      toast.error(engagexError(e));
    } finally {
      setSaving(false);
    }
  };

  const counts = stats?.counts || {};
  const chosen = useMemo(() => sessions.filter((x) => s?.session_ids?.includes(x.session_id)), [sessions, s]);
  const pricedCount = (s?.services || []).filter((x) => x.enabled && x.price > 0).length;
  const messageGroups = useMemo(() => {
    const named = new Set(MESSAGE_GROUPS.flatMap((g) => g.fields.map((f) => f.key)));
    const extra = Object.keys(data?.defaults?.messages || {}).filter((k) => !named.has(k)).map((k) => ({ key: k, label: k.replace(/_/g, ' '), tags: [] }));
    return extra.length ? [...MESSAGE_GROUPS, { title: 'Other', fields: extra }] : MESSAGE_GROUPS;
  }, [data]);
  const setDetail = (i, patch) => setS((prev) => ({ ...prev, details: prev.details.map((d, j) => (j === i ? { ...d, ...patch } : d)) }));
  const moveDetail = (i, dir) => setS((prev) => {
    const list = [...prev.details];
    const j = i + dir;
    if (j < 0 || j >= list.length) return prev;
    [list[i], list[j]] = [list[j], list[i]];
    return { ...prev, details: list };
  });

  const downloadChecklist = async (sv) => {
    try {
      const url = URL.createObjectURL(await cp.checklistPdf(sv.id));
      const link = document.createElement('a');
      link.href = url;
      link.download = `${(sv.checklist_name || sv.name).replace(/[^A-Za-z0-9 .-]+/g, ' ').replace(/\s+/g, ' ').trim()} - Document Checklist.pdf`;
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch {
      toast.error('The PDF could not be made. Save your changes first if you have just added this service.');
    }
  };

  if (error) return <div className="space-y-5"><PageBanner icon={Bot} eyebrow="EngageX · ChatPilot" title="ChatPilot" subtitle="Automatic WhatsApp replies" /><GuidanceNote tone="warning">{error} <button type="button" className="font-semibold underline" onClick={load}>Retry</button></GuidanceNote></div>;
  if (!s) return <LoadingState label="Loading ChatPilot…" />;

  return (
    <div className="w-full min-w-0 space-y-5 pb-24">
      <PageBanner icon={Bot} eyebrow="EngageX · ChatPilot" title="ChatPilot — WhatsApp automation"
        subtitle="Answers people who message your chosen WhatsApp number: greets them, asks the right questions, sends the documents checklist and a quotation, and adds them to LeadSense."
      />
      <div className={`flex flex-wrap items-center gap-2 rounded-xl border px-4 py-3 text-sm ${s.enabled ? 'border-emerald-200 bg-emerald-50/60 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/20 dark:text-emerald-200' : 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-300'}`}>
        <span className={`h-2.5 w-2.5 rounded-full ${s.enabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
        <b>{s.enabled ? 'ChatPilot is on' : 'ChatPilot is off'}</b>
        <span>{s.enabled ? `Answering on ${chosen.map((x) => x.label).join(', ') || `${s.session_ids.length} number(s)`}.` : 'Nobody gets automatic replies until an Admin switches it on in Setup.'}</span>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {[
          { icon: MessageSquareText, label: 'Chats started', value: counts.chat_started, color: BRAND.whatsapp },
          { icon: UserPlus, label: 'New leads', value: counts.lead_created, color: BRAND.teal },
          { icon: ClipboardList, label: 'Checklists sent', value: counts.checklist_sent, color: BRAND.email },
          { icon: FileText, label: 'Quotations', value: counts.quotation_created, color: BRAND.amber },
          { icon: Users, label: 'Waiting for the team', value: counts.waiting, color: BRAND.danger },
        ].map((k) => (
          <div key={k.label} className="flex items-center gap-3 rounded-2xl border border-slate-100 bg-white p-4 shadow-sm dark:border-slate-700/80 dark:bg-slate-800/60">
            <div className="rounded-xl p-2" style={{ background: `${k.color}18` }}><k.icon className="h-5 w-5" style={{ color: k.color }} /></div>
            <div className="min-w-0"><p className="truncate text-[11px] font-semibold text-slate-500">{k.label} · 30 days</p><p className="text-xl font-bold text-slate-800 dark:text-slate-100">{k.value ?? '—'}</p></div>
          </div>
        ))}
      </div>

      {!canManage ? <GuidanceNote>Only an Admin can change ChatPilot. You can look at the settings, try the flow and manage chats.</GuidanceNote> : null}

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex h-auto flex-wrap justify-start gap-1 cp-tabs">
          <TabsTrigger value="setup"><Smartphone className="mr-1.5 h-4 w-4" />Setup</TabsTrigger>
          <TabsTrigger value="messages"><MessageSquareText className="mr-1.5 h-4 w-4" />Messages</TabsTrigger>
          <TabsTrigger value="services"><ListChecks className="mr-1.5 h-4 w-4" />Services &amp; checklists</TabsTrigger>
          <TabsTrigger value="faqs"><HelpCircle className="mr-1.5 h-4 w-4" />Common questions</TabsTrigger>
          <TabsTrigger value="learning"><Brain className="mr-1.5 h-4 w-4" />Learning</TabsTrigger>
          <TabsTrigger value="try"><Sparkles className="mr-1.5 h-4 w-4" />Try it</TabsTrigger>
          <TabsTrigger value="chats"><Inbox className="mr-1.5 h-4 w-4" />Chats</TabsTrigger>
          <TabsTrigger value="workbox"><Briefcase className="mr-1.5 h-4 w-4" />WorkBox</TabsTrigger>
        </TabsList>

        {/* ── Setup ── */}
        <TabsContent value="setup" className="mt-4 space-y-5">
          <ExCard icon={Bot} title="Switch on" color={BRAND.whatsapp} description="ChatPilot only answers one-to-one chats on the numbers you choose. Groups are never answered.">
            <div className="space-y-4">
              <ToggleRow title={s.enabled ? 'ChatPilot is on' : 'ChatPilot is off'} hint="When it is off, nobody gets an automatic reply." checked={s.enabled} onChange={(v) => set({ enabled: v })} disabled={!canManage} />
              <Field label="Answer on these WhatsApp numbers" hint="Numbers are connected in EngageX › WhatsApp Hub.">
                {!sessions.length ? <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500 dark:bg-slate-900/40">No WhatsApp number is connected yet. <Link to="/engagex/whatsapp" className="font-semibold text-emerald-700 underline">Connect one in WhatsApp Hub</Link>.</p> : (
                  <div className="grid gap-2 sm:grid-cols-2">
                    {sessions.map((x) => (
                      <label key={x.session_id} className="flex cursor-pointer items-center gap-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                        <Checkbox checked={s.session_ids.includes(x.session_id)} disabled={!canManage}
                          onCheckedChange={(v) => set({ session_ids: v ? [...s.session_ids, x.session_id] : s.session_ids.filter((y) => y !== x.session_id) })} />
                        <div className="min-w-0"><p className="truncate text-sm font-semibold">{x.label}</p><p className="text-xs text-slate-500">{x.phone ? `+${x.phone}` : x.session_id} · {x.connected ? <span className="text-emerald-600">connected</span> : <span className="text-rose-600">not connected</span>}</p></div>
                      </label>
                    ))}
                  </div>
                )}
              </Field>
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="Who gets automatic replies" hint="Known numbers are your clients (company phone or a contact person) and your team members.">
                  <Select value={s.answer} onValueChange={(v) => set({ answer: v })} disabled={!canManage}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="everyone">Everyone who messages</SelectItem>
                      <SelectItem value="known_on_request">Unknown numbers: full ChatPilot · Known: only when they ask for documents or a quotation</SelectItem>
                      <SelectItem value="new_only">Only unknown numbers (never reply to known numbers)</SelectItem>
                    </SelectContent>
                  </Select>
                  {s.answer === 'known_on_request' ? <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">A known client gets no greeting or menu. If they ask for documents or a fee, ChatPilot sends the checklist or quotation at once, without asking their details, and no lead is made.</p> : null}
                  {s.answer === 'new_only' ? <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">Known numbers get nothing automatic, except when they send a checklist shortcut such as #gst.</p> : null}
                </Field>
                <Field label="Firm name in messages" hint="Used for {firm_name}.">
                  <Input value={s.firm_name} onChange={(e) => set({ firm_name: e.target.value })} disabled={!canManage} />
                </Field>
                <Field label="Stay quiet after a team reply (hours)" hint="When someone replies to the chat from WhatsApp Hub, ChatPilot stops answering it for this long.">
                  <Input type="number" min={0} max={168} value={s.human_pause_hours} onChange={(e) => set({ human_pause_hours: Number(e.target.value) })} disabled={!canManage} />
                </Field>
                <Field label="Start over after silence (hours)" hint="A person writing again after this gap gets the welcome again.">
                  <Input type="number" min={1} max={720} value={s.restart_hours} onChange={(e) => set({ restart_hours: Number(e.target.value) })} disabled={!canManage} />
                </Field>
              </div>
              <Field label="Never answer these numbers" hint="One per line, e.g. staff, family or vendors.">
                <Textarea rows={3} value={(s.blocked_numbers || []).join('\n')} onChange={(e) => set({ blocked_numbers: linesToList(e.target.value) })} disabled={!canManage} placeholder="98250 12345" />
              </Field>
            </div>
          </ExCard>

          <ExCard icon={IdCard} title="Details to collect" color={BRAND.email} description="What ChatPilot asks for, in this order. Use the arrows to change the order. A required detail cannot be skipped.">
            <div className="space-y-4">
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="When to ask">
                  <Select value={s.details_when} onValueChange={(v) => set({ details_when: v })} disabled={!canManage}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent><SelectItem value="start">At the start of every new chat, before anything else</SelectItem><SelectItem value="needed">Only before a quotation or a requirement</SelectItem></SelectContent>
                  </Select>
                </Field>
                <ToggleRow title="Use the WhatsApp profile name" hint="Take the name shown on WhatsApp instead of asking. Profile names are often nicknames." checked={s.use_whatsapp_name} onChange={(v) => set({ use_whatsapp_name: v })} disabled={!canManage} />
                <ToggleRow title="Ask in one message" hint="Ask for all missing details together (Name: … E-mail: …). Whatever they send is read, in any order." checked={s.details_together} onChange={(v) => set({ details_together: v })} disabled={!canManage} />
                <ToggleRow title="End answers with options" hint="Every automatic answer ends with the numbered options, so there is always a reply to tap." checked={s.show_options} onChange={(v) => set({ show_options: v })} disabled={!canManage} />
              </div>
              <ol className="space-y-2">
                {s.details.map((d, i) => (
                  <li key={d.key} className={`flex flex-wrap items-center gap-3 rounded-xl border p-3 ${d.enabled ? 'border-slate-200 dark:border-slate-700' : 'border-dashed border-slate-200 opacity-60 dark:border-slate-700'}`}>
                    <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 text-xs font-bold text-white">{i + 1}</span>
                    <span className="min-w-[130px] flex-1 text-sm font-semibold">{DETAIL_LABEL[d.key]}{d.key === 'name' && s.use_whatsapp_name ? <span className="ml-2 text-[11px] font-normal text-slate-500">(asked only when WhatsApp has no name)</span> : null}{d.key === 'mobile' ? <span className="ml-2 text-[11px] font-normal text-slate-500">(yes = the WhatsApp number)</span> : null}</span>
                    <label className="flex items-center gap-2 text-xs"><Switch checked={d.enabled} onCheckedChange={(v) => setDetail(i, { enabled: v })} disabled={!canManage} />Ask</label>
                    <label className="flex items-center gap-2 text-xs"><Checkbox checked={d.required} onCheckedChange={(v) => setDetail(i, { required: !!v })} disabled={!canManage || !d.enabled} />Required</label>
                    <div className="flex gap-1">
                      <Button size="icon" variant="ghost" className="h-7 w-7" disabled={!canManage || i === 0} onClick={() => moveDetail(i, -1)} aria-label={`Move ${DETAIL_LABEL[d.key]} up`}><ArrowUp className="h-4 w-4" /></Button>
                      <Button size="icon" variant="ghost" className="h-7 w-7" disabled={!canManage || i === s.details.length - 1} onClick={() => moveDetail(i, 1)} aria-label={`Move ${DETAIL_LABEL[d.key]} down`}><ArrowDown className="h-4 w-4" /></Button>
                    </div>
                  </li>
                ))}
              </ol>
              <p className="text-xs text-slate-500 dark:text-slate-400">The questions themselves are on the Messages tab. Everything a person gives here is saved on the chat and on their lead, and can be corrected on the Chats tab.</p>
            </div>
          </ExCard>

          <ExCard icon={BellRing} title="Call alerts" color={BRAND.danger} description="When someone writes &quot;please call me&quot; (or ChatPilot passes the chat to the team), you get a WhatsApp message with their name and number.">
            <div className="grid gap-4 md:grid-cols-2">
              <ToggleRow title="Message my own WhatsApp" hint="Sent from the ChatPilot number to itself (WhatsApp's &quot;message yourself&quot;)." checked={s.alert_self} onChange={(v) => set({ alert_self: v })} disabled={!canManage} />
              <Field label="Also alert these numbers" hint="Up to 5, one per line - e.g. the partner's or manager's mobile.">
                <Textarea rows={3} value={(s.alert_numbers || []).join('\n')} onChange={(e) => set({ alert_numbers: e.target.value.split('\n') })} onBlur={(e) => set({ alert_numbers: linesToList(e.target.value) })} disabled={!canManage} placeholder="98250 12345" />
              </Field>
            </div>
          </ExCard>

          <ExCard icon={FileText} title="Quotations and leads" color={BRAND.amber} description="A quotation is created in Quotations from the fee you set for the service, then sent here as a PDF.">
            <div className="space-y-4">
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="Issue quotations from" hint="The company profile (letterhead, GST, bank) used in Quotations.">
                  <Select value={s.quotation_company_id || 'none'} onValueChange={(v) => set({ quotation_company_id: v === 'none' ? '' : v })} disabled={!canManage}>
                    <SelectTrigger><SelectValue placeholder="Choose a company" /></SelectTrigger>
                    <SelectContent><SelectItem value="none">No company: the team sends quotations</SelectItem>{companies.map((c) => <SelectItem key={c.id} value={c.id}>{c.name || c.company_name}</SelectItem>)}</SelectContent>
                  </Select>
                </Field>
                <Field label="When a quotation is ready">
                  <Select value={s.quote_mode} onValueChange={(v) => set({ quote_mode: v })} disabled={!canManage}><SelectTrigger><SelectValue /></SelectTrigger><SelectContent><SelectItem value="send">Send the PDF on WhatsApp at once</SelectItem><SelectItem value="review">Keep it as a draft for the team to check and send</SelectItem></SelectContent></Select>
                </Field>
              </div>
              {s.quotation_company_id && !pricedCount ? <GuidanceNote tone="warning">No service has a fee yet, so the team will send every quotation. Set fees under Services &amp; checklists.</GuidanceNote> : null}
              <div className="grid gap-3 md:grid-cols-3">
                <ToggleRow title="Understand messages with AI" hint="Reads typos, Hindi, Gujarati and free wording. It only picks from your services, checklists and questions; the message text is sent to the AI service." checked={s.ai} onChange={(v) => set({ ai: v })} disabled={!canManage} />
                <ToggleRow title="Learn from conversations" hint="When someone rephrases after ChatPilot did not understand, the first wording is learned. See the Learning tab." checked={s.learning} onChange={(v) => set({ learning: v })} disabled={!canManage} />
                <ToggleRow title="Add leads to LeadSense" hint="One lead per phone number; a returning person updates it." checked={s.create_leads} onChange={(v) => set({ create_leads: v })} disabled={!canManage} />
                <ToggleRow title="Notify Admins" hint="On a new lead, a quotation to check, or a chat for the team." checked={s.notify_team} onChange={(v) => set({ notify_team: v })} disabled={!canManage} />
              </div>
            </div>
          </ExCard>

          <ExCard icon={ListChecks} title="How a conversation goes" color={BRAND.teal}>
            <ol className="grid gap-3 text-sm md:grid-cols-2 xl:grid-cols-3">
              {[
                ['Greets', 'A new chat gets your welcome message and the menu: Documents checklist, Get a quotation, Share your requirement, Talk to our team.'],
                ['Understands direct questions', '"What documents for GST registration?" gets the checklist straight away; "fees for trademark?" starts the quotation.'],
                ['Takes the details', s.details_when === 'start' ? `Asks ${s.details.filter((d) => d.enabled).map((d) => DETAIL_LABEL[d.key].toLowerCase()).join(', then ') || 'nothing'} first, then answers what they asked.` : 'Asks which service, then the details on your list, only before a quotation or requirement.'],
                ['Shortcuts', 'A message that is a checklist shortcut (#gst, #trademark…) gets that checklist at once, from any number. #checklist shows the list.'],
                ['Hands over', '"Call me", "talk to someone", or three messages it cannot follow: the team is told and ChatPilot stays quiet in that chat.'],
              ].map(([t, d], i) => <li key={t} className="flex gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-900/40"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-xs font-bold text-white">{i + 1}</span><div><p className="font-semibold">{t}</p><p className="text-xs text-slate-500 dark:text-slate-400">{d}</p></div></li>)}
            </ol>
            {chosen.length ? <p className="mt-3 text-xs text-slate-500">Answering on: {chosen.map((x) => x.label).join(', ')}.</p> : null}
          </ExCard>
        </TabsContent>

        {/* ── Messages ── */}
        <TabsContent value="messages" className="mt-4">
          <ExCard icon={MessageSquareText} title="Pre-drafted messages" color={BRAND.whatsapp} description="Words in {curly brackets} are filled in for each person. *Stars* make text bold on WhatsApp.">
            <div className="space-y-6">
              {messageGroups.map((g) => (
                <div key={g.title}>
                  <p className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">{g.title}</p>
                  <div className="grid gap-4 lg:grid-cols-2">
                    {g.fields.map((f) => (
                      <div key={f.key} className="rounded-xl border border-slate-100 p-3 dark:border-slate-700/70">
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <p className="text-sm font-semibold">{f.label}</p>
                          {canManage && s.messages[f.key] !== data.defaults.messages[f.key] ? <button type="button" className="flex items-center gap-1 text-[11px] font-semibold text-slate-500 hover:text-emerald-700" onClick={() => setMsg(f.key, data.defaults.messages[f.key])}><RotateCcw className="h-3 w-3" />Default</button> : null}
                        </div>
                        {f.hint ? <p className="mb-1.5 text-[11px] text-slate-500 dark:text-slate-400">{f.hint}</p> : null}
                        <Textarea rows={f.key.startsWith('menu_') || f.key === 'skip_hint' || f.key === 'quote_caption' ? 1 : f.key.startsWith('welcome') || f.key === 'quote_sent' ? 4 : 3} value={s.messages[f.key] ?? ''} onChange={(e) => setMsg(f.key, e.target.value)} disabled={!canManage} className="text-sm" />
                        {f.tags?.length ? <div className="mt-1.5 flex flex-wrap gap-1">{f.tags.map((t) => <span key={t} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">{t}</span>)}</div> : null}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </ExCard>
        </TabsContent>

        {/* ── Services ── */}
        <TabsContent value="services" className="mt-4">
          <ExCard icon={ListChecks} title="Services, fees and document checklists" color={BRAND.email}
            description="The list people choose from, in this order (use the arrows to move a service). The checklist is sent as a message with a PDF. A fee above zero lets ChatPilot make the quotation itself (GST is added if your company is registered). #checklist on its own shows the list."
            actions={canManage ? <>
              <Button size="sm" variant="outline" onClick={() => set({ services: data.defaults.services })}><RotateCcw className="mr-1.5 h-3.5 w-3.5" />Restore standard list</Button>
              <Button size="sm" onClick={() => set({ services: [...s.services, { id: `s${Date.now()}`, name: 'New service', enabled: true, price: 0, keywords: [], checklist: [], shortcut: '' }] })}><Plus className="mr-1.5 h-3.5 w-3.5" />Add service</Button>
            </> : null}>
            <div className="space-y-3">
              {s.services.map((sv, i) => (
                <details key={sv.id} className="group rounded-xl border border-slate-200 dark:border-slate-700">
                  <summary className="flex cursor-pointer list-none items-center gap-3 p-3">
                    <span className="w-6 text-center text-xs font-bold text-slate-400">{sv.enabled ? s.services.slice(0, i + 1).filter((x) => x.enabled).length : '–'}</span>
                    <Switch checked={sv.enabled} onCheckedChange={(v) => setService(i, { enabled: v })} disabled={!canManage} onClick={(e) => e.stopPropagation()} />
                    <span className="min-w-0 flex-1 truncate text-sm font-semibold">{sv.name}</span>
                    {sv.shortcut ? <span className="hidden rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] text-indigo-700 sm:inline dark:bg-indigo-500/15 dark:text-indigo-200">{sv.shortcut}</span> : null}
                    {sv.checklist_id ? <span className="hidden bg-blue-50 px-1.5 py-0.5 text-[11px] font-semibold text-blue-700 md:inline">LeadSense checklist · PDF</span> : null}
                    <span className="text-xs text-slate-500">{sv.checklist.length} documents</span>
                    {canManage ? (
                      <span className="flex gap-0.5" onClick={(e) => { e.preventDefault(); e.stopPropagation(); }} role="presentation">
                        <Button type="button" size="icon" variant="ghost" className="h-7 w-7" disabled={i === 0} onClick={() => moveService(i, 0)} aria-label={`Move ${sv.name} to the top`} title="Move to the top"><ArrowUpToLine className="h-4 w-4" /></Button>
                        <Button type="button" size="icon" variant="ghost" className="h-7 w-7" disabled={i === 0} onClick={() => moveService(i, i - 1)} aria-label={`Move ${sv.name} up`} title="Move up"><ArrowUp className="h-4 w-4" /></Button>
                        <Button type="button" size="icon" variant="ghost" className="h-7 w-7" disabled={i === s.services.length - 1} onClick={() => moveService(i, i + 1)} aria-label={`Move ${sv.name} down`} title="Move down"><ArrowDown className="h-4 w-4" /></Button>
                      </span>
                    ) : null}
                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${sv.price > 0 ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300' : 'bg-slate-100 text-slate-500 dark:bg-slate-800'}`}>{sv.price > 0 ? `₹${Number(sv.price).toLocaleString('en-IN')}` : 'No fee set'}</span>
                  </summary>
                  <div className="grid gap-3 border-t border-slate-100 p-3 md:grid-cols-2 dark:border-slate-700/70">
                    <Field label="Service name"><Input value={sv.name} onChange={(e) => setService(i, { name: e.target.value })} disabled={!canManage} /></Field>
                    <Field label="Fee before GST (₹)" hint="0 = the team sends the quotation."><Input type="number" min={0} value={sv.price} onChange={(e) => setService(i, { price: Number(e.target.value) || 0 })} disabled={!canManage} /></Field>
                    <Field label="Words people use for it" hint="Comma separated, e.g. gst number, gstin, new gst."><Input value={(sv.keywords || []).join(', ')} onChange={(e) => setService(i, { keywords: csvToList(e.target.value) })} disabled={!canManage} /></Field>
                    <Field label="Checklist shortcut" hint="Sent as a message (by a customer, or by you from WhatsApp Hub), it sends this checklist at once.">
                      <div className="flex items-center gap-2"><Hash className="h-4 w-4 text-slate-400" /><Input value={(sv.shortcut || '').replace(/^#/, '')} onChange={(e) => setService(i, { shortcut: e.target.value ? `#${e.target.value.replace(/[^a-zA-Z0-9_]/g, '').toLowerCase()}` : '' })} disabled={!canManage} placeholder="gst" /></div>
                    </Field>
                    <div className="flex items-end justify-end md:col-span-2">{canManage ? <Button size="sm" variant="ghost" className="text-rose-600" onClick={() => set({ services: s.services.filter((_, j) => j !== i) })}><Trash2 className="mr-1.5 h-3.5 w-3.5" />Remove service</Button> : null}</div>
                    {sv.checklist_id ? (
                      <div className="border border-blue-200 bg-blue-50/60 p-3 md:col-span-2 dark:border-slate-700 dark:bg-slate-900/40">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-sm font-semibold">Uses the LeadSense checklist “{sv.checklist_name}”. It is sent with a PDF.</p>
                          <span className="flex gap-2"><Button size="sm" variant="outline" onClick={() => downloadChecklist(sv)}><FileText className="mr-1.5 h-3.5 w-3.5" />Download PDF</Button><Button size="sm" variant="outline" asChild><Link to="/document-checklist">Edit in LeadSense</Link></Button></span>
                        </div>
                        <ol className="mt-2 list-decimal columns-1 gap-8 pl-5 text-sm text-slate-700 md:columns-2 dark:text-slate-300">{sv.checklist.map((d) => <li key={d}>{d}</li>)}</ol>
                      </div>
                    ) : null}
                    <div className={`md:col-span-2 ${sv.checklist_id ? 'hidden' : ''}`}><Field label="Documents checklist" hint="One document per line."><Textarea rows={6} value={sv.checklist.join('\n')} onChange={(e) => setService(i, { checklist: e.target.value.split('\n') })} onBlur={(e) => setService(i, { checklist: linesToList(e.target.value) })} disabled={!canManage} className="text-sm" /></Field></div>
                  </div>
                </details>
              ))}
            </div>
          </ExCard>
        </TabsContent>

        {/* ── FAQs ── */}
        <TabsContent value="faqs" className="mt-4">
          <ExCard icon={HelpCircle} title="Common questions" color={BRAND.teal} description="Your own answers to questions people often ask (office timings, location, payment). ChatPilot replies when a message contains one of the words."
            actions={canManage ? <Button size="sm" onClick={() => set({ faqs: [...s.faqs, { id: `f${Date.now()}`, question: '', keywords: [], answer: '' }] })}><Plus className="mr-1.5 h-3.5 w-3.5" />Add question</Button> : null}>
            {!s.faqs.length ? (
              <div className="space-y-3">
                <EmptyState icon={HelpCircle} title="No questions yet" hint="Add the questions people ask most, with your firm's real answers." />
                {canManage ? <div className="flex flex-wrap justify-center gap-2">{[['Office timings', 'timing, timings, office hours, open, close'], ['Office address', 'address, location, where, office'], ['Payment methods', 'payment, pay, upi, bank details, gpay']].map(([q, k]) => (
                  <button key={q} type="button" className="rounded-full border border-dashed border-slate-300 px-3 py-1 text-xs text-slate-600 hover:border-emerald-400 dark:border-slate-600 dark:text-slate-300" onClick={() => set({ faqs: [...s.faqs, { id: `f${Date.now()}`, question: q, keywords: csvToList(k), answer: '' }] })}>+ {q}</button>
                ))}</div> : null}
              </div>
            ) : (
              <div className="space-y-3">
                {s.faqs.map((f, i) => (
                  <div key={f.id} className="grid gap-3 rounded-xl border border-slate-200 p-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_auto] dark:border-slate-700">
                    <div className="space-y-2">
                      <Field label="Question"><Input value={f.question} onChange={(e) => setFaq(i, { question: e.target.value })} disabled={!canManage} /></Field>
                      <Field label="Words that trigger it" hint="Comma separated."><Input value={(f.keywords || []).join(', ')} onChange={(e) => setFaq(i, { keywords: csvToList(e.target.value) })} disabled={!canManage} /></Field>
                    </div>
                    <Field label="Answer"><Textarea rows={4} value={f.answer} onChange={(e) => setFaq(i, { answer: e.target.value })} disabled={!canManage} placeholder="Write your firm's real answer" /></Field>
                    {canManage ? <Button size="icon" variant="ghost" className="text-rose-600" onClick={() => set({ faqs: s.faqs.filter((_, j) => j !== i) })} aria-label="Remove question"><Trash2 className="h-4 w-4" /></Button> : null}
                  </div>
                ))}
                {s.faqs.some((f) => !f.answer.trim()) ? <p className="text-xs text-amber-700 dark:text-amber-300">Questions without an answer are not saved.</p> : null}
              </div>
            )}
          </ExCard>
        </TabsContent>

        <TabsContent value="learning" className="mt-4"><LearningPanel services={(s.services || []).filter((x) => x.enabled)} /></TabsContent>
        <TabsContent value="try" className="mt-4"><Simulator settings={s} /></TabsContent>
        <TabsContent value="chats" className="mt-4 space-y-5"><SendChecklistCard services={(s.services || []).filter((x) => x.enabled)} sessions={sessions.filter((x) => x.connected)} defaultSession={s.session_ids[0]} /><ChatsPanel services={(s.services || []).filter((x) => x.enabled)} /></TabsContent>
        <TabsContent value="workbox" className="mt-4"><WorkBox /></TabsContent>
      </Tabs>

      {canManage && dirty ? (
        <div className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white/95 px-4 py-3 shadow-lg backdrop-blur dark:border-slate-700 dark:bg-slate-900/95">
          <div className="mx-auto flex max-w-5xl items-center justify-between gap-3">
            <p className="text-sm text-slate-600 dark:text-slate-300"><CheckCircle2 className="mr-1.5 inline h-4 w-4 text-amber-500" />You have unsaved ChatPilot changes.</p>
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setS(JSON.parse(saved))}>Discard</Button>
              <Button onClick={save} disabled={saving} className="bg-emerald-600 hover:bg-emerald-700">{saving ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Save className="mr-1.5 h-4 w-4" />}Save</Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
