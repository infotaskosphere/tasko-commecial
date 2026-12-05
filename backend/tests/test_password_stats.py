"""/api/passwords/stats for non-admin users.

Regression: the endpoint called ``.get`` on ``current_user.permissions`` (a
UserPermissions model, not a dict) and returned 500 for every manager/staff
login. The counts must also match what the vault list shows the user."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

VIEWER = "co-a-viewer"


@pytest.fixture
def env():
    with swapped_database("password_stats") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        # Password Vault lives in the Records (ClientSync) module.
        run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {
            "modules": ["finix", "records"], "licensed_modules": ["finix", "records"]}}))
        run(raw.users.update_one({"id": VIEWER}, {"$set": {
            "role": "manager", "departments": ["GST"],
            "permissions.can_view_passwords": True, "permissions.can_access_records": True,
        }}))
        run(raw.passwords.insert_many([
            {"id": "p1", "portal_name": "GST A", "portal_type": "GST", "department": "GST", "company_id": "co-a"},
            {"id": "p2", "portal_name": "GST B", "portal_type": "GST", "department": "GST", "company_id": "co-a"},
            {"id": "p3", "portal_name": "IT A", "portal_type": "IT", "department": "IT", "company_id": "co-a"},
        ]))
        yield TestClient(app), raw, dep


def test_manager_gets_stats_not_500(env):
    client, _raw, dep = env
    r = client.get("/api/passwords/stats", headers=headers(dep, VIEWER))
    assert r.status_code == 200, r.text
    # A manager sees only their own department's entries, same as the list.
    assert r.json() == {"total": 2, "by_portal_type": {"GST": 2}}


def test_stats_match_the_list(env):
    client, _raw, dep = env
    h = headers(dep, VIEWER)
    listed = client.get("/api/passwords?limit=500", headers=h)
    stats = client.get("/api/passwords/stats", headers=h)
    if listed.status_code == 200:
        assert stats.json()["total"] == len(listed.json())


def test_admin_sees_everything(env):
    client, _raw, dep = env
    r = client.get("/api/passwords/stats", headers=headers(dep, "co-a-admin"))
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 3


def test_user_without_vault_view_gets_zero_not_error(env):
    client, raw, dep = env
    run(raw.users.update_one({"id": VIEWER}, {"$set": {"permissions.can_view_passwords": False}}))
    r = client.get("/api/passwords/stats", headers=headers(dep, VIEWER))
    assert r.status_code in (200, 403), r.text
    if r.status_code == 200:
        assert r.json()["total"] == 0
