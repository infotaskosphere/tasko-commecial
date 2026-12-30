"""Admin > Roles is the benchmark: taking a role gives exactly what the Roles page shows, and nothing the
Roles page does not show is lost."""
import asyncio
from types import SimpleNamespace

from backend import roles_admin as ra


def _page(module="taskosphere", flag="can_view_tasks"):
    return f"{module}.{flag}", flag, ra._PAGE_ACTIONS[f"{module}.{flag}"]


def _role(**extra):
    perms = ra._clean_permissions({"can_access_taskosphere": True, "can_view_tasks": True, "can_view_dashboard": True})
    return {"key": "staff", "base_role": "staff", "permissions": perms, "governance_matrix": {}, "data_scope": {}, **extra}


def test_pages_without_saved_ticks_get_the_ticks_the_roles_page_shows():
    key, _, actions = _page()
    grant = ra.role_grant(_role())
    assert grant["governance_matrix"][key] == actions
    assert "finix.can_view_sale" not in grant["governance_matrix"]


def test_saved_ticks_replace_a_persons_old_ticks():
    key, _, _ = _page()
    grant = ra.role_grant(_role(governance_matrix={key: ["view"]}))
    out = ra.with_role({"governance_matrix": {key: ["view", "delete"], "finix.can_view_sale": ["view"],
                                              "platform_console.x": ["edit"]}}, grant)
    assert out["governance_matrix"][key] == ["view"]
    assert "finix.can_view_sale" not in out["governance_matrix"]
    assert out["governance_matrix"]["platform_console.x"] == ["edit"]


def test_person_only_choices_survive_and_picked_reach_is_applied():
    person = {"assigned_clients": ["c1"], "view_other_tasks": ["u2"], "view_password_departments": ["GST"],
              "can_manage_users": True, "can_delete_tasks": True, "data_scope": {"delete": "office", "edit": "self"}}
    out = ra.with_role(person, ra.role_grant(_role(data_scope={"view": "office", "delete": "none"})))
    assert out["assigned_clients"] == ["c1"] and out["view_other_tasks"] == ["u2"]
    assert out["view_password_departments"] == ["GST"] and out["can_manage_users"] is True
    # picked on the role: applied, with the older flags kept in step
    assert out["data_scope"] == {"view": "office", "delete": "none", "edit": "self"}
    assert out["can_view_all_tasks"] is True and out["can_delete_tasks"] is False


def test_reach_not_picked_on_the_role_is_left_alone():
    person = {"data_scope": {"view": "team"}, "can_edit_tasks": True}
    out = ra.with_role(person, ra.role_grant(_role()))
    assert out["data_scope"] == {"view": "team"} and out["can_edit_tasks"] is True


def test_apply_to_users_writes_the_same_set_the_screens_compare_against(monkeypatch):
    key, _, _ = _page()
    stored = {"id": "u1", "role": "staff", "permissions": {"assigned_clients": ["c1"], "can_view_sale": True}}

    class Users:
        def find(self, *_a, **_k):
            async def to_list(_n):
                return [dict(stored)]
            return SimpleNamespace(to_list=to_list)

        async def update_one(self, _q, change):
            stored["permissions"] = change["$set"]["permissions"]

    async def roles():
        return [_role(governance_matrix={key: ["view", "edit"]})]

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(ra, "db", SimpleNamespace(users=Users()))

    async def everyone(_user):
        return {}
    monkeypatch.setattr(ra, "_tenant_users_query", everyone)
    monkeypatch.setattr(ra, "_all_roles", roles)
    monkeypatch.setattr(ra, "create_audit_log", nothing)
    admin = SimpleNamespace(id="a", role="admin", company_id=None, license_id=None, commercial_customer_id=None)
    asyncio.run(ra.apply_role_to_users("staff", admin))
    grant = ra.role_grant(_role(governance_matrix={key: ["view", "edit"]}))
    got = stored["permissions"]
    assert all(got[flag] == value for flag, value in grant["permissions"].items())
    assert got["governance_matrix"] == grant["governance_matrix"]
    assert got["can_view_sale"] is False and got["assigned_clients"] == ["c1"]
