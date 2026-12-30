"""Trademark Sphere — the firm's TM agent portfolio, look-alike marks and journal watch.

Everything here is per firm (tenant collections). Anyone with Trademark Sphere can look; adding agent codes,
syncing, uploading lists and running checks needs "Trademark Sphere — Agent codes and syncs"
(can_manage_tm_agents) or the admin role.

Where data comes from
  • Which applications an agent has: agent code (QuickCompany attorney pages), the agent's own IP India
    eFiling login (existing /api/trademark-sphere/portals/agent/* flow), or an uploaded list.
  • Details and status of each application: TradeMarx status API, falling back to the older scraper.
  • Look-alike marks: TradeMarx search on each mark's name across all classes.
  • Journal watch: TradeMarx journal API, matched against every mark in the portfolio.

Every morning the checks run by themselves for every firm, a share at a time: each mark's status and look-alikes
are refreshed once a week, new journals are read as they appear, and a run stops before TradeMarx's daily limits
(shared by all firms on this server) so the rest carries over to the next day.

    GET    /api/trademark-sphere/portfolio/overview
    GET    /api/trademark-sphere/portfolio/items
    POST   /api/trademark-sphere/portfolio/items/{id}/refresh
    DELETE /api/trademark-sphere/portfolio/items/{id}
    GET    /api/trademark-sphere/portfolio/agents
    POST   /api/trademark-sphere/portfolio/agents
    DELETE /api/trademark-sphere/portfolio/agents/{id}
    POST   /api/trademark-sphere/portfolio/agents/{id}/sync
    POST   /api/trademark-sphere/portfolio/import
    GET    /api/trademark-sphere/portfolio/jobs/{job_id}
    GET    /api/trademark-sphere/portfolio/lookalikes
    PUT    /api/trademark-sphere/portfolio/lookalikes/{id}
    GET    /api/trademark-sphere/portfolio/journal
    PUT    /api/trademark-sphere/portfolio/journal
    POST   /api/trademark-sphere/portfolio/journal/check
    POST   /api/trademark-sphere/portfolio/check-now
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.dependencies import _get_perm, db, get_current_user
from backend.models import User
from backend.services import trademarx_client as tmx
from backend import tm_hearings

logger = logging.getLogger("trademark.portfolio")
router = APIRouter(prefix="/api/trademark-sphere/portfolio", tags=["Trademark Portfolio"])
IST = ZoneInfo("Asia/Kolkata")

MAX_IMPORT = 5000
BULK_IMPORT = 50           # bigger lists: no page-by-page lookups during the import; the morning checks fill them in
RECHECK_DAYS = 7          # each mark: status + look-alikes once a week
STATUS_PER_RUN = 40       # of TradeMarx's 50 status lookups a day; past that the older lookup is used
SEARCH_RESERVE = 25       # searches left for people using the page today
JOURNAL_RESERVE = 5
_JOBS: Dict[str, Dict[str, Any]] = {}
_RUNNING: Dict[str, str] = {}   # tenant key → job id of the weekly/manual check in progress

LOOKALIKE_TYPES = ("exact", "phonetic", "contains", "similar")
LOOKALIKE_STATES = ("new", "watching", "dismissed")


# ── permissions ────────────────────────────────────────────────────────────────

def _can_view(user: User) -> bool:
    return user.role == "admin" or bool(_get_perm(user, "can_view_trademark_sphere", False))


def _can_manage(user: User) -> bool:
    return user.role == "admin" or bool(_get_perm(user, "can_manage_tm_agents", False))


def _need_view(user: User):
    if not _can_view(user):
        raise HTTPException(403, "You don't have access to Trademark Sphere.")


def _need_manage(user: User):
    if not _can_manage(user):
        raise HTTPException(403, "Ask your admin for \"Trademark Sphere — Agent codes and syncs\" in the Permission Matrix.")


def _tenant_key() -> str:
    try:
        from backend.commercial_tenant_scope import authenticated_customer_id
        return authenticated_customer_id() or "default"
    except Exception:
        return "default"


def _now() -> str:
    return datetime.now(IST).isoformat()


def _clean(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return doc
    return {k: v for k, v in doc.items() if k not in ("_id", "raw_data")}


# ── TradeMarx record → Trademark Sphere fields ─────────────────────────────────

def _flatten(value: Any, out: Dict[str, Any], prefix: str = "") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(v, out, f"{prefix}{k}".lower() + ".")
    elif isinstance(value, list) and value and all(isinstance(x, dict) and "label" in x and "value" in x for x in value):
        for x in value:  # [{label, value}, …]
            out[f"{prefix}{x['label']}".lower()] = x["value"]
    elif prefix:
        out[prefix.rstrip(".")] = value


def _find(flat: Dict[str, Any], *needles: str) -> str:
    for needle in needles:
        for k, v in flat.items():
            if needle in k and v not in (None, "", [], {}):
                return v if isinstance(v, str) else (", ".join(map(str, v)) if isinstance(v, list) else str(v))
    return ""


def tmx_fields(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Map a TradeMarx status/search record onto the fields Trademark Sphere already stores."""
    rec = rec or {}
    flat: Dict[str, Any] = {}
    _flatten(rec.get("details") if isinstance(rec.get("details"), (dict, list)) else {}, flat)
    out = {
        "application_number": str(rec.get("applicationNo") or "").strip(),
        "word_mark": str(rec.get("name") or "").strip(),
        "class_number": str(rec.get("tmClass") or "").strip(),
        "tm_status": str(rec.get("trademarkStatus") or "").strip(),
        "proprietor": str(rec.get("proprietorName") or "").strip(),
        "filing_date": str(rec.get("applicationDate") or "").strip(),
        "trademark_image_url": rec.get("imgUrl") or "",
        "detail_url": rec.get("url") or "",
        "tm_type": str(rec.get("type") or "").strip(),
        "valid_upto": _find(flat, "valid", "renewal", "expiry"),
        "goods_and_services": _find(flat, "goods", "service"),
        "attorney": _find(flat, "agent", "attorney"),
        "journal_no": _find(flat, "journal"),
        "address": _find(flat, "address"),
    }
    if isinstance(rec.get("details"), str):
        out["goods_and_services"] = out["goods_and_services"] or rec["details"][:2000]
    return out


def _records(data: Any) -> List[dict]:
    return [r for r in tmx._records(data) if isinstance(r, dict)]


