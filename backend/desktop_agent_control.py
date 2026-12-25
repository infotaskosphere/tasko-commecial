"""
desktop_agent_control.py
────────────────────────────────────────────────────────────────────────────────
Admin control of the Taskosphere Desktop Agent:

  * Per-employee rules (policy)        - what the agent tracks and how
  * Staff consent                      - screenshots only after the employee accepts
  * Screenshots                        - policy + consent gated, auto-expiring
  * Remote commands                    - lock this computer, sync now, screenshot now

Routes are registered on the desktop router (prefix /api/desktop). Agents use
their device credential; admins use their normal login.
"""

import base64
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.commercial_user_company_scope import _scope_user_query
from backend.dependencies import get_current_user, get_db
from backend.desktop_agent import (
    _desktop_scope_query,
    _filter_users,
    _is_admin,
    _now_iso,
    router,
)
from backend.models import User
from backend.platform_owner import is_platform_owner
from backend.tenant_runtime import enforce_company_value

logger = logging.getLogger(__name__)

CONSENT_VERSION = "1"
CONSENT_TEXT = {
    "version": CONSENT_VERSION,
    "title": "Taskosphere Agent - what this computer shares",
    "points": [
        "Your firm can see which applications and websites you use during work, and how long you are idle.",
        "Your firm can see when this computer was turned on and off, and when it went to sleep or was locked, and the periods when the keyboard and mouse were not used.",
        "If your firm turns it on, your firm can see which folders and files were created, changed or deleted (names and places only, never what is inside them), including on USB drives and cloud folders.",
        "If your firm turns it on, your firm can see which documents were printed, whether the antivirus was turned off, whether a VPN was used, and which new software was installed.",
        "If your firm turns it on, your firm can see the titles of the windows you have open (for example the name of a document or a page).",
        "Your firm can see when a DSC token, USB drive or smart card is connected.",
        "If your firm turns screenshots on, a picture of your screen is taken every few minutes and kept for a limited time. A notice is shown on your computer each time.",
        "Your firm may lock this computer or ask it to sync from the admin screen.",
        "Nothing you type is recorded. There is no keylogging and no microphone or camera access.",
        "You can withdraw this consent from the agent at any time; screenshots stop immediately.",
    ],
}

COMMAND_TYPES = ("lock", "sync_now", "screenshot_now")
COMMAND_TTL = timedelta(minutes=15)
MAX_SCREENSHOT_BYTES = 600_000

DEFAULT_POLICY: Dict[str, Any] = {
    "track_activity": True,
    "track_browser": True,
    "track_usb": True,
    "track_files": False,
    "track_security": False,
    "track_titles": False,
    "idle_threshold_sec": 60,
    "work_hours_only": False,
    "work_start": "09:00",
    "work_end": "19:00",
    "work_days": [0, 1, 2, 3, 4, 5],
    "screenshots_enabled": False,
    "screenshot_interval_min": 15,
    "retention_days": 30,
    "allow_remote_lock": True,
    "productive_apps": [],
    "unproductive_apps": [],
    "report_interval_sec": 60,
}


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    track_activity: Optional[bool] = None
    track_browser: Optional[bool] = None
    track_usb: Optional[bool] = None
    track_files: Optional[bool] = None
    track_security: Optional[bool] = None
    track_titles: Optional[bool] = None
    idle_threshold_sec: Optional[int] = Field(default=None, ge=15, le=3600)
    work_hours_only: Optional[bool] = None
    work_start: Optional[str] = None
    work_end: Optional[str] = None
    work_days: Optional[List[int]] = None
    screenshots_enabled: Optional[bool] = None
    screenshot_interval_min: Optional[int] = Field(default=None, ge=5, le=240)
    retention_days: Optional[int] = Field(default=None, ge=1, le=365)
    allow_remote_lock: Optional[bool] = None
    productive_apps: Optional[List[str]] = None
    unproductive_apps: Optional[List[str]] = None
    report_interval_sec: Optional[int] = Field(default=None, ge=30, le=900)


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: Optional[str] = None
    machine_name: Optional[str] = None
    version: str = CONSENT_VERSION


class CommandBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: str
    type: str


class CommandResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    message: Optional[str] = None


class ScreenshotBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: str
    image_base64: str
    mime: str = "image/jpeg"
    captured_at: Optional[str] = None
    active_app: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    command_id: Optional[str] = None


# ── Helpers ───────────────────────────────────────────────────────────────────
def _company(current_user: User):
    return enforce_company_value(current_user, None)


