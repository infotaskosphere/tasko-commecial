"""Desktop app first-run: sign in on the desktop, the window for each role, and the browser's "please download" pop-up.

1. First sign-in on onenexa.in from a Windows computer: the web app asks ``GET /api/desktop/gate``. Until this person
   has the desktop app signed in, it shows a pop-up that cannot be closed: "To continue, please download".
2. The installer runs without questions and starts the app, which opens its own window and asks for the e-mail and
   password the firm created for the person: ``POST /api/desktop/signin``. That checks the password exactly as the
   web sign-in does (several accounts behind one e-mail: the person picks one), but it does NOT start a browser
   session (that would sign the person out of the browser). It hands back this computer's device credential, the
   same kind a browser approval gives (see desktop_agent_pairing).
3. The app then asks ``GET /api/desktop/setup`` which window to show: Super Admin, Admin or User, and whether the
   drive step is offered (Super Admin always, and may skip it; an Admin only while no Super Admin has shared a drive;
   a User never). ``POST /api/desktop/setup/details`` saves "Complete your details".
4. The pop-up in the browser closes by itself once ``/desktop/gate`` sees the computer signed in.

Admins control the pop-up in Settings > Desktop Agent: on or off for the firm, and people who are exempt. Nobody can
skip it from the pop-up itself.
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.dependencies import get_current_user
from backend.desktop_agent import router
from backend import desktop_agent_pairing as pairing
from backend.models import User
from backend.platform_owner import is_platform_owner

logger = logging.getLogger(__name__)

SETTINGS = "desktop_agent_settings"          # one document per company: {company_id, required, exempt_user_ids}
# A running app checks in every 30 seconds, so "set up" means it was heard from in the last few minutes: an app that
# was uninstalled or stopped stops counting almost at once (the pop-up comes back), and one that is running never waits.
SEEN_FOR_GATE = timedelta(minutes=10)
# One install gives everything: the OneNexa software, with the desktop agent built in (onenexa_Offline-Software).
DOWNLOAD_URL = "https://github.com/infotaskosphere/onenexa_Offline-Software/releases/latest/download/OneNexaSetup.exe"
# The agent inside that installer. A test keeps this equal to dsc-agent/package.json.
LATEST_AGENT = "4.11.0"


def _role_value(user: Any) -> str:
    r = user.get("role") if isinstance(user, dict) else getattr(user, "role", "")
    return str(getattr(r, "value", r) or "").strip().lower()


def role_kind(user: Any) -> str:
    """super_admin | admin | user: which window the desktop app shows."""
    from backend.super_admin import is_super_admin

    if is_platform_owner(user) or is_super_admin(user):
        return "super_admin"
    ident = str((user.get("identity_type") if isinstance(user, dict) else getattr(user, "identity_type", "")) or "").lower()
    if _role_value(user) in {"admin", "super_admin", "superadmin", "tenant_admin", "licensee_admin"} or ident == "licensee_admin":
        return "admin"
    return "user"


ROLE_LABEL = {"super_admin": "Super Admin", "admin": "Admin", "user": "User"}


# ── 2. Sign in on the desktop ──────────────────────────────────────────────

class SignInIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    password: str = Field(..., min_length=1, max_length=200)
    user_id: Optional[str] = Field(None, max_length=80)      # the account picked when one e-mail has several
    agent_id: str = Field(..., min_length=4, max_length=64)
    machine_name: str = Field(..., min_length=1, max_length=120)
    agent_version: str = Field("", max_length=32)
    os_user: str = Field("", max_length=120)


async def _company_name(db, company_id: str) -> str:
    if not company_id:
        return ""
    try:
        c = await db.companies.find_one({"id": company_id}, {"_id": 0, "name": 1, "company_name": 1})
        return str((c or {}).get("name") or (c or {}).get("company_name") or "")
    except Exception:
        return ""


@router.post("/signin")
async def desktop_signin(body: SignInIn, request: Request):
    """The desktop app's own sign-in. Same password checks as the web sign-in; returns a device credential."""
    from backend import login_accounts
    from backend.dependencies import db
    from backend.server_modules.routes.auth_routes import _enforce_auth_rate_limit

    email = str(body.email or "").strip().lower()
    await _enforce_auth_rate_limit(request, f"desktop:{email}", limit_per_minute=10)
    raw = pairing._raw_db()
    accounts = await login_accounts.find_login_accounts(db, email)
    matching = [a for a in accounts if login_accounts.password_matches(a, body.password)]
    if not matching:
        raise HTTPException(401, "The e-mail or password is not correct.")
    if body.user_id:
        matching = [a for a in matching if str(a.get("id")) == body.user_id]
        if not matching:
            raise HTTPException(401, "The e-mail or password is not correct.")
    if len(matching) > 1:
        return {"requires_account_choice": True, "accounts": [
            {"user_id": str(a.get("id")), "name": a.get("full_name") or a.get("email"),
             "company": await _company_name(db, str(a.get("company_id") or "")), "role": ROLE_LABEL[role_kind(a)]}
            for a in matching]}
    user = matching[0]
    status = user.get("status")
    if status not in (None, "", "active") or user.get("is_active") is False:
        raise HTTPException(403, f"This account is {status or 'not active'}. Ask your firm's Admin.")

    token = pairing.DEVICE_TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = pairing._now()
    user_id = str(user.get("id"))
    agent_id = pairing._clean(body.agent_id, 64)
    await raw[pairing.DEVICES].update_many({"user_id": user_id, "agent_id": agent_id, "status": "active"},
                                           {"$set": {"status": "replaced", "revoked_at": now}})
    device_id = secrets.token_hex(8)
    name = user.get("full_name") or user.get("email")
    await raw[pairing.DEVICES].insert_one({
        "id": device_id, "user_id": user_id, "user_name": name, "company_id": str(user.get("company_id") or ""),
        "agent_id": agent_id, "machine_name": pairing._clean(body.machine_name, 120), "os_user": pairing._clean(body.os_user, 120),
        "agent_version": pairing._clean(body.agent_version, 32), "token_hash": pairing._hash(token), "status": "active",
        "created_at": now, "last_seen_at": now, "connected_by": "desktop_signin",
    })
    kind = role_kind(user)
    return {"status": "signed_in", "token": token, "device_id": device_id, "user_id": user_id, "user_name": name,
            "role": kind, "role_label": ROLE_LABEL[kind], "company": await _company_name(db, str(user.get("company_id") or ""))}


