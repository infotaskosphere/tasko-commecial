"""What an admin picks on the Permission Matrix screen has to reach a licensee's staff when they sign in."""
import re
from pathlib import Path

from backend.commercial_licensee_admin import get_tenant_user_permissions

CATALOG = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "permissionCatalog.js").read_text(encoding="utf-8")
LICENCE = {"id": "lic", "modules": ["records"], "licensed_modules": ["records"],
           "selected_features": {"records": ["can_view_clients_page"]}, "status": "active"}
# Each of these is asked for by the server on its own, so an admin needs a switch for it.
SWITCHES = ("can_manage_invoices", "can_post_journal_entries", "can_manage_chart_of_accounts", "can_match_bank",
            "can_edit_passwords", "can_manage_salary_slips", "can_manage_mis_report", "can_approve_clients",
            "can_reset_client_passwords")


def test_the_reach_an_admin_picks_is_kept_for_staff():
    picked = {"view": "office", "create": "self", "edit": "team", "delete": "none"}
    for role in ("staff", "manager"):
        assert get_tenant_user_permissions(None, LICENCE, role, {"data_scope": picked})["data_scope"] == picked


def test_no_reach_is_made_up_when_none_was_picked():
    assert not get_tenant_user_permissions(None, LICENCE, "staff", {"data_scope": {}}).get("data_scope")


def test_every_separate_switch_is_on_the_screen():
    missing = [key for key in SWITCHES if not re.search(r"key: '%s', label:" % key, CATALOG)]
    assert not missing