def _hhmm(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    try:
        hh, mm = text.split(":")
        if 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59:
            return f"{int(hh):02d}:{int(mm):02d}"
    except Exception:
        pass
    return fallback


def clean_policy(values: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only known keys with valid values (used for stored overrides)."""
    out: Dict[str, Any] = {}
    for key, value in (values or {}).items():
        if key not in DEFAULT_POLICY or value is None:
            continue
        if key in ("work_start", "work_end"):
            out[key] = _hhmm(value, DEFAULT_POLICY[key])
        elif key == "work_days":
            out[key] = sorted({int(d) for d in value if 0 <= int(d) <= 6})
        elif key in ("productive_apps", "unproductive_apps"):
            out[key] = sorted({str(a).strip().lower()[:80] for a in value if str(a).strip()})[:200]
        else:
            out[key] = value
    return out


def merge_policy(*layers: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged = dict(DEFAULT_POLICY)
    for layer in layers:
        merged.update(clean_policy(layer or {}))
    return merged


async def _load_layers(db, company_id, user_id: str):
    company_doc = await db.desktop_policies.find_one({"scope": "default", "company_id": company_id}, {"_id": 0})
    user_doc = await db.desktop_policies.find_one(
        {"scope": "user", "user_id": user_id, "company_id": company_id}, {"_id": 0}
    )
    return (company_doc or {}).get("values"), (user_doc or {}).get("values")


async def effective_policy(db, company_id, user_id: str) -> Dict[str, Any]:
    company_values, user_values = await _load_layers(db, company_id, user_id)
    return merge_policy(company_values, user_values)


async def has_consent(db, company_id, user_id: str) -> bool:
    doc = await db.desktop_consents.find_one(
        {"user_id": user_id, "company_id": company_id, "version": CONSENT_VERSION}, {"_id": 0}
    )
    return bool(doc and not doc.get("withdrawn_at"))


def _need_admin(current_user: User) -> None:
    if not (_is_admin(current_user) or is_platform_owner(current_user)):
        raise HTTPException(status_code=403, detail="Admin access required")


async def _agent_of(db, current_user: User, agent_id: str) -> Dict[str, Any]:
    query = await _desktop_scope_query(current_user, {"agent_id": agent_id})
    agent = await db.desktop_agents.find_one(query, {"_id": 0})
    if not agent:
        raise HTTPException(status_code=404, detail="Computer not found")
    return agent


async def _agent_of_own(db, current_user: User, agent_id: str) -> Dict[str, Any]:
    """The agent's own record; a device credential may only act for its own user."""
    agent = await db.desktop_agents.find_one({"agent_id": agent_id}, {"_id": 0})
    if not agent or (
        not is_platform_owner(current_user) and str(agent.get("user_id")) != str(current_user.id)
    ):
        raise HTTPException(status_code=404, detail="Computer not found")
    return agent


# ── Policy ────────────────────────────────────────────────────────────────────
@router.get("/policy/effective")
async def get_effective_policy(current_user: User = Depends(get_current_user), db=Depends(get_db)):
    """What this agent must do now: rules for this employee plus consent status."""
    company_id = _company(current_user)
    uid = str(current_user.id)
    policy = await effective_policy(db, company_id, uid)
    consented = await has_consent(db, company_id, uid)
    return {
        "success": True,
        "policy": policy,
        "consent": {
            "required": bool(policy["screenshots_enabled"]),
            "accepted": consented,
            "version": CONSENT_VERSION,
            "text": CONSENT_TEXT,
        },
        "screenshots_allowed": bool(policy["screenshots_enabled"] and consented),
    }


@router.get("/policies")
async def list_policies(current_user: User = Depends(get_current_user), db=Depends(get_db)):
    _need_admin(current_user)
    company_id = _company(current_user)
    docs = await db.desktop_policies.find({"company_id": company_id}, {"_id": 0}).to_list(2000)
    default = next((d for d in docs if d.get("scope") == "default"), None)
    users = [d for d in docs if d.get("scope") == "user"]
    return {
        "success": True,
        "defaults": DEFAULT_POLICY,
        "company": (default or {}).get("values", {}),
        "users": [{"user_id": u["user_id"], "values": u.get("values", {})} for u in users],
    }


@router.put("/policies/{scope}")
async def save_policy(
    scope: str,
    body: PolicyUpdate,
    current_user: User = Depends(get_current_user),
    db=Depends(get_db),
):
    """scope = 'default' (whole firm) or a user id (that employee only)."""
    _need_admin(current_user)
    company_id = _company(current_user)
    values = clean_policy(body.model_dump(exclude_none=True))
    now = _now_iso()
    if scope == "default":
        key = {"scope": "default", "company_id": company_id}
        doc_set = {"values": values, "updated_at": now, "updated_by": str(current_user.id)}
    else:
        target = await db.users.find_one(_scope_user_query({"id": scope}), {"_id": 0, "id": 1})
        if not target:
            raise HTTPException(status_code=404, detail="Employee not found")
        key = {"scope": "user", "user_id": scope, "company_id": company_id}
        doc_set = {"values": values, "updated_at": now, "updated_by": str(current_user.id)}
    await db.desktop_policies.update_one(key, {"$set": doc_set, "$setOnInsert": {"id": str(uuid.uuid4())}}, upsert=True)
    return {"success": True, "values": values}


@router.delete("/policies/{user_id}")
async def reset_user_policy(user_id: str, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    """Remove an employee's own rules so they follow the firm default again."""
    _need_admin(current_user)
    await db.desktop_policies.delete_one({"scope": "user", "user_id": user_id, "company_id": _company(current_user)})
    return {"success": True}


# ── Consent ───────────────────────────────────────────────────────────────────
@router.post("/consent")
async def accept_consent(body: ConsentBody, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    if body.version != CONSENT_VERSION:
        raise HTTPException(status_code=409, detail="This consent text is out of date. Restart the agent.")
    company_id = _company(current_user)
    now = _now_iso()
    await db.desktop_consents.update_one(
        {"user_id": str(current_user.id), "company_id": company_id, "version": CONSENT_VERSION},
        {
            "$set": {
                "accepted_at": now,
                "agent_id": body.agent_id,
                "machine_name": body.machine_name,
                "user_name": getattr(current_user, "full_name", None) or getattr(current_user, "name", None),
            },
            "$unset": {"withdrawn_at": ""},
            "$setOnInsert": {"id": str(uuid.uuid4())},
        },
        upsert=True,
    )
    return {"success": True, "accepted_at": now}


@router.post("/consent/withdraw")
async def withdraw_consent(current_user: User = Depends(get_current_user), db=Depends(get_db)):
    company_id = _company(current_user)
    await db.desktop_consents.update_many(
        {"user_id": str(current_user.id), "company_id": company_id},
        {"$set": {"withdrawn_at": _now_iso()}},
    )
    return {"success": True}


@router.get("/consents")
async def list_consents(current_user: User = Depends(get_current_user), db=Depends(get_db)):
    _need_admin(current_user)
    docs = await db.desktop_consents.find({"company_id": _company(current_user)}, {"_id": 0}).to_list(5000)
    return {"success": True, "consents": docs, "version": CONSENT_VERSION}


# ── Remote commands ───────────────────────────────────────────────────────────
@router.post("/commands")
async def send_command(body: CommandBody, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    _need_admin(current_user)
    if body.type not in COMMAND_TYPES:
        raise HTTPException(status_code=400, detail="Unknown command")
    agent = await _agent_of(db, current_user, body.agent_id)
    company_id = agent.get("company_id") or _company(current_user)
    target_user = str(agent.get("user_id") or "")
    policy = await effective_policy(db, company_id, target_user)
    if body.type == "lock" and not policy["allow_remote_lock"]:
        raise HTTPException(status_code=403, detail="Remote lock is switched off for this employee.")
    if body.type == "screenshot_now":
        if not policy["screenshots_enabled"]:
            raise HTTPException(status_code=409, detail="Screenshots are switched off for this employee.")
        if not await has_consent(db, company_id, target_user):
            raise HTTPException(status_code=409, detail="This employee has not accepted the consent notice yet.")
    command = {
        "id": str(uuid.uuid4()),
        "agent_id": body.agent_id,
        "user_id": target_user,
        "company_id": company_id,
        "type": body.type,
        "status": "pending",
        "created_by": str(current_user.id),
        "created_by_name": getattr(current_user, "full_name", None) or getattr(current_user, "name", None),
        "created_at": _now_iso(),
    }
    await db.desktop_commands.insert_one(dict(command))
    return {"success": True, "command": command}


@router.get("/commands")
async def list_commands(
    agent_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, le=500),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db),
):
    _need_admin(current_user)
    query = await _desktop_scope_query(current_user, {"agent_id": agent_id} if agent_id else None)
    docs = await db.desktop_commands.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return {"success": True, "commands": docs}


@router.get("/commands/pending")
async def pull_commands(
    agent_id: str = Query(...),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db),
):
    """Agent asks: is there anything for me to do? Delivered commands are not handed out twice."""
    await _agent_of_own(db, current_user, agent_id)
    cutoff = (datetime.now(timezone.utc) - COMMAND_TTL).isoformat()
    await db.desktop_commands.update_many(
        {"agent_id": agent_id, "status": "pending", "created_at": {"$lt": cutoff}},
        {"$set": {"status": "expired"}},
    )
    docs = await db.desktop_commands.find({"agent_id": agent_id, "status": "pending"}, {"_id": 0}).sort("created_at", 1).to_list(20)
    now = _now_iso()
    for doc in docs:
        await db.desktop_commands.update_one({"id": doc["id"]}, {"$set": {"status": "delivered", "delivered_at": now}})
    return {"success": True, "commands": docs}


@router.post("/commands/{command_id}/result")
async def command_result(
    command_id: str,
    body: CommandResult,
    current_user: User = Depends(get_current_user),
    db=Depends(get_db),
):
    command = await db.desktop_commands.find_one({"id": command_id}, {"_id": 0})
    if not command or (
        not is_platform_owner(current_user) and str(command.get("user_id")) != str(current_user.id)
    ):
        raise HTTPException(status_code=404, detail="Command not found")
    await db.desktop_commands.update_one(
        {"id": command_id},
        {"$set": {"status": "done" if body.ok else "failed", "result_message": (body.message or "")[:300], "finished_at": _now_iso()}},
    )
    return {"success": True}


# ── Screenshots ───────────────────────────────────────────────────────────────
_MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png"}


@router.post("/screenshot")
async def push_screenshot(body: ScreenshotBody, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    company_id = _company(current_user)
    uid = str(current_user.id)
    agent = await _agent_of_own(db, current_user, body.agent_id)
    policy = await effective_policy(db, company_id, uid)
    if not policy["screenshots_enabled"]:
        raise HTTPException(status_code=403, detail="Screenshots are switched off for this employee.")
    if not await has_consent(db, company_id, uid):
        raise HTTPException(status_code=403, detail="The employee has not accepted the consent notice.")
    try:
        raw = base64.b64decode(body.image_base64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Image is not valid")
    if len(raw) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(status_code=413, detail="Image is too large")
    mime = next((m for sig, m in _MAGIC.items() if raw.startswith(sig)), None)
    if not mime:
        raise HTTPException(status_code=400, detail="Only JPEG or PNG images are accepted")
    now = datetime.now(timezone.utc)
    doc = {
        "id": str(uuid.uuid4()),
        "agent_id": body.agent_id,
        "user_id": uid,
        "company_id": company_id,
        "machine_name": agent.get("machine_name"),
        "captured_at": body.captured_at or now.isoformat(),
        "active_app": (body.active_app or "")[:120],
        "mime": mime,
        "size": len(raw),
        "width": body.width,
        "height": body.height,
        "command_id": body.command_id,
        "image": raw,
        "created_at": now.isoformat(),
        "expires_at": now + timedelta(days=int(policy["retention_days"])),
    }
    await db.desktop_screenshots.insert_one(doc)
    return {"success": True, "id": doc["id"]}


@router.get("/screenshots")
async def list_screenshots(
    user_id: Optional[str] = Query(default=None),
    agent_id: Optional[str] = Query(default=None),
    limit: int = Query(default=60, le=300),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db),
):
    _need_admin(current_user)
    extra: Dict[str, Any] = {}
    if agent_id:
        extra["agent_id"] = agent_id
    query = await _desktop_scope_query(current_user, extra)
    _filter_users(query, current_user, user_id)
    docs = await db.desktop_screenshots.find(query, {"_id": 0, "image": 0}).sort("created_at", -1).to_list(limit)
    for d in docs:
        d.pop("expires_at", None)
    return {"success": True, "screenshots": docs}


@router.get("/screenshots/{shot_id}/image")
async def screenshot_image(shot_id: str, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    _need_admin(current_user)
    query = await _desktop_scope_query(current_user, {"id": shot_id})
    doc = await db.desktop_screenshots.find_one(query, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return Response(content=bytes(doc["image"]), media_type=doc.get("mime", "image/jpeg"))


@router.delete("/screenshots/{shot_id}")
async def delete_screenshot(shot_id: str, current_user: User = Depends(get_current_user), db=Depends(get_db)):
    _need_admin(current_user)
    query = await _desktop_scope_query(current_user, {"id": shot_id})
    await db.desktop_screenshots.delete_one(query)
    return {"success": True}


async def create_control_indexes(db) -> None:
    for coll, keys, opts in (
        ("desktop_screenshots", [("expires_at", 1)], {"expireAfterSeconds": 0}),
        ("desktop_screenshots", [("user_id", 1), ("created_at", -1)], {}),
        ("desktop_commands", [("agent_id", 1), ("status", 1)], {}),
        ("desktop_policies", [("company_id", 1), ("scope", 1), ("user_id", 1)], {}),
        ("desktop_consents", [("company_id", 1), ("user_id", 1), ("version", 1)], {}),
    ):
        try:
            await db[coll].create_index(keys, **opts)
        except Exception as exc:
            logger.warning("Desktop control index %s skipped: %s", coll, exc)
