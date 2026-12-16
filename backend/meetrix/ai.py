"""Meetrix AI helpers: Gemini text + audio (fallback engine) with a rule-based minutes extractor when no key is set."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
from typing import Any, Optional

from fastapi import HTTPException

from . import lexicon


def gemini_key() -> str:
    return (os.environ.get("MEETRIX_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY") or "").strip()


# Google retires and renames Gemini models (gemini-2.5-flash answers 404 on newer keys), so try the
# configured model first and then current aliases, remembering the first one that works.
_FALLBACK_MODELS = ("gemini-flash-latest", "gemini-3.8-flash", "gemini-flash-lite-latest", "gemini-2.5-flash")
_working_model: Optional[str] = None
_GEMINI_SLOTS = asyncio.Semaphore(3)   # at most 3 Gemini calls at once, so live recording cannot trip the rate limit


def gemini_model() -> str:
    return (os.environ.get("MEETRIX_GEMINI_MODEL") or _FALLBACK_MODELS[0]).strip()


def _model_candidates() -> list[str]:
    ordered = [m for m in ([_working_model, os.environ.get("MEETRIX_GEMINI_MODEL", "").strip()] + list(_FALLBACK_MODELS)) if m]
    seen: list[str] = []
    for m in ordered:
        if m not in seen:
            seen.append(m)
    return seen


def gemini_configured() -> bool:
    return bool(gemini_key())


def groq_keys() -> list[str]:
    """Groq keys the server holds, in order: Meetrix's own first, then the AIWeave ones (same Groq account family)."""
    names = ["MEETRIX_GROQ_API_KEY", "AIWEAVE_GROQ_API_KEY"] + [f"AIWEAVE_GROQ_API_KEY_{i}" for i in range(2, 9)]
    out: list[str] = []
    for n in names:
        v = (os.environ.get(n) or "").strip()
        if v and v not in out:
            out.append(v)
    return out


def groq_configured() -> bool:
    return bool(groq_keys())


def transcription_configured() -> bool:
    return gemini_configured() or groq_configured()


_GROQ_STT_MODEL = "whisper-large-v3-turbo"          # set MEETRIX_GROQ_MODEL=whisper-large-v3 for the slightly more accurate one
_GROQ_LANG = {"en": "en", "hi": "hi", "gu": "gu"}


async def _groq_transcribe(audio: bytes, mime: str, language_hint: str = "", vocab: Optional[list[str]] = None) -> str:
    """Backup engine: Groq's Whisper. Tries each Groq key; a rate-limited or busy key moves on to the next."""
    import httpx
    keys = groq_keys()
    if not keys:
        raise HTTPException(status_code=503, detail="groq_not_configured")
    ext = "mp4" if "mp4" in (mime or "") else "ogg" if "ogg" in (mime or "") else "wav" if "wav" in (mime or "") else "webm"
    data: dict[str, str] = {"model": (os.environ.get("MEETRIX_GROQ_MODEL") or _GROQ_STT_MODEL).strip(), "response_format": "json", "temperature": "0"}
    lang = _GROQ_LANG.get((language_hint or "").split("-")[0].lower())
    if lang:
        data["language"] = lang
    terms = list(vocab or []) + lexicon.hint_terms(language_hint, 60)
    if terms:
        # Whisper reads this as spelling hints; Groq caps it at 224 tokens and Hindi/Gujarati letters cost several tokens each
        data["prompt"] = ", ".join(terms)[:180]
    last = 0
    async with httpx.AsyncClient(timeout=120) as client:
        for key in keys:
            try:
                r = await client.post("https://api.groq.com/openai/v1/audio/transcriptions",
                                      headers={"Authorization": f"Bearer {key}"}, data=data,
                                      files={"file": (f"segment.{ext}", audio, mime or "audio/webm")})
            except httpx.HTTPError:
                last = 0
                continue
            if r.status_code == 400 and "prompt" in data:
                # a spelling-hint prompt over Groq's token cap is refused: read the audio again without it
                data = {k: v for k, v in data.items() if k != "prompt"}
                try:
                    r = await client.post("https://api.groq.com/openai/v1/audio/transcriptions",
                                          headers={"Authorization": f"Bearer {key}"}, data=data,
                                          files={"file": (f"segment.{ext}", audio, mime or "audio/webm")})
                except httpx.HTTPError:
                    continue
            last = r.status_code
            if r.status_code == 200:
                return str((r.json() or {}).get("text") or "").strip()
            if r.status_code not in (429, 500, 502, 503, 504):
                break
    if last == 429:
        raise HTTPException(status_code=429, detail="Groq limit reached. Please try again shortly.")
    if last in (401, 403):
        raise HTTPException(status_code=502, detail="Groq refused the request. Check the Groq API key in Railway Variables.")
    raise HTTPException(status_code=502, detail="Groq could not transcribe this segment.")


