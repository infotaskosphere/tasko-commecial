"""One view of a person's activity for the Activity Tracker, from everywhere it is recorded.

Activity is recorded in several places, and the Activity Tracker page read only one of them (``staff_activity``),
which nothing writes any more, so it showed 0% and "No events" for everyone:

    activity_logs      the web app (and the OneNexa software's window): page, app, time spent      POST /activity/log
    computer_activity  the desktop agent's daily report: apps used and active time on the PC        POST /activity/report
    desktop_activity   the desktop agent's full report: active and idle time, apps, websites        POST /desktop/activity
    desktop_browser    the desktop agent's websites for the day (time on each site)                 POST /desktop/browser
    desktop_computer_activity  what was done on the computer, event by event (folders and files,
                       websites, idle periods, turned on / off, printing)       POST /desktop/computer-activity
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
    out.extend(await _computer_events(user_id, start, end, days))
    out.sort(key=lambda e: e.get("timestamp") or "", reverse=True)
    if len(out) > limit:
        # A busy day must not push out the few events that matter most (turned on / off, locked, printing, antivirus,
        # new software): the many small ones (files changed, pages, program changes) give way first.
        keep = [e for e in out if e.get("type") in RARE_TYPES]
        rest = [e for e in out if e.get("type") not in RARE_TYPES][: max(0, limit - len(keep))]
        out = sorted(keep + rest, key=lambda e: e.get("timestamp") or "", reverse=True)
    return out[:limit]


RARE_TYPES = {"login", "logout", "power_on", "power_off", "sleep", "wake", "lock", "unlock", "idle", "print", "av_disabled",
              "av_enabled", "vpn", "software_install", "incognito"}
_WHERE = {"disk": "this computer", "usb": "a USB drive", "cloud": "a cloud folder"}
_POWER = {"power_on": "Computer turned on", "power_off": "Computer turned off", "sleep": "Computer went to sleep",
          "wake": "Computer woke up", "lock": "Screen locked", "unlock": "Screen unlocked"}


def computer_event(e: Dict[str, Any]) -> Optional[dict]:
    """One stored computer event in the shape the page reads (type, timestamp, app_name, website, ...)."""
    k, t = e.get("k"), e.get("t")
    if not k or not t:
        return None
    base = {"timestamp": _iso(t), "source": "computer", "idle": False}
    if k in ("file_create", "file_modify", "file_delete", "folder_create", "folder_delete"):
        folder = k.startswith("folder_")
        verb = {"create": "Created", "modify": "Changed", "delete": "Deleted"}[k.split("_")[1]]
        return {**base, "type": k, "event_type": k, "is_folder": folder, "file_name": e.get("name"), "path": e.get("path"),
                "folder": e.get("dir"), "where": e.get("where") or "disk", "label": e.get("label"), "size": e.get("size"),
                "sensitive": bool(e.get("sensitive")), "unsure": bool(e.get("guess")),
                "details": f"{verb} {'folder' if folder else 'file'} on {_WHERE.get(e.get('where'), 'this computer')}"}
    if k == "visit":
        url = e.get("url") or ""
        return {**base, "type": "web", "app_name": e.get("browser") or "Browser", "window_title": e.get("title"), "url": url,
                "website": e.get("domain") or _domain(url), "category": "other", "page_seconds": int(e.get("seconds") or 0)}
    if k == "app_focus":
        return {**base, "type": "app", "app_name": e.get("app"), "app_group": e.get("group"), "window_title": e.get("title"),
                "duration_seconds": int(e.get("seconds") or 0)}
    if k == "idle":
        return {**base, "type": "idle", "idle": True, "duration_seconds": int(e.get("seconds") or 0), "until": _iso(e.get("end")),
                "app_name": e.get("app"), "details": "Keyboard and mouse not used"}
    if k in _POWER:
        return {**base, "type": k, "event_type": k, "details": _POWER[k] + (" (time estimated)" if e.get("approx") else ""),
                "until": _iso(e.get("end")) if e.get("end") else None, "duration_seconds": 0}
    if k == "print":
        return {**base, "type": "print", "event_type": "print", "file_name": e.get("document"), "printer": e.get("printer"),
                "pages": e.get("pages"), "details": f"Printed on {e.get('printer') or 'a printer'}"}
    if k == "av_off":
        return {**base, "type": "av_disabled", "event_type": "av_disabled", "details": "Antivirus turned off", "product": e.get("product")}
    if k == "av_on":
        return {**base, "type": "av_enabled", "event_type": "av_enabled", "details": "Antivirus turned on", "product": e.get("product")}
    if k == "vpn":
        return {**base, "type": "vpn", "event_type": "vpn", "vpn": True, "details": f"VPN connection ({e.get('adapter') or 'adapter'})"}
    if k == "software_install":
        return {**base, "type": "software_install", "event_type": "software_install", "app_name": e.get("name"),
                "version": e.get("version"), "publisher": e.get("publisher"), "remote_tool": bool(e.get("remote_tool")),
                "details": "New software installed" + (" (remote-access tool)" if e.get("remote_tool") else "")}
    if k == "incognito":
        return {**base, "type": "incognito", "event_type": "incognito", "incognito": True, "app_name": e.get("browser"),
                "details": "Private browsing window opened"}
    return None


async def _computer_events(user_id: str, start: datetime, end: datetime, days: List[str]) -> List[dict]:
    """The computer's own event log for the days asked, within the exact time range."""
    out: List[dict] = []
    lo, hi = start.isoformat(), end.isoformat()
    try:
        docs = await db.desktop_computer_activity.find({"user_id": user_id, "date": {"$in": days}}, {"_id": 0, "events": 1}).to_list(60)
    except Exception:
        return out
    for doc in docs:
        for e in doc.get("events") or []:
            if not isinstance(e, dict) or not (lo <= str(e.get("t") or "") <= hi):
                continue
            ev = computer_event(e)
            if ev:
                out.append(ev)
    return out


