// ClientSync > Documents Depot.
// A client asks for a document in their WhatsApp group; the file is found in that client's Drive folder only and is sent back
// automatically, after staff approval, or only by an Admin, depending on three lists. It shares only DATA with the Client Portal
// (the client's saved Drive folder and the hidden-file list); it does not use any Client Portal page.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Check, EyeOff, FileSearch, FolderOpen, HardDrive, Lock, Plus, RefreshCcw, RotateCcw, Search, X } from 'lucide-react';
import { toast } from 'sonner';
import api, { BASE_URL } from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { PageHeader } from '@/components/layout/PageHeader';
import Modal from '@/components/databridge/Modal';
import { Btn, Card, Chip, Field, Note, Seg, SquareSwitch, Tick, cx, inputCls } from '@/components/databridge/ui';
import { errText } from '@/components/databridge/api';

const BASE = '/documents-depot';
const TIER_LABEL = { auto: 'Send automatically', approve: 'Staff approves first', admin: 'Admin only' };
const TIER_TONE = { auto: 'green', approve: 'amber', admin: 'red' };

const get = (u, params) => api.get(BASE + u, { params }).then((r) => r.data);
const send = (method, u, body) => api({ method, url: BASE + u, data: body }).then((r) => r.data);

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date().toDateString() === d.toDateString();
  return d.toLocaleString('en-IN', today ? { hour: 'numeric', minute: '2-digit', hour12: true } : { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true });
}

