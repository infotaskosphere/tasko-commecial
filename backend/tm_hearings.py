"""Trademark hearings from IP India's public cause list.

IP India publishes the day's hearings at
  https://tmrsearch.ipindia.gov.in/TMRDynamicUtility/CauseListForHearingCase/Index
(Application Number | Hearing Room | Agent Name | Applicant Name | Hearing Date | Hearing Slot | Application Type).
The page opens with today's list and needs no captcha; other dates sit behind a captcha, so they are
left to the person (the workspace links to the page).

The list is fetched once a day per server (cached) and matched, per firm, against the firm's applications and
its agents' names. Matches are stored in the tenant collection ``tm_hearings``.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("trademark.hearings")
IST = ZoneInfo("Asia/Kolkata")
CAUSE_LIST_URL = "https://tmrsearch.ipindia.gov.in/TMRDynamicUtility/CauseListForHearingCase/Index"
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/125.0 Safari/537.36")

_CACHE: Dict[str, Any] = {"day": None, "rows": [], "fetched_at": None, "error": None}

_COLS = {
    "application_number": ("application number", "application no", "app no", "tm no"),
    "room": ("hearing room", "room"),
    "agent_name": ("agent",),
    "applicant_name": ("applicant",),
    "hearing_date": ("hearing date", "date"),
    "slot": ("slot", "time"),
    "application_type": ("application type", "type"),
}
_DATE_RE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")


def _clean(text: Any) -> str:
    return " ".join(str(text or "").split()).strip()


def _iso(text: str) -> str:
    m = _DATE_RE.search(text or "")
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""


def hearing_kind(application_type: str) -> str:
    low = (application_type or "").lower()
    if "oppos" in low:
        return "opposition"
    if "rectif" in low:
        return "rectification"
    if "review" in low:
        return "review"
    return "objection"


def parse_cause_list(html: str) -> List[Dict[str, str]]:
    """Rows of the cause-list table, columns found by their headings."""
    soup = BeautifulSoup(html or "", "html.parser")
    out: List[Dict[str, str]] = []
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr")
        index: Dict[str, int] = {}
        for row in rows:
            cells = [_clean(c.get_text(" ")) for c in row.find_all(["th", "td"])]
            if not cells:
                continue
            low = [c.lower() for c in cells]
            if not index and any("application" in c for c in low) and any("hearing date" in c or c == "date" for c in low):
                taken = set()
                for key, words in _COLS.items():
                    for i, h in enumerate(low):
                        if i not in taken and any(w in h for w in words):
                            index[key] = i
                            taken.add(i)
                            break
                continue
            if not index or len(cells) <= index.get("application_number", 0):
                continue
            number = re.sub(r"\D", "", cells[index["application_number"]])
            if not 5 <= len(number) <= 9:
                continue
            rec = {key: (cells[i] if i < len(cells) else "") for key, i in index.items()}
            rec["application_number"] = number
            rec["hearing_date"] = _iso(rec.get("hearing_date", ""))
            if rec["hearing_date"]:
                out.append(rec)
        if out:
            break
    return out


async def fetch_cause_list(force: bool = False) -> Dict[str, Any]:
    """Today's cause list, fetched at most once a day unless forced (then at most every 10 minutes)."""
    today = datetime.now(IST).date().isoformat()
    fetched = _CACHE.get("fetched_at")
    fresh = _CACHE.get("day") == today and _CACHE.get("rows") is not None and fetched is not None
    if fresh and (not force or (datetime.now(IST) - fetched).total_seconds() < 600):
        return dict(_CACHE)
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers={"User-Agent": _UA}) as client:
            resp = await client.get(CAUSE_LIST_URL)
            resp.raise_for_status()
        rows = parse_cause_list(resp.text)
        _CACHE.update(day=today, rows=rows, fetched_at=datetime.now(IST), error=None)
        logger.info("IP India cause list: %d hearings (%s)", len(rows),
                    ", ".join(sorted({r["hearing_date"] for r in rows})) or "no dates")
    except Exception as exc:
        logger.warning("IP India cause list could not be read: %s", exc)
        _CACHE.update(error=str(exc)[:200])
    return dict(_CACHE)


def _name_key(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()).split())


def match_hearings(rows: List[Dict[str, str]], portfolio: Dict[str, Dict[str, Any]],
                   agent_names: List[str]) -> List[Dict[str, Any]]:
    """Hearings for the firm: its own application numbers, or its agents' names (whole words, 6+ letters)."""
    names = [k for k in {_name_key(n) for n in agent_names} if len(k.replace(" ", "")) >= 6]
    found = []
    for r in rows:
        mine = portfolio.get(r["application_number"])
        agent_key = _name_key(r.get("agent_name", ""))
        by_agent = next((n for n in names if re.search(rf"\b{re.escape(n)}\b", agent_key)), None)
        if not mine and not by_agent:
            continue
        found.append({
            **r,
            "kind": hearing_kind(r.get("application_type", "")),
            "tm_id": (mine or {}).get("id"),
            "word_mark": (mine or {}).get("word_mark") or "",
            "matched_by": "application" if mine else "agent name",
        })
    return found


async def check_hearings(db, *, force: bool = False) -> Dict[str, Any]:
    """Read today's cause list and store this firm's hearings. Returns counts."""
    data = await fetch_cause_list(force=force)
    if data.get("error") and not data.get("rows"):
        return {"ok": False, "error": data["error"], "listed": 0, "matched": 0, "new": 0}
    portfolio = {d["application_number"]: d async for d in db.trademark_sphere.find(
        {}, {"_id": 0, "id": 1, "application_number": 1, "word_mark": 1})}
    names = [a.get("name") or "" async for a in db.tm_agents.find({}, {"_id": 0, "name": 1})]
    settings = await db.tm_portfolio_settings.find_one({"type": "hearings"}) or {}
    names += [n for n in (settings.get("agent_names") or []) if n]
    matched = match_hearings(data.get("rows") or [], portfolio, names)
    now = datetime.now(IST).isoformat()
    new = 0
    for h in matched:
        hid = f"{h['application_number']}:{h['hearing_date']}:{h.get('slot', '')[:20]}"
        res = await db.tm_hearings.update_one(
            {"id": hid},
            {"$set": {**h, "id": hid, "source": "ipindia-cause-list", "seen_at": now},
             "$setOnInsert": {"state": "new", "created_at": now}},
            upsert=True,
        )
        if res.upserted_id is not None:
            new += 1
    await db.tm_portfolio_settings.update_one(
        {"type": "hearings"},
        {"$set": {"type": "hearings", "last_checked_at": now, "listed": len(data.get("rows") or []),
                  "matched": len(matched), "list_dates": sorted({r["hearing_date"] for r in data.get("rows") or []})}},
        upsert=True,
    )
    return {"ok": True, "listed": len(data.get("rows") or []), "matched": len(matched), "new": new,
            "dates": sorted({r["hearing_date"] for r in data.get("rows") or []})}