def _norm_no(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


# ── look-alike classifier (same rules as the search report) ────────────────────

def classify(mine: str, theirs: str) -> Optional[str]:
    from backend.report_engine import _classify_match, _norm
    a, b = _norm(mine), _norm(theirs)
    if len(a) < 3 or len(b) < 3:
        return "exact" if a and a == b else None
    kind = _classify_match(mine, theirs)
    if kind == "contains" and min(len(a), len(b)) < 4:
        return None  # "ABC" inside every other word is noise
    return kind if kind in LOOKALIKE_TYPES else None


# Words that describe artwork rather than the brand: everything from the first of them on is not searched.
_ARTWORK = re.compile(r"\b(?:device|logo|label|stylized|stylised|artwork|miscellaneous|misc|monogram|emblem)s?\b", re.I)


def search_term(word_mark: Optional[str]) -> str:
    """The brand words of a mark, as searched for look-alikes: "PANWALA DEVICE OF P LOGO" -> "PANWALA",
    "Ocean 32 (with device)" -> "Ocean 32", "KHABARCHHE.COM WITH MISCELLANEOUS DEVICE" -> "KHABARCHHE".
    Long taglines keep their first three words. "" when fewer than 3 letters/digits are left ("R B Device", "IE")."""
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", word_mark or "")
    t = _ARTWORK.split(t)[0]
    t = re.sub(r"\.(?:com|in|net|org|co|io)\b", " ", t, flags=re.I)
    words = re.findall(r"[A-Za-z0-9]+", t)
    while words and words[-1].lower() in ("with", "of", "and", "the", "a", "an", "in", "word", "mark"):
        words.pop()
    term = " ".join(words[:3])
    return term if len(re.sub(r"[^a-z0-9]", "", term.lower())) >= 3 else ""


def lookalike_priority(same_class: bool, their_status: Optional[str]) -> str:
    """high: a live mark in the same class (alerts, counted as new). low: other classes or a dead mark."""
    from backend.report_engine import status_kind
    return "high" if same_class and status_kind(their_status) != "dead" else "low"


async def _reprioritise() -> None:
    """Rank look-alikes stored before priorities existed (once; cheap when nothing is missing)."""
    for coll in (db.tm_lookalikes, db.tm_journal_hits):
        if not await coll.count_documents({"priority": {"$exists": False}}, limit=1):
            continue
        async for d in coll.find({"priority": {"$exists": False}}, {"_id": 0, "id": 1, "same_class": 1, "their_status": 1}):
            await coll.update_one({"id": d["id"]}, {"$set": {
                "priority": lookalike_priority(bool(d.get("same_class")), d.get("their_status"))}})


# ── import one application ─────────────────────────────────────────────────────


# TradeMarx gives the core record; the older registry lookup also knows these. Used only to fill gaps.
SCRAPE_FILL_FIELDS = ("registration_date", "valid_upto", "goods_and_services", "exam_report_date", "exam_reply_date", "ref_forms")


async def _fill_from_scrape(num: str, base: Dict[str, Any]) -> Dict[str, Any]:
    """Add what TradeMarx lacks from the registry lookup. TradeMarx's own values always win; a failed lookup changes nothing."""
    try:
        from backend.trademark_sphere import scrape_trademark
        raw = await scrape_trademark(num, "")
    except Exception as exc:
        logger.info("fill-from-scrape %s failed: %s", num, exc)
        return base
    if not isinstance(raw, dict):
        return base
    merged = dict(base)
    added = []
    for k, v in raw.items():
        if k in ("source", "application_number") or v in (None, "", [], {}):
            continue
        if not merged.get(k):
            merged[k] = v
            added.append(k)
    if added:
        merged["scrape_source"] = "trademarx+" + str(raw.get("source") or "registry")
    return merged


async def _fetch_details(num: str, prefetched: Optional[dict] = None, *, bulk: bool = False,
                         scrape: bool = True) -> Dict[str, Any]:
    """Details for one application. A bulk import makes no lookups at all: the sheet's own class/date/status are
    saved and the morning checks fill in names within TradeMarx's daily limit, most useful applications first.
    scrape=False (the scheduled checks) never falls back to the older page lookup."""
    if tmx.configured() and not bulk:
        try:
            fields = tmx_fields(await tmx.status(num))
            if fields.get("word_mark") or fields.get("tm_status"):
                out = {**fields, "application_number": num, "scrape_source": "trademarx"}
                if scrape and any(not out.get(k) for k in SCRAPE_FILL_FIELDS):
                    out = await _fill_from_scrape(num, out)
                return out
        except tmx.TradeMarxError as exc:
            if exc.status not in (404, None):
                logger.info("TradeMarx status %s: %s", num, exc)
        except Exception as exc:
            logger.info("TradeMarx status %s failed: %s", num, exc)
    if prefetched and any(prefetched.get(k) for k in ("word_mark", "tm_status", "class_number", "filing_date",
                                                      "relation", "ref_forms", "exam_report_date", "exam_reply_date")):
        return {**prefetched, "application_number": num,
                "scrape_source": prefetched.get("scrape_source") or ("upload" if bulk else "ipindia-efiling")}
    if bulk or not scrape:
        return {}
    try:
        from backend.trademark_sphere import scrape_trademark
        raw = await scrape_trademark(num, "")
        if raw.get("word_mark") or raw.get("tm_status"):
            return {**raw, "application_number": num, "scrape_source": raw.get("source") or "quickcompany"}
    except Exception as exc:
        logger.info("scrape %s failed: %s", num, exc)
    return {}


# Not the firm's own application: a mark another form refers to in an opposition / rectification (TM-O).
# agent_check is "other" when the application's attorney on record is not one of the firm's agents (see verify_agents);
# those stay in the database but are kept out of every count, list, calendar and report until the user keeps or deletes them.
OWN = {"relation": {"$ne": "opposition"}, "agent_check": {"$ne": "other"}}
EXAM_REPLY_MONTHS = 1  # Trade Marks Rules 2017, rule 33(4): reply within one month of receiving the examination report

KEEP_FIELDS = (
    "application_number", "word_mark", "class_number", "tm_status", "proprietor", "applicant_name",
    "filing_date", "registration_date", "valid_upto", "goods_and_services", "trademark_image_url", "address",
    "detail_url", "tm_type", "journal_no",
)


async def upsert_application(num: str, *, agent_code: str = "", source: str, user_id: str = "system",
                             prefetched: Optional[dict] = None, bulk: bool = False, scrape: bool = True) -> str:
    """Add or refresh one application. Returns "added" or "updated" (with "_pending" when the mark name is still
    to come), or "failed" for an unusable number."""
    from backend.trademark_sphere import _compute_deadlines, _gen_reminders
    num = _norm_no(num)
    if not num:
        return "failed"
    raw = await _fetch_details(num, prefetched, bulk=bulk, scrape=scrape)
    now = _now()
    existing = await db.trademark_sphere.find_one({"application_number": num})
    fields = {k: raw.get(k) for k in KEEP_FIELDS if raw.get(k) not in (None, "")}
    merged = {**(existing or {}), **fields}
    if not merged.get("valid_upto") and "regist" in str(merged.get("tm_status") or "").lower():
        # Indian registrations last 10 years from the application date (Trade Marks Act s.25); the sheet and
        # TradeMarx often leave "valid upto" out, so estimate it — replaced once the real date is fetched.
        from backend.trademark_sphere import _parse_date
        filed = _parse_date(merged.get("filing_date"))
        if filed:
            try:
                upto = filed.replace(year=filed.year + 10)
            except ValueError:  # 29 Feb
                upto = filed.replace(year=filed.year + 10, day=28)
            fields["valid_upto"] = upto.isoformat()
            fields["valid_upto_estimated"] = True
    elif raw.get("valid_upto"):
        fields["valid_upto_estimated"] = False
    deadlines = _compute_deadlines({**(existing or {}), **fields})
    # Without a mark name (sheet data only, or nothing found yet) leave last_fetched empty so the morning checks
    # pick this application first.
    complete = bool(raw.get("word_mark") or (existing or {}).get("word_mark"))
    stamp = {"last_fetched": now, "details_pending": False} if complete else {"details_pending": True}
    update: Dict[str, Any] = {"$set": {**fields, **deadlines, **stamp, "updated_at": now,
                                        **({} if bulk else {"lookup_at": now})}}
    if raw.get("attorney"):
        update["$set"]["attorney"] = raw["attorney"]
    if raw.get("scrape_source"):
        update["$set"]["scrape_source"] = raw["scrape_source"]
    if agent_code:
        update["$addToSet"] = {"agent_codes": agent_code}
    # From the eFiling history: whose application it is, which forms refer to it, examination report replies.
    pre = prefetched or {}
    relation = pre.get("relation")
    if relation == "own" or (relation == "opposition" and (existing or {}).get("relation") != "own"):
        update["$set"]["relation"] = relation
    for key in ("exam_report_date", "exam_reply_date"):
        value = str(pre.get(key) or "")[:10]
        if value and value > str((existing or {}).get(key) or ""):
            update["$set"][key] = value
    if pre.get("exam_reply_form"):
        update["$set"]["exam_reply_form"] = str(pre["exam_reply_form"])[:12]
    forms = [str(f)[:12] for f in (pre.get("ref_forms") or []) if f][:10]
    if forms:
        update.setdefault("$addToSet", {})["ref_forms"] = {"$each": forms}
    if existing:
        await db.trademark_sphere.update_one({"id": existing["id"]}, update)
        tm_id = existing["id"]
        status = "updated"
    else:
        tm_id = str(uuid.uuid4())
        doc = {
            "_id": tm_id, "id": tm_id, "application_number": num,
            **fields, **deadlines,
            "attorney": raw.get("attorney", ""), "agent_codes": [agent_code] if agent_code else [],
            "client_id": "", "client_name": "", "reminder_emails": [], "reminders_enabled": True,
            "notes": f"Added via {source}", "added_via": source,
            **stamp, "created_at": now, "updated_at": now, "created_by": user_id,
            "scrape_source": raw.get("scrape_source", ""),
        }
        doc.update({k: v for k, v in update["$set"].items() if k in ("relation", "exam_report_date", "exam_reply_date",
                                                                      "exam_reply_form")})
        if forms:
            doc["ref_forms"] = forms
        await db.trademark_sphere.insert_one(doc)
        status = "added"
    if not complete:
        status += "_pending"  # saved, but the mark name / latest status is still to come
    try:
        await _gen_reminders(tm_id, {**(existing or {}), **fields})
    except Exception:
        logger.debug("reminders for %s skipped", num, exc_info=True)
    return status


def _new_job(kind: str, total: int = 0, **extra) -> Dict[str, Any]:
    job = {"id": str(uuid.uuid4()), "kind": kind, "status": "running", "total": total, "done": 0,
           "added": 0, "updated": 0, "failed": 0, "message": "", "started_at": _now(), "tenant": _tenant_key(), **extra}
    _JOBS[job["id"]] = job
    if len(_JOBS) > 200:  # keep memory small
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["started_at"])[:50]:
            _JOBS.pop(old, None)
    return job


