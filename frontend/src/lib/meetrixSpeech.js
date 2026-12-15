// Meetrix speech engine: FREE browser recognition first, Gemini only for parts the free engine could not read.
//
// Audio is cut into short windows. For each window we keep (a) what the free engine heard, its confidence and
// any error, and (b) the recorded audio. When the window is judged "failed" (speech was detected but the text is
// empty, low-confidence or errored) the audio goes to the server, which asks Gemini, and the better text replaces it.
// Modes: free_first (default) | gemini_only (confidential meetings) | free_only (never calls Gemini).
import { meetrixApi } from '@/lib/meetrixApi';

const WINDOW_MS = 10000;
const SPEECH_RMS = 0.015;          // microphone level that counts as "someone spoke"
const GIBBERISH = /^(?:[^\p{L}\p{N}]*|(\p{L})\1{4,}.*)$/u;

export const speechSupported = () => typeof window !== 'undefined' && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
export const recordingSupported = () => typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined';

/** Decide whether the free engine's result for a window is good enough. Exported for testing. */
export function windowFailed({ spoke, text, confidence, errored, threshold }) {
  if (!spoke) return false;                       // silence: nothing to read
  if (errored) return true;
  const t = (text || '').trim();
  if (!t || GIBBERISH.test(t)) return true;
  if (typeof confidence === 'number' && confidence > 0 && confidence < threshold) return true;
  return false;
}

export class SpeechSession {
  constructor({ mode = 'free_first', language = 'auto', threshold = 0.8, windowMs = WINDOW_MS, onLevel, onInterim, onSegments, onStatus, onError }) {
    this.windowMs = windowMs; this.onLevel = onLevel || (() => {}); this.freeDead = false;
    this.mode = mode; this.language = language; this.threshold = threshold;
    // Mixed Hindi + English cannot be read by the browser's one-language free engine: Gemini reads every window.
    if (language === 'mixed' && mode === 'free_first') this.mode = 'gemini_only';
    this.onInterim = onInterim || (() => {}); this.onSegments = onSegments || (() => {});
    this.onStatus = onStatus || (() => {}); this.onError = onError || (() => {});
    this.segments = []; this.running = false; this.win = null; this.pending = 0;
    if (mode !== 'gemini_only' && !speechSupported()) {
      this.mode = mode === 'free_only' ? 'free_only' : 'gemini_only';
      this.notice = 'This browser has no free speech engine, so Gemini is used for everything. Chrome or Edge gives the free engine.';
    }
  }

  async start() {
    if (!recordingSupported()) throw new Error('This browser cannot access the microphone.');
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const AC = window.AudioContext || window.webkitAudioContext;
    this.ctx = new AC(); this.analyser = this.ctx.createAnalyser(); this.analyser.fftSize = 1024;
    this.ctx.createMediaStreamSource(this.stream).connect(this.analyser);
    this.buf = new Float32Array(this.analyser.fftSize);
    this.running = true; this.startedAt = Date.now();
    if (this.notice) this.onStatus(this.notice);
    if (this.mode !== 'gemini_only') this.startRecognition();
    this.openWindow();
    this.levelTimer = setInterval(() => this.sampleLevel(), 150);
    this.windowTimer = setInterval(() => this.closeWindow(false), this.windowMs);
  }

  sampleLevel() {
    if (!this.analyser || !this.win) return;
    this.analyser.getFloatTimeDomainData(this.buf);
    let sum = 0; for (let i = 0; i < this.buf.length; i++) sum += this.buf[i] * this.buf[i];
    const rms = Math.sqrt(sum / this.buf.length);
    this.onLevel(rms);
    if (rms > SPEECH_RMS) this.win.spoke = true;
  }

  lang() { return this.language === 'auto' ? 'en-IN' : this.language === 'mixed' ? 'hi-IN' : this.language; }

