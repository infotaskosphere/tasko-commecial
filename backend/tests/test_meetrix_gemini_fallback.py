import asyncio, os
import pytest
from fastapi import HTTPException
from backend.meetrix import ai


class _R:
    def __init__(self, code, text="hello"):
        self.status_code = code
        self._t = text
    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self._t}]}}]}


def _go(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())   # keep a current loop for tests that call get_event_loop()


def _client(codes):
    calls = []
    class C:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **kw):
            calls.append(url.split("/models/")[1].split(":")[0])
            return _R(codes.pop(0))
    return C, calls


def _run(codes, monkeypatch):
    import httpx
    C, calls = _client(codes)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: C())
    monkeypatch.setenv("MEETRIX_GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(ai, "_working_model", None)
    async def nosleep(_): return None
    monkeypatch.setattr(asyncio, "sleep", nosleep)
    return calls


def test_overloaded_model_falls_back_to_next(monkeypatch):
    calls = _run([503, 200], monkeypatch)
    out = _go(ai._generate([{"text": "x"}]))
    assert out == "hello" and len(calls) == 2 and calls[0] != calls[1]


def test_rate_limit_falls_back_to_next(monkeypatch):
    calls = _run([429, 200], monkeypatch)
    assert _go(ai._generate([{"text": "x"}])) == "hello"


def test_all_busy_reports_busy_not_unreachable(monkeypatch):
    _run([503] * 20, monkeypatch)
    with pytest.raises(HTTPException) as e:
        _go(ai._generate([{"text": "x"}]))
    assert e.value.status_code == 503 and "busy" in e.value.detail


def test_bad_key_message(monkeypatch):
    _run([403], monkeypatch)
    with pytest.raises(HTTPException) as e:
        _go(ai._generate([{"text": "x"}]))
    assert "API key" in e.value.detail
