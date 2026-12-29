"""Meetrix tenancy, access and small helpers. All records live in the central DB, pinned to a company."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from backend import dependencies as _dependencies
from backend.platform_owner import is_platform_owner

SESSIONS = "meetrix_sessions"
VOCAB = "meetrix_vocab"
PREFS = "meetrix_prefs"

MODULE_FLAG = "can_access_meetrix"
PAGE_FLAG = "can_view_meetrix"


def tenant_db():
    """Request/tenant-routed database (ClientSync clients and other tenant collections)."""
    return _dependencies.db


def raw_db():
    database = getattr(_dependencies, "_raw_db", None)
    return database if database is not None else _dependencies.db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso() -> str:
    return utcnow().isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def company_id_of(user: Any) -> str:
    from backend.tenant_runtime import authenticated_company_id

    cid = str(authenticated_company_id() or getattr(user, "company_id", "") or "").strip()
    if not cid:
        raise HTTPException(status_code=403, detail="Your account is not linked to a company workspace.")
    return cid


def scoped(company_id: str, query: Optional[Mapping[str, Any]] = None) -> dict:
    base = dict(query or {})
    if base.get("company_id") not in (None, company_id):
        raise HTTPException(status_code=403, detail="Cross-company access is not permitted.")
    base["company_id"] = company_id
    return base


def _role(user: Any) -> str:
    role = getattr(user, "role", "")
    return str(getattr(role, "value", role) or "").strip().lower()


def is_admin(user: Any) -> bool:
    return is_platform_owner(user) or _role(user) == "admin"


def require_access(user: Any) -> None:
    """Defense in depth; the commercial module guard also caps tenants by licence."""
    if is_platform_owner(user):
        return
    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()
    permissions = permissions or {}
    if not (permissions.get(MODULE_FLAG) and permissions.get(PAGE_FLAG)):
        raise HTTPException(status_code=403, detail="Meetrix is not enabled for your account.")


def require_page(user: Any, page_flag: str) -> None:
    """One Meetrix page. Until an admin ticks or unticks it, it follows Meetrix itself."""
    require_access(user)
    if is_admin(user):
        return
    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()
    if (permissions or {}).get(page_flag) is False:
        raise HTTPException(status_code=403, detail="This Meetrix page is not enabled for your account.")


_WS = re.compile(r"\s+")


def clean(text: Any, limit: int = 20000) -> str:
    return _WS.sub(" ", str(text or "")).strip()[:limit]


def apply_vocab(text: str, replacements: list[dict]) -> str:
    """Replace words the engine mis-heard with the spelling the user taught (whole-word, case-insensitive)."""
    out = text or ""
    for item in sorted(replacements or [], key=lambda r: -len(r.get("heard_as") or "")):
        heard, term = (item.get("heard_as") or "").strip(), (item.get("term") or "").strip()
        if heard and term and heard.lower() != term.lower():
            out = re.sub(rf"(?<!\w){re.escape(heard)}(?!\w)", term, out, flags=re.IGNORECASE)
    return out
