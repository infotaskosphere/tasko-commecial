// What is being prepared for each applicant. Kept outside the components, so that moving to another section and back,
// or from one client to another, loses nothing. One draft per client, and one ('') for an applicant not picked from Clients.
import { useCallback, useSyncExternalStore } from 'react';

export const EMPTY_FORM = {
  applicant_type: 'company', applicant_name: '', registered_office: '', signatory_name: '', designation: '', signatory_address: '',
  mark: '', business: '', classes: [{ class: '', use: 'used', since: '' }], affidavit_date: '', place: '', poa_date: '', agent_code: '',
  include_affidavits: true, include_poa: true,
};

const STORE = { user: null, current: '', drafts: {}, options: null, config: null, uid: 0 };
const listeners = new Set();
let version = 0;

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export const write = (change) => { change(STORE); version += 1; listeners.forEach((l) => l()); };

export const newDraft = (form) => {
  STORE.uid += 1;
  return {
    uid: STORE.uid, rev: 0, form, step: 1, files: {}, picked: [], sending: false, jobId: '', progress: '', error: '',
    result: null, choice: {}, before: {}, edited: {}, docs: [], missing: [], previewError: '',
  };
};

/** Change one draft, wherever it now sits (it may have moved to another client while a reading was on its way). */
export const update = (uid, patch) => write((st) => {
  const key = Object.keys(st.drafts).find((k) => st.drafts[k].uid === uid);
  if (key === undefined) return;
  const draft = st.drafts[key];
  st.drafts[key] = { ...draft, ...(typeof patch === 'function' ? patch(draft) : patch) };
});

export const useStore = (userId, startForm) => {
  // another person signing in on the same screen starts with nothing
  if (STORE.user !== userId) Object.assign(STORE, { user: userId, current: '', drafts: {}, options: null, config: null });
  if (!STORE.drafts[STORE.current]) STORE.drafts[STORE.current] = newDraft(startForm());
  useSyncExternalStore(subscribe, () => version);
  const setOptions = useCallback((options) => write((st) => { st.options = options; }), []);
  return { store: STORE, draft: STORE.drafts[STORE.current], key: STORE.current, setOptions };
};
