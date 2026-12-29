// The company papers last read for a company and year, kept on this computer (the browser's own store, also inside the
// OneNexa software) so that one of them can be replaced later without choosing all of them again. Nothing here goes to
// the database. KYC cards and "other documents" are not kept: they can hold people's identity numbers.
import { MAIN, paperId } from './rectify';

const NAME = 'onenexa-roc-papers';
const STORE = 'sets';
const MOST = 30;                                  // company-years; the oldest goes first

const open = () => new Promise((resolve, reject) => {
  const ask = window.indexedDB.open(NAME, 1);
  ask.onupgradeneeded = () => ask.result.createObjectStore(STORE, { keyPath: 'key' });
  ask.onsuccess = () => resolve(ask.result);
  ask.onerror = () => reject(ask.error);
});

const run = async (mode, work) => {
  const base = await open();
  try {
    return await new Promise((resolve, reject) => {
      const tx = base.transaction(STORE, mode);
      const asked = work(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(asked?.result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally { base.close(); }
};

export const paperKey = (entity, companyId, fy) => {
  let user = '';
  try { user = JSON.parse(window.localStorage.getItem('user') || window.sessionStorage.getItem('user') || '{}').id || ''; } catch { /* no name to keep it under */ }
  return `${user}:${entity}:${companyId}:${fy}`;
};

// A computer that refuses to keep files (private window, full disk) only means they are chosen again later.
/** A newer file of a kind replaces that kind; other kinds stay, unless taken out (`removed`: paperId of each). */
export async function savePapers(key, files, removed = []) {
  try {
    const fresh = Object.entries(files).filter(([kind]) => MAIN.includes(kind))
      .flatMap(([kind, f]) => [].concat(f || []).map((file) => ({ kind, name: file.name, type: file.type, blob: file })));
    if (!fresh.length && !removed.length) return;
    const had = (await run('readonly', (store) => store.get(key)))?.list || [];
    const replaced = new Set(fresh.map((x) => x.kind));
    const gone = new Set(removed);
    const list = [...fresh, ...had.filter((x) => !replaced.has(x.kind) && !gone.has(paperId(x.kind, { name: x.name, size: x.blob.size })))];
    if (!list.length) { await forgetPapers(key); return; }
    await run('readwrite', (store) => store.put({ key, at: Date.now(), list }));
    const all = (await run('readonly', (store) => store.getAll())) || [];
    const old = all.sort((a, b) => b.at - a.at).slice(MOST);
    if (old.length) await run('readwrite', (store) => { old.forEach((x) => store.delete(x.key)); });
  } catch { /* not kept */ }
}

export async function loadPapers(key) {
  try {
    const found = await run('readonly', (store) => store.get(key));
    return (found?.list || []).map((x) => ({ kind: x.kind, file: new File([x.blob], x.name, { type: x.type }) }));
  } catch { return []; }
}

export async function forgetPapers(key) {
  try { await run('readwrite', (store) => store.delete(key)); } catch { /* nothing was kept */ }
}