async def _import_many(job: Dict[str, Any], numbers: List[str], *, agent_code: str, source: str, user_id: str,
                       prefetched: Optional[Dict[str, dict]] = None):
    sem = asyncio.Semaphore(4)
    bulk = len(numbers) > BULK_IMPORT

    async def one(num: str):
        async with sem:
            try:
                result = await upsert_application(num, agent_code=agent_code, source=source, user_id=user_id,
                                                  prefetched=(prefetched or {}).get(num), bulk=bulk)
            except Exception:
                logger.exception("import %s failed", num)
                result = "failed"
            if result.endswith("_pending"):
                job["pending"] = job.get("pending", 0) + 1
                result = result[: -len("_pending")]
            job[result] = job.get(result, 0) + 1
            job["done"] += 1

    try:
        await asyncio.gather(*(one(n) for n in numbers))
        job["status"] = "done"
        job["message"] = f"{job['added']} added, {job['updated']} updated" + (f", {job['failed']} not found" if job["failed"] else "")
        if job.get("pending"):
            job["message"] += (f". {job['pending']} still need their mark name and latest status — the morning checks "
                               f"fill in about {STATUS_PER_RUN} a day (TradeMarx's free limit)")
    except Exception as exc:
        job["status"], job["message"] = "error", str(exc)[:300]
    finally:
        job["finished_at"] = _now()


# ── look-alikes and journal ────────────────────────────────────────────────────

async def _portfolio_marks() -> List[dict]:
    cur = db.trademark_sphere.find({}, {"_id": 0, "id": 1, "application_number": 1, "word_mark": 1, "class_number": 1,
                                        "last_fetched": 1, "lookalikes_checked_at": 1, "tm_status": 1,
                                        "details_pending": 1, "filing_date": 1, "lookup_at": 1, "relation": 1,
                                        "agent_check": 1})
    return [d async for d in cur]


async def lookalikes_for(mark: dict, own_numbers: set) -> int:
    """Search TradeMarx for marks like this one (all classes); store new look-alikes. Returns how many were new."""
    term = search_term(mark.get("word_mark"))
    now = _now()
    if not term:
        # device marks / 1-2 letter marks: nothing to search that would not match half the register
        await db.trademark_sphere.update_one({"id": mark["id"]}, {"$set": {"lookalikes_checked_at": now,
                                                                           "lookalikes_skipped": "no brand words"}})
        return 0
    data = await tmx.search(term)
    new = 0
    await db.trademark_sphere.update_one({"id": mark["id"]}, {"$set": {"lookalikes_checked_at": now, "lookalikes_term": term},
                                                              "$unset": {"lookalikes_skipped": ""}})
    for rec in _records(data):
        f = tmx_fields(rec)
        their = _norm_no(f["application_number"])
        if not their or their in own_numbers:
            continue
        kind = classify(term, search_term(f["word_mark"]) or f["word_mark"])
        if not kind:
            continue
        same = bool(f["class_number"]) and f["class_number"] == str(mark.get("class_number") or "")
        priority = lookalike_priority(same, f["tm_status"])
        res = await db.tm_lookalikes.update_one(
            {"tm_id": mark["id"], "their_application_number": their},
            {"$set": {
                "my_application_number": mark.get("application_number"), "my_mark": mark["word_mark"],
                "my_class": mark.get("class_number", ""),
                "their_mark": f["word_mark"], "their_class": f["class_number"], "their_status": f["tm_status"],
                "their_proprietor": f["proprietor"], "their_filing_date": f["filing_date"],
                "their_url": f["detail_url"], "match_type": kind, "same_class": same, "priority": priority,
                "last_seen": now,
            }, "$setOnInsert": {"id": str(uuid.uuid4()), "state": "new", "found_at": now}},
            upsert=True,
        )
        if res.upserted_id is not None and priority == "high":
            new += 1
    return new


async def check_journal(journal_no: str, marks: Optional[List[dict]] = None) -> Dict[str, int]:
    """Match one Trade Marks Journal against every mark in the portfolio."""
    journal_no = _norm_no(journal_no)
    if not journal_no:
        raise HTTPException(400, "Enter a journal number.")
    marks = marks if marks is not None else await _portfolio_marks()
    own = {_norm_no(m.get("application_number")) for m in marks}
    marks = [m for m in marks if (m.get("word_mark") or "").strip()]
    read = await tmx.journal_all(journal_no, reserve=JOURNAL_RESERVE)
    recs = [r for r in read["records"] if isinstance(r, dict)]
    hits = new = 0
    now = _now()
    for rec in recs:
        f = tmx_fields(rec)
        their = _norm_no(f["application_number"])
        if not f["word_mark"] or their in own:
            continue
        for m in marks:
            kind = classify(search_term(m["word_mark"]) or m["word_mark"], search_term(f["word_mark"]) or f["word_mark"])
            if not kind:
                continue
            same = bool(f["class_number"]) and f["class_number"] == str(m.get("class_number") or "")
            priority = lookalike_priority(same, f["tm_status"])
            hits += 1
            res = await db.tm_journal_hits.update_one(
                {"journal_no": journal_no, "tm_id": m["id"], "their_application_number": their},
                {"$set": {
                    "my_application_number": m.get("application_number"), "my_mark": m["word_mark"],
                    "my_class": m.get("class_number", ""), "their_mark": f["word_mark"],
                    "their_class": f["class_number"], "their_proprietor": f["proprietor"],
                    "their_status": f["tm_status"], "their_url": f["detail_url"], "match_type": kind,
                    "same_class": same, "priority": priority, "last_seen": now,
                }, "$setOnInsert": {"id": str(uuid.uuid4()), "state": "new", "found_at": now}},
                upsert=True,
            )
            if res.upserted_id is not None and priority == "high":
                new += 1
    current = await db.tm_portfolio_settings.find_one({"type": "journal"}, {"last_checked_no": 1}) or {}
    latest = max(int(_norm_no(current.get("last_checked_no")) or 0), int(journal_no))  # an older journal checked by hand
    await db.tm_portfolio_settings.update_one(                                       # doesn't move the weekly check back
        {"type": "journal"},
        {"$set": {"type": "journal", "last_checked_no": str(latest), "last_checked_at": now},
         "$push": {"history": {"$each": [{"journal_no": journal_no, "records": len(recs), "matches": hits,
                                          "new": new, "at": now, "total": read["total"],
                                          "complete": read["complete"]}], "$slice": -26}}},
        upsert=True,
    )
    return {"records": len(recs), "matches": hits, "new": new, "total": read["total"], "complete": read["complete"]}


async def _notify_managers(title: str, message: str):
    try:
        from backend.notifications import create_notification
        users = db.users.find({"is_active": {"$ne": False}}, {"_id": 0, "id": 1, "role": 1, "permissions": 1})
        async for u in users:
            perms = u.get("permissions") or {}
            if u.get("role") == "admin" or perms.get("can_manage_tm_agents") or perms.get("can_view_trademark_sphere"):
                await create_notification(u["id"], title, message, type="trademark")
    except Exception:
        logger.exception("trademark notifications failed")


def _due(stamp: Optional[str], days: float) -> bool:
    if not stamp:
        return True
    try:
        when = datetime.fromisoformat(str(stamp))
        if when.tzinfo is None:
            when = when.replace(tzinfo=IST)
        return datetime.now(IST) - when >= timedelta(days=days)
    except ValueError:
        return True


