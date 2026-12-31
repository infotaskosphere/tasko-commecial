"""Trademark Document → "Fill from documents": the routes.

Uploaded papers and files picked from the client's Documents Depot folder are read on this server, in a process of
their own, and dropped. Nothing is written to the database except the passing request for a file from the office
computer, which is removed as soon as it is answered. The reading itself is in trademark_papers.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import pickle
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from backend import documents_depot as depot
from backend import documents_depot_local as local
from backend import server_memory
from backend.dependencies import db, get_current_user
from backend.governance_core import has_page_access
from backend.models import User
from backend.tm_documents import _need

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trademark-sphere/documents/papers", tags=["Trademark Documents"])

ALLOWED = (".pdf", ".jpg", ".jpeg", ".png")
MAX_FILES = 12
MAX_FILE = 15 * 1024 * 1024
MAX_ALL = 40 * 1024 * 1024
LIST_SHOWN = 200
KEEP_SECONDS = 1800
MAX_JOBS = 20
READ_LIMIT = 12 * 60                    # all the files of one reading
OFFICE_WAIT = 120                       # the office computer asks for work every 15 seconds, five files at a time
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trademark_papers_worker.py")
BUSY = "The server was busy just now, so this file was not read. Add it again in a few minutes."
JOBS: Dict[str, Dict[str, Any]] = {}
_RUNNING: set = set()


# ── the client's folder in Documents Depot ───────────────────────────────────

async def _client(client_id: str, user: User) -> None:
    """The person must be allowed to see this client (the same rule as the client search) and Documents Depot."""
    from backend.server_modules.routes import client_management as clients

    if not has_page_access(user, "records", "can_view_documents_depot"):
        raise HTTPException(403, "You don't have access to Documents Depot, so its files cannot be picked here.")
    clients.assert_module_permission(user, "clients", "view")
    team = await clients.get_team_user_ids(user.id) if user.role == "manager" else None
    allowed = clients._build_clients_access_query(user, clients.get_user_permissions(user), team)
    if not await db.clients.find_one({"$and": [{"id": client_id}, allowed or {}]}, {"_id": 0, "id": 1}):
        raise HTTPException(404, "Client not found")


async def _folder(client_id: str) -> Dict[str, Any]:
    """{source, link, root, files, note} of the folder linked to this client."""
    links = await db.depot_groups.find({"client_id": client_id}, {"_id": 0}).to_list(20)
    notes = []
    for link in sorted(links, key=lambda x: x.get("source") != "local"):
        if link.get("source") == "local":
            try:
                tree = await local.local_tree(link)
            except local.LocalUnavailable as exc:
                notes.append("The office computer's folder is not set up: open Documents Depot to check it."
                             if exc.note != "no_local_folder" else "No folder is chosen for this client in Documents Depot.")
                continue
            online = local.is_online(tree["computer"])
            return {"source": "local", "link": link, "files": tree["files"], "online": online,
                    "note": "" if online else "The office computer is off. Turn it on to read files from this folder."}
    client = await db.clients.find_one({"id": client_id}, {"_id": 0, "drive_folder_id": 1})
    root = (client or {}).get("drive_folder_id")
    if root:
        try:
            tree = await depot.get_tree(root)
        except Exception:
            return {"source": "drive", "files": [], "note": "The Google Drive folder could not be opened just now."}
        return {"source": "drive", "root": root, "files": tree["files"], "note": ""}
    return {"source": "", "files": [], "note": notes[0] if notes else
            "No folder is linked to this client. Link one in Documents Depot first."}


async def _marked(client_id: str, files: List[dict], user: User) -> List[Dict[str, Any]]:
    """The files this reader can use. The Depot's admin-only rule applies here too."""
    rules = await depot.load_rules()
    hidden = await depot.hidden_ids_for(client_id)
    admin = depot.is_admin(user)
    out = []
    for f in files:
        if not str(f.get("name", "")).lower().endswith(ALLOWED):
            continue
        tier, _ = depot.file_tier(f, rules, hidden)
        size = int(f["size"]) if str(f.get("size") or "").isdigit() else 0
        if tier == "admin" and not admin:
            continue
        out.append({"id": f["id"], "name": f["name"], "folder": "/".join(f.get("path") or []), "size": size,
                    "too_big": size > MAX_FILE, "modified": f.get("modifiedTime")})
    return sorted(out, key=lambda x: str(x["modified"] or ""), reverse=True)


