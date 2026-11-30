"""Short-lived cache for the lookups every signed-in request repeats.

Each request used to re-read the user record, the whole company registry, every
licence and up to 20,000 user records (to tell licensee companies apart) and to
re-save the owner workspace marker, all twice, before doing any real work: about
14 database round trips, ~3 s per click with a remote database.

These lookups change rarely, so their results are kept for a few seconds:
* entries expire quickly (``ttl`` 20-60 s), so a change always shows up soon;
* any write to users / companies / licences through the app clears everything
  at once (see ``report_cache.bump``), so normal edits take effect immediately;
* values are deep-copied in and out, so a caller can never modify the cache;
* only results of lookups are cached - every security decision is still made on
  each request from these (fresh or seconds-old) facts.
"""
from __future__ import annotations

import asyncio
import copy
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Hashable

AUTH_COLLECTIONS = frozenset({
    "users", "companies", "commercial_licenses", "commercial_license_customers", "commercial_customers",
    "licenses", "license_activations", "identity_email_links", "tenants", "organizations",
})
_MAX_ENTRIES = 2000
_store: "OrderedDict[Hashable, tuple]" = OrderedDict()
_inflight: dict = {}
_generation = 0


def clear() -> None:
    """Forget everything (called on any write to users / companies / licences)."""
    global _generation
    _generation += 1
    _store.clear()


def note_write(collection: str) -> None:
    if collection in AUTH_COLLECTIONS:
        clear()


async def cached(key: Hashable, ttl: float, fn: Callable[[], Awaitable[Any]]) -> Any:
    now = time.monotonic()
    hit = _store.get(key)
    if hit and hit[0] > now and hit[1] == _generation:
        _store.move_to_end(key)
        return copy.deepcopy(hit[2])
    # One lookup at a time per key: concurrent requests wait for the same result.
    task = _inflight.get(key)
    loop = asyncio.get_running_loop()
    if task is not None and (task.done() or task.get_loop() is not loop):
        task = None                         # finished, or from another event loop (scheduler threads)
    if task is None:
        gen = _generation

        async def run():
            value = await fn()
            if gen == _generation:          # nothing changed while we were reading
                _store[key] = (time.monotonic() + ttl, gen, copy.deepcopy(value))
                _store.move_to_end(key)
                while len(_store) > _MAX_ENTRIES:
                    _store.popitem(last=False)
            return value

        task = asyncio.ensure_future(run())
        _inflight[key] = task
        try:
            value = await asyncio.shield(task)
        finally:
            if _inflight.get(key) is task and task.done():
                _inflight.pop(key, None)
        return copy.deepcopy(value)
    return copy.deepcopy(await asyncio.shield(task))


# ── Direct (raw) writes also clear the cache ────────────────────────────────
# Some identity code writes users / companies / licences straight to the raw
# database handle, bypassing the tenant wrapper's write hook. The raw handle is
# wrapped so those writes clear the cache as well; reads are untouched.
_WRITE_METHODS = frozenset({
    "insert_one", "insert_many", "update_one", "update_many", "replace_one", "delete_one", "delete_many",
    "find_one_and_update", "find_one_and_replace", "find_one_and_delete", "bulk_write", "drop",
})


def _changed_something(method: str, result) -> bool:
    """A write that changed nothing (e.g. re-saving the same marker) keeps the cache."""
    if result is None:
        return True                                  # failed or unknown: be safe
    if method.startswith(("update", "replace")):
        modified = getattr(result, "modified_count", None)
        upserted = getattr(result, "upserted_id", None)
        if modified is None:
            return True
        return bool(modified) or upserted is not None
    if method.startswith("delete"):
        deleted = getattr(result, "deleted_count", None)
        return True if deleted is None else bool(deleted)
    return True


class _ClearingCollection:
    __slots__ = ("_c",)

    def __init__(self, collection):
        object.__setattr__(self, "_c", collection)

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if name in _WRITE_METHODS and callable(attr):
            async def write(*args, **kwargs):
                result = None
                try:
                    result = await attr(*args, **kwargs)
                    return result
                finally:
                    if _changed_something(name, result):
                        clear()
            return write
        return attr

    def __getitem__(self, name):
        return self._c[name]


class ClearingDatabase:
    """Raw database handle whose writes to identity collections clear the auth cache."""
    __slots__ = ("_db",)

    def __init__(self, database):
        object.__setattr__(self, "_db", database)

    def _wrap(self, name, collection):
        return _ClearingCollection(collection) if name in AUTH_COLLECTIONS else collection

    def __getitem__(self, name):
        return self._wrap(name, self._db[name])

    def __getattr__(self, name):
        attr = getattr(self._db, name)
        if name in AUTH_COLLECTIONS:
            return _ClearingCollection(attr)
        return attr
