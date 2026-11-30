// EngageX · MailMaster — Mailchimp-style bulk email for the company: audiences,
// templates, campaign builder, sender accounts and delivery reports.
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  AlertTriangle, AtSign, CalendarClock, CheckCircle2, ChevronLeft, Circle, Contact, FileText, ImageIcon, Inbox, KeyRound, Loader2, Mail,
  Megaphone, Paperclip, Pencil, Plus, RefreshCw, Send, Server, ShieldCheck, ShieldOff, Star, Trash2, Upload, Users, X,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { Switch } from '@/components/ui/switch';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { EmptyState, GuidanceNote, LoadingState, PageBanner } from '@/components/ui/PageKit';
import { ConnectAccountButtons, ConnectEmailDialog, GoogleMark, MicrosoftMark, useAccountSignIn } from '@/components/email/ConnectEmailAccount';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { engagexApi, engagexError } from '@/lib/engagexApi';
import api from '@/lib/api';
import { normalizeCompanies } from '@/lib/companies';
import AudienceBuilder from '@/components/engagex/AudienceBuilder';
import SpreadOptions, { spreadFromSettings, spreadPayload } from '@/components/engagex/SpreadOptions';
import EmailEditor, { STARTER_TEMPLATES, previewDocument } from '@/components/engagex/EmailEditor';
import { CampaignSheet, CampaignTable } from '@/components/engagex/CampaignViews';
import OptOutPanel from '@/components/engagex/OptOutPanel';
import { BRAND, ExCard, MergeTagBar, fmtAgo, fmtDuration, fmtNumber, localDateTimeValue, previewVariables, renderMergePreview } from '@/components/engagex/shared';

const PLATFORM = 'platform';

// ═════════════════════════════════════════════════════════════════════════════
// Senders
// ═════════════════════════════════════════════════════════════════════════════
const PROVIDERS = {
  outlook: { label: 'Outlook / Microsoft 365', host: 'smtp.office365.com', port: 587, security: 'starttls', help: 'Authenticated SMTP must be enabled for the mailbox in the Microsoft 365 admin centre.' },
  zoho: { label: 'Zoho Mail (India)', host: 'smtp.zoho.in', port: 465, security: 'ssl', help: 'Use smtp.zoho.com for non-India accounts. An app-specific password is recommended.' },
  yahoo: { label: 'Yahoo Mail', host: 'smtp.mail.yahoo.com', port: 465, security: 'ssl', help: 'Generate an app password in Yahoo account security settings.' },
  ses: { label: 'Amazon SES', host: 'email-smtp.ap-south-1.amazonaws.com', port: 587, security: 'starttls', help: 'Use SES SMTP credentials (not your AWS keys) and a verified sender. Change the region in the host if needed.' },
  sendgrid: { label: 'SendGrid', host: 'smtp.sendgrid.net', port: 587, security: 'starttls', username: 'apikey', help: 'Username is literally "apikey"; the password is your SendGrid API key. The From address must be a verified sender.' },
  brevo: { label: 'Brevo (Sendinblue)', host: 'smtp-relay.brevo.com', port: 587, security: 'starttls', help: 'Use the SMTP login and SMTP key from Brevo → SMTP & API.' },
  mailgun: { label: 'Mailgun', host: 'smtp.mailgun.org', port: 587, security: 'starttls', help: 'Use the SMTP credentials of your Mailgun sending domain.' },
  hosting: { label: 'Domain / cPanel / Hostinger', host: '', port: 465, security: 'ssl', help: 'Use the outgoing (SMTP) server shown in your hosting control panel, e.g. mail.yourdomain.com.' },
  custom: { label: 'Other SMTP server', host: '', port: 587, security: 'starttls', help: 'Enter the SMTP details from your email provider.' },
};

const emptySender = { provider: 'outlook', label: '', from_name: '', from_email: '', reply_to: '', smtp_host: PROVIDERS.outlook.host, smtp_port: 587, security: 'starttls', username: '', password: '' };

