"""TradeMarx public trademark API (admin.trademarx.in).

Three read-only endpoints, all keyed with TRADEMARX_API_KEY (a Render setting — never in code or the browser):

    GET /api/public/v1/trademarks/search?name=...&class=...   marks by name (+ Nice class)
    GET /api/public/v1/trademarks/journal?journalNo=...       marks published in a Trade Marks Journal
    GET /api/public/v1/trademarks/{applicationNo}/status      one application's status

Auth is the X-API-Key header. Free-tier limits (shared by every firm on this server, since there is one key):
200 search and 200 journal requests a day, 50 status lookups a day, 20 rows a page, pages 0–49. Every response
carries X-RateLimit-Limit / -Remaining / -Reset; quotas roll over at midnight IST. The client remembers the last
numbers per kind of call and refuses to call again once a kind is used up, so a day's work stops cleanly.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("trademarx")

BASE_URL = os.environ.get("TRADEMARX_BASE_URL", "https://admin.trademarx.in/api/public/v1/trademarks").rstrip("/")
TIMEOUT = httpx.Timeout(25.0, connect=10.0)
MAX_PAGES = 50  # page=0..49 → the first 1,000 matches

# kind → {"limit", "remaining", "reset"} from the last response's X-RateLimit-* headers
_QUOTA: Dict[str, Dict[str, Optional[float]]] = {}


class TradeMarxError(Exception):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def api_key() -> str:
    return (os.environ.get("TRADEMARX_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


def _kind(path: str) -> str:
    return "status" if path.endswith("/status") else "journal" if path.startswith("/journal") else "search"


def _int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _remember(kind: str, resp: httpx.Response) -> None:
    h = resp.headers
    q = _QUOTA.setdefault(kind, {"limit": None, "remaining": None, "reset": None})
    for key, header in (("limit", "x-ratelimit-limit"), ("remaining", "x-ratelimit-remaining"), ("reset", "x-ratelimit-reset")):
        if _int(h.get(header)) is not None:
            q[key] = _int(h.get(header))
    if resp.status_code == 429:
        q["remaining"] = 0
        retry = _int(h.get("retry-after"))
        if retry is not None and not q.get("reset"):
            q["reset"] = int(time.time()) + retry


def available(kind: str, reserve: int = 0) -> bool:
    """True unless today's quota for this kind is known to be at or below `reserve`."""
    q = _QUOTA.get(kind)
    if not q or q.get("remaining") is None:
        return True
    if q.get("reset") and time.time() >= float(q["reset"]):
        return True  # rolled over since we last heard
    return q["remaining"] > reserve


def quota() -> Dict[str, Dict[str, Any]]:
    out = {}
    for kind in ("search", "journal", "status"):
        q = dict(_QUOTA.get(kind) or {})
        if q.get("reset") and time.time() >= float(q["reset"]):
            q["remaining"] = q.get("limit")
        out[kind] = {"limit": q.get("limit"), "remaining": q.get("remaining"), "reset": q.get("reset")}
    return out


