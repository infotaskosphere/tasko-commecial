"""A ceiling on how fast one person, or one script, can call OneNexa.

Counted in the server's memory: OneNexa runs as one copy, and counting in the database would cost a database
operation for every request. A restart simply starts the counts again. (Sign-in, one-time codes and the demo form
keep their own much tighter limits in rate_limiter.py.)

Each caller has a bucket that holds `burst` requests and refills at `per_second`:

* a signed-in person (or one computer running the software) has their own bucket, so twenty people behind one
  office internet connection do not share a limit;
* callers who are not signed in share a bucket per internet address;
* every address also has a much larger ceiling, which a script cannot dodge by inventing a new token each time.

A refused request is answered with 429 and `retry_after`, and the web app simply tries it again
(frontend/src/lib/api.js), so a large bulk action slows down instead of failing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import secrets
import time

import jwt

from backend.dependencies import ALGORITHM, JWT_SECRET

logger = logging.getLogger("request_limit")

PERSON = (600, 10.0)        # burst, per second: 600 a minute, far above what a screen needs
ADDRESS = (3000, 50.0)      # everything from one internet address, a whole office together
MAX_BUCKETS = 20000
CODE = "slow_down"

_BRIDGE_PREFIXES = ("/api/whatsapp/hub/webhook/", "/api/whatsapp/webhook/")


class Buckets:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.items: dict = {}      # key -> [tokens left, last seen]

    def take(self, key: str, burst: int, per_second: float) -> float:
        """0 when the request may go on; otherwise the seconds to wait."""
        now = self.clock()
        item = self.items.get(key)
        if item is None:
            if len(self.items) >= MAX_BUCKETS:
                self._prune(now)
            self.items[key] = [burst - 1.0, now]
            return 0
        tokens = min(float(burst), item[0] + (now - item[1]) * per_second)
        item[1] = now
        if tokens >= 1:
            item[0] = tokens - 1
            return 0
        item[0] = tokens
        return (1 - tokens) / per_second

    def _prune(self, now: float) -> None:
        for key in [k for k, v in self.items.items() if now - v[1] > 120]:
            del self.items[key]
        if len(self.items) >= MAX_BUCKETS:          # all still active: forget the oldest half
            for key, _ in sorted(self.items.items(), key=lambda kv: kv[1][1])[: MAX_BUCKETS // 2]:
                del self.items[key]


def _headers(scope) -> dict:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}


def client_address(scope, headers: dict) -> str:
    # Railway's edge puts the real caller in X-Real-IP. The first X-Forwarded-For entry is whatever the caller typed.
    real = (headers.get("x-real-ip") or "").strip()
    if real:
        return real
    forwarded = [p.strip() for p in (headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    if forwarded:
        return forwarded[-1]
    client = scope.get("client")
    return client[0] if client else "unknown"


def caller(headers: dict) -> str | None:
    """Who is signed in, without a database read. None for anyone who is not."""
    scheme, _, token = (headers.get("authorization") or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    if token.startswith("tsa_"):            # one computer running the OneNexa software
        return "device:" + hashlib.sha256(token.encode()).hexdigest()[:24]
    try:
        subject = jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM]).get("sub")
    except Exception:
        return None
    return f"person:{subject}" if subject else None


def _from_whatsapp_link(path: str, headers: dict) -> bool:
    expected = str(os.getenv("WA_BRIDGE_SECRET") or "").strip()
    supplied = str(headers.get("x-wa-bridge-secret") or "").strip()
    return bool(expected and supplied and path.startswith(_BRIDGE_PREFIXES)
                and secrets.compare_digest(supplied.encode(), expected.encode()))


class RequestRateLimitMiddleware:
    """Plain ASGI, so uploads and downloads stream through untouched."""

    def __init__(self, app, *, person=PERSON, address=ADDRESS, buckets: Buckets | None = None):
        self.app = app
        self.person = person
        self.address = address
        self.buckets = buckets or Buckets()
        self._warned: dict = {}

    def wait_needed(self, scope) -> tuple[float, str]:
        path = scope.get("path") or ""
        if scope.get("method") == "OPTIONS" or path in ("/", "/health"):
            return 0, ""
        headers = _headers(scope)
        if _from_whatsapp_link(path, headers):
            return 0, ""
        address = client_address(scope, headers)
        wait = self.buckets.take(f"address:{address}", *self.address)
        if wait:
            return wait, f"address:{address}"
        if "/iclock/" in path:              # attendance machines send their records in bursts
            return 0, ""
        who = caller(headers) or f"visitor:{address}"
        return self.buckets.take(who, *self.person), who

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or os.getenv("REQUEST_LIMIT_OFF") == "1":
            return await self.app(scope, receive, send)
        wait, who = self.wait_needed(scope)
        if not wait:
            return await self.app(scope, receive, send)
        seconds = max(1, math.ceil(wait))
        now = time.monotonic()
        if now - self._warned.get(who, -60) >= 60:          # one line a minute, not one per refused request
            if len(self._warned) > 1000:
                self._warned.clear()
            self._warned[who] = now
            logger.warning("Too many requests from %s (%s %s)", who, scope.get("method"), scope.get("path"))
        body = json.dumps({
            "detail": "Too many requests in a short time. Please wait a few seconds and try again.",
            "code": CODE,
            "retry_after": seconds,
        }).encode()
        await send({"type": "http.response.start", "status": 429, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"retry-after", str(seconds).encode()),
        ]})
        await send({"type": "http.response.body", "body": body})
