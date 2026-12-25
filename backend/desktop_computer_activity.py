"""What was done on a computer: folders and files, websites, idle periods, turned on / off, programs, printing.

The desktop app (dsc-agent/modules/computerActivity) keeps the full record on the office computer and sends
OneNexa a capped summary in small batches. This module receives the batches, keeps them in a size-limited form and
gives the Activity Tracker its events (see ``activity_feed``).

Kept small and self-contained on purpose: plain JSON over ``POST /api/desktop/computer-activity`` and nothing else
shared with other features, so the same logic can later run inside the desktop software.

Size limits (the free database plan holds 512 MB in all):
  * one document per computer per day, holding at most ``MAX_EVENTS_PER_DAY`` events (the newest are kept);
  * every text field is cut to a fixed length and unknown fields are dropped;
  * counts per kind are kept separately, so the totals stay right even when the list is cut;
  * documents expire by themselves after the firm's retention (at most ``MAX_KEEP_DAYS`` days).

Never stored: typed text, file or page contents, passwords, the clipboard, the screen.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from backend.dependencies import db, get_current_user
from backend.desktop_agent import _validate_agent_user, router
from backend.models import User

logger = logging.getLogger(__name__)

COLLECTION = "desktop_computer_activity"
MAX_EVENTS_PER_DAY = 1500
MAX_EVENTS_PER_BATCH = 300
RECENT_IDS = 600
MAX_KEEP_DAYS = 90
TZ_NAME = os.getenv("FIRM_TIMEZONE", "Asia/Kolkata")

# kind -> {field: (type, max length)}; anything not listed is dropped.
_FILE = {"path": ("s", 300), "name": ("s", 160), "dir": ("s", 260), "ext": ("s", 16), "where": ("s", 8), "label": ("s", 60),
         "size": ("i", 0), "sensitive": ("b", 0), "guess": ("b", 0)}
FIELDS: Dict[str, Dict[str, tuple]] = {
    "file_create": _FILE, "file_modify": _FILE, "file_delete": _FILE, "folder_create": _FILE, "folder_delete": _FILE,
    "visit": {"domain": ("s", 120), "url": ("s", 300), "title": ("s", 200), "browser": ("s", 40), "seconds": ("i", 86400)},
    "idle": {"end": ("t", 0), "seconds": ("i", 86400), "app": ("s", 80)},
    "app_focus": {"app": ("s", 80), "group": ("s", 40), "title": ("s", 200), "seconds": ("i", 86400)},
    "print": {"document": ("s", 200), "printer": ("s", 120), "pages": ("i", 100000), "owner": ("s", 80)},
    "av_off": {"product": ("s", 200)}, "av_on": {"product": ("s", 200)},
    "vpn": {"adapter": ("s", 120)},
    "software_install": {"name": ("s", 160), "version": ("s", 40), "publisher": ("s", 120), "remote_tool": ("b", 0)},
    "incognito": {"browser": ("s", 40)},
    "power_on": {"clean": ("b", 0), "approx": ("b", 0)}, "power_off": {"clean": ("b", 0), "approx": ("b", 0)},
    "sleep": {"end": ("t", 0), "seconds": ("i", 604800)}, "wake": {}, "lock": {}, "unlock": {},
}
FILE_KINDS = ("file_create", "file_modify", "file_delete", "folder_create", "folder_delete")

# Which of the firm's rules (Settings > Desktop Agent) lets each kind be kept. The computer already follows the rules;
# this is the second lock, for a computer that is not up to date or has not yet heard a change.
RULE_OF = {**{k: "track_files" for k in FILE_KINDS},
           **{k: "track_security" for k in ("print", "av_off", "av_on", "vpn", "software_install")},
           **{k: "track_browser" for k in ("visit", "incognito")},
           **{k: "track_activity" for k in ("idle", "app_focus", "power_on", "power_off", "sleep", "wake", "lock", "unlock")}}


def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(TZ_NAME)
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def _utc(v: Any) -> Optional[datetime]:
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _clean_value(kind: str, raw: Any, limit: int) -> Any:
    if kind == "s":
        if isinstance(raw, (list, tuple)):
            raw = ", ".join(str(x) for x in raw if x)
        return str(raw).replace("\x00", "").strip()[:limit] if raw not in (None, "") else None
    if kind == "i":
        try:
            n = int(float(raw))
        except (TypeError, ValueError):
            return None
        return max(0, min(n, limit)) if limit else max(0, n)
    if kind == "b":
        return True if raw is True else None
    if kind == "t":
        d = _utc(raw)
        return d.isoformat() if d else None
    return None


def clean_event(raw: Any, now: datetime) -> Optional[Dict[str, Any]]:
    """One event in the stored form, or None when it is not something we keep."""
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("k") or "")
    if kind not in FIELDS:
        return None
    at = _utc(raw.get("t"))
    if not at or at > now + timedelta(minutes=10) or at < now - timedelta(days=4):
        return None
    ev: Dict[str, Any] = {"k": kind, "t": at.isoformat(), "id": str(raw.get("id") or "")[:80] or f"{kind}-{at.isoformat()}"}
    for key, (typ, limit) in FIELDS[kind].items():
        val = _clean_value(typ, raw.get(key), limit)
        if val is not None:
            ev[key] = val
    if kind in FILE_KINDS:
        ev["where"] = ev.get("where") if ev.get("where") in ("disk", "usb", "cloud") else "disk"
        ev.setdefault("name", (ev.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1][:160])
    if kind == "idle" and ev.get("end") and ev["end"] < ev["t"]:
        ev.pop("end")
    return ev


def firm_day(at: datetime) -> str:
    return at.astimezone(_tz()).date().isoformat()


def _counts_of(ev: Dict[str, Any]) -> Dict[str, int]:
    """What to add to the day's totals for one event (kept even when the event list is cut)."""
    inc = {f"counts.{ev['k']}": 1}
    if ev["k"] in FILE_KINDS:
        # "Copied to USB" and "saved to a cloud folder" are new files landing there; the rest is counted by kind.
        if ev["k"] == "file_create" and ev.get("where") == "usb":
            inc["counts.usb_files"] = 1
        elif ev["k"] == "file_create" and ev.get("where") == "cloud":
            inc["counts.cloud_files"] = 1
        if ev.get("sensitive"):
            inc["counts.sensitive"] = 1
    if ev["k"] == "idle":
        inc["idle_seconds"] = int(ev.get("seconds") or 0)
    if ev["k"] == "app_focus":
        inc["focus_seconds"] = int(ev.get("seconds") or 0)
    return inc


class ComputerActivityIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: str = Field(min_length=1, max_length=120)
    user_id: str
    machine_name: Optional[str] = Field(default=None, max_length=120)
    agent_version: Optional[str] = Field(default=None, max_length=30)
    batch_id: Optional[str] = Field(default=None, max_length=120)
    date: Optional[str] = None
    events: List[Dict[str, Any]] = Field(default_factory=list)
    dropped: Dict[str, int] = Field(default_factory=dict)
    outbox_dropped: int = 0


async def _rules(company_id: str, user_id: str) -> Dict[str, Any]:
    """The firm's rules for this person. If they cannot be read, only the old, always-allowed kinds are kept."""
    try:
        from backend.desktop_agent_control import effective_policy
        return await effective_policy(db, company_id, user_id)
    except Exception:
        logger.warning("computer activity: could not read the rules for %s", user_id, exc_info=True)
        return {"track_activity": True, "track_browser": True, "retention_days": 30}


def allowed(ev: Dict[str, Any], rules: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The event as the firm's rules allow it (window and page titles left out when titles are off), or None."""
    if not rules.get(RULE_OF.get(ev["k"], "track_activity")):
        return None
    if not rules.get("track_titles"):
        ev = {k: v for k, v in ev.items() if k != "title"}
    return ev


async def store_batch(body: ComputerActivityIn, company_id: str, machine_name: Optional[str], now: datetime) -> Dict[str, Any]:
    """Keep a batch. Events already stored (a resend) are skipped; each day's list is cut to the newest events."""
    rules = await _rules(company_id, body.user_id)
    cleaned = [e for e in (clean_event(r, now) for r in body.events[:MAX_EVENTS_PER_BATCH]) if e]
    events = [e for e in (allowed(c, rules) for c in cleaned) if e]
    if not events and not body.dropped:
        return {"stored": 0, "skipped": 0, "refused": len(cleaned)}
    keep = max(1, min(int(rules.get("retention_days") or 30), MAX_KEEP_DAYS))
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    for e in events:
        by_day.setdefault(firm_day(_utc(e["t"])), []).append(e)
    dropped_day = firm_day(now)
    if body.dropped and dropped_day not in by_day:
        by_day[dropped_day] = []
    stored = skipped = 0
    for day, items in by_day.items():
        key = f"{body.agent_id}|{body.user_id}|{day}"
        seen = (await db[COLLECTION].find_one({"key": key}, {"_id": 0, "recent_ids": 1}) or {}).get("recent_ids") or []
        known = set(seen)
        fresh = []
        for e in sorted(items, key=lambda x: x["t"]):
            if e["id"] in known:
                skipped += 1
                continue
            known.add(e["id"])
            fresh.append(e)
        inc: Dict[str, int] = {}
        longest = 0
        for e in fresh:
            for k, v in _counts_of(e).items():
                inc[k] = inc.get(k, 0) + v
            if e["k"] == "idle":
                longest = max(longest, int(e.get("seconds") or 0))
        if day == dropped_day:
            for k, v in (body.dropped or {}).items():
                if k in FIELDS and isinstance(v, int) and v > 0:
                    inc[f"dropped.{k}"] = min(v, 100000)
            if body.outbox_dropped:
                inc["dropped.queue"] = min(int(body.outbox_dropped), 100000)
        update: Dict[str, Any] = {
            "$set": {"agent_id": body.agent_id, "user_id": body.user_id, "company_id": company_id, "date": day,
                     "machine_name": machine_name or body.machine_name, "agent_version": body.agent_version,
                     "updated_at": now.isoformat(), "expires_at": now + timedelta(days=keep)},
            "$setOnInsert": {"key": key, "created_at": now.isoformat()},
        }
        if inc:
            update["$inc"] = inc
        if longest:
            update["$max"] = {"longest_idle": longest}
        if fresh:
            update["$push"] = {"events": {"$each": fresh, "$slice": -MAX_EVENTS_PER_DAY},
                               "recent_ids": {"$each": [e["id"] for e in fresh], "$slice": -RECENT_IDS}}
        await db[COLLECTION].update_one({"key": key}, update, upsert=True)
        stored += len(fresh)
    return {"stored": stored, "skipped": skipped, "refused": len(cleaned) - len(events)}


@router.post("/computer-activity")
async def computer_activity(body: ComputerActivityIn, request: Request, current_user: User = Depends(get_current_user)):
    """A batch of what happened on this computer. Safe to send twice: events already kept are skipped."""
    from backend.documents_depot_local import _this_computer
    from backend.tenant_runtime import enforce_company_value

    _validate_agent_user(current_user, body.user_id)
    comp = await _this_computer(request, current_user, body.agent_id)
    company_id = enforce_company_value(current_user, None)
    try:
        res = await store_batch(body, company_id, (comp or {}).get("machine_name"), datetime.now(timezone.utc))
    except HTTPException:
        raise
    except Exception:
        logger.warning("computer activity: could not keep a batch from %s", body.agent_id, exc_info=True)
        raise HTTPException(status_code=500, detail="Could not save this batch; the computer will send it again.")
    return {"success": True, **res}


async def create_indexes() -> None:
    for keys, opts in (([("key", 1)], {"unique": True}), ([("user_id", 1), ("date", 1)], {}), ([("expires_at", 1)], {"expireAfterSeconds": 0})):
        try:
            await db[COLLECTION].create_index(keys, **opts)
        except Exception as exc:
            logger.warning("computer activity index skipped: %s", exc)