async def _computer_counts(uq: Optional[dict], days: List[str]) -> Dict[str, dict]:
    """Totals per person from the computer's own counts (right even when the event list was cut)."""
    q: Dict[str, Any] = {"date": {"$in": days}}
    if uq:
        q["user_id"] = uq
    out: Dict[str, dict] = {}
    try:
        cursor = db.desktop_computer_activity.find(q, {"_id": 0, "user_id": 1, "counts": 1, "dropped": 1, "idle_seconds": 1,
                                                       "longest_idle": 1, "focus_seconds": 1})
        async for r in cursor:
            uid = str(r.get("user_id") or "")
            if not uid:
                continue
            c, n = r.get("counts") or {}, out.setdefault(uid, {k: 0 for k in COMPUTER_KEYS})
            n["files_created"] += int(c.get("file_create") or 0)
            n["files_modified"] += int(c.get("file_modify") or 0)
            n["files_deleted"] += int(c.get("file_delete") or 0)
            n["folders_created"] += int(c.get("folder_create") or 0)
            n["folders_deleted"] += int(c.get("folder_delete") or 0)
            n["usb_files"] += int(c.get("usb_files") or 0)
            n["cloud_files"] += int(c.get("cloud_files") or 0)
            n["sensitive_files"] += int(c.get("sensitive") or 0)
            n["idle_breaks"] += int(c.get("idle") or 0)
            n["idle_seconds"] += int(r.get("idle_seconds") or 0)
            n["longest_idle"] = max(n["longest_idle"], int(r.get("longest_idle") or 0))
            n["prints"] += int(c.get("print") or 0)
            n["websites_visited"] += int(c.get("visit") or 0)
            n["turned_on"] += int(c.get("power_on") or 0)
            n["left_out"] += sum(int(v or 0) for v in (r.get("dropped") or {}).values())
    except Exception:
        return {}
    return out


async def _computer_site_seconds(uq: Optional[dict], days: List[str]) -> Dict[str, Dict[str, int]]:
    q: Dict[str, Any] = {"date": {"$in": days}}
    if uq:
        q["user_id"] = uq
    out: Dict[str, Dict[str, int]] = {}
    try:
        async for r in db.desktop_computer_activity.find(q, {"_id": 0, "user_id": 1, "events": 1}):
            uid = str(r.get("user_id") or "")
            for e in r.get("events") or []:
                if isinstance(e, dict) and e.get("k") == "visit" and e.get("domain"):
                    site = _domain(str(e["domain"]))
                    if uid and site:
                        d = out.setdefault(uid, {})
                        d[site] = d.get(site, 0) + int(e.get("seconds") or 0)
    except Exception:
        return {}
    return out


COMPUTER_KEYS = ("files_created", "files_modified", "files_deleted", "folders_created", "folders_deleted", "usb_files",
                 "cloud_files", "sensitive_files", "idle_breaks", "idle_seconds", "longest_idle", "prints", "websites_visited",
                 "turned_on", "left_out")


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

    # 3b. The desktop agent's websites for the day (time on each site). This is what feeds "Web focus".
    q3b: Dict[str, Any] = {"date": {"$in": days}}
    if uq:
        q3b["user_id"] = uq
    async for r in db.desktop_browser.find(q3b, {"_id": 0, "user_id": 1, "topDomains": 1}):
        uid = str(r.get("user_id") or "")
        if not uid:
            continue
        s = row(uid)
        for w in r.get("topDomains") or []:
            site = _domain(str(w.get("domain") or w.get("name") or ""))
            if site:
                s["websites"][site] = max(s["websites"].get(site, 0), int(w.get("seconds") or w.get("duration") or 0))

    # 3c. Websites from the computer's own event log (time on each page), for days the totals above did not arrive.
    for uid, c in (await _computer_site_seconds(uq, days)).items():
        s = row(uid)
        for site, secs in c.items():
            s["websites"][site] = max(s["websites"].get(site, 0), secs)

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

    computer = await _computer_counts(uq, days)
    for uid in computer:
        row(uid)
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
        if uid in computer:
            s["computer"] = computer[uid]
            if "computer" not in s["sources"]:
                s["sources"].append("computer")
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
