"""Users page → Add New Member (POST /auth/register) by a commercial licensee admin: the new account belongs to the
admin's company (or the company picked on the form), so the licence check accepts it; short passwords get a clear
422 message (minimum 8 characters)."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

FORM = {"full_name": "New Member", "role": "staff", "departments": ["GST"], "phone": None, "birthday": "1988-11-02",
        "punch_in_time": "10:30", "grace_time": "00:10", "punch_out_time": "19:00", "telegram_id": None, "is_active": False,
        "status": "pending_approval", "company_id": None, "company_name": None, "joining_date": None,
        "training_period_end": None, "payroll_date": None, "monthly_salary": None}


@pytest.fixture
def env():
    with swapped_database("add_member") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        seed_company(raw, "co-b", "Beta LLP")
        yield TestClient(app), raw, dep


def test_member_saved_under_own_company_without_picking_one(env):
    client, raw, dep = env
    for role, email in (("staff", "m1@co-a.test"), ("admin", "m2@co-a.test")):   # Admin hides the company box on the form
        r = client.post("/api/auth/register", headers=headers(dep, "co-a-admin"),
                        json={**FORM, "role": role, "email": email, "password": "Strong#Pass12"})
        assert r.status_code == 200, r.text
        doc = run(raw.users.find_one({"email": email}, {"_id": 0}))
        assert doc["company_id"] == "co-a" and doc["commercial_customer_id"] == "co-a" and doc["license_id"] == "lic-co-a"
        assert doc["status"] == "pending_approval" and doc["role"] == role


def test_picked_company_must_be_the_licensees(env):
    client, raw, dep = env
    h = headers(dep, "co-a-admin")
    ok = client.post("/api/auth/register", headers=h, json={**FORM, "email": "m3@co-a.test", "password": "Strong#Pass12",
                                                             "company_id": "co-a", "company_name": "Alpha & Co"})
    assert ok.status_code == 200
    bad = client.post("/api/auth/register", headers=h, json={**FORM, "email": "m4@co-a.test", "password": "Strong#Pass12",
                                                              "company_id": "co-b"})
    assert bad.status_code in (400, 403) and run(raw.users.find_one({"email": "m4@co-a.test"})) is None


def test_short_password_explains_itself(env):
    client, _raw, dep = env
    h = headers(dep, "co-a-admin")
    r = client.post("/api/auth/register", headers=h, json={**FORM, "email": "m5@co-a.test", "password": "Admin@1"})
    assert r.status_code == 422
    assert "at least 8 characters" in r.json()["detail"][0]["msg"]
    ok = client.post("/api/auth/register", headers=h, json={**FORM, "email": "m6@co-a.test", "password": "Admin@12"})
    assert ok.status_code == 200, ok.text                           # exactly 8 is enough
