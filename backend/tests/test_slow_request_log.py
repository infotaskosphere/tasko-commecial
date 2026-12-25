import asyncio
import logging
from types import SimpleNamespace

from backend import db_timing


def test_a_slow_request_is_logged_with_its_database_time(monkeypatch, caplog):
    monkeypatch.setattr(db_timing, "REQUEST_SLOW_MS", 1)
    listener = db_timing._Timing()
    sent = []

    async def app(scope, receive, send):
        listener.started(SimpleNamespace(command={"find": "tasks"}, command_name="find", request_id=1))
        listener.succeeded(SimpleNamespace(command_name="find", request_id=1, duration_micros=4000))
        await asyncio.sleep(0.01)
        await send({"type": "http.response.start", "status": 200})

    async def send(message):
        sent.append(message["type"])

    scope = {"type": "http", "method": "GET", "route": SimpleNamespace(path="/api/tasks/{task_id}")}
    with caplog.at_level(logging.WARNING, logger="db_timing"):
        asyncio.run(db_timing.SlowRequestLog(app)(scope, None, send))
    assert sent == ["http.response.start"]
    assert "/api/tasks/{task_id}" in caplog.text and "1 database commands taking 4 ms" in caplog.text