function size(n) {
  if (!n) return '';
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

function Tabs({ value, onChange, pending, groups }) {
  return (
    <Seg label="Section" value={value} onChange={onChange} options={[
      { value: 'requests', label: 'Requests', count: pending },
      { value: 'groups', label: 'Linked groups', count: groups },
      { value: 'rules', label: 'Document rules' },
      { value: 'guide', label: 'Group message' },
      { value: 'office', label: 'Office computer' },
    ]} />
  );
}

/* ───────────────────────────── Requests ───────────────────────────── */

function FileRow({ name, path, meta, tone, chip, picked, radio, onPick, locked }) {
  const Wrap = onPick ? 'label' : 'div';
  return (
    <Wrap className={cx('flex items-center gap-3 border px-3 py-2.5', onPick && 'cursor-pointer', picked ? 'border-[#1F6FB2] bg-blue-50/50 dark:bg-sky-950/30' : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900')}>
      {onPick && (
        <>
          <input type="radio" checked={!!radio} onChange={onPick} aria-label={name} className="sr-only" />
          <span aria-hidden="true" className={cx('flex h-4 w-4 shrink-0 items-center justify-center border-2', radio ? 'border-[#0D3B66] bg-[#0D3B66] dark:border-sky-400 dark:bg-sky-500' : 'border-slate-400 bg-white dark:border-slate-500 dark:bg-slate-900')}>
            {radio && <Check className="h-3 w-3 text-white" strokeWidth={3} />}
          </span>
        </>
      )}
      <div className={cx('flex h-9 w-9 shrink-0 items-center justify-center border text-[10px] font-extrabold', locked ? 'border-slate-300 bg-white text-slate-500' : 'border-red-200 bg-red-50 text-red-600')}>
        {locked ? <Lock className="h-4 w-4" /> : (String(name || '').split('.').pop() || 'FILE').slice(0, 4).toUpperCase()}
      </div>
      <div className="min-w-0 flex-1">
        <div className="break-words text-[13px] font-bold text-slate-900 dark:text-slate-100">{name}</div>
        {(path || meta) && <div className="break-words text-xs text-slate-500 dark:text-slate-400">{[path, meta].filter(Boolean).join(' · ')}</div>}
      </div>
      {chip && <Chip tone={tone}>{chip}</Chip>}
    </Wrap>
  );
}

function ReqCard({ r, isAdmin, onDone, onFind }) {
  const [sel, setSel] = useState(() => (r.suggested_file_id && !r.candidates.find((c) => c.file_id === r.suggested_file_id)?.locked ? r.suggested_file_id : ''));
  const [extra, setExtra] = useState(null);          // a file picked from Drive through "Choose another file"
  const [busy, setBusy] = useState('');
  const cands = r.candidates.filter((c) => !c.locked || !isAdmin);
  const adminOnlyForMe = r.admin_only && !isAdmin;
  const shown = extra && !cands.find((c) => c.file_id === extra.file_id) ? [...cands, { ...extra, picked: true }] : cands;
  const lockedCount = r.candidates.filter((c) => c.locked).length;

  const act = async (kind, fn, ok) => {
    setBusy(kind);
    try { await fn(); if (ok) toast.success(ok); await onDone(); } catch (e) { toast.error(errText(e)); await onDone(); } finally { setBusy(''); }
  };

  return (
    <Card padded={false}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-200 px-4 py-2.5 text-[13px] dark:border-slate-700">
        {r.admin_only ? <Chip tone="red"><Lock className="h-3 w-3" /> Admin only</Chip> : <Chip tone="amber">Waiting for you</Chip>}
        {r.after_hours && <Chip tone="grey" title="Asked outside office hours. The group was told it will be shared on the next working day.">After hours · until {when(r.hold_until)}</Chip>}
        <span className="font-bold text-slate-900 dark:text-slate-100">{r.group_name || r.client_name}</span>
        <span className="text-slate-500">{r.sender_name} · client</span>
        {r.needs_admin && <Chip tone="blue">Admin told</Chip>}
        <span className="ml-auto text-xs text-slate-400">{when(r.created_at)}</span>
      </div>
      <div className="space-y-3 px-4 py-3">
        <div className="border-l-4 border-[#0D3B66] bg-slate-50 px-3 py-2 text-[14px] text-slate-800 dark:bg-slate-900 dark:text-slate-100">“{r.text}”</div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
          {r.tags?.length > 0 && <><span>Understood as</span>{r.tags.map((t) => <Chip key={t} tone="blue">{t}</Chip>)}</>}
          <Chip tone={TIER_TONE[r.tier] || 'amber'}>{TIER_LABEL[r.tier] || 'Staff approves first'}</Chip>
          {r.replied_at && <Chip tone="grey">Replied: we will share it shortly</Chip>}
        </div>

        {r.portal_link_sent && (
          <div className="flex flex-wrap items-center gap-2 border border-green-200 bg-green-50 px-3 py-2 text-[13px] text-green-800">
            <Chip tone="green"><Check className="h-3 w-3" /> Portal link sent</Chip>
            <span>The group was told to open their Client Portal, so the client is not left waiting.</span>
          </div>
        )}
        {r.note === 'no_folder' && <Note tone="amber">This client has no Drive folder yet. Set one in Linked groups, then ask again.</Note>}
        {r.note === 'drive_error' && <Note tone="amber">Google Drive could not be read just now. Use “Choose another file” to try again.</Note>}
        {r.note === 'auto_failed' && <Note tone="amber">It should have gone automatically but did not send. You can send it yourself.</Note>}
        {r.note === 'no_local_source' && <Note tone="amber">This group uses the office computer, but none is chosen. Choose it in the Office computer tab.</Note>}
        {r.note === 'local_not_shared' && <Note tone="amber">The office computer has stopped sharing its folder. Share it again from the agent's tray menu.</Note>}
        {r.note === 'local_not_admin' && <Note tone="amber">The office computer is no longer connected to an Admin, so it cannot share files. Connect an Admin's computer in the Office computer tab, or send this from Google Drive.</Note>}
        {r.note === 'no_local_folder' && <Note tone="amber">This group has no folder on the office computer yet. Choose it in Linked groups.</Note>}
        {r.note === 'local_failed' && <Note tone="amber">The office computer could not send it: {r.local_error || 'unknown reason'} Check the file and send again.</Note>}
        {r.note === 'computer_offline' && <Note tone="amber">The office computer was off for 3 days, so the file was not sent. Send it again when the computer is on.</Note>}
        {r.fetching && (
          <div className="flex flex-wrap items-center gap-2 border border-sky-200 bg-sky-50 px-3 py-2 text-[13px] text-sky-900 dark:border-sky-900 dark:bg-sky-950/30 dark:text-sky-100">
            <Chip tone="blue"><HardDrive className="h-3 w-3" /> From the office computer</Chip>
            <span>{r.fetching.name || 'An Admin-only file'} is being fetched{r.fetching.by_name ? ` (sent by ${r.fetching.by_name})` : ''}. It goes to the group as soon as the office computer is on.</span>
          </div>
        )}

        {adminOnlyForMe ? (
          <div className="flex items-center gap-3 border border-slate-200 bg-slate-50 px-3 py-2.5 opacity-80 dark:border-slate-700 dark:bg-slate-900">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center border border-slate-300 bg-white text-slate-500"><Lock className="h-4 w-4" /></div>
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-bold text-slate-700 dark:text-slate-200">{lockedCount ? 'A matching file was found' : 'This is an Admin-only document'}</div>
              <div className="text-xs text-slate-500">The name is hidden from staff for restricted documents.</div>
            </div>
          </div>
        ) : shown.length > 0 ? (
          <div className="space-y-2">
            {shown.map((c) => (
              c.locked
                ? <FileRow key={c.file_id || Math.random()} name="Admin-only file" meta="Only an Admin can choose this" locked />
                : <FileRow key={c.file_id} name={c.name} path={c.path} meta={size(c.size)} onPick={() => setSel(c.file_id)} radio={sel === c.file_id} picked={sel === c.file_id}
                    tone={c.tier === 'admin' ? 'red' : 'green'} chip={c.learned ? `Learned${c.learned_times > 1 ? ` · sent ${c.learned_times}×` : ''}` : c.file_id === r.suggested_file_id ? 'Best match' : c.tier === 'admin' ? 'Admin only' : undefined} />
            ))}
            {shown.length > 1 && !sel && <p className="text-xs text-slate-500">More than one file fits. Choose the right one.</p>}
          </div>
        ) : (
          !r.note && <p className="text-[13px] text-slate-600 dark:text-slate-300">Nothing found in this client's folder for this request.</p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 bg-slate-50 px-4 py-2.5 dark:border-slate-700 dark:bg-slate-900">
        {adminOnlyForMe ? (
          <>
            <Btn kind="navy" icon={Check} busy={busy === 'tell'} disabled={r.needs_admin || !!busy} onClick={() => act('tell', () => send('post', `/requests/${r.id}/tell-admin`), 'An admin has been told.')}>
              {r.needs_admin ? 'Admin told' : 'Tell an admin'}
            </Btn>
            <Btn busy={busy === 'ignore'} disabled={!!busy} onClick={() => act('ignore', () => send('post', `/requests/${r.id}/ignore`))}>Ignore</Btn>
            <span className="text-xs text-slate-500">Staff cannot send this file, even by picking it from Drive. An admin or super admin will see this card with a Send button.</span>
          </>
        ) : (
          <>
            <Btn kind="green" icon={Check} busy={busy === 'send'} disabled={!sel || !!busy || !!r.fetching}
              onClick={() => act('send', async () => {
                const d = await send('post', `/requests/${r.id}/send`, { file_id: sel });
                if (d?.status === 'fetching') toast.success(d.computer_online ? 'Fetching from the office computer. It reaches the group in a few seconds.' : 'The office computer is off. The file goes to the group as soon as it is on.');
                else toast.success('Sent to the group.');
              })}>Send to group</Btn>
            <Btn icon={Search} disabled={!!busy} onClick={() => onFind(r, (f) => { setExtra(f); setSel(f.file_id); })}>{shown.length ? 'Choose another file' : 'Pick a file from Drive'}</Btn>
            {!r.replied_at && <Btn disabled={!!busy} busy={busy === 'reply'} onClick={() => act('reply', () => send('post', `/requests/${r.id}/reply`, {}), 'Reply sent to the group.')}>Reply: we will share it shortly</Btn>}
            <Btn busy={busy === 'ignore'} disabled={!!busy} onClick={() => act('ignore', () => send('post', `/requests/${r.id}/ignore`))}>Ignore</Btn>
            <Btn busy={busy === 'notreq'} disabled={!!busy} onClick={() => act('notreq', () => send('post', `/requests/${r.id}/ignore`, { not_request: true }), 'Learned: messages like this will not be picked up again.')}>Not a request</Btn>
          </>
        )}
      </div>
    </Card>
  );
}

function DoneRow({ r, isAdmin }) {
  const auto = r.status === 'auto_sent';
  const sent = r.status === 'sent';
  const fname = r.sent_file?.name;
  return (
    <Card padded={false}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-[13px]">
        {auto ? <Chip tone="green"><Check className="h-3 w-3" /> Sent automatically</Chip>
          : sent ? <Chip tone="blue"><Check className="h-3 w-3" /> Sent{r.handled_by_name ? ` by ${r.handled_by_name}` : ''}</Chip>
            : <Chip tone="grey">Ignored</Chip>}
        <span className="font-bold text-slate-900 dark:text-slate-100">{r.group_name || r.client_name}</span>
        <span className="text-slate-500">{r.sender_name} asked for “{(r.tags && r.tags[0]) || r.text}”</span>
        {(auto || sent) && <span className="text-slate-700 dark:text-slate-300">{fname || (isAdmin ? '' : 'An Admin-only file')}</span>}
        {(auto || sent) && r.sent_file?.source === 'local' && <Chip tone="grey"><HardDrive className="h-3 w-3" /> Office computer</Chip>}
        <span className="ml-auto text-xs text-slate-400">{when(r.handled_at || r.created_at)}</span>
      </div>
    </Card>
  );
}

function FindFileDialog({ target, onClose }) {
  const [q, setQ] = useState('');
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    if (!target) return undefined;
    let live = true;
    const t = setTimeout(() => {
      get(`/requests/${target.r.id}/search`, { q }).then((d) => { if (live) { setRows(d.items); setErr(d.note === 'no_folder' ? 'This client has no Drive folder yet.' : d.note === 'drive_error' ? 'Google Drive could not be read just now.' : ''); } })
        .catch((e) => { if (live) setErr(errText(e)); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [target, q]);
  useEffect(() => { if (target) { setQ(''); setRows(null); setErr(''); } }, [target]);
  return (
    <Modal open={!!target} onClose={onClose} title="Choose a file from this client's folder" subtitle="Only files inside this client's Drive folder are shown."
      footer={<Btn onClick={onClose}>Close</Btn>}>
      <div className="space-y-3">
        <input autoFocus aria-label="Search the client's folder" className={inputCls} placeholder="Type part of the file name" value={q} onChange={(e) => setQ(e.target.value)} />
        {err && <Note tone="amber">{err}</Note>}
        {rows && rows.length === 0 && !err && <p className="text-sm text-slate-500">No file found. Try a shorter name.</p>}
        <div className="max-h-[22rem] space-y-2 overflow-y-auto">
          {(rows || []).map((f, i) => (f.locked
            ? <FileRow key={i} name="Admin-only file" meta="Only an Admin can choose this" locked />
            : (
              <button key={f.file_id} type="button" data-no-save="1" className="block w-full text-left" onClick={() => { target.pick(f); onClose(); }}>
                <FileRow name={f.name} path={f.path} meta={size(f.size)} chip={f.tier === 'admin' ? 'Admin only' : undefined} tone="red" />
              </button>
            )))}
        </div>
      </div>
    </Modal>
  );
}

function RequestsPage({ isAdminHint, onCount }) {
  const { user } = useAuth() || {};
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [find, setFind] = useState(null);
  const timer = useRef(null);
  const load = useCallback(async () => {
    try {
      const d = await get('/requests', { status: 'all', limit: 100 });
      setData(d); setErr('');
      if (onCount) onCount((d.items || []).filter((r) => r.status === 'pending').length);
    } catch (e) { setErr(errText(e)); }
  }, [onCount]);
  useEffect(() => {
    load();
    timer.current = setInterval(() => { if (!document.hidden) load(); }, 20000);
    return () => clearInterval(timer.current);
  }, [load]);
  const isAdmin = data?.is_admin ?? isAdminHint;
  const pending = (data?.items || []).filter((r) => r.status === 'pending');
  const done = (data?.items || []).filter((r) => r.status !== 'pending').slice(0, 20);
  const name = user?.full_name || user?.name || '';
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="flex items-center gap-2 text-xs text-slate-500">Signed in as <Chip tone="grey">{isAdmin ? `Admin${name ? ` · ${name}` : ''}` : name || 'You'}</Chip></span>
        <Btn icon={RefreshCcw} onClick={load}>Refresh</Btn>
      </div>
      {err && <Note tone="red">{err}</Note>}
      {data?.office_computer && !data.office_computer.online && (
        <Note tone="amber">The office computer ({data.office_computer.machine_name || 'chosen in Office computer'}) is off{data.office_computer.last_seen ? `, last seen ${when(data.office_computer.last_seen)}` : ''}. Files from it wait and go when it is back on; files from Google Drive are not affected.</Note>
      )}
      {!data && !err && <p className="px-1 text-sm text-slate-500">Loading…</p>}
      {data && pending.length === 0 && (
        <Card><p className="text-sm text-slate-600 dark:text-slate-300">Nothing is waiting. When a client asks for a document in a linked WhatsApp group, it appears here.</p></Card>
      )}
      {pending.map((r) => <ReqCard key={r.id} r={r} isAdmin={isAdmin} onDone={load} onFind={(req, pick) => setFind({ r: req, pick })} />)}
      {done.length > 0 && <h2 className="pt-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">Handled</h2>}
      {done.map((r) => <DoneRow key={r.id} r={r} isAdmin={isAdmin} />)}
      <FindFileDialog target={find} onClose={() => setFind(null)} />
    </div>
  );
}

/* ───────────────────────────── Linked groups ───────────────────────────── */

function guessClient(groupName, clients) {
  const g = ` ${String(groupName || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
  let best = null;
  clients.forEach((c) => {
    const n = String(c.name || '').toLowerCase().replace(/\b(pvt|private|ltd|limited|llp|and|co)\b/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim();
    if (n.length >= 4 && g.includes(` ${n} `) && (!best || n.length > best.len)) best = { c, len: n.length };
  });
  return best?.c || null;
}

function LinkDialog({ open, onClose, options, fetching, editing, preset, onSaved, canUnlink }) {
  const [jid, setJid] = useState('');
  const [clientId, setClientId] = useState('');
  const [picked, setPicked] = useState({});          // phone -> {name, on}
  const [anyone, setAnyone] = useState(false);
  const [phone, setPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmUnlink, setConfirmUnlink] = useState(false);
  const client = options?.clients.find((c) => c.id === clientId);
  const group = options?.groups.find((g) => g.jid === jid);

  useEffect(() => {
    if (!open) return;
    setConfirmUnlink(false); setPhone('');
    if (editing) {
      setJid(editing.group_jid); setClientId(editing.client_id); setAnyone(!!editing.anyone);
      const p = {}; (editing.requesters || []).forEach((r) => { p[r.phone] = { name: r.name, on: true }; });
      setPicked(p);
    } else {
      setJid(preset?.jid || ''); setClientId(preset?.clientId || ''); setAnyone(false); setPicked({});
    }
  }, [open, editing, preset]);

  // people come from the client's contact list; ticking is the person's choice
  useEffect(() => {
    if (!client) return;
    setPicked((cur) => {
      const next = { ...cur };
      client.people.forEach((p) => { if (!next[p.phone]) next[p.phone] = { name: p.name, on: !editing && Object.keys(cur).length === 0 ? true : false }; });
      return next;
    });
  }, [client, editing]);

  const people = useMemo(() => Object.entries(picked).map(([ph, v]) => ({ phone: ph, ...v })), [picked]);
  const onGroup = (v) => {
    setJid(v);
    if (!editing && !clientId && options) { const g = options.groups.find((x) => x.jid === v); const c = guessClient(g?.name, options.clients); if (c) setClientId(c.id); }
  };
  const addPhone = () => {
    const d = phone.replace(/\D/g, '');
    if (d.length < 10) { toast.error('Type the full 10-digit mobile number.'); return; }
    setPicked((p) => ({ ...p, [d.slice(-10)]: { name: '', on: true } })); setPhone('');
  };
  const save = async () => {
    const requesters = people.filter((p) => p.on).map((p) => ({ name: p.name || '', phone: p.phone }));
    if (!jid) { toast.error('Choose the WhatsApp group.'); return; }
    if (!clientId) { toast.error('Choose the client.'); return; }
    if (!requesters.length && !anyone) { toast.error('Tick at least one person who may ask, or choose Anyone in this group.'); return; }
    setBusy(true);
    try {
      const body = { group_jid: jid, group_name: group?.name || editing?.group_name || '', session_id: group?.session_id || editing?.session_id || null, client_id: clientId, requesters, anyone };
      if (editing) await send('put', `/groups/${editing.id}`, body); else await send('post', '/groups', body);
      toast.success(editing ? 'Saved.' : 'Linked. This group is now being watched.');
      await onSaved(); onClose();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  const unlink = async () => {
    if (!confirmUnlink) { setConfirmUnlink(true); return; }
    setBusy(true);
    try { await send('delete', `/groups/${editing.id}`); toast.success('Unlinked.'); await onSaved(); onClose(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  const choices = (options?.groups || []).filter((g) => !g.linked || g.jid === jid);
  return (
    <Modal open={open} onClose={onClose} title={editing ? 'Edit linked group' : 'Link a WhatsApp group to a client'}
      subtitle="Requests in this group are matched only to this client's Drive folder."
      footer={<>
        {editing && canUnlink && <Btn kind="danger" busy={busy} onClick={unlink} className="mr-auto">{confirmUnlink ? 'Click again to unlink' : 'Unlink group'}</Btn>}
        <Btn onClick={onClose}>Cancel</Btn>
        <Btn kind="green" icon={Check} busy={busy} onClick={save}>{editing ? 'Save' : 'Save and start watching'}</Btn>
      </>}>
      <div className="space-y-4">
        <Field label="WhatsApp group">
          <select className={inputCls} value={jid} disabled={!!editing} onChange={(e) => onGroup(e.target.value)}>
            <option value="">Choose a group…</option>
            {choices.map((g) => <option key={g.jid} value={g.jid}>{g.name}</option>)}
          </select>
          {choices.length === 0 && (fetching || options) && <span className="mt-1 block text-xs text-slate-500">{fetching ? 'Getting the groups of your WhatsApp number…' : (options?.groups_problem || 'No WhatsApp groups found for your number.')}</span>}
        </Field>
        <Field label="Client">
          <select className={inputCls} value={clientId} onChange={(e) => { setClientId(e.target.value); if (!editing) setPicked({}); }}>
            <option value="">Choose a client…</option>
            {(options?.clients || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          {!editing && clientId && guessClient(group?.name, options.clients)?.id === clientId && <span className="mt-1 block text-xs text-slate-500">Picked from the group name. Change it if it is wrong.</span>}
        </Field>
        <Field label="Drive folder">
          <div className="flex min-h-9 items-center justify-between gap-2 border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
            <span className="flex min-w-0 items-center gap-2"><FolderOpen className="h-4 w-4 shrink-0 text-slate-500" /><span className="min-w-0">{client?.drive_folder_name || (client ? 'Not set yet' : 'Choose a client first')}</span></span>
            {client && (client.drive_folder_id ? <Chip tone="green"><Check className="h-3 w-3" /> Found</Chip> : <Chip tone="amber">Folder not set</Chip>)}
          </div>
          {client && !client.drive_folder_id && <span className="mt-1 block text-xs text-slate-500">You can link now and set the folder after, or connect it in Client Portal › Smart Connect.</span>}
        </Field>
        <div>
          <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Who can ask for documents</span>
          <div className="space-y-2 border border-slate-200 p-3 text-[13px] dark:border-slate-700">
            {people.map((p) => (
              <label key={p.phone} className="flex flex-wrap items-center gap-2.5">
                <Tick checked={p.on} label={p.name || p.phone} onChange={(v) => setPicked((c) => ({ ...c, [p.phone]: { ...c[p.phone], on: v } }))} />
                <span className="font-semibold text-slate-800 dark:text-slate-100">{p.name || 'Contact'}</span>
                <span className="text-slate-500">+91 {p.phone.slice(0, 2)}•••• ••{p.phone.slice(-3)}</span>
              </label>
            ))}
            {people.length === 0 && <p className="text-xs text-slate-500">{client ? 'This client has no mobile numbers saved. Add one below, or choose Anyone in this group.' : 'Choose a client to see its contact people.'}</p>}
            <label className="flex items-center gap-2.5"><Tick checked={anyone} label="Anyone in this group" onChange={setAnyone} /><span className="font-semibold text-slate-800 dark:text-slate-100">Anyone in this group</span><Chip tone="amber">Not advised</Chip></label>
          </div>
          <div className="mt-2 flex gap-2">
            <input aria-label="Add a mobile number" className={cx(inputCls, 'flex-1')} placeholder="Add a mobile number" inputMode="numeric" value={phone} onChange={(e) => setPhone(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addPhone(); } }} />
            <Btn onClick={addPhone}>Add</Btn>
          </div>
          <span className="mt-1 block text-xs text-slate-500">People come from the client's contact list. Others in the group are ignored.</span>
        </div>
        <div className="border border-blue-200 bg-blue-50 px-3 py-2.5 text-xs text-slate-700">
          What may go without approval, what needs approval and what only an admin can send is set once for the whole firm, in <span className="font-bold">Document rules</span>.
        </div>
      </div>
    </Modal>
  );
}

function FolderDialog({ target, onClose, onSaved }) {
  const [v, setV] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (target) setV(''); }, [target]);
  const save = async () => {
    setBusy(true);
    try { await send('post', `/groups/${target.id}/folder`, { folder_id_or_url: v }); toast.success('Drive folder saved for this client.'); await onSaved(); onClose(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal open={!!target} onClose={onClose} title="Set the Drive folder" subtitle={target ? `For ${target.client_name}. Nothing in Drive is moved or created.` : ''}
      footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="green" icon={Check} busy={busy} disabled={!v.trim()} onClick={save}>Save folder</Btn></>}>
      <Field label="Drive folder link or ID">
        <input autoFocus className={inputCls} placeholder="Paste the folder link" value={v} onChange={(e) => setV(e.target.value)} />
        <span className="mt-1 block text-xs text-slate-500">To connect every client at once, use Client Portal › Smart Connect › Auto-connect all clients.</span>
      </Field>
    </Modal>
  );
}

const PAGE_STEP = 50;
const SORTS = [
  { value: 'recent', label: 'Recent activity' },
  { value: 'name', label: 'Name A to Z' },
  { value: 'members', label: 'Most members' },
];

function ago(iso) {
  if (!iso) return '';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const m = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (m < 2) return 'just now';
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  if (d === 1) return 'yesterday';
  if (d < 14) return `${d} days ago`;
  if (d < 60) return `${Math.round(d / 7)} weeks ago`;
  return `${Math.round(d / 30)} months ago`;
}

function clock(d) {
  return d ? d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true }) : '';
}

// The part of a name that matches the search is marked, so it is clear why the group is listed.
function Hi({ text, q }) {
  const t = String(text || '');
  const n = String(q || '').trim().toLowerCase();
  if (!n) return t;
  const parts = [];
  const low = t.toLowerCase();
  let i = 0;
  for (let at = low.indexOf(n); at !== -1; at = low.indexOf(n, i)) {
    if (at > i) parts.push(t.slice(i, at));
    parts.push(<mark key={at} className="bg-amber-200 px-0.5 text-slate-900">{t.slice(at, at + n.length)}</mark>);
    i = at + n.length;
  }
  parts.push(t.slice(i));
  return <>{parts}</>;
}

function GroupsPage({ onCount }) {
  const [data, setData] = useState(null);
  const [options, setOptions] = useState(null);
  const [fetching, setFetching] = useState(false);
  const [folders, setFolders] = useState({});
  const [err, setErr] = useState('');
  const [dlg, setDlg] = useState({ open: false, editing: null, preset: null });
  const [folderFor, setFolderFor] = useState(null);
  const [sourceFor, setSourceFor] = useState(null);
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('all');
  const [sort, setSort] = useState('recent');
  const [limit, setLimit] = useState(PAGE_STEP);
  const [refreshing, setRefreshing] = useState(false);
  const [updatedAt, setUpdatedAt] = useState(null);
  const [live, setLive] = useState(false);           // true while the live connection is open; otherwise the list checks every 30 seconds
  const optionsRef = useRef(null);
  const foldersRef = useRef({});
  const busyRef = useRef(false);
  const lastRef = useRef(0);
  optionsRef.current = options;
  foldersRef.current = folders;

  // Shows the groups, and tells the person when new ones turned up (never on the very first load).
  const takeOptions = useCallback((o, announce) => {
    const before = optionsRef.current;
    setOptions(o);
    setUpdatedAt(new Date());
    lastRef.current = Date.now();
    let added = 0;
    if (before?.groups?.length) {
      const had = new Set(before.groups.map((g) => g.jid));
      added = o.groups.filter((g) => !had.has(g.jid)).length;
      if (announce && added) toast.success(`${added} new ${added === 1 ? 'group' : 'groups'} found`);
    }
    return added;
  }, []);

  const loadFolders = useCallback((items, all) => {
    items.forEach((g) => {
      if (!all && foldersRef.current[g.id]) return;
      if (!g.drive_folder_id && g.source !== 'local') { setFolders((f) => ({ ...f, [g.id]: { status: 'missing' } })); return; }
      get(`/groups/${g.id}/folder`).then((x) => setFolders((f) => ({ ...f, [g.id]: x }))).catch(() => setFolders((f) => ({ ...f, [g.id]: { status: 'error' } })));
    });
  }, []);

  // quiet = a live update: no error banner, folder checks only for groups not seen before.
  const load = useCallback(async (quiet) => {
    if (quiet && busyRef.current) return null;      // a live update never piles on top of a load in progress
    busyRef.current = true;
    try {
      const d = await get('/groups'); setData(d); setErr('');
      if (onCount) onCount(d.items.length);
      if (d.can_manage) {
        try { takeOptions(await get('/groups/options'), quiet); }
        catch (_) { if (!quiet) setOptions({ groups: [], clients: [] }); }
      }
      loadFolders(d.items, !quiet);
      return d;
    } catch (e) { if (!quiet) setErr(errText(e)); return null; }
    finally { busyRef.current = false; }
  }, [onCount, takeOptions, loadFolders]);

  // Asks WhatsApp itself for the number's current groups (a new group, a renamed one, one the number has left).
  const refresh = useCallback(async (quiet) => {
    setRefreshing(true);
    try {
      const o = await get('/groups/options', { refresh: true });
      const added = takeOptions(o, true);          // says "N new groups found" itself
      if (!quiet && !added) {
        if (o.groups_problem && !o.groups.length) toast.error(o.groups_problem);
        else toast.success('Groups are up to date');
      }
    } catch (e) { if (!quiet) toast.error(errText(e)); }
    finally { setRefreshing(false); }
  }, [takeOptions]);

  useEffect(() => {
    let on = true;
    load(false).then((d) => { if (on && d?.can_manage) refresh(true); });   // one quiet check with WhatsApp when the tab opens
    return () => { on = false; };
  }, [load, refresh]);

  const can = !!data?.can_manage;
  // Opening the link box asks WhatsApp for the number's current groups, so a group made today is there without waiting for a message.
  useEffect(() => {
    if (!dlg.open || !can) return undefined;
    let on = true;
    setFetching(true);
    get('/groups/options?refresh=true').then((o) => { if (on) setOptions(o); }).catch(() => {}).finally(() => { if (on) setFetching(false); });
    return () => { on = false; };
  }, [dlg.open, can]);

  // Live: the same stream the Hub uses tells this page when a group appears, is renamed or gets a message.
  // If the stream is not available (or drops), the list checks again every 30 seconds while this tab is open.
  useEffect(() => {
    if (!can) return undefined;
    let es = null; let stopped = false; let retry = null; let poll = null; let soon = null; let wait = 8000;
    const mine = () => new Set((optionsRef.current?.groups || []).map((g) => g.session_id).filter(Boolean));
    const later = (ms) => { clearTimeout(soon); soon = setTimeout(() => { if (!document.hidden) load(true); else lastRef.current = 0; }, ms); };
    const stopPoll = () => { clearInterval(poll); poll = null; };
    const startPoll = () => { setLive(false); if (!poll) poll = setInterval(() => { if (!document.hidden) load(true); }, 30000); };
    const connect = async () => {
      try {
        const t = await api.post('/whatsapp/hub/events-token', null, { _silent: true, _skipReadyGate: true });
        const token = t?.data?.stream_token;
        if (!token) throw new Error('no stream credential');
        if (stopped) return;
        es = new EventSource(`${BASE_URL}/whatsapp/hub/events?token=${encodeURIComponent(token)}`, { withCredentials: true });
        es.addEventListener('connected', () => { wait = 8000; stopPoll(); setLive(true); });
        const changed = (e) => {                      // a group list or a sync from one of THIS firm's numbers
          let sid = '';
          try { sid = JSON.parse(e.data || '{}').session_id || ''; } catch (_) { /* ignore */ }
          const own = mine();
          if (!own.size || !sid || own.has(sid)) later(e.type === 'sync' ? 5000 : 1500);
        };
        es.addEventListener('groups', changed);
        es.addEventListener('sync', changed);
        es.addEventListener('message', (e) => {
          let m = {};
          try { m = JSON.parse(e.data || '{}'); } catch (_) { return; }
          if (!String(m.jid || '').endsWith('@g.us')) return;
          const own = mine();
          if (!own.has(m.session_id)) return;       // another firm's number, or nothing to compare with yet
          if (optionsRef.current?.groups?.some((g) => g.jid === m.jid)) {
            setOptions((o) => (o ? { ...o, groups: o.groups.map((g) => (g.jid === m.jid ? { ...g, last_message_at: m.timestamp || new Date().toISOString() } : g)) } : o));
          } else later(3000);                       // a group this page has not seen: fetch it
        });
        es.onerror = () => {
          try { es.close(); } catch (_) { /* ignore */ }
          es = null; startPoll();
          if (!stopped) { retry = setTimeout(connect, wait); wait = Math.min(wait * 2, 120000); }
        };
      } catch (_) {
        startPoll();
        if (!stopped) { retry = setTimeout(connect, wait); wait = Math.min(wait * 2, 120000); }
      }
    };
    startPoll();                                    // until the live stream says it is open, the list is checked every 30 seconds
    connect();
    const onShow = () => { if (!document.hidden && Date.now() - lastRef.current > 20000) load(true); };
    document.addEventListener('visibilitychange', onShow);
    window.addEventListener('focus', onShow);
    return () => {
      stopped = true; clearTimeout(retry); clearTimeout(soon); stopPoll();
      try { es?.close(); } catch (_) { /* ignore */ }
      document.removeEventListener('visibilitychange', onShow);
      window.removeEventListener('focus', onShow);
    };
  }, [can, load]);

  const watch = async (g, v) => {
    try { await send('patch', `/groups/${g.id}/watching`, { watching: v }); setData((d) => ({ ...d, items: d.items.map((x) => (x.id === g.id ? { ...x, watching: v } : x)) })); }
    catch (e) { toast.error(errText(e)); }
  };
  const hide = async (jid, hidden) => {
    try {
      await send('put', '/hidden-groups', { jid, hidden });
      setOptions((o) => (o ? { ...o, groups: o.groups.map((g) => (g.jid === jid ? { ...g, hidden } : g)) } : o));
      toast.success(hidden ? 'Hidden. You can bring it back under Hidden.' : 'Shown again.');
    } catch (e) { toast.error(errText(e)); }
  };

  // Every row of the list, with the words people search on.
  const rows = useMemo(() => {
    const byJid = new Map((options?.groups || []).map((g) => [g.jid, g]));
    const linked = (data?.items || []).map((g) => {
      const i = byJid.get(g.group_jid);
      return { kind: 'linked', key: g.id, g, name: g.group_name || g.group_jid, members: i?.members, last: i?.last_message_at, words: [g.group_name, g.client_name, g.drive_folder_name] };
    });
    const unlinked = (options?.groups || []).filter((g) => !g.linked).map((u) => {
      const c = guessClient(u.name, options.clients);
      return { kind: 'unlinked', key: u.jid, u, c, name: u.name, members: u.members, last: u.last_message_at, hidden: !!u.hidden, words: [u.name, c?.name] };
    });
    return { linked, unlinked };
  }, [options, data]);
  const counts = { linked: rows.linked.length, unlinked: rows.unlinked.filter((r) => !r.hidden).length, hidden: rows.unlinked.filter((r) => r.hidden).length };
  counts.all = counts.linked + counts.unlinked;

  const needle = q.trim().toLowerCase();
  const matches = (r) => !needle || r.words.some((w) => String(w || '').toLowerCase().includes(needle));
  const order = (a, b) => {
    if (sort === 'name') return a.name.localeCompare(b.name);
    if (sort === 'members') return (b.members || 0) - (a.members || 0) || a.name.localeCompare(b.name);
    const x = a.last ? new Date(a.last).getTime() : 0; const y = b.last ? new Date(b.last).getTime() : 0;
    return y - x || a.name.localeCompare(b.name);
  };
  const shownRows = useMemo(() => {
    const linkedRows = filter === 'unlinked' || filter === 'hidden' ? [] : [...rows.linked].filter(matches).sort(order);
    const pool = filter === 'linked' ? [] : rows.unlinked.filter((r) => (filter === 'hidden' ? r.hidden : !r.hidden));
    return [...linkedRows, ...pool.filter(matches).sort(order)];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, filter, needle, sort]);
  useEffect(() => { setLimit(PAGE_STEP); }, [filter, needle, sort]);
  const visible = shownRows.slice(0, limit);
  const left = shownRows.length - visible.length;

  const cols = 'grid-cols-1 lg:grid-cols-[2.2fr_1.9fr_1fr_1.3fr_1.6fr_150px]';
  const sub = (r) => [r.members > 0 ? `${r.members} ${r.members === 1 ? 'member' : 'members'}` : '', r.last ? `last message ${ago(r.last)}` : ''].filter(Boolean).join(' · ');
  const nothing = !data ? null
    : needle ? `No group matches “${q.trim()}”. Try fewer letters${can ? ', or press Refresh if the group is new' : ''}.`
      : filter === 'hidden' ? 'No hidden groups.'
        : filter === 'linked' ? 'No group is linked yet.'
          : filter === 'unlinked' ? (counts.all ? 'Every group is linked.' : (options?.groups_problem || 'No groups yet. Your connected WhatsApp number is not in any group.'))
            : can ? (options?.groups_problem || 'No groups yet. Your connected WhatsApp number is not in any group.') : 'No groups are linked yet. An Admin or Manager can link them.';

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-[360px]">
          <Search aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="text" inputMode="search" aria-label="Search groups" data-testid="groups-search"
            className={cx(inputCls, 'pr-8')} style={{ paddingLeft: 30 }}
            placeholder={can ? 'Search groups, clients or Drive folders…' : 'Search linked groups…'}
            value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') setQ(''); }}
          />
          {q && <button type="button" data-no-save="1" aria-label="Clear search" onClick={() => setQ('')} className="absolute right-1.5 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center text-slate-500 hover:text-slate-900"><X className="h-3.5 w-3.5" /></button>}
        </div>
        {can && (
          <Seg label="Show" value={filter} onChange={setFilter} options={[
            { value: 'all', label: 'All', count: counts.all },
            { value: 'linked', label: 'Linked', count: counts.linked },
            { value: 'unlinked', label: 'Not linked', count: counts.unlinked },
            { value: 'hidden', label: 'Hidden', count: counts.hidden },
          ]} />
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {can && <Btn icon={RefreshCcw} busy={refreshing} onClick={() => refresh(false)}>Refresh</Btn>}
          {can && <Btn kind="navy" icon={Plus} onClick={() => setDlg({ open: true, editing: null, preset: null })}>Link a group</Btn>}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
        <span>
          {needle ? `${shownRows.length} of ${filter === 'all' ? counts.all : filter === 'linked' ? counts.linked : filter === 'unlinked' ? counts.unlinked : counts.hidden} groups match “${q.trim()}”`
            : filter === 'hidden' ? 'Hidden groups are not watched and are left out of the other lists.'
              : 'Only linked groups are watched. Every other group is left alone.'}
        </span>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {can && updatedAt && (
          <span className="flex items-center gap-1.5 whitespace-nowrap text-slate-600 dark:text-slate-300" data-testid="groups-live">
            <span aria-hidden="true" className={cx('inline-block h-2 w-2', live ? 'bg-green-600' : 'bg-amber-500')} />
            {live ? 'Live' : 'Checks every 30 seconds'} · updated {clock(updatedAt)}
          </span>
        )}
        <label className="flex items-center gap-2">
          <span>Sort</span>
          <select aria-label="Sort groups" value={sort} onChange={(e) => setSort(e.target.value)} className="h-7 border border-slate-300 bg-white px-2 text-xs text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
            {SORTS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        </div>
      </div>
      {err && <Note tone="red">{err}</Note>}
      {data && (
        <Card padded={false}>
          <div className={cx('hidden items-center gap-3 border-b border-slate-200 bg-slate-50 px-4 py-2 text-[10.5px] font-bold uppercase tracking-wider text-slate-500 dark:border-slate-700 dark:bg-slate-900 lg:grid', cols)}>
            <div>WhatsApp group</div><div>Client</div><div>Who can ask</div><div>Watching</div><div>Files from</div><div className="w-[150px]" />
          </div>
          {visible.map((r, i) => {
            const line = cx('grid items-center gap-3 px-4 py-3 text-[13px]', cols, i > 0 && 'border-t border-slate-100 dark:border-slate-700');
            const name = (
              <div className="min-w-0">
                <div className="break-words font-bold text-slate-900 dark:text-slate-100"><Hi text={r.name} q={q} /></div>
                {sub(r) && <div className="mt-0.5 text-[11.5px] font-normal text-slate-500 dark:text-slate-400">{sub(r)}</div>}
              </div>
            );
            if (r.kind === 'linked') {
              const g = r.g; const f = folders[g.id];
              const n = g.anyone ? 'Anyone' : `${g.requesters.length} ${g.requesters.length === 1 ? 'person' : 'people'}`;
              return (
                <div key={r.key} className={line}>
                  {name}
                  <div className="min-w-0 break-words text-slate-800 dark:text-slate-200"><Hi text={g.client_name} q={q} /></div>
                  <div className="text-slate-600 dark:text-slate-300">{n}</div>
                  <div><SquareSwitch on={g.watching} disabled={!can} onChange={(v) => watch(g, v)} label={g.watching ? 'Watching' : 'Not watching'} /></div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {g.source === 'local' && <Chip tone="grey" title={g.local_folder || ''}><HardDrive className="h-3 w-3" /> Office computer</Chip>}
                    {!f ? <span className="text-xs text-slate-400">Checking…</span>
                      : f.status === 'found' ? <Chip tone="green"><Check className="h-3 w-3" /> Found · {f.files}{f.capped ? '+' : ''} files</Chip>
                        : f.status === 'error' ? <Chip tone="amber">Could not read Drive</Chip>
                          : <Chip tone="amber">Folder not set</Chip>}
                    {g.source === 'local' && f?.computer_online === false && <Chip tone="amber">Computer off</Chip>}
                    {can && <button type="button" data-no-save="1" className="text-xs font-semibold text-[#1F6FB2] underline-offset-2 hover:underline" onClick={() => setSourceFor(g)}>Change</button>}
                  </div>
                  <div className="flex justify-start lg:w-[150px] lg:justify-end">
                    {can && (f?.status === 'missing'
                      ? <Btn small kind="navy" onClick={() => (g.source === 'local' ? setSourceFor(g) : setFolderFor(g))}>Set folder</Btn>
                      : <Btn small onClick={() => setDlg({ open: true, editing: g, preset: null })}>Edit</Btn>)}
                  </div>
                </div>
              );
            }
            return (
              <div key={r.key} className={line}>
                {name}
                <div className="flex flex-wrap items-center gap-2 text-slate-500 lg:col-span-3">
                  {r.hidden ? <span className="text-xs">Hidden. Requests here are ignored.</span> : (
                    <>
                      {r.c && <Chip tone="blue">Looks like <Hi text={r.c.name} q={q} /></Chip>}
                      <span className="text-xs">Not linked yet, so requests here are ignored.</span>
                    </>
                  )}
                </div>
                <div />
                <div className="flex flex-wrap justify-start gap-1.5 lg:w-[150px] lg:justify-end">
                  {r.hidden
                    ? <Btn small icon={RotateCcw} onClick={() => hide(r.u.jid, false)}>Show again</Btn>
                    : (
                      <>
                        <Btn small kind="green" icon={Check} onClick={() => setDlg({ open: true, editing: null, preset: { jid: r.u.jid, clientId: r.c?.id || '' } })}>Link</Btn>
                        <Btn small icon={EyeOff} aria-label={`Hide ${r.name}`} title="Hide this group" onClick={() => hide(r.u.jid, true)}>Hide</Btn>
                      </>
                    )}
                </div>
              </div>
            );
          })}
          {left > 0 && (
            <div className="border-t border-slate-200 px-4 py-3 text-center dark:border-slate-700">
              <Btn onClick={() => setLimit((n) => n + PAGE_STEP)}>Show {Math.min(PAGE_STEP, left)} more <span className="font-medium text-slate-400">({left} left)</span></Btn>
            </div>
          )}
          {shownRows.length === 0 && <p className="px-4 py-6 text-sm text-slate-600 dark:text-slate-300">{nothing}</p>}
        </Card>
      )}
      <LinkDialog open={dlg.open} onClose={() => setDlg((d) => ({ ...d, open: false }))} options={options} fetching={fetching} editing={dlg.editing} preset={dlg.preset} onSaved={() => load(false)} canUnlink={can} />
      <FolderDialog target={folderFor} onClose={() => setFolderFor(null)} onSaved={() => load(false)} />
      <SourceDialog target={sourceFor} onClose={() => setSourceFor(null)} onSaved={() => load(false)} onDrive={(g) => { setSourceFor(null); if (!g.drive_folder_id) setFolderFor(g); }} />
    </div>
  );
}

/** Where a linked group's files come from: the client's Google Drive folder, or a folder on the office computer. */
function SourceDialog({ target, onClose, onSaved, onDrive }) {
  const [source, setSource] = useState('drive');
  const [folder, setFolder] = useState('');
  const [q, setQ] = useState('');
  const [list, setList] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!target) return;
    setSource(target.source || 'drive'); setFolder(target.local_folder || ''); setQ(''); setList(null);
  }, [target]);
  useEffect(() => {
    if (!target || source !== 'local') return undefined;
    let live = true;
    const t = setTimeout(() => {
      get('/local/folders', { q }).then((d) => { if (live) setList(d); }).catch((e) => { if (live) setList({ items: [], error: errText(e) }); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [target, source, q]);
  const save = async () => {
    setBusy(true);
    try {
      await send('put', `/groups/${target.id}/source`, source === 'local' ? { source, local_folder: folder } : { source });
      toast.success(source === 'local' ? 'This group now gets files from the office computer.' : 'This group now gets files from Google Drive.');
      await onSaved();
      if (source === 'drive') onDrive(target); else onClose();
    } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  const note = list?.note === 'no_local_source' ? 'No office computer is chosen yet. Choose it in the Office computer tab.'
    : list?.note === 'local_not_admin' ? 'The office computer is no longer connected to an Admin, so it cannot share files.'
    : list?.note === 'local_not_shared' ? 'The office computer is not sharing a folder right now.' : list?.error || '';
  return (
    <Modal open={!!target} onClose={onClose} title="Where files come from" subtitle={target ? `For ${target.client_name}.` : ''}
      footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="green" icon={Check} busy={busy} disabled={source === 'local' && !folder} onClick={save}>Save</Btn></>}>
      <div className="space-y-3">
        <Seg label="Files from" value={source} onChange={setSource} options={[{ value: 'drive', label: 'Google Drive' }, { value: 'local', label: 'Office computer' }]} />
        {source === 'drive' ? (
          <p className="text-[13px] text-slate-600 dark:text-slate-300">Files come from this client's Google Drive folder{target?.drive_folder_name ? ` (${target.drive_folder_name})` : ''}. This works even when office computers are off.</p>
        ) : (
          <>
            <p className="text-[13px] text-slate-600 dark:text-slate-300">Files come straight from the office computer's shared folder. Nothing can be sent while that computer, the agent or the drive is off; requests wait and go when it is back.</p>
            {note && <Note tone="amber">{note}</Note>}
            {list?.computer && <p className="text-xs text-slate-500">{list.computer.machine_name} · {list.computer.folder_label} · {list.computer.online ? 'on now' : `off, last seen ${when(list.computer.last_seen)}`}</p>}
            <input aria-label="Search folders" className={inputCls} placeholder="Search the client's folder name" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="max-h-[18rem] space-y-1 overflow-y-auto">
              {(list?.items || []).map((it) => (
                <label key={it.folder} className={cx('flex cursor-pointer items-center gap-2 border px-3 py-2 text-[13px]', folder === it.folder ? 'border-[#1F6FB2] bg-blue-50/50 dark:bg-sky-950/30' : 'border-slate-200 dark:border-slate-700')}>
                  <input type="radio" name="local-folder" checked={folder === it.folder} onChange={() => setFolder(it.folder)} />
                  <FolderOpen className="h-4 w-4 text-slate-500" />
                  <span className="min-w-0 flex-1 break-words font-semibold text-slate-800 dark:text-slate-100">{it.folder.split('/').join(' › ')}</span>
                  <span className="text-xs text-slate-500">{it.files} files</span>
                </label>
              ))}
              {list && !note && (list.items || []).length === 0 && <p className="text-sm text-slate-500">No folder matches.</p>}
              {list && list.total > (list.items || []).length && <p className="px-1 pt-1 text-xs text-slate-500">Showing {(list.items || []).length} of {list.total} folders. Type the client's name to find the rest.</p>}
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

/* ───────────────────────────── Office computer ───────────────────────────── */

function OfficePage() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');
  const load = useCallback(async () => {
    try { setData(await get('/local')); setErr(''); } catch (e) { setErr(errText(e)); }
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 20000);
    return () => clearInterval(t);
  }, [load]);
  const choose = async (agentId) => {
    setBusy(agentId || 'none');
    try { await send('put', '/local', { agent_id: agentId }); toast.success(agentId ? 'Office computer chosen.' : 'Office computer removed.'); await load(); }
    catch (e) { toast.error(errText(e)); } finally { setBusy(''); }
  };
  const sharing = (data?.computers || []).filter((c) => c.sharing || c.selected);
  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-[15px] font-bold text-slate-900 dark:text-slate-100">Send files from a folder on an office computer</h2>
        <p className="mt-1 text-[13px] text-slate-600 dark:text-slate-300">Use this when client documents are kept on a computer's own drive (for example an SSD) instead of Google Drive.</p>
        <ol className="mt-3 list-decimal space-y-1 pl-5 text-[13px] text-slate-700 dark:text-slate-200">
          <li>On a computer connected to an <b>Admin or Super Admin</b>, right-click the Taskosphere Agent icon in the taskbar and choose <b>Documents Depot folder…</b> Staff computers do not have this option: their agent only tracks activity.</li>
          <li>Type the folder that holds the client folders (for example <code>D:\Clients</code>) and press <b>Share this folder</b>. Only that computer can choose or change the folder.</li>
          <li>Choose the computer below, then in <b>Linked groups</b> press <b>Change</b> next to a group and pick that client's folder.</li>
        </ol>
        <div className="mt-3"><Note tone="amber">Files are sent from this computer only while it, the agent and the drive are on. Requests made while it is off wait and go out when it is back (staff get them back after 3 days). To keep sending when it is off, keep the folder in Google Drive with Google Drive for desktop and leave the groups on Google Drive.</Note></div>
      </Card>
      {err && <Note tone="red">{err}</Note>}
      {!data && !err && <p className="px-1 text-sm text-slate-500">Loading…</p>}
      {data && (
        <Card padded={false}>
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-2 text-[10.5px] font-bold uppercase tracking-wider text-slate-500 dark:border-slate-700 dark:bg-slate-900">Computers sharing a folder</div>
          {sharing.length === 0 && <p className="px-4 py-5 text-sm text-slate-600 dark:text-slate-300">No computer is sharing a folder yet. Follow steps 1 and 2 on the office computer.</p>}
          {sharing.map((c, i) => (
            <div key={c.agent_id} className={cx('flex flex-wrap items-center gap-3 px-4 py-3 text-[13px]', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>
              <HardDrive className="h-5 w-5 text-slate-500" />
              <div className="min-w-0 flex-1">
                <div className="font-bold text-slate-900 dark:text-slate-100">{c.machine_name || 'Office computer'} {c.user_name && <span className="font-normal text-slate-500">· {c.user_name}</span>}</div>
                <div className="break-words text-xs text-slate-500">{c.sharing ? `${c.folder_label} · ${c.file_count}${c.capped ? '+' : ''} files · list updated ${when(c.last_index_at)}` : 'Not sharing a folder now'}</div>
              </div>
              <Chip tone={c.online ? 'green' : 'amber'}>{c.online ? 'On now' : `Off · last seen ${when(c.last_seen) || 'never'}`}</Chip>
              {c.selected ? <Chip tone="blue"><Check className="h-3 w-3" /> Chosen</Chip> : null}
              {data.can_edit && (c.selected
                ? <Btn small busy={busy === 'none'} onClick={() => choose(null)}>Stop using</Btn>
                : <Btn small kind="navy" busy={busy === c.agent_id} disabled={!c.sharing} onClick={() => choose(c.agent_id)}>Use this computer</Btn>)}
            </div>
          ))}
          {data.waiting > 0 && <div className="border-t border-slate-200 px-4 py-2.5 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-300">{data.waiting} {data.waiting === 1 ? 'file is' : 'files are'} waiting for the office computer.</div>}
        </Card>
      )}
    </div>
  );
}


/* ───────────────────────────── Document rules ───────────────────────────── */

const TOPC = { green: 'border-t-green-600', amber: 'border-t-amber-500', red: 'border-t-red-600' };
const LISTS = [
  { key: 'auto', tone: 'green', title: 'Send automatically', desc: 'Goes to the group straight away, nobody approves.' },
  { key: 'approve', tone: 'amber', title: 'Staff approves first', desc: 'Your team taps ✓ Send before it goes.' },
  { key: 'admin', tone: 'red', title: 'Admin only', desc: 'Only an Admin or Super Admin can send. Staff cannot, even by picking the file.' },
];

function RuleList({ def, items, canEdit, onMove, onAdd }) {
  return (
    <section className={cx('flex min-w-0 flex-col border border-t-[3px] border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800', TOPC[def.tone])}>
      <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-700">
        <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">{def.title}</h2>
        <p className="mt-0.5 text-xs text-slate-500">{def.desc}</p>
      </div>
      <div className="flex-1">
        {items.map((it, i) => (
          <div key={it.id} className={cx('flex items-center justify-between gap-3 px-4 py-2.5 text-[13px]', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>
            <span style={{ wordBreak: 'normal', overflowWrap: 'normal' }} className="min-w-0 flex-1 font-semibold text-slate-800 dark:text-slate-100">{it.label}</span>
            {canEdit && (
              <select aria-label={`Move ${it.label}`} value="" onChange={(e) => e.target.value && onMove(it, def.key, e.target.value)}
                className="h-7 w-[128px] shrink-0 border border-slate-300 bg-white px-1.5 text-xs text-slate-600 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
                <option value="">Move to…</option>
                {LISTS.filter((l) => l.key !== def.key).map((l) => <option key={l.key} value={l.key}>{l.title}</option>)}
                <option value="remove">Remove from lists</option>
              </select>
            )}
          </div>
        ))}
        {items.length === 0 && <p className="px-4 py-3 text-xs text-slate-500">Nothing here.</p>}
      </div>
      {canEdit && <div className="border-t border-slate-200 px-4 py-2.5 dark:border-slate-700"><Btn small icon={Plus} onClick={() => onAdd(def.key)}>Add document type</Btn></div>}
    </section>
  );
}

function AddTypeDialog({ list, onClose, onAdd }) {
  const [label, setLabel] = useState('');
  const [words, setWords] = useState('');
  useEffect(() => { if (list) { setLabel(''); setWords(''); } }, [list]);
  const title = LISTS.find((l) => l.key === list)?.title || '';
  return (
    <Modal open={!!list} onClose={onClose} title="Add a document type" subtitle={`It goes on the “${title}” list.`}
      footer={<><Btn onClick={onClose}>Cancel</Btn><Btn kind="green" icon={Check} disabled={!label.trim()} onClick={() => { onAdd(list, label.trim(), words); onClose(); }}>Add</Btn></>}>
      <div className="space-y-4">
        <Field label="Name"><input autoFocus className={inputCls} placeholder="For example: Lease agreement" value={label} onChange={(e) => setLabel(e.target.value)} /></Field>
        <Field label="Other words that mean the same (optional)">
          <input className={inputCls} placeholder="Separate with commas" value={words} onChange={(e) => setWords(e.target.value)} />
          <span className="mt-1 block text-xs text-slate-500">Used to recognise the document in a client's message and in file names.</span>
        </Field>
      </div>
    </Modal>
  );
}

function RulesPage() {
  const [rules, setRules] = useState(null);
  const [orig, setOrig] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(null);
  const load = useCallback(async () => {
    try { const d = await get('/rules'); setRules(d); setOrig(JSON.stringify({ l: d.lists, s: d.safety })); setErr(''); } catch (e) { setErr(errText(e)); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const dirty = rules && JSON.stringify({ l: rules.lists, s: rules.safety }) !== orig;
  const can = !!rules?.can_edit;
  const move = (it, from, to) => setRules((r) => {
    const lists = { ...r.lists, [from]: r.lists[from].filter((x) => x.id !== it.id) };
    if (to !== 'remove') lists[to] = [...r.lists[to], it];
    return { ...r, lists };
  });
  const add = (list, label, words) => setRules((r) => ({ ...r, lists: { ...r.lists, [list]: [...r.lists[list], { id: `n${Date.now().toString(36)}`, label, keywords: String(words || '').split(',').map((w) => w.trim()).filter(Boolean) }] } }));
  const safe = (patch) => setRules((r) => ({ ...r, safety: { ...r.safety, ...patch } }));
  const save = async () => {
    setBusy(true);
    try { const d = await send('put', '/rules', { lists: rules.lists, safety: rules.safety }); setRules((r) => ({ ...r, ...d })); setOrig(JSON.stringify({ l: d.lists, s: d.safety })); toast.success('Document rules saved.'); }
    catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  if (err) return <Note tone="red">{err}</Note>;
  if (!rules) return <p className="px-1 text-sm text-slate-500">Loading…</p>;
  const s = rules.safety;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs text-slate-500">{can ? 'Only Admin and Super Admin can change these lists.' : 'You can see these lists. Only an Admin or Super Admin can change them.'}</span>
        {can && <Btn kind="green" icon={Check} busy={busy} disabled={!dirty} onClick={save}>Save rules</Btn>}
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        {LISTS.map((l) => <RuleList key={l.key} def={l} items={rules.lists[l.key]} canEdit={can} onMove={move} onAdd={setAdding} />)}
      </div>
      <Card title="Safety settings">
        <div className="space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3 text-[13px]">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">A document that is not on any list</div><div className="text-xs text-slate-500">Never sent on its own.</div></div>
            <Seg label="Unlisted" value={s.unlisted} onChange={(v) => can && safe({ unlisted: v })} options={[{ value: 'approve', label: 'Staff approves first' }, { value: 'admin', label: 'Admin only' }]} />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">Files inside a Drive folder named “Restricted”</div><div className="text-xs text-slate-500">Always Admin only, whatever the file is called.</div></div>
            <SquareSwitch on={!!s.restricted_folder} disabled={!can} onChange={(v) => safe({ restricted_folder: v })} label="Restricted folder" />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">Files you hide from the client in the Client Portal</div><div className="text-xs text-slate-500">Also never sent on WhatsApp, unless an Admin sends them.</div></div>
            <SquareSwitch on={!!s.hidden_in_portal} disabled={!can} onChange={(v) => safe({ hidden_in_portal: v })} label="Hidden in portal" />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">Understand requests with AI</div><div className="text-xs text-slate-500">Any wording, Hindi or Gujarati too. Only the message text goes to the AI service, never a file.</div></div>
            <SquareSwitch on={s.ai_understand !== false} disabled={!can} onChange={(v) => safe({ ai_understand: v })} label="AI understanding" />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">Read inside files when the name is unclear</div><div className="text-xs text-slate-500">Text PDFs in Google Drive, read on the OneNexa server without AI. A file found this way always waits for staff.</div></div>
            <SquareSwitch on={s.read_contents !== false} disabled={!can} onChange={(v) => safe({ read_contents: v })} label="Read inside files" />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">When a client asks for an Admin-only document</div><div className="text-xs text-slate-500">The client is not left waiting: a link to their Client Portal goes to the group instead of the file.</div></div>
            <Seg label="Admin only reply" value={s.admin_reply} onChange={(v) => can && safe({ admin_reply: v })} options={[{ value: 'portal_link', label: 'Send portal link' }, { value: 'silent', label: 'Say nothing' }]} />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 text-[13px] dark:border-slate-700">
            <div><div className="font-bold text-slate-900 dark:text-slate-100">If a file fits two lists</div><div className="text-xs text-slate-500">The stricter list wins. An automatic file also waits for approval when more than one file could match.</div></div>
            <Chip tone="grey">Fixed</Chip>
          </div>
        </div>
      </Card>
      <AddTypeDialog list={adding} onClose={() => setAdding(null)} onAdd={add} />
    </div>
  );
}

/* ───────────────────────────── Group message ───────────────────────────── */

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const HOLDERS = [['{client}', 'Client name'], ['{office_hours}', 'Office hours'], ['{firm}', 'Firm name'], ['{examples}', 'Examples']];

function clock12(hhmm) {
  const [h, m] = String(hhmm || '0:0').split(':').map(Number);
  const s = h < 12 ? 'AM' : 'PM';
  const h12 = h % 12 || 12;
  return m ? `${h12}:${String(m).padStart(2, '0')} ${s}` : `${h12} ${s}`;
}

function hoursText(g) {
  const d = [...(g.days || [])].sort((a, b) => a - b);
  let span = '';
  if (d.length === 7) span = 'All days';
  else if (d.length > 2 && d.every((x, i) => i === 0 || x === d[i - 1] + 1)) span = `${DAYS[d[0]]} to ${DAYS[d[d.length - 1]]}`;
  else span = d.map((x) => DAYS[x]).join(', ');
  return `${span}, ${clock12(g.start)} to ${clock12(g.end)}`;
}

function renderGuide(g, client) {
  const ex = (g.examples || []).map((e) => `- ${e}`).join('\n');
  return String(g.text || '')
    .split('{client}').join(client || 'your')
    .split('{office_hours}').join(hoursText(g))
    .split('{firm}').join(g.firm || '')
    .split('{examples}').join(ex)
    .replace(/\n-\s*$/, '')
    .trim();
}

// WhatsApp formatting in the preview: *bold* and _italic_
function WaText({ text }) {
  const parts = String(text).split(/(\*[^*\n]+\*|_[^_\n]+_)/g);
  return (
    <div className="whitespace-pre-wrap break-words text-[13px] leading-relaxed text-slate-800 dark:text-slate-100">
      {parts.map((p, i) => (/^\*[^*]+\*$/.test(p) ? <b key={i}>{p.slice(1, -1)}</b> : /^_[^_]+_$/.test(p) ? <i key={i}>{p.slice(1, -1)}</i> : <React.Fragment key={i}>{p}</React.Fragment>))}
    </div>
  );
}

function GuidePage() {
  const [g, setG] = useState(null);
  const [orig, setOrig] = useState('');
  const [groups, setGroups] = useState([]);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [posting, setPosting] = useState(false);
  const [target, setTarget] = useState('all');
  const [chosen, setChosen] = useState({});
  const [previewId, setPreviewId] = useState('');
  const [newEx, setNewEx] = useState('');
  const box = useRef(null);
  const pick = (d) => ({ text: d.text, examples: d.examples, firm: d.firm, days: d.days, start: d.start, end: d.end, after_hours: d.after_hours, after_hours_text: d.after_hours_text, auto_post_new: d.auto_post_new });
  const load = useCallback(async () => {
    try {
      const [d, gr] = await Promise.all([get('/guide'), get('/groups').catch(() => ({ items: [] }))]);
      setG(d); setOrig(JSON.stringify(pick(d))); setGroups(gr.items || []); setErr('');
    } catch (e) { setErr(errText(e)); }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (err) return <Note tone="red">{err}</Note>;
  if (!g) return <p className="px-1 text-sm text-slate-500">Loading…</p>;
  const can = !!g.can_edit;
  const dirty = JSON.stringify(pick(g)) !== orig;
  const set = (patch) => setG((x) => ({ ...x, ...patch }));
  const insert = (tok) => {
    const el = box.current;
    if (!el) return set({ text: `${g.text}${tok}` });
    const a = el.selectionStart ?? g.text.length;
    const b = el.selectionEnd ?? a;
    set({ text: g.text.slice(0, a) + tok + g.text.slice(b) });
    requestAnimationFrame(() => { el.focus(); el.selectionStart = el.selectionEnd = a + tok.length; });
  };
  const save = async () => {
    setBusy(true);
    try { const d = await send('put', '/guide', pick(g)); setG((x) => ({ ...x, ...d })); setOrig(JSON.stringify(pick(d))); toast.success('Group message saved.'); }
    catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };
  const ids = Object.keys(chosen).filter((k) => chosen[k]);
  const post = async () => {
    if (dirty) { toast.error('Save the message first, then post it.'); return; }
    if (target === 'some' && !ids.length) { toast.error('Choose at least one group.'); return; }
    setPosting(true);
    try {
      const d = await send('post', '/guide/post', target === 'all' ? { all: true } : { group_ids: ids });
      toast.success(`Posting to ${d.queued} group${d.queued === 1 ? '' : 's'}. This takes about ${Math.max(1, Math.ceil(d.seconds / 60))} minute${d.seconds > 60 ? 's' : ''}.`);
      setTimeout(load, Math.min(60000, (d.seconds + 5) * 1000));
    } catch (e) { toast.error(errText(e)); } finally { setPosting(false); }
  };
  const previewGroup = groups.find((x) => x.id === previewId) || groups[0];
  const previewName = previewGroup?.client_name || 'ABC Private Limited';
  const posted = groups.filter((x) => x.guide_posted_at).length;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="flex items-center gap-2 text-xs text-slate-500">
          {can ? 'Only Admin and Super Admin can change or post this message.' : 'You can see this message. Only an Admin or Super Admin can change or post it.'}
          <Chip tone={g.open_now ? 'green' : 'grey'}>{g.open_now ? 'Office open now' : 'Office closed now'}</Chip>
        </span>
        {can && (
          <span className="flex gap-2">
            <Btn icon={RotateCcw} disabled={!can} onClick={() => set({ text: g.defaults.text, examples: g.defaults.examples, after_hours_text: g.defaults.after_hours_text })}>Reset to default</Btn>
            <Btn kind="green" icon={Check} busy={busy} disabled={!dirty} onClick={save}>Save message</Btn>
          </span>
        )}
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="Guide message">
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs text-slate-500">Insert:</span>
                {HOLDERS.map(([tok, lbl]) => <Btn key={tok} small icon={Plus} disabled={!can} onClick={() => insert(tok)}>{lbl}</Btn>)}
              </div>
              <textarea ref={box} value={g.text} disabled={!can} onChange={(e) => set({ text: e.target.value })} rows={14} aria-label="Guide message"
                className="w-full border border-slate-300 bg-white p-3 font-mono text-[12.5px] leading-relaxed text-slate-900 outline-none focus:border-[#1F6FB2] disabled:bg-slate-50 dark:border-slate-600 dark:bg-slate-950 dark:text-slate-100" />
              <p className="text-xs text-slate-500">Use *stars* for bold and _underscores_ for italics, as in WhatsApp. The words in curly brackets are filled in for each group.</p>
              <Field label="Firm name (signs the message)">
                <input className={inputCls} value={g.firm} disabled={!can} onChange={(e) => set({ firm: e.target.value })} />
              </Field>
              <div>
                <span className="mb-1 block text-[11px] font-bold uppercase tracking-wider text-slate-500">Examples shown in the message</span>
                <div className="flex flex-wrap gap-1.5">
                  {(g.examples || []).map((e, i) => (
                    <span key={`${e}-${i}`} className="inline-flex items-center gap-1 border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                      {e}
                      {can && <button type="button" data-no-save="1" aria-label={`Remove ${e}`} onClick={() => set({ examples: g.examples.filter((_, j) => j !== i) })}><X className="h-3 w-3" /></button>}
                    </span>
                  ))}
                </div>
                {can && (
                  <div className="mt-2 flex gap-2">
                    <input className={inputCls} placeholder="Add an example, e.g. MGT 7 2024-25" value={newEx} onChange={(e) => setNewEx(e.target.value)}
                      onKeyDown={(e) => { if (e.key === 'Enter' && newEx.trim()) { set({ examples: [...(g.examples || []), newEx.trim()] }); setNewEx(''); } }} />
                    <Btn icon={Plus} disabled={!newEx.trim()} onClick={() => { set({ examples: [...(g.examples || []), newEx.trim()] }); setNewEx(''); }}>Add</Btn>
                  </div>
                )}
              </div>
            </div>
          </Card>
          <Card title="Office hours">
            <div className="space-y-3.5 text-[13px]">
              <div className="flex flex-wrap gap-1.5">
                {DAYS.map((d, i) => {
                  const on = (g.days || []).includes(i);
                  return (
                    <button key={d} type="button" data-no-save="1" disabled={!can} aria-pressed={on}
                      onClick={() => set({ days: on ? g.days.filter((x) => x !== i) : [...g.days, i].sort((a, b) => a - b) })}
                      className={cx('h-8 w-12 border text-xs font-bold', on ? 'border-[#0D3B66] bg-[#0D3B66] text-white' : 'border-slate-300 bg-white text-slate-600 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300')}>{d}</button>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input type="time" className={cx(inputCls, 'w-32')} value={g.start} disabled={!can} onChange={(e) => set({ start: e.target.value })} aria-label="Opens at" />
                <span className="text-slate-500">to</span>
                <input type="time" className={cx(inputCls, 'w-32')} value={g.end} disabled={!can} onChange={(e) => set({ end: e.target.value })} aria-label="Closes at" />
                <span className="text-xs text-slate-500">India time · shown to clients as “{hoursText(g)}”</span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3.5 dark:border-slate-700">
                <div><div className="font-bold text-slate-900 dark:text-slate-100">Requests outside office hours</div><div className="text-xs text-slate-500">Held until the office opens. Documents on the automatic list are then sent on their own; the rest wait in Requests.</div></div>
                <SquareSwitch on={!!g.after_hours} disabled={!can} onChange={(v) => set({ after_hours: v })} label="Hold after hours" />
              </div>
              {g.after_hours && (
                <Field label="Reply sent to the group after hours (once every 3 hours at most)">
                  <textarea value={g.after_hours_text} disabled={!can} onChange={(e) => set({ after_hours_text: e.target.value })} rows={3}
                    className="w-full border border-slate-300 bg-white p-2 text-[13px] text-slate-900 outline-none focus:border-[#1F6FB2] disabled:bg-slate-50 dark:border-slate-600 dark:bg-slate-950 dark:text-slate-100" />
                </Field>
              )}
            </div>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Preview" right={groups.length > 0 && (
            <select className={cx(inputCls, 'h-8 w-56')} value={previewGroup?.id || ''} onChange={(e) => setPreviewId(e.target.value)} aria-label="Preview for group">
              {groups.map((x) => <option key={x.id} value={x.id}>{x.client_name || x.group_name}</option>)}
            </select>
          )}>
            <div className="bg-[#efeae2] p-3 dark:bg-slate-800">
              <div className="max-w-[95%] border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900">
                <WaText text={renderGuide(g, previewName)} />
              </div>
            </div>
          </Card>
          <Card title="Post to WhatsApp groups" right={<span>Posted to {posted} of {groups.length}</span>}>
            <div className="space-y-3 text-[13px]">
              <label className="flex items-center gap-2"><input type="radio" className="accent-[#0D3B66]" checked={target === 'all'} disabled={!can} onChange={() => setTarget('all')} /> All linked groups ({groups.length})</label>
              <label className="flex items-center gap-2"><input type="radio" className="accent-[#0D3B66]" checked={target === 'some'} disabled={!can} onChange={() => setTarget('some')} /> Choose groups</label>
              {target === 'some' && (
                <div className="max-h-64 space-y-1 overflow-y-auto border border-slate-200 p-2 dark:border-slate-700">
                  <div className="flex gap-3 pb-1 text-xs">
                    <button type="button" data-no-save="1" className="text-[#1F6FB2]" onClick={() => setChosen(Object.fromEntries(groups.map((x) => [x.id, true])))}>All</button>
                    <button type="button" data-no-save="1" className="text-[#1F6FB2]" onClick={() => setChosen(Object.fromEntries(groups.filter((x) => !x.guide_posted_at).map((x) => [x.id, true])))}>Not posted yet</button>
                    <button type="button" data-no-save="1" className="text-[#1F6FB2]" onClick={() => setChosen({})}>None</button>
                  </div>
                  {groups.map((x) => (
                    <label key={x.id} className="flex items-center gap-2 py-0.5">
                      <Tick checked={!!chosen[x.id]} onChange={(v) => setChosen((c) => ({ ...c, [x.id]: v }))} label={x.client_name} />
                      <span className="min-w-0 flex-1 truncate">{x.client_name || x.group_name}</span>
                      <span className="text-xs text-slate-400">{x.guide_posted_at ? `posted ${when(x.guide_posted_at)}` : 'not posted'}</span>
                    </label>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 dark:border-slate-700">
                <span className="flex items-center gap-2"><SquareSwitch on={!!g.auto_post_new} disabled={!can} onChange={(v) => set({ auto_post_new: v })} label="Post when a group is linked" /> Post automatically when a new group is linked</span>
                {can && <Btn kind="navy" busy={posting} onClick={post}>Post now</Btn>}
              </div>
              <p className="text-xs text-slate-500">Groups are sent one at a time, a couple of seconds apart, so WhatsApp does not treat it as bulk messaging.</p>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

/* ───────────────────────────── Page ───────────────────────────── */

export default function DocumentsDepot() {
  const [sp, setSp] = useSearchParams();
  const tab = ['requests', 'groups', 'rules', 'guide', 'office'].includes(sp.get('tab')) ? sp.get('tab') : 'requests';
  const { user } = useAuth() || {};
  const [counts, setCounts] = useState({ pending: undefined, groups: undefined });
  const setPending = useCallback((n) => setCounts((c) => (c.pending === n ? c : { ...c, pending: n })), []);
  const setGroups = useCallback((n) => setCounts((c) => (c.groups === n ? c : { ...c, groups: n })), []);
  useEffect(() => {
    let live = true;
    Promise.all([get('/requests', { status: 'pending', limit: 1 }).catch(() => null), get('/groups').catch(() => null)]).then(([r, g]) => {
      if (live) setCounts({ pending: r?.counts?.pending, groups: g?.items?.length });
    });
    return () => { live = false; };
  }, [tab]);
  const hint = ['admin', 'super_admin'].includes(String(user?.role || '').toLowerCase());
  return (
    <div className="w-full min-w-0 space-y-4" data-testid="documents-depot-page">
      <PageHeader
        icon={FileSearch}
        eyebrow="ClientSync › Documents Depot"
        title="Documents Depot"
        subtitle="Clients ask in their WhatsApp group. The file is found in their Drive folder (or on the office computer) and sent back."
      />
      <Tabs value={tab} onChange={(v) => setSp({ tab: v }, { replace: true })} pending={counts.pending} groups={counts.groups} />
      {tab === 'requests' && <RequestsPage isAdminHint={hint} onCount={setPending} />}
      {tab === 'groups' && <GroupsPage onCount={setGroups} />}
      {tab === 'rules' && <RulesPage />}
      {tab === 'guide' && <GuidePage />}
      {tab === 'office' && <OfficePage />}
    </div>
  );
}
