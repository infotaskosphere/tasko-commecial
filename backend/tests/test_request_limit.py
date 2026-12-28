"""The per-person request ceiling (backend/security/request_limit.py)."""
import asyncio
import json

import jwt

from backend.dependencies import ALGORITHM, JWT_SECRET
from backend.security import request_limit as rl


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def make(person=(3, 1.0), address=(100, 10.0)):
    clock = Clock()
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    return rl.RequestRateLimitMiddleware(app, person=person, address=address, buckets=rl.Buckets(clock)), clock, seen


def call(mw, path="/api/clients", method="GET", headers=None, ip="10.0.0.1"):
    out = []
    scope = {"type": "http", "path": path, "method": method, "client": (ip, 1),
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]}

    async def send(message):
        out.append(message)

    asyncio.run(mw(scope, None, send))
    return out[0]["status"], out


def bearer(user):
    return {"Authorization": "Bearer " + jwt.encode({"sub": user}, JWT_SECRET, algorithm=ALGORITHM)}


def test_one_person_is_slowed_and_told_how_long_to_wait():
    mw, clock, seen = make()
    assert [call(mw, headers=bearer("a"))[0] for _ in range(3)] == [200, 200, 200]
    status, out = call(mw, headers=bearer("a"))
    assert status == 429
    body = json.loads(out[1]["body"])
    assert body["code"] == "slow_down" and body["retry_after"] == 1
    assert (b"retry-after", b"1") in out[0]["headers"]
    assert len(seen) == 3                      # the refused request never reached the app
    clock.now += 2
    assert call(mw, headers=bearer("a"))[0] == 200


def test_colleagues_behind_one_address_have_their_own_limit():
    mw, _, _ = make()
    for _ in range(3):
        call(mw, headers=bearer("a"))
    assert call(mw, headers=bearer("a"))[0] == 429
    assert call(mw, headers=bearer("b"))[0] == 200


def test_new_made_up_tokens_do_not_escape_the_address_ceiling():
    mw, _, _ = make(person=(3, 1.0), address=(5, 1.0))
    results = [call(mw, headers={"Authorization": f"Bearer made-up-{i}"})[0] for i in range(8)]
    assert results[:3] == [200, 200, 200]      # an unsigned token counts as a visitor at that address
    assert set(results[3:]) == {429}


def test_health_preflight_whatsapp_link_and_attendance_machine(monkeypatch):
    monkeypatch.setenv("WA_BRIDGE_SECRET", "s3cret")
    mw, _, _ = make(person=(1, 0.001), address=(100, 1.0))
    for _ in range(10):
        assert call(mw, path="/health")[0] == 200
        assert call(mw, method="OPTIONS")[0] == 200
        assert call(mw, path="/api/whatsapp/hub/webhook/message", method="POST",
                    headers={"X-WA-Bridge-Secret": "s3cret"})[0] == 200
        assert call(mw, path="/api/identix/iclock/cdata", method="POST")[0] == 200
    call(mw, path="/api/whatsapp/hub/webhook/message", method="POST")
    assert call(mw, path="/api/whatsapp/hub/webhook/message", method="POST",
                headers={"X-WA-Bridge-Secret": "wrong"})[0] == 429


def test_the_callers_typed_forwarded_address_is_not_trusted():
    headers = {"x-forwarded-for": "1.2.3.4, 5.6.7.8", "x-real-ip": "9.9.9.9"}
    assert rl.client_address({"client": ("10.1.1.1", 1)}, headers) == "9.9.9.9"
    assert rl.client_address({}, {"x-forwarded-for": "1.2.3.4, 5.6.7.8"}) == "5.6.7.8"


def test_the_server_uses_it():
    from backend.server import app
    names = [m.cls.__name__ for m in app.user_middleware]
    # listed outermost first: CORS must wrap the limiter so the page can read the refusal
    assert names.index("CORSMiddleware") < names.index("RequestRateLimitMiddleware")
