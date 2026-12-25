"""WhatsApp chat history kept on the office computer.

The database is small (512 MB on the Atlas free plan) and WhatsApp messages only ever grow. Messages older than
7 days move to the office computer (the one chosen in Documents Depot, the same one that keeps WhatsApp photos):

1. The computer asks for a batch of old messages (`GET /desktop/wa-archive/batch`) and appends them to its own files.
2. It reads its files back and reports the messages it has really kept (`POST /desktop/wa-archive/kept`). Only those
   are removed from the database, and only if they are still old, not starred, and their photo or file is no longer in
   the database. Each chat keeps a small note that older messages are on the computer.
3. Scrolling up past the database's oldest message in a chat asks the computer for the older ones
   (`older_from_computer`, used by the WhatsApp Hub's chat view). The computer checks for such asks every few seconds.
4. Deleting a chat in OneNexa also deletes the computer's copy.

Self-contained: it can later run inside the desktop software unchanged. The computer side is
`dsc-agent/modules/waArchive.js`.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.desktop_agent import router as desktop_router
from backend.models import User

logger = logging.getLogger(__name__)

KEEP_DAYS = 7                  # the last 7 days stay in the database
BATCH = 300
ANSWER_CAP = 500
REQUEST_KEEP = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _cutoff() -> datetime:
    return _now() - timedelta(days=KEEP_DAYS)


def _plain(v: Any) -> Any:
    """A stored message as plain JSON (ObjectIds and dates as text)."""
    from bson import ObjectId
    if isinstance(v, ObjectId):
        return str(v)
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _stored(m: dict) -> Optional[dict]:
    """A message back from the computer, shaped as the database holds it."""
    from bson import ObjectId
    try:
        out = dict(m)
        out["_id"] = ObjectId(str(m.get("_id")))
        ts = m.get("timestamp")
        if isinstance(ts, str):
            out["timestamp"] = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return out
    except Exception:
        return None


def _movable() -> dict:
    """Messages that may go to the computer: old, not starred, photo or file already off the database."""
    return {
        "timestamp": {"$lt": _cutoff()},
        "starred": {"$ne": True},
        "$or": [{"media_ref": {"$exists": False}}, {"media_ref": None}, {"media_ref.where": "computer"}],
    }


async def _office_computer(request: Request, current_user: User, agent_id: str) -> None:
    from backend import documents_depot_local as local
    await local._media_agent(request, current_user, agent_id)


# Every computer's desktop app asks these two, every few seconds. An error made it ask again at once; a plain "no"
# makes it wait (dsc-agent/modules/waArchive.js).
NOT_OFFICE = {"success": False, "detail": "Only the office computer keeps WhatsApp files."}


async def _is_office_computer(request: Request, current_user: User, agent_id: str) -> bool:
    try:
        await _office_computer(request, current_user, agent_id)
    except HTTPException as e:
        if e.status_code != 403:
            raise
        return False
    return True


# ── The office computer's side ───────────────────────────────────────────────

@desktop_router.get("/wa-archive/batch")
async def archive_batch(request: Request, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """The oldest messages that can move to the computer, oldest first."""
    if not await _is_office_computer(request, current_user, agent_id):
        return NOT_OFFICE
    rows = await db.whatsapp_hub_messages.find(_movable()).sort("timestamp", 1).limit(BATCH).to_list(BATCH)
    return {"success": True, "messages": [_plain(r) for r in rows], "keep_days": KEEP_DAYS}


class KeptIn(BaseModel):
    agent_id: str
    ids: List[str] = Field(default_factory=list, max_length=BATCH)


@desktop_router.post("/wa-archive/kept")
async def archive_kept(request: Request, body: KeptIn, current_user: User = Depends(get_current_user)):
    """The computer has read these messages back from its own files: remove them from the database."""
    from bson import ObjectId
    await _office_computer(request, current_user, body.agent_id)
    try:
        ids = [ObjectId(i) for i in body.ids]
    except Exception:
        raise HTTPException(400, "Not message ids.")
    if not ids:
        return {"success": True, "removed": 0}
    rows = await db.whatsapp_hub_messages.find({"_id": {"$in": ids}, **_movable()}, {"_id": 1, "jid": 1, "timestamp": 1}).to_list(len(ids))
    by_chat: dict = {}
    for r in rows:
        c = by_chat.setdefault(r["jid"], {"n": 0, "newest": r["timestamp"], "oldest": r["timestamp"]})
        c["n"] += 1
        c["newest"] = max(c["newest"], r["timestamp"])
        c["oldest"] = min(c["oldest"], r["timestamp"])
    for jid, c in by_chat.items():                    # note first, so a chat never loses track of its older messages
        await db.wa_chat_archive.update_one({"jid": jid}, {
            "$inc": {"count": c["n"]}, "$max": {"newest": c["newest"]}, "$min": {"oldest": c["oldest"]},
            "$set": {"agent_id": body.agent_id, "updated_at": _now()}}, upsert=True)
    res = await db.whatsapp_hub_messages.delete_many({"_id": {"$in": [r["_id"] for r in rows]}})
    return {"success": True, "removed": res.deleted_count}


@desktop_router.get("/wa-archive/work")
async def archive_work(request: Request, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """Asks waiting for the computer: older messages someone scrolled up to, chats deleted in OneNexa."""
    if not await _is_office_computer(request, current_user, agent_id):
        return NOT_OFFICE
    asks = await db.wa_chat_requests.find({"status": "waiting"}, {"_id": 0, "id": 1, "jid": 1, "before": 1, "limit": 1}).to_list(10)
    forget = await db.wa_chat_forget.find({}, {"_id": 0, "jid": 1}).to_list(50)
    return {"success": True, "asks": asks, "forget": [f["jid"] for f in forget]}


class AnswerIn(BaseModel):
    agent_id: str
    messages: List[dict] = Field(default_factory=list, max_length=ANSWER_CAP)
    more: bool = False


@desktop_router.post("/wa-archive/asks/{ask_id}/answer")
async def archive_answer(request: Request, ask_id: str, body: AnswerIn, current_user: User = Depends(get_current_user)):
    await _office_computer(request, current_user, body.agent_id)
    ask = await db.wa_chat_requests.find_one({"id": ask_id}, {"_id": 0, "jid": 1})
    if not ask:
        return {"success": True}
    msgs = [m for m in body.messages if isinstance(m, dict) and m.get("jid") == ask["jid"]]
    await db.wa_chat_requests.update_one({"id": ask_id}, {"$set": {"status": "done", "messages": msgs, "more": body.more, "done_at": _now()}})
    return {"success": True}


class ForgotIn(BaseModel):
    agent_id: str
    jids: List[str] = Field(default_factory=list, max_length=50)


@desktop_router.post("/wa-archive/forgot")
async def archive_forgot(request: Request, body: ForgotIn, current_user: User = Depends(get_current_user)):
    await _office_computer(request, current_user, body.agent_id)
    if body.jids:
        await db.wa_chat_forget.delete_many({"jid": {"$in": body.jids}})
    return {"success": True}


# ── Used by the WhatsApp Hub ─────────────────────────────────────────────────

async def has_older(jid: str) -> bool:
    try:
        return bool(await db.wa_chat_archive.find_one({"jid": jid, "count": {"$gt": 0}}, {"_id": 1}))
    except Exception:
        return False


async def older_from_computer(jid: str, before: Optional[str], limit: int, wait_seconds: float = 25.0) -> tuple:
    """Older messages of a chat from the office computer: (messages as stored, more_left). Raises 503 if it is off."""
    ask_id = uuid.uuid4().hex
    await db.wa_chat_requests.delete_many({"created_at": {"$lt": _now() - REQUEST_KEEP}})
    await db.wa_chat_requests.insert_one({"id": ask_id, "jid": jid, "before": before or None, "limit": max(1, min(limit, ANSWER_CAP)),
                                          "status": "waiting", "created_at": _now()})
    end = time.monotonic() + wait_seconds
    try:
        while time.monotonic() < end:
            await asyncio.sleep(1.5)
            row = await db.wa_chat_requests.find_one({"id": ask_id, "status": "done"}, {"_id": 0})
            if row:
                msgs = [s for s in (_stored(m) for m in row.get("messages") or []) if s]
                msgs.sort(key=lambda m: m["_id"])
                return msgs, bool(row.get("more"))
    finally:
        await db.wa_chat_requests.delete_one({"id": ask_id})
    raise HTTPException(503, "Older messages of this chat are kept on the office computer, which did not answer. "
                             "Make sure it is on, then try again.")


async def forget_chat(jid: str) -> None:
    """A chat deleted in OneNexa: the computer deletes its copy too."""
    if await has_older(jid):
        await db.wa_chat_forget.update_one({"jid": jid}, {"$set": {"jid": jid, "asked_at": _now()}}, upsert=True)
        await db.wa_chat_archive.delete_one({"jid": jid})
