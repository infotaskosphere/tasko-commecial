"""Says in the server log which database commands are slow, and how busy the database is.

Screens can be slow because of the data a command moves, or because the database plan is holding requests back.
The log tells the two apart: command, collection and time only (never the filter or the records), and once a minute
the number of commands sent. Set DB_SLOW_MS=0 to switch it off.

A third cause is the server itself stuck in one long step, which holds up every request, small ones too. A watcher
thread notices that and logs where the code was (file, line and function only), what every other working thread was
doing, how many requests were waiting and how much memory was in use. SERVER_STALL_MS=0 switches it off.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import sys
import threading
import time
import traceback

from pymongo import monitoring

logger = logging.getLogger("db_timing")
SLOW_MS = float(os.environ.get("DB_SLOW_MS", "700"))
REQUEST_SLOW_MS = float(os.environ.get("REQUEST_SLOW_MS", "300"))
# [commands, milliseconds in the database] of the request being answered
_request: "contextvars.ContextVar[list | None]" = contextvars.ContextVar("db_timing_request", default=None)


_open = 0               # requests being answered right now


class SlowRequestLog:
    """One line for a slow request: how long until the answer began, and how much of that was the database.

    Plain ASGI, so long-lived streams pass through untouched (they are timed to their first byte)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or REQUEST_SLOW_MS <= 0:
            return await self.app(scope, receive, send)
        global _open
        tally = [0, 0.0]
        token = _request.set(tally)
        began = time.monotonic()
        busy_before = time.thread_time()        # processor time of the line every request is answered on
        _open += 1

        async def timed_send(message):
            if message["type"] == "http.response.start":
                ms = (time.monotonic() - began) * 1000
                if ms >= REQUEST_SLOW_MS:
                    route = scope.get("route")          # the pattern, so no record ids reach the log
                    # "server working" near the whole time: it was waiting its turn, not waiting for the database
                    logger.warning("slow request %s %s %d ms, %d database commands taking %d ms, server working %d ms",
                                   scope.get("method"), getattr(route, "path", "?"), ms, tally[0], tally[1],
                                   (time.thread_time() - busy_before) * 1000)
            await send(message)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            _open -= 1
            _request.reset(token)


class _Timing(monitoring.CommandListener):
    def __init__(self):
        self._names: dict = {}
        self._since = time.monotonic()
        self._count = 0
        self._slow = 0

    def started(self, event):
        value = event.command.get("collection" if event.command_name == "getMore" else event.command_name)
        if len(self._names) < 1000:
            self._names[event.request_id] = str(value)[:60] if isinstance(value, str) else ""

    def succeeded(self, event):
        self._done(event, "")

    def failed(self, event):
        self._done(event, " failed")

    def _done(self, event, note):
        collection = self._names.pop(event.request_id, "")
        ms = event.duration_micros / 1000
        self._count += 1
        tally = _request.get()
        if tally is not None:
            tally[0] += 1
            tally[1] += ms
        if ms >= SLOW_MS:
            self._slow += 1
            logger.warning("slow database command %s %s %d ms%s", event.command_name, collection, ms, note)
        elapsed = time.monotonic() - self._since
        if elapsed >= 60:
            if self._slow:
                logger.warning("database commands: %d in %d s (%d per second), %d slow",
                               self._count, elapsed, self._count / elapsed, self._slow)
            self._since, self._count, self._slow = time.monotonic(), 0, 0


def listeners() -> list:
    return [_Timing()] if SLOW_MS > 0 else []


STALL_MS = float(os.environ.get("SERVER_STALL_MS", "1000"))
_watching_stalls = False
# where a thread stands when it has nothing to do
_IDLE_FILES = ("threading.py", "queue.py", "thread.py", "selectors.py", "selector_events.py", "socket.py", "ssl.py",
               "periodic_executor.py", "connection.py", "pool.py", "network_layer.py")


def _where(frame, depth: int = 8) -> str:
    where = traceback.extract_stack(frame)[-depth:] if frame else []
    return " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(where))


def other_work(skip: tuple) -> list:
    """What the other threads are busy with (idle ones left out): one of them can be what holds the server up."""
    names = {t.ident: t.name for t in threading.enumerate()}
    found = []
    for ident, frame in list(sys._current_frames().items()):
        if ident in skip or os.path.basename(frame.f_code.co_filename) in _IDLE_FILES:
            continue
        found.append(f"{names.get(ident, ident)}: {_where(frame, 4)}")
    return found[:6]


def memory_mb() -> int:
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // (1024 * 1024)
    except (OSError, ValueError, AttributeError, IndexError):
        return 0


async def watch_stalls() -> None:
    """Call once from the server's startup."""
    global _watching_stalls
    if _watching_stalls or STALL_MS <= 0:
        return
    _watching_stalls = True
    beat = [time.monotonic()]
    server_thread = threading.get_ident()
    loop = asyncio.get_running_loop()

    def tick():
        beat[0] = time.monotonic()
        loop.call_later(0.2, tick)

    def watch():
        reported = None
        while not loop.is_closed():
            time.sleep(0.25)
            seen = beat[0]
            if seen != reported and (time.monotonic() - seen) * 1000 >= STALL_MS:
                reported = seen
                logger.warning("server busy for over %d ms in: %s", STALL_MS,
                               _where(sys._current_frames().get(server_thread)))
                others = other_work((server_thread, threading.get_ident()))
                logger.warning("server busy: %d requests waiting, %d MB in use%s", _open, memory_mb(),
                               "".join(f" | {line}" for line in others))

    tick()
    threading.Thread(target=watch, name="stall-watch", daemon=True).start()
