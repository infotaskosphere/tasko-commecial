"""Board meetings recorded in ROC Yearly Compliance, handed to the annual filing papers (ROC Sphere).

A meeting counts once its Board Resolution or Minutes have been prepared, or it was entered by hand in Record
History; a notice alone only means it is planned. Nothing is stored here: it is read from the company's own register.
Plain JSON over /api/roc-sphere/meeting-link.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import roc_sphere
from backend.dependencies import check_module_permission
from backend.models import User
from backend.roc_errors import ExplainedRoute
from backend.roc_parts import need_part, part_of

router = APIRouter(prefix="/roc-sphere/meeting-link", tags=["ROC meeting link"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")
MAX_MEETINGS = 20


def _day(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def held(record: Dict[str, Any]) -> bool:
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
    for record in records:
        day = _day(record.get("meeting_date"))
        if not day or not held(record):
            continue
        kind = record.get("meeting_type")
        if kind == "agm" and end < day <= date(fy + 1, 12, 31):
            agms.append(day)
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
    return {"fy": fy, "meetings": meetings[:MAX_MEETINGS], "agm_date": max(agms).isoformat() if agms else ""}


@router.get("/{company_id}")
async def linked_meetings(company_id: str, fy: int = Query(..., ge=2000, le=2100), user: User = Depends(VIEW)):
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    need_part(user, part_of(company.get("category")), "view")
    return from_register(list(company.get("record_history") or []), fy)