# ── 3. Which window, and the details ──────────────────────────────────────

async def _drive_state(current_user: User) -> Dict[str, Any]:
    """Is a drive shared for Documents Depot, and by whom? Read in the person's own firm."""
    from backend.dependencies import db
    from backend.super_admin import is_super_admin

    rows = await db.depot_local_computers.find({"sharing": True}, {"_id": 0, "user_id": 1, "user_name": 1, "machine_name": 1, "agent_id": 1}).to_list(50)
    by_super = None
    mine = None
    for r in rows:
        if str(r.get("user_id")) == str(current_user.id):
            mine = r
        owner = await db.users.find_one({"id": r.get("user_id")}, {"_id": 0, "role": 1, "identity_type": 1}) if r.get("user_id") else None
        if owner and (is_super_admin(owner) or is_platform_owner(owner)):
            by_super = by_super or r
    return {"shared_by_super_admin": bool(by_super), "super_admin_computer": (by_super or {}).get("machine_name"),
            "super_admin_name": (by_super or {}).get("user_name"), "shared_from_my_computer": bool(mine),
            "my_computer": (mine or {}).get("machine_name")}


@router.get("/setup")
async def setup_state(current_user: User = Depends(get_current_user)):
    """For the desktop app (its device credential): who signed in, and what window 2 offers."""
    from backend.dependencies import db

    kind = role_kind(current_user)
    drive = await _drive_state(current_user) if kind != "user" else {}
    me = await db.users.find_one({"id": current_user.id}, {"_id": 0, "phone": 1, "departments": 1, "dsc_held": 1}) or {}
    if kind == "super_admin":
        offer_drive = True
    elif kind == "admin":
        offer_drive = not drive.get("shared_by_super_admin")
    else:
        offer_drive = False
    return {
        "user_name": getattr(current_user, "full_name", None) or getattr(current_user, "email", None),
        "role": kind, "role_label": ROLE_LABEL[kind], "offer_drive": offer_drive, "can_skip_drive": True, "drive": drive,
        "offer_details": kind != "user",
        "details": {"phone": me.get("phone") or "", "departments": list(me.get("departments") or []),
                    "dsc_held": list(me.get("dsc_held") or [])},
    }


class DetailsIn(BaseModel):
    phone: Optional[str] = Field(None, max_length=20)
    departments: Optional[List[str]] = None
    dsc_held: Optional[List[str]] = None


