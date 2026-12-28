"""Nightly backup, saved on the super admin's computer (the computer side is `dsc-agent/modules/nightlyBackup.js`).

The server builds the same encrypted .onx file as the Backup & Restore page, hands it to the computer and throws its
own copy away: nothing is added to the database. The backup password stays on that computer; it arrives with each
request, is used to encrypt the file and is never stored here. The one thing kept is a short note of the last backup
saved, one per firm, so the Backup & Restore page can show it from anywhere.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import backup_restore
from backend.dependencies import db, get_current_user
from backend.desktop_agent import router as desktop_router
from backend.models import User

logger = logging.getLogger("desktop_backup")

# A computer that is not the super admin's is told so plainly; it then stops asking for a while.
NOT_SUPER_ADMIN = {"success": False, "detail": "The nightly backup is saved on the super admin's computer only."}
KEEP_SECONDS = 60 * 60          # a built file not collected within an hour is deleted

_JOBS: Dict[str, Dict[str, Any]] = {}
_TASKS: set = set()
_ONE_AT_A_TIME = asyncio.Semaphore(1)       # building a backup is heavy; several firms take turns


async def _computer(request: Request, current_user: User, agent_id: str) -> dict | None:
    """This computer's record when it is the super admin's, else None."""
    from backend import documents_depot_local as local
    from backend.desktop_agent_setup import role_kind

    computer = await local._this_computer(request, current_user, agent_id)
    if role_kind(current_user) != "super_admin" or not backup_restore._is_super_admin_or_owner(current_user):
        return None
    return computer or {"agent_id": agent_id}


def _drop(job_id: str) -> None:
    job = _JOBS.pop(job_id, None)
    if job and job.get("path"):
        try:
            os.unlink(job["path"])
        except FileNotFoundError:
            pass


def _sweep() -> None:
    now = time.time()
    for job_id in [i for i, j in _JOBS.items() if j["phase"] != "running" and now - j["at"] > KEEP_SECONDS]:
        _drop(job_id)


def _own(job_id: str, current_user: User, agent_id: str) -> Dict[str, Any]:
    job = _JOBS.get(job_id)
    if not job or job["user_id"] != str(current_user.id) or job["agent_id"] != agent_id:
        raise HTTPException(404, "That backup is no longer waiting on the server.")
    return job


async def _build(job_id: str, user: User, password: str) -> None:
    job = _JOBS[job_id]
    try:
        async with _ONE_AT_A_TIME:
            path, manifest = await backup_restore._build_archive(user, password, None)
        job.update(
            phase="ready", path=path, at=time.time(),
            documents=sum(int(m.get("documents") or 0) for m in manifest.get("collections", {}).values()),
            files=int((manifest.get("stored_files") or {}).get("files") or 0),
            size=os.path.getsize(path),
        )
    except Exception as exc:
        logger.error("Nightly backup could not be built for user %s: %s", user.id, exc, exc_info=True)
        job.update(phase="error", at=time.time(), error="The server could not build the backup.")


class StartIn(BaseModel):
    agent_id: str = Field(..., min_length=4, max_length=64)
    password: str = Field(..., min_length=8, max_length=200)


class SavedIn(BaseModel):
    agent_id: str = Field(..., min_length=4, max_length=64)
    file_name: str = Field("", max_length=120)
    size: int = Field(0, ge=0)


@desktop_router.post("/backup/start")
async def start_backup(request: Request, body: StartIn, current_user: User = Depends(get_current_user)):
    if await _computer(request, current_user, body.agent_id) is None:
        return NOT_SUPER_ADMIN
    _sweep()
    for job_id, job in _JOBS.items():           # asked twice while the first is still being built
        if job["agent_id"] == body.agent_id and job["user_id"] == str(current_user.id) and job["phase"] == "running":
            return {"success": True, "job_id": job_id}
    job_id = secrets.token_urlsafe(18)
    _JOBS[job_id] = {"agent_id": body.agent_id, "user_id": str(current_user.id), "phase": "running", "at": time.time()}
    task = asyncio.create_task(_build(job_id, current_user, body.password))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return {"success": True, "job_id": job_id}


@desktop_router.get("/backup/job/{job_id}")
async def backup_job(request: Request, job_id: str, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    if await _computer(request, current_user, agent_id) is None:
        return NOT_SUPER_ADMIN
    job = _own(job_id, current_user, agent_id)
    return {"success": True, "phase": job["phase"], "error": job.get("error"), "size": job.get("size", 0)}


@desktop_router.get("/backup/file/{job_id}")
async def backup_file(request: Request, job_id: str, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    if await _computer(request, current_user, agent_id) is None:
        raise HTTPException(403, NOT_SUPER_ADMIN["detail"])
    job = _own(job_id, current_user, agent_id)
    if job["phase"] != "ready" or not os.path.exists(job.get("path", "")):
        raise HTTPException(409, "The backup is not ready.")
    # identity: the file is already compressed and encrypted, so GZip must leave it alone
    return FileResponse(job["path"], media_type="application/octet-stream", filename="onenexa-backup.onx",
                        headers={"Content-Encoding": "identity", "Cache-Control": "no-store"})


@desktop_router.post("/backup/saved/{job_id}")
async def backup_saved(request: Request, job_id: str, body: SavedIn, current_user: User = Depends(get_current_user)):
    """The computer has the whole file. Note it for the Backup & Restore page and delete the server's copy."""
    computer = await _computer(request, current_user, body.agent_id)
    if computer is None:
        return NOT_SUPER_ADMIN
    job = _own(job_id, current_user, body.agent_id)
    note = {
        "company_id": str(current_user.company_id or ""),
        "at": datetime.now(timezone.utc).isoformat(),
        "machine_name": str(computer.get("machine_name") or computer.get("hostname") or ""),
        "user_name": str(getattr(current_user, "full_name", "") or ""),
        "file_name": body.file_name,
        "size_bytes": body.size,
        "documents": job.get("documents", 0),
        "files": job.get("files", 0),
    }
    await db.desktop_backup_status.update_one({"company_id": note["company_id"]}, {"$set": note}, upsert=True)
    _drop(job_id)
    return {"success": True}


@desktop_router.get("/backup/status")
async def backup_status(current_user: User = Depends(get_current_user)):
    """For the Backup & Restore page: the last nightly backup saved."""
    backup_restore._require_backup_access(current_user)
    note = await db.desktop_backup_status.find_one({"company_id": str(current_user.company_id or "")}, {"_id": 0})
    return {"last": note}
