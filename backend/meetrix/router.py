"""Meetrix API (mounted at /api/meetrix). Every record is pinned to the caller's company."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from backend.dependencies import get_current_user
from backend.models import User

from . import ai
from .common import (PREFS, SESSIONS, VOCAB, apply_vocab, clean, company_id_of, is_admin, iso, new_id, raw_db,
                     require_access, scoped, utcnow)

router = APIRouter(prefix="/meetrix", tags=["meetrix"])
USAGE = "meetrix_usage"
MAX_AUDIO = 8 * 1024 * 1024


def _ctx(user: User):
    require_access(user)
    return company_id_of(user), str(getattr(user, "id", "") or "")


def _strip(doc: Optional[dict]) -> Optional[dict]:
    if doc:
        doc.pop("_id", None)
    return doc


async def _vocab(cid: str, uid: str) -> dict:
    rows = [_strip(r) async for r in raw_db()[VOCAB].find(scoped(cid, {"user_id": uid}))]
    terms = sorted({r["term"] for r in rows if r.get("term")})
    reps = [{"heard_as": r["heard_as"], "term": r["term"]} for r in rows if r.get("heard_as")]
    return {"items": rows, "terms": terms, "replacements": reps}


# ── status / preferences / consent ───────────────────────────────────────
@router.get("/status")
async def status(user: User = Depends(get_current_user)):
    require_access(user)
    return {"gemini_configured": ai.gemini_configured(), "model": ai.gemini_model() if ai.gemini_configured() else None}


DEFAULT_PREFS = {"accepted": False, "mic": True, "ask_before_recording": True, "agent_dictation": False,
                 "learn": True, "informed_participants": True, "engine_mode": "free_first",
                 "confidence_threshold": 0.8, "language": "auto"}


class PrefsIn(BaseModel):
    accepted: Optional[bool] = None
    mic: Optional[bool] = None
    ask_before_recording: Optional[bool] = None
    agent_dictation: Optional[bool] = None
    learn: Optional[bool] = None
    informed_participants: Optional[bool] = None
    engine_mode: Optional[Literal["free_first", "gemini_only", "free_only"]] = None
    confidence_threshold: Optional[float] = Field(default=None, ge=0.3, le=0.99)
    language: Optional[Literal["auto", "en-IN", "hi-IN", "gu-IN"]] = None


@router.get("/prefs")
async def get_prefs(user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    doc = _strip(await raw_db()[PREFS].find_one(scoped(cid, {"user_id": uid}))) or {}
    return {**DEFAULT_PREFS, **{k: v for k, v in doc.items() if k in DEFAULT_PREFS or k == "accepted_at"}}


@router.put("/prefs")
async def put_prefs(body: PrefsIn, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if changes.get("accepted") and changes.get("informed_participants") is False:
        raise HTTPException(status_code=400, detail="Please confirm you will inform participants before recording.")
    if changes.get("accepted"):
        changes["accepted_at"] = iso()
    await raw_db()[PREFS].update_one(scoped(cid, {"user_id": uid}),
                                     {"$set": {**changes, "updated_at": iso()}, "$setOnInsert": {"id": new_id("mxp")}},
                                     upsert=True)
    return await get_prefs(user)


# ── sessions (meetings, dictations, questions) ───────────────────────────
class Segment(BaseModel):
    text: str = Field(max_length=4000)
    engine: Literal["browser", "gemini"] = "browser"
    confidence: Optional[float] = None
    needs_review: bool = False


class SessionIn(BaseModel):
    type: Literal["meeting", "dictation", "ask"] = "meeting"
    title: str = Field(default="", max_length=200)
    language: str = Field(default="auto", max_length=10)
    participants_informed: bool = False


class SessionPatch(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    segments: Optional[List[Segment]] = None
    duration_sec: Optional[int] = Field(default=None, ge=0, le=60 * 60 * 24)
    status: Optional[Literal["recording", "done"]] = None
    minutes: Optional[dict] = None


def _transcript(segments: list[dict]) -> str:
    return "\n".join(s.get("text", "") for s in segments if s.get("text"))


@router.post("/sessions")
async def create_session(body: SessionIn, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    if body.type == "meeting" and not body.participants_informed:
        raise HTTPException(status_code=400, detail="Confirm that participants have been informed before recording a meeting.")
    doc = {"id": new_id("mx"), "company_id": cid, "owner_id": uid, "owner_name": str(getattr(user, "full_name", "") or ""),
           "type": body.type, "title": clean(body.title, 200) or ("Dictation" if body.type == "dictation" else "Untitled meeting"),
           "language": body.language, "participants_informed": body.participants_informed, "status": "recording",
           "segments": [], "transcript": "", "duration_sec": 0, "minutes": None,
           "applied": {"tasks": [], "leads": [], "dismissed": []}, "created_at": iso(), "updated_at": iso()}
    await raw_db()[SESSIONS].insert_one(dict(doc))
    return doc


async def _own(cid: str, uid: str, user: User, sid: str) -> dict:
    q = scoped(cid, {"id": sid})
    if not is_admin(user):
        q["owner_id"] = uid
    doc = await raw_db()[SESSIONS].find_one(q)
    if not doc:
        raise HTTPException(status_code=404, detail="Not found.")
    return _strip(doc)


@router.get("/sessions")
async def list_sessions(q: str = "", type: str = "", date_from: str = "", date_to: str = "", all: bool = False,
                        limit: int = Query(50, ge=1, le=200), skip: int = Query(0, ge=0),
                        user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    query = scoped(cid)
    if not (all and is_admin(user)):
        query["owner_id"] = uid
    if type in ("meeting", "dictation", "ask"):
        query["type"] = type
    if date_from or date_to:
        query["created_at"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to + "T23:59:59" if len(date_to) == 10 else date_to} if date_to else {})}
    if q.strip():
        rx = {"$regex": re.escape(q.strip()[:80]), "$options": "i"}
        query["$or"] = [{"title": rx}, {"transcript": rx}, {"minutes.summary": rx}, {"minutes.decisions": rx},
                        {"minutes.action_items.text": rx}]
    cursor = raw_db()[SESSIONS].find(query, {"segments": 0, "transcript": 0}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_strip(d) async for d in cursor]
    total = await raw_db()[SESSIONS].count_documents(query)
    return {"items": items, "total": total}


@router.get("/sessions/{sid}")
async def get_session(sid: str, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    return await _own(cid, uid, user, sid)


@router.put("/sessions/{sid}")
async def update_session(sid: str, body: SessionPatch, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    await _own(cid, uid, user, sid)
    sets: dict[str, Any] = {"updated_at": iso()}
    if body.title is not None:
        sets["title"] = clean(body.title, 200)
    if body.segments is not None:
        segs = [s.model_dump() for s in body.segments][:2000]
        sets["segments"], sets["transcript"] = segs, _transcript(segs)
    if body.duration_sec is not None:
        sets["duration_sec"] = body.duration_sec
    if body.status is not None:
        sets["status"] = body.status
    if body.minutes is not None:
        sets["minutes"] = body.minutes
    await raw_db()[SESSIONS].update_one(scoped(cid, {"id": sid}), {"$set": sets})
    return await _own(cid, uid, user, sid)


@router.delete("/sessions/{sid}")
async def delete_session(sid: str, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    await _own(cid, uid, user, sid)
    await raw_db()[SESSIONS].delete_one(scoped(cid, {"id": sid}))
    return {"deleted": True}


@router.post("/sessions/{sid}/minutes")
async def generate_minutes(sid: str, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    doc = await _own(cid, uid, user, sid)
    v = await _vocab(cid, uid)
    transcript = apply_vocab(doc.get("transcript") or "", v["replacements"])
    minutes = await ai.make_minutes(transcript, v["terms"])
    minutes["generated_at"] = iso()
    await raw_db()[SESSIONS].update_one(scoped(cid, {"id": sid}), {"$set": {"minutes": minutes, "updated_at": iso(),
                                        "applied": {"tasks": [], "leads": [], "dismissed": []}}})
    return minutes


class AppliedIn(BaseModel):
    tasks: List[dict] = []   # [{"index": 0, "task_id": "..."}]
    leads: List[dict] = []
    dismissed: List[str] = []  # ["task:1", "lead:0"]


@router.post("/sessions/{sid}/applied")
async def mark_applied(sid: str, body: AppliedIn, user: User = Depends(get_current_user)):
    """The page creates tasks/leads through the normal Tasks/LeadSense APIs, then records what was created."""
    cid, uid = _ctx(user)
    await _own(cid, uid, user, sid)
    clip = lambda rows: [{"index": int(r.get("index", -1)), "id": str(r.get("task_id") or r.get("lead_id") or "")[:60]} for r in rows][:100]
    await raw_db()[SESSIONS].update_one(scoped(cid, {"id": sid}), {"$push": {
        "applied.tasks": {"$each": clip(body.tasks)}, "applied.leads": {"$each": clip(body.leads)},
        "applied.dismissed": {"$each": [str(x)[:20] for x in body.dismissed][:100]}}})
    return await _own(cid, uid, user, sid)


# ── fallback engine: Gemini transcribes a segment the free engine could not read ──
@router.post("/transcribe")
async def transcribe(audio: UploadFile = File(...), language: str = Form(""), user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    data = await audio.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(status_code=413, detail="Audio segment too large.")
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio.")
    v = await _vocab(cid, uid)
    text = await ai.transcribe_audio(data, audio.content_type or "audio/webm", language[:10], v["terms"])
    text = apply_vocab(text, v["replacements"])
    month = utcnow().strftime("%Y-%m")
    await raw_db()[USAGE].update_one(scoped(cid, {"month": month}), {"$inc": {"gemini_segments": 1, "gemini_bytes": len(data)}},
                                     upsert=True)
    return {"text": text, "engine": "gemini"}


# ── vocabulary & self-learning ───────────────────────────────────────────
class VocabIn(BaseModel):
    term: str = Field(min_length=1, max_length=80)
    heard_as: str = Field(default="", max_length=80)


@router.get("/vocab")
async def get_vocab(user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    return await _vocab(cid, uid)


@router.post("/vocab")
async def add_vocab(body: VocabIn, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    term, heard = clean(body.term, 80), clean(body.heard_as, 80)
    if await raw_db()[VOCAB].count_documents(scoped(cid, {"user_id": uid})) >= 1000:
        raise HTTPException(status_code=400, detail="Vocabulary limit (1,000) reached.")
    await raw_db()[VOCAB].update_one(scoped(cid, {"user_id": uid, "term": term, "heard_as": heard}),
                                     {"$inc": {"count": 1}, "$setOnInsert": {"id": new_id("mxv"), "created_at": iso(), "source": "manual"}},
                                     upsert=True)
    return await _vocab(cid, uid)


@router.delete("/vocab/{vid}")
async def del_vocab(vid: str, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    await raw_db()[VOCAB].delete_one(scoped(cid, {"user_id": uid, "id": vid}))
    return await _vocab(cid, uid)


@router.delete("/vocab")
async def reset_vocab(user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    await raw_db()[VOCAB].delete_many(scoped(cid, {"user_id": uid}))
    return await _vocab(cid, uid)


class LearnIn(BaseModel):
    before: str = Field(max_length=4000)
    after: str = Field(max_length=4000)


@router.post("/vocab/learn")
async def learn(body: LearnIn, user: User = Depends(get_current_user)):
    """Learn from a user's correction: same-length word diffs become 'heard as -> correct spelling' rules."""
    cid, uid = _ctx(user)
    prefs = await get_prefs(user)
    if not prefs.get("learn", True):
        return {"learned": 0}
    a, b = body.before.split(), body.after.split()
    pairs = []
    if len(a) == len(b):
        strip = lambda w: re.sub(r"^\W+|\W+$", "", w)
        pairs = [(strip(x), strip(y)) for x, y in zip(a, b) if strip(x) and strip(y) and strip(x).lower() != strip(y).lower()]
    learned = 0
    for heard, term in pairs[:20]:
        await raw_db()[VOCAB].update_one(scoped(cid, {"user_id": uid, "term": term, "heard_as": heard}),
                                         {"$inc": {"count": 1}, "$setOnInsert": {"id": new_id("mxv"), "created_at": iso(), "source": "learned"}},
                                         upsert=True)
        learned += 1
    return {"learned": learned}


