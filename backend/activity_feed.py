"""One view of a person's activity for the Activity Tracker, from everywhere it is recorded.

Activity is recorded in several places, and the Activity Tracker page read only one of them (``staff_activity``),
which nothing writes any more, so it showed 0% and "No events" for everyone:

    activity_logs      the web app (and the OneNexa software's window): page, app, time spent      POST /activity/log
    computer_activity  the desktop agent's daily report: apps used and active time on the PC        POST /activity/report
    desktop_activity   the desktop agent's full report: active and idle time, apps, websites        POST /desktop/activity
    security_events    sign-ins and sign-outs (in the central database)
    staff_activity     older records, if any

``events()`` gives the page's per-person list (sessions, web pages, apps) and ``summaries()`` its totals (active and
idle time, apps, websites, productivity). Days are the firm's days (FIRM_TIMEZONE, India by default), not UTC days.
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from backend.dependencies import db

TZ_NAME = os.getenv("FIRM_TIMEZONE", "Asia/Kolkata")
PRODUCTIVE = {"productivity", "productive", "work"}
UNPRODUCTIVE = {"unproductive", "social", "entertainment", "distracting"}
SOCIAL_SITES = ("facebook.", "instagram.", "twitter.", "x.com", "youtube.", "netflix.", "hotstar.", "reddit.", "tiktok.")


def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(TZ_NAME)
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def day_range(date_from: Optional[str], date_to: Optional[str]) -> tuple[datetime, datetime, List[str]]:
    """The page sends local days ("2026-12-22", "2026-12-22T23:59:59"): their start and end in UTC, and the day names."""
    tz = _tz()
    today = datetime.now(tz).date()

    def parse(v: Optional[str], end: bool) -> datetime:
        if not v:
            return datetime.combine(today, time.max if end else time.min, tz)
        try:
            dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except ValueError:
            return datetime.combine(today, time.max if end else time.min, tz)
        if len(str(v)) <= 10:                                         # a bare date: the whole day
            dt = datetime.combine(dt.date(), time.max if end else time.min)
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)

    start, end = parse(date_from, False), parse(date_to or date_from, True)
    days, d = [], start.astimezone(tz).date()
    while d <= end.astimezone(tz).date() and len(days) < 62:
        days.append(d.isoformat())
        d += timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc), days


def _iso(v: Any) -> str:
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return str(v or "")


def _domain(url: str) -> Optional[str]:
    try:
        host = urlparse(url if "://" in url else f"https://{url}").hostname or ""
    except Exception:
        return None
    host = host.lower()
    return host[4:] if host.startswith("www.") else (host or None)


def _uids(user_ids: Optional[Iterable[str]]) -> Optional[dict]:
    if user_ids is None:
        return None
    return {"$in": [str(u) for u in user_ids]}


async def _security_rows(user_q: Optional[dict], start: datetime, end: datetime, company_id: Optional[str]) -> List[dict]:
    """Sign-ins and sign-outs: kept in the central database, one row per event."""
    try:
        from backend import desktop_agent_pairing as pairing
        q: Dict[str, Any] = {"event_type": {"$in": ["login_success", "logout"]},
                             "created_at": {"$gte": start.isoformat(), "$lte": end.isoformat()}}
        if company_id:
            q["company_id"] = company_id
        if user_q:
            q["actor_id"] = user_q
        return await pairing._raw_db()["security_events"].find(q, {"_id": 0, "event_type": 1, "actor_id": 1, "created_at": 1,
                                                                    "details": 1}).sort("created_at", -1).to_list(2000)
    except Exception:
        return []


async def events(user_id: str, *, date_from: Optional[str] = None, date_to: Optional[str] = None, limit: int = 500,
                 company_id: Optional[str] = None) -> List[dict]:
    """One person's activity, newest first, in the shape the page reads (timestamp, type, app_name, website, ...)."""
    start, end, days = day_range(date_from, date_to)
    out: List[dict] = []
    for r in await db.staff_activity.find({"user_id": user_id}, {"_id": 0}).sort("timestamp", -1).to_list(limit):
        r["timestamp"] = _iso(r.get("timestamp"))
        out.append(r)
    web = await db.activity_logs.find(
        {"user_id": user_id, "created_at": {"$gte": start.isoformat(), "$lte": end.isoformat()}},
        {"_id": 0, "app_name": 1, "window_title": 1, "url": 1, "category": 1, "duration_seconds": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(limit)
    for r in web:
        out.append({"type": "web", "timestamp": _iso(r.get("created_at")), "app_name": r.get("app_name") or "OneNexa (web)",
                    "window_title": r.get("window_title"), "url": r.get("url"), "website": _domain(r.get("url") or ""),
                    "category": r.get("category") or "other", "duration_seconds": int(r.get("duration_seconds") or 0),
                    "idle": False, "source": "web"})
    for r in await _security_rows({"$in": [user_id]}, start, end, company_id):
        kind = "login" if r.get("event_type") == "login_success" else "logout"
        out.append({"type": kind, "event_type": kind, "timestamp": _iso(r.get("created_at")), "details": r.get("details"),
                    "source": "sign-in"})
    # The desktop agent's sessions (computer switched on / unlocked → off / locked), from its full report.
    for rep in await db.desktop_activity.find({"user_id": user_id, "date": {"$in": days}}, {"_id": 0, "sessions": 1}).to_list(20):
        for s in rep.get("sessions") or []:
            if isinstance(s, dict) and s.get("start"):
                out.append({"type": "login", "event_type": "login", "timestamp": _iso(s.get("start")), "source": "computer"})
                if s.get("end"):
                    out.append({"type": "logout", "event_type": "logout", "timestamp": _iso(s.get("end")), "source": "computer"})
    out.sort(key=lambda e: e.get("timestamp") or "", reverse=True)
    return out[:limit]


def _blank(uid: str) -> dict:
    return {"user_id": uid, "total_duration": 0, "active_duration": 0, "idle_duration": 0, "apps": {}, "websites": {},
            "categories": {}, "sources": []}


async def summaries(user_ids: Optional[Iterable[str]], *, date_from: Optional[str] = None, date_to: Optional[str] = None) -> Dict[str, dict]:
    """Totals per person for the day(s): active and idle time, apps, websites and productivity.

    The desktop agent sees everything done on the computer (including time in OneNexa), the web app only time in
    OneNexa, so when both exist the computer's figures are used for time and apps, and websites come from both."""
    start, end, days = day_range(date_from, date_to)
    uq = _uids(user_ids)
    per: Dict[str, dict] = {}
    web_secs: Dict[str, int] = {}
    pc_secs: Dict[str, int] = {}

    def row(uid: str) -> dict:
        return per.setdefault(uid, _blank(uid))

    # 1. The web app.
    q: Dict[str, Any] = {"created_at": {"$gte": start.isoformat(), "$lte": end.isoformat()}}
    if uq:
        q["user_id"] = uq
    async for r in db.activity_logs.find(q, {"_id": 0, "user_id": 1, "app_name": 1, "url": 1, "category": 1, "duration_seconds": 1}):
        uid = str(r.get("user_id") or "")
        if not uid:
            continue
        d = int(r.get("duration_seconds") or 0)
        s = row(uid)
        web_secs[uid] = web_secs.get(uid, 0) + d
        site = _domain(r.get("url") or "")
        if site:
            s["websites"][site] = s["websites"].get(site, 0) + d
        cat = str(r.get("category") or "other")
        s.setdefault("_web_categories", {})[cat] = s.setdefault("_web_categories", {}).get(cat, 0) + d
        a = s.setdefault("_web_apps", {}).setdefault(r.get("app_name") or "OneNexa (web)", {"count": 0, "duration": 0})
        a["count"] += 1
        a["duration"] += d

    # 2. The desktop agent's daily report (apps and active time on the computer).
    q2: Dict[str, Any] = {"date": {"$in": days}}
    if uq:
        q2["user_id"] = uq
    async for r in db.computer_activity.find(q2, {"_id": 0}):
        uid = str(r.get("user_id") or "")
        if not uid:
            continue
        s = row(uid)
        pc_secs[uid] = pc_secs.get(uid, 0) + int(r.get("activeSeconds") or 0)
        s["idle_duration"] += int(r.get("idleSeconds") or 0)
        for a in r.get("topApps") or []:
            name = str(a.get("name") or "")
            if not name or name.lower() == "idle":
                if name.lower() == "idle":
                    s["idle_duration"] += int(a.get("seconds") or 0)
                continue
            x = s["apps"].setdefault(name, {"count": 0, "duration": 0})
            x["count"] += 1
            x["duration"] += int(a.get("seconds") or 0)
            cat = str(a.get("category") or "neutral")
            s["categories"][cat] = s["categories"].get(cat, 0) + int(a.get("seconds") or 0)
        for w in r.get("topWebsites") or []:
            site = _domain(str(w.get("domain") or w.get("name") or ""))
            if site:
                s["websites"][site] = max(s["websites"].get(site, 0), int(w.get("seconds") or 0))
        if "computer" not in s["sources"]:
            s["sources"].append("computer")

    # 3. The desktop agent's full report (idle time and websites; sent at each sync).
    q3: Dict[str, Any] = {"date": {"$in": days}}
    if uq:
        q3["user_id"] = uq
    async for r in db.desktop_activity.find(q3, {"_id": 0, "user_id": 1, "activeSeconds": 1, "idleSeconds": 1, "topWebsites": 1}):
        uid = str(r.get("user_id") or "")
        if not uid:
            continue
        s = row(uid)
        pc_secs[uid] = max(pc_secs.get(uid, 0), int(r.get("activeSeconds") or 0))
        s["idle_duration"] = max(s["idle_duration"], int(r.get("idleSeconds") or 0))
        for w in r.get("topWebsites") or []:
            site = _domain(str(w.get("domain") or w.get("name") or ""))
            if site:
                s["websites"][site] = max(s["websites"].get(site, 0), int(w.get("seconds") or 0))

    # 4. Older records, if any.
    q4: Dict[str, Any] = {}
    if uq:
        q4["user_id"] = uq
    q4["timestamp"] = {"$gte": start, "$lte": end}
    async for r in db.staff_activity.find(q4, {"_id": 0, "user_id": 1, "duration_seconds": 1, "app_name": 1, "category": 1,
                                                "website": 1, "idle": 1}).limit(5000):
        uid = str(r.get("user_id") or "")
        if not uid:
            continue
        s = row(uid)
        d = int(r.get("duration_seconds") or 0)
        if r.get("idle"):
            s["idle_duration"] += d
        else:
            web_secs[uid] = web_secs.get(uid, 0) + d
        if r.get("website"):
            s["websites"][r["website"]] = s["websites"].get(r["website"], 0) + d

    for uid, s in per.items():
        web_apps = s.pop("_web_apps", {})
        web_cats = s.pop("_web_categories", {})
        if pc_secs.get(uid):
            s["active_duration"] = pc_secs[uid]
            # Time spent working in OneNexa counts as work (the computer knows it only as a browser or "OneNexa").
            s["categories"]["productivity"] = s["categories"].get("productivity", 0) + web_secs.get(uid, 0)
        else:
            s["active_duration"] = web_secs.get(uid, 0)
            s["apps"] = web_apps
            for k, v in web_cats.items():
                s["categories"][k] = s["categories"].get(k, 0) + v
            if web_secs.get(uid):
                s["sources"].append("web")
        if web_secs.get(uid) and "web" not in s["sources"]:
            s["sources"].append("web")
        s["total_duration"] = s["active_duration"] + s["idle_duration"]
        # Productive = active time not spent on apps or sites the firm marked unproductive (Settings > Desktop Agent >
        # rules), or on social and video sites. Work apps the firm has not classified count as work.
        unproductive = sum(v for k, v in s["categories"].items() if k.lower() in UNPRODUCTIVE)
        unproductive += sum(v for k, v in s["websites"].items() if any(x in k for x in SOCIAL_SITES))
        s["unproductive_duration"] = min(unproductive, s["active_duration"])
        s["productive_duration"] = max(0, s["active_duration"] - s["unproductive_duration"])
        s["productivity_percent"] = round(100 * s["productive_duration"] / s["active_duration"], 1) if s["active_duration"] else 0
        s["apps_list"] = sorted(({"name": k, **v} for k, v in s["apps"].items()), key=lambda x: x["duration"], reverse=True)
        s["websites"] = dict(sorted(s["websites"].items(), key=lambda kv: kv[1], reverse=True)[:100])
    return per
