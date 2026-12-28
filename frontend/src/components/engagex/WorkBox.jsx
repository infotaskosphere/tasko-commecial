// EngageX · ChatPilot · WorkBox: add tasks, to-dos and leads by sending a WhatsApp message to your own number.
// Backend: /api/engagex/whatsapp/workbox
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { AlertTriangle, CheckCircle2, Inbox, Loader2, MessageSquareText, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { LoadingState } from '@/components/ui/PageKit';
import api from '@/lib/api';
import { BRAND, ExCard } from '@/components/engagex/shared';

const BASE = '/engagex/whatsapp/workbox';
const KIND = {
  task: ['Task', 'bg-blue-100 text-blue-800'],
  todo: ['To-do', 'bg-amber-100 text-amber-800'],
  lead: ['Lead', 'bg-emerald-100 text-emerald-800'],
};

const COMMANDS = [
  ['workbox', 'A menu, then one question at a time', 'workbox'],
  ['task', 'A task, for you or a team member', 'task File GSTR-3B for Sample Traders @Riya tomorrow 5pm high'],
  ['todo', 'Your own to-do, with a reminder', 'todo call the bank today 4pm'],
  ['lead', 'A new lead in LeadSense', 'lead Amit Shah 98250 00000 trademark'],
  ['list', 'What is due today', 'list'],
  ['done', 'Mark an item from the list as finished', 'done 2'],
  ['undo', 'Remove what was just added', 'undo'],
  ['help', 'This list, on your phone', 'help'],
];

const Toggle = ({ title, hint, checked, onChange }) => (
  <div className="flex items-start justify-between gap-4 border border-slate-200 p-3 dark:border-slate-700">
    <div className="min-w-0"><p className="text-sm font-semibold">{title}</p><p className="text-xs text-slate-500">{hint}</p></div>
    <Switch checked={checked} onCheckedChange={onChange} />
  </div>
);

const showPhone = (p) => {
  const d = String(p || '').replace(/\D/g, '');
  return d.length === 12 && d.startsWith('91') ? `+91 ${d.slice(2, 7)} ${d.slice(7)}` : d ? `+${d}` : '';
};

const NumberNote = ({ number }) => (number?.connected ? (
  <div className="flex items-center gap-3 border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
    <CheckCircle2 className="h-5 w-5 flex-none text-emerald-600" />
    <span><b>Your number {showPhone(number.phone)}</b> is connected. Everything you send yourself is added under your name, {number.user}.</span>
  </div>
) : (
  <div className="flex items-center gap-3 border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
    <AlertTriangle className="h-5 w-5 flex-none text-amber-600" />
    <span>{number ? 'Your WhatsApp number is not connected right now. Reconnect it under EngageX → WhatsApp.'
      : 'You have not connected a WhatsApp number of your own. Connect it under EngageX → WhatsApp, then come back.'}</span>
  </div>
));

export default function WorkBox() {
  const [data, setData] = useState(null);
  const [text, setText] = useState('');
  const [reply, setReply] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.get(BASE).then((r) => setData(r.data)).catch(() => setData({ error: true })); }, []);
  if (!data) return <LoadingState label="Loading WorkBox…" />;
  if (data.error) return <p className="p-4 text-sm text-rose-600">WorkBox could not be loaded.</p>;

  const set = (patch) => {
    const before = data.settings;
    setData((d) => ({ ...d, settings: { ...d.settings, ...patch } }));
    api.put(BASE, { ...before, ...patch }).catch(() => {
      setData((d) => ({ ...d, settings: before }));
      toast.error('Could not save. Please try again.');
    });
  };
  const tryIt = async (value) => {
    const message = (value ?? text).trim();
    if (!message) return;
    setText(message); setBusy(true);
    try { setReply((await api.post(`${BASE}/try`, { message })).data); }
    catch { toast.error('Could not try this message. Please try again.'); }
    finally { setBusy(false); }
  };
  const { settings, number, recent = [] } = data;

  return (
    <div className="space-y-5" data-testid="workbox">
      <div className="grid gap-5 xl:grid-cols-2">
        <ExCard title={<img src="/workbox-logo.png" alt="WorkBox" className="h-7 w-auto dark:bg-white dark:px-1" />} color={BRAND.whatsapp}
          description="Send a message to your own WhatsApp number. WorkBox adds it as a task, to-do or lead and replies there.">
          <div className="space-y-3">
            <Toggle title={settings.enabled ? 'WorkBox is on' : 'WorkBox is off'} hint="Only your chat with yourself is read. Messages to anyone else are never read." checked={settings.enabled} onChange={(v) => set({ enabled: v })} />
            <NumberNote number={number} />
            <Toggle title="Ask before adding" hint="Off: added at once, and you can reply undo. On: WorkBox waits for your yes." checked={settings.confirm_first} onChange={(v) => set({ confirm_first: v })} />
            <Toggle title="Understand plain sentences" hint="Off: only messages that start with workbox, task, todo, lead and the other words listed. Your other notes stay private." checked={settings.plain_text} onChange={(v) => set({ plain_text: v })} />
          </div>
        </ExCard>

        <ExCard icon={Sparkles} title="Try it here" color={BRAND.email} description="Type a message to see what WorkBox would add. Nothing is saved.">
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); tryIt(); }}>
            <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="task Send engagement letter @Riya friday" aria-label="Message to try" />
            <Button type="submit" disabled={busy}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Try'}</Button>
          </form>
          {reply ? (
            <div className="mt-3 border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-900/40">
              <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">WorkBox would reply</p>
              <p className="mt-1 whitespace-pre-line text-sm">{reply.reply.replace(/\*/g, '')}</p>
            </div>
          ) : <p className="mt-3 text-xs text-slate-500">Press Try to see the reply.</p>}
        </ExCard>
      </div>

      <div className="grid gap-5 xl:grid-cols-2">
        <ExCard icon={MessageSquareText} title="What you can send" color={BRAND.teal} description="Start the message with one of these words. “task” or “create a task” on its own asks you the rest." padded={false}>
          {COMMANDS.map(([word, does, example]) => (
            <div key={word} className="flex gap-3 border-t border-slate-100 px-4 py-1.5 dark:border-slate-700/70">
              <span className="w-20 flex-none"><span className="whitespace-nowrap bg-indigo-50 px-1.5 py-0.5 font-mono text-[12px] font-semibold text-indigo-700">{word}</span></span>
              <div className="min-w-0"><p className="text-sm">{does}</p><p className="break-words font-mono text-[11px] text-slate-500">{example}</p></div>
            </div>
          ))}
        </ExCard>

        <ExCard icon={Inbox} title="Added from WhatsApp" badge={recent.length} color={BRAND.amber} description="The latest items you added by message." padded={false}>
          {!recent.length && <p className="border-t border-slate-100 px-4 py-6 text-sm text-slate-500 dark:border-slate-700/70">Nothing yet. Send a message to yourself and it appears here.</p>}
          {recent.map((r) => (
            <div key={r.id} className="flex items-start gap-3 border-t border-slate-100 px-4 py-2 dark:border-slate-700/70">
              <span className="w-14 flex-none"><span className={`whitespace-nowrap px-2 py-0.5 text-[11px] font-bold ${KIND[r.kind][1]}`}>{KIND[r.kind][0]}</span></span>
              <div className="min-w-0 flex-1"><p className="text-sm font-medium">{r.title}</p><p className="text-xs text-slate-500">{r.for}{r.due ? ` · due ${r.due}` : ''} · added {r.when}</p></div>
              <span className="flex-none text-xs text-slate-600">{r.status}</span>
            </div>
          ))}
        </ExCard>
      </div>
    </div>
  );
}
