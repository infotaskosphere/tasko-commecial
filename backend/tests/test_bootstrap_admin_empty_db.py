"""A brand-new empty database gets its first admin from SAAS_BOOTSTRAP_ADMIN_*; an existing one never does."""
import asyncio
import uuid

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.server  # noqa: F401
from backend.server_modules.routes import auth_routes as ar


@pytest.fixture
def fresh_db(monkeypatch):
    raw = AsyncMongoMockClient()[f"boot_{uuid.uuid4().hex[:8]}"]
    monkeypatch.setattr(ar, "db", raw)
    monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_EMAIL", "Owner@Example.com")
    monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_PASSWORD", "Str0ng-First-Pass!")
    return raw


def test_empty_database_gets_the_bootstrap_admin(fresh_db):
    new = fresh_db

    async def go():
        await ar._sync_saas_bootstrap_password()
        users = await new.users.find({}).to_list(10)
        assert len(users) == 1
        u = users[0]
        assert u["email"] == "owner@example.com" and u["role"] == "admin" and u["bootstrap_managed"]
        assert ar._verify_saas_password("Str0ng-First-Pass!", u)
        assert not ar._verify_saas_password("wrong", u)
        await ar._sync_saas_bootstrap_password()           # running again does not duplicate
        assert await new.users.count_documents({}) == 1
    asyncio.run(go())


def test_never_created_when_users_already_exist(fresh_db):
    async def go():
        await fresh_db.users.insert_one({"id": "x", "email": "someone@else.com", "role": "staff"})
        await ar._sync_saas_bootstrap_password()
        assert await fresh_db.users.count_documents({}) == 1
        assert await fresh_db.users.count_documents({"email": "owner@example.com"}) == 0
    asyncio.run(go())


def test_reserved_platform_owner_email_through_the_guarded_tenant_layer(monkeypatch):
    """As on the live server: db is the tenant-aware wrapper, which refuses the reserved
    Platform Owner email outside a trusted context."""
    from backend.tenant_runtime import TenantAwareDatabase

    client = AsyncMongoMockClient()
    raw = client[f"boot_{uuid.uuid4().hex[:8]}"]
    monkeypatch.setattr(ar, "db", TenantAwareDatabase(raw, mongo_client=client))
    monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_EMAIL", "info.taskosphere@gmail.com")
    monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_PASSWORD", "Str0ng-First-Pass!")

    async def go():
        await ar._sync_saas_bootstrap_password()
        users = await raw.users.find({}).to_list(10)
        assert [u["email"] for u in users] == ["info.taskosphere@gmail.com"]
        assert ar._verify_saas_password("Str0ng-First-Pass!", users[0])
    asyncio.run(go())
