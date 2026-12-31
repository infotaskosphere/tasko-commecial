// EngageX · WorkBox: add tasks, to-dos and leads by sending a WhatsApp message to your own number.
// Backend: /api/engagex/whatsapp/workbox
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { AlertTriangle, Brain, CheckCircle2, ClipboardList, Inbox, ListChecks, Power, UserPlus, Loader2, MessageSquareText, Sparkles } from 'lucide-react';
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
  ['lead', 'A new lead in LeadSense', 'lead Nisha Mehta 90000 00000 trademark'],
  ['list', 'What is due today', 'list'],
  ['done', 'Mark an item from the list as finished', 'done 2'],
  ['undo', 'Remove what was just added', 'undo'],
  ['back', 'The question before, while you are answering', 'back'],
  ['menu', 'The menu again, while you are using WorkBox', 'menu'],
  ['help', 'This list, on your phone', 'help'],
];

const Toggle = ({ title, hint, checked, onChange }) => (
  <div className="flex items-start justify-between gap-4 border border-slate-200 p-3 dark:border-slate-700">
    <div className="min-w-0"><p className="text-sm font-semibold">{title}</p><p className="text-xs text-slate-500">{hint}</p></div>
    <Switch checked={checked} onCheckedChange={onChange} />
  </div>
);

const Learned = ({ said, means, onForget }) => (
  <div className="flex items-center gap-3 border-t border-slate-100 px-4 py-1.5 dark:border-slate-700/70">
    <p className="min-w-0 flex-1 break-words text-sm"><span className="font-semibold">“{said}”</span> <span className="text-slate-500">means {means}</span></p>
    <button type="button" onClick={onForget} className="flex-none whitespace-nowrap text-xs font-semibold text-rose-600 hover:underline">Forget</button>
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
  const forget = (kind, said) => {
    api.post(`${BASE}/forget`, { kind, said }).then(() => {
      const key = kind === 'phrase' ? 'phrases' : 'names';
      setData((d) => ({ ...d, learned: { ...d.learned, [key]: d.learned[key].filter((x) => x.said !== said) } }));
    }).catch(() => toast.error('Could not forget it. Please try again.'));
  };
  const { settings, number, recent = [] } = data;
  const learned = { phrases: [], names: [], ...data.learned };
  const learnedCount = learned.phrases.length + learned.names.length;

  return (
    <div className="space-y-5" data-testid="workbox">
      <div className={`flex flex-wrap items-center gap-2 border px-4 py-3 text-sm ${settings.enabled ? 'border-emerald-200 bg-emerald-50/60 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/20 dark:text-emerald-200' : 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-300'}`}>
        <span className={`h-2.5 w-2.5 ${settings.enabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
        <b>{settings.enabled ? 'WorkBox is on' : 'WorkBox is off'}</b>
        <span>{settings.enabled ? 'Send “workbox” to your own number to start.' : 'Connect your number, then switch it on below.'}</span>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[[ClipboardList, 'Tasks', 'task', BRAND.email], [ListChecks, 'To-dos', 'todo', BRAND.amber], [UserPlus, 'Leads', 'lead', BRAND.whatsapp], [Brain, 'Words learned', null, BRAND.teal]].map(([Icon, label, kind, color]) => (
          <div key={label} className="flex items-center gap-3 border border-slate-100 bg-white p-4 shadow-sm dark:border-slate-700/80 dark:bg-slate-800/60">
            <div className="p-2" style={{ background: `${color}18` }}><Icon className="h-5 w-5" style={{ color }} /></div>
            <div className="min-w-0"><p className="truncate text-[11px] font-semibold text-slate-500">{label}{kind ? ' · latest 20 items' : ''}</p><p className="text-xl font-bold text-slate-800 dark:text-slate-100">{kind ? recent.filter((r) => r.kind === kind).length : learnedCount}</p></div>
          </div>
        ))}
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <ExCard icon={Power} title="Switch it on" color={BRAND.whatsapp}
          description="Send a message to your own WhatsApp number. WorkBox adds it as a task, to-do or lead and replies there.">
          <div className="space-y-3">
            <Toggle title={settings.enabled ? 'WorkBox is on' : 'WorkBox is off'} hint="Only your chat with yourself is read. Messages to anyone else are never read." checked={settings.enabled} onChange={(v) => set({ enabled: v })} />
            <NumberNote number={number} />
            <Toggle title="Ask before adding" hint="Off: added at once, and you can reply undo. On: WorkBox waits for your yes." checked={settings.confirm_first} onChange={(v) => set({ confirm_first: v })} />
            <Toggle title="Understand plain sentences" hint="Off: only the words listed. A short message it does not know, sent while you are using it, is asked about once." checked={settings.plain_text} onChange={(v) => set({ plain_text: v })} />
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

      <ExCard icon={Brain} title="What WorkBox has learned" badge={learnedCount} color={BRAND.email}
        description="Your own words and nicknames. It asks once, then remembers." padded={false}>
        {!learnedCount && <p className="border-t border-slate-100 px-4 py-4 text-sm text-slate-500 dark:border-slate-700/70">Nothing yet. Send workbox, then say it your own way.</p>}
        <div className="grid md:grid-cols-2">
          {learned.phrases.map((x) => <Learned key={`p-${x.said}`} said={x.said} means={x.does.toLowerCase()} onForget={() => forget('phrase', x.said)} />)}
          {learned.names.map((x) => <Learned key={`n-${x.said}`} said={x.said} means={x.name} onForget={() => forget('name', x.said)} />)}
        </div>
      </ExCard>
    </div>
  );
}
