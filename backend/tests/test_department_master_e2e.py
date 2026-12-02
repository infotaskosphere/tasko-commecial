"""Departments through the real app: licence guard, admin-only writes, per-company isolation,
and custom departments accepted by the screens that store them."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402


@pytest.fixture
def env():
    with swapped_database("dept_e2e") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        seed_company(raw, "co-b", "Beta LLP", gstin="27AAACB2882H1Z7")
        yield TestClient(app), raw, dep


def codes(resp):
    return [d["code"] for d in resp.json()["departments"] if d["is_active"]]


def test_admin_manages_departments_and_everyone_reads_them(env):
    client, raw, dep = env
    admin, staff = headers(dep, "co-a-admin"), headers(dep, "co-a-viewer")

    first = client.get("/api/departments", headers=staff)
    assert first.status_code == 200, first.text
    assert codes(first)[:3] == ["GST", "IT", "ACC"]

    # Staff cannot change the list.
    assert client.post("/api/departments", json={"name": "Legal"}, headers=staff).status_code == 403
    assert client.patch("/api/departments/FEMA", json={"is_active": False}, headers=staff).status_code == 403

    made = client.post("/api/departments", json={"name": "Legal", "full_name": "Legal & Secretarial"}, headers=admin)
    assert made.status_code == 201, made.text
    assert client.patch("/api/departments/FEMA", json={"is_active": False}, headers=admin).status_code == 200

    seen = client.get("/api/departments", params={"include_archived": False}, headers=staff)
    assert "LEGAL" in codes(seen) and "FEMA" not in codes(seen)

    # Another licensee's list is untouched.
    other = client.get("/api/departments", headers=headers(dep, "co-b-admin"))
    assert "LEGAL" not in codes(other) and "FEMA" in codes(other)


def test_custom_department_is_stored_by_staff_and_tasks(env):
    client, raw, dep = env
    admin = headers(dep, "co-a-admin")
    assert client.post("/api/departments", json={"name": "Legal"}, headers=admin).status_code == 201

    # A staff member tagged with the custom code, and a task in its category.
    run(raw.users.update_one({"id": "co-a-viewer"}, {"$set": {"departments": ["LEGAL"]}}))
    run(raw.tasks.insert_one({"id": "t-1", "title": "Draft NDA", "category": "legal", "company_id": "co-a"}))

    usage = client.get("/api/departments/LEGAL/usage", headers=admin)
    assert usage.status_code == 200 and usage.json()["usage"] == {"staff": 1, "tasks": 1}
    blocked = client.delete("/api/departments/LEGAL", headers=admin)
    assert blocked.status_code == 409 and "Archive it instead" in blocked.json()["detail"]
