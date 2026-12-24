"""Leads and attendance counts for the Dashboard's "7 Days Trend" card (GET /api/dashboard/activity-trend).

Each figure follows what the person may already see: leads as on the Leads page, attendance as on the
Attendance page. A figure the person may not see is returned as null, so the card leaves that line out.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from backend.dependencies import (
    assert_module_permission,
    build_attendance_query,
    check_module_permission,
    db,
    get_same_department_user_ids,
    get_user_permissions,
)
from backend.leads import _build_lead_query

router = APIRouter()
IST = ZoneInfo("Asia/Kolkata")


def _ist_day(value) -> str:
    """Stored datetime or ISO text (UTC when it has no zone) -> calendar day in India."""
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).date().isoformat()


def _may_see_leads(user) -> bool:
    if user.role != "admin" and getattr(user, "company_id", None):
        if get_user_permissions(user).get("can_access_proposals") is not True:
            return False
    try:
        assert_module_permission(user, "leads", "view")
    except Exception:
        return False
    return True


@router.get("/dashboard/activity-trend")
async def activity_trend(current_user=Depends(check_module_permission("tasks", "view"))):
    today = datetime.now(IST).date()
    days = [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]

    added = closed = None
    if _may_see_leads(current_user):
        added = dict.fromkeys(days, 0)
        closed = dict.fromkeys(days, 0)
        leads = await db.leads.find(
            _build_lead_query(current_user),
            {"_id": 0, "status": 1, "created_at": 1, "updated_at": 1, "closed_at": 1},
        ).to_list(length=20000)
        for lead in leads:
            day = _ist_day(lead.get("created_at"))
            if day in added:
                added[day] += 1
            if lead.get("status") == "won":
                # closed_at is stamped when a lead is won; older wins only have their last update.
                day = _ist_day(lead.get("closed_at") or lead.get("updated_at"))
                if day in closed:
                    closed[day] += 1

    department = None
    if current_user.role == "manager":
        department = await get_same_department_user_ids(current_user.id)
    query = {**build_attendance_query(current_user, department_user_ids=department), "date": {"$in": days}}
    rows = await db.attendance.find(query, {"_id": 0, "user_id": 1, "date": 1, "punch_in": 1}).to_list(length=20000)
    present = {day: set() for day in days}
    for row in rows:
        if row.get("punch_in") and row.get("date") in present:
            present[row["date"]].add(row.get("user_id"))

    return {
        "days": [
            {
                "date": day,
                "leads_added": None if added is None else added[day],
                "leads_closed": None if closed is None else closed[day],
                "present": len(present[day]),
            }
            for day in days
        ]
    }
