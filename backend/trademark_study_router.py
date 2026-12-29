"""The four-step trademark search report. Mounted under /api/trademark-qc/study.

Each name is searched by its own call and kept as one saved search (the same list the page has always shown), so
it can be reopened, downloaded or deleted there. Pages and files are made from what is kept."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import trademark_study_pages as pages_
from backend.dependencies import db, get_current_user
from backend.governance_core import require_action
from backend.models import User
from backend.page_export import DOCX
from backend.report_engine import build_report
from backend.trademark_sources import BULK_RESERVE, for_storage
from backend.trademark_study import CHECKS, assess, search_name, suggest_alternatives
from backend.trademark_study_files import MAX_DOCUMENTS, PICTURE_CHARS, Brand, read_picture, report_file

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_NAMES = 5
MAX_CHOICES = 300
MARKS_SENT = 250
BRAND_PICTURE_CHARS = 450_000          # kept in the database, so smaller than what one download may carry
_can_edit = require_action("compliance", "can_view_trademark_sphere", "edit")


class Particulars(BaseModel):
    client_name: str = Field("", max_length=160)
    client_mobile: str = Field("", max_length=40)
    client_type: str = Field("", max_length=40)
    address: str = Field("", max_length=300)
    contact_person: str = Field("", max_length=120)
    goods: str = Field("", max_length=600)
    mark_kind: str = Field("", max_length=40)
    used_since: str = Field("", max_length=40)
    report_date: str = Field("", max_length=40)
    prepared_by: str = Field("", max_length=120)


class SearchIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    classes: List[int] = Field(default_factory=list, max_length=10)
    checks: List[str] = Field(default_factory=lambda: list(CHECKS), max_length=8)
    names_in_report: int = Field(1, ge=1, le=MAX_NAMES)
    device_only: bool = False
    particulars: Particulars = Field(default_factory=Particulars)


class PagesIn(BaseModel):
    ids: List[str] = Field(..., min_length=1, max_length=MAX_NAMES)
    theme: str = Field("classic", max_length=20)
    firm: str = Field("", max_length=120)
    alternatives: bool = False
    particulars: Optional[Particulars] = None
    choices: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None      # saved search -> application number -> the person's call


class PageSheet(BaseModel):
    html: str = Field("", max_length=300_000)
    running: str = Field("", max_length=160)


class FileIn(BaseModel):
    pages: List[PageSheet] = Field(..., min_length=1, max_length=MAX_DOCUMENTS)
    theme: str = Field("classic", max_length=20)
    paper: str = Field("A4", max_length=10)
    file_name: str = Field("", max_length=140)
    brand: Dict[str, Any] = Field(default_factory=dict)


class BrandingIn(BaseModel):
    company_id: str = Field("", max_length=80)
    header: str = Field("logo", max_length=12)
    letterhead: str = Field("", max_length=BRAND_PICTURE_CHARS)
    address: str = Field("", max_length=220)
    services: str = Field("", max_length=420)
    theme: str = Field("classic", max_length=20)


def _uid(user: Any) -> str:
    return str(getattr(user, "id", None) or user.get("_id", ""))


def _view(record: Dict[str, Any]) -> Dict[str, Any]:
    """One saved name as the page shows it."""
    report = record.get("report") or {}
    study = report.get("study") or {}
    found = assess(report, study.get("choices") or {})
    keep = ("application_id", "name", "applicant", "status", "class", "filing_date", "detail_url", "mark_image_url", "type", "type_label",
            "in_class", "similarity", "live", "risk", "found_risk", "found_by", "detail", "use", "note",
            "description", "mark_type")
    close = [m for m in found["marks"] if m["type"] != "weak" or m["found_risk"] != "Low"]
    shown = (close + [m for m in found["marks"] if m not in close])[:MARKS_SENT]
    return {
        "id": record.get("_id"), "created_at": record.get("created_at"), "name": found["name"], "classes": found["classes"],
        "checks": found["checks"], "forms": found["forms"], "unread": found["unread"], "incomplete": found["incomplete"],
        "nothing_read": found["nothing_read"], "truncated": found["truncated"], "sources": found["sources"],
        "verdict": found["verdict"], "counts": found["counts"], "left_out": found["left_out"],
        "marks": [{k: m.get(k) for k in keep if m.get(k) not in (None, "")} for m in shown], "marks_total": len(found["marks"]),
        "particulars": {k: report.get(k) or study.get("particulars", {}).get(k) or "" for k in Particulars.model_fields},
    }


async def _load(ids: List[str], user: Any) -> List[Dict[str, Any]]:
    owner = _uid(user)
    records = []
    for record_id in ids:
        record = await db.trademark_qc_reports.find_one({"_id": record_id, "user_id": owner})
        if not record:
            raise HTTPException(404, "One of the saved searches is no longer there. Run that name again.")
        if not (record.get("report") or {}).get("study"):
            raise HTTPException(422, "That saved search was made before this report. Run the name again to use it here.")
        records.append(record)
    return records


@router.post("/search")
async def search(body: SearchIn, user: User = Depends(get_current_user)):
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(422, "Type the name to be searched.")
    classes = sorted({c for c in body.classes if 1 <= c <= 45})
    checks = [c for c in CHECKS if c in body.checks]
    try:
        scraped, study = await search_name(name, classes, checks, reserve=BULK_RESERVE if body.names_in_report > 1 else 0)
    except Exception as exc:
        logger.exception("trademark study search failed for %r", name)
        raise HTTPException(502, "The trademark records could not be read just now. Try again in a minute.") from exc
    report = build_report(name, scraped, class_filter=classes[0] if len(classes) == 1 else None, class_filters=classes or None)
    who = body.particulars.model_dump()
    report.update({"client_name": who["client_name"], "client_mobile": who["client_mobile"], "report_date": who["report_date"],
                   "prepared_by": who["prepared_by"], "device_only": body.device_only,
                   "class_filter": classes[0] if len(classes) == 1 else None})
    study.update({"particulars": who, "searched_on": datetime.utcnow().date().isoformat(), "choices": {}})
    report["study"] = study
    record = {"_id": str(uuid.uuid4()), "user_id": _uid(user), "created_at": datetime.utcnow().isoformat(), "report": for_storage(report)}
    await db.trademark_qc_reports.insert_one(record)
    return _view(record)


@router.post("/pages")
async def pages(body: PagesIn, user: User = Depends(get_current_user)):
    """The report's pages, from the saved searches, with the person's own calls on each mark."""
    records = await _load(body.ids, user)
    who = body.particulars.model_dump() if body.particulars else None
    studies, extras = [], []
    for record in records:
        report = record["report"]
        study = report["study"]
        changed = {}
        if body.choices is not None and record["_id"] in body.choices:
            own = body.choices[record["_id"]]
            study["choices"] = {str(k)[:20]: {x: v[x] for x in ("use", "risk", "note") if x in v} for k, v in list(own.items())[:MAX_CHOICES]}
            for choice in study["choices"].values():
                if "note" in choice:
                    choice["note"] = str(choice["note"])[:400]
            changed["report.study.choices"] = study["choices"]
        if who is not None:
            study["particulars"] = who
            report.update({k: who[k] for k in ("client_name", "client_mobile", "report_date", "prepared_by")})
            changed["report.study.particulars"] = who
            changed.update({f"report.{k}": who[k] for k in ("client_name", "client_mobile", "report_date", "prepared_by")})
        found = assess(report, study.get("choices") or {})
        ideas: List[str] = []
        if body.alternatives and found["verdict"] in ("high", "medium"):
            ideas = study.get("alternatives")
            if ideas is None:
                ideas = await suggest_alternatives(found["name"])
                study["alternatives"] = ideas
                changed["report.study.alternatives"] = ideas
        if changed:
            await db.trademark_qc_reports.update_one({"_id": record["_id"], "user_id": _uid(user)}, {"$set": changed})
        studies.append(found)
        extras.append(ideas)
    particulars = who or records[0]["report"]["study"].get("particulars") or {}
    made = pages_.build_pages(studies, particulars, body.theme, " ".join(body.firm.split()), extras)
    return {"pages": made, "studies": [_view(r) for r in records]}


@router.get("/saved/{record_id}")
async def saved(record_id: str, user: User = Depends(get_current_user)):
    """A saved search opened again in the four steps."""
    record = (await _load([record_id], user))[0]
    return _view(record)


@router.get("/themes")
async def themes(user: User = Depends(get_current_user)):
    return [{"id": key, **{k: v for k, v in theme.items() if k != "band"}} for key, theme in pages_.THEMES.items()]


@router.post("/file")
async def file(body: FileIn, format: str = Query("pdf", pattern="^(pdf|docx)$"), user: User = Depends(get_current_user)):
    brand = Brand.read(body.brand)
    safe = "".join(c for c in body.file_name if c.isascii() and (c.isalnum() or c in " ._-")).strip()[:110] or "Trademark search report"
    sheets = [p.model_dump() for p in body.pages]
    if sum(len(p["html"]) for p in sheets) > 900_000:
        raise HTTPException(422, "The report is too long to download as one file. Make it for fewer names.")
    try:
        content = await asyncio.to_thread(report_file, sheets, brand, body.theme, format, safe, "Letter" if body.paper == "Letter" else "A4")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(content=content, media_type="application/pdf" if format == "pdf" else DOCX,
                    headers={"Content-Disposition": f"attachment; filename=\"{safe}.{format}\"; filename*=UTF-8''{quote(safe)}.{format}",
                             "Access-Control-Expose-Headers": "Content-Disposition"})


# the firm's own look for the report, shared by its staff: one short record per company
@router.get("/branding")
async def get_branding(company_id: str = Query("", max_length=80), user: User = Depends(get_current_user)):
    saved = await db.trademark_report_branding.find_one({"company_id": company_id or "default"}) or {}
    return {k: saved.get(k) or ("logo" if k == "header" else "classic" if k == "theme" else "")
            for k in ("header", "letterhead", "address", "services", "theme")}


@router.put("/branding")
async def put_branding(body: BrandingIn, user: User = Depends(_can_edit)):
    if body.letterhead and (len(body.letterhead) > min(BRAND_PICTURE_CHARS, PICTURE_CHARS) or not read_picture(body.letterhead)):
        raise HTTPException(422, "Use a PNG or JPEG picture of the letterhead, under 300 KB.")
    key = body.company_id or "default"
    await db.trademark_report_branding.update_one(
        {"company_id": key},
        {"$set": {"company_id": key, "header": body.header if body.header in ("logo", "letterhead", "none") else "logo",
                  "letterhead": body.letterhead, "address": " ".join(body.address.split()), "services": " ".join(body.services.split()),
                  "theme": body.theme if body.theme in pages_.THEMES else "classic",
                  "updated_at": datetime.utcnow().isoformat(), "updated_by": _uid(user)}},
        upsert=True)
    return {"saved": True}
