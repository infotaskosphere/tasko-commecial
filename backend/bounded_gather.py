"""Run many small awaitables at once, a few at a time.

The database sits a long way from the app server, so every round trip costs a noticeable fraction of a second.
Writing hundreds of rows one after another takes minutes; writing them a couple of dozen at a time takes seconds.
Each awaitable still runs inside the caller's company context, so tenant scoping is unchanged.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Iterable, List

logger = logging.getLogger(__name__)


async def gather_limited(awaitables: Iterable[Awaitable[Any]], limit: int = 24, what: str = "database writes") -> List[Any]:
    """Await everything with at most ``limit`` running together. One failure never stops the rest; failures are
    logged and returned in place of that item's result, so the caller can count them."""
    sem = asyncio.Semaphore(max(1, int(limit)))

    async def run(aw: Awaitable[Any]) -> Any:
        async with sem:
            return await aw

    results = await asyncio.gather(*(run(a) for a in awaitables), return_exceptions=True)
    failed = [r for r in results if isinstance(r, BaseException)]
    if failed:
        logger.warning("%d of %d %s failed; first error: %r", len(failed), len(results), what, failed[0])
    return list(results)


def chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]
