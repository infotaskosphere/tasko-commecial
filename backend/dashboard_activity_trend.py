"""Leads and attendance counts for the Dashboard's "7 Days Trend" card (GET /api/dashboard/activity-trend).

Each figure counts only records the person may see; without access to other people's, only their own.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend import answer_cache
from fastapi import APIRouter, Depends

from backend.data_scope import explicit_scope
from backend.dependencies import (
    check_module_permission,
    db,
    get_team_user_ids,
    get_user_permissions,
)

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


async def _lead_query(user) -> tuple[dict, bool]:
    """(Mongo filter, own leads only). Everyone's leads only for admins and people given "Lead Management";
    a Self or Team reach chosen under Permission Governance narrows that further."""
    if user.role == "admin":
        return {}, False
    perms = get_user_permissions(user)
    level = explicit_scope(perms, "view")
    if perms.get("can_view_all_leads") is True and level not in ("self", "team"):
        return {}, False
    people = [user.id]
    if level == "team":
        people += [str(i) for i in (await get_team_user_ids(user.id) or []) if i]
    return {"$or": [{"assigned_to": {"$in": people}}, {"created_by": {"$in": people}}]}, level != "team"


async def _attendance_people(user):
    """Whose attendance counts, by the same rule as the Attendance page's history. None = everyone (admins).
    The "Attendance" page permission alone never opens other people's records."""
    if user.role == "admin":
        return None
    perms = get_user_permissions(user)
    others = [str(i) for i in (perms.get("view_other_attendance") or []) if i]
    if user.role == "manager":
        if perms.get("can_view_attendance") is not True:
            return [user.id]
        others += [str(i) for i in (await get_team_user_ids(user.id) or []) if i]
    return list(dict.fromkeys([user.id, *others]))


@router.get("/dashboard/activity-trend")
async def activity_trend(current_user=Depends(check_module_permission("tasks", "view"))):
    return await answer_cache.answer(
        db, "activity_trend", current_user, ("leads", "attendance", "users"),
        lambda: _activity_trend(current_user), ttl=120)


async def _activity_trend(current_user):
    today = datetime.now(IST).date()
    days = [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]

    added = dict.fromkeys(days, 0)
    closed = dict.fromkeys(days, 0)
    lead_query, own_leads = await _lead_query(current_user)
    leads = await db.leads.find(
        lead_query,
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

    people = await _attendance_people(current_user)
    query = {"date": {"$in": days}}
    if people is not None:
        query["user_id"] = {"$in": people}
    rows = await db.attendance.find(query, {"_id": 0, "user_id": 1, "date": 1, "punch_in": 1, "is_late": 1}).to_list(length=20000)
    present = {day: set() for day in days}
    late = {day: set() for day in days}
    for row in rows:
        if row.get("punch_in") and row.get("date") in present:
            present[row["date"]].add(row.get("user_id"))
            if row.get("is_late"):
                late[row["date"]].add(row.get("user_id"))

    return {
        "own_leads_only": own_leads,
        "own_attendance_only": people == [current_user.id],
        "days": [
            {"date": day, "leads_added": added[day], "leads_closed": closed[day], "present": len(present[day]),
             "late": len(late[day])}
            for day in days
        ],
    }