function SenderDialog({ open, onOpenChange, initial, companyName, onSaved }) {
  const [form, setForm] = useState(emptySender);
  const [saving, setSaving] = useState(false);
  const editing = !!initial?.id;
  useEffect(() => {
    if (!open) return;
    setForm(editing ? {
      provider: 'custom', label: initial.label, from_name: initial.from_name, from_email: initial.from_email, reply_to: initial.reply_to || '',
      smtp_host: initial.smtp_host, smtp_port: initial.smtp_port, security: initial.security, username: '', password: '',
      daily_limit: initial.daily_limit || '',
    } : { ...emptySender, from_name: companyName || '' });
  }, [open, editing, initial, companyName]);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const chooseProvider = (provider) => {
    const p = PROVIDERS[provider];
    set({ provider, smtp_host: p.host, smtp_port: p.port, security: p.security, username: p.username || '' });
  };
  const save = async () => {
    if (!form.from_email || !form.smtp_host) return toast.error('From email and SMTP server are required.');
    if (!editing && !form.password) return toast.error('Enter the password or app password.');
    setSaving(true);
    try {
      const body = {
        label: form.label || form.from_email, from_name: form.from_name || companyName || form.from_email, from_email: form.from_email,
        reply_to: form.reply_to || null, smtp_host: form.smtp_host, smtp_port: Number(form.smtp_port), security: form.security,
        username: form.username || form.from_email, password: form.password || null, verify: true,
      };
      if (editing) {
        await engagexApi.updateSender(initial.id, body);
        if (initial.limits) await engagexApi.updateSenderProfile(initial.id, { from_name: body.from_name, reply_to: body.reply_to, daily_limit: Number(form.daily_limit) || 0 });
      } else await engagexApi.createSender(body);
      toast.success('Sender verified and saved');
      onSaved(); onOpenChange(false);
    } catch (error) { toast.error(engagexError(error)); } finally { setSaving(false); }
  };
  const provider = PROVIDERS[form.provider] || PROVIDERS.custom;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? 'Edit sender' : 'Manual SMTP setup'}</DialogTitle>
          <DialogDescription>For sending services such as Amazon SES, SendGrid, Brevo or Mailgun. For a normal mailbox, “Other email” finds these settings for you.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {!editing && (
            <label className="block text-xs font-semibold text-slate-500">Provider
              <Select value={form.provider} onValueChange={chooseProvider}>
                <SelectTrigger className="mt-1"><SelectValue /></SelectTrigger>
                <SelectContent>{Object.entries(PROVIDERS).map(([k, p]) => <SelectItem key={k} value={k}>{p.label}</SelectItem>)}</SelectContent>
              </Select>
            </label>
          )}
          {!editing && <GuidanceNote icon={KeyRound}>{provider.help}</GuidanceNote>}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs font-semibold text-slate-500">From name<Input className="mt-1" value={form.from_name} onChange={(e) => set({ from_name: e.target.value })} placeholder="Acme Advisors" /></label>
            <label className="text-xs font-semibold text-slate-500">From email *<Input className="mt-1" type="email" value={form.from_email} onChange={(e) => set({ from_email: e.target.value })} placeholder="news@yourdomain.com" /></label>
            <label className="text-xs font-semibold text-slate-500">Reply-To (optional)<Input className="mt-1" type="email" value={form.reply_to} onChange={(e) => set({ reply_to: e.target.value })} placeholder="hello@yourdomain.com" /></label>
            <label className="text-xs font-semibold text-slate-500">Label<Input className="mt-1" value={form.label} onChange={(e) => set({ label: e.target.value })} placeholder="Marketing mailbox" /></label>
          </div>
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_90px_130px]">
            <label className="text-xs font-semibold text-slate-500">SMTP server *<Input className="mt-1" value={form.smtp_host} onChange={(e) => set({ smtp_host: e.target.value })} placeholder="smtp.example.com" /></label>
            <label className="text-xs font-semibold text-slate-500">Port<Input className="mt-1" type="number" value={form.smtp_port} onChange={(e) => set({ smtp_port: e.target.value })} /></label>
            <label className="text-xs font-semibold text-slate-500">Security
              <Select value={form.security} onValueChange={(v) => set({ security: v })}>
                <SelectTrigger className="mt-1"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="starttls">STARTTLS</SelectItem><SelectItem value="ssl">SSL/TLS</SelectItem><SelectItem value="none">None</SelectItem></SelectContent>
              </Select>
            </label>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs font-semibold text-slate-500">Username<Input className="mt-1" value={form.username} onChange={(e) => set({ username: e.target.value })} placeholder={form.from_email || 'Usually your email address'} autoComplete="off" /></label>
            {editing && initial.limits && <DailyLimitField limits={initial.limits} value={form.daily_limit} onChange={(v) => set({ daily_limit: v })} />}
            <label className="text-xs font-semibold text-slate-500">{editing ? 'New password (leave blank to keep)' : 'Password / app password *'}<Input className="mt-1" type="password" value={form.password} onChange={(e) => set({ password: e.target.value })} autoComplete="new-password" /></label>
          </div>
        </div>
        <DialogFooter><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving}>{saving ? <><Loader2 className="h-4 w-4 mr-1.5 animate-spin" />Verifying…</> : 'Verify & save'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export { GoogleMark };

const MAILMASTER_RETURN = '/engagex/mailmaster?tab=senders';
const mailboxApi = {
  detect: (email) => engagexApi.detectMailbox(email),
  startGoogle: (hint) => engagexApi.startGoogleSender(MAILMASTER_RETURN, hint || null),
  startMicrosoft: (hint) => engagexApi.startMicrosoftSender(MAILMASTER_RETURN, hint || null),
  connectPassword: (body) => engagexApi.connectMailbox(body),
};

/** Starts Google sign-in: the browser goes to Google's account chooser and comes back connected. */
export function useGoogleConnect() {
  const { signIn, busy } = useAccountSignIn(mailboxApi);
  return { connect: () => signIn('google'), connecting: busy === 'google', reconnect: (kind, hint) => signIn(kind, hint) };
}

export function GoogleButton({ onClick, busy, children = 'Continue with Google', className = '' }) {
  return (
    <button type="button" onClick={onClick} disabled={busy}
      className={`inline-flex items-center justify-center gap-3 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 hover:shadow disabled:opacity-60 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 ${className}`}>
      {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <GoogleMark />}
      {busy ? 'Opening Google…' : children}
    </button>
  );
}

/** Optional lower daily cap for a Gmail/Outlook mailbox (e.g. a Workspace trial allows 500/day). */
function DailyLimitField({ limits, value, onChange }) {
  return (
    <label className="block text-xs font-semibold text-slate-500">Daily sending limit (optional)
      <Input className="mt-1" type="number" min={1} max={limits.daily} value={value} onChange={(e) => onChange(e.target.value)} placeholder={`${limits.daily} (default)`} />
      <span className="mt-1 block font-normal text-slate-400">MailMaster sends at most {limits.daily} emails per 24 hours from this {limits.provider} mailbox ({limits.provider} allows {fmtNumber(limits.provider_daily)}). Enter a lower number only if your account has a lower limit.</span>
    </label>
  );
}

function SenderNameDialog({ sender, onOpenChange, onSaved }) {
  const [fromName, setFromName] = useState('');
  const [replyTo, setReplyTo] = useState('');
  const [dailyLimit, setDailyLimit] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (sender) { setFromName(sender.from_name || ''); setReplyTo(sender.reply_to || ''); setDailyLimit(sender.daily_limit || ''); } }, [sender]);
  const save = async () => {
    setSaving(true);
    try {
      await engagexApi.updateSenderProfile(sender.id, { from_name: fromName, reply_to: replyTo || null, ...(sender.limits ? { daily_limit: Number(dailyLimit) || 0 } : {}) });
      toast.success('Sender updated'); onSaved(); onOpenChange(false);
    }
    catch (error) { toast.error(engagexError(error)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={!!sender} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader><DialogTitle>Sender details</DialogTitle><DialogDescription>{sender?.from_email}</DialogDescription></DialogHeader>
        <label className="text-xs font-semibold text-slate-500">Name recipients see<Input className="mt-1" value={fromName} onChange={(e) => setFromName(e.target.value)} placeholder="Your company name" /></label>
        <label className="text-xs font-semibold text-slate-500">Reply-To (optional)<Input className="mt-1" type="email" value={replyTo} onChange={(e) => setReplyTo(e.target.value)} placeholder="Replies go to the mailbox itself when empty" /></label>
        {sender?.limits && <DailyLimitField limits={sender.limits} value={dailyLimit} onChange={setDailyLimit} />}
        <DialogFooter><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving || !fromName.trim()}>{saving ? 'Saving…' : 'Save'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SendersPanel({ senders, canManage, canConfigurePlatform, platformRemoved, companyName, reload }) {
  const [editing, setEditing] = useState(null);
  const [naming, setNaming] = useState(null);
  const [editingPlatform, setEditingPlatform] = useState(null);
  const [testing, setTesting] = useState(null);
  const { user } = useAuth();
  const [testTo, setTestTo] = useState(user?.email || '');
  const { reconnect } = useGoogleConnect();
  const [adding, setAdding] = useState(false);
  const [setup, setSetup] = useState(null);
  useEffect(() => { if (canManage) engagexApi.googleSetup().then(setSetup).catch(() => {}); }, [canManage]);
  const connectOptions = setup ? { google_available: setup.client_configured, microsoft_available: setup.microsoft_configured } : null;
  const copy = (text) => { navigator.clipboard?.writeText(text).then(() => toast.success('Copied')).catch(() => {}); };

  const act = async (fn, ok) => { try { await fn(); toast.success(ok); reload(); } catch (error) { toast.error(engagexError(error)); } };
  const sendTest = async () => {
    try { await engagexApi.testSend({ to: testTo, sender_id: testing.id, subject: 'MailMaster sender test', html: '<p>Hi {{first_name|there}},</p><p>Your MailMaster sender is working. 🎉</p>' }); toast.success(`Test email sent to ${testTo}`); setTesting(null); }
    catch (error) { toast.error(engagexError(error)); }
  };
  const signedIn = (s) => s.kind === 'google' || s.kind === 'microsoft';
  const icon = (s) => (s.kind === PLATFORM ? <Server className="h-4 w-4" /> : s.kind === 'google' ? <GoogleMark className="h-4 w-4" /> : s.kind === 'microsoft' ? <MicrosoftMark className="h-4 w-4" /> : <AtSign className="h-4 w-4" />);
  const subtitle = (s) => (s.kind === PLATFORM ? 'Commercial Console email service' : s.needs_reconnect ? 'Sign-in ended — reconnect to send again' : s.kind === 'google' ? 'Connected with Google' : s.kind === 'microsoft' ? 'Connected with Microsoft' : `Connected with password · ${s.smtp_host}`);

  return (
    <div className="space-y-4">
      {canManage && (
        <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-gradient-to-br from-white to-indigo-50/60 p-5 lg:flex-row lg:items-center lg:justify-between dark:border-slate-700 dark:from-slate-900 dark:to-indigo-500/10">
          <div>
            <p className="text-base font-bold text-slate-800 dark:text-slate-100">Send from your own email address</p>
            <p className="mt-1 max-w-xl text-sm text-slate-500">Sign in with Google or Microsoft — no passwords stored. For any other address (Zoho, Yahoo, your company domain…) just enter the email and password; the mail server is found automatically.</p>
          </div>
          <ConnectAccountButtons api={mailboxApi} options={connectOptions} onOther={() => setAdding(true)} />
        </div>
      )}
      {setup && (setup.host_mismatch || !setup.client_configured) && (
        <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-100">
          <p className="flex items-center gap-2 font-bold"><AlertTriangle className="h-4 w-4" />Google sign-in needs a settings fix before it can finish</p>
          {!setup.client_configured && <p>GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set on the backend.</p>}
          {setup.host_mismatch && (
            <>
              <p>Google is being told to return to <code className="break-all rounded bg-white/70 px-1 dark:bg-black/30">{setup.redirect_uri}</code>, which is not this server, so the last step shows “Not Found”.</p>
              <p>1. On the backend host (Render → Environment), set <b>GOOGLE_EMAIL_REDIRECT_URI</b> to the URL below — or delete it so it is detected automatically.<br />2. In Google Cloud Console → APIs &amp; Services → Credentials → your OAuth client, add the same URL under <b>Authorised redirect URIs</b>.</p>
              <div className="flex flex-wrap items-center gap-2">
                <code className="break-all rounded bg-white px-2 py-1 text-xs dark:bg-black/40">{setup.expected_redirect_uri}</code>
                <Button size="sm" variant="outline" onClick={() => copy(setup.expected_redirect_uri)}>Copy</Button>
              </div>
            </>
          )}
        </div>
      )}
      {platformRemoved ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
          <span><Server className="mr-1.5 inline h-4 w-4" />The platform email service is removed for your company. Campaigns send only from your own senders.</span>
          {canManage && <Button size="sm" variant="outline" onClick={() => act(() => engagexApi.restorePlatformSender(), 'Platform email service restored')}><RefreshCw className="h-3.5 w-3.5 mr-1" />Restore</Button>}
        </div>
      ) : (
        <GuidanceNote icon={ShieldCheck}>Without a connected account, MailMaster sends through the platform email service with <b>your company name</b> as the sender and <b>your company email</b> as Reply-To. Use the pencil to change those for your company.</GuidanceNote>
      )}
      {!senders.length && <EmptyState title="No sender yet" hint="Add your Google, Microsoft or other email account above to start sending." />}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {senders.map((s) => (
          <div key={s.id} className={`rounded-xl border p-4 ${s.needs_reconnect ? 'border-rose-300 ring-1 ring-rose-300/50 dark:border-rose-500/40' : s.is_default ? 'border-teal-400 ring-1 ring-teal-400/40' : 'border-slate-200 dark:border-slate-700'}`}>
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <div className={`rounded-lg p-2 ${s.kind === PLATFORM ? 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300' : signedIn(s) ? 'bg-white ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-700' : 'bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300'}`}>{icon(s)}</div>
                <div className="min-w-0"><p className="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">{signedIn(s) ? s.from_email : s.label}</p><p className="truncate text-[11px] text-slate-500">{subtitle(s)}</p></div>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                {s.is_default && <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-bold text-teal-700 dark:bg-teal-500/15 dark:text-teal-300">DEFAULT</span>}
                {s.needs_reconnect && <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-bold text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">RECONNECT NEEDED</span>}
              </div>
            </div>
            <dl className="mt-3 space-y-1 text-xs">
              <div className="flex justify-between gap-2"><dt className="shrink-0 text-slate-500">From</dt><dd className="truncate text-right text-slate-700 dark:text-slate-200">{s.from_name} &lt;{s.from_email || 'not configured'}&gt;</dd></div>
              <div className="flex justify-between gap-2"><dt className="shrink-0 text-slate-500">Reply-To</dt><dd className="truncate text-right text-slate-700 dark:text-slate-200">{s.reply_to || (s.kind === PLATFORM ? '—' : 'Same mailbox')}</dd></div>
              {s.limits && <div className="flex justify-between gap-2" title={`${s.limits.provider} allows ${s.limits.provider_daily} per day. MailMaster stays below it so the account is not blocked; bigger lists continue automatically the next day.`}><dt className="shrink-0 text-slate-500">Daily limit</dt><dd className="text-right text-slate-700 dark:text-slate-200">{fmtNumber(s.limits.daily)} emails / 24 h</dd></div>}
            </dl>
            {s.kind === PLATFORM && !s.enabled && <p className="mt-2 text-[11px] text-amber-600">The platform service is not configured yet — add your own email account above.</p>}
            {s.last_error && <p className="mt-2 text-[11px] text-rose-600">{s.last_error}</p>}
            <div className="mt-3 flex flex-wrap gap-1.5">
              <Button size="sm" variant="outline" onClick={() => setTesting(s)}><Send className="h-3.5 w-3.5 mr-1" />Test</Button>
              {canManage && !s.is_default && <Button size="sm" variant="outline" onClick={() => act(() => engagexApi.setDefaultSender(s.id), 'Default sender updated')}><Star className="h-3.5 w-3.5 mr-1" />Make default</Button>}
              {canManage && signedIn(s) && (s.last_error || s.needs_reconnect) && <Button size="sm" variant={s.needs_reconnect ? 'default' : 'outline'} onClick={() => reconnect(s.kind, s.from_email)}><RefreshCw className="h-3.5 w-3.5 mr-1" />Reconnect</Button>}
              {canManage && <Button size="icon" variant="ghost" className="h-8 w-8" title="Edit" onClick={() => (s.kind === PLATFORM ? setEditingPlatform(s) : signedIn(s) ? setNaming(s) : setEditing(s))}><Pencil className="h-4 w-4" /></Button>}
              {canManage && <Button size="icon" variant="ghost" className="h-8 w-8 text-rose-600" title="Remove" onClick={() => {
                const question = s.kind === PLATFORM
                  ? 'Remove the platform email service for your company? Campaigns will need one of your own senders. You can restore it later.'
                  : `Disconnect ${s.from_email}?`;
                if (window.confirm(question)) act(() => engagexApi.deleteSender(s.id), s.kind === PLATFORM ? 'Platform email service removed' : 'Sender removed');
              }}><Trash2 className="h-4 w-4" /></Button>}
            </div>
          </div>
        ))}
      </div>
      {!canManage && <p className="text-xs text-slate-500">Only administrators can connect or change sender accounts.</p>}
      <ConnectEmailDialog open={adding} onOpenChange={setAdding} api={mailboxApi} onConnected={reload} defaultName={companyName}
        onManualSetup={() => { setAdding(false); setEditing({}); }} />
      <SenderDialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)} initial={editing} companyName={companyName} onSaved={reload} />
      <SenderNameDialog sender={naming} onOpenChange={(o) => !o && setNaming(null)} onSaved={reload} />
      <PlatformSenderDialog sender={editingPlatform} canConfigureService={canConfigurePlatform} onOpenChange={(o) => !o && setEditingPlatform(null)} onSaved={reload} />
      <Dialog open={!!testing} onOpenChange={(o) => !o && setTesting(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Send a test email</DialogTitle><DialogDescription>From {testing?.from_name} &lt;{testing?.from_email}&gt;</DialogDescription></DialogHeader>
          <Input type="email" value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="you@example.com" />
          <DialogFooter><Button variant="ghost" onClick={() => setTesting(null)}>Cancel</Button><Button onClick={sendTest}>Send test</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Audience lists
// ═════════════════════════════════════════════════════════════════════════════
function ListContacts({ list, onBack, onChanged }) {
  const [state, setState] = useState({ loading: true, items: [], total: 0 });
  const [q, setQ] = useState('');
  const [adding, setAdding] = useState(false);
  const [incoming, setIncoming] = useState([]);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try { const data = await engagexApi.contacts(list.id, { q, page_size: 100 }); setState({ loading: false, items: data.items || [], total: data.total || 0 }); }
    catch (error) { setState((s) => ({ ...s, loading: false })); toast.error(engagexError(error)); }
  }, [list.id, q]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);

  const [progress, setProgress] = useState(null); // { done, total }
  // Large imports are saved in batches (one request each), so 1,00,000+
  // contacts never hit a request time limit. A failed batch is retried; if it
  // still fails, the unsaved contacts stay here so "Save" continues from there.
  const save = async () => {
    const CHUNK = 2000;
    const all = incoming;
    const totals = { added: 0, updated: 0, invalid: 0 };
    setSaving(true);
    setProgress({ done: 0, total: all.length });
    let done = 0;
    try {
      while (done < all.length) {
        const batch = all.slice(done, done + CHUNK);
        let res;
        for (let attempt = 1; ; attempt += 1) {
          try { res = await engagexApi.addContacts(list.id, batch); break; }
          catch (error) {
            if (attempt >= 3) throw error;
            await new Promise((r) => setTimeout(r, attempt * 4000)); // server may be waking up
          }
        }
        totals.added += res.added || 0; totals.updated += res.updated || 0; totals.invalid += res.invalid || 0;
        done += batch.length;
        setProgress({ done, total: all.length });
      }
      toast.success(`${fmtNumber(totals.added)} added, ${fmtNumber(totals.updated)} updated${totals.invalid ? `, ${fmtNumber(totals.invalid)} invalid skipped` : ''}`);
      setIncoming([]); setAdding(false);
    } catch (error) {
      setIncoming(all.slice(done));
      toast.error(`${fmtNumber(done)} of ${fmtNumber(all.length)} saved. ${engagexError(error)} Click Save again to continue with the rest.`, { duration: 10000 });
    } finally {
      setSaving(false); setProgress(null); load(); onChanged();
    }
  };
  const remove = async (c) => { try { await engagexApi.removeContact(list.id, c.id); load(); onChanged(); } catch (error) { toast.error(engagexError(error)); } };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="ghost" size="sm" onClick={onBack}><ChevronLeft className="h-4 w-4 mr-1" />All lists</Button>
        <div className="flex gap-2">
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search contacts" className="h-9 w-[220px]" />
          <Button size="sm" onClick={() => setAdding((v) => !v)}><Plus className="h-4 w-4 mr-1" />Add contacts</Button>
        </div>
      </div>
      <h3 className="text-lg font-bold text-slate-800 dark:text-slate-100">{list.name}</h3>
      {adding && (
        <div className="space-y-3 rounded-xl border border-teal-200 p-4 dark:border-teal-500/30">
          <AudienceBuilder channel="email" value={incoming} onChange={setIncoming} />
          <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => { setAdding(false); setIncoming([]); }}>Cancel</Button><Button disabled={!incoming.length || saving} onClick={save}>{saving ? (progress ? `Saving ${fmtNumber(progress.done)} / ${fmtNumber(progress.total)}…` : 'Saving…') : `Save ${fmtNumber(incoming.length)} to list`}</Button></div>
          {progress && (
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800" aria-label="Import progress">
              <div className="h-full bg-teal-500 transition-all" style={{ width: `${Math.round((progress.done / Math.max(1, progress.total)) * 100)}%` }} />
            </div>
          )}
        </div>
      )}
      {state.loading ? <LoadingState /> : state.items.length === 0 ? <EmptyState icon={Contact} title="No contacts" hint="Add clients, paste addresses or import a CSV/Excel file." /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
          <table className="w-full min-w-[560px] text-sm">
            <thead className="bg-slate-50 text-[11px] uppercase tracking-wide text-slate-500 dark:bg-slate-800/60"><tr><th className="px-4 py-2 text-left">Email</th><th className="px-4 py-2 text-left">Name</th><th className="px-4 py-2 text-left">Status</th><th className="px-4 py-2 text-right">Added</th><th /></tr></thead>
            <tbody>
              {state.items.map((c) => (
                <tr key={c.id} className="border-t border-slate-100 dark:border-slate-700/60">
                  <td className="px-4 py-2 font-mono text-xs text-slate-700 dark:text-slate-200">{c.email}</td>
                  <td className="px-4 py-2 text-slate-700 dark:text-slate-200">{c.name || '—'}{c.company ? <span className="text-xs text-slate-400"> · {c.company}</span> : null}</td>
                  <td className="px-4 py-2 text-xs">{c.status === 'subscribed' ? <span className="text-emerald-600">Subscribed</span> : <span className="text-slate-400">Unsubscribed</span>}</td>
                  <td className="px-4 py-2 text-right text-xs text-slate-400">{fmtAgo(c.created_at)}</td>
                  <td className="px-2 py-2 text-right"><Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => remove(c)}><X className="h-4 w-4" /></Button></td>
                </tr>
              ))}
            </tbody>
          </table>
          {state.total > state.items.length && <p className="border-t border-slate-100 px-3 py-2 text-center text-xs text-slate-400 dark:border-slate-700">Showing {state.items.length} of {fmtNumber(state.total)} — search to find others.</p>}
        </div>
      )}
    </div>
  );
}

