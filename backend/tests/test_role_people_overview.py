"""Permission Matrix lists everyone with their access so it can show who matches their role. The extra data is
only sent when asked for, and stays small."""
import asyncio
from types import SimpleNamespace

from backend import roles_admin as ra


def test_slim_permissions_keeps_switches_ticks_and_reach_but_not_long_lists():
    user = {"role": "staff", "permissions": {
        "can_view_tasks": True, "can_delete_tasks": False,
        "governance_matrix": {"taskosphere.can_view_tasks": ["view", "edit"]},
        "data_scope": {"view": "team"},
        "assigned_clients": ["c1", "c2"], "view_other_tasks": ["u2"],
    }}
    out = ra._slim_permissions(user)
    assert out["can_view_tasks"] is True and out["can_delete_tasks"] is False
    assert out["governance_matrix"] == {"taskosphere.can_view_tasks": ["view", "edit"]}
    assert out["data_scope"] == {"view": "team"}
    assert "assigned_clients" not in out and "view_other_tasks" not in out


def test_missing_switches_are_filled_from_the_role_like_the_persons_own_editor():
    from backend.models import DEFAULT_ROLE_PERMISSIONS
    out = ra._slim_permissions({"role": "manager", "permissions": {}})
    template_on = [k for k, v in DEFAULT_ROLE_PERMISSIONS["manager"].items() if v is True]
    assert template_on and all(out.get(k) is True for k in template_on)


def test_people_list_sends_permissions_only_when_asked(monkeypatch):
    stored = [{"id": "u1", "full_name": "Neha Mehta", "email": "n@x.in", "role": "manager", "role_key": "manager",
               "permissions": {"can_view_tasks": True, "assigned_clients": ["c1"]}}]

    class Users:
        def find(self, *_a, **_k):
            async def to_list(_n):
                return [dict(u) for u in stored]
            return SimpleNamespace(to_list=to_list)

    class Companies:
        def find(self, *_a, **_k):
            async def to_list(_n):
                return []
            return SimpleNamespace(to_list=to_list)

    monkeypatch.setattr(ra, "db", SimpleNamespace(users=Users(), companies=Companies()))

    async def roles():
        return [{"key": "manager", "label": "Manager", "base_role": "manager"}]
    monkeypatch.setattr(ra, "_all_roles", roles)
    admin = SimpleNamespace(role="admin", id="a1", commercial_customer_id=None, license_id=None, company_id=None)

    plain = asyncio.run(ra.list_users(with_permissions=False, current_user=admin))
    rich = asyncio.run(ra.list_users(with_permissions=True, current_user=admin))
    assert "permissions" not in plain[0]
    assert rich[0]["permissions"]["can_view_tasks"] is True and "assigned_clients" not in rich[0]["permissions"]
    assert rich[0]["role_label"] == "Manager"
