"""Trademark Sphere — task boards: Kanban boards per IP workflow, with custom columns, custom fields and SLA tracking.

The last column of a board is its "done" column. A card with a due date is on track, approaching (due within 2 days), or
overdue; an overdue card escalates once to the managers.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import _clean, _iso, _need_view, _notify_managers

router = APIRouter(prefix="/api/trademark-sphere/board", tags=["Trademark Board"])
IST = ZoneInfo("Asia/Kolkata")
APPROACHING_DAYS = 2

TEMPLATES: Dict[str, Dict[str, Any]] = {
    "tm_filing": {"name": "TM Filing", "columns": ["Search & clearance", "Drafting", "Client approval", "Filed", "Examination", "Accepted"]},
    "fer_response": {"name": "FER Response", "columns": ["FER received", "Drafting reply", "Client review", "Reply filed", "Hearing", "Resolved"]},
    "opposition": {"name": "Opposition", "columns": ["Notice received", "Counter-statement", "Evidence", "Hearing", "Decision"]},
    "renewal": {"name": "Renewal", "columns": ["Due soon", "Client confirmed", "TM-12 prepared", "Filed", "Renewed"]},
    "hearing": {"name": "Hearing preparation", "columns": ["Scheduled", "Brief ready", "Attended", "Order received"]},
    "assignment": {"name": "Assignment / Change of name", "columns": ["Documents", "Drafting", "Filed", "Recorded"]},
    "rectification": {"name": "Rectification", "columns": ["Analysis", "Drafting", "Filed", "Hearing", "Order"]},
    "licence": {"name": "Registered user / Licence", "columns": ["Agreement", "Drafting", "Filed", "Recorded"]},
    "design": {"name": "Design registration", "columns": ["Search", "Drawings", "Filed", "Examination", "Registered"]},
    "copyright": {"name": "Copyright registration", "columns": ["Documents", "Filed", "Diary number", "Registered"]},
    "blank": {"name": "Blank board", "columns": ["To do", "In progress", "Done"]},
}
FIELD_KEYS = ("application_number", "class_number", "jurisdiction", "attorney", "fee")


class BoardIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    template: str = Field("blank", max_length=30)
    columns: Optional[List[str]] = Field(None, max_length=12)


class CardIn(BaseModel):
    board_id: str = Field(..., max_length=60)
    title: str = Field(..., min_length=1, max_length=160)
    column: Optional[str] = Field(None, max_length=60)
    tm_id: Optional[str] = Field(None, max_length=60)
    assignee: str = Field("", max_length=80)
    due_date: Optional[str] = Field(None, max_length=10)
    note: str = Field("", max_length=1000)
    fields: Dict[str, str] = Field(default_factory=dict)


class MoveIn(BaseModel):
    column: str = Field(..., max_length=60)


def sla_state(card: Dict[str, Any], columns: List[str], today: date) -> str:
    if columns and card.get("column") == columns[-1]:
        return "done"
    due = _iso(card.get("due_date"))
    if not due:
        return "none"
    if due < today:
        return "overdue"
    return "approaching" if (due - today).days <= APPROACHING_DAYS else "on_track"


def _cols(cols: Optional[List[str]], fallback: List[str]) -> List[str]:
    out = []
    for c in cols or fallback:
        c = (c or "").strip()[:60]
        if c and c not in out:
            out.append(c)
    if len(out) < 2:
        raise HTTPException(400, "A board needs at least two different columns.")
    return out


def _clean_fields(f: Dict[str, str]) -> Dict[str, str]:
    return {k: str(v)[:100] for k, v in (f or {}).items() if k in FIELD_KEYS and str(v).strip()}


@router.get("/templates")
async def templates(user: User = Depends(get_current_user)):
    _need_view(user)
    return {"templates": [{"id": k, **v} for k, v in TEMPLATES.items()]}


@router.get("/boards")
async def boards(user: User = Depends(get_current_user)):
    _need_view(user)
    today = datetime.now(IST).date()
    out = []
    async for b in db.tm_boards.find({}, {"_id": 0}).sort("created_at", 1):
        cards = [c async for c in db.tm_cards.find({"board_id": b["id"]}, {"_id": 0})]
        states = [sla_state(c, b["columns"], today) for c in cards]
        out.append({**b, "cards": len(cards), "overdue": states.count("overdue")})
    if not out:                                    # first visit: start with the usual filing board
        t = TEMPLATES["tm_filing"]
        doc = {"id": str(uuid.uuid4()), "name": t["name"], "template": "tm_filing", "columns": list(t["columns"]), "created_at": datetime.now(IST).isoformat()}
        await db.tm_boards.insert_one(dict(doc))
        out.append({**doc, "cards": 0, "overdue": 0})
    return {"boards": out}


@router.post("/boards")
async def create_board(body: BoardIn, user: User = Depends(get_current_user)):
    _need_view(user)
    t = TEMPLATES.get(body.template) or TEMPLATES["blank"]
    doc = {"id": str(uuid.uuid4()), "name": body.name.strip(), "template": body.template if body.template in TEMPLATES else "blank",
           "columns": _cols(body.columns, t["columns"]), "created_at": datetime.now(IST).isoformat()}
    await db.tm_boards.insert_one(dict(doc))
    return doc


@router.put("/boards/{board_id}")
async def update_board(board_id: str, body: BoardIn, user: User = Depends(get_current_user)):
    _need_view(user)
    b = await db.tm_boards.find_one({"id": board_id})
    if not b:
        raise HTTPException(404, "Board not found.")
    cols = _cols(body.columns, b["columns"])
    # a card whose column was removed or renamed away goes to the first column, so nothing disappears
    await db.tm_cards.update_many({"board_id": board_id, "column": {"$nin": cols}}, {"$set": {"column": cols[0]}})
    await db.tm_boards.update_one({"id": board_id}, {"$set": {"name": body.name.strip(), "columns": cols}})
    return {"ok": True, "columns": cols}


@router.delete("/boards/{board_id}")
async def delete_board(board_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_boards.delete_one({"id": board_id})
    if not res.deleted_count:
        raise HTTPException(404, "Board not found.")
    await db.tm_cards.delete_many({"board_id": board_id})
    return {"ok": True}


@router.get("/boards/{board_id}/cards")
async def cards(board_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    b = await db.tm_boards.find_one({"id": board_id}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Board not found.")
    today = datetime.now(IST).date()
    rows = []
    async for c in db.tm_cards.find({"board_id": board_id}, {"_id": 0}).sort("created_at", 1):
        due = _iso(c.get("due_date"))
        rows.append({**c, "sla": sla_state(c, b["columns"], today), "days_left": (due - today).days if due else None})
    return {"board": b, "cards": rows}


@router.post("/cards")
async def create_card(body: CardIn, user: User = Depends(get_current_user)):
    _need_view(user)
    b = await db.tm_boards.find_one({"id": body.board_id})
    if not b:
        raise HTTPException(404, "Board not found.")
    if body.due_date and not _iso(body.due_date):
        raise HTTPException(400, "Due date must be YYYY-MM-DD.")
    col = body.column if body.column in b["columns"] else b["columns"][0]
    doc = {"id": str(uuid.uuid4()), "board_id": body.board_id, "title": body.title.strip(), "column": col, "tm_id": body.tm_id or None,
           "assignee": body.assignee.strip(), "due_date": (body.due_date or "")[:10] or None, "note": body.note.strip(),
           "fields": _clean_fields(body.fields), "created_at": datetime.now(IST).isoformat(), "created_by": getattr(user, "id", None)}
    if body.tm_id:                                  # fill the application number and class from the linked mark
        m = await db.trademark_sphere.find_one({"id": body.tm_id}, {"_id": 0, "application_number": 1, "class_number": 1})
        for k in ("application_number", "class_number"):
            if m and m.get(k) and k not in doc["fields"]:
                doc["fields"][k] = str(m[k])
    await db.tm_cards.insert_one(dict(doc))
    return doc


@router.put("/cards/{card_id}")
async def update_card(card_id: str, body: CardIn, user: User = Depends(get_current_user)):
    _need_view(user)
    b = await db.tm_boards.find_one({"id": body.board_id})
    if not b:
        raise HTTPException(404, "Board not found.")
    if body.due_date and not _iso(body.due_date):
        raise HTTPException(400, "Due date must be YYYY-MM-DD.")
    patch = {"title": body.title.strip(), "assignee": body.assignee.strip(), "due_date": (body.due_date or "")[:10] or None,
             "note": body.note.strip(), "fields": _clean_fields(body.fields), "tm_id": body.tm_id or None, "escalated_at": None}
    if body.column in b["columns"]:
        patch["column"] = body.column
    res = await db.tm_cards.update_one({"id": card_id, "board_id": body.board_id}, {"$set": patch})
    if not res.matched_count:
        raise HTTPException(404, "Card not found.")
    return {"ok": True}


@router.post("/cards/{card_id}/move")
async def move_card(card_id: str, body: MoveIn, user: User = Depends(get_current_user)):
    _need_view(user)
    c = await db.tm_cards.find_one({"id": card_id})
    b = await db.tm_boards.find_one({"id": c["board_id"]}) if c else None
    if not c or not b:
        raise HTTPException(404, "Card not found.")
    if body.column not in b["columns"]:
        raise HTTPException(400, "That column is not on this board.")
    await db.tm_cards.update_one({"id": card_id}, {"$set": {"column": body.column, "moved_at": datetime.now(IST).isoformat()}})
    return {"ok": True}


@router.delete("/cards/{card_id}")
async def delete_card(card_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_cards.delete_one({"id": card_id})
    if not res.deleted_count:
        raise HTTPException(404, "Card not found.")
    return {"ok": True}


async def escalate_overdue_cards(today: Optional[date] = None) -> int:
    """Tell the managers once about each overdue card; editing the card (new due date) re-arms it."""
    today = today or datetime.now(IST).date()
    n = 0
    async for b in db.tm_boards.find({}, {"_id": 0}):
        async for c in db.tm_cards.find({"board_id": b["id"], "escalated_at": {"$in": [None, ""]}}, {"_id": 0}):
            if sla_state(c, b["columns"], today) != "overdue":
                continue
            await db.tm_cards.update_one({"id": c["id"]}, {"$set": {"escalated_at": today.isoformat()}})
            await _notify_managers(f"Overdue task: {c['title']}",
                                   f"'{c['title']}' on the {b['name']} board was due {c['due_date']} and is still in '{c['column']}'"
                                   f"{' (' + c['assignee'] + ')' if c.get('assignee') else ''}.")
            n += 1
    return n
