"""Finished answers for the panels that open with a page (Dashboard, Meetrix, ROC Sphere, Engagex, summaries).

Each panel asks the database several questions, and the free database plan answers slowly when many screens ask at
once. An answer already worked out is sent again while none of the records it was made from have changed, for at
most `ttl` seconds (some figures, such as "overdue", also move with the clock).

The key holds the person, their rights and the companies this request may see, so nobody gets another person's
answer. Changes are noticed the same way as for the client list (client_list_cache), and caching is off when they
cannot be noticed. Permission checks belong in the route, before this is called.
"""
from __future__ import annotations

import asyncio
import copy
import json
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from backend import client_list_cache as watched
from backend import tenant_runtime as tenant

MAX_ENTRIES = 400
_IST = timezone(timedelta(hours=5, minutes=30))
_entries: "OrderedDict[str, tuple]" = OrderedDict()
_inflight: dict = {}


def clear() -> None:
    _entries.clear()
    _inflight.clear()


def _person(user) -> list:
    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()
    return [str(getattr(user, field, "") or "") for field in ("id", "role", "company_id", "commercial_customer_id")] + [
        sorted(str(d) for d in (getattr(user, "departments", None) or [])), permissions]


def _scope() -> list:
    return [tenant.authenticated_company_id(), tenant.authenticated_tenant_database_name(),
            tenant.in_platform_owner_context(), tenant.in_system_context(),
            sorted(tenant._current_tenant_company_ids.get()),
            sorted(tenant._current_platform_owner_company_ids.get())]


async def answer(db, name: str, user, collections: tuple, compute, *, params: tuple = (), ttl: float = 120.0):
    """`compute()`'s result, reused while nothing in `collections` has changed."""
    from backend import dependencies
    if not watched._watching or db is not dependencies.db:
        return await compute()

    def revision():
        return (watched._everything, *(watched._revisions.get(c, 0) for c in collections))

    before = revision()
    key = json.dumps([name, _person(user), _scope(), datetime.now(_IST).date().isoformat(), list(params)],
                     sort_keys=True, default=str)
    hit = _entries.get(key)
    if hit and hit[0] == before and hit[1] > time.monotonic():
        _entries.move_to_end(key)
        return copy.deepcopy(hit[2])
    flight = (key, before, asyncio.get_running_loop())
    task = _inflight.get(flight)
    if task is None:                    # several screens asking at once share one computation
        async def run():
            value = await compute()
            if before == revision():
                _entries[key] = (before, time.monotonic() + ttl, value)
                _entries.move_to_end(key)
                while len(_entries) > MAX_ENTRIES:
                    _entries.popitem(last=False)
            return value
        task = _inflight[flight] = asyncio.ensure_future(run())
        task.add_done_callback(lambda _t: _inflight.pop(flight, None))
    return copy.deepcopy(await asyncio.shield(task))
