"""The search at the top of OneNexa: one box over the office's own records.

Each list is read through the web app's own API with the person's own sign-in, exactly like AI Search
(backend/ai_search_office.py). So the licence, the Permission Matrix and record visibility are those of the pages:
a list the person cannot open is simply not searched. Nothing is stored and nothing goes to an AI company.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.ai_search_office import Refused, _api_for, _finished, _rows_of, allowed, day_of
from backend import workbox

logger = logging.getLogger("office.search")

PER_GROUP = 25
GROUPS = ("clients", "individuals", "tasks", "compliance", "documents", "ledger_entries")
CATEGORIES = {"all": GROUPS, "clients": ("clients", "individuals"), "tasks": ("tasks",), "compliance": ("compliance",),
              "documents": ("documents",), "ledger": ("ledger_entries",)}


def words_of(text: Any) -> List[str]:
    return [w for w in re.split(r"[^\w@.]+", str(text or "").lower()) if w]


def matches(wanted: List[str], *fields: Any) -> bool:
    """Every word typed begins some word of the record, in any order; numbers and codes may also match inside."""
    have = [w for f in fields for w in words_of(f)]
    return all(any(h.startswith(w) or (len(w) >= 4 and any(c.isdigit() for c in w) and w in h) for h in have) for w in wanted)


def _people(client: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [p for p in client.get("contact_persons") or [] if isinstance(p, dict) and p.get("name")]


def _day(value: Any) -> Optional[str]:
    found = day_of(value)
    return found.isoformat() if found else None


async def search(request: Any, user: Any, query: str, category: str) -> Dict[str, Any]:
    groups = CATEGORIES.get(category, GROUPS)
    wanted = words_of(query)
    out: Dict[str, Any] = {"query": query.strip(), "category": category, **{g: [] for g in GROUPS}}
    if not wanted:
        return {**out, "total": 0}
    api = _api_for(request)

    async def rows(topic: str, path: str, key: str, **params: Any) -> List[Dict[str, Any]]:
        if not allowed(user, topic):
            return []
        try:
            return _rows_of(await api("GET", path, **({"params": params} if params else {})), key)
        except Refused:
            return []                                   # this person's page, or this firm's licence, does not have it
        except Exception:
            logger.warning("office search: %s could not be read", path, exc_info=True)
            return []

    nothing: Callable[[], Awaitable[List[Dict[str, Any]]]] = lambda: asyncio.sleep(0, result=[])
    need = lambda *names: any(n in groups for n in names)
    clients, tasks, dues, papers, dscs, invoices, team = await asyncio.gather(
        rows("clients", "/clients", "clients") if need("clients", "individuals") else nothing(),
        rows("tasks", "/tasks", "tasks") if need("tasks", "clients") else nothing(),
        rows("duedates", "/duedates", "due_dates", include_compliance="true") if need("compliance", "clients") else nothing(),
        rows("documents", "/documents", "documents") if need("documents") else nothing(),
        rows("dsc", "/dsc", "data", search=query.strip(), limit=100) if need("documents") else nothing(),
        rows("invoices", "/invoices", "invoices", page=1, page_size=100, search=query.strip()) if need("ledger_entries") else nothing(),
        workbox.team(str(user.id)),
    )
    names = {p["id"]: p.get("full_name") or "" for p in team}

    for c in clients:
        if need("clients") and matches(wanted, c.get("company_name"), c.get("gstin"), c.get("pan"), c.get("cin"), c.get("phone"), c.get("email")):
            own = [t for t in tasks if t.get("client_id") == c.get("id")]
            filings = [d for d in dues if d.get("client_id") == c.get("id")]
            out["clients"].append({
                "id": c.get("id"), "title": c.get("company_name") or "Client", "gstin": c.get("gstin"), "pan": c.get("pan"),
                "subtitle": str(c.get("client_type_label") or c.get("client_type") or "").replace("_", " ").title(),
                "assigned_to_name": names.get(c.get("assigned_to") or ""), "status": c.get("status") or "active",
                "task_count": len(own), "open_task_count": sum(not _finished(t) for t in own),
                "compliance_count": len(filings), "pending_compliance_count": sum(not _finished(d) for d in filings),
                "link": "/clients"})
        if need("individuals"):
            out["individuals"] += [{
                "id": f"{c.get('id')}:{i}", "client_id": c.get("id"), "title": p["name"], "subtitle": p.get("designation") or "Contact person",
                "company_name": c.get("company_name"), "din": p.get("din"), "link": "/clients"}
                for i, p in enumerate(_people(c)) if matches(wanted, p["name"], p.get("din"), p.get("phone"), p.get("email"), p.get("pan"))]
    if need("tasks"):
        out["tasks"] = [{"id": t.get("id"), "title": t.get("title") or "Task", "subtitle": t.get("client_name") or "", "status": t.get("status"),
                         "due_date": _day(t.get("due_date")), "assigned_to_name": names.get(t.get("assigned_to") or "") or t.get("assigned_to_name"),
                         "link": "/tasks"}
                        for t in tasks if matches(wanted, t.get("title"), t.get("client_name"), t.get("description"))]
    if need("compliance"):
        out["compliance"] = [{"id": d.get("id"), "title": d.get("title") or d.get("name") or "Due date", "subtitle": d.get("client_name") or d.get("category") or "",
                              "status": d.get("status"), "due_date": _day(d.get("due_date")), "link": "/compliance"}
                             for d in dues if matches(wanted, d.get("title"), d.get("name"), d.get("client_name"), d.get("category"))]
    if need("documents"):
        out["documents"] = [{"id": d.get("id"), "title": d.get("document_name") or d.get("document_type") or "Document", "subtitle": d.get("holder_name") or "",
                             "company_name": d.get("associated_with"), "status": d.get("current_status"), "link": "/documents"}
                            for d in papers if matches(wanted, d.get("document_name"), d.get("document_type"), d.get("holder_name"), d.get("associated_with"))]
        out["documents"] += [{"id": d.get("id"), "title": f"DSC of {d.get('holder_name') or ''}".strip(), "subtitle": "Digital signature",
                              "company_name": d.get("associated_with"), "status": d.get("current_status"), "due_date": _day(d.get("expiry_date")), "link": "/dsc"}
                             for d in dscs if matches(wanted, d.get("holder_name"), d.get("associated_with"), d.get("pan"))]
    if need("ledger_entries"):
        out["ledger_entries"] = [{"id": r.get("id"), "title": r.get("invoice_no") or "Invoice", "subtitle": r.get("client_name") or "",
                                  "amount": r.get("grand_total"), "due_date": _day(r.get("due_date")), "link": "/invoicing"}
                                 for r in invoices if matches(wanted, r.get("invoice_no"), r.get("client_name"), r.get("client_gstin"))]
    out["total"] = sum(len(out[g]) for g in GROUPS)
    for g in GROUPS:
        out[g] = out[g][:PER_GROUP]
    return out


async def client_profile(request: Any, user: Any, client_id: str) -> Optional[Dict[str, Any]]:
    if not allowed(user, "clients"):
        return None
    try:
        rows = _rows_of(await _api_for(request)("GET", "/clients"), "clients")
    except Refused:
        return None
    found = next((c for c in rows if c.get("id") == client_id), None)
    if not found:
        return None
    names = {p["id"]: p.get("full_name") or "" for p in await workbox.team(str(user.id))}
    kind = str(found.get("client_type_label") or found.get("client_type") or "").replace("_", " ").title()
    return {"client": {**{k: found.get(k) for k in ("id", "company_name", "status", "email", "phone", "gstin", "pan", "cin", "city", "state")},
                       "client_type": kind, "assigned_to_name": names.get(found.get("assigned_to") or "") or "Unassigned"}}