async def _generate(parts: list[dict], *, json_mode: bool = False, max_tokens: int = 4096) -> str:
    import httpx

    key = gemini_key()
    if not key:
        raise HTTPException(status_code=503, detail="gemini_not_configured")
    cfg: dict[str, Any] = {"temperature": 0.2, "maxOutputTokens": max_tokens}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    global _working_model
    resp = None
    # 404 = model name not available to this key; 429/500/503/504 = that model is overloaded or rate-limited right now.
    # Both mean "try the next model", and a busy spell is retried once after a short pause.
    retry_codes = (404, 429, 500, 502, 503, 504)
    async with _GEMINI_SLOTS, httpx.AsyncClient(timeout=120) as client:
        for attempt in range(2):
            for model in _model_candidates():
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                try:
                    resp = await client.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                                             json={"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg})
                except httpx.HTTPError:
                    resp = None
                    continue
                if resp.status_code == 200:
                    _working_model = model
                    break
                if resp.status_code not in retry_codes:
                    break
            if resp is not None and (resp.status_code == 200 or resp.status_code not in (429, 500, 502, 503, 504)):
                break
            await asyncio.sleep(1.5)
    if resp is None:
        raise HTTPException(status_code=502, detail="Could not reach Gemini. Check the server's internet access and try again.")
    if resp.status_code == 429:
        raise HTTPException(status_code=429, detail="Gemini quota exceeded. Please try again shortly.")
    if resp.status_code in (500, 502, 503, 504):
        raise HTTPException(status_code=503, detail="Gemini is busy right now. Please try again in a minute.")
    if resp.status_code in (400, 401, 403):
        raise HTTPException(status_code=502, detail=f"Gemini refused the request ({resp.status_code}). Check the Gemini API key in Railway Variables.")
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"Gemini error {resp.status_code}")
    try:
        data = resp.json()
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except Exception:
        raise HTTPException(status_code=502, detail="Gemini returned an empty response.")


async def transcribe_audio_ex(audio: bytes, mime: str, language_hint: str = "", vocab: Optional[list[str]] = None) -> tuple[str, str]:
    """Fallback engine: transcribe one spoken segment the free engine could not read. Gemini first; Groq Whisper when
    Gemini is not set up, busy or rate-limited. Returns (text, engine)."""
    prompt = ("Transcribe this audio exactly as spoken, word for word, without translating or summarising. "
              "The speech may mix English, Hindi and Gujarati within the same sentence. Write Hindi words in Devanagari, "
              "Gujarati words in Gujarati script and English words in English letters, exactly as the speaker said them. "
              "Keep names, numbers, company names and technical terms as spoken. If there is no speech, return nothing. "
              "No commentary, only the transcript.")
    if language_hint == "mixed":
        prompt += " The speaker mixes Hindi and English (Hinglish) throughout; keep both languages as spoken."
    elif language_hint:
        prompt += f" Language hint: {language_hint}."
    # the person's own names first, then the built-in company-law / tax / accounts words in the spoken language(s)
    terms = list(vocab or [])
    seen = {t.lower() for t in terms}
    terms += [t for t in lexicon.hint_terms(language_hint, 260) if t.lower() not in seen]
    if terms:
        prompt += " Spell these names and terms correctly when heard: " + ", ".join(terms[:420]) + "."
    gemini_error: Optional[HTTPException] = None
    if gemini_configured():
        try:
            text = (await _generate([{"text": prompt}, {"inline_data": {"mime_type": mime or "audio/webm",
                                                                         "data": base64.b64encode(audio).decode()}}])).strip()
            return text, "gemini"
        except HTTPException as exc:
            gemini_error = exc
    if groq_configured():
        try:
            return await _groq_transcribe(audio, mime, language_hint, vocab), "groq"
        except HTTPException as exc:
            if gemini_error is None:
                raise exc
            raise gemini_error                       # both failed: report Gemini's reason, it is the main engine
    raise gemini_error or HTTPException(status_code=503, detail="gemini_not_configured")


