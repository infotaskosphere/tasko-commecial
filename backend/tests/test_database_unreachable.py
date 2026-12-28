"""When the database cannot be reached, requests answer 503 with a clear message (not a
generic 500 after 30 s that the login page shows as 'check your credentials')."""
import asyncio
import json
import types

from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError
from starlette.requests import Request

import backend.server  # noqa: F401
from backend.server_modules.routes import application_runtime as rt


def _request(path="/api/auth/login"):
    return Request({"type": "http", "method": "POST", "path": path, "headers": [], "query_string": b""})


def test_unreachable_database_is_a_503_with_a_plain_message():
    res = asyncio.run(rt.universal_exception_handler(
        _request(), ServerSelectionTimeoutError("13.204.46.157:27017: timed out")))
    body = json.loads(res.body)
    assert res.status_code == 503 and body["code"] == "database_unreachable"
    assert "not a password problem" in body["detail"]


def test_wrapped_connection_errors_count_too_and_other_errors_stay_500():
    try:
        try:
            raise AutoReconnect("connection reset")
        except AutoReconnect as inner:
            raise RuntimeError("query failed") from inner
    except RuntimeError as outer:
        wrapped = outer
    assert asyncio.run(rt.universal_exception_handler(_request(), wrapped)).status_code == 503
    assert asyncio.run(rt.universal_exception_handler(_request(), ValueError("bug"))).status_code == 500


def test_health_reports_database_state(monkeypatch):
    from backend import dependencies as deps

    class Admin:
        def __init__(self, ok):
            self.ok = ok

        async def command(self, name):
            if not self.ok:
                raise ServerSelectionTimeoutError("timed out")
            return {"ok": 1}

    monkeypatch.setattr(deps, "client", types.SimpleNamespace(admin=Admin(True)), raising=False)
    assert asyncio.run(rt.api_health())["database"] == "connected"
    monkeypatch.setattr(deps, "client", types.SimpleNamespace(admin=Admin(False)), raising=False)
    out = asyncio.run(rt.api_health())
    assert out == {"status": "degraded", "database": "unreachable", "ms": out["ms"]}


def test_deploy_check_refuses_a_version_that_cannot_reach_the_database(monkeypatch):
    from backend import dependencies as deps

    class Admin:
        def __init__(self, ok):
            self.ok = ok

        async def command(self, name):
            if not self.ok:
                raise ServerSelectionTimeoutError("timed out")
            return {"ok": 1}

    monkeypatch.setattr(deps, "client", types.SimpleNamespace(admin=Admin(True)), raising=False)
    assert asyncio.run(rt.health()).status_code == 200
    monkeypatch.setattr(deps, "client", types.SimpleNamespace(admin=Admin(False)), raising=False)
    res = asyncio.run(rt.health())
    assert res.status_code == 503 and json.loads(res.body)["database"] == "unreachable"
