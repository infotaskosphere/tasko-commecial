"""Admin → Departments: the one department list every module reads.

Each department carries two codes because the app stores departments in two places:

* ``code``     – short uppercase tag on staff (``users.departments``), due dates, the
                 password vault and the helpdesk directory (e.g. ``IT``, ``MSME``).
* ``task_key`` – lowercase category on tasks / to-dos / client tasks / lead tasks
                 (e.g. ``income_tax``, ``msme_smadhan``).

The ten pre-designed departments are built in. An admin can rename or recolour them,
re-order them, archive them (hidden from every picker; records keep the value and still
show its name) and restore them. Custom departments can be added, edited, archived and
deleted while nothing uses them. Records live in the tenant ``departments`` collection,
which the People Matrix HR department API reads too, so both stay one list.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.governance_core import require_admin_page
from backend.dependencies import db, get_current_user
from backend.models import User

BUILTIN_DEPARTMENTS: list[dict[str, Any]] = [
    {"code": "GST", "task_key": "gst", "name": "GST", "full_name": "GST", "color": "#1E3A8A", "bg": "#EFF6FF"},
    {"code": "IT", "task_key": "income_tax", "name": "IT", "full_name": "Income Tax", "color": "#374151", "bg": "#F9FAFB"},
    {"code": "ACC", "task_key": "accounts", "name": "ACC", "full_name": "Accounts", "color": "#065F46", "bg": "#ECFDF5"},
    {"code": "TDS", "task_key": "tds", "name": "TDS", "full_name": "TDS", "color": "#1F2937", "bg": "#F9FAFB"},
    {"code": "ROC", "task_key": "roc", "name": "ROC", "full_name": "ROC", "color": "#7C2D12", "bg": "#FFF7ED"},
    {"code": "TM", "task_key": "trademark", "name": "TM", "full_name": "Trademark", "color": "#0F766E", "bg": "#F0FDFA"},
    {"code": "MSME", "task_key": "msme_smadhan", "name": "MSME", "full_name": "MSME Smadhan", "color": "#92400E", "bg": "#FFFBEB"},
    {"code": "FEMA", "task_key": "fema", "name": "FEMA", "full_name": "FEMA", "color": "#334155", "bg": "#F8FAFC"},
    {"code": "DSC", "task_key": "dsc", "name": "DSC", "full_name": "DSC", "color": "#3F3F46", "bg": "#FAFAFA"},
    {"code": "OTHER", "task_key": "other", "name": "OTHER", "full_name": "Other", "color": "#475569", "bg": "#F8FAFC"},
]
BUILTIN_CODES = {d["code"] for d in BUILTIN_DEPARTMENTS}

# Colour pairs offered for custom departments (text colour, soft background).
PALETTE: list[tuple[str, str]] = [
    ("#BE185D", "#FDF2F8"), ("#0369A1", "#F0F9FF"), ("#7C3AED", "#F5F3FF"), ("#059669", "#ECFDF5"),
    ("#B45309", "#FFFBEB"), ("#4338CA", "#EEF2FF"), ("#0E7490", "#ECFEFF"), ("#9F1239", "#FFF1F2"),
    ("#4D7C0F", "#F7FEE7"), ("#1D4ED8", "#EFF6FF"),
]
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_EDITABLE = ("name", "full_name", "color", "bg", "is_active", "sort_order", "description", "head_user_id")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", value or "")).strip("_")


def _clean(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k != "_id"}


def merge_departments(stored: list[dict]) -> list[dict]:
    """Built-ins (with any saved overrides) followed by custom departments, in display order."""
    by_code: dict[str, dict] = {}
    custom: list[dict] = []
    for raw in stored or []:
        doc = _clean(raw)
        code = str(doc.get("code") or "").strip().upper()
        if code in BUILTIN_CODES and doc.get("builtin", True) is not False:
            by_code[code] = doc
        else:
            # Custom (or an HR department created without a code): derive stable codes.
            if not code:
                code = _slug(str(doc.get("name") or "")).upper()[:16]
            if not code:
                continue
            custom.append({
                **doc,
                "code": code,
                "task_key": str(doc.get("task_key") or code.lower()),
                "name": doc.get("name") or code,
                "full_name": doc.get("full_name") or doc.get("name") or code,
                "builtin": False,
                "is_active": doc.get("is_active", True) is not False,
            })
    result: list[dict] = []
    for index, base in enumerate(BUILTIN_DEPARTMENTS):
        override = by_code.get(base["code"], {})
        merged = {**base, "id": override.get("id") or f"builtin-{base['code'].lower()}", "builtin": True,
                  "is_active": True, "sort_order": index}
        for key in _EDITABLE:
            if override.get(key) not in (None, ""):
                merged[key] = override[key]
        merged["is_active"] = override.get("is_active", True) is not False
        result.append(merged)
    for offset, doc in enumerate(custom):
        doc.setdefault("sort_order", len(BUILTIN_DEPARTMENTS) + offset)
        if not doc.get("color"):
            doc["color"], doc["bg"] = PALETTE[offset % len(PALETTE)]
        doc.setdefault("bg", "#F8FAFC")
        result.append(doc)
    result.sort(key=lambda d: (float(d.get("sort_order") or 0), str(d.get("name") or "")))
    return result


async def load_departments(database: Any = None) -> list[dict]:
    database = database if database is not None else db
    stored = await database.departments.find({}, {"_id": 0}).to_list(1000)
    return merge_departments(stored)


async def active_task_departments(database: Any = None) -> list[dict]:
    """[{value: task_key, label}] for every active department (Telegram bot keyboards etc.)."""
    try:
        rows = await load_departments(database)
    except Exception:
        rows = merge_departments([])
    return [{"value": d["task_key"], "label": d["name"]} for d in rows if d.get("is_active")]


async def department_label_map(database: Any = None) -> dict[str, str]:
    """code or task_key → friendly name, including archived departments (for display)."""
    try:
        rows = await load_departments(database)
    except Exception:
        rows = merge_departments([])
    labels: dict[str, str] = {}
    for d in rows:
        label = d.get("full_name") or d.get("name") or d["code"]
        labels[d["code"]] = label
        labels[d["task_key"]] = label
    return labels


async def _usage(dept: dict) -> dict[str, int]:
    code, key = dept["code"], dept["task_key"]
    checks = {
        "staff": (db.users, {"$or": [{"departments": code}, {"department_id": code}]}),
        "tasks": (db.tasks, {"category": key}),
        "to-dos": (db.todos, {"category": key}),
        "due dates": (db.due_dates, {"department": code}),
        "vault entries": (db.passwords, {"department": code}),
    }
    out: dict[str, int] = {}
    for label, (collection, query) in checks.items():
        try:
            count = await collection.count_documents(query)
        except Exception:
            count = 0
        if count:
            out[label] = count
    return out


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1, max_length=24)
    full_name: Optional[str] = Field(None, max_length=80)
    color: Optional[str] = None
    bg: Optional[str] = None


class DepartmentPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Optional[str] = Field(None, min_length=1, max_length=24)
    full_name: Optional[str] = Field(None, max_length=80)
    color: Optional[str] = None
    bg: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[float] = None


router = APIRouter(prefix="/api/departments", tags=["Admin — Departments"])


def _find(rows: list[dict], code: str) -> dict:
    wanted = str(code or "").strip().upper()
    for d in rows:
        if d["code"] == wanted or d["task_key"] == str(code or "").strip().lower():
            return d
    raise HTTPException(status_code=404, detail="Department not found")


@router.get("")
async def list_departments(include_archived: bool = True, current_user: User = Depends(get_current_user)):
    rows = await load_departments()
    if not include_archived:
        rows = [d for d in rows if d.get("is_active")]
    return {"departments": rows}


@router.get("/{code}/usage")
async def department_usage(code: str, current_user: User = Depends(require_admin_page("can_view_departments", "delete"))):
    dept = _find(await load_departments(), code)
    return {"code": dept["code"], "usage": await _usage(dept)}


@router.post("", status_code=201)
async def create_department(payload: DepartmentCreate, current_user: User = Depends(require_admin_page("can_view_departments", "create"))):
    name = payload.name.strip()
    base = _slug(name).upper()[:16]
    if not base:
        raise HTTPException(status_code=400, detail="Use letters or numbers in the department name.")
    rows = await load_departments()
    taken_names = {str(d.get("name") or "").strip().lower() for d in rows} | {
        str(d.get("full_name") or "").strip().lower() for d in rows}
    if name.lower() in taken_names or (payload.full_name or "").strip().lower() in (taken_names - {""}):
        raise HTTPException(status_code=409, detail=f"A department called '{name}' already exists.")
    taken_codes = {d["code"] for d in rows} | {d["task_key"].upper() for d in rows}
    code, n = base, 2
    while code in taken_codes:
        code = f"{base[:13]}_{n}"
        n += 1
    custom_count = sum(1 for d in rows if not d.get("builtin"))
    color, bg = PALETTE[custom_count % len(PALETTE)]
    if payload.color and _HEX.match(payload.color):
        color = payload.color
        bg = payload.bg if payload.bg and _HEX.match(payload.bg) else bg
    now = _now()
    doc = {
        "id": str(uuid.uuid4()), "code": code, "task_key": code.lower(), "name": name,
        "full_name": (payload.full_name or "").strip() or name, "color": color, "bg": bg,
        "builtin": False, "is_active": True,
        "sort_order": max([float(d.get("sort_order") or 0) for d in rows] + [0]) + 1,
        "created_by": current_user.id, "created_at": now, "updated_at": now,
    }
    await db.departments.insert_one(dict(doc))
    return _clean(doc)


@router.patch("/{code}")
async def update_department(code: str, payload: DepartmentPatch, current_user: User = Depends(require_admin_page("can_view_departments", "edit"))):
    rows = await load_departments()
    dept = _find(rows, code)
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    for key in ("name", "full_name"):
        if key in updates:
            updates[key] = str(updates[key]).strip()
            if key == "name" and not updates[key]:
                raise HTTPException(status_code=400, detail="Name cannot be empty.")
    for key in ("color", "bg"):
        if key in updates and not _HEX.match(str(updates[key])):
            raise HTTPException(status_code=400, detail=f"{key} must be a colour like #1E3A8A.")
    if "name" in updates:
        clash = [d for d in rows if d["code"] != dept["code"]
                 and str(d.get("name") or "").strip().lower() == updates["name"].lower()]
        if clash:
            raise HTTPException(status_code=409, detail=f"A department called '{updates['name']}' already exists.")
    if updates.get("is_active") is False and sum(1 for d in rows if d.get("is_active")) <= 1:
        raise HTTPException(status_code=400, detail="Keep at least one active department.")
    if not updates:
        return dept
    updates["updated_at"] = _now()
    if dept.get("builtin"):
        await db.departments.update_one(
            {"code": dept["code"]},
            {"$set": updates, "$setOnInsert": {"id": str(uuid.uuid4()), "code": dept["code"], "builtin": True,
                                               "task_key": dept["task_key"], "created_at": updates["updated_at"]}},
            upsert=True,
        )
    else:
        query = {"id": dept["id"]} if dept.get("id") else {"code": dept["code"]}
        await db.departments.update_one(query, {"$set": updates})
    return _find(await load_departments(), dept["code"])


@router.delete("/{code}")
async def delete_department(code: str, current_user: User = Depends(require_admin_page("can_view_departments", "delete"))):
    dept = _find(await load_departments(), code)
    if dept.get("builtin"):
        raise HTTPException(status_code=400, detail="Built-in departments can be archived, not deleted.")
    usage = await _usage(dept)
    if usage:
        summary = ", ".join(f"{n} {label}" for label, n in usage.items())
        raise HTTPException(status_code=409, detail=f"{dept['name']} is still used by {summary}. Archive it instead, "
                                                    "or move those records to another department first.")
    query = {"id": dept["id"]} if dept.get("id") else {"code": dept["code"]}
    await db.departments.delete_one(query)
    return {"deleted": True, "code": dept["code"]}