async def transcribe_audio(audio: bytes, mime: str, language_hint: str = "", vocab: Optional[list[str]] = None) -> str:
    return (await transcribe_audio_ex(audio, mime, language_hint, vocab))[0]




POLISH_PROMPT = """You tidy dictated text, like a careful editor. Rules:
- Keep the speaker's words, language and script exactly (English stays English, Hindi stays Devanagari, Gujarati stays Gujarati script). Never translate.
- Remove filler sounds and hesitations (um, uh, hmm, you know, I mean, matlab, yaani, मतलब, यानी, એટલે કે when only filler).
- When the speaker corrects themselves ("no wait", "I mean", "sorry, not X but Y", "actually"), keep only the corrected version.
- Add punctuation and capital letters; use "।" or "." the way the text already does; keep line breaks.
- Do NOT add, explain, summarise or answer anything. Do not change names, numbers, dates or amounts.
Return ONLY the tidied text.
Text:
{text}"""

_DIGITS = re.compile(r"\d+")


def polish_ok(original: str, polished: str) -> bool:
    """Accept the editor's answer only if it still looks like the same dictation (no new facts, not cut short, not padded)."""
    o, p = original.strip(), polished.strip()
    if not p or len(p) < 0.4 * len(o) or len(p) > 1.3 * len(o) + 20:
        return False
    return set(_DIGITS.findall(p)) <= set(_DIGITS.findall(o))


async def polish_text(text: str, allow_cloud: bool = True) -> dict:
    """Tidy a dictation with Gemini (fillers, self-corrections, punctuation). Never raises: returns the text unchanged on any problem."""
    text = (text or "").strip()
    if not text or not allow_cloud or not gemini_configured() or len(text) > 12000:
        return {"text": text, "polished": False}
    try:
        out = (await _generate([{"text": POLISH_PROMPT.replace("{text}", text)}], max_tokens=4096)).strip()
        out = lexicon.fix_spelling(out)
        if polish_ok(text, out):
            return {"text": out, "polished": True}
    except Exception:
        pass
    return {"text": text, "polished": False}


MINUTES_PROMPT = """You are an expert company secretary preparing minutes. From the transcript return ONLY JSON:
{"summary": str, "decisions": [str], "action_items": [{"text": str, "assignee": str, "due": str}],
 "leads": [{"name": str, "interest": str, "phone": str, "email": str}], "next_meeting": str}
Rules: use only facts in the transcript; "due" as written (e.g. "Friday", "18 Dec") or ""; a lead is a prospective client
mentioned for new work. Keep names exactly as given. Known names/terms: {vocab}.
Transcript:
{transcript}"""

_ACTION = re.compile(r"\b(will|shall|to|must|need to|needs to|should|please|kindly|has to|have to)\b", re.I)
_DUE = re.compile(r"\b(by|before|on|till|until)\s+((?:next\s+)?(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)[a-z]*|tomorrow|today|\d{1,2}[/\-. ]\d{1,2}(?:[/\-. ]\d{2,4})?|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9})", re.I)
_DECIDE = re.compile(r"\b(decided|resolved|approved|agreed|finali[sz]ed|confirmed)\b", re.I)
_LEAD = re.compile(r"\b(new lead|prospect|enquiry|inquiry|wants? (?:gst|registration|audit|compliance|incorporation|itr|tax)|interested in)\b", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if len(s.strip()) > 8]


