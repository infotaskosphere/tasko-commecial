"""'This computer was turned on' alerts.

The desktop app tells OneNexa when its computer was switched on (the time Windows started, not when the app was
installed or restarted), and when it woke from sleep. OneNexa keeps a short history and sends an e-mail and a
WhatsApp message to the Super Admin, or to the e-mails and numbers an Admin set in Settings > Desktop Agent.

Kept small and self-contained on purpose: the event comes from the computer, the alert is plain text, and the
settings are one document per firm, so the same logic can later run inside the desktop software itself.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend import desktop_agent_pairing as pairing
from backend.dependencies import db, get_current_user
from backend.desktop_agent import router
from backend.desktop_agent_setup import SETTINGS, role_kind
from backend.models import User

logger = logging.getLogger(__name__)

EVENTS = "desktop_power_events"
KINDS = {"boot": "turned on", "wake": "woke from sleep"}
KEEP_DAYS = 60
TZ_NAME = os.getenv("FIRM_TIMEZONE", "Asia/Kolkata")
_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")


def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(TZ_NAME)
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def _when(dt: datetime) -> str:
    """09:12 AM, Tue 22 Dec 2026 (firm's time zone)."""
    return dt.astimezone(_tz()).strftime("%I:%M %p, %a %d %b %Y")


def _digits(phone: str) -> str:
    d = re.sub(r"\D", "", str(phone or ""))
    if len(d) == 10:
        d = "91" + d
    return d if 10 <= len(d) <= 15 else ""


# ── Settings ────────────────────────────────────────────────────────────────

class PowerAlertSettings(BaseModel):
    enabled: bool = True
    notify_super_admin: bool = True          # the firm's Super Admin's own e-mail and mobile
    emails: List[str] = Field(default_factory=list, max_length=20)
    phones: List[str] = Field(default_factory=list, max_length=20)
    by_email: bool = True
    by_whatsapp: bool = True
    on_wake: bool = False                    # also when a computer wakes from sleep
    computers: List[str] = Field(default_factory=list, max_length=200)   # agent ids; empty = every computer


async def get_settings(company_id: str) -> Dict[str, Any]:
    doc = await pairing._raw_db()[SETTINGS].find_one({"company_id": company_id}, {"_id": 0, "power_alerts": 1}) or {}
    return PowerAlertSettings(**(doc.get("power_alerts") or {})).model_dump()


def _company(user: User) -> str:
    return str(getattr(user, "company_id", "") or "")


def _admin_only(request: Request, user: User) -> None:
    pairing._reject_device_token(request)
    if role_kind(user) == "user":
        raise HTTPException(403, "Only an Admin can see or change this.")


@router.get("/power-alerts/settings")
async def power_settings_get(request: Request, current_user: User = Depends(get_current_user)):
    _admin_only(request, current_user)
    return await get_settings(_company(current_user))


@router.put("/power-alerts/settings")
async def power_settings_put(body: PowerAlertSettings, request: Request, current_user: User = Depends(get_current_user)):
    _admin_only(request, current_user)
    emails = [e.strip().lower() for e in body.emails if _EMAIL.match(e.strip())]
    bad = [e for e in body.emails if e.strip() and not _EMAIL.match(e.strip())]
    phones = [p for p in (_digits(x) for x in body.phones) if p]
    if bad:
        raise HTTPException(400, f"Not an e-mail address: {bad[0]}")
    clean = body.model_copy(update={"emails": list(dict.fromkeys(emails)), "phones": list(dict.fromkeys(phones)),
                                    "computers": [str(c)[:64] for c in dict.fromkeys(body.computers) if str(c).strip()]})
    await pairing._raw_db()[SETTINGS].update_one(
        {"company_id": _company(current_user)},
        {"$set": {"company_id": _company(current_user), "power_alerts": clean.model_dump(),
                  "power_alerts_updated_by": str(current_user.id), "power_alerts_updated_at": pairing._now()}}, upsert=True)
    return await get_settings(_company(current_user))


@router.get("/power-events")
async def power_events(request: Request, days: int = Query(7, ge=1, le=KEEP_DAYS), current_user: User = Depends(get_current_user)):
    """When each computer was turned on, newest first (Admins)."""
    _admin_only(request, current_user)
    since = (pairing._now() - timedelta(days=days)).isoformat()
    rows = await db[EVENTS].find({"at": {"$gte": since}}, {"_id": 0}).sort("at", -1).to_list(500)
    return {"items": rows}


# ── The event, from the computer ────────────────────────────────────────────

class PowerEventIn(BaseModel):
    agent_id: str = Field(min_length=4, max_length=64)
    kind: str = Field(pattern="^(boot|wake)$")
    at: datetime                              # when Windows started (boot) or the computer woke
    machine_name: str = Field(default="", max_length=120)
    os_user: str = Field(default="", max_length=120)


async def _recipients(company_id: str, s: Dict[str, Any]) -> tuple[List[str], List[str]]:
    emails, phones = list(s.get("emails") or []), list(s.get("phones") or [])
    if s.get("notify_super_admin", True):
        from backend.super_admin import is_super_admin
        async for u in db.users.find({"role": "admin"}, {"_id": 0, "email": 1, "phone": 1, "mobile": 1, "role": 1,
                                                          "identity_type": 1, "is_active": 1}):
            if is_super_admin(u) and u.get("is_active", True) is not False:
                if u.get("email") and _EMAIL.match(str(u["email"])):
                    emails.insert(0, str(u["email"]).lower())
                p = _digits(u.get("phone") or u.get("mobile") or "")
                if p:
                    phones.insert(0, p)
    return list(dict.fromkeys(emails)), list(dict.fromkeys(phones))


async def _firm_whatsapp_session(company_id: str) -> Optional[str]:
    try:
        from backend.whatsapp_integration import _get_cached_sessions
        mine = await pairing._raw_db()["whatsapp_sessions"].find({"company_id": company_id}, {"_id": 0, "session_id": 1}).to_list(20)
        ids = {m.get("session_id") for m in mine}
        live = [x for x in await _get_cached_sessions() if (x.get("id") or x.get("sessionId")) in ids]
        ok = [x for x in live if str(x.get("status") or "").lower() in {"connected", "ready", "open", "authenticated"}] or live
        return (ok[0].get("id") or ok[0].get("sessionId")) if ok else None
    except Exception:
        logger.warning("power alerts: could not find the firm's WhatsApp number", exc_info=True)
        return None


async def send_alert(company_id: str, ev: Dict[str, Any], s: Dict[str, Any]) -> Dict[str, Any]:
    """E-mail and WhatsApp the people set for this firm. Returns who was reached. Never raises."""
    emails, phones = await _recipients(company_id, s)
    what = KINDS.get(ev["kind"], "turned on")
    who = f" ({ev['user_name']})" if ev.get("user_name") else ""
    at = datetime.fromisoformat(ev["at"])
    text = f"🖥️ {ev.get('machine_name') or 'A computer'}{who} was {what} at {_when(at)}."
    sent: Dict[str, List[str]] = {"email": [], "whatsapp": []}
    if s.get("by_email", True):
        from backend.server_modules.routes.email_service_routes import send_email
        for e in emails:
            try:
                await send_email(e, f"{ev.get('machine_name') or 'Computer'} was {what}", text + "\n\n— OneNexa desktop app")
                sent["email"].append(e)
            except Exception:
                logger.warning("power alerts: e-mail to %s failed", e, exc_info=True)
    if s.get("by_whatsapp", True) and phones:
        session = await _firm_whatsapp_session(company_id)
        if session:
            from backend.whatsapp_integration import _bridge_post
            for p in phones:
                try:
                    await _bridge_post("/send", {"to": f"{p}@s.whatsapp.net", "message": text, "sessionId": session})
                    sent["whatsapp"].append(p)
                except Exception:
                    logger.warning("power alerts: WhatsApp to %s failed", p, exc_info=True)
    return sent


@router.post("/power-event")
async def power_event(body: PowerEventIn, request: Request, current_user: User = Depends(get_current_user)):
    """The computer says it was turned on (or woke). Recorded once per start; alerts go out in the background."""
    from backend.documents_depot_local import _this_computer

    comp = await _this_computer(request, current_user, body.agent_id)
    company_id = _company(current_user)
    at = body.at if body.at.tzinfo else body.at.replace(tzinfo=timezone.utc)
    now = pairing._now()
    if at > now + timedelta(minutes=5) or at < now - timedelta(days=3):
        raise HTTPException(400, "That time is not plausible.")
    minute = at.astimezone(timezone.utc).replace(second=0, microsecond=0)
    key = f"{body.agent_id}|{body.kind}|{minute.isoformat()}"
    # The same start reported twice (a retry, an app restart) is one event; a minute either way is the same start.
    near = [(minute + timedelta(minutes=d)).isoformat() for d in (-1, 0, 1)]
    if await db[EVENTS].find_one({"agent_id": body.agent_id, "kind": body.kind, "minute": {"$in": near}}, {"_id": 0, "id": 1}):
        return {"success": True, "duplicate": True}
    ev = {"id": key, "agent_id": body.agent_id, "kind": body.kind, "at": at.astimezone(timezone.utc).isoformat(),
          "minute": minute.isoformat(), "machine_name": (comp or {}).get("machine_name") or body.machine_name,
          "os_user": body.os_user, "user_id": str(current_user.id), "user_name": getattr(current_user, "full_name", "") or "",
          "received_at": now.isoformat(), "alerted": None}
    await db[EVENTS].insert_one(dict(ev))
    await db[EVENTS].delete_many({"received_at": {"$lt": (now - timedelta(days=KEEP_DAYS)).isoformat()}})
    s = await get_settings(company_id)
    wanted = s["enabled"] and (body.kind == "boot" or s["on_wake"]) and (not s["computers"] or body.agent_id in s["computers"])
    if wanted:
        async def _go():
            sent = await send_alert(company_id, ev, s)
            try:
                await db[EVENTS].update_one({"id": key}, {"$set": {"alerted": sent}})
            except Exception:
                pass
        asyncio.create_task(_go())
    return {"success": True, "alert": bool(wanted)}


@router.post("/power-alerts/test")
async def power_alert_test(request: Request, current_user: User = Depends(get_current_user)):
    """Send a sample alert to the people set, so an Admin can check the e-mail and WhatsApp arrive."""
    _admin_only(request, current_user)
    company_id = _company(current_user)
    s = await get_settings(company_id)
    ev = {"kind": "boot", "at": pairing._now().isoformat(), "machine_name": "TEST-COMPUTER", "user_name": getattr(current_user, "full_name", "")}
    sent = await send_alert(company_id, ev, s)
    if not sent["email"] and not sent["whatsapp"]:
        raise HTTPException(400, "Nobody could be reached: add an e-mail or a WhatsApp number (and connect the firm's WhatsApp in WhatsApp Hub).")
    return {"success": True, "sent": sent}
