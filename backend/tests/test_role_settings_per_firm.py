"""Each licensee has its own role settings: what one firm changes never reaches another."""
import asyncio
from types import SimpleNamespace

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")

from backend import commercial_tenant_scope as scope  # noqa: E402
from backend import dependencies, tenant_runtime  # noqa: E402
from backend import role_settings as rs  # noqa: E402
from backend import roles_admin as ra  # noqa: E402

FLAG, PAGE = "can_access_taskosphere", "can_view_reminders"


@pytest.fixture
def shared(monkeypatch):
    raw = mongomock_motor.AsyncMongoMockClient()["t"]
    db = tenant_runtime.TenantAwareDatabase(raw)
    monkeypatch.setattr(dependencies, "db", db)
    monkeypatch.setattr(ra, "db", db)
    monkeypatch.setattr(rs, "_ready_firms", set())

    async def nothing(*_a, **_k):
        return None
    monkeypatch.setattr(ra, "create_audit_log", nothing)
    return raw


def _admin(customer):
    return SimpleNamespace(id=f"adm-{customer}", role="admin", company_id=f"co-{customer}", commercial_customer_id=customer, license_id="")


async def _as(customer, call):
    tokens = scope.set_authenticated_customer(customer), tenant_runtime.set_authenticated_company(f"co-{customer}")
    try:
        return await call()
    finally:
        scope.reset_authenticated_customer(tokens[0])
        tenant_runtime.reset_authenticated_company(tokens[1])


async def _roles(customer):
    return {r["key"]: r for r in await _as(customer, lambda: ra.list_roles(_admin(customer)))}


async def _seed(raw):
    await raw.role_definitions.insert_many([
        {"key": "staff", "label": "Staff", "base_role": "staff", "permissions": {FLAG: True, "can_view_tasks": True, "can_view_todo_dashboard": False}},
        {"key": "senior", "label": "Senior", "base_role": "staff", "permissions": {FLAG: True}, "created_by": "adm-A"}])
    await raw.users.insert_many([{"id": f"adm-{c}", "role": "admin", "email": f"{c}@x.in", "company_id": f"co-{c}", "commercial_customer_id": c} for c in "AB"])


def test_every_firm_starts_from_the_copy_and_then_goes_its_own_way(shared):
    async def run():
        await _seed(shared)
        a, b = await _roles("A"), await _roles("B")
        assert a["staff"]["permissions"] == b["staff"]["permissions"] and a["staff"]["permissions"]["can_view_tasks"] is True
        assert "senior" in a and "senior" not in b                    # a role A made up is not shown to B

        new = {**a["staff"]["permissions"], "can_view_tasks": False}
        await _as("A", lambda: ra.update_role("staff", ra.RoleUpdate(permissions=new, label="Team"), _admin("A")))
        a, b = await _roles("A"), await _roles("B")
        assert a["staff"]["permissions"]["can_view_tasks"] is False and a["staff"]["label"] == "Team"
        assert b["staff"]["permissions"]["can_view_tasks"] is True and b["staff"]["label"] == "Staff"
        got = await _as("B", lambda: ra.role_default_permissions("staff", {}))       # a new employee of B
        assert got["can_view_tasks"] is True
        old = await shared.role_definitions.find_one({"key": "staff", "firm": {"$exists": False}})
        assert old["permissions"]["can_view_tasks"] is True            # the shared rows are never written again
    asyncio.run(run())


def test_same_role_name_in_two_firms_and_delete_stays_deleted(shared):
    async def run():
        await _seed(shared)
        for c in "AB":
            await _as(c, lambda c=c: ra.create_role(ra.RoleIn(label="Article", clone_from="staff"), _admin(c)))
        with pytest.raises(ra.HTTPException):
            await _as("A", lambda: ra.create_role(ra.RoleIn(label="Article"), _admin("A")))
        for key in ("article", "senior"):
            await _as("A", lambda key=key: ra.delete_role(key, _admin("A")))
        with pytest.raises(ra.HTTPException):
            await _as("B", lambda: ra.delete_role("senior", _admin("B")))
        rs._ready_firms.clear()                                        # server restarted
        assert set(await _roles("A")) == {"super_admin", "admin", "manager", "staff"} and "article" in await _roles("B")
        await _as("A", lambda: ra.reset_role("staff", _admin("A")))
        rs._ready_firms.clear()
        assert (await _roles("A"))["staff"]["is_customized"] is False and (await _roles("B"))["staff"]["is_customized"] is True
    asyncio.run(run())


def test_two_screens_opening_together_copy_once(shared):
    async def run():
        await _seed(shared)
        await _as("A", lambda: asyncio.gather(*(rs.all_docs() for _ in range(5))))
        assert await shared.role_definitions.count_documents({"firm": "customer:A", "key": "staff"}) == 1
    asyncio.run(run())


def test_without_a_firm_nothing_is_shared_or_saved(shared, monkeypatch):
    async def run():
        await _seed(shared)
        monkeypatch.setattr(rs, "current_firm", lambda: None)
        assert await rs.all_docs() == {} and await rs.get("staff") is None
        with pytest.raises(rs.HTTPException):
            await rs.change("staff", {"label": "X"})
    asyncio.run(run())


def test_super_admin_is_a_standard_role_that_nobody_can_change_or_give(shared):
    async def run():
        await _seed(shared)
        listed = await _as("B", lambda: ra.list_roles(_admin("B")))
        assert [r["key"] for r in listed] == ["super_admin", "admin", "manager", "staff"]
        assert all(r["is_builtin"] for r in listed) and listed[0]["label"] == "Super Admin"
        grants = await _as("B", lambda: ra._role_grants(SimpleNamespace(role="admin")))
        assert [g["key"] for g in grants] == ["super_admin", "admin", "manager", "staff"]
        me = _admin("B")
        for call in (lambda: ra.update_role("super_admin", ra.RoleUpdate(label="X"), me), lambda: ra.delete_role("super_admin", me),
                     lambda: ra.reset_role("super_admin", me), lambda: ra.create_role(ra.RoleIn(label="Super Admin"), me),
                     lambda: ra.create_role(ra.RoleIn(label="Boss", clone_from="super_admin"), me),
                     lambda: ra.assign_role("adm-B", ra.AssignRoleIn(role_key="super_admin"), me)):
            with pytest.raises(ra.HTTPException) as refused:
                await _as("B", call)
            assert refused.value.status_code == 400
        # a stored role_key alone never makes somebody the super admin
        roles = {r["key"]: r for r in listed}
        assert ra._role_key_of({"role": "admin", "role_key": "super_admin", "email": "x@x.in"}, roles, "owner@x.in") == "admin"
    asyncio.run(run())