def heuristic_minutes(transcript: str) -> dict:
    """No-key fallback: transparent keyword rules. Items are suggestions the user ticks before anything is created."""
    sents = _sentences(transcript)
    actions, decisions, leads = [], [], []
    for s in sents:
        body = re.sub(r"^\s*(speaker\s*\d+|[A-Z][\w .]{0,25}):\s*", "", s, flags=re.I)
        if _DECIDE.search(body):
            decisions.append(body)
        if _LEAD.search(body):
            m = re.search(r"(?:lead|prospect|enquiry|inquiry)[,:]?\s+([A-Z][\w&.' -]{2,40}?)(?:\s+(?:wants?|needs?|is|has)|[,.]|$)", body)
            leads.append({"name": (m.group(1).strip() if m else ""), "interest": body[:160],
                          "phone": (_PHONE.search(body) or [None])[0] or "", "email": (_EMAIL.search(body) or [None])[0] or ""})
        elif _ACTION.search(body) and not _DECIDE.search(body):
            due = _DUE.search(body)
            who = re.match(r"^([A-Z][a-z]+(?: [A-Z][a-z]+)?)\s+(?:will|shall|to|must|should)\b", body)
            actions.append({"text": body[:240], "assignee": who.group(1) if who else "", "due": due.group(2) if due else ""})
    summary = " ".join(sents[:3])[:500]
    return {"summary": summary, "decisions": decisions[:15], "action_items": actions[:25], "leads": leads[:10],
            "next_meeting": "", "source": "rules"}


async def make_minutes(transcript: str, vocab_terms: list[str]) -> dict:
    transcript = (transcript or "").strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="There is no transcript to prepare minutes from.")
    if not gemini_configured():
        return heuristic_minutes(transcript)
    try:
        raw = await _generate([{"text": MINUTES_PROMPT.replace("{vocab}", ", ".join((list(vocab_terms) + lexicon.hint_terms("mixed", 120))[:260]) or "none")
                                .replace("{transcript}", transcript[:60000])}], json_mode=True)
        data = json.loads(raw)
        out = {
            "summary": str(data.get("summary") or "")[:2000],
            "decisions": [str(x)[:500] for x in (data.get("decisions") or [])][:30],
            "action_items": [{"text": str(a.get("text") or "")[:500], "assignee": str(a.get("assignee") or "")[:80],
                              "due": str(a.get("due") or "")[:40]} for a in (data.get("action_items") or []) if isinstance(a, dict) and a.get("text")][:40],
            "leads": [{"name": str(l.get("name") or "")[:120], "interest": str(l.get("interest") or "")[:300],
                       "phone": str(l.get("phone") or "")[:30], "email": str(l.get("email") or "")[:120]}
                      for l in (data.get("leads") or []) if isinstance(l, dict) and (l.get("name") or l.get("interest"))][:20],
            "next_meeting": str(data.get("next_meeting") or "")[:200],
            "source": "gemini",
        }
        return out
    except HTTPException:
        raise
    except Exception:
        return heuristic_minutes(transcript)


async def answer_question(question: str, context: str) -> str:
    if not gemini_configured():
        raise HTTPException(status_code=503, detail="gemini_not_configured")
    prompt = ("You are Meetrix, an assistant for a CA/CS practice. Answer the question using ONLY the context below. "
              "If the context does not contain the answer, say so plainly and suggest what to check. Be concise and practical. "
              "You are not a lawyer; for legal matters say to confirm with counsel.\n\nContext:\n"
              f"{context[:40000]}\n\nQuestion: {question[:2000]}")
    return (await _generate([{"text": prompt}], max_tokens=1500)).strip()


