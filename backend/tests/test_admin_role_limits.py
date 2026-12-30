"""Super Admin and Admin have the same access until the Super Admin limits the Admin role. The Super Admin's own
access is never limited, and a limited Admin cannot hand out Admin rights."""
import asyncio
from types import SimpleNamespace as NS

import pytest

import backend.dependencies as deps
from backend import admin_role as ar
from backend import commercial_module_guard as guard
from backend import role_settings as rs
from backend import roles_admin as ra
from backend.models import User

LICENCE = {"id": "L1", "customer_id": "C1", "status": "active", "modules": [k for k in ra.MODULE_HIERARCHY if k != "admin"],
           "selected_features": {k: [p["flag"] for p in m["pages"]] for k, m in ra.MODULE_HIERARCHY.items() if k != "admin"}}
ON = {f: True for f in ra.GOVERNABLE_FLAGS}


@pytest.fixture
def gate(monkeypatch):
    state = {"doc": None}

    async def licence(*_a):
        return LICENCE

    async def docs(remembered=False):
        return {"admin": state["doc"]} if state["doc"] else {}

    async def owner(_cid):
        return "owner@x.in"

    class Users:
        async def find_one(self, query, *_a, **_k):
            return {"role": "admin" if query["id"] == "other-admin" else "staff"}

    monkeypatch.setattr(guard, "_commercial_license", licence)
    monkeypatch.setattr(rs, "all_docs", docs)
    monkeypatch.setattr(ar, "licence_owner_email", owner)
    monkeypatch.setattr(deps, "db", NS(users=Users()))

    def call(method, path, body=None, **who):
        async def me(_c):
            return User.model_validate({"id": "a1", "email": "a@x.in", "role": "admin", "company_id": "co", "license_id": "L1",
                                        "commercial_customer_id": "C1", "identity_type": "licensee_user", "permissions": {}, **who})

        async def json():
            return body or {}
        monkeypatch.setattr(guard, "_BASE_GET_CURRENT_USER", me)
        request = NS(url=NS(path=path), method=method, headers={"content-type": "application/json"}, json=json)
        try:
            return asyncio.run(guard.get_current_user_with_commercial_guard(request, None))
        except guard.HTTPException as exc:
            return exc.status_code

    def limit(rows=None, **off):
        state["doc"] = {"key": "admin", "base_role": "admin", ar.MARK: True, "permissions": {**ON, **off}, "governance_matrix": rows or {}}
    return NS(call=call, limit=limit, state=state)


def test_admin_has_full_access_until_the_role_is_limited(gate):
    assert gate.call("GET", "/api/invoices").admin_limited is False
    gate.state["doc"] = {"key": "admin", "base_role": "admin", "permissions": {"can_access_finix": False}}   # saved before this existed
    assert gate.call("GET", "/api/invoices").admin_limited is False
    gate.limit()                                                                                             # saved with everything on
    assert gate.call("GET", "/api/invoices").admin_limited is False


def test_switched_off_pages_are_refused_and_the_rest_stays_open(gate):
    gate.limit(can_access_finix=False)
    assert gate.call("GET", "/api/invoices") == 403
    tasks = gate.call("GET", "/api/tasks")
    assert tasks.admin_limited is True and tasks.permissions.can_view_tasks is True


def test_ticks_limit_what_an_admin_can_do_on_a_page(gate):
    gate.limit(rows={"taskosphere.can_view_tasks": ["view", "create", "edit"]})
    assert gate.call("DELETE", "/api/tasks/t1") == 403
    assert gate.call("PUT", "/api/tasks/t1").admin_limited is True


def test_the_super_admin_is_never_limited(gate):
    gate.limit(can_access_finix=False)
    assert gate.call("GET", "/api/invoices", identity_type="licensee_admin").admin_limited is False
    assert gate.call("GET", "/api/invoices", email="Owner@x.in").admin_limited is False


def test_admin_menu_pages(gate):
    gate.limit(can_manage_settings=False, can_view_audit_logs=False, can_view_user_page=False, can_manage_permissions=False)
    for method, path in (("PUT", "/api/settings/general"), ("GET", "/api/audit-logs"), ("DELETE", "/api/users/u2"),
                         ("PUT", "/api/users/u2/permissions"), ("POST", "/api/role-admin/apply-roles"), ("PUT", "/api/role-admin/users/u2/role")):
        assert gate.call(method, path) == 403, path
    assert gate.call("PUT", "/api/users/a1").admin_limited is True            # own profile
    assert gate.call("GET", "/api/users").admin_limited is True               # names are needed on every page


def test_a_limited_admin_cannot_hand_out_admin_rights(gate):
    gate.limit(can_access_finix=False)
    assert gate.call("PUT", "/api/users/u2", {"role": "manager"}).admin_limited is True
    assert gate.call("PUT", "/api/users/u2", {"role": "admin"}) == 403
    assert gate.call("POST", "/api/auth/register", {"role": "admin"}) == 403
    assert gate.call("PUT", "/api/users/other-admin", {"phone": "1"}) == 403
    assert gate.call("POST", "/api/users/import") == 403


def test_only_the_super_admin_edits_admin_type_roles(gate, monkeypatch):
    saved = {}

    async def nothing(*_a, **_k):
        return None

    async def change(key, fields):
        saved[key] = fields

    async def get(key):
        return saved.get(key)
    monkeypatch.setattr(ra, "create_audit_log", nothing)
    monkeypatch.setattr(ra, "_user_counts", lambda: _none({}))
    monkeypatch.setattr(rs, "change", change)
    monkeypatch.setattr(rs, "get", get)
    admin = NS(id="a1", role="admin", email="a@x.in", identity_type="licensee_user", commercial_customer_id="C1")
    owner = NS(id="o", role="admin", email="owner@x.in", identity_type="licensee_admin", commercial_customer_id="C1")
    payload = ra.RoleUpdate(permissions={**ON, "can_access_finix": False})
    with pytest.raises(ra.HTTPException) as refused:
        asyncio.run(ra.update_role("admin", payload, admin))
    assert refused.value.status_code == 403 and not saved
    role = asyncio.run(ra.update_role("admin", payload, owner))
    assert saved["admin"][ar.MARK] is True and role["permissions"]["can_access_finix"] is False
    assert role["permissions"]["can_view_sale"] is False and role["permissions"]["can_view_tasks"] is True
    with pytest.raises(ra.HTTPException):
        asyncio.run(ra.create_role(ra.RoleIn(label="Second Admin", base_role="admin"), admin))


async def _none(value=None):
    return value
