// Settings → Email Accounts → Wishes: everything about the birthday and festival emails.
// Backend: /api/automation/settings (the WhatsApp side of the same wishes is under Message Automation).
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Cake, ChevronDown, ChevronUp, Loader2, Plus, Sparkles, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { LoadingState } from '@/components/ui/PageKit';
import api from '@/lib/api';

const fill = (text, words) => String(text || '').replace(/\{(name|company|festival)\}/g, (m, k) => words[k] ?? m);
const box = 'border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800/60';
const area = 'w-full border border-slate-200 bg-white p-2.5 text-sm leading-relaxed outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900';
const label = 'mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500';

const Row = ({ title, hint, checked, onChange }) => (
  <div className={`flex items-center justify-between gap-4 p-3 ${box}`}>
    <div className="min-w-0"><p className="text-sm font-semibold">{title}</p>{hint && <p className="text-xs text-slate-500">{hint}</p>}</div>
    <Switch checked={checked} onCheckedChange={onChange} aria-label={title} />
  </div>
);

const Card = ({ icon: Icon, title, children }) => (
  <section className={`min-w-0 space-y-3 p-4 ${box}`}>
    <h2 className="flex items-center gap-2 text-sm font-bold"><Icon className="h-4 w-4 text-blue-700" />{title}</h2>
    {children}
  </section>
);

const Wording = ({ subject, body, onSubject, onBody, words }) => (
  <>
    <div><label className={label}>Subject</label><Input value={subject} onChange={(e) => onSubject(e.target.value)} aria-label="Subject" /></div>
    <div>
      <label className={label}>Message</label>
      <textarea rows={7} className={area} value={body} onChange={(e) => onBody(e.target.value)} aria-label="Message" />
      <p className="text-[11px] text-slate-500">{words}</p>
    </div>
  </>
);

const Festival = ({ festival, open, onToggle, onSave, onRemove }) => {
  const [draft, setDraft] = useState(festival);
  useEffect(() => setDraft(festival), [festival]);
  const set = (key) => (value) => setDraft((d) => ({ ...d, [key]: value }));
  return (
    <div className={box}>
      <div className="flex items-center gap-3 px-3 py-2">
        <button type="button" onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-2 text-left" aria-expanded={open}>
          {open ? <ChevronUp className="h-4 w-4 flex-none" /> : <ChevronDown className="h-4 w-4 flex-none" />}
          <span className="truncate text-sm font-semibold">{festival.name}</span>
          <span className="flex-none whitespace-nowrap text-xs text-slate-500">{festival.month_day}</span>
        </button>
        <span className="flex-none whitespace-nowrap text-xs text-slate-500">{festival.email_enabled ? 'Email on' : 'Email off'}</span>
        <Switch checked={festival.email_enabled} onCheckedChange={(v) => onSave(festival.id, { email_enabled: v })} aria-label={`Send ${festival.name} email`} />
      </div>
      {open && (
        <div className="space-y-3 border-t border-slate-200 p-3 dark:border-slate-700">
          <div className="grid grid-cols-[minmax(0,1fr)_7rem] gap-2">
            <div><label className={label}>Festival</label><Input value={draft.name} onChange={(e) => set('name')(e.target.value)} aria-label="Festival name" /></div>
            <div><label className={label}>MM-DD</label><Input value={draft.month_day} onChange={(e) => set('month_day')(e.target.value)} aria-label="Festival date" /></div>
          </div>
          <Wording subject={draft.email_subject} body={draft.email_template} onSubject={set('email_subject')} onBody={set('email_template')}
            words="{name} = client, {festival} = festival, {company} = your firm" />
          <div className="flex justify-between gap-2">
            <Button type="button" variant="outline" className="text-rose-600" onClick={() => onRemove(festival)}><Trash2 className="mr-1 h-4 w-4" />Delete</Button>
            <Button type="button" onClick={() => onSave(festival.id, { name: draft.name.trim(), month_day: draft.month_day.trim(), email_subject: draft.email_subject, email_template: draft.email_template }, 'Festival email saved')}>Save</Button>
          </div>
        </div>
      )}
    </div>
  );
};

