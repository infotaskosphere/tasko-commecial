"""Super admin = the admin the commercial licence was issued to (identity_type "licensee_admin").

Another admin of the licensee has the same powers, except over the super admin's account: no delete, deactivate,
reject, offboard, demote, permission / password / login-email change. Profile details stay editable."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

SUPER = "co-a-admin"   # seed_company makes it the licensee_admin


@pytest.fixture
def env():
    with swapped_database("super_admin") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        run(raw.users.update_one({"id": SUPER}, {"$set": {"status": "active", "company_name": "Alpha & Co"}}))
        client = TestClient(app)
        r = client.post("/api/auth/register", headers=headers(dep, SUPER), json={
            "full_name": "Second Admin", "email": "admin2@co-a.test", "password": "Admin@2nd", "role": "admin",
            "departments": [], "status": "pending_approval", "is_active": False})
        assert r.status_code == 200, r.text
        second = r.json()["user"]["id"]
        run(raw.users.update_one({"id": second}, {"$set": {"status": "active", "is_active": True}}))
        yield client, raw, dep, second


def test_second_admin_is_a_full_admin_but_not_the_owner(env):
    _client, raw, _dep, second = env
    doc = run(raw.users.find_one({"id": second}, {"_id": 0}))
    assert doc["role"] == "admin" and doc["identity_type"] == "licensee_user"
    assert doc["company_id"] == "co-a" and doc["commercial_customer_id"] == "co-a" and doc["license_id"] == "lic-co-a"
    assert isinstance(doc["permissions"], dict) and doc["permissions"]


def test_other_admin_cannot_remove_or_take_over_the_super_admin(env):
    client, raw, dep, second = env
    h = headers(dep, second)
    blocked = [
        client.delete(f"/api/users/{SUPER}", headers=h),
        client.delete(f"/api/commercial-master-data/users/{SUPER}", headers=h),
        client.post(f"/api/commercial-master-data/users/{SUPER}/deactivate", headers=h),
        client.post(f"/api/commercial-master-data/users/{SUPER}/reject", headers=h),
        client.post(f"/api/users/{SUPER}/reject", headers=h),
        client.put(f"/api/users/{SUPER}", headers=h, json={"role": "staff"}),
        client.put(f"/api/users/{SUPER}", headers=h, json={"password": "Hijack@123"}),
        client.put(f"/api/users/{SUPER}", headers=h, json={"email": "me@evil.test"}),
        client.put(f"/api/users/{SUPER}", headers=h, json={"is_active": False}),
        client.put(f"/api/commercial-master-data/users/{SUPER}", headers=h, json={"role": "staff"}),
        client.put(f"/api/users/{SUPER}/permissions", headers=h, json={"can_view_tasks": False}),
        client.post(f"/api/users/{SUPER}/offboard", headers=h, json={"replacement_user_id": second}),
    ]
    for r in blocked:
        assert r.status_code == 403, (r.request.method, r.request.url.path, r.status_code, r.text)
        assert "super admin" in r.json()["detail"]
    doc = run(raw.users.find_one({"id": SUPER}, {"_id": 0}))
    assert doc["role"] == "admin" and doc.get("email") == "co-a-admin@co-a.test" and doc["status"] == "active"


def test_profile_details_of_the_super_admin_stay_editable(env):
    client, raw, dep, second = env
    h = headers(dep, second)
    # the edit form sends role / status / email unchanged with the profile fields
    r = client.put(f"/api/users/{SUPER}", headers=h, json={"full_name": "Owner", "phone": "9000000001", "role": "admin",
                                                           "status": "active", "email": "co-a-admin@co-a.test", "is_active": True})
    assert r.status_code == 200, r.text
    r = client.put(f"/api/commercial-master-data/users/{SUPER}", headers=h, json={"phone": "9000000002", "role": "admin"})
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"id": SUPER}, {"_id": 0}))
    assert doc["phone"] == "9000000002" and doc["role"] == "admin"          # never demoted by an edit


def test_super_admin_manages_everyone_and_admins_manage_others(env):
    client, raw, dep, second = env
    # the second admin still has full powers over everybody else
    r = client.post("/api/commercial-master-data/users/co-a-viewer/deactivate", headers=headers(dep, second))
    assert r.status_code == 200, r.text
    # the super admin can edit and delete the other admin
    sh = headers(dep, SUPER)
    assert client.put(f"/api/commercial-master-data/users/{second}", headers=sh, json={"role": "manager"}).status_code == 200
    assert run(raw.users.find_one({"id": second}))["role"] == "manager"
    assert client.delete(f"/api/commercial-master-data/users/{second}", headers=sh).status_code == 200
    # and edits their own profile without being demoted (the edit form sends role "admin")
    r = client.put(f"/api/commercial-master-data/users/{SUPER}", headers=sh, json={"full_name": "Owner Name", "role": "admin"})
    assert r.status_code == 200 and run(raw.users.find_one({"id": SUPER}))["role"] == "admin"
