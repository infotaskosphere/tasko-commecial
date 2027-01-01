"""Approving an application: every ticked module reaches the licence, and a failed approval can be tried again."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.server  # noqa: F401
from backend import commercial_onboarding_approval as ob
from backend import commercial_onboarding_extensions as ext

OWNER = SimpleNamespace(id="po", role="platform_owner", email="o@example.com")
APP = "ONX-1"


@pytest.fixture
def desk(monkeypatch):
    raw = AsyncMongoMockClient()[f"ob_{uuid.uuid4().hex[:8]}"]
    monkeypatch.setattr(ob, "db", raw)
    made = []

    async def generate(payload, user):
        made.append(payload)
        if desk_state["fail"]:
            raise desk_state["fail"]
        return {"license": {"id": "lic", "license_key": "KEY", "customer_id": "cus"}, "invoice": {"id": "inv"}}

    desk_state = {"fail": None}
    monkeypatch.setattr(ext, "generate_custom_license", generate)
    return SimpleNamespace(db=raw, made=made, state=desk_state)


async def _application(db, **more):
    await db.commercial_onboarding_applications.insert_one({
        "application_id": APP, "status": "pending", "legal_name": "Sample LLP", "email": "a@example.com", "user_count": 5,
        "modules": ["finix"], "provisioning": {"status": "not_started"}, "updated_at": ob._now(), **more})


def _decide(action="approve", **more):
    return ob.review_submission(APP, ob.ReviewDecision(action=action, invoice_company_id="c1", **more), user=OWNER)


async def _now_as(db):
    return await db.commercial_onboarding_applications.find_one({"application_id": APP})


def test_every_module_that_can_be_sold_is_known():
    assert set(ext.COMMERCIAL_MODULE_IDS) == set(ob.MODULE_KEYS.values())


def test_engagex_and_meetrix_reach_the_licence(desk):
    async def go():
        await _application(desk.db)
        await _decide(approved_modules=["taskosphere", "engagex", "admin", "meetrix"])     # Admin comes with every licence
        assert desk.made[0]["selected_modules"] == ["taskosphere", "engagex", "meetrix"]
        assert (await _now_as(desk.db))["status"] == "approved"
    asyncio.run(go())


def test_an_unknown_module_is_refused_by_name(desk):
    async def go():
        await _application(desk.db)
        with pytest.raises(HTTPException) as err:
            await _decide(approved_modules=["finix", "payslips"])
        assert err.value.status_code == 422 and "payslips" in err.value.detail and not desk.made
    asyncio.run(go())


@pytest.mark.parametrize("fault", [HTTPException(400, "Select at least one page"), RuntimeError("database away")])
def test_a_failed_approval_can_be_tried_again(desk, fault):
    async def go():
        await _application(desk.db)
        desk.state["fail"] = fault
        with pytest.raises(HTTPException):
            await _decide()
        assert (await _now_as(desk.db))["provisioning"]["status"] == "failed"
        desk.state["fail"] = None
        assert (await _decide())["license_key"] == "KEY"
        with pytest.raises(HTTPException):                    # and never twice
            await _decide()
        assert len(desk.made) == 2
    asyncio.run(go())


def test_a_failed_approval_can_be_rejected(desk):
    async def go():
        await _application(desk.db, status="under_review", provisioning={"status": "failed"})
        assert (await _decide("reject"))["status"] == "rejected"
    asyncio.run(go())


def test_an_approval_that_is_running_is_left_alone_until_it_was_cut_off(desk):
    async def go():
        await _application(desk.db, status="under_review", provisioning={"status": "in_progress"})
        for action in ("approve", "reject", "under_review"):
            with pytest.raises(HTTPException) as err:
                await _decide(action)
            assert err.value.status_code == 409
        assert not desk.made
        long_ago = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
        await desk.db.commercial_onboarding_applications.update_one({"application_id": APP}, {"$set": {"updated_at": long_ago}})
        assert (await _decide())["status"] == "approved"
    asyncio.run(go())
