"""Documents Depot from an office computer's own folder (for example an SSD), with no Google Drive copy.

How it fits together:
  * On the office computer, someone picks the folder on the Taskosphere Agent's local page. The server never chooses or
    changes that folder; it only receives the list of files inside it (names, sizes, dates).
  * An Admin chooses that computer as the Depot's office computer, and per linked group picks the client's sub-folder.
  * A request is matched against the file list exactly as Drive files are, with the same lists and Admin-only rules.
  * Sending a file queues a fetch. The agent asks every 15 seconds, uploads only that file, and the server sends it to
    the WhatsApp group. If the computer (or the SSD) is off, the fetch waits and goes out when the computer is back;
    after LOCAL_FETCH_TTL it is given up and the request goes back to staff.

Agent routes live under /api/desktop/depot-share (the agent's own credential); screen routes under /api/documents-depot.

Only a computer connected to an Admin or Super Admin may share a folder. On every other computer the agent only tracks
activity: its folder list and uploads are refused, anything it shared before is removed, and it cannot be chosen as the
office computer. The check is made on every agent check-in (every 15 seconds), so a demoted Admin's computer stops at once.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import logging
import mimetypes
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend import documents_depot as depot
from backend.dependencies import db, get_current_user
from backend.desktop_agent import router as desktop_router
from backend.desktop_agent_control import _agent_of_own
from backend.models import User

logger = logging.getLogger(__name__)

ONLINE_WITHIN = timedelta(seconds=60)        # the agent asks every 15 seconds
REDELIVER_AFTER = timedelta(minutes=3)       # handed out but no answer: hand it out again
LOCAL_FETCH_TTL = timedelta(days=3)          # computer off for longer: give the request back to staff
MAX_INDEX_FILES = 20000                        # files in one request (the app sends big folders in parts)
TOTAL_INDEX_FILES = 20000                      # files kept for one computer (a small database fills up: 147,000 names took ~60 MB)
MAX_INDEX_FOLDERS = 30000
FOLDERS_SHOWN = 1000
MAX_FOLDER_DEPTH = 3                          # sub-folders offered as a client's folder


NOT_ADMIN = ("Only a computer connected to an Admin or Super Admin can share a folder for Documents Depot. "
             "On this computer the agent only tracks activity.")


class LocalUnavailable(Exception):
    def __init__(self, note: str):
        super().__init__(note)
        self.note = note


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_to_dt(v: Any) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def is_online(computer: Optional[dict]) -> bool:
    seen = _iso_to_dt((computer or {}).get("last_seen"))
    return bool(seen and _now() - seen <= ONLINE_WITHIN)


_INDEXED: set = set()


async def _ensure_indexes() -> None:
    """Lookups by computer and path (a firm's list can hold 150,000 files): once per firm's database per process."""
    try:
        from backend.tenant_runtime import authenticated_tenant_database_name
        key = authenticated_tenant_database_name() or "-"
    except Exception:
        key = "-"
    if key in _INDEXED:
        return
    try:
        await db.depot_local_files.create_index([("agent_id", 1), ("rel", 1)])
        await db.depot_local_files.create_index([("agent_id", 1), ("id", 1)])
        await db.depot_local_folders.create_index([("agent_id", 1), ("folder", 1)])
        _INDEXED.add(key)
    except Exception as exc:                       # never block the request on it
        logger.warning("depot local indexes: %s", exc)


def file_id_for(agent_id: str, rel: str) -> str:
    return "local:" + hashlib.sha1(f"{agent_id}\n{rel}".encode("utf-8")).hexdigest()[:32]


def _clean_rel(rel: str) -> Optional[str]:
    rel = str(rel or "").replace("\\", "/").strip()
    parts = rel.split("/")
    if not rel or len(rel) > 1000 or any(p in ("", ".", "..") or ":" in p or "\0" in p for p in parts):
        return None
    return "/".join(parts)


# ── the office computer ────────────────────────────────────────────────────

async def selected_computer() -> Optional[dict]:
    s = await db.depot_settings.find_one({"id": "local_source"}, {"_id": 0}) or {}
    if not s.get("agent_id"):
        return None
    return await db.depot_local_computers.find_one({"agent_id": s["agent_id"]}, {"_id": 0})


async def _source_or_raise() -> dict:
    comp = await selected_computer()
    if not comp:
        raise LocalUnavailable("no_local_source")
    if not comp.get("owner_is_admin"):
        raise LocalUnavailable("local_not_admin")
    if not comp.get("sharing"):
        raise LocalUnavailable("local_not_shared")
    return comp


def _shape(f: dict, folder: str) -> dict:
    inner = f["rel"][len(folder) + 1:]
    parts = inner.split("/")
    return {"id": f["id"], "name": f["name"], "mimeType": mimetypes.guess_type(f["name"])[0] or "application/octet-stream",
            "size": str(int(f.get("size") or 0)), "modifiedTime": f.get("mtime"), "path": parts[:-1], "rel": f["rel"]}


async def local_tree(link: dict) -> dict:
    """The files in this group's client sub-folder, shaped like the Drive tree so the same matching applies."""
    comp = await _source_or_raise()
    folder = (link.get("local_folder") or "").strip("/")
    if not folder:
        raise LocalUnavailable("no_local_folder")
    rows = await db.depot_local_files.find(
        {"agent_id": comp["agent_id"], "rel": {"$regex": "^" + re.escape(folder + "/")}}, {"_id": 0}).to_list(depot.MAX_FILES + 1)
    return {"files": [_shape(r, folder) for r in rows[: depot.MAX_FILES]], "capped": len(rows) > depot.MAX_FILES or bool(comp.get("capped")),
            "computer": comp}


async def local_meta(link: dict, file_id: str) -> Optional[dict]:
    """The file, only if it is in the office computer's list and inside this group's client sub-folder."""
    comp = await _source_or_raise()
    folder = (link.get("local_folder") or "").strip("/")
    if not folder:
        return None
    f = await db.depot_local_files.find_one({"id": file_id, "agent_id": comp["agent_id"]}, {"_id": 0})
    if not f or not f["rel"].startswith(folder + "/"):
        return None
    return _shape(f, folder)


# ── reading a file without sending it (Trademark Document) ────────────────

_READS: Dict[str, "asyncio.Future"] = {}           # fetch id → the reader waiting for the file; never stored


def expect_read(fetch_id: str) -> "asyncio.Future":
    _READS[fetch_id] = asyncio.get_running_loop().create_future()
    return _READS[fetch_id]


def forget_read(fetch_id: str) -> None:
    _READS.pop(fetch_id, None)


def _answer_read(fetch_id: str, data: Optional[bytes] = None, error: str = "") -> bool:
    waiting = _READS.get(fetch_id)
    if not waiting or waiting.done():
        return False
    if data is None:
        waiting.set_exception(RuntimeError(error or "The office computer could not send the file."))
    else:
        waiting.set_result(data)
    return True


# ── sending: queue a fetch, the agent uploads, then WhatsApp ───────────────

async def queue_fetch(req: dict, meta: dict, user, tier: str, session_id: str, max_bytes: int) -> dict:
    comp = await _source_or_raise()
    fetch = {"id": str(uuid.uuid4()), "request_id": req["id"], "agent_id": comp["agent_id"], "rel": meta["rel"], "name": meta["name"],
             "file_id": meta["id"], "max_bytes": max_bytes, "session_id": session_id, "jid": req["group_jid"], "tier": tier,
             "auto": user is None, "by_user_id": getattr(user, "id", None) if user else None,
             "by_name": (getattr(user, "full_name", None) or getattr(user, "email", None)) if user else "Automatic",
             "status": "waiting", "created_at": depot.now_iso()}
    claimed = await db.depot_requests.update_one(
        {"id": req["id"], "status": "pending", "$or": [{"fetching": None}, {"fetching": {"$exists": False}}]},
        {"$set": {"fetching": {"fetch_id": fetch["id"], "name": meta["name"], "tier": tier, "since": fetch["created_at"],
                               "by_name": fetch["by_name"]}, "note": None}})
    if not getattr(claimed, "modified_count", 0):
        raise HTTPException(409, "This file is already being fetched from the office computer.")
    await db.depot_local_fetches.insert_one(dict(fetch))
    await depot.audit("local_fetch_queued", req, user, file_id=meta["id"], file_name=meta["name"], tier=tier,
                      computer_online=is_online(comp))
    return {"status": "fetching", "handled_at": None, "computer_online": is_online(comp)}


async def _give_back(fetch: dict, note: str, error: str) -> None:
    if fetch.get("kind") == "read":                    # nobody is waiting any more: nothing to hand back to staff
        _answer_read(fetch["id"], error=error)
        await db.depot_local_fetches.delete_one({"id": fetch["id"]})
        return
    await db.depot_local_fetches.update_one({"id": fetch["id"]}, {"$set": {"status": "failed", "error": error[:300], "finished_at": depot.now_iso()}})
    await db.depot_requests.update_one({"id": fetch["request_id"], "fetching.fetch_id": fetch["id"]},
                                       {"$set": {"fetching": None, "note": note, "local_error": error[:200]}})
    req = await db.depot_requests.find_one({"id": fetch["request_id"]}, {"_id": 0})
    await depot.audit("local_fetch_failed", req, None, error=error[:200], file_name=fetch.get("name"))


async def cancel_fetch(request_id: str) -> None:
    """Called when staff ignore a request that is waiting for the office computer."""
    await db.depot_local_fetches.update_many({"request_id": request_id, "status": {"$in": ["waiting", "delivered"]}},
                                             {"$set": {"status": "cancelled", "finished_at": depot.now_iso()}})


async def expire_old_fetches() -> int:
    cutoff = (_now() - LOCAL_FETCH_TTL).isoformat()
    rows = await db.depot_local_fetches.find({"status": {"$in": ["waiting", "delivered"]}, "created_at": {"$lt": cutoff}}, {"_id": 0}).to_list(200)
    for f in rows:
        await _give_back(f, "computer_offline", "The office computer was not reachable for 3 days.")
    return len(rows)


# ── screen routes (/api/documents-depot) ───────────────────────────────────

def _computer_out(c: dict, selected: Optional[str]) -> dict:
    return {"agent_id": c["agent_id"], "machine_name": c.get("machine_name") or "", "user_name": c.get("user_name") or "",
            "folder_label": c.get("folder_label") or "", "sharing": bool(c.get("sharing")), "file_count": int(c.get("file_count") or 0),
            "capped": bool(c.get("capped")), "last_index_at": c.get("last_index_at"), "last_seen": c.get("last_seen"),
            "online": is_online(c), "selected": c["agent_id"] == selected, "owner_is_admin": bool(c.get("owner_is_admin"))}


@depot.router.get("/local")
async def get_local_source(current_user: User = Depends(get_current_user)):
    s = await db.depot_settings.find_one({"id": "local_source"}, {"_id": 0}) or {}
    # Only Admins' computers can share; a staff computer that once shared (before this rule) is not offered.
    rows = await db.depot_local_computers.find({"$or": [{"owner_is_admin": True}, {"agent_id": s.get("agent_id") or "-"}]}, {"_id": 0}).sort("last_seen", -1).to_list(100)
    waiting = await db.depot_local_fetches.count_documents({"status": {"$in": ["waiting", "delivered"]}})
    return {"computers": [_computer_out(r, s.get("agent_id")) for r in rows], "selected_agent_id": s.get("agent_id"),
            "waiting": waiting, "can_edit": depot.is_admin(current_user)}


class LocalSourceIn(BaseModel):
    agent_id: Optional[str] = None


@depot.router.put("/local")
async def set_local_source(body: LocalSourceIn, current_user: User = Depends(get_current_user)):
    if not depot.is_admin(current_user):
        raise HTTPException(403, "Only an Admin or Super Admin can choose the office computer.")
    if body.agent_id:
        comp = await db.depot_local_computers.find_one({"agent_id": body.agent_id}, {"_id": 0})
        if not comp or not comp.get("sharing"):
            raise HTTPException(404, "That computer is not sharing a folder. Share one on that computer first.")
        if not comp.get("owner_is_admin"):
            raise HTTPException(409, "That computer is connected to a staff member. Only an Admin's or Super Admin's computer can share a folder.")
    await db.depot_settings.update_one({"id": "local_source"}, {"$set": {"id": "local_source", "agent_id": body.agent_id or None,
                                                                         "updated_by": current_user.id, "updated_at": depot.now_iso()}}, upsert=True)
    await depot.audit("local_source_set", None, current_user, agent_id=body.agent_id)
    return {"ok": True, "selected_agent_id": body.agent_id or None}


@depot.router.get("/local/folders")
async def local_folders(q: str = Query("", max_length=80), current_user: User = Depends(get_current_user)):
    """Sub-folders of the shared folder, to choose a client's folder from."""
    try:
        comp = await _source_or_raise()
    except LocalUnavailable as exc:
        return {"items": [], "note": exc.note}
    dirs: Dict[str, int] = {}
    sent = await db.depot_local_folders.find({"agent_id": comp["agent_id"]}, {"_id": 0, "folder": 1, "files": 1}).to_list(MAX_INDEX_FOLDERS)
    if sent:                                          # the app sends every folder (newer versions), even past the file limit
        dirs = {d["folder"]: int(d.get("files") or 0) for d in sent}
    else:
        async for f in _iter_files(comp["agent_id"]):
            parts = f["rel"].split("/")[:-1]
            for depth in range(1, min(len(parts), MAX_FOLDER_DEPTH) + 1):
                key = "/".join(parts[:depth])
                dirs[key] = dirs.get(key, 0) + 1
    words = depot.norm(q).split()
    items = [{"folder": k, "files": v} for k, v in sorted(dirs.items(), key=lambda kv: kv[0].lower())
             if not words or all(w in depot.norm(k) for w in words)]
    return {"items": items[:FOLDERS_SHOWN], "total": len(items), "computer": _computer_out(comp, comp["agent_id"])}


async def _iter_files(agent_id: str):
    for f in await db.depot_local_files.find({"agent_id": agent_id}, {"_id": 0, "rel": 1}).to_list(TOTAL_INDEX_FILES):
        yield f


class GroupSourceIn(BaseModel):
    source: str = Field(pattern="^(drive|local)$")
    local_folder: Optional[str] = None


@depot.router.put("/groups/{group_id}/source")
async def set_group_source(group_id: str, body: GroupSourceIn, current_user: User = Depends(get_current_user)):
    depot._require_manage(current_user)
    g = await db.depot_groups.find_one({"id": group_id}, {"_id": 0})
    if not g:
        raise HTTPException(404, "Linked group not found.")
    upd: Dict[str, Any] = {"source": body.source, "updated_at": depot.now_iso()}
    if body.source == "local":
        folder = _clean_rel(body.local_folder or "")
        if not folder:
            raise HTTPException(400, "Choose this client's folder on the office computer.")
        comp = await selected_computer()
        if not comp or not comp.get("sharing") or not comp.get("owner_is_admin"):
            raise HTTPException(409, "Choose the office computer first (Settings > Office computer).")
        if not (await db.depot_local_folders.find_one({"agent_id": comp["agent_id"], "folder": folder}, {"_id": 0, "folder": 1})
                or await db.depot_local_files.find_one({"agent_id": comp["agent_id"], "rel": {"$regex": "^" + re.escape(folder + "/")}}, {"_id": 0, "id": 1})):
            raise HTTPException(404, "That folder is empty or not in the office computer's list.")
        upd["local_folder"] = folder
    await db.depot_groups.update_one({"id": group_id}, {"$set": upd})
    await depot.audit("group_source_set", {"group_jid": g["group_jid"], "client_id": g["client_id"]}, current_user,
                      source=body.source, local_folder=upd.get("local_folder"))
    return {"ok": True, "source": body.source, "local_folder": upd.get("local_folder", g.get("local_folder"))}


# ── agent routes (/api/desktop/depot-share) ────────────────────────────────

async def _this_computer(request: Request, current_user: User, agent_id: str) -> dict:
    """The computer making the call. Its own device credential is enough (it names the computer and its person), so a
    computer is known straight after it is connected or re-connected to someone else, before its first check-in."""
    auth = request.headers.get("authorization") or ""
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if token.startswith("tsa_"):
        from backend import desktop_agent_pairing as pairing

        dev = await pairing._raw_db()[pairing.DEVICES].find_one(
            {"token_hash": pairing._hash(token), "status": "active", "agent_id": agent_id, "user_id": str(current_user.id)},
            {"_id": 0, "agent_id": 1, "machine_name": 1})
        if dev:
            return dev
    return await _agent_of_own(db, current_user, agent_id)


async def _stop_sharing(agent_id: str) -> None:
    """A computer that may not share: forget its file list and give back anything waiting for it."""
    await db.depot_local_files.delete_many({"agent_id": agent_id})
    await db.depot_local_folders.delete_many({"agent_id": agent_id})
    await db.depot_local_computers.update_one({"agent_id": agent_id}, {"$set": {"sharing": False, "owner_is_admin": False, "file_count": 0}})
    for f in await db.depot_local_fetches.find({"agent_id": agent_id, "status": {"$in": ["waiting", "delivered"]}}, {"_id": 0}).to_list(200):
        await _give_back(f, "local_not_admin", NOT_ADMIN)


async def _touch(agent: dict, current_user: User, sharing: Optional[bool] = None) -> None:
    upd: Dict[str, Any] = {"agent_id": agent["agent_id"], "user_id": str(current_user.id), "last_seen": depot.now_iso(),
                           "owner_is_admin": True,
                           "machine_name": agent.get("machine_name") or agent.get("hostname") or "",
                           "user_name": getattr(current_user, "full_name", None) or getattr(current_user, "email", None) or ""}
    if sharing is not None:
        upd["sharing"] = sharing
    await db.depot_local_computers.update_one({"agent_id": agent["agent_id"]}, {"$set": upd}, upsert=True)


@desktop_router.get("/depot-share/poll")
async def agent_poll(request: Request, agent_id: str = Query(...), sharing: int = Query(0), current_user: User = Depends(get_current_user)):
    """The agent asks: is a file wanted? Also marks the computer as on."""
    agent = await _this_computer(request, current_user, agent_id)
    comp = await db.depot_local_computers.find_one({"agent_id": agent_id}, {"_id": 0})
    if not depot.is_admin(current_user):                 # a staff computer: activity tracking only
        if comp and (comp.get("sharing") or comp.get("owner_is_admin")):
            await _stop_sharing(agent_id)
        return {"success": True, "fetches": [], "share_allowed": False}
    if not comp and not sharing:
        return {"success": True, "fetches": [], "share_allowed": True}   # shares nothing: nothing to record
    await _touch(agent, current_user)
    redeliver = (_now() - REDELIVER_AFTER).isoformat()
    rows = await db.depot_local_fetches.find({"agent_id": agent_id, "$or": [
        {"status": "waiting"}, {"status": "delivered", "delivered_at": {"$lt": redeliver}}]}, {"_id": 0}).sort("created_at", 1).to_list(5)
    now = depot.now_iso()
    for r in rows:
        await db.depot_local_fetches.update_one({"id": r["id"]}, {"$set": {"status": "delivered", "delivered_at": now}})
    want_index = bool(sharing) and not (comp or {}).get("last_index_at")
    out = {"success": True, "fetches": [{"id": r["id"], "rel": r["rel"], "max_bytes": r["max_bytes"]} for r in rows], "want_index": want_index,
           "share_allowed": True}
    if await _is_media_computer(agent_id):
        out.update(await _media_work(agent_id, _company_of(current_user)))
    return out


# ── WhatsApp media kept on the office computer ─────────────────────────────
# The database is small (512 MB on the free plan) and WhatsApp photos and files took most of it. The office computer
# (the one chosen in Documents Depot) keeps them instead: it copies each file down, and only once it has confirmed an
# exact copy (same SHA-256) is the database's copy removed. Opening an older photo in OneNexa asks that computer to send
# it up again; that copy is kept for a day.
MEDIA_KIND = "wa_media"
MEDIA_CACHE_KIND = "wa_media_cache"
MEDIA_BATCH = 5
MEDIA_CACHE_DAYS = 1
MEDIA_CACHE_CAP = 40 * 1024 * 1024


def _company_of(user: User) -> Optional[str]:
    return str(getattr(user, "company_id", "") or "") or None


async def _is_media_computer(agent_id: str) -> bool:
    comp = await selected_computer()
    return bool(comp and comp.get("agent_id") == agent_id and comp.get("owner_is_admin"))


async def _media_work(agent_id: str, company_id: Optional[str]) -> dict:
    from backend import file_store
    try:
        out = [{"name": f["name"], "size": f["length"]}
               for f in await file_store.list_files(MEDIA_KIND, company_id=company_id, limit=MEDIA_BATCH, skip_meta={"avatar": True})]
    except Exception:
        logger.warning("WA media: could not list files to move", exc_info=True)
        out = []
    wanted = await db.wa_media_requests.find({"status": "waiting"}, {"_id": 0, "name": 1}).to_list(10)
    return {"media_out": out, "media_in": [w["name"] for w in wanted]}


async def _media_agent(request: Request, current_user: User, agent_id: str) -> None:
    await _this_computer(request, current_user, agent_id)
    if not depot.is_admin(current_user) or not await _is_media_computer(agent_id):
        raise HTTPException(403, "Only the office computer keeps WhatsApp files.")


def _media_name(name: str) -> str:
    if not re.fullmatch(r"[\w.\-]{1,200}", name or ""):
        raise HTTPException(404, "Not found")
    return name


@desktop_router.get("/depot-share/media/{name}")
async def agent_media_get(request: Request, name: str, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """The office computer copies a WhatsApp file down."""
    from fastapi.responses import Response
    from backend import file_store
    await _media_agent(request, current_user, agent_id)
    found = await file_store.get_file(_media_name(name), company_id=_company_of(current_user), kind=MEDIA_KIND)
    if not found:
        raise HTTPException(404, "Not found")
    data, meta = found
    return Response(content=data, media_type="application/octet-stream",
                    headers={"X-Sha256": hashlib.sha256(data).hexdigest(), "X-Content-Type": str(meta.get("content_type") or "")})


class MediaKeptIn(BaseModel):
    agent_id: str
    sha256: str = Field(min_length=64, max_length=64)


@desktop_router.post("/depot-share/media/{name}/kept")
async def agent_media_kept(request: Request, name: str, body: MediaKeptIn, current_user: User = Depends(get_current_user)):
    """The office computer has saved the file: if the copy is exact, remove the database's copy."""
    from backend import file_store
    await _media_agent(request, current_user, body.agent_id)
    company_id = _company_of(current_user)
    found = await file_store.get_file(_media_name(name), company_id=company_id, kind=MEDIA_KIND)
    if not found:
        return {"success": True, "removed": False}
    data, meta = found
    if hashlib.sha256(data).hexdigest() != body.sha256.lower():
        raise HTTPException(409, "The saved copy is not the same file. It stays in the database.")
    await db.whatsapp_hub_messages.update_many({"media_ref.name": name}, {"$set": {
        "media_ref.where": "computer", "media_ref.agent_id": body.agent_id, "media_ref.mime": meta.get("content_type"),
        "media_ref.size": len(data)}})
    await file_store.delete_files([name], company_id=company_id, kind=MEDIA_KIND)
    return {"success": True, "removed": True}


class MediaUploadIn(BaseModel):
    agent_id: str
    data_b64: str = Field(max_length=24 * 1024 * 1024)
    content_type: str = Field(default="application/octet-stream", max_length=120)


@desktop_router.post("/depot-share/media/{name}/upload")
async def agent_media_upload(request: Request, name: str, body: MediaUploadIn, current_user: User = Depends(get_current_user)):
    """The office computer sends up a file someone opened in OneNexa: kept for a day."""
    import base64
    from backend import file_store
    await _media_agent(request, current_user, body.agent_id)
    try:
        data = base64.b64decode(body.data_b64, validate=True)
    except Exception:
        raise HTTPException(400, "Not a file.")
    company_id = _company_of(current_user)
    await file_store.put_file(data, name=_media_name(name), content_type=body.content_type, company_id=company_id, kind=MEDIA_CACHE_KIND)
    await db.wa_media_requests.update_many({"name": name}, {"$set": {"status": "done", "done_at": depot.now_iso()}})
    try:
        await file_store.prune_files(MEDIA_CACHE_KIND, company_id=company_id, older_than=_now() - timedelta(days=MEDIA_CACHE_DAYS),
                                     max_total_bytes=MEDIA_CACHE_CAP)
    except Exception:
        pass
    return {"success": True}


class MediaMissingIn(BaseModel):
    agent_id: str


@desktop_router.post("/depot-share/media/{name}/missing")
async def agent_media_missing(request: Request, name: str, body: MediaMissingIn, current_user: User = Depends(get_current_user)):
    await _media_agent(request, current_user, body.agent_id)
    await db.wa_media_requests.update_many({"name": _media_name(name)}, {"$set": {"status": "missing", "done_at": depot.now_iso()}})
    return {"success": True}


async def media_from_computer(name: str, company_id: Optional[str], wait_seconds: float = 30.0) -> Optional[tuple]:
    """A WhatsApp file kept on the office computer: ask for it and wait (the computer checks every 15 seconds)."""
    import asyncio
    from backend import file_store
    found = await file_store.get_file(name, company_id=company_id, kind=MEDIA_CACHE_KIND)
    if found:
        return found
    msg = await db.whatsapp_hub_messages.find_one({"media_ref.name": name, "media_ref.where": "computer"}, {"_id": 0, "media_ref": 1})
    if not msg:
        return None
    await db.wa_media_requests.update_one({"name": name}, {"$set": {"name": name, "status": "waiting", "asked_at": depot.now_iso()}}, upsert=True)
    end = time.monotonic() + wait_seconds
    while time.monotonic() < end:
        await asyncio.sleep(1.5)
        found = await file_store.get_file(name, company_id=company_id, kind=MEDIA_CACHE_KIND)
        if found:
            return found
        req = await db.wa_media_requests.find_one({"name": name}, {"_id": 0, "status": 1})
        if req and req.get("status") == "missing":
            return None
    raise HTTPException(503, "This file is kept on the office computer, which did not answer. Make sure it is on, then try again.")


class IndexFile(BaseModel):
    rel: str = Field(max_length=1000)
    size: int = Field(ge=0)
    mtime: Optional[str] = Field(default=None, max_length=40)


class IndexFolder(BaseModel):
    rel: str = Field(max_length=1000)
    files: int = Field(default=0, ge=0)


class IndexIn(BaseModel):
    agent_id: str
    folder_label: str = Field(default="", max_length=400)
    files: List[IndexFile] = Field(default_factory=list, max_length=MAX_INDEX_FILES)
    capped: bool = False
    part: int = Field(default=0, ge=0, le=99)          # big folders come in parts: 0 first; the list is complete at parts-1
    parts: int = Field(default=1, ge=1, le=100)
    folders: List[IndexFolder] = Field(default_factory=list, max_length=MAX_INDEX_FOLDERS)   # with part 0


@desktop_router.post("/depot-share/index")
async def agent_index(request: Request, body: IndexIn, current_user: User = Depends(get_current_user)):
    """The agent sends the list of files in its shared folder (names only). An empty folder label = sharing stopped."""
    await _ensure_indexes()
    agent = await _this_computer(request, current_user, body.agent_id)
    sharing = bool(body.folder_label.strip())
    if not depot.is_admin(current_user):
        await _stop_sharing(body.agent_id)
        if sharing:
            raise HTTPException(403, NOT_ADMIN)
        return {"success": True, "files": 0, "sharing": False}
    rows, seen = [], set()
    for f in body.files if sharing else []:
        rel = _clean_rel(f.rel)
        if not rel or rel in seen:
            continue
        seen.add(rel)
        rows.append({"id": file_id_for(body.agent_id, rel), "agent_id": body.agent_id, "rel": rel, "name": rel.rsplit("/", 1)[-1],
                     "size": f.size, "mtime": f.mtime})
    first, last = body.part == 0, body.part >= body.parts - 1
    if first:
        await db.depot_local_files.delete_many({"agent_id": body.agent_id})
        await db.depot_local_folders.delete_many({"agent_id": body.agent_id})
        folders, fseen = [], set()
        for d in body.folders if sharing else []:
            rel = _clean_rel(d.rel)
            if rel and rel not in fseen and rel.count("/") < MAX_FOLDER_DEPTH:
                fseen.add(rel)
                folders.append({"agent_id": body.agent_id, "folder": rel, "files": d.files})
        for i in range(0, len(folders), 1000):
            await db.depot_local_folders.insert_many([dict(r) for r in folders[i:i + 1000]])
    else:
        have = await db.depot_local_files.count_documents({"agent_id": body.agent_id})
        rows = rows[: max(0, TOTAL_INDEX_FILES - have)]
    for i in range(0, len(rows), 1000):
        await db.depot_local_files.insert_many([dict(r) for r in rows[i:i + 1000]])
    await _touch(agent, current_user, sharing=sharing)
    upd = {"folder_label": body.folder_label.strip(), "capped": bool(body.capped), "last_index_at": depot.now_iso()}
    upd["file_count"] = await db.depot_local_files.count_documents({"agent_id": body.agent_id}) if body.parts > 1 else len(rows)
    await db.depot_local_computers.update_one({"agent_id": body.agent_id}, {"$set": upd})
    if not last:
        return {"success": True, "files": len(rows), "sharing": sharing, "part": body.part}
    if sharing:
        # The first computer to share becomes the office computer, so nobody has to choose it by hand.
        cur = await db.depot_settings.find_one({"id": "local_source"}, {"_id": 0}) or {}
        if not cur.get("agent_id"):
            await db.depot_settings.update_one({"id": "local_source"}, {"$set": {
                "id": "local_source", "agent_id": body.agent_id, "updated_by": current_user.id, "updated_at": depot.now_iso(), "auto": True}}, upsert=True)
    return {"success": True, "files": len(rows), "sharing": sharing}


class IndexChangesIn(BaseModel):
    agent_id: str
    folder_label: str = Field(default="", max_length=400)
    capped: bool = False
    upsert: List[IndexFile] = Field(default_factory=list, max_length=MAX_INDEX_FILES)
    remove: List[str] = Field(default_factory=list, max_length=MAX_INDEX_FILES)
    folders: Optional[List[IndexFolder]] = Field(default=None, max_length=MAX_INDEX_FOLDERS)
    expect_count: Optional[int] = None


@desktop_router.post("/depot-share/index-changes")
async def agent_index_changes(request: Request, body: IndexChangesIn, current_user: User = Depends(get_current_user)):
    """Only what changed in the shared folder since the whole list was sent, so a big folder isn't sent again for one
    new file. Answers want_index when the counts no longer agree: the app then sends the whole list once."""
    await _ensure_indexes()
    agent = await _this_computer(request, current_user, body.agent_id)
    if not depot.is_admin(current_user):
        await _stop_sharing(body.agent_id)
        raise HTTPException(403, NOT_ADMIN)
    comp = await db.depot_local_computers.find_one({"agent_id": body.agent_id}, {"_id": 0})
    if not comp or not comp.get("sharing") or (comp.get("folder_label") or "") != body.folder_label.strip():
        return {"success": True, "want_index": True}
    gone = {file_id_for(body.agent_id, r) for r in (_clean_rel(x) for x in body.remove) if r}
    rows, seen = [], set()
    for f in body.upsert:
        rel = _clean_rel(f.rel)
        if not rel or rel in seen:
            continue
        seen.add(rel)
        rows.append({"id": file_id_for(body.agent_id, rel), "agent_id": body.agent_id, "rel": rel, "name": rel.rsplit("/", 1)[-1],
                     "size": f.size, "mtime": f.mtime})
    ids = list(gone | {r["id"] for r in rows})
    for i in range(0, len(ids), 1000):
        await db.depot_local_files.delete_many({"agent_id": body.agent_id, "id": {"$in": ids[i:i + 1000]}})
    have = await db.depot_local_files.count_documents({"agent_id": body.agent_id})
    rows = rows[: max(0, TOTAL_INDEX_FILES - have)]
    for i in range(0, len(rows), 1000):
        await db.depot_local_files.insert_many([dict(r) for r in rows[i:i + 1000]])
    if body.folders is not None:
        await db.depot_local_folders.delete_many({"agent_id": body.agent_id})
        folders, fseen = [], set()
        for d in body.folders:
            rel = _clean_rel(d.rel)
            if rel and rel not in fseen and rel.count("/") < MAX_FOLDER_DEPTH:
                fseen.add(rel)
                folders.append({"agent_id": body.agent_id, "folder": rel, "files": d.files})
        for i in range(0, len(folders), 1000):
            await db.depot_local_folders.insert_many([dict(r) for r in folders[i:i + 1000]])
    await _touch(agent, current_user, sharing=True)
    count = await db.depot_local_files.count_documents({"agent_id": body.agent_id})
    await db.depot_local_computers.update_one({"agent_id": body.agent_id}, {"$set": {
        "file_count": count, "capped": bool(body.capped), "last_index_at": depot.now_iso()}})
    want = body.expect_count is not None and min(body.expect_count, TOTAL_INDEX_FILES) != count
    return {"success": True, "files": count, "changed": len(rows), "removed": len(gone), "want_index": want}


class UploadIn(BaseModel):
    agent_id: str
    name: str = Field(default="", max_length=300)
    data_b64: str


@desktop_router.post("/depot-share/upload/{fetch_id}")
async def agent_upload(request: Request, fetch_id: str, body: UploadIn, current_user: User = Depends(get_current_user)):
    """The agent uploads the one file that was asked for; the server sends it to the group straight away."""
    await _this_computer(request, current_user, body.agent_id)
    if not depot.is_admin(current_user):
        await _stop_sharing(body.agent_id)
        raise HTTPException(403, NOT_ADMIN)
    fetch = await db.depot_local_fetches.find_one({"id": fetch_id, "agent_id": body.agent_id}, {"_id": 0})
    if not fetch or fetch.get("status") not in ("waiting", "delivered"):
        return {"success": False, "message": "This file is no longer wanted."}
    if len(body.data_b64) > (int(fetch["max_bytes"]) * 4) // 3 + 16:
        await _give_back(fetch, "local_failed", "The file is bigger than the WhatsApp limit.")
        raise HTTPException(413, "The file is bigger than the WhatsApp limit.")
    try:
        data = base64.b64decode(body.data_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "The file did not arrive in one piece.")
    claimed = await db.depot_local_fetches.update_one({"id": fetch_id, "status": {"$in": ["waiting", "delivered"]}},
                                                      {"$set": {"status": "sending"}})
    if not getattr(claimed, "modified_count", 0):
        return {"success": False, "message": "This file is no longer wanted."}
    if fetch.get("kind") == "read":
        wanted = _answer_read(fetch_id, data)
        await db.depot_local_fetches.delete_one({"id": fetch_id})
        return {"success": True} if wanted else {"success": False, "message": "This file is no longer wanted."}
    req = await db.depot_requests.find_one({"id": fetch["request_id"]}, {"_id": 0})
    if not req or req.get("status") != "pending" or (req.get("fetching") or {}).get("fetch_id") != fetch_id:
        await db.depot_local_fetches.update_one({"id": fetch_id}, {"$set": {"status": "cancelled", "finished_at": depot.now_iso()}})
        return {"success": False, "message": "The request was handled another way."}
    fname = fetch["name"]
    mime = mimetypes.guess_type(fname)[0] or "application/octet-stream"
    try:
        await depot._send_media(fetch["session_id"], fetch["jid"], data, mime, fname, f"As requested: {fname}")
    except Exception as exc:
        detail = getattr(exc, "detail", None) or str(exc)
        await _give_back(fetch, "local_failed", f"WhatsApp could not send it: {detail}")
        return {"success": False, "message": "WhatsApp could not send the file."}
    done = {"status": "auto_sent" if fetch.get("auto") else "sent", "fetching": None,
            "sent_file": {"id": fetch["file_id"], "name": fname, "tier": fetch["tier"], "source": "local"},
            "handled_at": depot.now_iso(), "handled_by": fetch.get("by_user_id"), "handled_by_name": fetch.get("by_name")}
    await db.depot_requests.update_one({"id": req["id"]}, {"$set": done})
    await db.depot_local_fetches.update_one({"id": fetch_id}, {"$set": {"status": "done", "finished_at": depot.now_iso(), "bytes": len(data)}})
    await depot.audit("auto_sent" if fetch.get("auto") else "sent", req, None, file_id=fetch["file_id"], file_name=fname,
                      tier=fetch["tier"], source="local", sent_for=fetch.get("by_name"))
    return {"success": True}


class FailIn(BaseModel):
    agent_id: str
    message: str = Field(default="", max_length=300)


@desktop_router.post("/depot-share/fail/{fetch_id}")
async def agent_fail(request: Request, fetch_id: str, body: FailIn, current_user: User = Depends(get_current_user)):
    """The agent could not send the file (moved, deleted, drive unplugged): the request goes back to staff."""
    await _this_computer(request, current_user, body.agent_id)
    fetch = await db.depot_local_fetches.find_one({"id": fetch_id, "agent_id": body.agent_id}, {"_id": 0})
    if not fetch or fetch.get("status") not in ("waiting", "delivered"):
        return {"success": True}
    await _give_back(fetch, "local_failed", body.message or "The office computer could not send the file.")
    return {"success": True}