@router.get("/client-files")
async def client_files(client_id: str = Query(..., max_length=80), q: str = Query("", max_length=80),
                       user: User = Depends(get_current_user)):
    _need(user, "view")
    await _client(client_id, user)
    folder = await _folder(client_id)
    files = await _marked(client_id, folder["files"], user)
    words = depot.norm(q).split()
    if words:
        files = [f for f in files if all(w in depot.norm(f["folder"] + " " + f["name"]) for w in words)]
    return {"files": files[:LIST_SHOWN], "total": len(files), "note": folder["note"], "source": folder["source"]}


async def _from_office(meta: dict, user: User) -> bytes:
    """One file from the office computer, held only in memory."""
    comp = await local._source_or_raise()
    fetch = {"id": str(uuid.uuid4()), "kind": "read", "request_id": None, "agent_id": comp["agent_id"], "rel": meta["rel"],
             "name": meta["name"], "file_id": meta["id"], "max_bytes": MAX_FILE, "status": "waiting",
             "created_at": depot.now_iso(), "by_user_id": user.id}
    waiting = local.expect_read(fetch["id"])
    await db.depot_local_fetches.insert_one(dict(fetch))
    try:
        return await asyncio.wait_for(waiting, OFFICE_WAIT)
    except asyncio.TimeoutError:
        raise RuntimeError("The office computer did not answer. Make sure it is on, then try again.")
    finally:
        local.forget_read(fetch["id"])
        await db.depot_local_fetches.delete_one({"id": fetch["id"]})


async def _picked(job: Dict[str, Any], client_id: str, ids: List[str], user: User) -> List[tuple]:
    folder = await _folder(client_id)
    allowed = {f["id"]: f for f in await _marked(client_id, folder["files"], user)}
    out: List[tuple] = []
    chosen = [i for i in ids if i in allowed]
    for number, file_id in enumerate(chosen, 1):
        name = allowed[file_id]["name"]
        job["progress"] = f"Fetching file {number} of {len(chosen)} from the client's folder"
        try:
            if allowed[file_id]["too_big"]:
                raise RuntimeError("It is larger than 15 MB.")
            if folder["source"] == "local":
                if not folder.get("online"):
                    raise RuntimeError("The office computer is off.")
                meta = await local.local_meta(folder["link"], file_id)
                if not meta:
                    raise RuntimeError("It is no longer in the folder.")
                out.append((name, await _from_office(meta, user)))
            else:
                data, _, _ = await asyncio.to_thread(depot._download_sync, file_id, folder["root"], MAX_FILE)
                out.append((name, data))
        except RuntimeError as exc:
            job["missed"].append({"file": name, "kind": "", "note": str(exc)})
        except Exception:
            logger.warning("trademark papers: a file from the client folder could not be fetched", exc_info=True)
            job["missed"].append({"file": name, "kind": "", "note": "It could not be fetched from the client's folder."})
    return out


# ── reading ──────────────────────────────────────────────────────────────────

def _read(job: Dict[str, Any], files: List[tuple]) -> Dict[str, Any]:
    """One file after the other, each in a process of its own, so that no two are ever in memory together. A file
    that cannot be read now is said so by name; the others still give their details."""
    from backend import trademark_papers
    until, results, busy = time.monotonic() + READ_LIMIT, [], 0
    for number, (name, raw) in enumerate(files, 1):
        job["progress"] = f"Reading {number} of {len(files)}: {name}" if len(files) > 1 else f"Reading {name}"
        try:
            try:
                results.append(_read_one(name, raw, until))
            except server_memory.ShortOfMemory:                 # once more, when the others have finished
                server_memory.give_back()
                if not server_memory.room_for(server_memory.READING_MB, 60):
                    raise
                results.append(_read_one(name, raw, until))
        except server_memory.ShortOfMemory:
            busy += 1
            results.append((None, {"file": name, "kind": "", "note": BUSY}))
        except Exception:
            logger.exception("trademark papers: one file could not be read")
            results.append((None, {"file": name, "kind": "", "note": "It could not be read. Is it password-protected or damaged?"}))
    if files and busy == len(files):
        raise server_memory.ShortOfMemory()
    return trademark_papers.together(results)


