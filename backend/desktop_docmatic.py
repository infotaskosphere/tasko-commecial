"""DocMatic's files are kept on the super admin's own computer, not in the database.

After a job, that computer picks up a copy of the results (Documents\\OneNexa DocMatic). The Saved files tab asks the
computer for its list, or for one file, and passes the answer on; the asks wait in this server's memory only.

Self-contained: it can later run inside the desktop software unchanged. The computer side is
`dsc-agent/modules/docmatic.js`.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import time
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from backend.dependencies import get_current_user
from backend.desktop_agent import router as desktop_router
from backend.desktop_doc_history import _firm, _is_super_admins_computer, same_firm
from backend.docmatic import jobs
from backend.docmatic.api import MAX_FILE, VIEW
from backend.models import User

NOT_SUPER_ADMIN = {"success": False, "detail": "DocMatic's files are kept on the super admin's computer."}
WAIT_SECONDS = 25.0
MAX_WAITING = 40

_ASKS: Dict[str, Dict[str, Any]] = {}


# ── The computer's side ──────────────────────────────────────────────────────

@desktop_router.get("/docmatic/work")
async def work(request: Request, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """New results to keep, and what the Saved files screen is asking for. (No database reading.)"""
    if not await _is_super_admins_computer(request, current_user, agent_id):
        return NOT_SUPER_ADMIN
    mine = _firm(current_user)
    jobs.purge()
    fresh = [{"job": key, "at": j["made"], "user_id": j["user_id"], "user_name": j["user_name"], "tool": j["tool"],
              "files": [{"i": i, "name": f["name"], "size": f["size"]} for i, f in enumerate(j["files"])]}
             for key, j in list(jobs.JOBS.items()) if not j["kept"] and same_firm(j["firm"], mine)]
    asks = [{"ask": i, "kind": a["kind"], "id": a["id"]} for i, a in _ASKS.items()
            if a["answer"] is None and same_firm(a["firm"], mine)]
    return {"success": True, "jobs": fresh[:20], "asks": asks}


@desktop_router.get("/docmatic/file/{key}/{index}")
async def take_file(request: Request, key: str, index: int, agent_id: str = Query(...),
                    current_user: User = Depends(get_current_user)):
    if not await _is_super_admins_computer(request, current_user, agent_id):
        raise HTTPException(403, NOT_SUPER_ADMIN["detail"])
    job = jobs.JOBS.get(key)
    if not job or not same_firm(job["firm"], _firm(current_user)) or not 0 <= index < len(job["files"]):
        raise HTTPException(404, "No longer there.")
    return FileResponse(job["files"][index]["path"], media_type="application/octet-stream")


class Kept(BaseModel):
    agent_id: str


@desktop_router.post("/docmatic/kept/{key}")
async def kept(request: Request, key: str, body: Kept, current_user: User = Depends(get_current_user)):
    if not await _is_super_admins_computer(request, current_user, body.agent_id):
        raise HTTPException(403, NOT_SUPER_ADMIN["detail"])
    job = jobs.JOBS.get(key)
    if job and same_firm(job["firm"], _firm(current_user)):
        job["kept"] = True
    return {"success": True}


class Saved(BaseModel):
    id: str = Field("", max_length=80)
    at: str = Field("", max_length=40)
    user_id: str = Field("", max_length=80)
    user_name: str = Field("", max_length=80)
    tool: str = Field("", max_length=20)
    name: str = Field("", max_length=260)
    size: int = 0


class Answer(BaseModel):
    agent_id: str
    rows: List[Saved] = Field(default_factory=list, max_length=2000)
    file: Optional[Saved] = None
    data: str = Field("", max_length=MAX_FILE * 2)
    error: str = Field("", max_length=300)


@desktop_router.post("/docmatic/answer/{ask_id}")
async def answer(request: Request, ask_id: str, body: Answer, current_user: User = Depends(get_current_user)):
    if not await _is_super_admins_computer(request, current_user, body.agent_id):
        raise HTTPException(403, NOT_SUPER_ADMIN["detail"])
    ask = _ASKS.get(ask_id)
    if ask and same_firm(ask["firm"], _firm(current_user)):
        ask["answer"] = {"rows": [r.model_dump() for r in body.rows], "file": body.file.model_dump() if body.file else None,
                         "data": body.data, "error": body.error}
    return {"success": True}


# ── The Saved files tab ──────────────────────────────────────────────────────

async def _ask(user: User, kind: str, file_id: str = "") -> dict:
    if len(_ASKS) >= MAX_WAITING:
        raise HTTPException(429, "Too many people are opening saved files at once. Please try again in a moment.")
    key = uuid.uuid4().hex
    ask = _ASKS[key] = {"firm": _firm(user), "kind": kind, "id": file_id, "answer": None}
    end = time.monotonic() + WAIT_SECONDS
    try:
        while time.monotonic() < end:
            if ask["answer"] is not None:
                if ask["answer"]["error"]:
                    raise HTTPException(404, ask["answer"]["error"])
                return ask["answer"]
            await asyncio.sleep(0.4)
    finally:
        _ASKS.pop(key, None)
    raise HTTPException(503, "The saved files are on the super admin's computer, which did not answer. Check that it is "
                             "on, signed in as the super admin, and has the latest OneNexa software.")


def _sees_all(user: User) -> bool:
    from backend.desktop_agent_setup import role_kind

    return role_kind(user) == "super_admin"


@desktop_router.get("/docmatic/saved")
async def saved(user: User = Depends(VIEW)):
    """The super admin sees everyone's files; everyone else sees their own."""
    rows = (await _ask(user, "list"))["rows"]
    if not _sees_all(user):
        rows = [r for r in rows if r["user_id"] == str(user.id)]
    return {"files": [{k: v for k, v in r.items() if k != "user_id"} for r in rows]}


@desktop_router.get("/docmatic/saved/{file_id}")
async def saved_file(file_id: str, user: User = Depends(VIEW)):
    if len(file_id) > 80:
        raise HTTPException(404, "That file is not there.")
    got = await _ask(user, "file", file_id)
    info = got["file"]
    if not info or (info["user_id"] != str(user.id) and not _sees_all(user)):
        raise HTTPException(404, "That file is not there.")
    try:
        data = base64.b64decode(got["data"], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(502, "The file did not arrive whole. Please try again.")
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(info['name'])}"})
