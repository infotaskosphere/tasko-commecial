import asyncio
from types import SimpleNamespace

from backend import client_list_cache as cache
from backend import report_cache


def _write(watch, name, target, reply, rid=1):
    watch.started(SimpleNamespace(command_name=name, command={name: target}, request_id=rid))
    watch.succeeded(SimpleNamespace(command_name=name, reply=reply, request_id=rid))


def test_list_is_reused_until_something_in_it_changes(monkeypatch):
    monkeypatch.setattr(cache, "_watching", False)
    monkeypatch.setattr(report_cache, "_watched", False)
    watch = cache.watcher()
    reads = []

    async def read():
        reads.append(1)
        return [{"id": "c1"}]

    async def run():
        first = await cache.get(("reuse",), read)
        first[0]["id"] = "changed by caller"
        assert (await cache.get(("reuse",), read)) == [{"id": "c1"}]
        _write(watch, "update", "tasks", {"nModified": 1})
        _write(watch, "update", "clients", {"n": 1, "nModified": 0})     # same value saved again
        await cache.get(("reuse",), read)
        assert len(reads) == 1
        _write(watch, "update", "clients", {"n": 1, "nModified": 1})
        await cache.get(("reuse",), read)
        assert len(reads) == 2
        await cache.get(("reuse",), read, collection="journal_lines")    # kept apart from the client list
        before = report_cache.revision()
        _write(watch, "insert", "journal_lines", {"n": 2})
        await cache.get(("reuse",), read, collection="journal_lines")
        assert len(reads) == 4 and report_cache.revision() > before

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
