"""One licence, several legal companies (Company Master). Users of every company of the licence are managed
from the Users page; anyone made Admin sits on the company the licence was issued on (the super admin's)."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

LIC = {"commercial_customer_id": "co-a", "license_id": "lic-co-a"}


@pytest.fixture
def env():
    with swapped_database("licence_companies") as (app, raw, dep):
        seed_company(raw, "co-a", "Manthan Desai And Associates")
        seed_company(raw, "co-b", "Other Licence")
        run(raw.users.update_one({"id": "co-a-admin"}, {"$set": {"company_name": "Manthan Desai And Associates", "status": "active"}}))
        run(raw.companies.insert_many([{"id": "co-a-llp", "name": "MS ADVISORY SERVICES LLP", **LIC},
                                       {"id": "co-a-pvl", "name": "Prodigist Ventures Private Limited", **LIC}]))
        run(raw.users.insert_one({"id": "sonali", "email": "sonali@llp.test", "full_name": "Sonali Desai", "role": "staff",
                                  "status": "active", "is_active": True, "company_id": "co-a-llp", "company_name": "MS ADVISORY SERVICES LLP",
                                  "identity_type": "licensee_user", "permissions": {"can_view_tasks": True}, **LIC}))
        from backend import commercial_tenant_scope

        commercial_tenant_scope._LICENSEE_COMPANY_CACHE.clear()  # company lists cached by earlier tests
        yield TestClient(app), raw, dep


def put(client, dep, uid, body, who="co-a-admin"):
    return client.put(f"/api/commercial-master-data/users/{uid}", headers=headers(dep, who), json=body)


def test_user_of_another_licence_company_can_be_edited(env):
    client, raw, dep = env
    r = put(client, dep, "sonali", {"phone": "9000000009", "role": "staff"})
    assert r.status_code == 200, r.text                                   # was 404 "Company user not found"
    doc = run(raw.users.find_one({"id": "sonali"}, {"_id": 0}))
    assert doc["phone"] == "9000000009" and doc["company_id"] == "co-a-llp" and doc["role"] == "staff"


def test_made_admin_moves_to_the_licence_company_and_back(env):
    client, raw, dep = env
    r = put(client, dep, "sonali", {"role": "admin", "status": "active"})
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"id": "sonali"}, {"_id": 0}))
    assert doc["role"] == "admin" and doc["company_id"] == "co-a" and doc["company_name"] == "Manthan Desai And Associates"
    assert doc["identity_type"] == "licensee_user" and len([k for k, v in doc["permissions"].items() if v is True]) > 1
    # back to staff, now in the third company, with staff permissions again
    r = put(client, dep, "sonali", {"role": "staff", "company_id": "co-a-pvl", "company_name": "x"})
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"id": "sonali"}, {"_id": 0}))
    assert doc["role"] == "staff" and doc["company_id"] == "co-a-pvl" and doc["company_name"] == "Prodigist Ventures Private Limited"
    # and the promoted admin is never the super admin
    assert put(client, dep, "co-a-admin", {"role": "staff"}, who="sonali").status_code in (403, 404)


def test_company_outside_the_licence_and_users_of_other_licences(env):
    client, raw, dep = env
    r = put(client, dep, "sonali", {"role": "staff", "company_id": "co-b"})
    assert r.status_code == 403 and "does not belong to your licence" in r.json()["detail"]
    assert put(client, dep, "co-b-viewer", {"phone": "1"}).status_code == 404
    assert client.delete("/api/commercial-master-data/users/co-b-viewer", headers=headers(dep, "co-a-admin")).status_code == 404


def test_status_and_delete_across_licence_companies(env):
    client, raw, dep = env
    h = headers(dep, "co-a-admin")
    assert client.post("/api/commercial-master-data/users/sonali/deactivate", headers=h).status_code == 200
    assert run(raw.users.find_one({"id": "sonali"}))["status"] == "inactive"
    assert client.post("/api/commercial-master-data/users/sonali/approve", headers=h).status_code == 200
    assert client.post("/api/commercial-master-data/users/sonali/reject", headers=h).status_code == 200
    assert client.delete("/api/commercial-master-data/users/sonali", headers=h).status_code == 200
    assert run(raw.users.find_one({"id": "sonali"})) is None


def test_new_admins_sit_on_the_licence_company(env):
    client, raw, dep = env
    h = headers(dep, "co-a-admin")
    # Add New Member with Admin (company box hidden) -> licence company even if a company was left selected
    r = client.post("/api/auth/register", headers=h, json={"full_name": "Admin Two", "email": "a2@co-a.test", "password": "Admin@222",
                                                           "role": "admin", "company_id": "co-a-llp", "departments": []})
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"email": "a2@co-a.test"}, {"_id": 0}))
    assert doc["company_id"] == "co-a" and doc["company_name"] == "Manthan Desai And Associates"
    # Company Master user form: staff in a picked licence company, admin on the licence company
    r = client.post("/api/commercial-master-data/users", headers=h, json={"full_name": "Staff LLP", "email": "s@llp.test",
                                                                           "password": "Pass@1234", "role": "staff", "company_id": "co-a-llp"})
    assert r.status_code == 201, r.text
    assert run(raw.users.find_one({"email": "s@llp.test"}))["company_id"] == "co-a-llp"
    r = client.post("/api/commercial-master-data/users", headers=h, json={"full_name": "Admin Three", "email": "a3@co-a.test",
                                                                           "password": "Pass@1234", "role": "admin", "company_id": "co-a-pvl"})
    assert r.status_code == 201, r.text
    a3 = run(raw.users.find_one({"email": "a3@co-a.test"}))
    assert a3["role"] == "admin" and a3["company_id"] == "co-a"