function AudiencePanel({ lists, reload }) {
  const [open, setOpen] = useState(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const create = async () => {
    if (!name.trim()) return;
    try { const l = await engagexApi.createList({ name }); setName(''); setCreating(false); reload(); setOpen(l); }
    catch (error) { toast.error(engagexError(error)); }
  };
  const remove = async (l) => {
    if (!window.confirm(`Delete the list “${l.name}” and its ${fmtNumber(l.counts?.subscribed || 0)} contacts?`)) return;
    try { await engagexApi.deleteList(l.id); reload(); } catch (error) { toast.error(engagexError(error)); }
  };
  if (open) return <ListContacts list={open} onBack={() => setOpen(null)} onChanged={reload} />;
  return (
    <div className="space-y-3">
      <div className="flex justify-end gap-2">
        {creating ? (
          <><Input autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create()} placeholder="List name, e.g. GST clients" className="h-9 w-[240px]" /><Button size="sm" onClick={create}>Create</Button><Button size="sm" variant="ghost" onClick={() => setCreating(false)}>Cancel</Button></>
        ) : <Button size="sm" onClick={() => setCreating(true)}><Plus className="h-4 w-4 mr-1" />New list</Button>}
      </div>
      {lists.length === 0 ? <EmptyState icon={Users} title="No audience lists" hint="Create a list and add contacts from your clients, a pasted list or a spreadsheet." /> : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {lists.map((l) => (
            <div key={l.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
              <button type="button" className="w-full text-left" onClick={() => setOpen(l)}>
                <p className="font-semibold text-slate-800 hover:text-teal-700 dark:text-slate-100">{l.name}</p>
                <p className="mt-1 text-2xl font-extrabold text-slate-800 dark:text-slate-100">{fmtNumber(l.counts?.subscribed || 0)}<span className="ml-1 text-xs font-medium text-slate-500">subscribed</span></p>
                <p className="text-[11px] text-slate-400">{fmtNumber(l.counts?.unsubscribed || 0)} unsubscribed · updated {fmtAgo(l.updated_at)}</p>
              </button>
              <div className="mt-3 flex gap-2"><Button size="sm" variant="outline" onClick={() => setOpen(l)}>Manage</Button><Button size="icon" variant="ghost" className="h-8 w-8 text-rose-600" onClick={() => remove(l)}><Trash2 className="h-4 w-4" /></Button></div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Templates
// ═════════════════════════════════════════════════════════════════════════════
function TemplateEditorDialog({ open, onOpenChange, initial, companyName, onSaved, onStarterReplaced }) {
  const [form, setForm] = useState({ name: '', subject: '', preview_text: '', html: '' });
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (open) setForm({ name: initial?.name || '', subject: initial?.subject || '', preview_text: initial?.preview_text || '', html: initial?.html || STARTER_TEMPLATES[0].html }); }, [open, initial]);
  const vars = useMemo(() => previewVariables({ name: 'Ravi Sharma', email: 'ravi@example.com', company: 'Sharma Traders' }, companyName), [companyName]);
  const save = async () => {
    if (!form.name.trim()) return toast.error('Name the template.');
    setSaving(true);
    try {
      if (initial?.id && !initial?.starter) await engagexApi.updateTemplate('email', initial.id, form);
      else {
        await engagexApi.createTemplate('email', form);
        // Editing a built-in starter saves your own copy in its place.
        if (initial?.starter) await onStarterReplaced?.(initial.id);
      }
      toast.success('Template saved'); onSaved(); onOpenChange(false);
    }
    catch (error) { toast.error(engagexError(error)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-6xl max-h-[92vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{initial?.starter ? 'Edit starter template (saved as your own copy)' : initial?.id ? 'Edit template' : 'New email template'}</DialogTitle></DialogHeader>
        <div className="grid gap-3 sm:grid-cols-3">
          <Input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="Template name" />
          <Input value={form.subject} onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))} placeholder="Default subject" />
          <Input value={form.preview_text} onChange={(e) => setForm((f) => ({ ...f, preview_text: e.target.value }))} placeholder="Preview text" />
        </div>
        <EmailEditor value={form.html} onChange={(html) => setForm((f) => ({ ...f, html }))} previewVars={vars} previewText={form.preview_text} footerCompany={companyName} height={380}
          onUploadImage={async (file) => (await uploadEmailImage(file, 'image')).url} />
        <DialogFooter><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save template'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function TemplatesPanel({ templates, hiddenStarters = [], companyName, reload, onUse }) {
  const [editing, setEditing] = useState(null);
  const hideStarter = async (id) => { await engagexApi.setHiddenStarters('email', [...new Set([...hiddenStarters, id])]); };
  const remove = async (t) => {
    if (!window.confirm(t.starter ? `Remove the starter template “${t.name}” for your organisation?` : `Delete “${t.name}”?`)) return;
    try { if (t.starter) await hideStarter(t.id); else await engagexApi.deleteTemplate('email', t.id); toast.success('Template deleted'); reload(); }
    catch (error) { toast.error(engagexError(error)); }
  };
  const restoreStarters = async () => { try { await engagexApi.setHiddenStarters('email', []); reload(); } catch (error) { toast.error(engagexError(error)); } };
  const cards = [...STARTER_TEMPLATES.filter((t) => t.id !== 'blank' && !hiddenStarters.includes(t.id)).map((t) => ({ ...t, starter: true })), ...templates];
  return (
    <div className="space-y-3">
      <div className="flex justify-end gap-2">
        {hiddenStarters.length > 0 && <Button size="sm" variant="ghost" onClick={restoreStarters}>Restore starter templates</Button>}
        <Button size="sm" onClick={() => setEditing({})}><Plus className="h-4 w-4 mr-1" />New template</Button>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((t) => (
          <div key={t.id} className="flex flex-col overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
            <div className="relative h-44 overflow-hidden bg-slate-100 dark:bg-slate-900">
              <iframe title={t.name} sandbox="" tabIndex={-1} srcDoc={previewDocument(renderMergePreview(t.html, previewVariables({ name: 'Ravi Sharma' }, companyName)), { footerCompany: companyName })}
                className="pointer-events-none absolute left-0 top-0 origin-top-left border-0" style={{ width: 640, maxWidth: 'none', height: 640, transform: 'scale(0.42)' }} />
            </div>
            <div className="flex flex-1 flex-col p-3">
              <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">{t.name}{t.starter && <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500 dark:bg-slate-700">Starter</span>}</p>
              <p className="truncate text-[11px] text-slate-500">{t.subject || 'No default subject'}</p>
              <div className="mt-auto flex gap-1.5 pt-3">
                <Button size="sm" onClick={() => onUse(t)}>Use</Button>
                <Button size="sm" variant="outline" onClick={() => setEditing(t)}><Pencil className="h-3.5 w-3.5 mr-1" />Edit</Button>
                <Button size="icon" variant="ghost" className="h-8 w-8 text-rose-600" onClick={() => remove(t)} aria-label={`Delete ${t.name}`} title="Delete"><Trash2 className="h-4 w-4" /></Button>
              </div>
            </div>
          </div>
        ))}
      </div>
      <TemplateEditorDialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)} initial={editing} companyName={companyName} onSaved={reload} onStarterReplaced={hideStarter} />
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Campaign builder
// ═════════════════════════════════════════════════════════════════════════════
const blankCampaign = (senders) => ({
  id: null, name: '', sender_id: senders.find((s) => s.is_default)?.id || senders[0]?.id || PLATFORM, from_name: '', subject: '', preview_text: '',
  html: STARTER_TEMPLATES[0].html, list_ids: [], recipients: [], per_minute: 30, pause_every: 0, pause_min: 5, spread: spreadFromSettings(), style: 'personal', track_opens: true, footer_address: '', template_id: null,
  banner: null, attachments: [],
});

export const campaignFromDoc = (doc, senders) => ({
  ...blankCampaign(senders),
  id: doc.status === 'draft' ? doc.id : null,
  name: doc.name || '',
  sender_id: doc.settings?.sender_id || PLATFORM,
  from_name: doc.settings?.from_name || '',
  subject: doc.content?.subject || '',
  preview_text: doc.content?.preview_text || '',
  html: doc.content?.html || '',
  list_ids: doc.audience?.list_ids || [],
  recipients: doc.audience?.recipients || [],
  per_minute: doc.settings?.per_minute || 30,
  pause_every: doc.settings?.pause_every || 0,
  pause_min: Math.round((doc.settings?.pause_sec || 300) / 60),
  spread: spreadFromSettings(doc.settings || {}),
  // Campaigns from before email styles were sent as newsletters.
  style: doc.settings?.style || 'newsletter',
  track_opens: doc.settings?.track_opens !== false,
  footer_address: doc.settings?.footer_address || '',
  banner: doc.content?.banner || null,
  attachments: doc.content?.attachments || [],
});

const MAX_ATTACHMENTS = 5;
const MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024;
const MAX_ATTACHMENTS_TOTAL = 10 * 1024 * 1024;
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
const fmtBytes = (n) => (n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

/** Upload an image for use in an email (returns its public URL). */
export async function uploadEmailImage(file, purpose = 'image') {
  if (!IMAGE_TYPES.includes(file.type)) throw new Error('Use a PNG, JPG, GIF or WebP image.');
  if (file.size > 3 * 1024 * 1024) throw new Error('Images must be 3 MB or smaller.');
  try {
    const res = await engagexApi.uploadMailFile(file, purpose);
    return res;
  } catch (error) {
    throw new Error(engagexError(error));
  }
}

function BannerPicker({ banner, onChange }) {
  const ref = React.useRef(null);
  const [busy, setBusy] = useState(false);
  const pick = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const res = await uploadEmailImage(file, 'banner');
      onChange({ url: res.url, media_id: res.id, link: banner?.link || '', alt: banner?.alt || file.name.replace(/\.[^.]+$/, '') });
    } catch (error) { toast.error(error.message); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3">
      <input ref={ref} type="file" accept={IMAGE_TYPES.join(',')} className="hidden" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ''; }} />
      {banner?.url ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-900">
            <img src={banner.url} alt={banner.alt || 'Banner'} className="block h-auto w-full" style={{ maxWidth: '100%' }} />
          </div>
          <div className="space-y-2">
            <label className="block text-xs font-semibold text-slate-500">Banner link (optional)
              <Input className="mt-1" value={banner.link || ''} onChange={(e) => onChange({ ...banner, link: e.target.value })} placeholder="https://yourwebsite.com/offer" />
            </label>
            <label className="block text-xs font-semibold text-slate-500">Alt text (shown if images are blocked)
              <Input className="mt-1" value={banner.alt || ''} onChange={(e) => onChange({ ...banner, alt: e.target.value })} placeholder="Diwali offer from Acme" maxLength={200} />
            </label>
            <div className="flex gap-2 pt-1">
              <Button size="sm" variant="outline" onClick={() => ref.current?.click()} disabled={busy}><RefreshCw className="h-4 w-4 mr-1.5" />Replace</Button>
              <Button size="sm" variant="ghost" className="text-rose-600" onClick={() => onChange(null)}><Trash2 className="h-4 w-4 mr-1.5" />Remove</Button>
            </div>
          </div>
        </div>
      ) : (
        <button type="button" onClick={() => ref.current?.click()} disabled={busy}
          className="flex w-full flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 py-8 text-slate-500 hover:border-indigo-400 hover:text-indigo-700 dark:border-slate-600 dark:hover:text-indigo-300">
          {busy ? <Loader2 className="h-6 w-6 animate-spin" /> : <ImageIcon className="h-6 w-6" />}
          <span className="text-sm font-semibold">{busy ? 'Uploading…' : 'Upload a banner image'}</span>
          <span className="text-xs">Shown full-width at the top of the email · 1200 × 400 px recommended · PNG, JPG, GIF or WebP up to 3 MB</span>
        </button>
      )}
    </div>
  );
}

function AttachmentPicker({ attachments, onChange }) {
  const ref = React.useRef(null);
  const [busy, setBusy] = useState(false);
  const total = attachments.reduce((n, a) => n + (a.size || 0), 0);
  const pick = async (files) => {
    const list = Array.from(files || []);
    if (!list.length) return;
    if (attachments.length + list.length > MAX_ATTACHMENTS) return toast.error(`You can attach up to ${MAX_ATTACHMENTS} files.`);
    let running = total;
    for (const f of list) {
      if (f.size > MAX_ATTACHMENT_BYTES) return toast.error(`${f.name} is larger than 8 MB.`);
      running += f.size;
    }
    if (running > MAX_ATTACHMENTS_TOTAL) return toast.error('Attachments may total at most 10 MB per email.');
    setBusy(true);
    try {
      const uploaded = [];
      for (const f of list) {
        const res = await engagexApi.uploadMailFile(f, 'attachment');
        uploaded.push({ id: res.id, filename: res.filename, size: res.size, mime_type: res.mime_type });
      }
      onChange([...attachments, ...uploaded]);
      toast.success(`${uploaded.length} file${uploaded.length > 1 ? 's' : ''} attached`);
    } catch (error) { toast.error(engagexError(error)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2">
      <input ref={ref} type="file" multiple className="hidden"
        accept="image/*,application/pdf,.doc,.docx,.xls,.xlsx,.csv,.ppt,.pptx,.txt,.zip"
        onChange={(e) => { pick(e.target.files); e.target.value = ''; }} />
      {attachments.length > 0 && (
        <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 dark:divide-slate-700 dark:border-slate-700">
          {attachments.map((a) => (
            <li key={a.id} className="flex items-center justify-between gap-2 px-3 py-2">
              <span className="flex min-w-0 items-center gap-2 text-sm"><Paperclip className="h-4 w-4 shrink-0 text-slate-400" /><span className="truncate text-slate-700 dark:text-slate-200">{a.filename}</span><span className="shrink-0 text-xs text-slate-400">{fmtBytes(a.size || 0)}</span></span>
              <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => onChange(attachments.filter((x) => x.id !== a.id))} aria-label={`Remove ${a.filename}`}><X className="h-4 w-4" /></Button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" variant="outline" onClick={() => ref.current?.click()} disabled={busy || attachments.length >= MAX_ATTACHMENTS}>
          {busy ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Upload className="h-4 w-4 mr-1.5" />}{busy ? 'Uploading…' : 'Attach files'}
        </Button>
        <span className="text-xs text-slate-500">Images, PDF, Word, Excel, PowerPoint… up to {MAX_ATTACHMENTS} files, 10 MB in total{attachments.length ? ` · ${fmtBytes(total)} used` : ''}.</span>
      </div>
    </div>
  );
}

function ConnectGmailInline() {
  const [adding, setAdding] = useState(false);
  return (
    <div className="mt-3 space-y-2">
      <ConnectAccountButtons api={mailboxApi} onOther={() => setAdding(true)} />
      <p className="text-xs text-slate-500">Save your draft first — Google and Microsoft sign-in bring you back to MailMaster.</p>
      <ConnectEmailDialog open={adding} onOpenChange={setAdding} api={mailboxApi} onConnected={() => window.location.reload()} />
    </div>
  );
}

function ChecklistRow({ done, title, summary, children }) {
  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-700">
      <div className="flex items-start gap-3 px-4 py-3">
        {done ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-teal-600" /> : <Circle className="mt-0.5 h-5 w-5 shrink-0 text-slate-300" />}
        <div className="min-w-0 flex-1"><p className="text-sm font-bold text-slate-800 dark:text-slate-100">{title}</p>{summary && <p className="text-xs text-slate-500">{summary}</p>}</div>
      </div>
      <div className="border-t border-slate-100 px-4 py-4 dark:border-slate-700/60">{children}</div>
    </div>
  );
}

function CampaignBuilder({ initial, senders, lists, templates, hiddenStarters = [], companyName, onClose, onLaunched, onTemplateSaved }) {
  const { user } = useAuth();
  const [c, setC] = useState(initial);
  const [saving, setSaving] = useState('');
  const [showIndividuals, setShowIndividuals] = useState((initial.recipients || []).length > 0);
  const [testOpen, setTestOpen] = useState(false);
  const [testTo, setTestTo] = useState(user?.email || '');
  const [confirm, setConfirm] = useState(null); // 'send' | 'schedule'
  const [scheduleAt, setScheduleAt] = useState(localDateTimeValue(Date.now() + 60 * 60 * 1000));
  const set = (patch) => setC((x) => ({ ...x, ...patch }));

  const baseSender = senders.find((s) => s.id === c.sender_id) || senders[0];
  // Per-campaign display name (e.g. another of the organisation's companies).
  const sender = baseSender && c.from_name?.trim() ? { ...baseSender, from_name: c.from_name.trim() } : baseSender;
  const [companyNames, setCompanyNames] = useState([]);
  useEffect(() => {
    let alive = true;
    api.get('/companies').then((res) => {
      if (!alive) return;
      const names = normalizeCompanies(res).map((co) => co?.name || co?.company_name || co?.legal_name).filter(Boolean);
      setCompanyNames([...new Set(names)]);
    }).catch(() => {});
    return () => { alive = false; };
  }, []);
  const audienceCount = useMemo(() => lists.filter((l) => c.list_ids.includes(l.id)).reduce((n, l) => n + (l.counts?.subscribed || 0), 0) + c.recipients.length, [lists, c.list_ids, c.recipients]);
  const vars = useMemo(() => previewVariables(c.recipients[0] || { name: 'Ravi Sharma', email: 'ravi@example.com', company: 'Sharma Traders' }, sender?.from_name || companyName), [c.recipients, sender, companyName]);
  const ready = { to: audienceCount > 0, from: !!sender && (sender.kind !== PLATFORM || sender.enabled), subject: c.subject.trim().length > 0, content: c.html.replace(/<[^>]+>/g, '').trim().length > 0 };
  const allReady = Object.values(ready).every(Boolean);

  const body = () => ({
    name: c.name.trim() || c.subject.trim() || 'Untitled campaign', sender_id: c.sender_id, from_name: (c.from_name || '').trim(), subject: c.subject, preview_text: c.preview_text, html: c.html,
    audience: { list_ids: c.list_ids, recipients: c.recipients }, per_minute: Number(c.per_minute), pause_every: Number(c.pause_every) || 0, pause_sec: (Number(c.pause_min) || 5) * 60, ...spreadPayload(c.spread), style: c.style, track_opens: c.style === 'newsletter' && c.track_opens, footer_address: c.footer_address, template_id: c.template_id,
    banner: c.banner?.url ? { url: c.banner.url, link: c.banner.link || '', alt: c.banner.alt || '', media_id: c.banner.media_id || null } : null,
    attachments: c.attachments.map(({ id, filename, size, mime_type }) => ({ id, filename, size, mime_type })),
  });

  const saveDraft = async (quiet = false) => {
    setSaving('draft');
    try {
      const res = c.id ? await engagexApi.updateMailCampaign(c.id, body()) : await engagexApi.createMailCampaign(body(), 'draft');
      set({ id: res.campaign.id });
      if (!quiet) toast.success('Draft saved');
      return res.campaign.id;
    } catch (error) { toast.error(engagexError(error)); return null; } finally { setSaving(''); }
  };

  const launch = async (action) => {
    setSaving(action);
    try {
      const when = action === 'schedule' ? new Date(scheduleAt).toISOString() : null;
      let id = c.id;
      if (id) { await engagexApi.updateMailCampaign(id, body()); await engagexApi.launchMailCampaign(id, action, when); }
      else { const res = await engagexApi.createMailCampaign(body(), action, when); id = res.campaign.id; }
      toast.success(action === 'schedule' ? 'Campaign scheduled' : 'Campaign is sending');
      setConfirm(null);
      onLaunched(id);
    } catch (error) {
      const draftId = error?.response?.data?.detail?.campaign_id;
      if (draftId) set({ id: draftId });
      toast.error(engagexError(error));
    } finally { setSaving(''); }
  };

  const sendTest = async () => {
    try {
      const b = body();
      await engagexApi.testSend({ to: testTo, sender_id: c.sender_id, from_name: (c.from_name || '').trim(), subject: c.subject || '(no subject)', html: c.html, preview_text: c.preview_text, banner: b.banner, attachments: b.attachments, style: c.style });
      toast.success(`Test sent to ${testTo}`); setTestOpen(false);
    } catch (error) { toast.error(engagexError(error)); }
  };

  const saveAsTemplate = async () => {
    const name = window.prompt('Template name', c.name || c.subject || 'My template');
    if (!name) return;
    try {
      await engagexApi.createTemplate('email', { name, subject: c.subject, preview_text: c.preview_text, html: c.html });
      await onTemplateSaved?.();
      toast.success(`Saved as template “${name}”`, { description: 'Find it under MailMaster → Templates.' });
    }
    catch (error) { toast.error(engagexError(error)); }
  };

  // Gmail/Outlook mailboxes: slower, varied pace and a daily cap (see backend deliverability.py).
  const limits = sender?.limits || null;
  const pace = limits ? Math.min(Number(c.per_minute), limits.per_minute) / 1.2 : Number(c.per_minute);
  const perDayCap = Math.min(limits ? limits.daily : Infinity, Number(c.spread?.daily_limit) || Infinity);
  const sendDays = Number.isFinite(perDayCap) && audienceCount > perDayCap ? Math.ceil(audienceCount / perDayCap) : 1;
  const etaSeconds = audienceCount ? (Math.min(audienceCount, limits ? limits.daily : audienceCount) / Math.max(1, pace)) * 60 : 0;
  const etaLabel = sendDays > 1 ? `about ${sendDays} days (${fmtNumber(perDayCap)} per day)` : fmtDuration(etaSeconds);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="ghost" size="sm" onClick={onClose}><ChevronLeft className="h-4 w-4 mr-1" />Campaigns</Button>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={saveAsTemplate}><FileText className="h-4 w-4 mr-1.5" />Save as template</Button>
          <Button variant="outline" size="sm" onClick={() => setTestOpen(true)} disabled={!ready.from}><Send className="h-4 w-4 mr-1.5" />Send test</Button>
          <Button variant="outline" size="sm" onClick={() => saveDraft()} disabled={!!saving}>{saving === 'draft' ? 'Saving…' : 'Save draft'}</Button>
          <Button variant="outline" size="sm" disabled={!allReady || !!saving} onClick={() => setConfirm('schedule')}><CalendarClock className="h-4 w-4 mr-1.5" />Schedule</Button>
          <Button size="sm" disabled={!allReady || !!saving} onClick={() => setConfirm('send')} className="bg-indigo-600 hover:bg-indigo-700 text-white"><Send className="h-4 w-4 mr-1.5" />Send</Button>
        </div>
      </div>

      <Input value={c.name} onChange={(e) => set({ name: e.target.value })} placeholder="Campaign name (internal), e.g. October newsletter" className="h-11 text-base font-semibold" maxLength={160} />

      <ChecklistRow done={ready.to} title="To" summary={audienceCount ? `About ${fmtNumber(audienceCount)} recipients (duplicates and unsubscribed are removed at send time)` : 'Choose who receives this campaign'}>
        {lists.length === 0 ? <p className="text-xs text-slate-500">No audience lists yet — create one in the Audience tab, or add individual recipients below.</p> : (
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {lists.map((l) => (
              <label key={l.id} className={`flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 ${c.list_ids.includes(l.id) ? 'border-indigo-400 bg-indigo-50/60 dark:bg-indigo-500/10' : 'border-slate-200 dark:border-slate-700'}`}>
                <Checkbox checked={c.list_ids.includes(l.id)} onCheckedChange={(v) => set({ list_ids: v ? [...c.list_ids, l.id] : c.list_ids.filter((x) => x !== l.id) })} />
                <span className="min-w-0"><span className="block truncate text-sm font-medium text-slate-800 dark:text-slate-100">{l.name}</span><span className="text-[11px] text-slate-500">{fmtNumber(l.counts?.subscribed || 0)} subscribed</span></span>
              </label>
            ))}
          </div>
        )}
        <div className="mt-3">
          <Button variant="ghost" size="sm" onClick={() => setShowIndividuals((v) => !v)}><Users className="h-4 w-4 mr-1.5" />{showIndividuals ? 'Hide' : 'Add'} individual recipients{c.recipients.length ? ` (${fmtNumber(c.recipients.length)})` : ''}</Button>
          {showIndividuals && <div className="mt-3"><AudienceBuilder channel="email" value={c.recipients} onChange={(recipients) => set({ recipients })} /></div>}
        </div>
      </ChecklistRow>

      <ChecklistRow done={ready.from} title="From" summary={sender ? `${sender.from_name} <${sender.from_email || 'not configured'}>${sender.reply_to ? ` · replies to ${sender.reply_to}` : ''}` : ''}>
        <Select value={c.sender_id} onValueChange={(v) => set({ sender_id: v })}>
          <SelectTrigger className="max-w-md"><SelectValue /></SelectTrigger>
          <SelectContent>{senders.map((s) => <SelectItem key={s.id} value={s.id}>{s.label} — {s.from_email || 'not configured'}</SelectItem>)}</SelectContent>
        </Select>
        <label className="mt-3 block max-w-md text-xs font-semibold text-slate-500">
          Name recipients see
          <Input className="mt-1" list="mm-company-names" value={c.from_name || ''} maxLength={120}
            onChange={(e) => set({ from_name: e.target.value })}
            placeholder={baseSender?.from_name || companyName || 'Your company name'} />
          <datalist id="mm-company-names">{companyNames.map((n) => <option key={n} value={n} />)}</datalist>
          <span className="mt-1 block font-normal text-slate-400">For this campaign only — pick one of your companies or type a name. Leave blank to use “{baseSender?.from_name || companyName}”. Change the mailbox’s default name under Senders.</span>
        </label>
        {sender?.kind === PLATFORM && !sender.enabled && <p className="mt-2 text-xs text-amber-600">The platform email service isn’t configured. Add your own email account under Senders to send.</p>}
        {!senders.some((s) => s.kind !== PLATFORM) && <ConnectGmailInline />}
      </ChecklistRow>

      <ChecklistRow done={ready.subject} title="Subject" summary={c.subject ? renderMergePreview(c.subject, vars) : 'What is this email about?'}>
        <div className="space-y-2">
          <div className="flex items-center gap-2"><Input value={c.subject} onChange={(e) => set({ subject: e.target.value })} placeholder="Subject line" maxLength={300} /><span className={`w-14 text-right text-[11px] ${c.subject.length > 70 ? 'text-amber-600' : 'text-slate-400'}`}>{c.subject.length}/70</span></div>
          <Input value={c.preview_text} onChange={(e) => set({ preview_text: e.target.value })} placeholder="Preview text — shown after the subject in most inboxes (optional)" maxLength={300} />
          <MergeTagBar onInsert={(tag) => set({ subject: `${c.subject}${c.subject && !c.subject.endsWith(' ') ? ' ' : ''}${tag}` })} />
        </div>
      </ChecklistRow>

      <ChecklistRow done={!!c.banner?.url} title="Banner image (optional)" summary={c.banner?.url ? 'A full-width image appears at the top of the email' : 'Add a header image or promotional banner'}>
        <BannerPicker banner={c.banner} onChange={(banner) => set({ banner })} />
      </ChecklistRow>

      <ChecklistRow done={ready.content} title="Content" summary="Design your email. Personalisation tags are filled in for each recipient.">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold text-slate-500">Start from:</span>
          {[...STARTER_TEMPLATES.filter((t) => t.id === 'blank' || !hiddenStarters.includes(t.id)), ...templates].map((t) => (
            <button key={t.id} type="button" onClick={() => { if (c.html.replace(/<[^>]+>/g, '').trim().length > 40 && !window.confirm('Replace the current content with this template?')) return; set({ html: t.html, subject: c.subject || t.subject || '', preview_text: c.preview_text || t.preview_text || '', template_id: t.starter === false ? t.id : null }); }}
              className="rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:border-indigo-400 hover:text-indigo-700 dark:border-slate-600 dark:text-slate-300">{t.name}</button>
          ))}
        </div>
        <EmailEditor value={c.html} onChange={(html) => set({ html })} previewVars={vars} previewText={c.preview_text} footerCompany={sender?.from_name || companyName} footerAddress={c.footer_address}
          banner={c.banner} onUploadImage={async (file) => (await uploadEmailImage(file, 'image')).url} />
      </ChecklistRow>

      <ChecklistRow done={c.attachments.length > 0} title="Attachments (optional)" summary={c.attachments.length ? `${c.attachments.length} file${c.attachments.length > 1 ? 's' : ''} attached to every email` : 'Attach brochures, invoices, images or documents'}>
        <AttachmentPicker attachments={c.attachments} onChange={(attachments) => set({ attachments })} />
      </ChecklistRow>

      <ChecklistRow done title="Settings" summary={`${c.style === 'personal' ? 'Personal email' : `Newsletter · open tracking ${c.track_opens ? 'on' : 'off'}`} · ${limits ? `${Math.min(Number(c.per_minute), limits.per_minute)}` : c.per_minute} emails per minute`}>
        <div className="space-y-4">
          <div>
            <p className="text-xs font-semibold text-slate-500">Email style</p>
            <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
              {[
                { key: 'personal', title: 'Personal (recommended)', text: 'Arrives like a normal email you typed. Best chance of the main Inbox (Primary tab). No unsubscribe footer. Opens are counted when the reader loads your banner or pictures; text-only emails can’t show opens.' },
                { key: 'newsletter', title: 'Newsletter', text: 'Designed layout with open tracking and an unsubscribe link. Gmail usually files these under Promotions.' },
              ].map((o) => (
                <button key={o.key} type="button" onClick={() => set({ style: o.key })} aria-pressed={c.style === o.key}
                  className={`rounded-lg border p-3 text-left transition ${c.style === o.key ? 'border-teal-500 bg-teal-50/60 ring-1 ring-teal-500/40 dark:bg-teal-500/10' : 'border-slate-200 hover:border-slate-300 dark:border-slate-700'}`}>
                  <span className="block text-sm font-semibold text-slate-800 dark:text-slate-100">{o.title}</span>
                  <span className="mt-0.5 block text-xs text-slate-500">{o.text}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <label className="text-xs font-semibold text-slate-500">Sending speed (emails / minute)
              <Input type="number" min={1} max={600} className="mt-1" value={c.per_minute} onChange={(e) => set({ per_minute: Math.min(600, Math.max(1, Number(e.target.value) || 1)) })} />
              <span className="mt-1 block font-normal text-slate-400">{limits
                ? `${limits.provider} mailbox: sends at most ${limits.per_minute} per minute at a varied pace and ${fmtNumber(limits.daily)} per 24 hours, so the account is not blocked. Bigger lists continue automatically the next day.`
                : 'SES, SendGrid and similar services can go higher.'}</span>
            </label>
            <div className="text-xs font-semibold text-slate-500 sm:col-span-2">Batches (optional)
              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-2 font-normal text-slate-600 dark:text-slate-300">
                <span className="shrink-0">Pause after every</span>
                <Input type="number" min={0} max={1000} className="w-24 shrink-0" aria-label="Emails per batch" value={c.pause_every || ''} placeholder="off" onChange={(e) => set({ pause_every: Math.max(0, Math.min(1000, Number(e.target.value) || 0)) })} />
                <span className="shrink-0">emails, for</span>
                <Input type="number" min={1} max={360} className="w-20 shrink-0" aria-label="Pause length in minutes" value={c.pause_min} onChange={(e) => set({ pause_min: Math.max(1, Math.min(360, Number(e.target.value) || 1)) })} />
                <span className="shrink-0">minutes</span>
              </div>
              <span className="mt-1 block font-normal text-slate-400">Like WhatsApp batches: send a group, rest, then the next group. E.g. 50 emails, then a 10-minute break.</span>
            </div>
            {c.style === 'newsletter' && (
              <>
                <label className="text-xs font-semibold text-slate-500">Footer address (recommended)
                  <Input className="mt-1" value={c.footer_address} onChange={(e) => set({ footer_address: e.target.value })} placeholder="Office address shown in the footer" maxLength={300} />
                </label>
                <label className="flex items-center gap-3 pt-5 text-sm text-slate-700 dark:text-slate-200"><Switch checked={c.track_opens} onCheckedChange={(v) => set({ track_opens: v })} />Track opens</label>
              </>
            )}
          </div>
          <SpreadOptions value={c.spread} onChange={(spread) => set({ spread })} unit="emails" total={audienceCount} mailboxDaily={limits?.daily} mailboxName={limits?.provider} />
        </div>
      </ChecklistRow>

      <Dialog open={testOpen} onOpenChange={setTestOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Send a test email</DialogTitle><DialogDescription>Personalisation uses sample values. The subject is prefixed with [TEST].</DialogDescription></DialogHeader>
          <Input type="email" value={testTo} onChange={(e) => setTestTo(e.target.value)} />
          <DialogFooter><Button variant="ghost" onClick={() => setTestOpen(false)}>Cancel</Button><Button onClick={sendTest}>Send test</Button></DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader icon={confirm === 'schedule' ? CalendarClock : Send} eyebrow="Email campaign">
            <DialogTitle>{confirm === 'schedule' ? 'Schedule this campaign?' : 'Send this campaign now?'}</DialogTitle>
            <DialogDescription>Recipients who unsubscribed or appear twice are removed automatically.</DialogDescription>
          </DialogHeader>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
            <dt className="text-slate-500">Recipients</dt><dd className="min-w-0 text-right font-semibold">≈ {fmtNumber(audienceCount)}</dd>
            <dt className="text-slate-500">From</dt><dd className="min-w-0 break-words text-right font-semibold">{sender?.from_name} &lt;{sender?.from_email}&gt;</dd>
            <dt className="text-slate-500">Subject</dt><dd className="min-w-0 break-words text-right font-semibold">{c.subject}</dd>
            {c.attachments.length > 0 && <><dt className="text-slate-500">Attachments</dt><dd className="min-w-0 text-right font-semibold">{c.attachments.length} file{c.attachments.length > 1 ? 's' : ''}</dd></>}
            <dt className="text-slate-500">Email style</dt><dd className="min-w-0 text-right font-semibold">{c.style === 'personal' ? 'Personal' : 'Newsletter'}</dd>
            <dt className="text-slate-500">Estimated time</dt><dd className="min-w-0 text-right font-semibold">{etaLabel}</dd>
          </dl>
          {confirm === 'schedule' && <Input type="datetime-local" value={scheduleAt} min={localDateTimeValue(Date.now() + 2 * 60 * 1000)} onChange={(e) => setScheduleAt(e.target.value)} />}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button>
            <Button disabled={!!saving} onClick={() => launch(confirm)} className="bg-indigo-600 hover:bg-indigo-700 text-white">{saving ? 'Working…' : confirm === 'schedule' ? 'Schedule' : 'Send now'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// Page
// ═════════════════════════════════════════════════════════════════════════════
function PlatformSenderDialog({ sender, canConfigureService, onOpenChange, onSaved }) {
  const [fromName, setFromName] = useState('');
  const [replyTo, setReplyTo] = useState('');
  const [label, setLabel] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (sender) {
      setFromName(sender.custom_from_name || '');
      setReplyTo(sender.custom_reply_to || '');
      setLabel(sender.label && sender.label !== 'Platform email service' ? sender.label : '');
    }
  }, [sender]);
  const save = async () => {
    setSaving(true);
    try {
      await engagexApi.updateSenderProfile(PLATFORM, { from_name: fromName.trim(), reply_to: replyTo.trim() || null, label: label.trim() || null });
      toast.success('Platform sender updated');
      onSaved();
      onOpenChange(false);
    } catch (error) { toast.error(engagexError(error)); } finally { setSaving(false); }
  };
  return (
    <Dialog open={!!sender} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Edit platform email service</DialogTitle>
          <DialogDescription>Sends from {sender?.from_email || 'the platform address'}. These settings apply to your company only; leave a field empty to use your company profile.</DialogDescription>
        </DialogHeader>
        <label className="text-xs font-semibold text-slate-500">Name recipients see<Input className="mt-1" value={fromName} onChange={(e) => setFromName(e.target.value)} maxLength={120} placeholder={sender?.default_from_name || 'Your company name'} /></label>
        <label className="text-xs font-semibold text-slate-500">Reply-To<Input className="mt-1" type="email" value={replyTo} onChange={(e) => setReplyTo(e.target.value)} placeholder={sender?.default_reply_to || 'Your company email'} /></label>
        <label className="text-xs font-semibold text-slate-500">Label in MailMaster<Input className="mt-1" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} placeholder="Platform email service" /></label>
        {canConfigureService ? (
          <p className="text-xs text-slate-500">The sending address and mail server are shared by every company. Change them in <a className="font-semibold text-blue-600 underline" href="/master-console?tab=email-config">Commercial Console → Email Settings</a>.</p>
        ) : (
          <p className="text-xs text-slate-500">The sending address belongs to the platform. To send from your own address, connect Google or another mailbox.</p>
        )}
        <DialogFooter><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function EngageXMailMaster() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState('campaigns');
  const [senders, setSenders] = useState([]);
  const [canManage, setCanManage] = useState(false);
  const [platformRemoved, setPlatformRemoved] = useState(false);
  const [canConfigurePlatform, setCanConfigurePlatform] = useState(false);
  const [lists, setLists] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [hiddenStarters, setHiddenStarters] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [builder, setBuilder] = useState(null);
  const [openId, setOpenId] = useState(params.get('campaign'));
  const [refreshKey, setRefreshKey] = useState(0);
  const [reconnectedFor, setReconnectedFor] = useState(null);

  const loadSenders = useCallback(async () => { const d = await engagexApi.senders(); setSenders(d.senders || []); setCanManage(!!d.can_manage); setPlatformRemoved(!!d.platform_removed); setCanConfigurePlatform(!!d.can_configure_platform_service); return d.senders || []; }, []);
  const loadLists = useCallback(async () => { const d = await engagexApi.lists(); setLists(d.items || []); }, []);
  const loadTemplates = useCallback(async () => { const d = await engagexApi.templates('email'); setTemplates((d.items || []).map((t) => ({ ...t, starter: false }))); setHiddenStarters(d.hidden_starters || []); }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const loaded = await loadSenders();
      await Promise.all([loadLists(), loadTemplates()]);
      if (params.get('new')) { setBuilder(blankCampaign(loaded)); params.delete('new'); setParams(params, { replace: true }); }
    } catch (error) { setLoadError(engagexError(error)); }
    finally { setLoading(false); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadAll(); }, [loadAll]);

  useEffect(() => { const id = params.get('campaign'); if (id) setOpenId(id); }, [params]);

  // Back from Google's account chooser (see backend/engagex/google_sender.py).
  useEffect(() => {
    const providerKey = params.get('google') ? 'google' : params.get('microsoft') ? 'microsoft' : null;
    const outcome = providerKey && params.get(providerKey);
    const providerName = providerKey === 'microsoft' ? 'Microsoft' : 'Google';
    const tabParam = params.get('tab');
    if (!outcome && !tabParam) return;
    if (tabParam) setTab(tabParam);
    const backToCampaign = params.get('campaign');
    if (outcome === 'connected' && backToCampaign) {
      // Reconnected from a paused campaign: stay on it and offer Resume.
      toast.success(`${params.get('email') || `Your ${providerName} account`} is reconnected`, { description: 'Press Resume to continue the campaign from where it stopped.' });
      setReconnectedFor(backToCampaign);
      loadSenders().catch(() => {});
    } else if (outcome === 'connected') {
      toast.success(`${params.get('email') || `Your ${providerName} account`} is connected`, { description: 'Choose it as the sender when you create a campaign, or make it the default.' });
      setTab('senders');
      loadSenders().catch(() => {});
    } else if (outcome) {
      toast.error(params.get('reason') || `${providerName} sign-in did not complete.`);
      if (!backToCampaign) setTab('senders');
    }
    ['google', 'microsoft', 'email', 'reason', 'tab'].forEach((k) => params.delete(k));
    setParams(params, { replace: true });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const companyName = senders.find((s) => s.id === PLATFORM)?.default_from_name || senders.find((s) => s.id === PLATFORM)?.from_name || user?.company_name || 'Your company';
  const platform = senders.find((s) => s.id === PLATFORM);
  const startNew = () => { setBuilder(blankCampaign(senders)); setTab('campaigns'); };
  const closeSheet = (open) => { if (open) return; setOpenId(null); if (params.get('campaign')) { params.delete('campaign'); setParams(params, { replace: true }); } };

  return (
    <div className="space-y-5 sm:space-y-6 w-full min-w-0 text-slate-800 dark:text-slate-100">
      <PageBanner
        icon={Mail}
        eyebrow="EngageX · MailMaster"
        title="Email Campaigns"
        subtitle="Design, send and track bulk emails to your clients — from the platform service or your own mailbox."
        stats={[
          { label: 'Lists', value: fmtNumber(lists.length), loading },
          { label: 'Contacts', value: fmtNumber(lists.reduce((n, l) => n + (l.counts?.subscribed || 0), 0)), loading },
          { label: 'Senders', value: fmtNumber(senders.length), loading },
        ]}
      />

      {loadError && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
          <span className="flex items-center gap-2"><AlertTriangle className="h-4 w-4 shrink-0" />Couldn’t load MailMaster: {loadError}</span>
          <Button size="sm" variant="outline" onClick={loadAll}><RefreshCw className="h-4 w-4 mr-1.5" />Retry</Button>
        </div>
      )}
      {loading ? <LoadingState /> : builder ? (
        <ExCard icon={Megaphone} title={builder.id ? 'Edit campaign' : 'New email campaign'} color={BRAND.email}>
          <CampaignBuilder
            key={builder.id || 'new'}
            initial={builder}
            senders={senders}
            lists={lists}
            templates={templates}
            hiddenStarters={hiddenStarters}
            companyName={companyName}
            onTemplateSaved={loadTemplates}
            onClose={() => { setBuilder(null); setRefreshKey((k) => k + 1); }}
            onLaunched={(id) => { setBuilder(null); setRefreshKey((k) => k + 1); setOpenId(id); }}
          />
        </ExCard>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList className="h-auto">
            <TabsTrigger value="campaigns"><Megaphone className="h-4 w-4 mr-1.5" />Campaigns</TabsTrigger>
            <TabsTrigger value="audience"><Users className="h-4 w-4 mr-1.5" />Audience</TabsTrigger>
            <TabsTrigger value="templates"><FileText className="h-4 w-4 mr-1.5" />Templates</TabsTrigger>
            <TabsTrigger value="senders"><Inbox className="h-4 w-4 mr-1.5" />Senders</TabsTrigger>
            <TabsTrigger value="unsubscribed"><ShieldOff className="h-4 w-4 mr-1.5" />Unsubscribed</TabsTrigger>
          </TabsList>

          <TabsContent value="campaigns" className="mt-4 space-y-4">
            {platform && !platform.enabled && senders.length === 1 && (
              <GuidanceNote tone="warning">The platform email service is not configured yet. Add your own email account in <button type="button" className="font-semibold underline" onClick={() => setTab('senders')}>Senders</button> to start sending.</GuidanceNote>
            )}
            <ExCard icon={Megaphone} title="Campaigns" color={BRAND.email} description="Drafts, scheduled and sent campaigns with delivery and open reports.">
              <CampaignTable channel="email" refreshKey={refreshKey} onOpen={(c) => setOpenId(c.id)}
                emptyAction={<Button size="sm" onClick={startNew}>Create campaign</Button>}
                extraActions={<Button size="sm" className="bg-indigo-600 hover:bg-indigo-700 text-white" onClick={startNew}><Plus className="h-4 w-4 mr-1" />Create campaign</Button>} />
            </ExCard>
          </TabsContent>
          <TabsContent value="audience" className="mt-4"><ExCard icon={Users} title="Audience lists" color={BRAND.email}><AudiencePanel lists={lists} reload={loadLists} /></ExCard></TabsContent>
          <TabsContent value="templates" className="mt-4">
            <ExCard icon={FileText} title="Email templates" color={BRAND.email}>
              <TemplatesPanel templates={templates} hiddenStarters={hiddenStarters} companyName={companyName} reload={loadTemplates}
                onUse={(t) => setBuilder({ ...blankCampaign(senders), subject: t.subject || '', preview_text: t.preview_text || '', html: t.html, template_id: t.starter ? null : t.id })} />
            </ExCard>
          </TabsContent>
          <TabsContent value="senders" className="mt-4"><ExCard icon={Inbox} title="Sender accounts" color={BRAND.email}><SendersPanel senders={senders} canManage={canManage} canConfigurePlatform={canConfigurePlatform} platformRemoved={platformRemoved} companyName={companyName} reload={loadSenders} /></ExCard></TabsContent>
          <TabsContent value="unsubscribed" className="mt-4"><ExCard icon={ShieldOff} title="Unsubscribed" color={BRAND.email}><OptOutPanel channel="email" /></ExCard></TabsContent>
        </Tabs>
      )}

      <CampaignSheet
        channel="email"
        campaignId={openId}
        open={!!openId}
        reconnected={!!openId && reconnectedFor === openId}
        onOpenChange={closeSheet}
        onChanged={() => { setRefreshKey((k) => k + 1); loadLists().catch(() => {}); }}
        onEditDraft={(doc) => { setOpenId(null); setBuilder(campaignFromDoc(doc, senders)); }}
        onDuplicate={async (doc) => {
          try { const res = await engagexApi.duplicateMailCampaign(doc.id); const full = await engagexApi.campaign('email', res.campaign.id); setOpenId(null); setBuilder(campaignFromDoc(full.campaign, senders)); toast.success('Duplicated as a new draft'); }
          catch (error) { toast.error(engagexError(error)); }
        }}
      />
    </div>
  );
}
