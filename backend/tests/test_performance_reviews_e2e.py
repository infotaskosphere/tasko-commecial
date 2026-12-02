"""People Matrix → Performance: licensee admins get the page when the licence includes
it, and the review → share → acknowledge flow respects who may see what."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.commercial_licensee_admin import license_capped_admin_permissions  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

PM_PAGES = ["can_view_people_matrix_dashboard", "can_view_leave", "can_view_payroll", "can_view_hr",
            "can_view_recruitment", "can_view_performance"]


def test_license_with_performance_grants_it_to_the_admin():
    lic = {"modules": ["people_matrix"], "selected_features": {"people_matrix": PM_PAGES}}
    perms = license_capped_admin_permissions(lic)
    assert perms["can_view_performance"] is True and perms["can_manage_performance"] is True
    without = license_capped_admin_permissions({"modules": ["people_matrix"], "selected_features": {"people_matrix": PM_PAGES[:-1]}})
    assert without["can_view_performance"] is False and without["can_manage_performance"] is False


@pytest.fixture
def env():
    with swapped_database("perf_e2e") as (app, raw, dep):
        seed_company(raw, "co-p", "Perf & Co")
        run(raw.commercial_licenses.update_one({"id": "lic-co-p"}, {"$set": {
            "modules": ["people_matrix"], "licensed_modules": ["people_matrix"],
            "selected_features": {"people_matrix": PM_PAGES}}}))
        # Staff may view Performance (to see and acknowledge their own reviews) but not write them.
        run(raw.users.update_one({"id": "co-p-viewer"}, {"$set": {"full_name": "Riya Staff", "permissions": {
            "can_access_people_matrix": True, "can_view_performance": True, "can_manage_performance": False}}}))
        run(raw.users.insert_one({"id": "co-p-other", "email": "other@perf.in", "full_name": "Other Staff", "role": "staff",
                                  "company_id": "co-p", "license_id": "lic-co-p", "commercial_customer_id": "co-p",
                                  "is_active": True, "permissions": {"can_access_people_matrix": True, "can_view_performance": True}}))
        yield TestClient(app), raw, dep


def test_review_share_and_acknowledge_flow(env):
    client, raw, dep = env
    admin, staff, other = headers(dep, "co-p-admin"), headers(dep, "co-p-viewer"), headers(dep, "co-p-other")

    me = client.get("/api/performance/me/permissions", headers=admin)
    assert me.status_code == 200, me.text
    assert me.json()["can_create"] and me.json()["can_delete"]
    emps = client.get("/api/performance/employees", headers=admin).json()["employees"]
    assert {"co-p-viewer", "co-p-other"} <= {e["id"] for e in emps}

    made = client.post("/api/performance/reviews", headers=admin, json={
        "employee_id": "co-p-viewer", "period": "Q4 2026", "review_type": "quarterly",
        "ratings": [{"criterion": "Quality of work", "score": 5}, {"criterion": "Teamwork", "score": 4}],
        "strengths": "Accurate filings", "status": "draft"})
    assert made.status_code == 201, made.text
    review = made.json()
    assert review["overall_score"] == 4.5 and review["rating_label"] == "Outstanding"

    # A draft is hidden from the employee; staff cannot write reviews.
    assert client.get("/api/performance/reviews", headers=staff).json()["reviews"] == []
    assert client.post("/api/performance/reviews", headers=staff, json={"employee_id": "co-p-other", "period": "Q4"}).status_code == 403

    shared = client.put(f"/api/performance/reviews/{review['id']}", headers=admin, json={"status": "shared"})
    assert shared.status_code == 200 and shared.json()["status"] == "shared"
    mine = client.get("/api/performance/reviews", headers=staff).json()["reviews"]
    assert [r["id"] for r in mine] == [review["id"]]
    # Another staff member does not see it.
    assert client.get("/api/performance/reviews", headers=other).json()["reviews"] == []
    assert client.post(f"/api/performance/reviews/{review['id']}/acknowledge", headers=other, json={}).status_code == 404

    ack = client.post(f"/api/performance/reviews/{review['id']}/acknowledge", headers=staff, json={"comment": "Thank you"})
    assert ack.status_code == 200 and ack.json()["status"] == "acknowledged" and ack.json()["employee_comment"] == "Thank you"
    # Acknowledged reviews are locked.
    assert client.put(f"/api/performance/reviews/{review['id']}", headers=admin, json={"goals": "x"}).status_code == 409
    assert client.delete(f"/api/performance/reviews/{review['id']}", headers=admin).status_code == 200


def test_staff_without_the_page_are_refused(env):
    client, raw, dep = env
    run(raw.users.update_one({"id": "co-p-other"}, {"$set": {"permissions": {"can_view_performance": False}}}))
    assert client.get("/api/performance/reviews", headers=headers(dep, "co-p-other")).status_code == 403
