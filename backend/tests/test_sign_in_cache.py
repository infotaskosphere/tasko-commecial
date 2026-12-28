"""Sign-in lookups are answered from memory for a few seconds, and any change that matters clears them."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

from backend import auth_cache  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _db():
    """A raw handle over an in-memory database, and the database itself for changes made behind the app's back."""
    auth_cache.clear()
    real = AsyncMongoMockClient()["sign_in_cache_test"]
    return auth_cache.ClearingDatabase(real), real


def test_remembered_only_during_sign_in():
    async def go():
        raw, real = _db()
        await raw.users.insert_one({"id": "u1", "status": "active"})

        async def status():
            return (await raw.users.find_one({"id": "u1"}, {"_id": 0}))["status"]

        assert await status() == "active"
        await real.users.update_one({"id": "u1"}, {"$set": {"status": "inactive"}})
        assert await status() == "inactive"                     # ordinary code always reads the database

        with auth_cache.signing_in():
            assert await status() == "inactive"
            await real.users.update_one({"id": "u1"}, {"$set": {"status": "active"}})
            assert await status() == "inactive"                 # remembered for a few seconds
    run(go())


def test_changes_through_the_app_count_at_once():
    async def go():
        raw, _real = _db()
        await raw.sessions.insert_one({"token_hash": "h", "status": "active",
                                       "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)})

        @auth_cache.sign_in_reads
        async def live():
            return await raw.sessions.find_one({"token_hash": "h", "status": "active",
                                                "expires_at": {"$gt": datetime.now(timezone.utc)}})

        assert await live()
        await raw.sessions.update_one({"token_hash": "h"}, {"$set": {"status": "revoked"}})     # sign out
        assert await live() is None
        await raw.sessions.insert_one({"token_hash": "h", "status": "active",
                                       "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)})
        assert await live()                                      # a new sign-in is seen at once too
    run(go())


def test_a_last_seen_stamp_keeps_the_memory():
    async def go():
        raw, real = _db()
        await raw.sessions.insert_one({"token_hash": "h", "status": "active"})

        @auth_cache.sign_in_reads
        async def status():
            return (await raw.sessions.find_one({"token_hash": "h"}))["status"]

        assert await status() == "active"
        await real.sessions.update_one({"token_hash": "h"}, {"$set": {"status": "revoked"}})    # unseen by the app
        await raw.sessions.update_one({"token_hash": "h"}, {"$set": {"last_seen_at": datetime.now(timezone.utc)}})
        assert await status() == "active"                        # the stamp alone does not forget
        await raw.sessions.update_one({"token_hash": "h"}, {"$set": {"last_seen_at": 1, "status": "replaced"}})
        assert await status() == "replaced"
        assert auth_cache.stamp_due("k") is True
        assert auth_cache.stamp_due("k") is False
    run(go())


def test_lists_are_remembered_and_cleared_too():
    async def go():
        raw, real = _db()
        await raw.companies.insert_one({"id": "b", "owner": "x"})
        await raw.companies.insert_one({"id": "a", "owner": "x"})

        @auth_cache.sign_in_reads
        async def ids():
            return [row["id"] for row in await raw.companies.find({"owner": "x"}, {"_id": 0}).sort("id", 1).to_list(10)]

        @auth_cache.sign_in_reads
        async def looped():
            return [row["id"] async for row in raw.companies.find({"owner": "x"}, {"_id": 0})]

        assert await ids() == ["a", "b"] and sorted(await looped()) == ["a", "b"]
        await real.companies.insert_one({"id": "c", "owner": "x"})
        assert await ids() == ["a", "b"]
        await raw.companies.delete_one({"id": "a"})
        assert await ids() == ["b", "c"]
    run(go())


def test_can_be_switched_off(monkeypatch):
    async def go():
        raw, real = _db()
        await raw.users.insert_one({"id": "u1", "n": 1})
        monkeypatch.setattr(auth_cache, "SIGN_IN_TTL", 0)
        with auth_cache.signing_in():
            await raw.users.find_one({"id": "u1"})
            await real.users.update_one({"id": "u1"}, {"$set": {"n": 2}})
            assert (await raw.users.find_one({"id": "u1"}))["n"] == 2
    run(go())