async def run_checks(job: Optional[Dict[str, Any]] = None, *, every_days: float = RECHECK_DAYS) -> Dict[str, Any]:
    """Refresh statuses, find look-alikes and read new journals for the current firm — the marks that are due,
    oldest first, stopping before TradeMarx's daily limits."""
    job = job or _new_job("checks")
    key = job["tenant"]
    _RUNNING[key] = job["id"]
    summary = {"refreshed": 0, "lookalikes_checked": 0, "lookalikes_new": 0, "journals": [], "journal_new": 0,
               "waiting": 0, "errors": 0}
    try:
        # Today's IP India hearing cause list (public, no TradeMarx quota) — before anything else.
        try:
            hear = await tm_hearings.check_hearings(db)
            summary["hearings_today"], summary["hearings_new"] = hear.get("matched", 0), hear.get("new", 0)
            if hear.get("new"):
                await _notify_managers(
                    "Trademark hearing on IP India's cause list",
                    f"{hear['new']} of your firm's applications are listed for hearing "
                    f"({', '.join(hear.get('dates') or [])}). Open Trademark Sphere → Hearings & oppositions.",
                )
        except Exception:
            logger.exception("hearing check failed")
        try:
            summary["reminders"] = await send_deadline_reminders()
        except Exception:
            logger.exception("deadline reminders failed")
        try:
            from backend.tm_analytics import send_weekly_digest
            summary["digest"] = await send_weekly_digest()
        except Exception:
            logger.exception("weekly digest failed")
        try:
            from backend.tm_board import escalate_overdue_cards
            summary["escalated"] = await escalate_overdue_cards()
        except Exception:
            logger.exception("board escalation failed")
        try:
            from backend.tm_clients import send_client_digests
            summary["client_digests"] = await send_client_digests()
        except Exception:
            logger.exception("client digests failed")
        if not tmx.configured():
            job.update(status="error", message="TradeMarx key is not set on the server.")
            return summary
        marks = await _portfolio_marks()
        own = {_norm_no(m.get("application_number")) for m in marks}
        oldest = lambda field: sorted(  # noqa: E731
            [m for m in marks if _due(m.get(field), every_days)], key=lambda m: m.get(field) or "")
        # Who gets today's few TradeMarx lookups: marks still waiting for their name first, live ones before
        # abandoned/refused/withdrawn, then the newest application numbers; after that the stalest refreshes.
        def refresh_rank(m):
            from backend.report_engine import status_kind
            pending = bool(m.get("details_pending")) or not (m.get("word_mark") or "").strip()
            dead = status_kind(m.get("tm_status")) == "dead"
            # lookup_at: tried before (e.g. TradeMarx has no word for a logo mark) → behind those never tried
            return (not pending, dead, m.get("lookup_at") or "", m.get("last_fetched") or "",
                    -int(_norm_no(m.get("application_number")) or 0))
        to_refresh = sorted([m for m in marks if _due(m.get("last_fetched"), every_days)
                             and _due(m.get("lookup_at"), 1)], key=refresh_rank)  # at most one try a day each
        to_search = [m for m in oldest("lookalikes_checked_at")
                     if (m.get("word_mark") or "").strip() and m.get("relation") != "opposition"
                     and m.get("agent_check") != "other"]
        job["total"] = min(len(to_refresh), STATUS_PER_RUN) + len(to_search)

        summary["names_found"] = 0
        refreshed_ids = []
        for i, m in enumerate(to_refresh):
            if summary["refreshed"] >= STATUS_PER_RUN or not tmx.available("status", 10):
                summary["names_waiting"] = sum(
                    1 for x in to_refresh[i:] if x.get("details_pending") or not (x.get("word_mark") or "").strip())
                job["total"] -= len(to_refresh) - i
                break
            try:
                await upsert_application(m["application_number"], source="scheduled check", scrape=False)
                refreshed_ids.append(m["id"])
                summary["refreshed"] += 1
            except Exception:
                summary["errors"] += 1
            job["done"] += 1
        if refreshed_ids:
            summary["names_found"] = await db.trademark_sphere.count_documents(
                {"id": {"$in": [m["id"] for m in to_refresh if m["id"] in refreshed_ids and not (m.get("word_mark") or "").strip()]},
                 "word_mark": {"$nin": [None, ""]}})

        latest = {d["id"]: d async for d in db.trademark_sphere.find(
            {"id": {"$in": [m["id"] for m in to_search]}}, {"_id": 0, "id": 1, "application_number": 1,
                                                             "word_mark": 1, "class_number": 1})}
        for i, m in enumerate(to_search):
            if not tmx.available("search", SEARCH_RESERVE):
                summary["waiting"] = len(to_search) - i
                job["total"] -= summary["waiting"]
                break
            try:
                summary["lookalikes_new"] += await lookalikes_for(latest.get(m["id"], m), own)
                summary["lookalikes_checked"] += 1
            except tmx.TradeMarxError as exc:
                if exc.status == 429:
                    summary["waiting"] = len(to_search) - i
                    job["total"] -= summary["waiting"]
                    break
                summary["errors"] += 1
            except Exception as exc:
                summary["errors"] += 1
                logger.info("look-alike search for %s failed: %s", m.get("word_mark"), exc)
            job["done"] += 1
            await asyncio.sleep(0.2)

        settings = await db.tm_portfolio_settings.find_one({"type": "journal"}) or {}
        last = int(_norm_no(settings.get("last_checked_no")) or 0)
        if last:
            for no in range(last + 1, last + 5):  # catch up to four missed weeks
                if not tmx.available("journal", JOURNAL_RESERVE):
                    break
                try:
                    res = await check_journal(str(no), marks)
                except Exception as exc:
                    logger.info("journal %s not available yet: %s", no, exc)
                    break
                if not res["records"]:
                    break
                summary["journals"].append(no)
                summary["journal_new"] += res["new"]

        parts = [f"{summary['refreshed']} refreshed ({summary['names_found']} names found)",
                 f"{summary.get('hearings_today', 0)} on today's hearing list",
                 f"{summary['lookalikes_checked']} searched for look-alikes",
                 f"{summary['lookalikes_new']} new look-alikes", f"{summary['journal_new']} new journal matches"]
        if summary.get("names_waiting"):
            parts.append(f"{summary['names_waiting']} names wait for the next days' TradeMarx lookups "
                         f"(about {STATUS_PER_RUN} a day)")
        if summary["waiting"]:
            parts.append(f"{summary['waiting']} marks wait for tomorrow's look-alike searches")
        job.update(status="done", message=", ".join(parts))
        await db.tm_portfolio_settings.update_one(
            {"type": "checks"}, {"$set": {"type": "checks", "last_run_at": _now(), "summary": summary}}, upsert=True)
        if summary["lookalikes_new"] or summary["journal_new"]:
            await _notify_managers(
                "Trademark Sphere: new marks to review",
                f"{summary['lookalikes_new']} new look-alike marks and {summary['journal_new']} journal matches "
                "against your firm's applications.",
            )
        return summary
    except Exception as exc:
        logger.exception("trademark checks failed")
        job.update(status="error", message=str(exc)[:300])
        return summary
    finally:
        job["finished_at"] = _now()
        _RUNNING.pop(key, None)


async def scheduled_job():
    """Scheduler entry (runs once per firm every morning)."""
    if await db.trademark_sphere.count_documents({}, limit=1):
        await run_checks()


# ── whose application is it? ───────────────────────────────────────────────────

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "adv", "advocate", "shri", "smt", "sri", "ca", "cs", "agent", "attorney",
           "trade", "mark", "marks", "tm", "code", "and", "co", "the", "of", "registered"}


def _name_tokens(text: str) -> List[str]:
    words = re.findall(r"[a-z]+", str(text or "").lower())
    return [w for w in words if w not in _TITLES and len(w) > 1]


def attorney_matches(attorney: str, code: str = "", name: str = "") -> Optional[bool]:
    """Is this agent the attorney on record? True / False, or None when it cannot be told (nothing on record, or
    nothing to compare with). The code, when it appears in the text, settles it; otherwise names are compared
    ignoring titles, order and punctuation."""
    text = str(attorney or "").strip()
    if not text:
        return None
    code = re.sub(r"\D", "", str(code or ""))
    if code and re.search(rf"(?<!\d){code}(?!\d)", text):
        return True
    a, b = set(_name_tokens(name)), set(_name_tokens(text))
    if a and b:
        if len(a) >= 2 and len(b) >= 2 and (a <= b or b <= a):
            return True
        if a == b:
            return True
        from difflib import SequenceMatcher
        if SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio() >= 0.88:
            return True
        return False
    # no name saved for the agent: only another agent's code on the record proves it is someone else's
    other_code = re.search(r"(?<!\d)\d{4,6}(?!\d)", text)
    return False if other_code and code else None


def agent_verdict(attorney: str, agents: List[Dict[str, Any]]) -> str:
    """"match" | "other" | "unverified" for an attorney text against the agents the application is tagged with."""
    verdicts = [attorney_matches(attorney, a.get("agent_code", ""), a.get("name", "")) for a in agents]
    if any(v is True for v in verdicts):
        return "match"
    if verdicts and all(v is False for v in verdicts):
        return "other"
    return "unverified"


