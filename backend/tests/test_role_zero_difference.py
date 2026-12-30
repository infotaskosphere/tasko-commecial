"""Permission Matrix: the licence owner is the Super Admin, administrators never "differ", and once roles are
applied nobody differs from their role, also when the licence leaves pages out."""
import asyncio
from types import SimpleNamespace

import pytest

from backend import permission_governance as pg
from backend import roles_admin as ra

PAGES = {k: [p["flag"] for p in m["pages"]] for k, m in ra.MODULE_HIERARCHY.items() if k != "admin"}


def _licence():
    chosen = {k: list(v) for k, v in PAGES.items() if k != "meetrix"}
    chosen["finix"] = chosen["finix"][:-2]
    return {"id": "L1", "customer_id": "C1", "status": "active", "modules": list(chosen), "selected_features": chosen}


def _user(uid, role, **extra):
    return {"id": uid, "email": f"{uid}@firm.in", "full_name": uid, "role": role, "company_id": "co", "license_id": "L1",
            "commercial_customer_id": "C1", "permissions": {"can_access_taskosphere": True, "can_view_dashboard": True}, **extra}


@pytest.fixture
def firm(monkeypatch):
    people = {u["id"]: u for u in (
        _user("owner", "admin", email="Owner@firm.in"), _user("sonali", "admin"), _user("mgr", "manager"), _user("st", "staff"),
        _user("moved", "manager", role_key="staff"), _user("sr", "staff", role_key="senior", permissions={
            "can_access_finix": True, "can_view_sale": True, "assigned_clients": ["c1"], "data_scope": {"view": "office"}}))}

    class Users:
        def find(self, *_a, **_k):
            async def to_list(_n):
                return [dict(u) for u in people.values()]
            return SimpleNamespace(to_list=to_list)

        async def update_one(self, q, change):
            people[q["id"]].update(change["$set"])

    async def roles():
        senior = {"key": "senior", "label": "Senior", "base_role": "staff",
                  "permissions": {f: True for f in PAGES["finix"]} | {"can_access_finix": True, "can_access_meetrix": True,
                                                                     **{f: True for f in PAGES["meetrix"]}},
                  "data_scope": {"view": "team", "delete": "none"}}
        return [ra._compose(k, None, True, k) for k in ra.BUILTIN_ROLES] + [ra._compose("senior", senior, False, "staff")]

    async def everyone(_u):
        return {}

    async def nothing(*_a, **_k):
        return None

    async def owner(_u):
        return "owner@firm.in"

    async def licence(_u):
        return _licence()

    monkeypatch.setattr(ra, "db", SimpleNamespace(users=Users()))
    for name, fn in (("_all_roles", roles), ("_tenant_users_query", everyone), ("create_audit_log", nothing), ("_licence_owner_email", owner)):
        monkeypatch.setattr(ra, name, fn)
    monkeypatch.setattr(pg, "_resolve_actor_license", licence)
    actor = SimpleNamespace(id="owner", role="admin", company_id="co", license_id="L1", commercial_customer_id="C1",
                            identity_type="licensee_admin", licensed_modules=[], permissions={})
    return people, actor


def _rows(actor):
    grants = {g["key"]: g for g in asyncio.run(ra.list_role_grants(actor))}
    return grants, {u["id"]: u for u in asyncio.run(ra.list_users(with_permissions=True, current_user=actor))}


def _differs(person, grant):
    perms = person["permissions"]
    out = [f for f in ra._PAGE_FLAG_BY_KEY.values() if bool(perms.get(f)) != bool(grant["permissions"].get(f))]
    if person["role"] != "admin":
        out += [k for k, v in grant["governance_matrix"].items() if (perms.get("governance_matrix") or {}).get(k) != v]
    return out + [a for a, level in grant["data_scope"].items() if (perms.get("data_scope") or {}).get(a) != level]


def test_licence_owner_is_the_super_admin_and_admins_never_differ(firm):
    _, actor = firm
    grants, rows = _rows(actor)
    assert rows["owner"]["role_key"] == "super_admin" and rows["owner"]["role_label"] == "Super Admin"
    assert rows["sonali"]["role_key"] == "admin" and not rows["sonali"]["is_super_admin"]
    assert _differs(rows["owner"], grants["super_admin"]) == [] and _differs(rows["sonali"], grants["admin"]) == []
    assert grants["admin"]["permissions"]["can_view_master_data"] is True
    assert grants["super_admin"]["permissions"]["can_view_backup_restore"] is True
    assert grants["admin"]["permissions"]["can_view_backup_restore"] is False
    assert not any(grants["admin"]["permissions"][f] for f in PAGES["meetrix"])   # not in the licence


def test_after_applying_roles_nobody_differs(firm):
    people, actor = firm
    grants, rows = _rows(actor)
    assert rows["moved"]["role_key"] == "manager"            # plain role changed later on Users
    assert _differs(rows["st"], grants["staff"])
    before = {k: dict(people[k]["permissions"]) for k in ("owner", "sonali")}
    assert asyncio.run(ra.apply_all_roles(actor))["count"] == 4
    grants, rows = _rows(actor)
    for uid, row in rows.items():
        assert _differs(row, grants[row["role_key"]]) == [], uid
    assert people["sr"]["permissions"]["assigned_clients"] == ["c1"]
    assert {k: people[k]["permissions"] for k in before} == before       # administrators are not touched


def test_only_an_admin_can_apply_roles(firm):
    _, actor = firm
    actor.role = "manager"
    with pytest.raises(ra.HTTPException):
        asyncio.run(ra.apply_all_roles(actor))
