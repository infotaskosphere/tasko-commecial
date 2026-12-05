"""Users page → Add New Member (Staff / Manager) by a licensed company admin goes to
POST /commercial-onboarding/create-staff (frontend/src/lib/commercialStaffGuard.js). It used to crash (NameError),
refused every company but the admin's own by exact name, and dropped most form fields."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

FORM = {"full_name": "New Staff", "password": "Pass@123", "role": "staff", "departments": ["GST", "ROC"],
        "phone": "9876543210", "birthday": "1988-11-02", "telegram_id": 123456789, "punch_in_time": "09:30",
        "grace_time": "00:15", "punch_out_time": "18:30", "joining_date": "2025-04-01", "training_period_end": "2025-06-30",
        "payroll_date": "2025-05-01", "monthly_salary": 30000}


@pytest.fixture
def env():
    with swapped_database("create_staff") as (app, raw, dep):
        seed_company(raw, "co-a", "Manthan Desai And Associates")
        seed_company(raw, "co-b", "Other Firm")
        run(raw.commercial_license_customers.insert_many([
            {"id": "co-a", "company_name": "Manthan Desai And Associates"}, {"id": "co-b", "company_name": "Other Firm"}]))
        # a second legal company of the same licensee
        run(raw.companies.insert_one({"id": "co-a-llp", "name": "MS ADVISORY SERVICES LLP", "commercial_customer_id": "co-a",
                                      "license_id": "lic-co-a"}))
        run(raw.users.update_one({"id": "co-a-admin"}, {"$set": {"company_name": "Manthan Desai And Associates"}}))
        yield TestClient(app), raw, dep


def post(client, dep, **kw):
    return client.post("/api/commercial-onboarding/create-staff", headers=headers(dep, "co-a-admin"), json={**FORM, **kw})


def test_staff_in_own_company_keeps_every_field(env):
    client, raw, dep = env
    r = post(client, dep, email="s1@co-a.test", company_id="", company_name="")
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"email": "s1@co-a.test"}, {"_id": 0}))
    assert doc["company_id"] == "co-a" and doc["company_name"] == "Manthan Desai And Associates"
    assert doc["commercial_customer_id"] == "co-a" and doc["license_id"] == "lic-co-a" and doc["licensee_uid"]
    assert doc["status"] == "active" and doc["role"] == "staff" and doc["departments"] == ["GST", "ROC"]
    for field in ("phone", "birthday", "punch_in_time", "grace_time", "punch_out_time", "joining_date",
                  "training_period_end", "payroll_date"):
        assert doc[field] == FORM[field], field
    assert doc["monthly_salary"] == 30000.0 and doc["telegram_id"] == 123456789
    assert "password" not in r.json()


def test_staff_in_the_licensees_other_company(env):
    client, raw, dep = env
    r = post(client, dep, email="s2@co-a.test", company_id="co-a-llp", company_name="MS ADVISORY SERVICES LLP", role="manager")
    assert r.status_code == 200, r.text
    doc = run(raw.users.find_one({"email": "s2@co-a.test"}, {"_id": 0}))
    assert doc["company_id"] == "co-a-llp" and doc["company_name"] == "MS ADVISORY SERVICES LLP" and doc["role"] == "manager"


def test_company_outside_the_licence_is_refused(env):
    client, raw, dep = env
    r = post(client, dep, email="s3@co-a.test", company_id="co-b", company_name="Other Firm")
    assert r.status_code == 403 and "does not belong to your licence" in r.json()["detail"]
    assert run(raw.users.find_one({"email": "s3@co-a.test"})) is None


def test_user_limit_and_short_password(env):
    client, raw, dep = env
    assert post(client, dep, email="s4@co-a.test", password="short").status_code == 400
    run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {"max_users": 1}}))
    r = post(client, dep, email="s5@co-a.test")
    assert r.status_code == 400 and "User limit reached" in r.json()["detail"]


def test_salary_slip_search_no_longer_crashes(env):
    client, raw, dep = env
    run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {"modules": ["finix", "compliance", "hrms"]}}))
    for path in ("/api/compliance/salary-slips/employees", "/api/compliance/salary-slips"):
        r = client.get(path, params={"search": "asha (x)"}, headers=headers(dep, "co-a-admin"))
        assert r.status_code == 200, (path, r.text)
