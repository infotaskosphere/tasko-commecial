"""Cap the size of a request body before a route reads it.

Without a cap, any signed-in user (or anyone, on public routes) could send a
body of many gigabytes and the server would try to take it in.  Each upload
route still checks its own file limits; this cap only stops bodies that no
route accepts.

* Most routes: 110 MB (the largest single file any route takes is 100 MB,
  plus room for the form wrapping).
* Routes that take several files in one request (ROC forms dump batch, GST
  annual return uploads, client-portal bulk upload): 520 MB, since their own
  batch limits go up to 500 MB.

Both numbers can be changed with MAX_REQUEST_BODY_MB / MAX_BATCH_REQUEST_BODY_MB.
"""
from __future__ import annotations

import json
import os

_MB = 1024 * 1024


def _env_mb(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
    except ValueError:
        value = default
    return max(1, value) * _MB


DEFAULT_LIMIT = _env_mb("MAX_REQUEST_BODY_MB", 110)
BATCH_LIMIT = _env_mb("MAX_BATCH_REQUEST_BODY_MB", 520)


def _is_batch_upload(path: str) -> bool:
    return (
        path.startswith("/api/gst-annual/")
        or path.endswith("/roc-dump/upload")
        or path == "/api/client-portal/drive/smart-bulk-upload"
    )


def limit_for(path: str) -> int:
    return BATCH_LIMIT if _is_batch_upload(path) else DEFAULT_LIMIT


class RequestBodyLimitMiddleware:
    """Plain ASGI middleware: answers 413 when the body is over the cap.

    Checks Content-Length up front, and also counts the bytes as they arrive,
    so a body sent without Content-Length (chunked) is stopped as well.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        limit = limit_for(scope.get("path") or "")
        for key, value in scope.get("headers") or []:
            if key == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > limit:
                    await _send_413(send, limit)
                    return
                break

        received = 0
        too_big = False
        started = False

        async def counted_receive():
            nonlocal received, too_big
            if too_big:
                return {"type": "http.disconnect"}
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > limit:
                    too_big = True
                    # The route sees the client as gone and stops reading.
                    return {"type": "http.disconnect"}
            return message

        async def tracked_send(message):
            nonlocal started
            if too_big:
                # The route answered after its body was cut off (usually a 400
                # "error parsing the body"); answer 413 instead, once.
                if not started:
                    started = True
                    await _send_413(send, limit)
                return
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, tracked_send)
        except Exception:
            if too_big and not started:
                await _send_413(send, limit)
                return
            raise
        if too_big and not started:
            await _send_413(send, limit)


async def _send_413(send, limit: int) -> None:
    body = json.dumps({"detail": f"Upload is too large. The limit is {limit // _MB} MB."}).encode()
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})
