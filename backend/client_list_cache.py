"""Large, often-read lists, kept ready in this server's memory: the client list and the accounting ledger.

Reading them from the database takes many seconds (they are over 1 MB and the database plan limits how much may
travel), yet they rarely change and are asked for all the time: many screens need the client list, the desktop
software keeps a copy of it, and each Finix panel works from the whole ledger. A list already read is served again
until something in that collection changes.

Changes are noticed by watching the database commands this server sends, so every route counts, whichever database
handle it uses. A change made from outside this server process is picked up within TTL_SECONDS.
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict

from pymongo import monitoring

from backend import report_cache

TTL_SECONDS = float(os.environ.get("CLIENT_LIST_CACHE_TTL_SECONDS", "600"))
MAX_ENTRIES = 300
_WRITES = {"insert", "update", "delete", "findAndModify", "drop", "dropDatabase", "renameCollection"}

_revisions: dict = {}                   # collection -> number of changes seen
_everything = 0                         # a database dropped or renamed
_watching = False                       # stays off (no caching) unless writes are being watched
_entries: "OrderedDict[tuple, tuple]" = OrderedDict()
_inflight: dict = {}


def changed(collection: str = "clients") -> None:
    global _everything
    if collection == "*":
        _everything += 1
        report_cache.clear()
        return
    _revisions[collection] = _revisions.get(collection, 0) + 1
    if collection in report_cache.FINANCE_COLLECTIONS:
        report_cache.bump(collection)   # finished reports are out of date too


def _nothing_changed(command: str, reply) -> bool:
    """A write that matched or altered nothing (re-saving the same value) keeps the lists."""
    if not isinstance(reply, dict):
        return False
    if command == "update":
        return reply.get("nModified") == 0 and not reply.get("upserted")
    if command in ("insert", "delete"):
        return reply.get("n") == 0
    if command == "findAndModify":
        return (reply.get("lastErrorObject") or {}).get("n") == 0
    return False


class _Watcher(monitoring.CommandListener):
    def __init__(self):
        self._writing: dict = {}

    def started(self, event):
        name = event.command_name
        if name not in _WRITES:
            return
        everything = name in ("dropDatabase", "renameCollection")
        self._writing[event.request_id] = "*" if everything else str(event.command.get(name) or "")

    # Counted once the write is done: a list read while it was still running carries the older number.
    def succeeded(self, event):
        target = self._writing.pop(event.request_id, None)
        if target and not _nothing_changed(event.command_name, getattr(event, "reply", None)):
            changed(target)

    def failed(self, event):
        target = self._writing.pop(event.request_id, None)
        if target:
            changed(target)             # it may have been applied in part


def watcher() -> monitoring.CommandListener:
    """Give this to the database client's event_listeners."""
    global _watching
    _watching = True
    report_cache.writes_are_watched()
    return _Watcher()


async def get(key: tuple, read, collection: str = "clients"):
    """`read()`'s rows from `collection`, reused while nothing in it has changed. `key` must hold everything that
    changes the answer, including which records this person may see."""
    if not _watching or TTL_SECONDS <= 0:
        return await read()
    revision = (_everything, _revisions.get(collection, 0))
    key = (collection, *key)
    hit = _entries.get(key)
    if hit and hit[0] == revision and hit[1] > time.monotonic():
        _entries.move_to_end(key)
        return [dict(r) for r in hit[2]]
    flight = (key, revision, asyncio.get_running_loop())
    task = _inflight.get(flight)
    if task is None:                    # several screens asking at once share one read
        async def run():
            rows = await read()
            if revision == (_everything, _revisions.get(collection, 0)):
                _entries[key] = (revision, time.monotonic() + TTL_SECONDS, rows)
                _entries.move_to_end(key)
                while len(_entries) > MAX_ENTRIES:
                    _entries.popitem(last=False)
            return rows
        task = _inflight[flight] = asyncio.ensure_future(run())
        task.add_done_callback(lambda _t: _inflight.pop(flight, None))
    return [dict(r) for r in await asyncio.shield(task)]


# ── the two reads the screens use ────────────────────────────────────────────
def _watched(db) -> bool:
    """Only the server's own database handle reports its writes here; anything else is always read afresh."""
    from backend import dependencies
    return db is dependencies.db


async def rows(db, collection: str, query: dict, projection=None, sort=None, skip: int = 0, limit=None) -> list:
    """`db.<collection>.find(...)` as a list, reused while the collection is unchanged. The key is the database and
    the full filter this request would really use, so nobody is answered with another person's records."""
    async def read():
        source = getattr(db, collection)
        cursor = source.find(query, projection) if projection is not None else source.find(query)
        if sort:
            cursor = cursor.sort(*sort)
        if skip:
            cursor = cursor.skip(skip)
        if limit:
            cursor = cursor.limit(limit)
        return await cursor.to_list(length=limit)

    if not _watched(db):
        return await read()
    from backend.tenant_runtime import records_key
    key = (records_key(collection, query), repr(projection), repr(sort), skip, limit)
    return await get(key, read, collection=collection)


async def count(db, collection: str, query: dict) -> int:
    async def read():
        return [{"n": await getattr(db, collection).count_documents(query)}]

    if not _watched(db):
        return (await read())[0]["n"]
    from backend.tenant_runtime import records_key
    return (await get((records_key(collection, query), "count"), read, collection=collection))[0]["n"]
