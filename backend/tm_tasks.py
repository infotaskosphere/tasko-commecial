"""Trademark Sphere — turn an examination-reply deadline, hearing or renewal into a Taskosphere task.

Only for licensees who bought both Taskosphere and CompliGenie (the licence is checked here, not just hidden in the UI)."""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import _calendar_events, _need_view

logger = logging.getLogger("tm_tasks")
router = APIRouter(prefix="/api/trademark-sphere/tasks", tags=["Trademark Tasks"])
IST = ZoneInfo("Asia/Kolkata")
REQUIRED = ("taskosphere", "compliance")           # Taskosphere and CompliGenie
LEAD_DAYS = {"reply": 7, "renewal": 30}             # start early on replies and renewals; a hearing is on the day
TITLES = {"reply": "File reply to examination report", "hearing": "Attend hearing", "renewal": "Renew trade mark"}


def licensed_modules(user: User) -> set:
    out = set()
    for raw in getattr(user, "licensed_modules", None) or []:
        key = str(raw or "").strip().lower().replace("-", "_")
        out.add({"tasks": "taskosphere", "compligenie": "compliance"}.get(key, key))
    return out


def tasks_enabled(user: User) -> bool:
    """Both modules must be on the licence. The platform owner's own workspace is not a licensee and always has both."""
    try:
        from backend.platform_owner import is_platform_owner
        if is_platform_owner(user):
            return True
    except Exception:
        pass
    return all(m in licensed_modules(user) for m in REQUIRED)


def _need_enabled(user: User):
    if not tasks_enabled(user):
        raise HTTPException(403, "Creating tasks from Trademark Sphere needs both Taskosphere and CompliGenie on your licence.")


def due_for(kind: str, when: date, today: date) -> date:
    lead = LEAD_DAYS.get(kind, 0)
    return max(when - timedelta(days=lead), today) if lead else when


async def _live_link(tm_id: str, kind: str, when: str) -> Optional[Dict[str, Any]]:
    link = await db.tm_task_links.find_one({"tm_id": tm_id, "kind": kind, "date": when}, {"_id": 0})
    if link and await db.tasks.find_one({"id": link["task_id"]}, {"_id": 0, "id": 1}):
        return link
    if link:                                           # the task was deleted: forget the link so one can be created again
        await db.tm_task_links.delete_one({"id": link["id"]})
    return None


@router.get("/enabled")
async def enabled(user: User = Depends(get_current_user)):
    return {"enabled": tasks_enabled(user)}


@router.get("/links")
async def links(tm_ids: str = Query("", max_length=4000), user: User = Depends(get_current_user)):
    """Which of these marks already have tasks: {tm_id: [{kind, date, task_id}]}. Empty when the feature is off."""
    _need_view(user)
    ids = [i for i in tm_ids.split(",") if i][:200]
    if not ids or not tasks_enabled(user):
        return {"links": {}}
    out: Dict[str, List[Dict[str, Any]]] = {}
    async for l in db.tm_task_links.find({"tm_id": {"$in": ids}}, {"_id": 0}):
        out.setdefault(l["tm_id"], []).append({"kind": l["kind"], "date": l["date"], "task_id": l["task_id"]})
    return {"links": out}


class TaskIn(BaseModel):
    tm_id: str = Field(..., min_length=1, max_length=80)
    kind: str = Field("reply", pattern="^(reply|hearing|renewal|other)$")
    date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")      # the deadline or hearing date; found from the calendar when empty
    title: str = Field("", max_length=200)
    assigned_to: Optional[str] = Field(None, max_length=80)
    due_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # overrides the suggested due date


@router.post("")
async def create(body: TaskIn, user: User = Depends(get_current_user)):
    _need_view(user)
    _need_enabled(user)
    m = await db.trademark_sphere.find_one({"id": body.tm_id}, {"_id": 0, "word_mark": 1, "application_number": 1, "client_id": 1, "client_name": 1})
    if not m:
        raise HTTPException(404, "Application not found.")
    today = datetime.now(IST).date()
    when = body.date
    if not when:
        evs = [e for e in await _calendar_events(today) if e.get("tm_id") == body.tm_id and e["kind"] == body.kind and e["days_left"] >= 0]
        if not evs:
            raise HTTPException(400, "There is no upcoming date of this kind for this application. Pick a date.")
        when = min(evs, key=lambda e: e["date"])["date"]
    existing = await _live_link(body.tm_id, body.kind, when)
    if existing:
        return {"created": False, "task_id": existing["task_id"], "message": "A task for this date already exists."}
    brand = m.get("word_mark") or f"application {m.get('application_number')}"
    ref = f"{brand} (App {m.get('application_number')})"
    title = body.title.strip() or f"{TITLES.get(body.kind, 'Trademark task')}: {ref}"
    due = body.due_date or due_for(body.kind, date.fromisoformat(when), today).isoformat()
    from backend.modules.taskosphere.tasks.models_tasks import TaskCreate
    from backend.server_modules.routes.task_routes import create_task
    desc = (f"{TITLES.get(body.kind, 'Trademark task')} for {ref}"
            + (f", client {m['client_name']}" if m.get("client_name") else "")
            + f". Deadline / date: {datetime.fromisoformat(when).strftime('%d %b %Y')}. Created from Trademark Sphere.")
    task = await create_task(TaskCreate(title=title, description=desc, assigned_to=body.assigned_to or user.id,
                                        due_date=due, priority="high" if body.kind in ("reply", "hearing") else "medium",
                                        client_id=m.get("client_id") or None, type="trademark"), user)
    await db.tm_task_links.insert_one({"id": str(uuid.uuid4()), "tm_id": body.tm_id, "kind": body.kind, "date": when,
                                       "task_id": task.id, "created_by": str(user.id), "created_at": datetime.now(IST).isoformat()})
    return {"created": True, "task_id": task.id, "title": title, "due_date": due}
