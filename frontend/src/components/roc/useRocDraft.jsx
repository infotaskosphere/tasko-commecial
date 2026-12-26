// Keeps the details typed for one company and year on the server, so a reload loses nothing.
// Only what a person changed is saved; newer work saved by someone else is never overwritten.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import api from '@/lib/api';

const BASE = '/roc-sphere/drafts';
let queue = Promise.resolve();                 // saves go one at a time, and a load waits for them
const WAIT = 1000;

export default function useRocDraft({ entity, companyId, fy, form, edited, onRestore }) {
  const path = companyId ? `${BASE}/${companyId}/${entity}/${fy}` : '';
  const [status, setStatus] = useState(null);  // { kind: 'saved'|'restored'|'conflict'|'failed', by, at, note }
  const [version, setVersion] = useState(0);   // moves on every change a person makes
  const state = useRef({ path: '', base: '', dirty: false, timer: 0, send: null });
  const restore = useRef(onRestore);
  restore.current = onRestore;

  const flush = useCallback(() => {
    const st = state.current;
    clearTimeout(st.timer);
    const send = st.send;
    st.send = null;
    if (send) queue = queue.then(send);
  }, []);

  const load = useCallback((force) => {
    const st = state.current;
    const want = st.path;
    if (!want) return;
    queue = queue.then(async () => {
      try {
        const { data } = await api.get(want, { _silent: true });
        if (state.current !== st || st.path !== want) return;
        const d = data.draft;
        if (!d) return;
        // typed before the saved copy arrived: ask rather than replace
        if (st.dirty && !force) { setStatus({ kind: 'conflict', note: `${d.saved_by || 'Someone'} has saved details for this company.` }); return; }
        st.base = d.saved_at; st.dirty = false; st.send = null;
        clearTimeout(st.timer);
        restore.current(d);
        setStatus({ kind: 'restored', by: d.saved_by, at: d.saved_at });
      } catch {
        if (state.current === st) setStatus({ kind: 'failed', note: 'Saved details could not be loaded.' });
      }
    });
  }, []);

  useEffect(() => {
    flush();                                   // the company or year being left
    state.current = { path, base: '', dirty: false, timer: 0, send: null };
    setStatus(null);
    load(false);
  }, [path, flush, load]);

  useEffect(() => {
    const st = state.current;
    if (!st.dirty || !form || !path || st.path !== path || form.fy_start !== fy) return;
    clearTimeout(st.timer);
    const body = { form: { ...form, documents: form.documents || [] }, edited: { ...edited.current } };
    st.send = async () => {
      try {
        const { data } = await api.put(path, { ...body, base: st.base }, { _silent: true });
        st.base = data.saved_at;
        if (state.current === st) setStatus({ kind: 'saved', note: data.pages_left_out ? 'The pages edited by hand are too large to keep.' : '' });
      } catch (e) {
        if (state.current !== st) return;
        const detail = e?.response?.data?.detail;
        if (e?.response?.status === 409) setStatus({ kind: 'conflict', note: detail });
        else setStatus({ kind: 'failed', note: 'Not saved. Your changes stay on this screen.' });
      }
    };
    st.timer = setTimeout(flush, WAIT);
  }, [form, version, path, fy, edited, flush]);

  useEffect(() => {
    window.addEventListener('pagehide', flush);
    return () => { window.removeEventListener('pagehide', flush); flush(); };
  }, [flush]);

  const touch = useCallback(() => { state.current.dirty = true; setVersion((v) => v + 1); }, []);
  const startAgain = useCallback(async () => {
    const st = state.current;
    clearTimeout(st.timer); st.send = null; st.dirty = false;
    await queue;
    await api.delete(st.path, { _silent: true });
    st.base = '';
    setStatus(null);
  }, []);

  return { status, touch, startAgain, loadTheirs: () => load(true) };
}

export function DraftNote({ draft, onStartAgain, isDark }) {
  const { status } = draft;
  if (!status) return null;
  const warn = status.kind === 'conflict' || status.kind === 'failed';
  const tone = warn ? 'border-amber-300 bg-amber-50 text-amber-900' : isDark ? 'border-slate-700 text-slate-300' : 'border-slate-200 bg-white text-slate-600';
  const when = status.at ? new Date(status.at).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
  return (
    <div role="status" className={`flex flex-wrap items-center gap-x-3 gap-y-1 border px-2.5 py-1 text-[12px] ${tone}`}>
      <span className="mr-auto">
        {status.kind === 'restored' && `Restored the details saved by ${status.by || 'your team'} on ${when}.`}
        {status.kind === 'saved' && `Details saved. ${status.note}`}
        {warn && status.note}
      </span>
      {status.kind === 'conflict' && <button type="button" className="font-semibold underline" onClick={draft.loadTheirs}>Load the saved details (replaces what is on screen)</button>}
      {(status.kind === 'restored' || status.kind === 'saved') && <button type="button" className="font-semibold underline" onClick={onStartAgain}>Start again</button>}
    </div>
  );
}