# ── Which company and what kind of meeting was this? Read from the conversation itself ──────────────
MEETING_TYPES = ("Board Meeting", "AGM", "Audit Committee", "Client Meeting", "Other")
_STOP = {"pvt", "private", "ltd", "limited", "llp", "inc", "co", "company", "corp", "the", "and", "of", "m", "s", "m/s"}
_TYPE_RULES = (
    ("AGM", re.compile(r"\b(agm|annual general (?:meeting|body))\b", re.I)),
    ("Audit Committee", re.compile(r"\baudit committee\b", re.I)),
    ("Board Meeting", re.compile(r"\b(board meeting|board of directors|directors'? meeting|meeting of the board|chairman|quorum)\b", re.I)),
    ("Client Meeting", re.compile(r"\b(client meeting|call with|catch[- ]?up with|meeting with the client)\b", re.I)),
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _core(name: str) -> list[str]:
    return [w for w in _words(name) if w not in _STOP]


def heuristic_meeting_type(transcript: str) -> str:
    spoken = lexicon.meeting_type_from_words(transcript)
    if spoken:
        return spoken
    for label, rx in _TYPE_RULES:
        if rx.search(transcript or ""):
            return label
    return "Other"


def heuristic_company(transcript: str, candidates: list[dict]) -> dict:
    """Find the ClientSync company whose name is spoken most in the transcript (whole-name match)."""
    text = " " + " ".join(_words(transcript)) + " "
    best: Optional[dict] = None
    for c in candidates:
        core = _core(c.get("name", ""))
        if not core or (len(core) == 1 and len(core[0]) < 4):
            continue
        phrase = " " + " ".join(core) + " "
        hits = text.count(phrase)
        if not hits:
            continue
        score = (hits, len(core))
        if best is None or score > best["score"]:
            best = {"id": c.get("id", ""), "name": c.get("name", ""), "score": score}
    if not best:
        return {}
    return {"id": best["id"], "name": best["name"], "confidence": min(0.95, 0.6 + 0.1 * best["score"][0])}


CLASSIFY_PROMPT = """You file company-secretarial and accounting meetings. Read the transcript (it may mix English, Hindi
and Gujarati; names may be spelled by sound) and return ONLY JSON:
{"company_index": <number from the list below, or -1 if the meeting is not clearly about one of them>,
 "heard_company": "<the company name as spoken, or empty>",
 "meeting_type": "<one of: Board Meeting, AGM, Audit Committee, Client Meeting, Other>",
 "confidence": <0 to 1>}
Choose a company_index only when the transcript clearly refers to that company. If the meeting is mainly about a company
that is NOT in the list, use -1 and put that company's name in heard_company (the company being discussed, not the
firm holding the meeting). confidence is how sure you are about the company and type. Companies:
{companies}
Transcript:
{transcript}"""


async def classify_meeting(transcript: str, candidates: list[dict], allow_cloud: bool = True) -> dict:
    """Return {id, name, heard_company, meeting_type, confidence, source}. Never raises: falls back to plain rules."""
    transcript = (transcript or "").strip()
    out = {"id": "", "name": "", "heard_company": "", "meeting_type": heuristic_meeting_type(transcript), "confidence": 0.0, "source": "rules"}
    if not transcript:
        return out
    rules = heuristic_company(transcript, candidates)
    if allow_cloud and gemini_configured():
        try:
            listing = "\n".join(f"{i}: {c['name']}" for i, c in enumerate(candidates[:400]))
            body = transcript[:12000] + ("\n…\n" + transcript[-3000:] if len(transcript) > 15000 else "")
            raw = await _generate([{"text": CLASSIFY_PROMPT.replace("{companies}", listing or "(none)").replace("{transcript}", body)}], json_mode=True, max_tokens=300)
            data = json.loads(raw)
            idx = data.get("company_index")
            mtype = str(data.get("meeting_type") or "")
            out.update(meeting_type=mtype if mtype in MEETING_TYPES else out["meeting_type"], source="gemini",
                       heard_company=str(data.get("heard_company") or "")[:120], confidence=float(data.get("confidence") or 0))
            if isinstance(idx, int) and 0 <= idx < len(candidates[:400]):
                out.update(id=candidates[idx].get("id", ""), name=candidates[idx]["name"])
            elif rules:
                out.update(id=rules["id"], name=rules["name"], confidence=max(out["confidence"], rules["confidence"]))
            elif out["heard_company"].strip():
                # A company outside ClientSync: file it under the name that was spoken.
                out.update(name=out["heard_company"].strip(), id="", outside_clientsync=True)
            return out
        except Exception:
            pass   # Gemini unavailable: use the plain rules below
    if rules:
        out.update(id=rules["id"], name=rules["name"], confidence=rules["confidence"])
    return out
