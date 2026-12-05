"""Users page → Import: template, preview (nothing saved), import with the app's own user rules, licence limit,
permissions sheet, round trip with the export, and the importer's own account protected."""
import base64
import io

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

HEAD = ["Name", "Email", "Phone", "Role", "Departments", "Designation", "Joining date", "Birthday", "Punch in",
        "Monthly salary", "Password", "Status"]


def xlsx(rows, head=HEAD, perms=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    ws.append(head)
    for r in rows:
        ws.append(r)
    if perms:
        p = wb.create_sheet("Permissions")
        p.append(["Permissions by user"])
        p.append([])
        p.append(["Name", "Email", "Role"] + perms[0])
        for r in perms[1:]:
            p.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def env():
    with swapped_database("user_import") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha & Co")
        seed_company(raw, "co-b", "Beta LLP")
        run(raw.users.insert_one({"id": "co-b-dup", "email": "dup@other.test", "full_name": "Other Tenant", "role": "staff",
                                  "company_id": "co-b", "license_id": "lic-co-b", "commercial_customer_id": "co-b",
                                  "identity_type": "licensee_user", "status": "active", "is_active": True, "created_at": "2025-01-01"}))
        yield TestClient(app), raw, dep


def post(client, h, content, dry_run=True, activate=False, name="users.xlsx"):
    return client.post("/api/users/import", headers=h, data={"dry_run": str(dry_run).lower(), "activate": str(activate).lower()},
                       files={"file": (name, content, "application/octet-stream")})


ROWS = [
    ["Asha Rao", "Asha.Rao@co-a.test", 9876543210, "Staff", "GST, ROC", "Article", "01-04-2025", "14/08/1998", "10:00", 25000, "", ""],
    ["Vik Shah", "vik@co-a.test", "", "manager", "Audit", "", "2025-05-02", "", "", "", "Secret#20256", ""],
    ["co-a-viewer", "co-a-viewer@co-a.test", "9123456780", "", "", "", "", "", "", "", "", "Inactive"],   # existing: phone + status
    ["Bad Mail", "not-an-email", "", "", "", "", "", "", "", "", "", ""],
    ["Twice", "vik@co-a.test", "", "", "", "", "", "", "", "", "", ""],
    ["Boss", "boss@co-a.test", "", "Admin", "", "", "", "", "", "", "", ""],        # another admin of the licensee
    ["Late", "late@co-a.test", "", "", "", "", "31-02-2025", "", "", "", "short", ""],
    ["Other tenant email", "dup@other.test", "", "", "", "", "", "", "", "", "", ""],  # allowed: other company
]


def test_template_and_admin_only(env):
    client, _raw, dep = env
    r = client.get("/api/users/import-template", headers=headers(dep, "co-a-admin"))
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Users", "How to fill", "Permissions"]
    head = [c.value for c in wb["Users"][1]]
    assert head[:4] == ["Name", "Email", "Phone", "Role"] and "Password" in head and "Designation" in head
    assert client.get("/api/users/import-template", headers=headers(dep, "co-a-viewer")).status_code == 403
    assert post(client, headers(dep, "co-a-viewer"), xlsx(ROWS)).status_code == 403


def test_preview_saves_nothing(env):
    client, raw, dep = env
    before = run(raw.users.count_documents({}))
    r = post(client, headers(dep, "co-a-admin"), xlsx(ROWS))
    assert r.status_code == 200, r.text
    out = r.json()
    acts = {row["email"]: (row["action"], row["errors"]) for row in reversed(out["rows"])}  # first row per email
    assert acts["asha.rao@co-a.test"][0] == "create"
    assert acts["vik@co-a.test"][0] == "create"
    assert acts["co-a-viewer@co-a.test"][0] == "update"
    assert acts["not-an-email"][0] == "error" and "Email" in acts["not-an-email"][1][0]
    twice = [row for row in out["rows"] if row["row"] == 6][0]
    assert twice["action"] == "error" and "row 3" in twice["errors"][0]
    assert acts["boss@co-a.test"][0] == "create"
    late = acts["late@co-a.test"]
    assert late[0] == "error" and any("Joining date" in e for e in late[1]) and any("Password" in e for e in late[1])
    assert acts["dup@other.test"][0] == "create"
    upd = next(row for row in out["rows"] if row["email"] == "co-a-viewer@co-a.test")
    assert upd["changes"] == ["Phone", "Status → Inactive"]
    assert out["summary"] == {"create": 4, "update": 1, "unchanged": 0, "error": 3}
    assert run(raw.users.count_documents({})) == before


def test_import_creates_in_own_company_and_activates(env):
    client, raw, dep = env
    from backend.server_modules.routes.auth_routes import pwd_context

    r = post(client, headers(dep, "co-a-admin"), xlsx(ROWS), dry_run=False, activate=True)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["summary"] == {"created": 4, "activated": 4, "updated": 1, "unchanged": 0, "failed": 3}
    boss = run(raw.users.find_one({"email": "boss@co-a.test"}, {"_id": 0}))
    assert boss["role"] == "admin" and boss["company_id"] == "co-a" and boss.get("identity_type") != "licensee_admin"
    asha = run(raw.users.find_one({"email": "asha.rao@co-a.test"}, {"_id": 0}))
    assert asha["company_id"] == "co-a" and asha["license_id"] == "lic-co-a" and asha["status"] == "active"
    assert asha["departments"] == ["GST", "ROC"] and asha["designation"] == "Article" and asha["phone"] == "9876543210"
    assert asha["monthly_salary"] == 25000.0 and asha["punch_in_time"] == "10:00" and asha["birthday"] == "1998-08-14"
    row = next(x for x in out["rows"] if x["email"] == "asha.rao@co-a.test")
    assert pwd_context.verify(row["temporary_password"], asha["password"])          # generated, shown once
    vik = run(raw.users.find_one({"email": "vik@co-a.test"}, {"_id": 0}))
    assert vik["role"] == "manager" and pwd_context.verify("Secret#20256", vik["password"])
    assert "temporary_password" not in next(x for x in out["rows"] if x["email"] == "vik@co-a.test")
    dup = run(raw.users.find_one({"email": "dup@other.test", "company_id": "co-a"}, {"_id": 0}))
    assert dup and run(raw.users.count_documents({"email": "dup@other.test"})) == 2        # co-b user untouched
    viewer = run(raw.users.find_one({"id": "co-a-viewer"}, {"_id": 0}))
    assert viewer["phone"] == "9123456780" and viewer["status"] == "inactive" and viewer["is_active"] is False
    wb = load_workbook(io.BytesIO(base64.b64decode(out["result_file"])))
    head = [c.value for c in wb["Import results"][1]]
    assert "Temporary password" in head
    assert run(raw.audit_logs.count_documents({"action": "IMPORT_USERS"})) == 1


def test_licence_user_limit_is_respected(env):
    client, raw, dep = env
    run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {"max_users": 1}}))
    rows = [["One", "one@co-a.test"] + [""] * 10, ["Two", "two@co-a.test"] + [""] * 10]
    r = post(client, headers(dep, "co-a-admin"), xlsx(rows), dry_run=False, activate=True)
    assert r.status_code == 200                                     # one row failing never stops the import
    res = r.json()["rows"]
    assert all(x["result"] == "failed" and "User limit reached" in x["errors"][0] for x in res)
    assert run(raw.users.count_documents({"email": {"$in": ["one@co-a.test", "two@co-a.test"]}})) == 0


