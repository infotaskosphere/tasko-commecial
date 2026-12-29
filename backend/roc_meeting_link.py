"""The company's meeting register, handed to the annual filing papers (ROC Sphere).

A meeting counts once its Board Resolution or Minutes have been prepared, it was entered by hand in Record History, or
an uploaded paper (resolution, minutes, notice, ADT-1) gave its date; a notice only drafted here means it is planned.
The dates read from uploads are written into the register by `record`. Plain JSON over /api/roc-sphere/meeting-link.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend import roc_sphere
from backend.dependencies import check_module_permission
from backend.models import User
from backend.roc_errors import ExplainedRoute
from backend.roc_parts import need_part, part_of

router = APIRouter(prefix="/roc-sphere/meeting-link", tags=["ROC meeting link"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")
MAX_MEETINGS = 20


def _day(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def held(record: Dict[str, Any]) -> bool:
    if record.get("read_from"):                    # an uploaded paper states it, a notice included
        return True
    made = [str(d.get("doc_type") or "") for d in record.get("generated_documents") or []]
    if not made:                                   # typed into Record History by a person
        return True
    return any(t == "board_resolution" or t.startswith(("minutes_", "general_resolution_")) for t in made)


def from_register(records: List[Dict[str, Any]], fy: int) -> Dict[str, Any]:
    """Board meetings of 1 April `fy` to 31 March, and the AGM held for that year (April to December after it)."""
    start, end = date(fy, 4, 1), date(fy + 1, 3, 31)
    away: Dict[str, Optional[set]] = {}
    names: Dict[str, str] = {}
    agms: List[date] = []
    other: Dict[str, set] = {"egm": set(), "partner": set()}          # general and partners' meetings of the year
    for record in records:
        day = _day(record.get("meeting_date"))
        if not day or not held(record):
            continue
        kind = record.get("meeting_type")
        if kind == "agm" and end < day <= date(fy + 1, 12, 31):
            agms.append(day)
        if kind in other and start <= day <= end:
            other[kind].add(day.isoformat())
        if kind != "board" or not start <= day <= end:
            continue
        key = day.isoformat()
        away.setdefault(key, None)
        rows = record.get("attendance") or []
        if rows:
            absent = set()
            for row in rows:
                name = " ".join(str(row.get("name") or "").split())
                if name and str(row.get("status") or "Present").lower() != "present":
                    absent.add(name.lower())
                    names[name.lower()] = name
            away[key] = absent if away[key] is None else away[key] & absent      # present at either sitting
    meetings = [{"date": d, "absent": sorted(names[n] for n in (away[d] or set()))} for d in sorted(away)]
    return {"fy": fy, "meetings": meetings[:MAX_MEETINGS], "agm_date": max(agms).isoformat() if agms else "",
            "egms": sorted(other["egm"])[:MAX_MEETINGS], "partner_meetings": sorted(other["partner"])[:MAX_MEETINGS]}


async def record(company_id: str, found: List[Dict[str, Any]], by: str) -> List[Dict[str, Any]]:
    """Write the meetings read from uploaded papers into the company's register, and say which were taken.

    `found`: [{"kind", "date", "files"}]. A company's register takes board and general meetings, an LLP's takes its
    partners' meetings; a meeting already there only notes the paper."""
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        return []
    wanted = ("partner",) if part_of(company.get("category")) == "llp" else ("board", "egm", "agm")
    records = list(company.get("record_history") or [])
    now = roc_sphere._now().isoformat()
    taken, changed = [], False
    for meeting in found:
        kind, day, files = meeting["kind"], meeting["date"], list(meeting["files"])
        if kind not in wanted:
            continue
        taken.append({"kind": kind, "date": day, "files": files})
        match = next((r for r in records if r.get("meeting_type") == kind and str(r.get("meeting_date"))[:10] == day), None)
        if match is None:
            entry = roc_sphere.RecordHistoryEntry(meeting_type=kind, meeting_date=day,
                                                  venue=company.get("registered_office_address"),
                                                  secretarial_notes=f"Read from {', '.join(files)}")
            records.append({**entry.model_dump(), "id": roc_sphere._uid(), "created_at": now, "created_by": by,
                            "updated_at": now, "read_from": files})
            changed = True
        else:
            seen = list(match.get("read_from") or [])
            more = [f for f in files if f not in seen]
            if more:
                match.update(read_from=seen + more, updated_at=now)
                changed = True
    if changed:
        update = {"record_history": records, "updated_at": roc_sphere._now()}
        # the company's "last meeting" dates move forward only, and never to a meeting still to come
        for kind, field in (("board", "last_board_meeting_date"), ("agm", "last_agm_date")):
            past = [m["date"] for m in taken if m["kind"] == kind and m["date"] <= date.today().isoformat()]
            if past and max(past) > str(company.get(field) or "")[:10]:
                update[field] = max(past)
        await roc_sphere.COMPANIES.update_one({"id": company_id}, {"$set": update})
    return taken


