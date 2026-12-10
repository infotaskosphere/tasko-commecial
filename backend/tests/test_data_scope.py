import asyncio
from types import SimpleNamespace as NS

from backend.data_scope import clamp_scope, clean_data_scope, explicit_scope, owner_ids_of, scope_allows


def u(uid, role="staff"):
    return NS(id=uid, role=role)


async def team(_uid):
    return ["t1"]


def allow(user, scope, action, owners):
    return asyncio.run(scope_allows(user, {"data_scope": scope}, action, owners, team))


def test_clean_and_defaults():
    assert clean_data_scope({"view": "none", "edit": "office", "x": "self", "delete": "bogus"}) == {"edit": "office"}
    assert explicit_scope({}, "edit") is None


def test_no_explicit_scope_means_legacy():
    assert allow(u("a"), {}, "edit", {"b"}) is None


def test_levels():
    me = u("a")
    assert allow(me, {"edit": "none"}, "edit", {"a"}) is False
    assert allow(me, {"edit": "self"}, "edit", {"a"}) is True
    assert allow(me, {"edit": "self"}, "edit", {"b"}) is False
    assert allow(me, {"edit": "team"}, "edit", {"t1"}) is True
    assert allow(me, {"edit": "team"}, "edit", {"b"}) is False
    assert allow(me, {"edit": "office"}, "edit", {"b"}) is True
    assert allow(u("adm", "admin"), {"edit": "none"}, "edit", {"b"}) is True


def test_owner_ids_and_clamp():
    assert owner_ids_of({"created_by": "a", "assigned_to": "b", "sub_assignees": ["c"], "assignments": [{"user_id": "d"}]}) == {"a", "b", "c", "d"}
    assert clamp_scope({"edit": "office", "delete": "team"}, {"edit": "team", "delete": "self"}) == {"edit": "team", "delete": "self"}
    assert clamp_scope({"edit": "office"}, None) == {"edit": "office"}


def test_lead_and_todo_routes_use_scope(monkeypatch):
    from fastapi import HTTPException
    from backend import leads
    from backend.server_modules.routes import users_todos_admin as ut

    me = NS(id="a", role="staff", permissions={"data_scope": {"edit": "self", "delete": "none"}})
    assert asyncio.run(leads._lead_scope_gate(me, "edit", {"a"})) is True
    for fn in (lambda: asyncio.run(leads._lead_scope_gate(me, "edit", {"b"})),
               lambda: asyncio.run(leads._lead_scope_gate(me, "delete", {"a"}))):
        try:
            fn()
            assert False
        except HTTPException as e:
            assert e.status_code == 403
    assert hasattr(ut, "scope_allows")
