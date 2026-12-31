"""Uploads take turns, so that several people sending documents at the same moment cannot fill the server's memory.

One upload is always let in. More (up to AT_ONCE) come in only while there is plenty of memory; the others wait here for
a while and are then asked to come back, which the web app does by itself (`slow_down` in frontend/src/lib/api.js).
Uploads that only store something, and those with a queue of their own, are not held up.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque

from backend import server_memory

logger = logging.getLogger(__name__)

AT_ONCE = 3
PLENTY_MB = 300                      # free memory from which a second and third upload may come in
WAIT = 20.0                          # seconds in the line before being asked to come back
COME_BACK = 8                        # seconds
_FREE = ("/attendance", "/activity", "/whatsapp", "/engagex", "/meetrix", "backup", "/desktop", "/chunk",
         "/docmatic/", "/documents/papers/read", "/jobs", "/llp-jobs")


def _waits(scope) -> bool:
    if scope.get("type") != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
        return False
    kind = next((value for key, value in scope.get("headers") or [] if key == b"content-type"), b"")
    if not kind.lower().startswith(b"multipart/form-data"):
        return False
    path = scope.get("path") or ""
    return not any(part in path for part in _FREE)


class UploadTurns:
    def __init__(self, app):
        self.app, self.inside, self.line = app, 0, deque()

    def _may_enter(self, ticket) -> bool:
        if self.line[0] is not ticket:
            return False
        if not self.inside:
            return True
        free = server_memory.free_mb()
        return self.inside < AT_ONCE and (free is None or free >= PLENTY_MB)

    async def __call__(self, scope, receive, send):
        if not _waits(scope):
            await self.app(scope, receive, send)
            return
        ticket, until = object(), time.monotonic() + WAIT
        self.line.append(ticket)
        try:
            while not (entered := self._may_enter(ticket)) and time.monotonic() < until:
                await asyncio.sleep(0.25)
            if entered:                          # counted before anything else can run
                self.inside += 1
        finally:
            self.line.remove(ticket)
        if not entered:
            await self._come_back(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self.inside -= 1

    @staticmethod
    async def _come_back(scope, receive, send):
        logger.info("upload asked to come back: %s", scope.get("path"))
        while True:                              # the browser shows a lost connection if it is cut off while sending
            message = await receive()
            if message.get("type") != "http.request" or not message.get("more_body"):
                break
        body = json.dumps({"detail": "The server is busy with other documents. Please try again in a minute.",
                           "code": "slow_down", "retry_after": COME_BACK}).encode()
        await send({"type": "http.response.start", "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"retry-after", str(COME_BACK).encode())]})
        await send({"type": "http.response.body", "body": body})
