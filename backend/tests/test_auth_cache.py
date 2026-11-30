"""Login lookups are cached briefly, and any real change to users/companies/licences clears them."""
import asyncio
import time

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

from backend import auth_cache  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_cached_values_are_reused_copied_and_expire(monkeypatch):
    async def go():
        calls = {"n": 0}

        async def lookup():
            calls["n"] += 1
            return {"ids": ["a"]}

        v1 = await auth_cache.cached("k", 30, lookup)
        v1["ids"].append("tampered")                   # a caller cannot change the cache
        v2 = await auth_cache.cached("k", 30, lookup)
        assert calls["n"] == 1 and v2 == {"ids": ["a"]}
        real = time.monotonic
        monkeypatch.setattr(auth_cache.time, "monotonic", lambda: real() + 31)
        await auth_cache.cached("k", 30, lookup)
        assert calls["n"] == 2                          # expired -> read again
    run(go())


def test_real_changes_clear_the_cache_but_no_op_writes_do_not():
    async def go():
        raw = auth_cache.ClearingDatabase(AsyncMongoMockClient()["auth_cache_test"])
        await raw.users.insert_one({"id": "u1", "is_active": True})
        calls = {"n": 0}

        async def user():
            calls["n"] += 1
            return await raw.users.find_one({"id": "u1"}, {"_id": 0})

        assert (await auth_cache.cached(("user_doc", "u1"), 30, user))["is_active"] is True
        await raw.users.update_one({"id": "u1"}, {"$set": {"is_active": True}})     # nothing changed
        await auth_cache.cached(("user_doc", "u1"), 30, user)
        assert calls["n"] == 1
        await raw.users.update_one({"id": "u1"}, {"$set": {"is_active": False}})    # deactivated
        assert (await auth_cache.cached(("user_doc", "u1"), 30, user))["is_active"] is False
        assert calls["n"] == 2
        # other collections never clear the login cache
        await raw.invoices.insert_one({"id": "i"})
        await auth_cache.cached(("user_doc", "u1"), 30, user)
        assert calls["n"] == 2
    run(go())


def test_tenant_wrapper_writes_clear_too():
    from backend import report_cache
    auth_cache._store[("x",)] = (time.monotonic() + 60, auth_cache._generation, 1)
    report_cache.bump("companies")
    assert ("x",) not in auth_cache._store