  startRecognition() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    const rec = new SR();
    rec.continuous = true; rec.interimResults = true; rec.lang = this.lang(); rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      let interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const r = ev.results[i];
        if (r.isFinal) {
          if (this.win) { this.win.texts.push(r[0].transcript.trim()); if (r[0].confidence) this.win.confs.push(r[0].confidence); }
        } else interim += r[0].transcript;
      }
      this.onInterim(interim);
    };
    rec.onerror = (ev) => {
      if (ev.error === 'no-speech' || ev.error === 'aborted') return;
      if (this.win) this.win.errored = true;
      if (ev.error === 'not-allowed') { this.freeDead = true; this.onError('Microphone permission was denied.'); return; }
      // The browser's free engine cannot work in this browser or network (it needs Google's speech service).
      // Stop retrying and let the microphone audio go to Gemini instead, and say so instead of staying silent.
      if (ev.error === 'network' || ev.error === 'service-not-allowed' || ev.error === 'audio-capture' || ev.error === 'language-not-supported') {
        this.freeDead = true;
        this.onStatus(this.mode === 'free_only'
          ? `The free speech engine is not available here (${ev.error}). Change the engine in Meetrix Settings.`
          : `The free speech engine is not available here (${ev.error}), so Gemini reads your voice every few seconds.`);
      }
    };
    rec.onend = () => { if (this.running && !this.freeDead) { try { rec.start(); } catch { /* already restarting */ } } };
    try { rec.start(); } catch { /* ignore */ }
    this.rec = rec;
  }

  openWindow() {
    const win = { texts: [], confs: [], spoke: false, errored: false, chunks: [], startedAt: Date.now() };
    const mr = new MediaRecorder(this.stream, MediaRecorder.isTypeSupported('audio/webm') ? { mimeType: 'audio/webm' } : undefined);
    mr.ondataavailable = (e) => { if (e.data?.size) win.chunks.push(e.data); };
    mr.start(); win.recorder = mr; this.win = win;
  }

  closeWindow(final) {
    const win = this.win; if (!win) return;
    this.win = null;
    win.recorder.onstop = () => this.finishWindow(win);
    try { win.recorder.stop(); } catch { this.finishWindow(win); }
    if (!final && this.running) this.openWindow();
  }

  async finishWindow(win) {
    const text = win.texts.join(' ').trim();
    const confidence = win.confs.length ? win.confs.reduce((a, b) => a + b, 0) / win.confs.length : null;
    const failed = (this.mode === 'gemini_only' || (this.freeDead && !text)) ? win.spoke : windowFailed({ spoke: win.spoke, text, confidence, errored: win.errored, threshold: this.threshold });
    const seg = { text, engine: 'browser', confidence, needs_review: false };
    if (!win.spoke && !text) return;                       // silence
    const idx = this.segments.push(seg) - 1;
    this.onSegments([...this.segments]);
    if (!failed || this.mode === 'free_only') {
      if (failed) { seg.needs_review = true; this.onSegments([...this.segments]); }
      return;
    }
    const blob = new Blob(win.chunks, { type: 'audio/webm' });
    this.pending += 1; this.onStatus('Checking a hard-to-read part with Gemini…');
    try {
      const out = await meetrixApi.transcribe(blob, this.language === 'auto' ? '' : this.language);
      if (out?.text) { this.segments[idx] = { text: out.text, engine: 'gemini', confidence: null, needs_review: false }; this.keepStatus = false; }
      else seg.needs_review = true;
    } catch (e) {
      seg.needs_review = true;                              // keep the free text, mark it for review
      this.keepStatus = true;
      const why = e?.response?.data?.detail;
      this.onStatus(why === 'gemini_not_configured'
        ? 'Some parts need review: Gemini is not set up yet.'
        : `Some parts need review: ${typeof why === 'string' && why ? why : 'Gemini could not be reached.'}`);
    } finally {
      this.pending -= 1; this.onSegments([...this.segments]); if (!this.pending && !this.keepStatus) this.onStatus('');
    }
  }

  async stop() {
    this.running = false;
    clearInterval(this.levelTimer); clearInterval(this.windowTimer);
    try { this.rec?.stop(); } catch { /* ignore */ }
    this.closeWindow(true);
    await new Promise((r) => setTimeout(r, 400));
    for (let i = 0; i < 80 && this.pending > 0; i++) await new Promise((r) => setTimeout(r, 250));
    this.stream?.getTracks().forEach((t) => t.stop());
    try { await this.ctx?.close(); } catch { /* ignore */ }
    return { segments: [...this.segments], durationSec: Math.round((Date.now() - this.startedAt) / 1000) };
  }
}
