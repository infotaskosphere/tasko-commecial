"""Pop-up alerts for the OneNexa desktop software: new tasks given to the person and their reminders falling due.

The software asks every few seconds for what is new since its last question (`GET /desktop/alerts?since=...`) and
shows each item in its own corner pop-up with a sound (onenexa_offline-software `src/main/alerts.js`). Asking does not
change anything: the website's own reminder pop-ups (`/reminders/due-popups`, which marks reminders as shown) keep
working as before.

Self-contained, plain JSON: it can later run inside the desktop software unchanged.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import Depends, Query

from backend.dependencies import db, get_current_user
from backend.desktop_agent import router as desktop_router
from backend.models import User

MAX_LOOKBACK = timedelta(hours=12)      # a computer that was off all night does not replay the whole day
LIMIT = 20


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat()


@desktop_router.get("/alerts")
async def desktop_alerts(since: Optional[str] = Query(None), current_user: User = Depends(get_current_user)):
    """New tasks assigned to the person (by someone else) and reminders due, since `since`. Without `since`, only the
    starting point is returned, so a newly started computer does not pop up old items."""
    now = datetime.now(timezone.utc)
    start = _when(since)
    if start is None:
        return {"now": _iso(now), "alerts": []}
    start = max(start, now - MAX_LOOKBACK)
    me = str(current_user.id)
    alerts: List[dict] = []

    tasks = await db.tasks.find(
        {"$or": [{"assigned_to": me}, {"sub_assignees": me}], "created_by": {"$ne": me}},
        {"_id": 0, "id": 1, "title": 1, "created_at": 1, "created_by_name": 1, "due_date": 1, "priority": 1, "client_name": 1},
    ).sort("created_at", -1).limit(50).to_list(50)
    for t in tasks:
        at = _when(t.get("created_at"))
        if at and start < at <= now:
            who = t.get("created_by_name")
            due = _when(t.get("due_date"))
            bits = [f"From {who}" if who else None, t.get("client_name"),
                    f"Due {due.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime('%d %b')}" if due else None]
            alerts.append({"kind": "task", "id": t.get("id"), "title": t.get("title") or "New task",
                           "text": " · ".join(b for b in bits if b), "priority": t.get("priority"), "at": _iso(at), "link": "/tasks"})

    reminders = await db.reminders.find(
        {"user_id": me, "is_dismissed": {"$ne": True}, "remind_at": {"$lte": _iso(now)}},
        {"_id": 0, "id": 1, "title": 1, "description": 1, "remind_at": 1},
    ).sort("remind_at", -1).limit(50).to_list(50)
    for r in reminders:
        at = _when(r.get("remind_at"))
        if at and start < at <= now:
            alerts.append({"kind": "reminder", "id": r.get("id"), "title": r.get("title") or "Reminder",
                           "text": r.get("description") or "", "at": _iso(at), "link": "/reminders"})

    alerts.sort(key=lambda a: a["at"])
    return {"now": _iso(now), "alerts": alerts[-LIMIT:]}
