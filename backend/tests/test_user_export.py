"""Users page → Export: an Excel of the users the caller may see, without any secret on the user record."""
import io

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

SECRETS = ("$2b$12$hashhashhash", "TOTPSECRETBASE32", "reset-token-123", "face-vector-0.123", "api-key-xyz")


@pytest.fixture
def env():
    with swapped_database("user_export") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        seed_company(raw, "co-b", "Beta LLP")
        run(raw.users.insert_one({
            "id": "co-a-riya", "email": "riya@co-a.test", "full_name": "=HYPERLINK(\"http://x\",\"Riya\")", "role": "staff",
            "departments": ["GST", "ROC"], "phone": "9876543210", "joining_date": "2025-04-01", "birthday": "14-08-1995",
            "status": "active", "is_active": True, "monthly_salary": 42000, "company_id": "co-a", "license_id": "lic-co-a",
            "commercial_customer_id": "co-a", "identity_type": "licensee_user", "created_at": "2025-03-20T10:00:00+00:00",
            "permissions": {"can_view_tasks": True, "can_view_user_page": True, "can_manage_users": False},
            "password": SECRETS[0], "hashed_password": SECRETS[0], "totp_secret": SECRETS[1], "reset_token": SECRETS[2],
            "face_descriptor": SECRETS[3], "api_key": SECRETS[4]}))
        yield TestClient(app), raw, dep


def _book(resp):
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/vnd.openxmlformats")
    return load_workbook(io.BytesIO(resp.content))


def _cells(wb):
    return [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value is not None]


def test_admin_exports_own_company_without_secrets(env):
    client, raw, dep = env
    wb = _book(client.post("/api/users/export", json={}, headers=headers(dep, "co-a-admin")))
    assert wb.sheetnames == ["Users", "Permissions"]
    ws = wb["Users"]
    head = [c.value for c in ws[4]]
    for col in ("Name", "Email", "Phone", "Role", "Departments", "Status", "Active", "Joining date", "Created on", "Monthly salary"):
        assert col in head
    rows = [dict(zip(head, [c.value for c in r])) for r in ws.iter_rows(min_row=5)]
    emails = {r["Email"] for r in rows}
    assert "riya@co-a.test" in emails and "co-a-admin@co-a.test" in emails
    assert not any("co-b" in e for e in emails)                 # other company never included
    riya = next(r for r in rows if r["Email"] == "riya@co-a.test")
    assert riya["Departments"] == "GST, ROC" and riya["Monthly salary"] == 42000
    assert riya["Joining date"].year == 2025 and riya["Birthday"].month == 8
    cell = next(c for c in ws["A"] if c.value and str(c.value).startswith("=HYPERLINK"))
    assert cell.data_type == "s"                                  # stays text, not a live formula
    text = " ".join(str(v) for v in _cells(wb))
    assert not any(s in text for s in SECRETS)
    perms = wb["Permissions"]
    phead = [c.value for c in perms[3]]
    assert "View user directory" in phead and "View tasks" in phead
    row = next(r for r in perms.iter_rows(min_row=4, values_only=True) if r[1] == "riya@co-a.test")
    assert row[phead.index("View tasks")] == "✓" and row[phead.index("Manage users")] in (None, "")
    logs = run(raw.audit_logs.find({"action": "EXPORT_USERS"}).to_list(10))
    assert logs


def test_export_follows_the_view_and_never_widens_it(env):
    client, _raw, dep = env
    wb = _book(client.post("/api/users/export", json={"ids": ["co-a-riya", "co-b-admin"]}, headers=headers(dep, "co-a-admin")))
    emails = [r[1] for r in wb["Users"].iter_rows(min_row=5, values_only=True)]
    assert emails == ["riya@co-a.test"]                           # co-b-admin asked for, not visible -> left out


def test_staff_follow_the_users_page_rules(env):
    client, _raw, dep = env
    # no "View User Directory" permission -> no export
    assert client.post("/api/users/export", json={}, headers=headers(dep, "co-a-viewer")).status_code == 403
    # with it, the export is allowed exactly when the Users list itself is (the licence decides for staff)
    h = headers(dep, "co-a-riya")
    assert client.post("/api/users/export", json={}, headers=h).status_code == client.get("/api/users", headers=h).status_code


def test_non_admin_file_has_no_salary_or_permission_matrix():
    from backend.user_export import build_users_workbook

    users = [{"id": "u1", "full_name": "Asha", "email": "asha@x.test", "role": "staff", "monthly_salary": 50000,
              "permissions": {"can_view_tasks": True}, "is_active": True, "created_at": "2025-01-02T03:04:05"}]
    wb = load_workbook(io.BytesIO(build_users_workbook(users, users, is_admin=False)))
    assert wb.sheetnames == ["Users"]
    head = [c.value for c in wb["Users"][4]]
    assert "Monthly salary" not in head
    assert "50000" not in " ".join(str(v) for v in _cells(wb))
