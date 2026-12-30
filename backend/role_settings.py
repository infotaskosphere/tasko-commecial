"""Where Admin > Roles settings are kept: one set per licensee.

Role settings used to be one shared set, so a change made by one licensee's administrator reached every other
licensee. Each firm now has its own rows in `role_definitions`, marked with `firm`. The first time a firm needs
them it gets a copy of the shared rows (so nothing changes for anyone on the day of the split); the shared rows are
never written again. The firm comes from the signed-in person's licence, never from the browser.
"""
from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

COLLECTION = "role_definitions"
BUILTIN = ("admin", "manager", "staff")
_READY = "__copied__"                 # row that says "this firm has its own set", so a deleted role stays deleted
_HIDDEN = {"_id": 0, "firm": 0}
_ready_firms: set[str] = set()
_REMEMBER_SECONDS = 15.0              # sign-in checks only; another server process sees a change within this time
_remembered: Dict[str, tuple] = {}


def _col():
    from backend import dependencies

    return dependencies.db[COLLECTION]


def current_firm() -> Optional[str]:
    from backend.commercial_tenant_scope import authenticated_customer_id
    from backend.tenant_runtime import authenticated_company_id, in_platform_owner_context

    if in_platform_owner_context():
        return "platform-owner"
    customer = str(authenticated_customer_id() or "").strip()
    if customer:
        return f"customer:{customer}"
    company = str(authenticated_company_id() or "").strip()
    return f"company:{company}" if company else None


async def _used_here(doc: Dict[str, Any]) -> bool:
    """A role somebody made up is copied only to the firm that uses it or made it."""
    from backend import dependencies

    who: List[Dict[str, Any]] = [{"role_key": doc["key"]}]
    if doc.get("created_by"):
        who.append({"id": doc["created_by"]})
    return bool(await dependencies.db.users.find_one({"$or": who}, {"_id": 0, "id": 1}))


async def _own_set(firm: str) -> None:
    if firm in _ready_firms:
        return
    col = _col()
    if not await col.find_one({"_id": f"{firm}|{_READY}"}):
        for doc in await col.find({"firm": {"$exists": False}}, {"_id": 0}).to_list(500):
            key = doc.get("key")
            if not key or (key not in BUILTIN and not await _used_here(doc)):
                continue
            # fixed _id and insert-only: two screens opening together cannot copy twice or undo an edit
            await col.update_one({"_id": f"{firm}|{key}"}, {"$setOnInsert": {**doc, "firm": firm}}, upsert=True)
        await col.update_one({"_id": f"{firm}|{_READY}"}, {"$setOnInsert": {"firm": firm, "key": _READY}}, upsert=True)
    _ready_firms.add(firm)


async def _firm_to_change() -> str:
    firm = current_firm()
    if not firm:
        raise HTTPException(status_code=403, detail="Your firm could not be identified, so roles cannot be changed.")
    await _own_set(firm)
    return firm


async def all_docs(remembered: bool = False) -> Dict[str, dict]:
    firm = current_firm()
    if not firm:
        return {}                     # no firm: the built-in defaults, never somebody else's settings
    hit = _remembered.get(firm) if remembered else None
    if hit and hit[0] > time.monotonic():
        return copy.deepcopy(hit[1])
    await _own_set(firm)
    docs = await _col().find({"firm": firm, "key": {"$ne": _READY}}, _HIDDEN).to_list(500)
    out = {d["key"]: d for d in docs}
    _remembered[firm] = (time.monotonic() + _REMEMBER_SECONDS, copy.deepcopy(out))
    return out


async def get(key: str) -> Optional[dict]:
    firm = current_firm()
    if not firm or key == _READY:
        return None
    await _own_set(firm)
    return await _col().find_one({"_id": f"{firm}|{key}"}, _HIDDEN)


async def add(doc: Dict[str, Any]) -> None:
    firm = await _firm_to_change()
    await _col().insert_one({**doc, "_id": f"{firm}|{doc['key']}", "firm": firm})
    _remembered.pop(firm, None)


async def change(key: str, fields: Dict[str, Any]) -> None:
    firm = await _firm_to_change()
    await _col().update_one({"_id": f"{firm}|{key}"}, {"$set": {**fields, "key": key, "firm": firm}}, upsert=True)
    _remembered.pop(firm, None)


async def remove(key: str) -> None:
    firm = await _firm_to_change()
    await _col().delete_one({"_id": f"{firm}|{key}"})
    _remembered.pop(firm, None)