def test_export_round_trip_is_unchanged_and_own_account_protected(env):
    client, raw, dep = env
    h = headers(dep, "co-a-admin")
    exported = client.post("/api/users/export", json={}, headers=h).content
    out = post(client, h, exported, name="Users_2026-12-05.xlsx").json()
    assert out["summary"]["error"] == 0 and out["summary"]["create"] == 0 and out["summary"]["update"] == 0
    assert "Created on" in out["ignored_columns"]
    # own row: role / status / permissions never changed by an import
    rows = [["co-a-admin", "co-a-admin@co-a.test", "", "Staff", "", "", "", "", "", "", "", "Inactive"]]
    out = post(client, h, xlsx(rows), dry_run=False).json()
    me = run(raw.users.find_one({"id": "co-a-admin"}, {"_id": 0}))
    assert me["role"] == "admin" and me.get("is_active") is True
    assert any("own" in w for w in out["rows"][0]["warnings"])


def test_permissions_sheet(env):
    client, raw, dep = env
    from backend.user_export import _perm_label

    h = headers(dep, "co-a-admin")
    granted, unlicensed = _perm_label("can_access_finix"), _perm_label("can_view_all_leads")
    content = xlsx([["co-a-viewer", "co-a-viewer@co-a.test"] + [""] * 10],
                   perms=[[granted, unlicensed, "Not a permission"], ["co-a-viewer", "co-a-viewer@co-a.test", "Staff", "✓", "✓", "✓"]])
    prev = post(client, h, content).json()
    assert prev["unknown_permission_columns"] == ["Not a permission"]
    row = prev["rows"][0]
    assert row["action"] == "update" and row["changes"] == ["Permissions"] and row["permission_changes"] == 2
    post(client, h, content, dry_run=False)
    perms = run(raw.users.find_one({"id": "co-a-viewer"}, {"_id": 0}))["permissions"]
    assert perms["can_access_finix"] is True
    assert not perms.get("can_view_all_leads")                      # leads not in the licence -> capped off
    assert perms["can_post_journal_entries"] is False               # flags not in the sheet are kept as they were


def test_bad_files(env):
    client, _raw, dep = env
    h = headers(dep, "co-a-admin")
    r = post(client, h, b"name,phone\nx,1\n", name="u.csv")
    assert r.status_code == 400 and "Email" in r.json()["detail"]
    r = post(client, h, b"not excel", name="u.xlsx")
    assert r.status_code == 400
    csv_ok = post(client, h, "Name,Email,Role\nCsv User,csv@co-a.test,Staff\n".encode(), name="u.csv").json()
    assert csv_ok["summary"]["create"] == 1
