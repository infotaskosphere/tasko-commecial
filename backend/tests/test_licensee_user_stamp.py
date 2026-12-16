"""A user added to a licensee - from the Master Console or by the licensee admin - must carry the
identity the licensee's own session scopes by, so it is visible on the licensee's screens at once."""
import asyncio
from types import SimpleNamespace

import pytest
from mongomock_motor import AsyncMongoMockClient

from backend import commercial_master_data as cmd

CUSTOMER = "cus-real"
LICENSE = "lic-1"
MAIN_CO = "cus-real"  # the licensee's login company (its id equals the customer id, as in production)
SECOND_CO = "co-second"


def _go(coro):
    try:
        return asyncio.run(coro)
    finally:
        asyncio.set_event_loop(asyncio.new_event_loop())


@pytest.fixture
def world(monkeypatch):
    mock = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(cmd, "db", mock)
    monkeypatch.setattr(cmd, "is_platform_owner", lambda user: bool(getattr(user, "is_platform_owner", False)))
    monkeypatch.setattr(cmd, "platform_owner_emails", lambda: {"owner@platform.test"})
    monkeypatch.setattr(cmd, "pwd_context", SimpleNamespace(hash=lambda p: "hashed"))
    monkeypatch.setattr(cmd, "_license_permissions", lambda *a, **k: {})

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(cmd, "create_audit_log", noop)
    import backend.login_accounts as la

    monkeypatch.setattr(la, "assert_login_email_allowed", lambda email: None)

    async def seed():
        await mock.companies.insert_many([
            # first match for the licence id, but issued under an older customer id
            {"id": SECOND_CO, "commercial_customer_id": "cust-legacy", "license_id": LICENSE, "name": "Second Co"},
            {"id": MAIN_CO, "commercial_customer_id": CUSTOMER, "name": "Main Co"},
        ])
        await mock.commercial_licenses.insert_one(
            {"id": LICENSE, "customer_id": CUSTOMER, "status": "active", "max_users": 10, "modules": ["TASKS"]}
        )
        await mock.users.insert_one({
            "id": "admin", "email": "admin@example.com", "role": "admin", "identity_type": "licensee_admin",
            "commercial_customer_id": CUSTOMER, "license_id": LICENSE, "company_id": MAIN_CO,
            "company_name": "Main Co", "status": "active",
        })

    _go(seed())
    owner = SimpleNamespace(id="owner", email="owner@platform.test", role="admin", is_platform_owner=True,
                            full_name="Owner", company_id="platform-co", company_name="Platform")
    admin = SimpleNamespace(id="admin", email="admin@example.com", role="admin", is_platform_owner=False,
                            full_name="Admin", company_id=MAIN_CO, company_name="Main Co",
                            commercial_customer_id=CUSTOMER, license_id=LICENSE, permissions={})
    return SimpleNamespace(db=mock, owner=owner, admin=admin)


def _stored(world, email):
    return _go(world.db.users.find_one({"email": email}, {"_id": 0}))


def _visible_to_licensee(world, user):
    """The licensee's scope: its customer id on the user, and one of its own legal companies."""
    async def companies():
        return set(await world.db.companies.distinct("id", {"$or": [
            {"commercial_customer_id": CUSTOMER}, {"license_id": LICENSE}]}))
    return user["commercial_customer_id"] == CUSTOMER and user["company_id"] in _go(companies())


@pytest.mark.parametrize("identifier", [CUSTOMER, LICENSE, SECOND_CO])
def test_master_console_user_is_visible_to_the_licensee_whichever_way_the_licence_is_addressed(world, identifier):
    # The Master Console may address a licensee by customer, licence or company id; the company it
    # resolves first can have been issued under an older customer id.
    payload = {"full_name": "Riya", "email": "riya@example.com", "password": "password123",
               "role": "staff", "customer_id": identifier, "company_id": identifier}
    _go(cmd.create_platform_company_user(payload, world.owner))
    user = _stored(world, "riya@example.com")
    assert user["commercial_customer_id"] == CUSTOMER  # the licensee admin's, not the company's old one
    assert user["license_id"] == LICENSE
    assert _visible_to_licensee(world, user)


def test_licensee_admin_added_user_carries_the_same_identity(world):
    payload = {"full_name": "Amit", "email": "amit@example.com", "password": "password123", "role": "staff"}

    async def run():
        async def ctx(user):
            return (await world.db.commercial_licenses.find_one({"id": LICENSE}, {"_id": 0}),
                    await world.db.companies.find_one({"id": MAIN_CO}, {"_id": 0}))
        cmd_ctx = cmd._company_context
        cmd._company_context = ctx
        try:
            return await cmd.create_company_user(payload, world.admin)
        finally:
            cmd._company_context = cmd_ctx

    _go(run())
    user = _stored(world, "amit@example.com")
    assert user["commercial_customer_id"] == CUSTOMER and user["license_id"] == LICENSE
    assert _visible_to_licensee(world, user)


def test_without_a_licensee_admin_record_the_licence_decides(world):
    _go(world.db.users.delete_many({"identity_type": "licensee_admin"}))
    stamp = _go(cmd._licensee_stamp(
        {"id": LICENSE, "customer_id": CUSTOMER}, {"id": SECOND_CO, "commercial_customer_id": "cust-legacy"}))
    assert stamp == {"commercial_customer_id": CUSTOMER, "license_id": LICENSE}


def test_the_super_admin_cannot_be_deleted_from_the_master_console(world, monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(cmd, "require_platform_owner_action", lambda *a, **k: None)
    with pytest.raises(HTTPException) as exc:
        _go(cmd.delete_platform_company_user("admin", company_id=CUSTOMER, customer_id=None, current_user=world.owner))
    assert exc.value.status_code == 409 and "Super Admin" in exc.value.detail
    assert _go(world.db.users.count_documents({"id": "admin"})) == 1

    # an ordinary user of the licensee is still deletable
    payload = {"full_name": "Riya", "email": "riya@example.com", "password": "password123",
               "role": "staff", "customer_id": CUSTOMER, "company_id": CUSTOMER}
    created = _go(cmd.create_platform_company_user(payload, world.owner))
    _go(cmd.delete_platform_company_user(created["id"], company_id=CUSTOMER, customer_id=None, current_user=world.owner))
    assert _go(world.db.users.count_documents({"id": created["id"]})) == 0
