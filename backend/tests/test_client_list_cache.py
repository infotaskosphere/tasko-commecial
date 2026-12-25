import asyncio
from types import SimpleNamespace

from backend import client_list_cache as cache


def _event(name, target, rid=1):
    return SimpleNamespace(command_name=name, command={name: target}, request_id=rid)


def test_list_is_reused_until_a_client_is_written(monkeypatch):
    monkeypatch.setattr(cache, "_watching", False)
    watch = cache.watcher()
    cache.changed()
    reads = []

    async def read():
        reads.append(1)
        return [{"id": "c1"}]

    async def run():
        first = await cache.get(("db", "q"), read)
        first[0]["id"] = "changed by caller"
        assert (await cache.get(("db", "q"), read)) == [{"id": "c1"}]
        await cache.get(("db", "other person"), read)
        assert len(reads) == 2
        watch.started(_event("update", "tasks"))
        await cache.get(("db", "q"), read)
        assert len(reads) == 2
        watch.started(_event("update", "clients", 7))
        await cache.get(("db", "q"), read)          # read while the write is running...
        watch.succeeded(_event("update", "clients", 7))
        await cache.get(("db", "q"), read)          # ...so read again once it has finished
        assert len(reads) == 4

    asyncio.run(run())


def test_nothing_is_kept_when_writes_are_not_watched(monkeypatch):
    monkeypatch.setattr(cache, "_watching", False)
    reads = []

    async def read():
        reads.append(1)
        return []

    async def run():
        await cache.get(("k",), read)
        await cache.get(("k",), read)

    asyncio.run(run())
    assert len(reads) == 2
