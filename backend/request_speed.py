"""Keeps one person's heavy work, and the server's own housekeeping, from holding everyone else up.

The server answers everyone on one line. Three things used to block that line:

* **Documents** (PDF, Excel, Word, reading uploaded files) were made on it. `aside()` runs such a function on a side
  thread. One document at a time, as before, so memory use does not jump; other requests now carry on meanwhile.
* **Long lists** were turned into their reply on it. Lists of `BIG` rows or more are now prepared on a side thread.
* **Housekeeping.** Python's full memory clean-up walks every object in the server, mostly ones made at start-up that
  never go away. `settle_later()` sets those aside once the server has settled, so a clean-up takes milliseconds.

It also shortens finding the handler for a request: FastAPI tried every group of routes in turn, checking each route
inside it. A group is now skipped at once when the address cannot be one of its own.

Each can be switched off in Railway: ASIDE_HEAVY_WORK=0, SETTLE_MEMORY=0, ROUTE_SHORTCUT=0.
"""
from __future__ import annotations

import asyncio
import gc
import logging
import os
from functools import partial
from os.path import commonprefix

import anyio
from anyio.lowlevel import RunVar

logger = logging.getLogger("request_speed")

BIG = 200                       # rows from which a reply is prepared off the main line
SETTLE_AFTER_SECONDS = 90.0


def _on(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in ("0", "false", "no", "off")


# ── work done on a side thread ───────────────────────────────────────────────
_lanes = {name: RunVar(f"onenexa_{name}") for name in ("documents", "replies")}


def _lane(name: str) -> anyio.CapacityLimiter:
    var = _lanes[name]
    try:
        return var.get()
    except LookupError:
        limiter = anyio.CapacityLimiter(1)
        var.set(limiter)
        return limiter


async def aside(fn, /, *args, **kwargs):
    """`fn(*args, **kwargs)` without holding up other requests. `fn` is an ordinary (not async) function."""
    if not _on("ASIDE_HEAVY_WORK"):
        return fn(*args, **kwargs)
    return await anyio.to_thread.run_sync(partial(fn, *args, **kwargs), limiter=_lane("documents"))


def _is_big(content) -> bool:
    if isinstance(content, (list, tuple)):
        return len(content) >= BIG
    if isinstance(content, dict):
        return any(isinstance(v, (list, tuple)) and len(v) >= BIG for v in content.values())
    return False


def _finish(coroutine):
    """Runs a coroutine that never has to wait, to its end, on whatever thread this is."""
    try:
        coroutine.send(None)
    except StopIteration as done:
        return done.value
    coroutine.close()
    raise RuntimeError("the reply could not be prepared off the main line")


def _install_reply_lane() -> None:
    from fastapi import routing

    original = getattr(routing, "serialize_response", None)
    if original is None or getattr(original, "_onenexa", False):
        return

    async def serialize_response(**kwargs):
        if not _on("ASIDE_HEAVY_WORK") or not _is_big(kwargs.get("response_content")):
            return await original(**kwargs)
        kwargs["is_coroutine"] = True          # validate on this thread too, without handing over twice
        return await anyio.to_thread.run_sync(lambda: _finish(original(**kwargs)), limiter=_lane("replies"))

    serialize_response._onenexa = True
    routing.serialize_response = serialize_response


# ── finding the handler ──────────────────────────────────────────────────────
def _fixed_start(group) -> str:
    """The text every address handled by this group of routes starts with ("" when that cannot be told)."""
    from fastapi import routing

    candidates = group.effective_candidates()
    known = group.__dict__.get("_onenexa_start")
    if known is not None and known[0] is candidates:      # FastAPI makes a new list when routes are added
        return known[1]
    starts = []
    for c in candidates:
        if isinstance(c, routing._IncludedRouter):
            start = _fixed_start(c)
        else:
            route = c.original_route
            if isinstance(route, routing.APIRoute):
                path = c.path
            else:
                path = getattr(c.starlette_route, "path", "") or ""
            start = path.split("{", 1)[0]
        starts.append(start)
    fixed = commonprefix(starts) if starts else ""
    group.__dict__["_onenexa_start"] = (candidates, fixed)
    return fixed


def _install_route_shortcut() -> None:
    from fastapi import routing
    from starlette.routing import Match

    try:
        from starlette._utils import get_route_path
        group_type = routing._IncludedRouter
        original = group_type.matches
        group_type.effective_candidates  # noqa: B018 - the parts this relies on must be there
        routing.APIRoute  # noqa: B018
    except (ImportError, AttributeError):
        logger.warning("route shortcut: this FastAPI version is built differently; left as it is")
        return
    if getattr(original, "_onenexa", False):
        return

    def matches(self, scope):
        if _on("ROUTE_SHORTCUT"):
            try:
                start = _fixed_start(self)
                if start and not get_route_path(scope).startswith(start):
                    return Match.NONE, {}
            except Exception:                                  # never let the shortcut break a request
                logger.warning("route shortcut failed", exc_info=True)
        return original(self, scope)

    matches._onenexa = True
    group_type.matches = matches


def install() -> None:
    _install_route_shortcut()
    _install_reply_lane()


# ── housekeeping ─────────────────────────────────────────────────────────────
def settle() -> None:
    gc.collect()
    gc.freeze()


async def settle_later(seconds: float = SETTLE_AFTER_SECONDS) -> None:
    """A start-up hook: once the first requests have prepared what they need, set those objects aside."""
    if _on("SETTLE_MEMORY"):
        asyncio.get_running_loop().call_later(seconds, settle)
