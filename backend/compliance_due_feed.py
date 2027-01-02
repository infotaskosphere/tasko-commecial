"""Compliance due dates, shown wherever due dates are.

A compliance's due date lives on the compliance itself; the calendar and the
dashboard used to read only the separate ``due_dates`` list, so it never showed.
These entries are built on each read, never stored, so they cannot drift.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.compliance import get_allowed_categories

IST = ZoneInfo("Asia/Kolkata")
ID_PREFIX = "compliance:"
OPEN_STATUSES = {"not_started", "in_progress"}


def _day(value):
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def in_tracker_scope(user, rows: list, category_map: dict) -> list:
    """The stored due dates of the departments whose compliances this person sees in the tracker."""
    allowed = get_allowed_categories(user)
    if allowed is None:
        return rows
    return [r for r in rows if category_map.get(str(r.get("category") or "OTHER").strip().upper(), "OTHER") in allowed]


async def compliance_due_entries(db, user, listed: list) -> list:
    """Due-date rows for the compliances this user may see and that are not
    already in ``listed`` (the stored due dates)."""
    # the same gate as the Compliance Tracker itself
    perms = getattr(user, "permissions", None)
    if not isinstance(perms, dict):
        perms = perms.model_dump() if hasattr(perms, "model_dump") else {}
    if user.role != "admin" and not perms.get("can_view_compliance", False):
        return []
    query = {"due_date": {"$nin": [None, ""]}}
    allowed = get_allowed_categories(user)
    if allowed is not None:
        query["category"] = {"$in": allowed}
    masters = await db.compliance_masters.find(query, {"_id": 0}).to_list(1000)

    linked = {row.get("id") for row in listed}
    same = {(str(row.get("title", "")).strip().lower(), str(row.get("due_date"))[:10]) for row in listed}
    masters = [
        m for m in masters
        if _day(m.get("due_date"))
        and m.get("calendar_due_date_id") not in linked
        and (str(m.get("name", "")).strip().lower(), str(m["due_date"])[:10]) not in same
    ]
    if not masters:
        return []

    counts: dict = {}
    async for row in db.compliance_assignments.aggregate([
        {"$match": {"compliance_id": {"$in": [m["id"] for m in masters]}}},
        {"$group": {"_id": {"cid": "$compliance_id", "status": "$status"}, "n": {"$sum": 1}}},
    ]):
        total, still_open = counts.get(row["_id"]["cid"], (0, 0))
        counts[row["_id"]["cid"]] = (
            total + row["n"], still_open + (row["n"] if row["_id"]["status"] in OPEN_STATUSES else 0))

    today = datetime.now(IST).date()
    entries = []
    for m in masters:
        total, still_open = counts.get(m["id"], (0, 0))
        day = _day(m["due_date"])
        entries.append({
            "id": f"{ID_PREFIX}{m['id']}",
            "title": m.get("name") or "Compliance",
            "description": m.get("description"),
            "due_date": day.isoformat(),
            "category": m.get("category"),
            "department": m.get("category") or "OTHER",
            # done when closed, or when no client is left to do
            "status": "completed" if m.get("is_closed") or (total and not still_open) else "pending",
            "created_by": m.get("created_by") or "system",
            "days_remaining": (day - today).days,
        })
    return entries
