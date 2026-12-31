"""Uploads take turns when the server is short of memory; storing a file or punching in never waits."""
import asyncio
import json

from backend import server_memory, upload_turns

FORM = [(b"content-type", b"multipart/form-data; boundary=x")]


def scope(path="/api/purchases/parse", method="POST", headers=FORM):
    return {"type": "http", "method": method, "path": path, "headers": headers}


def run(monkeypatch, free, scopes, wait=0.6, seconds=0.3):
    monkeypatch.setattr(server_memory, "free_mb", lambda: free)
    monkeypatch.setattr(upload_turns, "WAIT", wait)
    now, most, answers = [0], [0], []

    async def app(scope, receive, send):
        now[0] += 1
        most[0] = max(most[0], now[0])
        await asyncio.sleep(seconds)
        now[0] -= 1
        if scope["path"].endswith("fails"):
            raise ValueError
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def one(turns, a_scope):
        body = iter([{"type": "http.request", "body": b"1", "more_body": True}, {"type": "http.request", "body": b"2"}])

        async def receive():
            return next(body)

        async def send(message):
            answers.append(message)
        try:
            await turns(a_scope, receive, send)
        except ValueError:
            pass

    async def all_of_them():
        turns = upload_turns.UploadTurns(app)
        await asyncio.gather(*(one(turns, s) for s in scopes))
        assert turns.inside == 0 and not turns.line
    asyncio.run(all_of_them())
    return most[0], [m["status"] for m in answers if "status" in m], [m["body"] for m in answers if m.get("body")]


def test_one_at_a_time_when_memory_is_short(monkeypatch):
    assert run(monkeypatch, 100, [scope()] * 4, wait=9)[:2] == (1, [200] * 4)


def test_a_few_at_once_when_there_is_plenty(monkeypatch):
    assert run(monkeypatch, 900, [scope()] * 5, wait=9)[:2] == (upload_turns.AT_ONCE, [200] * 5)


def test_who_waited_long_is_asked_to_come_back_the_way_the_app_understands(monkeypatch):
    most, statuses, bodies = run(monkeypatch, 100, [scope()] * 3, wait=0.1, seconds=0.8)
    assert most == 1 and sorted(statuses) == [200, 429, 429]
    assert json.loads(bodies[0])["code"] == "slow_down" and json.loads(bodies[0])["retry_after"] > 0


def test_a_failed_upload_leaves_its_place(monkeypatch):
    assert run(monkeypatch, 100, [scope("/api/x/fails"), scope()], wait=9)[1] == [200]


def test_what_never_waits():
    held = upload_turns._waits
    assert held(scope()) and held(scope("/api/clients/parse-multi-documents"))
    for path in ("/api/attendance/punch", "/api/whatsapp/hub/send", "/api/roc-sphere/companies/1/roc-dump/upload/chunk",
                 "/api/docmatic/run", "/api/trademark-sphere/documents/papers/read", "/api/app-backup/restore"):
        assert not held(scope(path)), path
    assert not held(scope(method="GET")) and not held(scope(headers=[(b"content-type", b"application/json")]))
