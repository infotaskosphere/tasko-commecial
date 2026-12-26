"""History of ROC documents made, kept on the super admin's own computer.

Nothing new is stored in the database. Every download or print already puts one short line in the download log
(backend/document_log.py, capped). The super admin's computer copies those lines into its own file
(Documents\\OneNexa Document History) and keeps them for good, even after the log trims them. When someone opens
ROC Sphere → History, OneNexa asks that computer and passes its answer on. The asks wait in this server's memory only.

Self-contained: it can later run inside the desktop software unchanged. The computer side is
`dsc-agent/modules/docHistory.js`.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Dict, List

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.dependencies import activity_visible_ids, check_module_permission, db, get_current_user
from backend.desktop_agent import router as desktop_router
from backend.models import User
from backend.tenant_runtime import authenticated_tenant_database_name, platform_owner_company_ids, tenant_company_ids

MODULE = "ROC Sphere"
BATCH = 500
WAIT_SECONDS = 20.0
MAX_WAITING = 50
VIEW = check_module_permission("roc_sphere", "view")

# A computer that is not the super admin's is told so plainly; it then checks again only every half hour.
NOT_SUPER_ADMIN = {"success": False, "detail": "The document history is kept on the super admin's computer."}

_ASKS: Dict[str, Dict[str, Any]] = {}


def _firm(user: User) -> Dict[str, Any]:
    own = str(getattr(user, "company_id", "") or "")
    return {"db": str(authenticated_tenant_database_name() or ""),
            "customer": str(getattr(user, "commercial_customer_id", "") or ""),
            "company": own, "companies": {own, *platform_owner_company_ids(), *tenant_company_ids()}}


def same_firm(asker: Dict[str, Any], computer: Dict[str, Any]) -> bool:
    """One firm's computer must never answer, or even see, another firm's ask."""
    if asker["db"] != computer["db"]:
        return False
    if asker["customer"] or computer["customer"]:
        return asker["customer"] == computer["customer"]
    return bool(asker["company"]) and asker["company"] in computer["companies"]


async def _is_super_admins_computer(request: Request, current_user: User, agent_id: str) -> bool:
    from backend import documents_depot_local as local
    from backend.desktop_agent_setup import role_kind

    await local._this_computer(request, current_user, agent_id)
    return role_kind(current_user) == "super_admin"


# ── The computer's side ──────────────────────────────────────────────────────

@desktop_router.get("/doc-history/asks")
async def history_asks(request: Request, agent_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """Is someone looking at the History screen right now? (Checked every few seconds; no database reading.)"""
    if not await _is_super_admins_computer(request, current_user, agent_id):
        return NOT_SUPER_ADMIN
    mine = _firm(current_user)
    return {"success": True, "asks": [i for i, a in _ASKS.items() if a["answer"] is None and same_firm(a["firm"], mine)]}


@desktop_router.get("/doc-history/new")
async def history_new(request: Request, agent_id: str = Query(...), after: str = Query("", max_length=40),
                      current_user: User = Depends(get_current_user)):
    """Download-log lines from `after` onwards, oldest first, for the computer to keep."""
    if not await _is_super_admins_computer(request, current_user, agent_id):
        return NOT_SUPER_ADMIN
    query: dict = {"module": MODULE}
    if after:
        query["at"] = {"$gte": after}
    rows = await db.document_log.find(query, {"_id": 0, "id": 1, "at": 1, "user_id": 1, "user_name": 1, "company": 1,
                                              "documents": 1, "how": 1}).sort("at", 1).limit(BATCH).to_list(BATCH)
    return {"success": True, "rows": rows}


class Entry(BaseModel):
    at: str = Field("", max_length=40)
    user_id: str = Field("", max_length=80)
    user_name: str = Field("", max_length=80)
    documents: List[str] = Field(default_factory=list, max_length=60)
    how: str = Field("", max_length=20)


class CompanyHistory(BaseModel):
    company: str = Field("", max_length=160)
    times: int = 0
    last_at: str = Field("", max_length=40)
    entries: List[Entry] = Field(default_factory=list, max_length=30)


class HistoryAnswer(BaseModel):
    agent_id: str
    companies: List[CompanyHistory] = Field(default_factory=list, max_length=3000)


@desktop_router.post("/doc-history/answer/{ask_id}")
async def history_answer(request: Request, ask_id: str, body: HistoryAnswer, current_user: User = Depends(get_current_user)):
    if not await _is_super_admins_computer(request, current_user, body.agent_id):
        raise HTTPException(403, NOT_SUPER_ADMIN["detail"])
    ask = _ASKS.get(ask_id)
    if ask and same_firm(ask["firm"], _firm(current_user)):
        ask["answer"] = [c.model_dump() for c in body.companies]
    return {"success": True}


# ── The History screen ───────────────────────────────────────────────────────

def _for_viewer(companies: List[dict], user: User) -> List[dict]:
    """Every company is listed; who made a paper is named only to those who may see that person's activity."""
    visible = activity_visible_ids(user)
    for company in companies:
        for entry in company["entries"]:
            if visible is not None and entry["user_id"] not in visible:
                entry["user_name"] = ""
            entry.pop("user_id", None)
    return companies


@desktop_router.get("/doc-history/list")
async def history_list(user: User = Depends(VIEW)):
    if len(_ASKS) >= MAX_WAITING:
        raise HTTPException(429, "Too many people are opening the history at once. Please try again in a moment.")
    ask_id = uuid.uuid4().hex
    ask = _ASKS[ask_id] = {"firm": _firm(user), "answer": None}
    end = time.monotonic() + WAIT_SECONDS
    try:
        while time.monotonic() < end:
            if ask["answer"] is not None:
                return {"companies": _for_viewer(ask["answer"], user)}
            await asyncio.sleep(0.5)
    finally:
        _ASKS.pop(ask_id, None)
    raise HTTPException(503, "The history is kept on the super admin's computer, which did not answer. Check that it is on, "
                             "signed in as the super admin, and has the latest OneNexa software.")
