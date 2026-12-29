"""The details typed for a company's annual papers, kept so a reload does not lose them (ROC Sphere).

One small draft per company, year and kind, shared by the firm. A save is refused when someone else has
saved since the page loaded it, so newer work is never overwritten. Capped in size and number.
Plain JSON over /api/roc-sphere/drafts.
"""
from __future__ import annotations

import base64
import json
import zlib
from datetime import datetime
from typing import Dict
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from backend import roc_sphere
from backend.roc_errors import ExplainedRoute
from backend.dependencies import check_module_permission, db
from backend.models import User
from backend.roc_compliance import ComplianceIn

router = APIRouter(prefix="/roc-sphere/drafts", tags=["ROC drafts"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")
IST = ZoneInfo("Asia/Kolkata")
MAX_BYTES = 80_000                             # one draft
KEEP = 600                                     # about 48 MB at the very most; a usual draft is under 10 KB
ENTITY = Path(..., pattern="^(pvt|llp)$")
FY = Path(..., ge=2000, le=2100)


class DraftIn(BaseModel):
    form: ComplianceIn
    edited: Dict[str, str] = Field(default_factory=dict)      # pages changed by hand
    base: str = ""                                            # saved_at of the draft this one started from


async def _key(company_id: str, entity: str, fy: int) -> dict:
    if not await roc_sphere.COMPANIES.find_one({"id": company_id}):
        raise HTTPException(404, "Company not found")
    return {"roc_company_id": company_id, "entity": entity, "fy": fy}


class DoneIn(BaseModel):
    done: bool = True


@router.get("/done/{entity}/{fy}")
async def done_list(entity: str = ENTITY, fy: int = FY, user: User = Depends(VIEW)):
    """The companies whose papers for this year are marked done."""
    rows = await db.roc_drafts.find({"entity": entity, "fy": fy, "done_at": {"$gt": ""}},
                                    {"_id": 0, "roc_company_id": 1, "done_at": 1, "done_by": 1}).limit(KEEP).to_list(KEEP)
    return {"done": {r["roc_company_id"]: {"at": r["done_at"], "by": r.get("done_by", "")} for r in rows}}


@router.post("/{company_id}/{entity}/{fy}/done")
async def mark_done(body: DoneIn, company_id: str, entity: str = ENTITY, fy: int = FY, user: User = Depends(VIEW)):
    key = await _key(company_id, entity, fy)
    mark = ({"done_at": datetime.now(IST).isoformat(timespec="seconds"), "done_by": " ".join(str(user.full_name or "").split())[:80]}
            if body.done else {"done_at": "", "done_by": ""})
    await db.roc_drafts.update_one(key, {"$set": {**key, **mark}}, upsert=True)
    return {"done_at": mark["done_at"], "done_by": mark["done_by"]}


# The auditor's report and hand-edited e-form pages are long, repetitive text: packed, they are a tenth the size,
# which matters on a database of 512 MB.
def _pack(value) -> str:
    return base64.b64encode(zlib.compress(json.dumps(value).encode(), 9)).decode()


def _unpack(text: str):
    return json.loads(zlib.decompress(base64.b64decode(text)))


_PACKED = ("report", "read_base")


def _public(row: dict) -> dict:
    out = {k: row.get(k) for k in ("form", "edited", "saved_at", "saved_by")}
    for name in _PACKED:
        if out["form"] and out["form"].get(f"{name}_z"):
            out["form"] = {**out["form"], name: _unpack(out["form"][f"{name}_z"])}
            del out["form"][f"{name}_z"]
    if row.get("edited_z"):
        out["edited"] = _unpack(row["edited_z"])
    return out


@router.get("/{company_id}/{entity}/{fy}")
async def read(company_id: str, entity: str = ENTITY, fy: int = FY, user: User = Depends(VIEW)):
    row = await db.roc_drafts.find_one(await _key(company_id, entity, fy), {"_id": 0})
    return {"draft": _public(row) if row and row.get("form") else None}


@router.put("/{company_id}/{entity}/{fy}")
async def save(body: DraftIn, company_id: str, entity: str = ENTITY, fy: int = FY, user: User = Depends(VIEW)):
    key = await _key(company_id, entity, fy)
    old = await db.roc_drafts.find_one(key, {"_id": 0, "saved_at": 1, "saved_by": 1})
    if old and old.get("saved_at") and old["saved_at"] != body.base:     # a row may hold only the "done" mark
        raise HTTPException(409, f"{old.get('saved_by') or 'Someone'} saved newer details for this company.")
    form, left_out = body.form.model_dump(), False
    for name in _PACKED:
        if form.get(name):
            form[f"{name}_z"], form[name] = _pack(form[name]), {}
    edited = _pack(body.edited) if body.edited else ""
    if len(json.dumps([form, edited])) > MAX_BYTES:
        edited, left_out = "", True                           # the details matter more than the hand edits
    if len(json.dumps(form)) > MAX_BYTES:
        raise HTTPException(422, "These details are too large to save.")
    saved_at = datetime.now(IST).isoformat(timespec="microseconds")
    await db.roc_drafts.update_one(key, {"$set": {**key, "form": form, "edited": {}, "edited_z": edited, "saved_at": saved_at,
                                                  "saved_by": " ".join(str(user.full_name or "").split())[:80]}}, upsert=True)
    if not old and await db.roc_drafts.count_documents({}) > KEEP:
        oldest = await db.roc_drafts.find({}, {"_id": 0}).sort("saved_at", 1).limit(20).to_list(20)
        for row in oldest:
            await db.roc_drafts.delete_one({k: row[k] for k in ("roc_company_id", "entity", "fy")})
    return {"saved_at": saved_at, "pages_left_out": left_out}


@router.delete("/{company_id}/{entity}/{fy}")
async def clear(company_id: str, entity: str = ENTITY, fy: int = FY, user: User = Depends(VIEW)):
    await db.roc_drafts.delete_one(await _key(company_id, entity, fy))
    return {"ok": True}