async def verify_agents(job: Dict[str, Any], user_id: str = "system", only_numbers: Optional[List[str]] = None) -> None:
    """Re-read the attorney on record (TradeMarx / IP India data, then QuickCompany) for every application tagged with one
    of the firm's agent codes and compare it with the agent's code and name. Applications the firm's own eFiling login
    listed as its own count as a match. Anything the user marked "keep" is left alone."""
    agents = {a["agent_code"]: a async for a in db.tm_agents.find({})}
    flt: Dict[str, Any] = {"agent_codes": {"$exists": True, "$ne": []}, "agent_check_override": {"$ne": True}}
    if only_numbers:
        flt["application_number"] = {"$in": only_numbers}
    docs = [d async for d in db.trademark_sphere.find(flt, {"id": 1, "application_number": 1, "attorney": 1, "agent_codes": 1,
                                                            "relation": 1, "agent_check": 1})]
    job["total"] = len(docs)
    sem = asyncio.Semaphore(3)
    counts = {"match": 0, "other": 0, "unverified": 0}

    async def one(d: Dict[str, Any]):
        async with sem:
            try:
                attorney = str(d.get("attorney") or "").strip()
                if not attorney:
                    await upsert_application(d["application_number"], source="verify", user_id=user_id)
                    attorney = str((await db.trademark_sphere.find_one({"id": d["id"]}, {"attorney": 1}) or {}).get("attorney") or "").strip()
                tagged = [agents[c] for c in d.get("agent_codes") or [] if c in agents]
                verdict = agent_verdict(attorney, tagged)
                if d.get("relation") == "own":
                    verdict = "match"  # it is in the firm's own eFiling history, which outranks how a name happens to be spelt
                await db.trademark_sphere.update_one({"id": d["id"]}, {"$set": {
                    "agent_check": verdict, "attorney_on_record": attorney, "agent_checked_at": _now()}})
                counts[verdict] += 1
            except Exception:
                logger.exception("agent check %s failed", d.get("application_number"))
                counts["unverified"] += 1
            job["done"] += 1

    try:
        await asyncio.gather(*(one(d) for d in docs))
        nameless = [c for c, a in agents.items() if not str(a.get("name") or "").strip()]
        job.update(status="done", result=counts, message=(
            f"{counts['match']} confirmed as yours, {counts['other']} filed by other agents, {counts['unverified']} could not be confirmed"
            + (f". Save a name for agent code {', '.join(nameless)} so the names can be tallied." if nameless and counts["unverified"] else "")))
    except Exception as exc:
        job["status"], job["message"] = "error", str(exc)[:300]
    finally:
        job["finished_at"] = _now()


# ── routes ─────────────────────────────────────────────────────────────────────

class AgentBody(BaseModel):
    agent_code: str = Field(..., min_length=1, max_length=20)
    name: str = Field("", max_length=120)


class ImportBody(BaseModel):
    application_numbers: List[str] = Field(..., min_length=1)
    agent_code: str = Field("", max_length=20)
    source: str = Field("upload", max_length=30)
    full_details: Optional[List[dict]] = None


class LookalikeUpdate(BaseModel):
    state: str


class JournalBody(BaseModel):
    last_checked_no: Optional[str] = Field(None, max_length=8)


# Which stored fields each search choice looks in.
SEARCH_FIELDS = {
    "number": ["application_number"],
    "mark": ["word_mark"],
    "owner": ["proprietor", "applicant_name", "client_name", "company_name"],
    "status": ["tm_status"],
}


def search_filter(text: str, field: str = "all") -> Dict[str, Any]:
    """Mongo filter for the portfolio search box.

    Several application numbers (separated by commas, spaces or new lines) match exactly; any other text is
    a case-insensitive "contains" on the chosen fields (all of them for "all")."""
    text = (text or "").strip()
    numbers = re.findall(r"\d{5,9}", text)
    if numbers and field in ("all", "number") and not re.sub(r"[\d\s,;]+", "", text):
        return {"application_number": {"$in": list(dict.fromkeys(numbers))}}
    rx = {"$regex": re.escape(text), "$options": "i"}
    fields = SEARCH_FIELDS.get(field) or [f for group in SEARCH_FIELDS.values() for f in group]
    return {"$or": [{f: rx} for f in fields]}


class HearingUpdate(BaseModel):
    state: str


class HearingNames(BaseModel):
    agent_names: List[str] = Field(default_factory=list, max_length=10)


@router.get("/hearings")
async def hearings(
    scope: str = Query("upcoming", pattern="^(upcoming|past|all)$"),
    state: str = Query("all", pattern="^(new|done|all)$"),
    user: User = Depends(get_current_user),
):
    _need_view(user)
    today = datetime.now(IST).date().isoformat()
    flt: Dict[str, Any] = {}
    if scope == "upcoming":
        flt["hearing_date"] = {"$gte": today}
    elif scope == "past":
        flt["hearing_date"] = {"$lt": today}
    if state != "all":
        flt["state"] = state
    order = 1 if scope == "upcoming" else -1
    rows = [_clean(d) async for d in db.tm_hearings.find(flt).sort("hearing_date", order).limit(500)]
    settings = await db.tm_portfolio_settings.find_one({"type": "hearings"}, {"_id": 0}) or {}
    return {"items": rows, "total": len(rows), "settings": settings, "cause_list_url": tm_hearings.CAUSE_LIST_URL}


@router.put("/hearings/{hearing_id}")
async def update_hearing(hearing_id: str, body: HearingUpdate, user: User = Depends(get_current_user)):
    _need_view(user)
    if body.state not in ("new", "done"):
        raise HTTPException(400, "State must be new or done.")
    res = await db.tm_hearings.update_one({"id": hearing_id}, {"$set": {"state": body.state, "updated_at": _now()}})
    if not res.matched_count:
        raise HTTPException(404, "Hearing not found.")
    return {"ok": True}


@router.put("/hearings-settings")
async def hearing_settings(body: HearingNames, user: User = Depends(get_current_user)):
    if not _can_manage(user):
        raise HTTPException(403, "You need permission to manage agent codes and syncs.")
    names = [n.strip()[:80] for n in body.agent_names if n and n.strip()]
    await db.tm_portfolio_settings.update_one(
        {"type": "hearings"}, {"$set": {"type": "hearings", "agent_names": names}}, upsert=True)
    return {"agent_names": names}


@router.post("/hearings/check")
async def hearings_check(user: User = Depends(get_current_user)):
    _need_view(user)
    res = await tm_hearings.check_hearings(db, force=True)
    if not res.get("ok"):
        raise HTTPException(502, f"IP India's cause list could not be read: {res.get('error')}")
    return res


def _add_months(d: date, months: int) -> date:
    from calendar import monthrange
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return d.replace(year=y, month=m, day=min(d.day, monthrange(y, m)[1]))