@router.post("/setup/details")
async def save_details(body: DetailsIn, current_user: User = Depends(get_current_user)):
    """Complete your details: mobile, department(s), the DSCs this person holds. Admins and Super Admins only."""
    from backend.dependencies import db
    from backend import auth_cache

    if role_kind(current_user) == "user":
        raise HTTPException(403, "Ask your Admin to update your details.")
    upd: Dict[str, Any] = {}
    if body.phone is not None:
        digits = re.sub(r"\D", "", body.phone)
        if body.phone.strip() and not 10 <= len(digits) <= 13:
            raise HTTPException(400, "Type the mobile number with 10 digits.")
        upd["phone"] = body.phone.strip()
    if body.departments is not None:
        upd["departments"] = [d.strip()[:60] for d in body.departments if str(d).strip()][:10]
    if body.dsc_held is not None:
        upd["dsc_held"] = [d.strip()[:100] for d in body.dsc_held if str(d).strip()][:20]
    if upd:
        await db.users.update_one({"id": current_user.id}, {"$set": upd})
        try:
            auth_cache.clear()
        except Exception:
            pass
    return {"ok": True, "saved": sorted(upd)}


# ── 1/4. The browser's pop-up ─────────────────────────────────────────────

async def _settings(company_id: str) -> Dict[str, Any]:
    doc = await pairing._raw_db()[SETTINGS].find_one({"company_id": company_id}, {"_id": 0}) or {}
    return {"required": doc.get("required", True) is not False, "exempt_user_ids": list(doc.get("exempt_user_ids") or [])}


def _numbers(version: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in (str(version).split(".") + ["0", "0"])[:3])


async def _outdated(user_id: str) -> Optional[dict]:
    """This person's computer that is switched on now and runs an older agent, if any."""
    from backend.dependencies import db
    since = (pairing._now() - timedelta(minutes=10)).isoformat()
    try:
        rows = await db.desktop_agents.find({"user_id": user_id, "last_heartbeat": {"$gte": since}},
                                            {"_id": 0, "machine_name": 1, "agent_version": 1, "platform": 1}).to_list(10)
    except Exception:
        logger.warning("desktop gate: could not read the agent versions", exc_info=True)
        return None
    for row in rows:
        version = row.get("agent_version") or ""
        if version and row.get("platform", "win32") == "win32" and _numbers(version) < _numbers(LATEST_AGENT):
            return {"machine_name": row.get("machine_name") or "Your computer", "version": version, "latest": LATEST_AGENT}
    return None


@router.get("/gate")
async def gate(request: Request, current_user: User = Depends(get_current_user)):
    """Must this person set up the desktop app before using the web app, and have they?"""
    pairing._reject_device_token(request)
    company_id = str(getattr(current_user, "company_id", "") or "")
    s = await _settings(company_id)
    exempt = str(current_user.id) in s["exempt_user_ids"]
    since = pairing._now() - SEEN_FOR_GATE
    raw = pairing._raw_db()
    device = await raw[pairing.DEVICES].find_one(
        {"user_id": str(current_user.id), "status": "active", "last_seen_at": {"$gte": since}},
        {"_id": 0, "machine_name": 1})
    required = s["required"] and not exempt and not is_platform_owner(current_user)
    return {"required": required, "connected": bool(device), "machine_name": (device or {}).get("machine_name"),
            "exempt": exempt, "download_url": DOWNLOAD_URL, "update": await _outdated(str(current_user.id))}


class GateSettingsIn(BaseModel):
    required: bool = True
    exempt_user_ids: List[str] = Field(default_factory=list, max_length=500)


@router.get("/gate/settings")
async def get_gate_settings(request: Request, current_user: User = Depends(get_current_user)):
    pairing._reject_device_token(request)
    if role_kind(current_user) == "user":
        raise HTTPException(403, "Only an Admin can see this.")
    return await _settings(str(getattr(current_user, "company_id", "") or ""))


@router.put("/gate/settings")
async def put_gate_settings(body: GateSettingsIn, request: Request, current_user: User = Depends(get_current_user)):
    """Admins: make the desktop app compulsory or not, and exempt people (a shared PC, a Mac user)."""
    pairing._reject_device_token(request)
    if role_kind(current_user) == "user":
        raise HTTPException(403, "Only an Admin can change this.")
    company_id = str(getattr(current_user, "company_id", "") or "")
    ids = [str(x)[:80] for x in dict.fromkeys(body.exempt_user_ids) if str(x).strip()]
    await pairing._raw_db()[SETTINGS].update_one({"company_id": company_id},
                                                {"$set": {"company_id": company_id, "required": body.required, "exempt_user_ids": ids,
                                                          "updated_by": str(current_user.id), "updated_at": pairing._now()}}, upsert=True)
    return await _settings(company_id)
