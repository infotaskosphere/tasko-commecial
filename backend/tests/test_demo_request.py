import asyncio
import types
import pytest
from fastapi import HTTPException

import backend.demo_requests as dr


def run(c):
    return asyncio.run(c)


class Req:
    client = types.SimpleNamespace(host="1.2.3.4")
    headers = {"user-agent": "pytest"}


def test_demo_request_saved_and_emailed(monkeypatch):
    from mongomock_motor import AsyncMongoMockClient
    db = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(dr, "db", db)
    sent = []

    async def fake_send(**kw):
        sent.append(kw)
    monkeypatch.setattr(dr.email_service, "send_email", fake_send)

    async def no_limit(*a, **k):
        return False
    monkeypatch.setattr(dr.RateLimiter, "is_rate_limited", no_limit)

    async def go():
        ok = await dr.request_demo(dr.DemoRequest(name="Rahul Shah", company="Shah & Co <b>", email="Rahul@Shah.com", mobile="+91 98765 43210"), Req())
        assert ok == {"success": True}
        assert sent[0]["to_email"] == "info.onenexa@gmail.com" and "Shah &amp; Co &lt;b&gt;" in sent[0]["body_html"] and sent[0]["reply_to"] == "rahul@shah.com"
        saved = await db.demo_requests.find_one({})
        assert saved["emailed"] is True and saved["email"] == "rahul@shah.com"
        # bad input is refused, a bot is silently ignored
        for bad in [dict(name="R", company="Shah", email="a@b.co", mobile="9876543210"), dict(name="Rahul", company="Shah", email="nope", mobile="9876543210"),
                    dict(name="Rahul", company="Shah", email="a@b.co", mobile="12")]:
            with pytest.raises(HTTPException):
                await dr.request_demo(dr.DemoRequest(**bad), Req())
        before = await db.demo_requests.count_documents({})
        await dr.request_demo(dr.DemoRequest(name="Bot", company="Bot", email="a@b.co", mobile="9876543210", website="http://spam"), Req())
        assert await db.demo_requests.count_documents({}) == before
        # an email failure still keeps the request
        async def boom(**kw):
            raise RuntimeError("smtp down")
        monkeypatch.setattr(dr.email_service, "send_email", boom)
        await dr.request_demo(dr.DemoRequest(name="Meera", company="Meera LLP", email="m@m.in", mobile="9876543210"), Req())
        assert (await db.demo_requests.find_one({"name": "Meera"}))["emailed"] is False
    run(go())
