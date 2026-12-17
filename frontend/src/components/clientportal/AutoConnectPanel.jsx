// Client Portal > Smart Connect > "Auto-connect all clients".
// Reads the folder names inside the Drive folder that holds the client folders, matches each to the client with the same
// name, and connects only what is ticked. Nothing in Drive is moved, renamed or created.
import React, { useEffect, useMemo, useState } from 'react';
import { Check, FolderOpen, Link2, RefreshCcw } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { Btn, Chip, Note, Tick, cx, inputCls } from '@/components/databridge/ui';
import { errText } from '@/components/databridge/api';

const PAGE = 100;
const REASON_TONE = { 'Spelled differently': 'amber', 'Short name': 'amber', 'Two similar folders': 'amber', 'Several similar folders': 'amber' };

function Head({ title, text }) {
  return (
    <div className="flex items-center gap-2.5 border-b border-slate-200 px-5 py-4 dark:border-slate-700">
      <div className="p-1.5" style={{ background: '#1F6FB212' }}><Link2 className="h-4 w-4" style={{ color: '#1F6FB2' }} /></div>
      <div className="min-w-0 flex-1">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400">{text}</p>
      </div>
    </div>
  );
}

function ResultTabs({ value, onChange, options }) {
  return (
    <div role="group" aria-label="Result" className="grid grid-cols-2 border border-slate-300 dark:border-slate-600 tablet-md:inline-flex">
      {options.map((o, i) => {
        const on = o.value === value;
        return (
          <button key={o.value} type="button" data-no-save="1" aria-pressed={on} onClick={() => onChange(o.value)}
            className={cx('h-8 whitespace-nowrap px-4 text-[13px] font-semibold transition-colors',
              i > 0 && 'border-l border-slate-200 dark:border-slate-700', i > 1 && 'border-t border-slate-200 dark:border-slate-700 tablet-md:border-t-0',
              on ? 'bg-[#0D3B66] text-white' : 'bg-white text-slate-700 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-200')}>
            {o.label}<span className={cx('ml-1.5', on ? 'text-white/70' : 'text-slate-400')}>{o.count}</span>
          </button>
        );
      })}
    </div>
  );
}

function More({ shown, total, onMore }) {
  if (shown >= total) return null;
  return (
    <div className="border-t border-slate-100 px-5 py-2.5 dark:border-slate-700">
      <button type="button" data-no-save="1" onClick={onMore} className="text-xs font-semibold text-[#1F6FB2] hover:underline dark:text-sky-300">
        Show {Math.min(PAGE, total - shown)} more ({total - shown} not shown)
      </button>
    </div>
  );
}

