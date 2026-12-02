"""People Matrix → Performance: reviews and scores for staff.

A review rates one employee for one period against a set of criteria (1–5 each); the
overall score is their average. Reviews start as drafts, are shared with the employee,
who can add a comment and acknowledge them.

Access (People Matrix → Performance page, Permission Matrix):
* view   – see reviews you wrote, your own shared reviews, and the reviews of people
           your data visibility covers (admins: everyone).
* create / edit / delete – write reviews (edit/delete: your own, or any as admin).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.dependencies import db, create_audit_log
from backend.governance_core import get_visibility_scope, has_action_access, require_action, require_page
from backend.models import User

MODULE, VIEW, MANAGE = "people_matrix", "can_view_performance", "can_manage_performance"

DEFAULT_CRITERIA = [
    "Quality of work", "Productivity & timeliness", "Job knowledge", "Communication",
    "Teamwork", "Initiative & ownership", "Client handling", "Attendance & punctuality",
]
REVIEW_TYPES = {"monthly", "quarterly", "half_yearly", "annual", "probation", "adhoc"}
STATUSES = {"draft", "shared", "acknowledged"}


def rating_label(score: Optional[float]) -> str:
    if score is None:
        return "Not rated"
    if score >= 4.5:
        return "Outstanding"
    if score >= 3.5:
        return "Exceeds expectations"
    if score >= 2.5:
        return "Meets expectations"
    if score >= 1.5:
        return "Needs improvement"
    return "Unsatisfactory"


class Rating(BaseModel):
    model_config = ConfigDict(extra="ignore")
    criterion: str = Field(..., min_length=1, max_length=80)
    score: float = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    employee_id: str
    period: str = Field(..., min_length=1, max_length=40)
    review_type: str = "quarterly"
    review_date: Optional[str] = None
    ratings: List[Rating] = Field(default_factory=list)
    strengths: Optional[str] = Field(None, max_length=4000)
    improvements: Optional[str] = Field(None, max_length=4000)
    goals: Optional[str] = Field(None, max_length=4000)
    status: str = "draft"


class ReviewPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")
    period: Optional[str] = Field(None, min_length=1, max_length=40)
    review_type: Optional[str] = None
    review_date: Optional[str] = None
    ratings: Optional[List[Rating]] = None
    strengths: Optional[str] = Field(None, max_length=4000)
    improvements: Optional[str] = Field(None, max_length=4000)
    goals: Optional[str] = Field(None, max_length=4000)
    status: Optional[str] = None


class AcknowledgeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    comment: Optional[str] = Field(None, max_length=2000)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _overall(ratings: List[Dict[str, Any]]) -> Optional[float]:
    scores = [float(r["score"]) for r in ratings if r.get("score") is not None]
    return round(sum(scores) / len(scores), 2) if scores else None


def _is_admin(user: User) -> bool:
    return getattr(user, "role", None) == "admin"


def _clean(doc: Optional[dict]) -> Optional[dict]:
    if doc is None:
        return None
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["rating_label"] = rating_label(out.get("overall_score"))
    return out


async def _visible_employee_ids(user: User) -> Optional[set]:
    """None = everyone; otherwise the employees whose reviews this user may see."""
    if _is_admin(user):
        return None
    scope = get_visibility_scope(user, "performance")
    name, selected = scope.get("scope"), list(scope.get("selected") or [])
    if name == "organization":
        return None
    ids: set = set()
    if name == "selected_users":
        ids.update(selected)
    elif name == "selected_departments" and selected:
        rows = await db.users.find({"departments": {"$in": selected}}, {"_id": 0, "id": 1}).to_list(2000)
        ids.update(r["id"] for r in rows)
    # Managers also see their direct reports.
    if getattr(user, "role", None) == "manager":
        rows = await db.users.find({"reporting_manager_id": user.id}, {"_id": 0, "id": 1}).to_list(2000)
        ids.update(r["id"] for r in rows)
    return ids


async def _can_see(user: User, review: dict) -> bool:
    if _is_admin(user) or review.get("reviewer_id") == user.id:
        return True
    if review.get("employee_id") == user.id:
        return review.get("status") in {"shared", "acknowledged"}
    visible = await _visible_employee_ids(user)
    return visible is None or review.get("employee_id") in visible


async def _employee(employee_id: str) -> dict:
    emp = await db.users.find_one({"id": employee_id}, {"_id": 0, "id": 1, "full_name": 1, "email": 1,
                                                        "departments": 1, "designation": 1, "status": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return emp


def _validate(review_type: Optional[str], status: Optional[str]) -> None:
    if review_type is not None and review_type not in REVIEW_TYPES:
        raise HTTPException(status_code=400, detail=f"Review type must be one of: {', '.join(sorted(REVIEW_TYPES))}.")
    if status is not None and status not in {"draft", "shared"}:
        raise HTTPException(status_code=400, detail="Status must be draft or shared.")


router = APIRouter(prefix="/performance", tags=["People Matrix — Performance"])


@router.get("/criteria")
async def list_criteria(current_user: User = Depends(require_page(MODULE, VIEW))):
    return {"criteria": DEFAULT_CRITERIA, "review_types": sorted(REVIEW_TYPES)}


@router.get("/employees")
async def list_employees(current_user: User = Depends(require_action(MODULE, MANAGE, "create"))):
    rows = await db.users.find(
        {"status": {"$nin": ["deleted", "rejected"]}, "is_active": {"$ne": False}},
        {"_id": 0, "id": 1, "full_name": 1, "email": 1, "departments": 1, "designation": 1, "role": 1},
    ).sort("full_name", 1).to_list(2000)
    visible = await _visible_employee_ids(current_user)
    if visible is not None:
        rows = [r for r in rows if r["id"] in visible and r["id"] != current_user.id]
    return {"employees": rows}


@router.get("/reviews")
async def list_reviews(
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    period: Optional[str] = None,
    current_user: User = Depends(require_page(MODULE, VIEW)),
):
    query: Dict[str, Any] = {}
    if employee_id:
        query["employee_id"] = employee_id
    if status:
        query["status"] = status
    if period:
        query["period"] = period
    rows = await db.performance_reviews.find(query, {"_id": 0}).sort("review_date", -1).to_list(2000)
    visible = await _visible_employee_ids(current_user)
    out = []
    for r in rows:
        if _is_admin(current_user) or r.get("reviewer_id") == current_user.id:
            out.append(r)
        elif r.get("employee_id") == current_user.id:
            if r.get("status") in {"shared", "acknowledged"}:
                out.append(r)
        elif visible is None or r.get("employee_id") in visible:
            out.append(r)
    return {"reviews": [_clean(r) for r in out]}


@router.get("/reviews/{review_id}")
async def get_review(review_id: str, current_user: User = Depends(require_page(MODULE, VIEW))):
    review = await db.performance_reviews.find_one({"id": review_id}, {"_id": 0})
    if not review or not await _can_see(current_user, review):
        raise HTTPException(status_code=404, detail="Review not found.")
    return _clean(review)


@router.post("/reviews", status_code=201)
async def create_review(payload: ReviewIn, current_user: User = Depends(require_action(MODULE, MANAGE, "create"))):
    _validate(payload.review_type, payload.status)
    if payload.employee_id == current_user.id and not _is_admin(current_user):
        raise HTTPException(status_code=400, detail="You cannot review yourself.")
    emp = await _employee(payload.employee_id)
    visible = await _visible_employee_ids(current_user)
    if visible is not None and emp["id"] not in visible:
        raise HTTPException(status_code=403, detail="This employee is outside your data visibility.")
    ratings = [r.model_dump() for r in payload.ratings]
    now = _now()
    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": emp["id"], "employee_name": emp.get("full_name") or emp.get("email"),
        "employee_department": (emp.get("departments") or [None])[0], "employee_designation": emp.get("designation"),
        "reviewer_id": current_user.id, "reviewer_name": current_user.full_name or current_user.email,
        "period": payload.period.strip(), "review_type": payload.review_type,
        "review_date": payload.review_date or now[:10],
        "ratings": ratings, "overall_score": _overall(ratings),
        "strengths": payload.strengths, "improvements": payload.improvements, "goals": payload.goals,
        "status": payload.status, "shared_at": now if payload.status == "shared" else None,
        "employee_comment": None, "acknowledged_at": None,
        "created_by": current_user.id, "created_at": now, "updated_at": now,
    }
    await db.performance_reviews.insert_one(dict(doc))
    await create_audit_log(current_user, "CREATE", "performance", record_id=doc["id"], new_data=doc)
    return _clean(doc)


@router.put("/reviews/{review_id}")
async def update_review(review_id: str, payload: ReviewPatch,
                        current_user: User = Depends(require_action(MODULE, MANAGE, "edit"))):
    review = await db.performance_reviews.find_one({"id": review_id}, {"_id": 0})
    if not review or not await _can_see(current_user, review):
        raise HTTPException(status_code=404, detail="Review not found.")
    if review.get("reviewer_id") != current_user.id and not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only the reviewer or an admin can edit this review.")
    if review.get("status") == "acknowledged":
        raise HTTPException(status_code=409, detail="This review was acknowledged by the employee and is locked.")
    _validate(payload.review_type, payload.status)
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if "ratings" in updates:
        updates["ratings"] = [Rating(**r).model_dump() if isinstance(r, dict) else r for r in updates["ratings"]]
        updates["overall_score"] = _overall(updates["ratings"])
    if updates.get("status") == "shared" and review.get("status") != "shared":
        updates["shared_at"] = _now()
    updates["updated_at"] = _now()
    await db.performance_reviews.update_one({"id": review_id}, {"$set": updates})
    await create_audit_log(current_user, "UPDATE", "performance", record_id=review_id, old_data=review, new_data=updates)
    return _clean({**review, **updates})


@router.post("/reviews/{review_id}/acknowledge")
async def acknowledge_review(review_id: str, payload: AcknowledgeIn,
                             current_user: User = Depends(require_page(MODULE, VIEW))):
    review = await db.performance_reviews.find_one({"id": review_id}, {"_id": 0})
    if not review or review.get("employee_id") != current_user.id:
        raise HTTPException(status_code=404, detail="Review not found.")
    if review.get("status") != "shared":
        raise HTTPException(status_code=409, detail="Only a shared review can be acknowledged.")
    updates = {"status": "acknowledged", "acknowledged_at": _now(),
               "employee_comment": (payload.comment or "").strip() or None, "updated_at": _now()}
    await db.performance_reviews.update_one({"id": review_id}, {"$set": updates})
    await create_audit_log(current_user, "UPDATE", "performance", record_id=review_id, old_data=review, new_data=updates)
    return _clean({**review, **updates})


@router.delete("/reviews/{review_id}")
async def delete_review(review_id: str, current_user: User = Depends(require_action(MODULE, MANAGE, "delete"))):
    review = await db.performance_reviews.find_one({"id": review_id}, {"_id": 0})
    if not review or not await _can_see(current_user, review):
        raise HTTPException(status_code=404, detail="Review not found.")
    if review.get("reviewer_id") != current_user.id and not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only the reviewer or an admin can delete this review.")
    await db.performance_reviews.delete_one({"id": review_id})
    await create_audit_log(current_user, "DELETE", "performance", record_id=review_id, old_data=review)
    return {"deleted": True}


@router.get("/me/permissions")
async def my_performance_permissions(current_user: User = Depends(require_page(MODULE, VIEW))):
    return {
        "can_create": has_action_access(current_user, MODULE, MANAGE, "create"),
        "can_edit": has_action_access(current_user, MODULE, MANAGE, "edit"),
        "can_delete": has_action_access(current_user, MODULE, MANAGE, "delete"),
        "is_admin": _is_admin(current_user),
        "user_id": current_user.id,
    }
