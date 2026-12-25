"""LeadSense > Document Checklist: the firm's own versions of the document checklists.

The standard checklists (Trademark, GST, Company formation ...) are built into the page. This module only keeps what
the firm CHANGED or ADDED, as ONE small document per firm, so the same logic can later run inside the desktop software:

    {company_id, checklists: {<checklist id>: {...}}, updated_at, updated_by}

* an id of a standard checklist = the firm's edited copy of it (deleting it brings the standard one back);
* any other id = a checklist the firm added itself.

Everything is plain text and capped (counts, lengths, total size) because MongoDB Atlas on the free plan holds
512 MB in all and nothing here may grow without a limit. The page escapes the text when it draws a document.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.dependencies import get_current_user
from backend.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/document-checklists", tags=["Document Checklist"])

COLLECTION = "document_checklists"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")

MAX_CHECKLISTS = 80      # standard ones edited + the firm's own
MAX_SECTIONS = 40
MAX_ITEMS = 200          # per checklist
MAX_OPTIONS = 15         # choices under one document
MAX_NOTES = 8
MAX_BYTES = 300_000      # whole document for one firm


def _raw_db():
    from backend import dependencies

    raw = getattr(dependencies, "_raw_db", None)
    return raw if raw is not None else dependencies.db


def _firm(user: User) -> str:
    return str(getattr(user, "company_id", "") or "") or "_owner"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


class ChecklistIn(BaseModel):
    name: str = ""
    short: str = ""
    category: str = ""
    sections: List[Dict[str, Any]] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    note: str = ""
    custom: bool = False


def clean_checklist(cid: str, body: ChecklistIn) -> Dict[str, Any]:
    """The checklist as it is stored: plain text only, every list and text capped. Empty documents and groups are dropped."""
    sections: List[Dict[str, Any]] = []
    total = 0
    for raw_section in (body.sections or [])[:MAX_SECTIONS]:
        if not isinstance(raw_section, dict):
            continue
        items = []
        for raw_item in (raw_section.get("items") or []):
            if not isinstance(raw_item, dict):
                continue
            text = _text(raw_item.get("text"), 300)
            if not text:
                continue
            total += 1
            if total > MAX_ITEMS:
                raise HTTPException(422, f"A checklist can have at most {MAX_ITEMS} documents.")
            item: Dict[str, Any] = {"text": text}
            note = _text(raw_item.get("note"), 300)
            if note:
                item["note"] = note
            if raw_item.get("optional"):
                item["optional"] = True
            options = [o for o in (_text(x, 300) for x in (raw_item.get("options") or [])[:MAX_OPTIONS]) if o]
            if options:
                item["options"] = options
                pick = _text(raw_item.get("pick"), 30)
                if pick:
                    item["pick"] = pick
            items.append(item)
        if items:
            sections.append({"title": _text(raw_section.get("title"), 160), "items": items})
    if not sections:
        raise HTTPException(422, "Add at least one document to the checklist.")
    name = _text(body.name, 120)
    if not name:
        raise HTTPException(422, "Give the checklist a name.")
    out: Dict[str, Any] = {
        "id": cid,
        "name": name,
        "short": _text(body.short, 60) or name[:60],
        "category": _text(body.category, 40) or "Other",
        "sections": sections,
    }
    notes = [n for n in (_text(x, 300) for x in (body.notes or [])[:MAX_NOTES]) if n]
    if notes:
        out["notes"] = notes
    note = _text(body.note, 400)
    if note:
        out["note"] = note
    if body.custom:
        out["custom"] = True
    return out


def _check_id(cid: str) -> str:
    cid = str(cid or "").strip().lower()
    if not ID_PATTERN.match(cid):
        raise HTTPException(422, "That checklist id is not valid.")
    return cid


async def _load(firm: str) -> Dict[str, Any]:
    return await _raw_db()[COLLECTION].find_one({"company_id": firm}, {"_id": 0}) or {"company_id": firm, "checklists": {}}


@router.get("")
async def list_checklists(current_user: User = Depends(get_current_user)):
    """What this firm changed or added. The page merges it over the built-in checklists."""
    doc = await _load(_firm(current_user))
    return {"checklists": list((doc.get("checklists") or {}).values()), "updated_at": doc.get("updated_at")}


@router.put("/{cid}")
async def save_checklist(cid: str, body: ChecklistIn, current_user: User = Depends(get_current_user)):
    cid = _check_id(cid)
    cleaned = clean_checklist(cid, body)
    firm = _firm(current_user)
    doc = await _load(firm)
    lists = dict(doc.get("checklists") or {})
    if cid not in lists and len(lists) >= MAX_CHECKLISTS:
        raise HTTPException(413, "This firm has reached the limit for saved checklists. Delete one you no longer use.")
    lists[cid] = cleaned
    if len(json.dumps(lists, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise HTTPException(413, "The saved checklists are too large. Shorten them or delete one you no longer use.")
    await _raw_db()[COLLECTION].update_one(
        {"company_id": firm},
        {"$set": {"company_id": firm, f"checklists.{cid}": cleaned, "updated_at": _now(),
                  "updated_by": str(getattr(current_user, "id", "") or "")}},
        upsert=True,
    )
    return cleaned


@router.delete("/{cid}")
async def delete_checklist(cid: str, current_user: User = Depends(get_current_user)):
    """Brings a standard checklist back to the original, or removes one the firm added."""
    cid = _check_id(cid)
    firm = _firm(current_user)
    await _raw_db()[COLLECTION].update_one(
        {"company_id": firm},
        {"$unset": {f"checklists.{cid}": ""}, "$set": {"updated_at": _now(), "updated_by": str(getattr(current_user, "id", "") or "")}},
    )
    return {"ok": True, "id": cid}