def _read_one(name: str, raw: bytes, until: float) -> tuple:
    """In a process of its own: OCR is slow, and its memory is freed when it ends."""
    with tempfile.TemporaryDirectory(prefix="tm-read-") as folder:          # removed with the files afterwards
        with open(os.path.join(folder, "in.pkl"), "wb") as fh:
            pickle.dump((name, raw), fh)
        errors = os.path.join(folder, "errors.txt")
        with open(errors, "wb") as log:
            child = subprocess.Popen([sys.executable, WORKER, folder], stderr=log,
                                     env={**os.environ, "OMP_THREAD_LIMIT": "1", "MALLOC_ARENA_MAX": "2"})
            with server_memory.watch(child.pid) as guard:
                try:
                    child.wait(max(10, until - time.monotonic()))
                finally:
                    if child.poll() is None:
                        server_memory.stop(child.pid)
                        child.wait()
        if guard.short or child.returncode == -9:
            raise server_memory.ShortOfMemory()
        if child.returncode != 0:
            with open(errors, "rb") as fh:
                tail = fh.read()[-2000:].decode("utf-8", "replace")
            raise RuntimeError(f"reading stopped with code {child.returncode}: {tail}")
        with open(os.path.join(folder, "out.pkl"), "rb") as fh:               # written by our own worker
            return pickle.load(fh)


async def _run(job_id: str, uploads: List[tuple], client_id: str, ids: List[str], user: User) -> None:
    from backend.roc_reader import _ONE_AT_A_TIME          # one OCR at a time on the server, shared with ROC Sphere

    job = JOBS.get(job_id)
    if not job:
        return
    try:
        files = list(uploads)
        if ids:
            files += await _picked(job, client_id, ids, user)
        if sum(len(raw) for _, raw in files) > MAX_ALL:
            job.update(status="failed", error="The files come to more than 40 MB together. Read fewer at a time.")
            return
        result: Dict[str, Any] = {"fields": [], "files": [], "oldest": None}
        if files:
            job["progress"] = "Waiting to start reading"
            async with _ONE_AT_A_TIME:
                if not await asyncio.to_thread(server_memory.room_for, server_memory.READING_MB, 90):
                    raise server_memory.ShortOfMemory()
                result = await asyncio.to_thread(_read, job, files)
        result["files"] = result["files"] + job["missed"]
        job.update(status="done", progress="", result=result)
    except server_memory.ShortOfMemory as exc:
        logger.warning("trademark papers: a reading was stopped, the server is short of memory")
        job.update(status="failed", progress="", error=str(exc))
    except Exception:
        logger.exception("trademark papers: a reading failed")
        job.update(status="failed", progress="",
                   error="The documents could not be read. Check that they open and are not password-protected.")


def _forget_old() -> None:
    for key in [k for k, j in JOBS.items() if time.time() - j["at"] > KEEP_SECONDS]:
        JOBS.pop(key, None)
    for key in sorted(JOBS, key=lambda k: JOBS[k]["at"])[:max(0, len(JOBS) - MAX_JOBS + 1)]:
        JOBS.pop(key, None)


@router.post("/read")
async def read(files: Optional[List[UploadFile]] = File(None), client_id: str = Form(""), picked: str = Form("[]"),
               user: User = Depends(get_current_user)):
    _need(user, "view")
    try:
        ids = list(dict.fromkeys(str(x)[:120] for x in json.loads(picked)))
    except (ValueError, TypeError):
        ids = []
    if len(files or []) + len(ids) > MAX_FILES:
        raise HTTPException(400, f"Read at most {MAX_FILES} files at a time.")
    if ids:
        await _client(client_id, user)
    uploads: List[tuple] = []
    total = 0
    for upload in files or []:
        name = upload.filename or "document"
        if not name.lower().endswith(ALLOWED):
            raise HTTPException(400, f"{name}: use PDF, JPG or PNG.")
        raw = await upload.read(MAX_FILE + 1)
        total += len(raw)
        if not raw or len(raw) > MAX_FILE:
            raise HTTPException(400, f"{name}: the file is empty or larger than 15 MB.")
        if total > MAX_ALL:
            raise HTTPException(400, "The files come to more than 40 MB together. Read fewer at a time.")
        uploads.append((name, raw))
    if not uploads and not ids:
        raise HTTPException(400, "Choose at least one document.")
    _forget_old()
    mine = [j for j in JOBS.values() if j["user"] == user.id and j["status"] == "reading"]
    if len(mine) >= 2:
        raise HTTPException(429, "Your earlier documents are still being read. Wait for them to finish.")
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"at": time.time(), "user": user.id, "status": "reading", "progress": "Waiting to start", "missed": []}
    task = asyncio.create_task(_run(job_id, uploads, client_id, ids, user))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)
    return {"job_id": job_id}


@router.get("/read/{job_id}")
async def reading(job_id: str, user: User = Depends(get_current_user)):
    _need(user, "view")
    job = JOBS.get(job_id)
    if not job or job["user"] != user.id:
        raise HTTPException(404, "This reading has expired. Press Read documents again.")
    return {k: job[k] for k in ("status", "progress", "result", "error") if k in job}
