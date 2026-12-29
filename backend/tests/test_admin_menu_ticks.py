"""Departments, Business Partners and Contact Details can be given to a staff member, box by box. Off until ticked."""
from types import SimpleNamespace

import pytest

from backend.governance_core import has_admin_page_tick
from backend.modules.people_matrix.models_users import UserPermissions
from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY
from backend.permission_governance import ADMIN_ONLY_GRANTS

PAGES = ("can_view_departments", "can_view_business_partners", "can_view_contact_details")


def _user(role, **permissions):
    return SimpleNamespace(id="u1", role=role, permissions=permissions, company_id="co1")


@pytest.mark.parametrize("flag", PAGES)
def test_listed_in_the_matrix_and_off_until_ticked(flag):
    page = next(p for p in MODULE_HIERARCHY["admin"]["pages"] if p["flag"] == flag)
    assert not page.get("admin_only")
    assert getattr(UserPermissions(), flag) is False
    assert flag in ADMIN_ONLY_GRANTS          # a manager cannot hand these out
    assert not has_admin_page_tick(_user("staff"), flag)
    assert not has_admin_page_tick(_user("manager"), flag)
    assert has_admin_page_tick(_user("admin"), flag, "delete")


def test_action_boxes_are_respected():
    staff = _user("staff", can_view_departments=True,
                  governance_matrix={"admin.can_view_departments": ["view", "edit"]})
    assert has_admin_page_tick(staff, "can_view_departments", "view")
    assert has_admin_page_tick(staff, "can_view_departments", "edit")
    assert not has_admin_page_tick(staff, "can_view_departments", "create")
    assert not has_admin_page_tick(staff, "can_view_departments", "delete")
    # ticked with no boxes saved: everything the page offers
    assert has_admin_page_tick(_user("staff", can_view_departments=True), "can_view_departments", "delete")