export default function AutoConnectPanel({ isAdmin = true }) {
  const [settingsRoot, setSettingsRoot] = useState(null);      // folder named in Client Portal Setting (for display before reading)
  const [custom, setCustom] = useState('');                    // a folder pasted here, used for this reading only
  const [editing, setEditing] = useState(false);
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('ready');
  const [off, setOff] = useState(() => new Set());            // ready rows the person unticked
  const [picks, setPicks] = useState({});                      // client_id -> folder_id chosen in "Check these"
  const [on, setOn] = useState(() => new Set());               // client_ids ticked in "Check these"
  const [limit, setLimit] = useState({ ready: PAGE, check: PAGE, none: PAGE, extra: PAGE });

  useEffect(() => {
    let live = true;
    api.get('/client-portal/settings').then((r) => { if (live) setSettingsRoot(r.data?.root_drive_folder_name || r.data?.root_drive_folder || ''); }).catch(() => { if (live) setSettingsRoot(''); });
    return () => { live = false; };
  }, []);

  const read = async () => {
    setBusy(true); setError('');
    try {
      const r = await api.get('/client-portal/auto-connect/scan', { params: custom.trim() ? { root_folder: custom.trim() } : {}, timeout: 120000 });
      setData(r.data); setOff(new Set()); setPicks({}); setOn(new Set());
      setLimit({ ready: PAGE, check: PAGE, none: PAGE, extra: PAGE });
      setTab((t) => (r.data.ready.length ? 'ready' : r.data.check.length ? 'check' : t));
    } catch (e) {
      setData(null);
      setError(errText(e, 'Could not read the Drive folder. Please try again.'));
    } finally { setBusy(false); }
  };

  const readyTicked = useMemo(() => (data ? data.ready.filter((r) => !off.has(r.client_id)) : []), [data, off]);
  const checkTicked = useMemo(() => (data ? data.check.filter((r) => on.has(r.client_id) && picks[r.client_id]) : []), [data, on, picks]);
  const dupFolder = useMemo(() => {
    const seen = new Set(); let dup = false;
    checkTicked.forEach((r) => { const f = picks[r.client_id]; if (seen.has(f)) dup = true; seen.add(f); });
    return dup;
  }, [checkTicked, picks]);

  const apply = async (rows, getFolder) => {
    if (!rows.length || applying) return;
    setApplying(true);
    try {
      const r = await api.post('/client-portal/auto-connect/apply', {
        root_folder: custom.trim() || null,
        items: rows.map((x) => ({ client_id: x.client_id, folder_id: getFolder(x) })),
      }, { timeout: 120000 });
      const { connected, skipped } = r.data;
      if (connected) toast.success(`Connected ${connected} client${connected === 1 ? '' : 's'} to their Drive folders.`);
      if (skipped) toast.message(`${skipped} left alone: already connected, or the folder was taken.`);
      if (!connected && !skipped) toast.message('Nothing to connect.');
      await read();
    } catch (e) {
      toast.error(errText(e, 'Could not connect. Nothing was changed.'));
    } finally { setApplying(false); }
  };

  const rootLabel = data?.root?.name || (custom.trim() ? custom.trim() : settingsRoot || '');
  const noFolderSet = !data && !custom.trim() && settingsRoot === '';
  const T = (k) => (k === 'ready' ? data.ready.length : k === 'check' ? data.check.length : k === 'none' ? data.no_folder.length : data.not_in_clients.length);

  return (
    <div className="space-y-5" data-testid="autoconnect-panel">
      <div className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
        <Head title="Auto-connect from Drive"
          text="Reads the folder names in Google Drive and connects each one to the client with the same name. Nothing in Drive is moved, renamed or created." />
        <div className="space-y-3 px-5 py-4">
          <span className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Drive folder that holds your client folders</span>
          <div className="flex flex-wrap items-center gap-3">
            {editing ? (
              <input aria-label="Drive folder link or ID" autoFocus value={custom} onChange={(e) => setCustom(e.target.value)}
                placeholder="Paste the folder link or ID" className={cx(inputCls, 'min-w-0 basis-full flex-1 tablet-md:basis-[280px]')} />
            ) : (
              <div className="flex h-9 min-w-0 basis-full flex-1 items-center gap-2 border border-slate-300 bg-slate-50 tablet-md:basis-[280px] px-2.5 text-sm text-slate-800 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100">
                <FolderOpen className="h-4 w-4 shrink-0 text-slate-500" />
                <span className="truncate" title={rootLabel}>{rootLabel || 'Not set yet'}</span>
                {rootLabel && <span className="ml-auto shrink-0"><Chip tone="green"><Check className="h-3 w-3" /> Drive folder set</Chip></span>}
              </div>
            )}
            <Btn onClick={() => { if (editing) { setEditing(false); } else { setEditing(true); } }}>{editing ? 'Done' : 'Change folder'}</Btn>
            {editing && custom && <Btn onClick={() => { setCustom(''); setEditing(false); }}>Use Client Portal Setting</Btn>}
            <Btn kind="navy" icon={data ? RefreshCcw : FolderOpen} busy={busy} disabled={!isAdmin || (noFolderSet && !editing)} onClick={read}>{data ? 'Read again' : 'Read folders'}</Btn>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {noFolderSet ? 'No folder is set in Client Portal Setting yet. Use Change folder to paste one.' : 'Taken from Client Portal Setting unless you change it here. Only the folders directly inside it are read.'}
          </p>
          {!isAdmin && <Note tone="amber">Only administrators and managers can connect folders.</Note>}
          {error && <Note tone="red">{error}</Note>}
          {data && (
            <p className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">
              Read {data.folder_count} folder{data.folder_count === 1 ? '' : 's'} in “{data.root.name}”. Your client list has {data.client_count} client{data.client_count === 1 ? '' : 's'}, {data.already_connected} of them already connected.
              {data.capped && ' Only the first 5,000 folders were read.'}
            </p>
          )}
        </div>
      </div>

      {data && (
        <div className="border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3 dark:border-slate-700">
            <ResultTabs value={tab} onChange={setTab} options={[
              { value: 'ready', label: 'Ready to connect', count: T('ready') },
              { value: 'check', label: 'Check these', count: T('check') },
              { value: 'none', label: 'No folder', count: T('none') },
              { value: 'extra', label: 'Not in client list', count: T('extra') },
            ]} />
            <span className="text-xs text-slate-500 dark:text-slate-400">
              {tab === 'ready' && 'Same name in Drive and in your client list.'}
              {tab === 'check' && 'Close, but not the same. Nothing is connected until you tick it.'}
              {tab === 'none' && 'No folder in Drive has a similar name. Create their folders in Folder Architect, or link one by hand.'}
              {tab === 'extra' && 'Folders in Drive that match no client. Nothing is done with these.'}
            </span>
          </div>

          {tab === 'ready' && (
            data.ready.length === 0 ? <p className="px-5 py-6 text-sm text-slate-500">No client has a folder with exactly the same name.</p> : (
              <div>
                <div className="grid grid-cols-[28px_1fr] items-center gap-3 border-b border-slate-100 bg-slate-50 px-5 py-2 text-[10.5px] font-bold uppercase tracking-wider text-slate-500 dark:border-slate-700 dark:bg-slate-900 tablet-md:grid-cols-[28px_1.2fr_1.2fr_110px]">
                  <Tick checked={off.size === 0} label="All" onChange={(v) => setOff(v ? new Set() : new Set(data.ready.map((r) => r.client_id)))} />
                  <div>Client</div><div className="hidden tablet-md:block">Drive folder</div><div className="hidden tablet-md:block">Match</div>
                </div>
                <div className="max-h-[30rem] overflow-y-auto">
                  {data.ready.slice(0, limit.ready).map((r, i) => (
                    <div key={r.client_id} className={cx('grid grid-cols-[28px_1fr] items-center gap-x-3 gap-y-1 px-5 py-2.5 text-[13px] tablet-md:grid-cols-[28px_1.2fr_1.2fr_110px]', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>
                      <Tick checked={!off.has(r.client_id)} label={r.client_name}
                        onChange={(v) => setOff((s) => { const n = new Set(s); if (v) n.delete(r.client_id); else n.add(r.client_id); return n; })} />
                      <div className="min-w-0 font-semibold text-slate-900 dark:text-slate-100" title={r.client_name}>{r.client_name}</div>
                      <div className="col-start-2 flex min-w-0 items-center gap-2 text-slate-700 dark:text-slate-300 tablet-md:col-start-auto" title={r.folder_name}>
                        <FolderOpen className="h-4 w-4 shrink-0 text-slate-400" /><span className="min-w-0">{r.folder_name}</span>
                      </div>
                      <div className="col-start-2 tablet-md:col-start-auto"><Chip tone="green">Same name</Chip></div>
                    </div>
                  ))}
                </div>
                <More shown={limit.ready} total={data.ready.length} onMore={() => setLimit((l) => ({ ...l, ready: l.ready + PAGE }))} />
              </div>
            )
          )}

          {tab === 'check' && (
            data.check.length === 0 ? <p className="px-5 py-6 text-sm text-slate-500">Nothing needs checking.</p> : (
              <div>
                <div className="grid grid-cols-[28px_1fr] items-center gap-3 border-b border-slate-100 bg-slate-50 px-5 py-2 text-[10.5px] font-bold uppercase tracking-wider text-slate-500 dark:border-slate-700 dark:bg-slate-900 tablet-md:grid-cols-[28px_1.1fr_1.4fr_170px]">
                  <div /><div>Client</div><div className="hidden tablet-md:block">Which folder?</div><div className="hidden tablet-md:block">Why it is here</div>
                </div>
                <div className="max-h-[30rem] overflow-y-auto">
                  {data.check.slice(0, limit.check).map((r, i) => (
                    <div key={r.client_id} className={cx('grid grid-cols-[28px_1fr] items-center gap-x-3 gap-y-2 px-5 py-3 text-[13px] tablet-md:grid-cols-[28px_1.1fr_1.4fr_170px]', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>
                      <Tick checked={on.has(r.client_id) && !!picks[r.client_id]} disabled={!picks[r.client_id]} label={`Connect ${r.client_name}`}
                        onChange={(v) => setOn((s) => { const n = new Set(s); if (v) n.add(r.client_id); else n.delete(r.client_id); return n; })} />
                      <div className="min-w-0 font-semibold text-slate-900 dark:text-slate-100" title={r.client_name}>{r.client_name}</div>
                      <select aria-label={`Folder for ${r.client_name}`} value={picks[r.client_id] || ''}
                        onChange={(e) => { const v = e.target.value; setPicks((p) => ({ ...p, [r.client_id]: v })); if (!v) setOn((s) => { const n = new Set(s); n.delete(r.client_id); return n; }); }}
                        className="col-start-2 h-9 min-w-0 border border-slate-300 bg-white px-2.5 text-sm text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 tablet-md:col-start-auto">
                        <option value="">Choose a folder…</option>
                        {r.options.map((o) => <option key={o.folder_id} value={o.folder_id}>{o.folder_name}{o.score < 1 ? `  ·  ${Math.round(o.score * 100)}%` : ''}</option>)}
                        <option value="">None of these</option>
                      </select>
                      <div className="col-start-2 tablet-md:col-start-auto"><Chip tone={REASON_TONE[r.reason] || 'amber'}>{r.reason}</Chip></div>
                    </div>
                  ))}
                </div>
                <More shown={limit.check} total={data.check.length} onMore={() => setLimit((l) => ({ ...l, check: l.check + PAGE }))} />
              </div>
            )
          )}

          {tab === 'none' && (
            data.no_folder.length === 0 ? <p className="px-5 py-6 text-sm text-slate-500">Every client without a folder has at least one possible match.</p> : (
              <div className="max-h-[30rem] overflow-y-auto">
                {data.no_folder.slice(0, limit.none).map((r, i) => (
                  <div key={r.client_id} className={cx('px-5 py-2.5 text-[13px] font-semibold text-slate-900 dark:text-slate-100', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>{r.client_name}</div>
                ))}
                <More shown={limit.none} total={data.no_folder.length} onMore={() => setLimit((l) => ({ ...l, none: l.none + PAGE }))} />
              </div>
            )
          )}

          {tab === 'extra' && (
            data.not_in_clients.length === 0 ? <p className="px-5 py-6 text-sm text-slate-500">Every folder belongs to a client.</p> : (
              <div className="max-h-[30rem] overflow-y-auto">
                {data.not_in_clients.slice(0, limit.extra).map((r, i) => (
                  <div key={r.folder_id} className={cx('flex items-center gap-2 px-5 py-2.5 text-[13px] text-slate-800 dark:text-slate-200', i > 0 && 'border-t border-slate-100 dark:border-slate-700')}>
                    <FolderOpen className="h-4 w-4 shrink-0 text-slate-400" /><span className="min-w-0">{r.folder_name}</span>
                  </div>
                ))}
                <More shown={limit.extra} total={data.not_in_clients.length} onMore={() => setLimit((l) => ({ ...l, extra: l.extra + PAGE }))} />
              </div>
            )
          )}

          {(tab === 'ready' || tab === 'check') && (
            <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 bg-slate-50 px-5 py-3 dark:border-slate-700 dark:bg-slate-900">
              {tab === 'ready' ? (
                <>
                  <Btn kind="green" icon={Check} busy={applying} disabled={!isAdmin || !readyTicked.length} onClick={() => apply(readyTicked, (x) => x.folder_id)}>
                    Connect {readyTicked.length} client{readyTicked.length === 1 ? '' : 's'}
                  </Btn>
                  <span className="text-xs text-slate-500 dark:text-slate-400">{readyTicked.length} ticked. Untick any you do not want. Clients that already have a folder are left alone.</span>
                </>
              ) : (
                <>
                  <Btn kind="green" icon={Check} busy={applying} disabled={!isAdmin || !checkTicked.length || dupFolder} onClick={() => apply(checkTicked, (x) => picks[x.client_id])}>
                    Connect {checkTicked.length ? `${checkTicked.length} ticked` : 'ticked'}
                  </Btn>
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    {dupFolder ? 'The same folder is picked for two clients. Change one of them.' : `${checkTicked.length} ticked. Pick the right folder for a client, then tick it.`}
                  </span>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
