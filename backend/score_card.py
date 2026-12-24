"""Staff score card: one calculation for the rankings and for "how you got these points".

The same records produce the rank, the points and the evidence shown when a card
is opened, so the three can never disagree.

Weights: attendance 25, work hours 20, task completion 25, on-time work 15,
timely punch-in 15; minus 2 per absence (at most 10); plus a small bonus for
hours beyond the monthly target.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from backend import dependencies as _dependencies
from backend.attendance_rules import is_working_day
from backend.dependencies import db
from backend.platform_owner import is_platform_owner
from backend.server_modules.helpers import IST, safe_dt
from backend.tenant_runtime import reset_tenant_company_ids, set_tenant_company_ids, tenant_company_ids

MONTHLY_HOURS_TARGET = float(os.environ.get("MONTHLY_HOURS_TARGET", 180))
HOURS_BONUS_POINTS_PER_HOUR = float(os.environ.get("HOURS_BONUS_POINTS_PER_HOUR", 0.1))
HOURS_BONUS_POINTS_MAX = float(os.environ.get("HOURS_BONUS_POINTS_MAX", 5))
PRESENT_STATUSES = {"present", "half_day", "wfh", "late"}


@contextlib.asynccontextmanager
async def licensee_scope(user):
    """Count every legal company of the licensee, whoever is looking.

    A licensee may keep several companies, and staff are only scoped to their
    own. Without this a rank depended on who opened the page first. Yields the
    filter to add to each query (empty for the Platform Owner and legacy logins).
    """
    customer = str(getattr(user, "commercial_customer_id", "") or "").strip()
    if not customer or customer == "platform-owner" or is_platform_owner(user):
        yield {}
        return
    raw_db = getattr(_dependencies, "_raw_db", db)
    rows = await raw_db.companies.find(
        {"$or": [{"commercial_customer_id": customer}, {"id": customer}]},
        {"_id": 0, "id": 1, "commercial_customer_id": 1, "is_platform_owner_workspace": 1},
    ).to_list(200)
    ids = {str(getattr(user, "company_id", "") or "").strip(), *tenant_company_ids()}
    ids.update(
        str(row.get("id") or "").strip()
        for row in rows
        if row.get("is_platform_owner_workspace") is not True
        and str(row.get("commercial_customer_id") or customer) == customer
    )
    ids.discard("")
    if not ids:
        yield {}
        return
    token = set_tenant_company_ids(ids)
    try:
        yield {"company_id": {"$in": sorted(ids)}}
    finally:
        reset_tenant_company_ids(token)


def period_start(period: str, now: datetime) -> datetime:
    if period == "weekly":
        return now - timedelta(days=7)
    if period == "all_time":
        return datetime(2024, 1, 1, tzinfo=timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _ist(value) -> Optional[datetime]:
    parsed = safe_dt(value)
    return parsed.astimezone(IST) if parsed else None


def _due_day(value) -> Optional[str]:
    """The date of a due value that names a day, not a time of day."""
    if isinstance(value, datetime):
        return value.date().isoformat() if (value.hour, value.minute, value.second) == (0, 0, 0) else None
    text = str(value or "")
    if len(text) == 10 or text[11:19] == "00:00:00":
        return text[:10] if safe_dt(text[:10]) else None
    return None


def finished_on_time(due, completed) -> Optional[bool]:
    """None when there is no usable due date. Finishing ON the due date is on time."""
    if not safe_dt(due):
        return None
    done = _ist(completed)
    if not done:
        return False
    day = _due_day(due)
    if day:
        return done.date().isoformat() <= day
    return done <= safe_dt(due)


def _percent(part: float, whole: float) -> float:
    return round(min(part / whole * 100, 100), 1) if whole else 0.0


def _day(value) -> str:
    return str(value or "")[:10]


def score_user(*, attendance, desktop_logs, tasks, todos, holidays, start: date, today: date) -> dict:
    """Numbers and evidence for one person. Pure: everything it needs is passed in."""
    # One row per date; a punched-in row beats an automatic "absent" one.
    by_date: dict[str, dict] = {}
    for row in attendance:
        day = _day(row.get("date"))
        if day not in by_date or row.get("status") in PRESENT_STATUSES:
            by_date[day] = row

    working_days = []
    cursor = start
    while cursor <= today:
        # Today only counts once something is recorded for it.
        if is_working_day(cursor, holidays) and (cursor < today or cursor.isoformat() in by_date):
            working_days.append(cursor.isoformat())
        cursor += timedelta(days=1)

    present = [row for row in by_date.values() if row.get("status") in PRESENT_STATUSES]
    absent = [row for row in by_date.values() if row.get("status") == "absent"]
    attendance_percent = _percent(len(present), max(len(working_days), 1))
    on_time_days = len([row for row in present if not row.get("is_late", False)])
    timely_percent = _percent(on_time_days, len(present))

    desktop_hours = round(sum(a.get("activeSeconds", 0) or 0 for a in desktop_logs) / 3600, 1)
    punched_hours = round(sum(row.get("duration_minutes", 0) or 0 for row in present) / 60, 1)
    hours = desktop_hours if desktop_logs else punched_hours

    work = []
    for kind, rows, is_done in (
        ("task", tasks, lambda r: r.get("status") == "completed"),
        ("todo", todos, lambda r: bool(r.get("is_completed"))),
    ):
        for row in rows:
            done = is_done(row)
            completed = (row.get("completed_at") or (row.get("updated_at") if kind == "task" else None)) if done else None
            work.append({
                "kind": kind,
                "title": str(row.get("title") or "Untitled"),
                "done": done,
                "due_date": _day(row.get("due_date")) or None,
                "completed_on": (_ist(completed).date().isoformat() if _ist(completed) else None),
                "on_time": finished_on_time(row.get("due_date"), completed) if done else None,
            })

    done_count = len([w for w in work if w["done"]])
    completion_percent = _percent(done_count, len(work))
    judged = [w for w in work if w["on_time"] is not None]
    on_time_count = len([w for w in judged if w["on_time"]])
    ontime_percent = _percent(on_time_count, len(judged))

    hours_ratio = min(hours / MONTHLY_HOURS_TARGET, 1) if hours else 0
    extra_hours = max(0.0, hours - MONTHLY_HOURS_TARGET)
    bonus = round(min(extra_hours * HOURS_BONUS_POINTS_PER_HOUR, HOURS_BONUS_POINTS_MAX), 2)
    penalty = min(len(absent) * 2, 10)

    parts = [
        {"key": "attendance", "label": "Attendance", "percent": attendance_percent, "weight": 25,
         "how": f"Present {len(present)} of {len(working_days)} working days"},
        {"key": "hours", "label": "Work Hours", "percent": round(hours_ratio * 100, 1), "weight": 20,
         "how": f"{hours} of {MONTHLY_HOURS_TARGET:g} hours "
                f"({'desktop app activity' if desktop_logs else 'punch-in to punch-out'})"},
        {"key": "tasks", "label": "Task Completion", "percent": completion_percent, "weight": 25,
         "how": f"{done_count} of {len(work)} tasks and to-dos completed (all time)"},
        {"key": "ontime", "label": "On-Time Work", "percent": ontime_percent, "weight": 15,
         "how": f"{on_time_count} of {len(judged)} finished by their due date (all time)"},
        {"key": "punchin", "label": "Timely Punch-in", "percent": timely_percent, "weight": 15,
         "how": f"On time {on_time_days} of {len(present)} days present"},
    ]
    for part in parts:
        part["points"] = round(part["percent"] * part["weight"] / 100, 2)
    earned = sum(part["percent"] * part["weight"] / 100 for part in parts)
    total = round(min(max(earned - penalty, 0) + bonus, 100), 1)

    return {
        "attendance_percent": attendance_percent,
        "total_hours": float(hours),
        "task_completion_percent": completion_percent,
        "todo_ontime_percent": ontime_percent,
        "timely_punchin_percent": timely_percent,
        "overall_score": total,
        "badge": "Star Performer" if total >= 95 else "Top Performer" if total >= 85 else "Good Performer",
        "auto_absent_count": len(absent),
        "discipline_penalty": float(penalty),
        "extra_hours": round(extra_hours, 2),
        "bonus_points": float(bonus),
        "evidence": {
            "parts": parts,
            "earned": round(earned, 2),
            "penalty": penalty,
            "bonus": bonus,
            "total": total,
            "absent_days": sorted(_day(row.get("date")) for row in absent),
            "days": [
                {
                    "date": day,
                    "status": (by_date.get(day) or {}).get("status") or "no record",
                    "late": bool((by_date.get(day) or {}).get("is_late")),
                    "minutes": (by_date.get(day) or {}).get("duration_minutes") or 0,
                }
                for day in sorted(set(working_days) | set(by_date))
            ],
            "work": sorted(work, key=lambda w: (w["done"], w["due_date"] or ""), reverse=True),
        },
    }


async def score_users(user_ids: list[str], period: str, company_filter: dict) -> dict[str, dict]:
    """Fetch once for everybody, then score each person."""
    now = datetime.now(IST)
    start = period_start(period, now)
    dates = {"$gte": start.strftime("%Y-%m-%d"), "$lte": now.strftime("%Y-%m-%d")}
    ids = {"$in": user_ids}

    holidays, attendance, desktop, tasks, todos = await asyncio.gather(
        db.holidays.find({"date": dates, "status": "confirmed", **company_filter}, {"_id": 0, "date": 1}).to_list(2000),
        db.attendance.find(
            {"user_id": ids, "date": dates, **company_filter},
            {"_id": 0, "user_id": 1, "date": 1, "duration_minutes": 1, "is_late": 1, "status": 1},
        ).to_list(100000),
        db.desktop_activity.find(
            {"user_id": ids, "date": dates, **company_filter}, {"_id": 0, "user_id": 1, "activeSeconds": 1},
        ).to_list(100000),
        db.tasks.find(
            {"assigned_to": ids, **company_filter},
            {"_id": 0, "assigned_to": 1, "title": 1, "status": 1, "due_date": 1, "completed_at": 1, "updated_at": 1},
        ).to_list(100000),
        db.todos.find(
            {"user_id": ids, **company_filter},
            {"_id": 0, "user_id": 1, "title": 1, "is_completed": 1, "due_date": 1, "completed_at": 1},
        ).to_list(100000),
    )

    def grouped(rows, key):
        out: dict = {}
        for row in rows:
            out.setdefault(row.get(key), []).append(row)
        return out

    attendance, desktop = grouped(attendance, "user_id"), grouped(desktop, "user_id")
    tasks, todos = grouped(tasks, "assigned_to"), grouped(todos, "user_id")
    holiday_dates = {row.get("date") for row in holidays}
    return {
        uid: score_user(
            attendance=attendance.get(uid, []), desktop_logs=desktop.get(uid, []),
            tasks=tasks.get(uid, []), todos=todos.get(uid, []),
            holidays=holiday_dates, start=start.date(), today=now.date(),
        )
        for uid in user_ids
    }