export default function EmailWishes() {
  const [settings, setSettings] = useState(null);
  const [sender, setSender] = useState({ company: 'Our team', from_email: '', connected: false });
  const [wording, setWording] = useState({ subject: '', body: '' });
  const [openId, setOpenId] = useState(null);
  const [adding, setAdding] = useState({ name: '', month_day: '' });
  const [failed, setFailed] = useState(false);

  const apply = useCallback((data) => {
    setSettings(data);
    setWording({ subject: data.birthday_email_subject, body: data.birthday_email_template });
  }, []);

  useEffect(() => {
    api.get('/automation/settings').then((r) => apply(r.data)).catch(() => setFailed(true));
    api.get('/automation/email-sender').then((r) => setSender(r.data)).catch(() => {});
  }, [apply]);

  if (failed) return <p className="p-4 text-sm text-rose-600">The birthday and festival settings could not be loaded.</p>;
  if (!settings) return <LoadingState label="Loading…" />;

  // Switches and festivals keep whatever is half-typed in the birthday message.
  const run = async (request, message = 'Saved', resetWording = false) => {
    try {
      const { data } = await request;
      if (resetWording) apply(data); else setSettings(data);
      toast.success(message);
      return true;
    } catch (err) {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Could not save. Check the date is MM-DD and try again.');
      return false;
    }
  };
  const put = (patch, message, reset) => run(api.put('/automation/settings', patch), message, reset);
  const saveFestival = (id, patch, message) => run(api.put(`/automation/settings/festivals/${id}`, patch), message);
  const removeFestival = (f) => {
    if (window.confirm(`Delete ${f.name}? Its WhatsApp greeting is removed too.`)) run(api.delete(`/automation/settings/festivals/${f.id}`), 'Festival deleted');
  };
  const addFestival = async (e) => {
    e.preventDefault();
    const name = adding.name.trim(); const day = adding.month_day.trim();
    if (!name || !/^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(day)) { toast.error('Enter the festival name and its date as MM-DD, e.g. 11-08'); return; }
    if (await run(api.post('/automation/settings/festivals', { name, month_day: day }), 'Festival added')) setAdding({ name: '', month_day: '' });
  };

  const words = { name: 'Amit Shah', company: sender.company };
  const changed = wording.subject !== settings.birthday_email_subject || wording.body !== settings.birthday_email_template;

  return (
    <div className="space-y-4" data-testid="email-wishes">
      <div className="border border-blue-200 bg-blue-50 px-4 py-3 text-xs text-blue-900 dark:border-blue-900 dark:bg-blue-950/30 dark:text-blue-200">
        {sender.from_email && <>Sent from <b>{sender.from_email}</b>{sender.connected ? ' (your Organisation Email). ' : ' (the platform service). Connect your own mailbox under Organisation Email. '}</>}
        Emails waiting for your yes are in <Link to="/automation/approvals" className="font-bold underline">Automation Approvals</Link>.
        WhatsApp wishes are under <Link to="/settings/whatsapp" className="font-bold underline">Message Automation</Link>.
      </div>

      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Card icon={Cake} title="Birthday email">
          <Row title="Send birthday emails" hint="On a client's birthday" checked={settings.birthday_email_enabled} onChange={(v) => put({ birthday_email_enabled: v })} />
          <Row title="Ask me before sending" hint="Each email waits in Automation Approvals" checked={settings.birthday_email_requires_approval} onChange={(v) => put({ birthday_email_requires_approval: v })} />
          <Wording subject={wording.subject} body={wording.body} onSubject={(subject) => setWording((w) => ({ ...w, subject }))}
            onBody={(body) => setWording((w) => ({ ...w, body }))} words="{name} = client, {company} = your firm" />
          <div className="flex justify-end">
            <Button type="button" disabled={!changed} onClick={() => put({ birthday_email_subject: wording.subject, birthday_email_template: wording.body }, 'Birthday email saved', true)}>Save birthday email</Button>
          </div>
          <div className="border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-900/40">
            <p className={label}>The client receives</p>
            <p className="break-words text-sm font-bold">{fill(wording.subject, words)}</p>
            <p className="mt-2 whitespace-pre-wrap break-words text-sm">{fill(wording.body, words)}</p>
          </div>
        </Card>

        <Card icon={Sparkles} title="Festival emails">
          <Row title="Ask me before sending" hint="Each email waits in Automation Approvals" checked={settings.festival_email_requires_approval} onChange={(v) => put({ festival_email_requires_approval: v })} />
          {!settings.festivals?.length && <p className="text-sm text-slate-500">No festivals added yet.</p>}
          {(settings.festivals || []).map((f) => (
            <Festival key={f.id} festival={f} open={openId === f.id} onToggle={() => setOpenId(openId === f.id ? null : f.id)}
              onSave={saveFestival} onRemove={removeFestival} />
          ))}
          <form onSubmit={addFestival} className="grid grid-cols-[minmax(0,1fr)_7rem_auto] gap-2">
            <Input value={adding.name} onChange={(e) => setAdding((a) => ({ ...a, name: e.target.value }))} placeholder="Festival name" aria-label="New festival name" />
            <Input value={adding.month_day} onChange={(e) => setAdding((a) => ({ ...a, month_day: e.target.value }))} placeholder="MM-DD" aria-label="New festival date" />
            <Button type="submit" className="whitespace-nowrap"><Plus className="mr-1 h-4 w-4" />Add</Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
