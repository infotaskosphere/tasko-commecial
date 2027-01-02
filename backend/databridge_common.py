"""
databridge_common.py - what every Databridge module shares: database handle, permissions, financial years,
client lookup, per-client settings and the learned ledger rules.

Collections (all company-scoped, see tenant_runtime.TENANT_COLLECTIONS):
  databridge_documents   purchase / sales invoices read from files or Excel
  databridge_files       the uploaded files themselves (bytes), kept out of the document so lists stay light
  databridge_statements  one row per bank statement read
  databridge_bank_lines  the lines of those statements
  databridge_batches     every export (Tally file or Finix posting), with what is needed to undo it
  databridge_rules       learned party -> ledger choices and saved Excel column mappings
  databridge_settings    per-client Tally ledger names and options
  databridge_ledgers     ledgers and stock items the client has created through Databridge
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from backend import dependencies as _dep
from backend.accounting_ai.finix_access import is_admin_role, permissions_dict
from backend.databridge_tally import DEFAULT_OPTIONS, fy_bounds


class _DB:
    """Late-bound handle so tests can swap backend.dependencies.db."""

    def __getattr__(self, name: str):
        return getattr(_dep.db, name)


db = _DB()


def uid() -> str:
    return str(uuid.uuid4())


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------- permissions


def can_use(user: Any) -> bool:
    if is_admin_role(user):
        return True
    p = permissions_dict(user)
    if p.get("can_view_databridge") is not None:       # ticked or unticked in the Permission Matrix
        return bool(p.get("can_view_databridge"))
    return bool(p.get("can_view_compliance") or p.get("can_view_compliance_dashboard"))


def require_use(user: Any) -> None:
    if not can_use(user):
        raise HTTPException(403, "Access denied. Ask your admin to give you access to CompliGenie.")


def can_post_finix(user: Any) -> bool:
    if is_admin_role(user):
        return True
    return bool(permissions_dict(user).get("can_post_journal_entries"))


def can_see_finix(user: Any) -> bool:
    from backend.accounting_ai.finix_access import can_view_finix
    return can_view_finix(user)


# ---------------------------------------------------------------------------- financial year


def fy_label_of(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def current_fy() -> str:
    return fy_label_of(date.today())


def fy_choices(back: int = 5) -> List[str]:
    y = int(current_fy()[:4])
    return [f"{y - i}-{str(y - i + 1)[-2:]}" for i in range(-1, back)]


def check_fy(fy: str) -> str:
    fy = (fy or "").strip() or current_fy()
    if not fy_bounds(fy):
        raise HTTPException(400, "Financial year must look like 2025-26.")
    return fy


# ---------------------------------------------------------------------------- clients and settings


ADHOC_PREFIX = "dbx_"          # clients added inside Databridge (not in the client master) carry this id prefix


def adhoc_query(user: Any) -> Dict[str, Any]:
    """Databridge-only clients: an administrator (or anyone who sees every client) sees all of them, everyone else
    only the ones they added, the same way the client list is limited to the clients assigned to them."""
    from backend.dependencies import build_client_query
    return {} if not build_client_query(user) else {"created_by": str(getattr(user, "id", "") or "")}


def adhoc_as_client(c: Dict[str, Any]) -> Dict[str, Any]:
    """A Databridge-only client in the same shape as a client-list entry."""
    return {"id": c["id"], "company_name": c.get("name") or "", "gstin": c.get("gstin") or "", "state": c.get("state") or "", "adhoc": True}


async def get_client(user: Any, client_id: str) -> Dict[str, Any]:
    """The client (company whose books are being prepared), only if this user may see it. It is either in the
    client list or one added inside Databridge."""
    from backend.dependencies import build_client_query
    client_id = (client_id or "").strip()
    if not client_id:
        raise HTTPException(400, "Choose a client first.")
    if client_id.startswith(ADHOC_PREFIX):
        a = await db.databridge_clients.find_one({"id": client_id, **adhoc_query(user)}, {"_id": 0})
        if not a:
            raise HTTPException(404, "Client not found, or you do not have access to it.")
        return adhoc_as_client(a)
    q = {"id": client_id, **build_client_query(user)}
    c = await db.clients.find_one(q, {"_id": 0})
    if not c:
        raise HTTPException(404, "Client not found, or you do not have access to it.")
    return c


def norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


async def get_settings(client_id: str) -> Dict[str, Any]:
    saved = await db.databridge_settings.find_one({"client_id": client_id}, {"_id": 0}) or {}
    options = {**DEFAULT_OPTIONS, **(saved.get("options") or {})}
    return {"client_id": client_id, "options": options, "tally_version": saved.get("tally_version") or "",
            "tally_company": saved.get("tally_company") or "", "finix_company_id": saved.get("finix_company_id") or "",
            "bank_ledgers": saved.get("bank_ledgers") or [], "rate_ledgers": saved.get("rate_ledgers") or {"purchase": {}, "sales": {}},
            "tally_names": saved.get("tally_names") or None}


# ---------------------------------------------------------------------------- learned rules


def party_key(name: str, gstin: str = "") -> str:
    g = (gstin or "").strip().upper()
    return f"gstin:{g}" if re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g) else f"name:{norm(name)}"


async def rule_for(client_id: str, kind: str, key: str) -> Optional[Dict[str, Any]]:
    return await db.databridge_rules.find_one({"client_id": client_id, "kind": kind, "key": key}, {"_id": 0})


async def save_rule(client_id: str, kind: str, key: str, value: Dict[str, Any], user_id: str, label: str = "") -> None:
    now = now_iso()
    await db.databridge_rules.update_one(
        {"client_id": client_id, "kind": kind, "key": key},
        {"$set": {"value": value, "label": label, "updated_at": now, "updated_by": user_id},
         "$setOnInsert": {"id": uid(), "client_id": client_id, "kind": kind, "key": key, "created_at": now},
         "$inc": {"times_used": 1}},
        upsert=True,
    )
