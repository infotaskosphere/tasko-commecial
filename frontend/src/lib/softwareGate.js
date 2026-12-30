// Does this computer have to update the OneNexa software before punching in? The server answers
// (/desktop/software); the punch-in pop-ups and "Welcome back!" wait for that answer. Only Windows computers and Macs
// are asked, not phones or tablets. If the check fails, nobody is held back.
import { useSyncExternalStore } from 'react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { isWindowsDesktop } from '@/components/DesktopAppGate';

// an iPad asking for the desktop site calls itself a Mac, but has a touch screen
const isMacComputer = () => typeof navigator !== 'undefined' && /Macintosh/i.test(navigator.userAgent || '') && !(navigator.maxTouchPoints > 1);

const HELD = 'onenexa_welcome_after_update';          // kept across the software's restart
let state = { status: 'checking', info: null };       // checking | ok | blocked
const listeners = new Set();
const set = (next) => { state = next; listeners.forEach((fn) => fn()); };
const subscribe = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };

let asking = null;                                    // one question at a time
export function checkSoftware() {
  if (!isWindowsDesktop() && !isMacComputer()) { set({ status: 'ok', info: null }); return Promise.resolve(state); }
  asking = asking || api.get('/desktop/software', { _silent: true, timeout: 8000 })
    .then(({ data }) => set({ status: data?.blocked ? 'blocked' : 'ok', info: data || null }))
    .catch(() => { if (state.status !== 'blocked') set({ status: 'ok', info: null }); })
    .then(() => { asking = null; return state; });
  return asking;
}

let person = null;
/** Another person signed in on this window: forget the last answer. */
export function softwareGateFor(userId) {
  if (person !== null && person !== userId) { asking = null; set({ status: 'checking', info: null }); }
  person = userId;
}

export function useSoftwareGate() {
  return useSyncExternalStore(subscribe, () => state);
}

export function holdWelcome() { try { localStorage.setItem(HELD, '1'); } catch { /* private mode */ } }
export function dropHeldWelcome() { try { localStorage.removeItem(HELD); } catch { /* private mode */ } }

/** The update is installed: say the "Welcome back!" that was held. */
export function welcomeAfterUpdate() {
  try {
    if (localStorage.getItem(HELD) !== '1') return;
    localStorage.removeItem(HELD);
  } catch { return; }
  toast.success('Welcome back!', { id: 'welcome-back' });
}