@router.get("/{company_id}")
async def linked_meetings(company_id: str, fy: int = Query(..., ge=2000, le=2100), user: User = Depends(VIEW)):
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    need_part(user, part_of(company.get("category")), "view")
    return from_register(list(company.get("record_history") or []), fy)


class Unread(BaseModel):
    """Papers taken out as wrong, and the meetings the papers read in their place state."""
    files: List[str] = Field(default_factory=list, max_length=60)
    keep: List[Dict[str, Any]] = Field(default_factory=list, max_length=80)


# anything here means a person has worked on the meeting since the paper gave its date
_WORKED_ON = ("meeting_number", "meeting_time", "notice_date", "chairman", "attendance", "leave_of_absence", "agenda_items",
              "resolutions_passed", "special_business", "minutes_date", "remarks", "generated_documents")


@router.post("/{company_id}/unread")
async def unread(company_id: str, body: Unread, user: User = Depends(EDIT)):
    """Rectification of documents: a meeting that only the wrong paper stated leaves the register. One typed or worked on
    by hand stays, and so does one the corrected papers state too."""
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    need_part(user, part_of(company.get("category")), "edit")
    gone = {str(f) for f in body.files}
    kept = {(str(m.get("kind")), str(m.get("date"))[:10]) for m in body.keep}
    records, removed, changed = [], [], False
    for record in company.get("record_history") or []:
        seen = list(record.get("read_from") or [])
        left = [f for f in seen if f not in gone]
        kind, day = str(record.get("meeting_type")), str(record.get("meeting_date"))[:10]
        if len(left) == len(seen) or (kind, day) in kept:
            records.append(record)
            continue
        changed = True
        only_from_paper = str(record.get("secretarial_notes") or "").startswith("Read from ") and not any(record.get(k) for k in _WORKED_ON)
        if not left and only_from_paper:
            removed.append({"kind": kind, "date": day})
        else:
            record = {**record, "updated_at": roc_sphere._now().isoformat()}
            if left:
                record["read_from"] = left
            else:
                record.pop("read_from", None)
            records.append(record)
    if changed:
        update: Dict[str, Any] = {"record_history": records, "updated_at": roc_sphere._now()}
        # the company's "last meeting" date that came from a wrong paper goes back to the latest one still recorded
        for kind, field in (("board", "last_board_meeting_date"), ("agm", "last_agm_date")):
            days = {m["date"] for m in removed if m["kind"] == kind}
            if str(company.get(field) or "")[:10] in days:
                left_days = [str(r.get("meeting_date"))[:10] for r in records
                             if r.get("meeting_type") == kind and str(r.get("meeting_date"))[:10] <= date.today().isoformat()]
                update[field] = max(left_days) if left_days else None
        await roc_sphere.COMPANIES.update_one({"id": company_id}, {"$set": update})
    return {"removed": removed}
