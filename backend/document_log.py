"""Which user made which documents, for which company (Activity Tracker → Documents).

One short line per download or print: names only, never the document. The collection is capped so it
cannot grow without limit on the database plan. Plain JSON over /api/document-log.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.dependencies import activity_visible_ids, db, get_current_user
from backend.models import User

router = APIRouter(prefix="/document-log", tags=["Document log"])
logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
KEEP = 20000                                   # about 8 MB at most
PAGE = 50


def _clean(value, size: int) -> str:
    return " ".join(str(value or "").split())[:size]


async def record(user, module: str, company: str, documents: List[str], how: str) -> None:
    """Never gets in the way of the download it describes."""
    try:
        await db.document_log.insert_one({
            "id": str(uuid.uuid4()), "at": datetime.now(IST).isoformat(timespec="seconds"),
            "user_id": str(user.id), "user_name": _clean(getattr(user, "full_name", ""), 80),
            "module": _clean(module, 40), "company": _clean(company, 160),
            "documents": [_clean(d, 120) for d in documents if _clean(d, 120)][:60], "how": _clean(how, 20),
        })
        if await db.document_log.count_documents({}) > KEEP:
            oldest = await db.document_log.find({}, {"_id": 0, "id": 1}).sort("at", 1).limit(500).to_list(500)
            await db.document_log.delete_many({"id": {"$in": [row["id"] for row in oldest]}})
    except Exception:
        logger.exception("Could not note a document in the activity log")


class PrintedIn(BaseModel):
    module: str = Field(..., pattern="^(ROC Sphere|Trademark Sphere)$")
    company: str = ""
    documents: List[str] = Field(default_factory=list, max_length=90)


@router.post("/printed")
async def printed(body: PrintedIn, user: User = Depends(get_current_user)):
    """Printing happens in the browser, so the page tells us."""
    await record(user, body.module, body.company, body.documents, "Printed")
    return {"ok": True}


def _may_open(user) -> bool:
    perms = getattr(user, "permissions", None) or {}
    perms = perms.model_dump() if hasattr(perms, "model_dump") else perms
    return str(user.role).lower() == "admin" or perms.get("can_view_staff_activity") is True


@router.get("")
async def listing(user_id: Optional[str] = None, days: int = Query(30, ge=1, le=730), page: int = Query(1, ge=1, le=400),
                  user: User = Depends(get_current_user)):
    """The same people as Team Activity: admins see everyone, others themselves and those listed for them."""
    if not _may_open(user):
        raise HTTPException(403, "Permission required: can_view_staff_activity")
    visible = activity_visible_ids(user)
    query: dict = {"at": {"$gte": (datetime.now(IST) - timedelta(days=days)).isoformat(timespec="seconds")}}
    if visible is not None:
        query["user_id"] = {"$in": visible}
    people = {}
    async for row in db.document_log.find(query, {"_id": 0, "user_id": 1, "user_name": 1, "documents": 1}):
        who = people.setdefault(row["user_id"], {"user_id": row["user_id"], "name": row.get("user_name") or "User", "documents": 0})
        who["documents"] += len(row.get("documents") or [])
    if user_id:
        if visible is not None and user_id not in visible:
            raise HTTPException(403, "Not authorised to view this user's activity")
        query["user_id"] = user_id
    total = await db.document_log.count_documents(query)
    rows = await db.document_log.find(query, {"_id": 0}).sort("at", -1).skip((page - 1) * PAGE).limit(PAGE).to_list(PAGE)
    return {"rows": rows, "total": total, "page": page, "pages": max(1, -(-total // PAGE)),
            "people": sorted(people.values(), key=lambda p: p["name"].lower())}
