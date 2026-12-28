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

Sign-in itself (who is this, is the session still good, what does the licence
allow) is remembered the same way: inside a function marked ``sign_in_reads``,
``find_one`` / ``find`` on the identity and session collections are answered
from memory for ``SIGN_IN_CACHE_SECONDS`` (10; 0 switches it off). Any write to
those collections through the app, such as signing out, signing in elsewhere,
deactivating a user or changing a licence, clears it at once. Only a change
made straight in the database waits for the seconds to run out.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import functools
import os
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Hashable

AUTH_COLLECTIONS = frozenset({
    "users", "companies", "commercial_licenses", "commercial_license_customers", "commercial_customers",
    "licenses", "license_activations", "identity_email_links", "tenants", "organizations",
})
# Who is signed in: writes here clear the cache too, so sign-out and "revoke" are immediate.
SESSION_COLLECTIONS = frozenset({"sessions", "session_manager", "desktop_agent_devices"})
WATCHED_COLLECTIONS = AUTH_COLLECTIONS | SESSION_COLLECTIONS
# "Last seen" stamps change nothing a sign-in decides.
_STAMPS = frozenset({"last_seen_at"})
SIGN_IN_TTL = float(os.environ.get("SIGN_IN_CACHE_SECONDS", "10") or 0)
_MAX_ENTRIES = 2000
_store: "OrderedDict[Hashable, tuple]" = OrderedDict()
_inflight: dict = {}
_generation = 0
_signing_in: "contextvars.ContextVar[bool]" = contextvars.ContextVar("auth_cache_signing_in", default=False)
_stamped: dict = {}


@contextlib.contextmanager
def signing_in():
    """Inside this block, lookups of identity and session records may come from memory."""
    token = _signing_in.set(True)
    try:
        yield
    finally:
        _signing_in.reset(token)


def sign_in_reads(fn):
    """Mark a sign-in step: its lookups of identity and session records may come from memory."""
    @functools.wraps(fn)
    async def step(*args, **kwargs):
        with signing_in():
            return await fn(*args, **kwargs)
    return step


def stamp_due(key: Hashable, every: float = 60.0) -> bool:
    """True at most once per ``every`` seconds for ``key``: a remembered record cannot say it was just stamped."""
    now = time.monotonic()
    if _stamped.get(key, 0.0) > now:
        return False
    if len(_stamped) > _MAX_ENTRIES:
        _stamped.clear()
    _stamped[key] = now + every
    return True


def clear() -> None:
    """Forget everything (called on any write to users / companies / licences)."""
    global _generation
    _generation += 1
    _store.clear()


def note_write(collection: str) -> None:
    if collection in WATCHED_COLLECTIONS:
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


def _lookup_key(value):
    """The same question asked a moment later must give the same key: "not expired yet" is one question."""
    if isinstance(value, dict):
        return tuple((k, "not expired" if k == "expires_at" and isinstance(v, dict) and set(v) == {"$gt"} else _lookup_key(v))
                     for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return tuple(_lookup_key(v) for v in value)
    return repr(value)


class _RememberedCursor:
    """``find(...)`` during sign-in: sort/skip/limit then ``to_list`` or ``async for``, answered from memory."""

    def __init__(self, owner, collection, args, kwargs):
        self._owner, self._collection, self._args, self._kwargs, self._steps = owner, collection, args, kwargs, []

    def _real(self):
        cursor = self._collection.find(*self._args, **self._kwargs)
        for name, args, kwargs in self._steps:
            cursor = getattr(cursor, name)(*args, **kwargs)
        return cursor

    def __getattr__(self, name):
        if name in ("sort", "skip", "limit"):
            def step(*args, **kwargs):
                self._steps.append((name, args, kwargs))
                return self
            return step
        return getattr(self._real(), name)

    async def to_list(self, length=None):
        key = ("find", *self._owner, _lookup_key(self._args), _lookup_key(self._kwargs), _lookup_key(self._steps), length, _generation)
        return await cached(key, SIGN_IN_TTL, lambda: self._real().to_list(length))

    async def __aiter__(self):
        for row in await self.to_list(None):
            yield row


def _only_stamps(method: str, args, kwargs) -> bool:
    update = args[1] if len(args) > 1 else kwargs.get("update")
    return (method.startswith("update") and isinstance(update, dict) and set(update) == {"$set"}
            and set(update["$set"]) <= _STAMPS)


class _ClearingCollection:
    __slots__ = ("_c", "_owner")

    def __init__(self, collection, owner=None):
        object.__setattr__(self, "_c", collection)
        object.__setattr__(self, "_owner", owner)

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if name in _WRITE_METHODS and callable(attr):
            async def write(*args, **kwargs):
                result = None
                try:
                    result = await attr(*args, **kwargs)
                    return result
                finally:
                    if _changed_something(name, result) and not _only_stamps(name, args, kwargs):
                        clear()
            return write
        if name in ("find_one", "find") and self._owner and SIGN_IN_TTL > 0 and _signing_in.get():
            if name == "find":
                return lambda *args, **kwargs: _RememberedCursor(self._owner, self._c, args, kwargs)

            async def read(*args, **kwargs):
                if "session" in kwargs:                      # inside a database transaction
                    return await attr(*args, **kwargs)
                key = ("find_one", *self._owner, _lookup_key(args), _lookup_key(kwargs), _generation)
                return await cached(key, SIGN_IN_TTL, lambda: attr(*args, **kwargs))
            return read
        return attr

    def __getitem__(self, name):
        return self._c[name]


class ClearingDatabase:
    """Raw database handle: writes to sign-in collections clear the cache; sign-in reads may use it."""
    __slots__ = ("_db",)

    def __init__(self, database):
        object.__setattr__(self, "_db", database)

    def _wrap(self, name, collection):
        if name not in WATCHED_COLLECTIONS:
            return collection
        return _ClearingCollection(collection, (id(self._db), name))

    def __getitem__(self, name):
        return self._wrap(name, self._db[name])

    def __getattr__(self, name):
        return self._wrap(name, getattr(self._db, name))
