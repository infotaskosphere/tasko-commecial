import asyncio
from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException

from backend.dependencies import can_view_client, client_in_user_departments
from backend.modules.people_matrix.models_users import DEFAULT_ROLE_PERMISSIONS as D
from backend.server_modules.routes import client_management as cm


def user(uid, role="staff", depts=(), perms=None):
    return NS(id=uid, role=role, departments=list(depts), permissions=perms or {})


def test_template_defaults():
    m, s = D["manager"], D["staff"]
    assert m["can_view_all_clients"] is False
    assert m["can_assign_clients"] is True and s["can_assign_clients"] is False
    assert m["can_view_user_page"] is False
    assert not any(m[k] for k in ("can_view_purchase", "can_view_sale", "can_view_bank", "can_view_accounting_reports"))


def test_department_visibility():
    c = {"id": "c1", "departments": ["gst"]}
    assert can_view_client(user("u", depts=["gst"]), c)
    assert not can_view_client(user("u", depts=["roc"]), c)
    assert not client_in_user_departments(user("u", depts=["gst"]), {"id": "c2"})  # no department -> not via dept
    assert can_view_client(user("admin", "admin"), {"id": "c2"})


def test_query_has_department_clause():
    q = cm._build_clients_access_query(user("u", depts=["gst"]), {}, None)
    access = q["$and"][0] if "$and" in q else q
    assert {"departments": {"$in": ["gst"]}} in access["$or"]


def test_assignment_rules(monkeypatch):
    async def cross(_):
        return ["x"]
    monkeypatch.setattr(cm, "get_cross_visibility_union", cross)
    run = lambda u, ids: asyncio.run(cm._assert_can_assign_clients(u, ids))
    run(user("a", "admin"), {"anyone"})
    run(user("m", "manager", perms={"can_assign_clients": True}), {"x", "m"})
    with pytest.raises(HTTPException):
        run(user("m", "manager", perms={"can_assign_clients": True}), {"y"})
    with pytest.raises(HTTPException):
        run(user("s", "staff"), {"x"})
    run(user("s", "staff"), {"s"})
