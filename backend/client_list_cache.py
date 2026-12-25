"""The client list, kept ready in this server's memory.

Reading the whole list from the database takes many seconds (it is over 1 MB and the database plan limits how much
may travel), yet it rarely changes and is asked for all the time: many screens need it, and the desktop software
keeps a copy. A list already read is served again until something is written to the clients collection.

Writes are noticed by watching the database commands this server sends, so every route counts, whichever database
handle it uses. A change made from outside this server process is picked up within TTL_SECONDS.
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict

from pymongo import monitoring

TTL_SECONDS = float(os.environ.get("CLIENT_LIST_CACHE_TTL_SECONDS", "600"))
MAX_ENTRIES = 40
_WRITES = {"insert", "update", "delete", "findAndModify", "drop", "dropDatabase", "renameCollection"}

_revision = 0
_watching = False                       # stays off (no caching) unless writes are being watched
_entries: "OrderedDict[tuple, tuple]" = OrderedDict()
_inflight: dict = {}


def changed() -> None:
    global _revision
    _revision += 1
    _entries.clear()


class _Watcher(monitoring.CommandListener):
    def __init__(self):
        self._writing = set()

    def started(self, event):
        name = event.command_name
        if name not in _WRITES:
            return
        target = str(event.command.get(name) or "")
        if name in ("dropDatabase", "renameCollection") or target == "clients":
            self._writing.add(event.request_id)
            changed()

    def _finished(self, event):
        if event.request_id in self._writing:
            self._writing.discard(event.request_id)
            changed()                   # a list read while the write was still running is dropped too

    succeeded = failed = _finished


def watcher() -> monitoring.CommandListener:
    """Give this to the database client's event_listeners."""
    global _watching
    _watching = True
    return _Watcher()


async def get(key: tuple, read):
    """`read()`'s rows, reused while no client has been written. `key` must hold everything that changes the answer,
    including which records this person may see."""
    if not _watching or TTL_SECONDS <= 0:
        return await read()
    hit = _entries.get(key)
    if hit and hit[0] == _revision and hit[1] > time.monotonic():
        return [dict(r) for r in hit[2]]
    flight = (key, _revision, asyncio.get_running_loop())
    task = _inflight.get(flight)
    if task is None:                    # several screens asking at once share one read
        async def run():
            rows = await read()
            if flight[1] == _revision:
                _entries[key] = (flight[1], time.monotonic() + TTL_SECONDS, rows)
                _entries.move_to_end(key)
                while len(_entries) > MAX_ENTRIES:
                    _entries.popitem(last=False)
            return rows
        task = _inflight[flight] = asyncio.ensure_future(run())
        task.add_done_callback(lambda _t: _inflight.pop(flight, None))
    return [dict(r) for r in await asyncio.shield(task)]
