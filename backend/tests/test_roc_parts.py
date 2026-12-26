"""ROC Sphere's three annual compliance parts in the Permission Matrix. Every name here is made up."""
from fastapi import HTTPException

from backend import roc_parts
from backend.commercial_licensee_admin import get_tenant_user_permissions, normalize_license_selected_features
from backend.models import User
from backend.modules.people_matrix.permissions.catalog import INHERITED_PERMISSION_FLAGS

LICENCE = {"modules": ["compliance"], "selected_features": {"compliance": ["can_view_roc_sphere"]}}
USER = {"can_access_compliance": True, "can_view_roc_sphere": True}


def test_the_parts_come_with_roc_sphere_and_follow_it():
    assert set(roc_parts.FLAGS) <= set(normalize_license_selected_features(LICENCE)["compliance"])
    without = {"modules": ["compliance"], "selected_features": {"compliance": ["can_view_mis_report"]}}
    assert not set(roc_parts.FLAGS) & set(normalize_license_selected_features(without)["compliance"])
    assert all(INHERITED_PERMISSION_FLAGS[f] == "can_view_roc_sphere" for f in roc_parts.FLAGS)

    kept = get_tenant_user_permissions(None, LICENCE, "staff", dict(USER))           # saved before the parts existed
    assert all(kept[f] for f in roc_parts.FLAGS)
    one_off = get_tenant_user_permissions(None, LICENCE, "staff", {**USER, "can_view_roc_s8": False})
    assert (one_off["can_view_roc_pvt"], one_off["can_view_roc_s8"], one_off["can_view_roc_llp"]) == (True, False, True)
    none = get_tenant_user_permissions(None, LICENCE, "staff", {**USER, "can_view_roc_sphere": False})
    assert not any(none[f] for f in roc_parts.FLAGS)
    admin = User(id="a", email="a@sample.example", full_name="Sample Admin", role="admin",
                 permissions={"can_access_compliance": True, "can_view_roc_sphere": True})
    assert all(get_tenant_user_permissions(admin, LICENCE, "staff", dict(USER))[f] for f in roc_parts.FLAGS)


def test_the_server_refuses_what_is_not_ticked():
    def person(**permissions):
        return User(id="u", email="u@sample.example", full_name="Sample Staff", role="staff", permissions=permissions)

    def refused(user, part, action="view"):
        try:
            roc_parts.need_part(user, part, action)
            return False
        except HTTPException as e:
            return e.status_code == 403

    assert not refused(person(), "pvt")                                              # never set: as ROC Sphere
    assert refused(person(can_view_roc_llp=False), "llp") and not refused(person(can_view_roc_llp=False), "pvt")
    viewer = person(can_view_roc_s8=True, governance_matrix={"compliance.can_view_roc_s8": ["view"]})
    assert not refused(viewer, "s8") and refused(viewer, "s8", "export") and refused(viewer, "s8", "edit")
    assert [roc_parts.part_of(c) for c in ("private", "public", "section_8", "llp", None)] == ["pvt", "pvt", "s8", "llp", "pvt"]


def test_nobody_loses_a_part_to_a_default_or_a_saved_role():
    from backend.dependencies import _normalize_permissions
    from backend.roles_admin import _compose, _clean_permissions
    staff = {"role": "staff", "license_id": "licence-1", "permissions": dict(USER)}    # licensed company, saved earlier
    assert all(_normalize_permissions(staff)["permissions"][f] is True for f in roc_parts.FLAGS)
    unticked = {**staff, "permissions": {**USER, "can_view_roc_llp": False}}
    assert _normalize_permissions(unticked)["permissions"]["can_view_roc_llp"] is False

    assert all(_clean_permissions(USER)[f] for f in roc_parts.FLAGS)
    saved_before = {"permissions": dict(USER)}                                        # role saved before the parts
    assert all(_compose("staff", saved_before, True, "staff")["permissions"][f] for f in roc_parts.FLAGS)
    off = {"permissions": {**USER, "can_view_roc_s8": False}}
    assert _compose("staff", off, True, "staff")["permissions"]["can_view_roc_s8"] is False
    no_roc = _compose("manager", {"permissions": {**USER, "can_view_roc_sphere": False}}, True, "manager")["permissions"]
    assert not any(no_roc[f] for f in roc_parts.FLAGS)


def test_a_new_user_of_a_saved_role_gets_the_parts(monkeypatch):
    import asyncio
    from backend import roles_admin

    class Roles:
        async def find_one(self, *a, **k):
            return {"key": "staff", "permissions": dict(USER)}

    monkeypatch.setattr(roles_admin, "db", {roles_admin.ROLE_DEFS: Roles()})
    got = asyncio.run(roles_admin.role_default_permissions("staff", {"can_access_compliance": False}))
    assert all(got[f] for f in roc_parts.FLAGS)
