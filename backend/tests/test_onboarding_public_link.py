"""The public onboarding form (shareable link): accepted, bots dropped, throttled."""
import uuid

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.server  # noqa: F401
from backend import commercial_onboarding_approval as ob
from backend.server import app

URL = "/api/commercial-console/onboarding/submissions"


def _body(**kw):
    body = dict(legal_name="Shivam Traders LLP", constitution="LLP", pan="ABCDE1234F", address="12 MG Road, Vadodara",
                city="Vadodara", state="Gujarat", pin="390007", contact_name="Shivam Shah", designation="Partner",
                email=f"{uuid.uuid4().hex[:8]}@example.com", mobile="9876543210", business_type="Trading",
                business_description="Wholesale trading", user_count=5, modules=["finix"], declaration=True,
                source="web_form")
    body.update(kw)
    return body


@pytest.fixture
def client(monkeypatch):
    raw = AsyncMongoMockClient()[f"onb_{uuid.uuid4().hex[:8]}"]
    monkeypatch.setattr(ob, "db", raw)
    from backend.server_modules.routes import auth_routes

    calls = {"n": 0}

    async def limiter(request, identifier, limit_per_minute=10):
        calls["n"] += 1
        if calls["n"] > limit_per_minute:
            from fastapi import HTTPException
            raise HTTPException(status_code=429, detail="Too many attempts")

    monkeypatch.setattr(auth_routes, "_enforce_auth_rate_limit", limiter)
    return TestClient(app), raw


def test_application_from_the_link_is_stored_as_pending(client):
    c, raw = client
    r = c.post(URL, json=_body(pan="AAAPL1234C"))
    assert r.status_code == 201 and r.json()["application_id"].startswith("ONX-")
    import asyncio
    doc = asyncio.run(raw.commercial_onboarding_applications.find_one({}))
    assert doc["status"] == "pending" and doc["source"] == "onenexa_public_web_form"
    assert "company_fax" not in doc and doc["modules"] == ["finix"]


def test_bot_filling_the_hidden_field_is_dropped_quietly(client):
    c, raw = client
    r = c.post(URL, json=_body(pan="BBBPL1234C", company_fax="555-1234"))
    assert r.status_code == 201 and r.json()["application_id"] is None
    import asyncio
    assert asyncio.run(raw.commercial_onboarding_applications.count_documents({})) == 0


def test_more_than_three_a_minute_from_one_device_is_refused(client):
    c, _ = client
    codes = [c.post(URL, json=_body(pan=f"CCCP{chr(65 + i)}1234C"[:5] + "1234C")).status_code for i in range(4)]
    assert codes[-1] == 429