def _iso(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


async def _exam_rows(today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Applications with an examination report: status "Objected", or a report / reply date on record.

    pending: no reply after the report (reply due = report date + one month, rule 33(4)); replied: a reply
    (MIS-R in the eFiling history, or marked by hand) on or after the report date."""
    today = today or date.today()
    flt = {**OWN, "$or": [{"tm_status": {"$regex": "object", "$options": "i"}},
                          {"exam_report_date": {"$exists": True, "$ne": ""}},
                          {"exam_reply_date": {"$exists": True, "$ne": ""}}]}
    out = []
    async for d in db.trademark_sphere.find(flt, {"_id": 0, "id": 1, "application_number": 1, "word_mark": 1,
                                                    "class_number": 1, "tm_status": 1, "filing_date": 1,
                                                    "exam_report_date": 1, "exam_reply_date": 1, "exam_reply_form": 1,
                                                    "proprietor": 1, "client_name": 1, "detail_url": 1}):
        report, reply = _iso(d.get("exam_report_date")), _iso(d.get("exam_reply_date"))
        replied = bool(reply and (not report or reply >= report))
        due = _add_months(report, EXAM_REPLY_MONTHS) if report else None
        d["exam_due_date"] = due.isoformat() if due else ""
        d["exam_days_left"] = (due - today).days if (due and not replied) else None
        d["exam_state"] = "replied" if replied else "pending"
        out.append(d)
    return out


class ExamUpdate(BaseModel):
    exam_report_date: Optional[str] = Field(None, max_length=10)
    exam_reply_date: Optional[str] = Field(None, max_length=10)


@router.get("/examination")
async def examination(state: str = Query("pending", pattern="^(pending|replied|all)$"),
                      user: User = Depends(get_current_user)):
    _need_view(user)
    rows = await _exam_rows()
    counts = {"pending": sum(r["exam_state"] == "pending" for r in rows),
              "replied": sum(r["exam_state"] == "replied" for r in rows),
              "overdue": sum(r["exam_state"] == "pending" and (r["exam_days_left"] or 0) < 0 for r in rows),
              "no_report_date": sum(r["exam_state"] == "pending" and not r.get("exam_report_date") for r in rows)}
    if state != "all":
        rows = [r for r in rows if r["exam_state"] == state]
    if state == "replied":
        rows.sort(key=lambda r: str(r.get("exam_reply_date") or ""), reverse=True)
    else:  # most urgent first; unknown report dates last
        rows.sort(key=lambda r: (r["exam_days_left"] is None, r["exam_days_left"] if r["exam_days_left"] is not None else 0,
                                 str(r.get("application_number"))))
    return {"items": rows, "counts": counts, "reply_months": EXAM_REPLY_MONTHS,
            "rule": "Trade Marks Rules 2017, rule 33(4): reply within one month of receiving the examination report."}


@router.put("/items/{tm_id}/examination")
async def set_examination(tm_id: str, body: ExamUpdate, user: User = Depends(get_current_user)):
    _need_view(user)
    sets, unsets = {}, {}
    for key in ("exam_report_date", "exam_reply_date"):
        value = getattr(body, key)
        if value is None:
            continue
        if value == "":
            unsets[key] = ""
        elif _iso(value):
            sets[key] = value[:10]
        else:
            raise HTTPException(400, "Dates must be YYYY-MM-DD.")
    if "exam_reply_date" in sets:
        sets["exam_reply_form"] = "marked by hand"
    update: Dict[str, Any] = {"$set": {**sets, "updated_at": _now()}}
    if unsets:
        update["$unset"] = unsets
    res = await db.trademark_sphere.update_one({"id": tm_id}, update)
    if not res.matched_count:
        raise HTTPException(404, "Application not found.")
    return {"ok": True}


REMINDER_DAYS = (30, 15, 7, 1)
DEADLINE_KINDS = ("opposition_window", "filing", "other")


class DeadlineIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    date: str = Field(..., max_length=10)
    kind: str = Field("other", max_length=20)
    tm_id: Optional[str] = Field(None, max_length=60)
    note: Optional[str] = Field("", max_length=400)


async def _calendar_events(today: date, start: Optional[date] = None, end: Optional[date] = None) -> List[Dict[str, Any]]:
    """Every dated obligation in one list: renewals (valid-upto), IP India hearings, examination-report reply
    deadlines and the firm's own deadlines (opposition windows, filings, anything else)."""
    ev: List[Dict[str, Any]] = []

    def add(kind: str, key: str, when: Optional[date], title: str, sub: str = "", **extra):
        if not when:
            return
        if (start and when < start) or (end and when > end):
            return
        ev.append({"id": f"{kind}:{key}", "kind": kind, "date": when.isoformat(), "title": title, "sub": sub,
                   "days_left": (when - today).days, **extra})

    async for d in db.trademark_sphere.find({**OWN, "valid_upto": {"$exists": True, "$ne": ""}},
                                            {"_id": 0, "id": 1, "word_mark": 1, "application_number": 1, "class_number": 1,
                                             "valid_upto": 1, "valid_upto_estimated": 1, "tm_status": 1}):
        if "regist" not in str(d.get("tm_status") or "").lower():
            continue
        est = " (estimated)" if d.get("valid_upto_estimated") else ""
        add("renewal", d["id"], _iso(d.get("valid_upto")), d.get("word_mark") or d.get("application_number") or "Mark",
            f"Renewal due · Class {d.get('class_number') or '-'}{est}", tm_id=d["id"], application_number=d.get("application_number"))
    for r in await _exam_rows(today):
        if r["exam_state"] == "pending" and r.get("exam_due_date"):
            add("reply", r["id"], _iso(r["exam_due_date"]), r.get("word_mark") or r.get("application_number") or "Mark",
                "Examination reply due", tm_id=r["id"], application_number=r.get("application_number"))
    flt: Dict[str, Any] = {"state": {"$ne": "done"}}
    async for h in db.tm_hearings.find(flt, {"_id": 0}).limit(1000):
        add("hearing", h["id"], _iso(h.get("hearing_date")), h.get("word_mark") or h.get("application_number") or "Hearing",
            "Hearing on IP India cause list", tm_id=h.get("tm_id"), application_number=h.get("application_number"))
    async for k in db.tm_deadlines.find({"done": {"$ne": True}}, {"_id": 0}).limit(2000):
        add(k.get("kind") if k.get("kind") in DEADLINE_KINDS else "other", k["id"], _iso(k.get("date")), k.get("title") or "Deadline",
            k.get("note") or "", tm_id=k.get("tm_id"), custom=True)
    ev.sort(key=lambda e: (e["date"], e["title"]))
    return ev


@router.get("/calendar")
async def calendar(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), user: User = Depends(get_current_user)):
    _need_view(user)
    today = datetime.now(IST).date()
    first = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
    last = _add_months(first, 1) - timedelta(days=1)
    month_events = await _calendar_events(today, first, last)
    upcoming = await _calendar_events(today, today, today + timedelta(days=30))
    overdue = [e for e in await _calendar_events(today, today - timedelta(days=365), today - timedelta(days=1))]
    return {"month": first.strftime("%Y-%m"), "today": today.isoformat(), "events": month_events, "upcoming": upcoming,
            "overdue": overdue, "reminder_days": list(REMINDER_DAYS),
            "counts": {"due_30": len(upcoming), "hearings": sum(e["kind"] == "hearing" for e in upcoming), "overdue": len(overdue)}}


@router.post("/deadlines")
async def add_deadline(body: DeadlineIn, user: User = Depends(get_current_user)):
    _need_view(user)
    if not _iso(body.date):
        raise HTTPException(400, "Date must be YYYY-MM-DD.")
    kind = body.kind if body.kind in DEADLINE_KINDS else "other"
    doc = {"id": str(uuid.uuid4()), "title": body.title.strip(), "date": body.date[:10], "kind": kind, "tm_id": body.tm_id or None,
           "note": (body.note or "").strip(), "done": False, "created_by": getattr(user, "id", None), "created_at": _now()}
    await db.tm_deadlines.insert_one(dict(doc))
    return doc


@router.put("/deadlines/{deadline_id}")
async def update_deadline(deadline_id: str, body: DeadlineIn, user: User = Depends(get_current_user)):
    _need_view(user)
    if not _iso(body.date):
        raise HTTPException(400, "Date must be YYYY-MM-DD.")
    kind = body.kind if body.kind in DEADLINE_KINDS else "other"
    res = await db.tm_deadlines.update_one({"id": deadline_id}, {"$set": {
        "title": body.title.strip(), "date": body.date[:10], "kind": kind, "tm_id": body.tm_id or None,
        "note": (body.note or "").strip(), "updated_at": _now()}})
    if not res.matched_count:
        raise HTTPException(404, "Deadline not found.")
    return {"ok": True}


@router.post("/deadlines/{deadline_id}/done")
async def finish_deadline(deadline_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_deadlines.update_one({"id": deadline_id}, {"$set": {"done": True, "updated_at": _now()}})
    if not res.matched_count:
        raise HTTPException(404, "Deadline not found.")
    return {"ok": True}


@router.delete("/deadlines/{deadline_id}")
async def delete_deadline(deadline_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_deadlines.delete_one({"id": deadline_id})
    if not res.deleted_count:
        raise HTTPException(404, "Deadline not found.")
    return {"ok": True}


async def send_deadline_reminders(today: Optional[date] = None) -> int:
    """In-app notification to the team at 30, 15, 7 and 1 day before each dated obligation. Each
    (event, date, milestone) is sent once, so the daily check never repeats a reminder."""
    today = today or datetime.now(IST).date()
    sent = 0
    for e in await _calendar_events(today, today, today + timedelta(days=max(REMINDER_DAYS))):
        # the nearest milestone the event has reached: 30 days out sends the "30" reminder, and so on
        reached = [m for m in REMINDER_DAYS if e["days_left"] <= m]
        if not reached:
            continue
        milestone = min(reached)
        key = f"{e['id']}:{e['date']}:{milestone}"
        if await db.tm_reminders.find_one({"key": key}):
            continue
        await db.tm_reminders.insert_one({"key": key, "sent_at": _now()})
        # catching up after a gap: only the nearest milestone is announced, earlier ones are marked as sent
        for m in REMINDER_DAYS:
            if m > milestone:
                await db.tm_reminders.update_one({"key": f"{e['id']}:{e['date']}:{m}"}, {"$setOnInsert": {"sent_at": _now()}}, upsert=True)
        label = {"renewal": "Renewal", "reply": "Examination reply", "hearing": "Hearing", "opposition_window": "Opposition window",
                 "filing": "Filing deadline"}.get(e["kind"], "Deadline")
        when = "today" if e["days_left"] == 0 else f"in {e['days_left']} day{'s' if e['days_left'] != 1 else ''}"
        await _notify_managers(f"{label} {when}: {e['title']}",
                               f"{label} for {e['title']} falls on {e['date']}. Open Trademark Sphere → Renewals & calendar.")
        sent += 1
    return sent


@router.get("/overview")
async def overview(user: User = Depends(get_current_user)):
    _need_view(user)
    await _reprioritise()
    today = date.today()
    soon = (today + timedelta(days=30)).isoformat()
    agents = [_clean(a) async for a in db.tm_agents.find({}).sort("created_at", 1)]
    count = lambda flt: db.trademark_sphere.count_documents({**flt, **OWN})  # noqa: E731
    regex = lambda word: {"tm_status": {"$regex": word, "$options": "i"}}  # noqa: E731
    exam = await _exam_rows(today)
    stats = {
        "applications": await count({}),
        "registered": await count(regex("registered")),
        "objected": await count(regex("object")),
        "opposed": await count(regex("oppos")),
        "advertised": await count(regex("advertis")),
        "due_30": await count({"renewal_due": {"$gte": today.isoformat(), "$lte": soon}}),
        "exam_pending": sum(1 for r in exam if r["exam_state"] == "pending"),
        "exam_overdue": sum(1 for r in exam if r["exam_state"] == "pending" and r.get("exam_days_left") is not None
                            and r["exam_days_left"] < 0),
        "exam_replied": sum(1 for r in exam if r["exam_state"] == "replied"),
        "opposition_matters": await db.trademark_sphere.count_documents({"relation": "opposition"}),
        "other_agent": await db.trademark_sphere.count_documents({"agent_check": "other"}),
        "agent_unverified": await db.trademark_sphere.count_documents({"agent_codes": {"$exists": True, "$ne": []},
                                                                       "agent_check": {"$nin": ["match", "other"]}, **OWN}),
        "lookalikes_new": await db.tm_lookalikes.count_documents({"state": "new", "priority": "high"}),
        "journal_new": await db.tm_journal_hits.count_documents({"state": "new", "priority": "high"}),
        "hearings_upcoming": await db.tm_hearings.count_documents({"hearing_date": {"$gte": today.isoformat()}}),
        "hearings_new": await db.tm_hearings.count_documents({"state": "new"}),
    }
    by_status: Dict[str, int] = {}
    async for g in db.trademark_sphere.aggregate([{"$match": OWN}, {"$group": {"_id": "$tm_status", "n": {"$sum": 1}}}]):
        label = str(g["_id"] or "").strip() or "Unknown"
        by_status[label] = by_status.get(label, 0) + g["n"]
    status_counts = [{"label": k, "count": v} for k, v in sorted(by_status.items(), key=lambda kv: (-kv[1], kv[0].lower()))]
    checks = await db.tm_portfolio_settings.find_one({"type": "checks"}, {"_id": 0}) or {}
    journal = await db.tm_portfolio_settings.find_one({"type": "journal"}, {"_id": 0, "history": 0}) or {}
    running = _RUNNING.get(_tenant_key())
    return {
        "agents": agents, "stats": stats, "status_counts": status_counts, "can_manage": _can_manage(user),
        "trademarx_ready": tmx.configured(), "trademarx_quota": tmx.quota(), "last_check": checks, "journal": journal,
        "running_job": _JOBS.get(running) if running else None,
    }


@router.get("/items")
async def items(
    search: Optional[str] = Query(None, max_length=400),
    field: str = Query("all", pattern="^(all|number|mark|owner|status)$"),
    status: Optional[str] = Query(None, max_length=40),
    nice_class: Optional[str] = Query(None, max_length=3),
    agent: Optional[str] = Query(None, max_length=20),
    relation: str = Query("own", pattern="^(own|opposition|all|other_agent)$"),
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
):
    _need_view(user)
    flt: Dict[str, Any] = (dict(OWN) if relation == "own" else {"relation": "opposition"} if relation == "opposition"
                           else {"agent_check": "other"} if relation == "other_agent" else {})
    if search and search.strip():
        flt.update(search_filter(search, field))
    if status:
        flt["tm_status"] = {"$regex": re.escape(status), "$options": "i"}
    if nice_class:
        flt["class_number"] = str(nice_class)
    if agent:
        flt["agent_codes"] = agent
    total = await db.trademark_sphere.count_documents(flt)
    rows = [_clean(d) async for d in db.trademark_sphere.find(flt).sort("updated_at", -1).skip(skip).limit(limit)]
    ids = [r["id"] for r in rows]
    counts: Dict[str, int] = {}
    if ids:
        async for c in db.tm_lookalikes.aggregate([
            {"$match": {"tm_id": {"$in": ids}, "state": {"$ne": "dismissed"}, "priority": "high"}},
            {"$group": {"_id": "$tm_id", "n": {"$sum": 1}}},
        ]):
            counts[c["_id"]] = c["n"]
    for r in rows:
        r["lookalike_count"] = counts.get(r["id"], 0)
    return {"items": rows, "total": total}


@router.post("/items/{tm_id}/refresh")
async def refresh_item(tm_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    doc = await db.trademark_sphere.find_one({"id": tm_id})
    if not doc:
        raise HTTPException(404, "Application not found.")
    result = await upsert_application(doc["application_number"], source="refresh", user_id=user.id)
    if tmx.configured() and (doc.get("word_mark") or "").strip():
        try:
            marks = await _portfolio_marks()
            await lookalikes_for({**doc, **(await db.trademark_sphere.find_one({"id": tm_id}) or {})},
                                 {_norm_no(m.get("application_number")) for m in marks})
        except Exception as exc:
            logger.info("look-alike refresh for %s failed: %s", tm_id, exc)
    return {"result": result, "item": _clean(await db.trademark_sphere.find_one({"id": tm_id}))}


@router.delete("/items/{tm_id}")
async def delete_item(tm_id: str, user: User = Depends(get_current_user)):
    _need_manage(user)
    res = await db.trademark_sphere.delete_one({"id": tm_id})
    await db.tm_lookalikes.delete_many({"tm_id": tm_id})
    await db.tm_journal_hits.delete_many({"tm_id": tm_id})
    await db.trademark_sphere_reminders.delete_many({"trademark_id": tm_id})
    return {"deleted": res.deleted_count}


@router.get("/agents")
async def list_agents(user: User = Depends(get_current_user)):
    _need_view(user)
    rows = [_clean(a) async for a in db.tm_agents.find({}).sort("created_at", 1)]
    codes = {a["agent_code"] for a in rows}
    held_by = {code: 0 for code in codes}
    if codes:  # one read for all the agents
        async for t in db.trademark_sphere.find({"agent_codes": {"$in": list(codes)}}, {"_id": 0, "agent_codes": 1}):
            held = t.get("agent_codes")
            for code in codes.intersection(held if isinstance(held, list) else [held]):
                held_by[code] += 1
    for a in rows:
        a["applications"] = held_by[a["agent_code"]]
    return rows


@router.post("/agents")
async def add_agent(body: AgentBody, user: User = Depends(get_current_user)):
    _need_manage(user)
    code = re.sub(r"\s+", "", body.agent_code).upper()
    if not re.fullmatch(r"[A-Z0-9/\-]{1,20}", code):
        raise HTTPException(400, "Agent code can have letters, digits, / and - only.")
    if await db.tm_agents.find_one({"agent_code": code}):
        raise HTTPException(409, f"Agent code {code} is already added.")
    aid = str(uuid.uuid4())
    doc = {"_id": aid, "id": aid, "agent_code": code, "name": body.name.strip(), "added_by": user.id,
           "added_by_name": getattr(user, "full_name", "") or "", "created_at": _now(), "last_synced_at": None}
    await db.tm_agents.insert_one(doc)
    return _clean(doc)


@router.delete("/agents/{agent_id}")
async def remove_agent(agent_id: str, user: User = Depends(get_current_user)):
    """Removes the code only; the applications stay in the portfolio."""
    _need_manage(user)
    agent = await db.tm_agents.find_one({"id": agent_id})
    if not agent:
        raise HTTPException(404, "Agent code not found.")
    await db.tm_agents.delete_one({"id": agent_id})
    await db.trademark_sphere.update_many({"agent_codes": agent["agent_code"]},
                                          {"$pull": {"agent_codes": agent["agent_code"]}})
    return {"deleted": 1}


class AgentName(BaseModel):
    name: str = Field("", max_length=120)


@router.put("/agents/{agent_id}")
async def rename_agent(agent_id: str, body: AgentName, user: User = Depends(get_current_user)):
    _need_manage(user)
    res = await db.tm_agents.update_one({"id": agent_id}, {"$set": {"name": body.name.strip()}})
    if not res.matched_count:
        raise HTTPException(404, "Agent code not found.")
    return {"ok": True}


@router.post("/agents/verify")
async def verify_all_agents(user: User = Depends(get_current_user)):
    """Check every application against the attorney on record. Runs in the background; poll /jobs/{id}."""
    _need_manage(user)
    if not await db.tm_agents.count_documents({}):
        raise HTTPException(400, "Add an agent code first.")
    job = _new_job("agent-verify")
    asyncio.create_task(verify_agents(job, user.id))
    return job


@router.post("/items/{tm_id}/keep")
async def keep_item(tm_id: str, user: User = Depends(get_current_user)):
    """The user confirms this application is theirs although the attorney on record differs; it is not re-checked."""
    _need_manage(user)
    res = await db.trademark_sphere.update_one({"id": tm_id}, {"$set": {"agent_check": "match", "agent_check_override": True}})
    if not res.matched_count:
        raise HTTPException(404, "Application not found.")
    return {"ok": True}


class ConfirmBody(BaseModel):
    confirm: bool = False


@router.post("/other-agent/remove")
async def remove_other_agent(body: ConfirmBody, user: User = Depends(get_current_user)):
    """Delete every application marked as filed by another agent. Needs {"confirm": true}; cannot be undone."""
    _need_manage(user)
    if not body.confirm:
        raise HTTPException(400, "Confirm the removal first.")
    ids = [d["id"] async for d in db.trademark_sphere.find({"agent_check": "other"}, {"id": 1})]
    if ids:
        await db.trademark_sphere.delete_many({"id": {"$in": ids}})
        await db.tm_lookalikes.delete_many({"tm_id": {"$in": ids}})
        await db.tm_journal_hits.delete_many({"tm_id": {"$in": ids}})
        await db.trademark_sphere_reminders.delete_many({"trademark_id": {"$in": ids}})
    return {"deleted": len(ids)}


@router.post("/agents/{agent_id}/sync")
async def sync_agent(agent_id: str, user: User = Depends(get_current_user)):
    """Find every application under this agent code (QuickCompany attorney pages) and import/refresh each."""
    _need_manage(user)
    agent = await db.tm_agents.find_one({"id": agent_id})
    if not agent:
        raise HTTPException(404, "Agent code not found.")
    job = _new_job("agent-sync", agent_code=agent["agent_code"])

    async def go():
        try:
            from backend.trademark_sphere import scrape_by_attorney_code
            numbers = [_norm_no(n) for n in await scrape_by_attorney_code(agent["agent_code"])]
            numbers = sorted({n for n in numbers if n})[:MAX_IMPORT]
        except Exception as exc:
            job.update(status="error", message=f"Couldn't read applications for {agent['agent_code']}: {exc}"[:300],
                       finished_at=_now())
            return
        job["total"] = len(numbers)
        if not numbers:
            job.update(status="done", message=(
                "No applications were found for this agent code. Use IP India eFiling login or Upload list "
                "to bring them in; the code stays saved to tag them."), finished_at=_now())
        else:
            await _import_many(job, numbers, agent_code=agent["agent_code"], source="agent code", user_id=user.id)
            if job.get("status") == "done":  # the page lists links beyond the agent's own filings: confirm the attorney on each
                try:
                    await verify_agents({"done": 0}, user.id, only_numbers=numbers)
                except Exception:
                    logger.exception("post-sync agent check failed")
        await db.tm_agents.update_one({"id": agent_id}, {"$set": {"last_synced_at": _now(), "last_found": len(numbers)}})

    asyncio.create_task(go())
    return job


@router.post("/import")
async def import_numbers(body: ImportBody, user: User = Depends(get_current_user)):
    """Upload a list, or hand over the numbers from the agent's IP India eFiling login."""
    _need_manage(user)
    numbers = sorted({_norm_no(n) for n in body.application_numbers if _norm_no(n)})
    if not numbers:
        raise HTTPException(400, "No application numbers found. They should be digits, e.g. 5786788.")
    if len(numbers) > MAX_IMPORT:
        raise HTTPException(400, f"Up to {MAX_IMPORT} applications at a time.")
    code = re.sub(r"\s+", "", body.agent_code).upper()
    if code and not await db.tm_agents.find_one({"agent_code": code}):
        aid = str(uuid.uuid4())
        await db.tm_agents.insert_one({"_id": aid, "id": aid, "agent_code": code, "name": "", "added_by": user.id,
                                       "added_by_name": getattr(user, "full_name", "") or "", "created_at": _now()})
    prefetched = {_norm_no(d.get("application_number")): d for d in (body.full_details or []) if isinstance(d, dict)}
    source = body.source if body.source in ("upload", "ipindia-efiling") else "upload"
    job = _new_job("import", total=len(numbers), agent_code=code)
    asyncio.create_task(_import_many(job, numbers, agent_code=code, source=source, user_id=user.id,
                                     prefetched=prefetched))
    if code:
        await db.tm_agents.update_one({"agent_code": code}, {"$set": {"last_synced_at": _now()}})
    return job


@router.get("/jobs/{job_id}")
async def job_status(job_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    job = _JOBS.get(job_id)
    if not job or job.get("tenant") != _tenant_key():
        raise HTTPException(404, "This job has finished or the server restarted.")
    return job


@router.get("/lookalikes")
async def list_lookalikes(
    state: str = Query("new", max_length=12),
    tm_id: Optional[str] = Query(None, max_length=40),
    same_class: Optional[bool] = Query(None),
    show: str = Query("relevant", pattern="^(relevant|all)$"),
    skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
):
    _need_view(user)
    await _reprioritise()
    flt: Dict[str, Any] = {}
    if state != "all":
        flt["state"] = state
    if tm_id:
        flt["tm_id"] = tm_id
    if same_class is not None:
        flt["same_class"] = same_class
    if show == "relevant":
        flt["priority"] = "high"
    total = await db.tm_lookalikes.count_documents(flt)
    hidden = 0 if show == "all" else await db.tm_lookalikes.count_documents(
        {**{k: v for k, v in flt.items() if k != "priority"}, "priority": "low"})
    rows = [_clean(d) async for d in db.tm_lookalikes.find(flt).sort([("same_class", -1), ("found_at", -1)])
            .skip(skip).limit(limit)]
    return {"items": rows, "total": total, "hidden_low": hidden}


@router.put("/lookalikes/{item_id}")
async def update_lookalike(item_id: str, body: LookalikeUpdate, user: User = Depends(get_current_user)):
    _need_view(user)
    if body.state not in LOOKALIKE_STATES:
        raise HTTPException(400, "State must be new, watching or dismissed.")
    for coll in (db.tm_lookalikes, db.tm_journal_hits):
        res = await coll.update_one({"id": item_id}, {"$set": {"state": body.state, "state_by": user.id,
                                                              "state_at": _now()}})
        if res.matched_count:
            return {"ok": True}
    raise HTTPException(404, "Not found.")


@router.get("/journal")
async def journal_overview(
    journal_no: Optional[str] = Query(None, max_length=8),
    state: str = Query("all", max_length=12),
    show: str = Query("relevant", pattern="^(relevant|all)$"),
    user: User = Depends(get_current_user),
):
    _need_view(user)
    await _reprioritise()
    settings = await db.tm_portfolio_settings.find_one({"type": "journal"}, {"_id": 0}) or {}
    flt: Dict[str, Any] = {}
    no = _norm_no(journal_no) or _norm_no(settings.get("last_checked_no"))
    if no:
        flt["journal_no"] = no
    if state != "all":
        flt["state"] = state
    if show == "relevant":
        flt["priority"] = "high"
    hits = [_clean(d) async for d in db.tm_journal_hits.find(flt).sort([("same_class", -1), ("found_at", -1)]).limit(500)]
    return {"settings": settings, "journal_no": no, "hits": hits}


@router.put("/journal")
async def set_journal(body: JournalBody, user: User = Depends(get_current_user)):
    """Set the last journal already reviewed; the weekly check reads the ones after it."""
    _need_manage(user)
    no = _norm_no(body.last_checked_no)
    if not no:
        raise HTTPException(400, "Enter a journal number, e.g. 2250.")
    await db.tm_portfolio_settings.update_one({"type": "journal"},
                                              {"$set": {"type": "journal", "last_checked_no": no}}, upsert=True)
    return {"ok": True, "last_checked_no": no}


@router.post("/journal/check")
async def journal_check(body: JournalBody, user: User = Depends(get_current_user)):
    _need_manage(user)
    if not tmx.configured():
        raise HTTPException(503, "TradeMarx key is not set on the server.")
    try:
        return await check_journal(body.last_checked_no or "")
    except tmx.TradeMarxError as exc:
        raise HTTPException(502 if exc.status != 404 else 404, str(exc))


@router.post("/check-now")
async def check_now(user: User = Depends(get_current_user)):
    _need_manage(user)
    running = _RUNNING.get(_tenant_key())
    if running and _JOBS.get(running, {}).get("status") == "running":
        return _JOBS[running]
    job = _new_job("checks")
    asyncio.create_task(run_checks(job, every_days=1))  # anything not looked at today, within today's limits
    return job
