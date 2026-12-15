// Meetrix API client (backend: backend/meetrix/router.py, mounted at /api/meetrix).
import api, { getErrorMessage } from '@/lib/api';

const B = '/meetrix';
const d = (p) => p.then((r) => r.data);
const T = { timeout: 60000 };

export const meetrixError = (e) => {
  const detail = e?.response?.data?.detail;
  if (detail === 'gemini_not_configured') return 'Gemini is not set up on the server yet (MEETRIX_GEMINI_API_KEY).';
  return getErrorMessage ? getErrorMessage(e) : (typeof detail === 'string' ? detail : e?.message || 'Something went wrong');
};

export const meetrixApi = {
  status: () => d(api.get(`${B}/status`, T)),
  prefs: () => d(api.get(`${B}/prefs`, T)),
  savePrefs: (body) => d(api.put(`${B}/prefs`, body, T)),
  dashboard: () => d(api.get(`${B}/dashboard`, T)),
  sessions: (params = {}) => d(api.get(`${B}/sessions`, { ...T, params })),
  session: (id) => d(api.get(`${B}/sessions/${id}`, T)),
  folders: () => d(api.get(`${B}/folders`, T)),
  fileSessions: (body) => d(api.post(`${B}/sessions/file`, body, T)),
  classify: (ids, force = false) => d(api.post(`${B}/sessions/classify`, { ids, force }, { timeout: 120000 })),
  purgeEmpty: () => d(api.post(`${B}/sessions/purge-empty`, {}, T)),
  createSession: (body) => d(api.post(`${B}/sessions`, body, T)),
  saveSession: (id, body) => d(api.put(`${B}/sessions/${id}`, body, T)),
  deleteSession: (id) => d(api.delete(`${B}/sessions/${id}`, T)),
  minutes: (id) => d(api.post(`${B}/sessions/${id}/minutes`, {}, { timeout: 120000 })),
  applied: (id, body) => d(api.post(`${B}/sessions/${id}/applied`, body, T)),
  transcribe: (blob, language) => {
    const f = new FormData();
    f.append('audio', blob, 'segment.webm');
    f.append('language', language || '');
    // The shared api client defaults to JSON; audio must go as multipart or the server answers 422.
    return d(api.post(`${B}/transcribe`, f, { timeout: 120000, headers: { 'Content-Type': 'multipart/form-data' } }));
  },
  polish: (text) => d(api.post(`${B}/polish`, { text }, { timeout: 60000 })),
  vocab: () => d(api.get(`${B}/vocab`, T)),
  addVocab: (term, heard_as = '') => d(api.post(`${B}/vocab`, { term, heard_as }, T)),
  delVocab: (id) => d(api.delete(`${B}/vocab/${id}`, T)),
  resetVocab: () => d(api.delete(`${B}/vocab`, T)),
  learn: (before, after) => d(api.post(`${B}/vocab/learn`, { before, after }, T)),
  ask: (question) => d(api.post(`${B}/ask`, { question }, { timeout: 120000 })),
};