# ── ask Meetrix ──────────────────────────────────────────────────────────
class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)


@router.post("/ask")
async def ask(body: AskIn, user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    words = {w.lower() for w in re.findall(r"\w{4,}", body.question)}
    docs = [_strip(d) async for d in raw_db()[SESSIONS].find(scoped(cid, {"owner_id": uid, "type": "meeting"})).sort("created_at", -1).limit(60)]

    def score(d):
        blob = " ".join([d.get("title", ""), d.get("transcript", ""), str((d.get("minutes") or {}))]).lower()
        return sum(blob.count(w) for w in words)

    ranked = [d for d in sorted(docs, key=score, reverse=True) if score(d) > 0][:6]
    sources = [{"id": d["id"], "title": d.get("title"), "date": d.get("created_at")} for d in ranked]
    context = "\n\n".join(f"[{d.get('title')} | {str(d.get('created_at'))[:10]}]\nMinutes: {d.get('minutes') or ''}\nTranscript: {str(d.get('transcript') or '')[:4000]}" for d in ranked)
    if not ranked:
        return {"answer": "I could not find this in your recorded meetings.", "sources": [], "engine": "none"}
    try:
        return {"answer": await ai.answer_question(body.question, context), "sources": sources, "engine": "gemini"}
    except HTTPException as exc:
        if exc.detail != "gemini_not_configured":
            raise
        return {"answer": "Meetrix AI is not set up yet, so here are the most relevant meetings: "
                + "; ".join(f"{s['title']} ({str(s['date'])[:10]})" for s in sources), "sources": sources, "engine": "search"}


# ── dashboard ────────────────────────────────────────────────────────────
@router.get("/dashboard")
async def dashboard(user: User = Depends(get_current_user)):
    cid, uid = _ctx(user)
    q = scoped(cid)
    if not is_admin(user):
        q["owner_id"] = uid
    docs = [_strip(d) async for d in raw_db()[SESSIONS].find(q, {"segments": 0, "transcript": 0}).sort("created_at", -1).limit(2000)]
    now = utcnow()
    month = now.strftime("%Y-%m")
    meetings = [d for d in docs if d.get("type") == "meeting"]
    this_month = [d for d in meetings if str(d.get("created_at", ""))[:7] == month]
    open_items = leads = items_total = items_taken = 0
    for d in meetings:
        m = d.get("minutes") or {}
        ap = d.get("applied") or {}
        acts, lds = m.get("action_items") or [], m.get("leads") or []
        done = {t.get("index") for t in ap.get("tasks", [])} | {int(x.split(":")[1]) for x in ap.get("dismissed", []) if x.startswith("task:") and x.split(":")[1].isdigit()}
        open_items += sum(1 for i in range(len(acts)) if i not in done)
        leads += len(ap.get("leads", []))
        items_total += len(acts) + len(lds)
        items_taken += len(ap.get("tasks", [])) + len(ap.get("leads", []))
    weeks = []
    for w in range(7, -1, -1):
        start = (now - timedelta(days=now.weekday() + 7 * w)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=7)
        weeks.append({"week": start.strftime("%d %b"), "count": sum(1 for d in meetings if start.isoformat() <= str(d.get("created_at", "")) < end.isoformat())})
    v = await _vocab(cid, uid)
    gem = sum(1 for d in docs if False)
    return {"meetings_this_month": len(this_month), "recorded_hours": round(sum(d.get("duration_sec", 0) for d in this_month) / 3600, 1),
            "open_action_items": open_items, "leads_captured": leads, "weekly": weeks,
            "learning": {"terms": len(v["terms"]), "corrections": sum(1 for r in v["items"] if r.get("source") == "learned"),
                         "accepted_pct": round(100 * items_taken / items_total) if items_total else None},
            "recent": [{"id": d["id"], "title": d.get("title"), "type": d.get("type"), "created_at": d.get("created_at"),
                        "duration_sec": d.get("duration_sec", 0), "tasks": len((d.get("applied") or {}).get("tasks", [])),
                        "leads": len((d.get("applied") or {}).get("leads", []))} for d in docs[:6]]}
