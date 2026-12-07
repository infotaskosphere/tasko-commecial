"""TradeMarx public trademark API (admin.trademarx.in).

Three read-only endpoints, all keyed with TRADEMARX_API_KEY (a Render setting — never in code or the browser):

    GET /api/public/v1/trademarks/search?name=...&class=...   marks by name (+ Nice class)
    GET /api/public/v1/trademarks/journal?journalNo=...       marks published in a Trade Marks Journal
    GET /api/public/v1/trademarks/{applicationNo}/status      one application's status

The key's header is not documented in the email we have, so the client tries the usual two
(Authorization: Bearer, then X-API-Key) and remembers whichever the server accepts.

Licence condition from TradeMarx: their attribution link must stay visible on prodigist.in
(served HTML, outside the footer); the key is suspended after 3 weekly misses.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("trademarx")

BASE_URL = os.environ.get("TRADEMARX_BASE_URL", "https://admin.trademarx.in/api/public/v1/trademarks").rstrip("/")
TIMEOUT = httpx.Timeout(25.0, connect=10.0)

_HEADER_STYLES = ("bearer", "x-api-key")
_working_style: Optional[str] = None


class TradeMarxError(Exception):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def api_key() -> str:
    return (os.environ.get("TRADEMARX_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


def _headers(style: str) -> Dict[str, str]:
    key = api_key()
    base = {"Accept": "application/json", "User-Agent": "Taskosphere-TrademarkSphere/1.0"}
    if style == "bearer":
        return {**base, "Authorization": f"Bearer {key}"}
    return {**base, "X-API-Key": key}


async def _get(path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """GET a TradeMarx path. Returns {"status": int, "data": json-or-text, "auth": style}."""
    global _working_style
    if not configured():
        raise TradeMarxError("TRADEMARX_API_KEY is not set on the server.")
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    styles = [_working_style] if _working_style else list(_HEADER_STYLES)
    last: Dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        for style in styles:
            resp = await client.get(f"{BASE_URL}{path}", params=params, headers=_headers(style))
            try:
                data: Any = resp.json()
            except ValueError:
                data = resp.text[:2000]
            last = {"status": resp.status_code, "data": data, "auth": style}
            if resp.status_code not in (401, 403):
                _working_style = style
                return last
    return last


def _unwrap(result: Dict[str, Any]) -> Any:
    status = result.get("status")
    data = result.get("data")
    if status and 200 <= status < 300:
        return data
    msg = data.get("message") or data.get("error") if isinstance(data, dict) else str(data)[:300]
    raise TradeMarxError(f"TradeMarx answered {status}: {msg or 'no message'}", status)


async def search(name: str, nice_class: Optional[str | int] = None) -> Any:
    return _unwrap(await _get("/search", {"name": name, "class": nice_class}))


async def journal(journal_no: str | int) -> Any:
    return _unwrap(await _get("/journal", {"journalNo": journal_no}))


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
    journal_no = journal_no or _pick(first, "journalNo", "journal_no", "journalNumber", "journal")
    if application_no:
        await run("status", f"/{application_no}/status")
    else:
        report["status"] = {"skipped": "no application number to try"}
    if journal_no:
        await run("journal", "/journal", {"journalNo": journal_no})
    else:
        report["journal"] = {"skipped": "no journal number to try"}
    report["working"] = all(
        isinstance(report.get(k), dict) and report[k].get("http") == 200 for k in ("search", "status", "journal")
    )
    return report
