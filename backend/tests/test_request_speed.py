"""Heavy work kept aside, and the route shortcut, must not change any answer."""
import asyncio
import os
import re
import threading

import pytest

pytest.importorskip("mongomock_motor")
from starlette.routing import Match  # noqa: E402

from backend import request_speed  # noqa: E402
from backend.tests.e2e_env import swapped_database  # noqa: E402


def leaves(routes, include=None):
    from fastapi import routing

    for r in routes:
        if isinstance(r, routing._IncludedRouter):
            for c in r.effective_candidates():
                yield from leaves([c])
        elif isinstance(r, routing._EffectiveRouteContext):
            route = r.original_route
            path = r.path if isinstance(route, routing.APIRoute) else getattr(r.starlette_route, "path", "")
            yield path, sorted(r.methods or ["GET"])
        else:
            yield getattr(r, "path", ""), sorted(getattr(r, "methods", None) or ["GET"])


def resolve(app, path, method):
    scope = {"type": "http", "method": method, "path": path, "root_path": "", "headers": [], "query_string": b"",
             "app": app, "path_params": {}}
    for index, route in enumerate(app.router.routes):
        match, child = route.matches(dict(scope))
        if match != Match.NONE:
            return index, match
    return None


def test_every_address_is_handled_by_the_same_route_as_before(monkeypatch):
    with swapped_database("speed") as env:
        app = env[0]
        cases = {("/api/nothing-here", "GET"), ("/nothing", "GET"), ("/", "GET")}
        for path, methods in leaves(app.router.routes):
            if not path:
                continue
            filled = re.sub(r"\{[^}]*\}", "1", path)
            for method in methods[:2]:
                cases.update({(filled, method), (filled.rstrip("/") + "/", method), (filled.rstrip("/") or "/", method)})
            cases.add((filled, "DELETE"))
        assert len(cases) > 3000
        monkeypatch.setenv("ROUTE_SHORTCUT", "0")
        usual = {case: resolve(app, *case) for case in cases}
        monkeypatch.setenv("ROUTE_SHORTCUT", "1")
        different = {case: (usual[case], got) for case in cases if (got := resolve(app, *case)) != usual[case]}
        assert not different, list(different.items())[:10]


def test_documents_are_made_aside_one_at_a_time():
    running, most, threads = [0], [0], set()

    def make(n, extra=0):
        running[0] += 1
        most[0] = max(most[0], running[0])
        threads.add(threading.get_ident())
        import time
        time.sleep(0.02)
        running[0] -= 1
        return n + extra

    async def main():
        ticks = []

        async def others():
            for _ in range(5):
                await asyncio.sleep(0.005)
                ticks.append(1)

        results, _ = await asyncio.gather(asyncio.gather(*[request_speed.aside(make, i, extra=1) for i in range(4)]), others())
        return results, len(ticks), threading.get_ident()

    results, ticks, main_thread = asyncio.run(main())
    assert results == [1, 2, 3, 4] and most[0] == 1 and ticks == 5 and main_thread not in threads

    def broken():
        raise ValueError("bad file")

    with pytest.raises(ValueError, match="bad file"):
        asyncio.run(request_speed.aside(broken))


def test_a_long_list_reply_is_the_same_and_prepared_aside(monkeypatch):
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel

    request_speed.install()

    class Row(BaseModel):
        n: int
        at: datetime

    app = FastAPI()
    rows = [{"n": i, "at": datetime(2026, 1, 1), "secret": "x"} for i in range(request_speed.BIG)]

    @app.get("/plain")
    async def plain():
        return rows

    @app.get("/checked", response_model=list[Row])
    async def checked():
        return rows

    api = TestClient(app)
    for path in ("/plain", "/checked"):
        aside = api.get(path).json()
        monkeypatch.setenv("ASIDE_HEAVY_WORK", "0")
        assert api.get(path).json() == aside and len(aside) == request_speed.BIG
        monkeypatch.delenv("ASIDE_HEAVY_WORK")
    assert "secret" not in api.get("/checked").json()[0]


def test_settling_memory_is_safe_to_repeat(monkeypatch):
    import gc

    try:
        request_speed.settle()
        request_speed.settle()
        assert gc.get_freeze_count() > 0
    finally:
        gc.unfreeze()