async def _get(path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """GET a TradeMarx path. Returns {"status", "data", "auth", "next", "total"}."""
    if not configured():
        raise TradeMarxError("TRADEMARX_API_KEY is not set on the server.")
    kind = _kind(path)
    if not available(kind):
        raise TradeMarxError(f"Today's TradeMarx {kind} limit is used up; it resets at midnight IST.", 429)
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    headers = {"Accept": "application/json", "User-Agent": "Taskosphere-TrademarkSphere/1.0", "X-API-Key": api_key()}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        resp = await client.get(f"{BASE_URL}{path}", params=params, headers=headers)
    _remember(kind, resp)
    try:
        data: Any = resp.json()
    except ValueError:
        data = resp.text[:2000]
    nxt = None
    link = (resp.links or {}).get("next", {}).get("url") if resp.status_code == 200 else None
    if link:
        nxt = dict(httpx.URL(link).params)
    return {"status": resp.status_code, "data": data, "auth": "x-api-key", "next": nxt,
            "total": _int(resp.headers.get("x-total-count"))}


def _unwrap(result: Dict[str, Any]) -> Any:
    status = result.get("status")
    data = result.get("data")
    if status and 200 <= status < 300:
        return data
    msg = data.get("message") or data.get("error") if isinstance(data, dict) else str(data)[:300]
    raise TradeMarxError(f"TradeMarx answered {status}: {msg or 'no message'}", status)


async def search(name: str, nice_class: Optional[str | int] = None, page: Optional[int] = None) -> Any:
    return _unwrap(await _get("/search", {"name": name, "class": nice_class, "page": page}))


async def journal(journal_no: Optional[str | int] = None, page: Optional[int] = None) -> Any:
    """One page of a journal's filings (the latest filings when journal_no is empty)."""
    return _unwrap(await _get("/journal", {"journalNo": journal_no, "page": page}))


async def journal_all(journal_no: str | int, max_pages: int = MAX_PAGES, reserve: int = 0) -> Dict[str, Any]:
    """Every page of a journal (up to the API's 1,000-row depth) while today's journal quota lasts."""
    records: list = []
    params: Dict[str, Any] = {"journalNo": journal_no}
    total = None
    pages = 0
    complete = True
    while pages < max_pages:
        if not available("journal", reserve):
            complete = False
            break
        res = await _get("/journal", params)
        data = _unwrap(res)
        total = res.get("total") if total is None else total
        records.extend(_records(data))
        pages += 1
        if not res.get("next"):
            break
        params = res["next"]
    else:
        complete = False
    return {"records": records, "pages": pages, "total": total, "complete": complete}


async def status(application_no: str | int) -> Any:
    app = str(application_no).strip()
    if not app.isdigit():
        raise TradeMarxError("Application number must be digits only.")
    return _unwrap(await _get(f"/{app}/status"))


# ── self-test ──────────────────────────────────────────────────────────────────

def _shape(data: Any) -> Dict[str, Any]:
    """Describe a response without copying its records into logs: type, size, keys, first-record keys."""
    out: Dict[str, Any] = {"type": type(data).__name__}
    if isinstance(data, dict):
        out["keys"] = sorted(data.keys())[:25]
        for k in ("data", "results", "items", "trademarks", "records"):
            if isinstance(data.get(k), list):
                out["list_key"], out["count"] = k, len(data[k])
                if data[k] and isinstance(data[k][0], dict):
                    out["record_keys"] = sorted(data[k][0].keys())[:40]
                break
        for k in ("total", "totalCount", "count", "total_results"):
            if k in data:
                out[k] = data[k]
    elif isinstance(data, list):
        out["count"] = len(data)
        if data and isinstance(data[0], dict):
            out["record_keys"] = sorted(data[0].keys())[:40]
    else:
        out["text"] = str(data)[:200]
    return out


def _records(data: Any) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items", "trademarks", "records"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def _pick(rec: dict, *names: str) -> Optional[str]:
    for n in names:
        v = rec.get(n)
        if v not in (None, ""):
            return str(v)
    return None


async def self_test(name: str = "PRODIGIST", nice_class: str = "35",
                    application_no: Optional[str] = None, journal_no: Optional[str] = None) -> Dict[str, Any]:
    """Call all three endpoints once and report status codes and response shape (no record contents)."""
    report: Dict[str, Any] = {"configured": configured(), "base_url": BASE_URL}
    if not configured():
        return report

    async def run(label: str, path: str, params: Optional[dict] = None):
        try:
            res = await _get(path, params)
            report[label] = {"http": res["status"], "auth": res["auth"], **_shape(res["data"])}
            return res
        except Exception as exc:  # network, DNS, TLS
            report[label] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            return None

    # Try the given name first, then well-known marks, until search returns a record to test the other two with.
    tries = [(name, nice_class), ("TATA", "35"), ("AMUL", "29"), ("INFOSYS", "42"), ("APPLE", "9")]
    recs: list = []
    for n, c in tries:
        s = await run("search", "/search", {"name": n, "class": c})
        recs = _records(s["data"]) if s and s.get("status") == 200 else []
        report["search"]["tried"] = f"{n} / class {c}"
        if recs or not s or s.get("status") != 200:
            break
    first = recs[0] if recs and isinstance(recs[0], dict) else {}
    application_no = application_no or _pick(first, "applicationNo", "application_no", "applicationNumber", "appNo")
    if application_no:
        await run("status", f"/{application_no}/status")
    else:
        report["status"] = {"skipped": "no application number to try"}
    await run("journal", "/journal", {"journalNo": journal_no} if journal_no else None)  # latest filings if no number
    report["working"] = all(
        isinstance(report.get(k), dict) and report[k].get("http") == 200 for k in ("search", "status", "journal")
    )
    return report
