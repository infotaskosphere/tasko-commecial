"""POST /commercial-onboarding/create-admin ("I have a license" -> Create Admin Login).

Regression: a function-level `from backend.identity_hierarchy import ...` inside the
placeholder branch made ensure_user_uid / ensure_licensee_uid local to the whole function, so
every setup that did NOT find a placeholder crashed with
"UnboundLocalError: cannot access local variable 'ensure_user_uid'" (HTTP 500).
Also: a placeholder stamped with another company id was not found, so setup would create a
second administrator and leave the licence's own one "awaiting setup".
"""
import asyncio

import pytest
from fastapi import HTTPException
from mongomock_motor import AsyncMongoMockClient

from backend import commercial_onboarding as co

CUSTOMER = {"id": "cust-1", "company_name": "Desai And Associates", "email": "owner@example.com",
            "licensee_uid": "lic-uid-1", "phone": "9000000000"}
LICENSE = {"id": "lic-1", "customer_id": "cust-1", "license_key": "TSO-AAAA", "modules": ["taskosphere"],
           "licensee_uid": "lic-uid-1"}
COMPANY = {"id": "co-main", "name": "Desai And Associates", "commercial_customer_id": "cust-1"}


def _go(coro):
    try:
        return asyncio.run(coro)
    finally:
        asyncio.set_event_loop(asyncio.new_event_loop())


@pytest.fixture
def world(monkeypatch):
    mdb = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(co, "db", mdb)

    async def fake_find(key, name):
        return dict(CUSTOMER), dict(LICENSE)

    async def fake_company(customer, license_doc):
        return dict(COMPANY)

    async def fake_user_uid(_db, user, organization_uid=None, identity_type=None):
        return f"uid-{(user or {}).get('id', 'x')}"

    async def fake_licensee_uid(_db, customer_id, customer):
        return "lic-uid-1"

    monkeypatch.setattr(co, "_find_customer_for_license", fake_find)
    monkeypatch.setattr(co, "_ensure_company_master", fake_company)
    monkeypatch.setattr(co, "ensure_user_uid", fake_user_uid)
    monkeypatch.setattr(co, "ensure_licensee_uid", fake_licensee_uid)
    return mdb


def _payload(**over):
    p = {"company_name": "Desai And Associates", "license_key": "TSO-AAAA", "full_name": "Manthan Desai",
         "email": "owner@example.com", "password": "a-long-password"}
    p.update(over)
    return p


def _placeholder(**over):
    doc = {"id": "ph-1", "email": "owner@example.com", "full_name": "Placeholder", "role": "admin",
           "password": None, "status": "pending_admin_setup", "is_active": False,
           "admin_credentials_pending": True, "identity_type": "licensee_admin",
           "company_id": "co-main", "commercial_customer_id": "cust-1", "license_id": "lic-1"}
    doc.update(over)
    return doc


def _users(mdb):
    return _go(mdb.users.find({}, {"_id": 0}).to_list(20))


def test_setup_with_no_placeholder_creates_the_admin(world):
    out = _go(co.create_custom_admin(_payload()))
    users = _users(world)
    assert len(users) == 1
    u = users[0]
    assert (u["role"], u["status"], u["identity_type"]) == ("admin", "active", "licensee_admin")
    assert u["company_id"] == "co-main" and u["commercial_customer_id"] == "cust-1"
    assert u["password"] and u["password"] != "a-long-password"
    assert out["user"]["email"] == "owner@example.com" and "password" not in out["user"]


def test_setup_completes_the_pending_placeholder(world):
    _go(world.users.insert_one(_placeholder()))
    _go(co.create_custom_admin(_payload()))
    users = _users(world)
    assert len(users) == 1
    u = users[0]
    assert u["id"] == "ph-1" and u["status"] == "active" and u["is_active"] is True
    assert u["admin_credentials_pending"] is False and u["password"]
    assert u["full_name"] == "Manthan Desai"


def test_placeholder_stamped_with_another_company_is_completed_not_duplicated(world):
    """The licence's own admin, saved from a different company record, must still be found."""
    _go(world.users.insert_one(_placeholder(company_id="co-other-record")))
    _go(co.create_custom_admin(_payload()))
    users = _users(world)
    assert len(users) == 1, "a second administrator was created"
    u = users[0]
    assert u["id"] == "ph-1" and u["status"] == "active"
    # and it is now tied to the licensee's company so licensee-side screens can see it
    assert u["company_id"] == "co-main" and u["commercial_customer_id"] == "cust-1"


def test_inactive_placeholder_without_password_can_still_be_completed(world):
    """The refresh toggle used to leave the awaiting-setup account 'inactive'."""
    _go(world.users.insert_one(_placeholder(status="inactive", is_active=False)))
    _go(co.create_custom_admin(_payload()))
    u = _users(world)[0]
    assert u["status"] == "active" and u["is_active"] is True and u["password"]


def test_completed_admin_is_not_overwritten(world):
    _go(world.users.insert_one(_placeholder(status="active", is_active=True, password="hash",
                                            admin_credentials_pending=False, company_id="co-other-record")))
    with pytest.raises(HTTPException) as ei:
        _go(co.create_custom_admin(_payload()))
    assert ei.value.status_code == 409
    assert len(_users(world)) == 1 and _users(world)[0]["password"] == "hash"


def test_deleted_admin_does_not_block_a_fresh_setup(world):
    _go(world.users.insert_one(_placeholder(status="deleted")))
    _go(co.create_custom_admin(_payload()))
    active = [u for u in _users(world) if u["status"] != "deleted"]
    assert len(active) == 1 and active[0]["status"] == "active"


def test_short_password_is_rejected(world):
    with pytest.raises(HTTPException) as ei:
        _go(co.create_custom_admin(_payload(password="short")))
    assert ei.value.status_code == 400
