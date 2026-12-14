"""Excel export/import now covers EVERY business collection, not just the 11 original pages."""
import io
import json
from datetime import datetime

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend import module_data_excel as mde  # noqa: E402
from backend import tenant_runtime  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

T = "co-all"


def _norm(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None).isoformat()
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if k not in ("_id", "imported_at")}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


@pytest.fixture(scope="module")
def env():
    with swapped_database("excel_all_pages") as e:
        seed_company(e[1], T, name="Alpha Firm")
        yield e


@pytest.fixture(scope="module")
def client(env):
    return TestClient(env[0], raise_server_exceptions=False)


def _admin(env):
    return headers(env[2], f"{T}-admin")


def _export(client, env, key, ids=None):
    r = client.post(f"/api/data-export/{key}/export", headers=_admin(env), json={"ids": ids} if ids else {})
    assert r.status_code == 200, r.text
    return r.content


def _import(client, env, body):
    p = client.post("/api/data-export/import/preview", headers=_admin(env), files={"file": ("x.xlsx", body)})
    assert p.status_code == 200, p.text
    r = client.post("/api/data-export/import", headers=_admin(env), files={"file": ("x.xlsx", body)}, data={"company_map": "{}"})
    assert r.status_code == 200, r.text
    return r.json()


def _round_trip(client, env, key, collection, doc):
    raw = env[1]
    run(raw[collection].insert_one(dict(doc)))
    body = _export(client, env, key, [doc["id"]])
    original = _norm(run(raw[collection].find_one({"id": doc["id"]})))
    run(raw[collection].delete_one({"id": doc["id"]}))
    result = _import(client, env, body)
    assert result["errors"] == [] and result["imported"] == 1, result
    restored = _norm(run(raw[collection].find_one({"id": doc["id"]})))
    for stamp in ("created_at", "created_by"):  # added by import when the record had none
        if stamp not in original:
            restored.pop(stamp, None)
    return original, restored


def test_every_business_collection_has_an_excel_export():
    missing = []
    for name in sorted(tenant_runtime.TENANT_COLLECTIONS):
        if name in mde.NEVER_EXPORT:
            continue
        try:
            module = mde._module(name)
        except Exception:
            missing.append(name)
            continue
        body = mde.build_workbook(name, [], [], [], source="t")
        info = {r[0]: r[1] for r in load_workbook(io.BytesIO(body))["Info"].iter_rows(values_only=True)}
        assert info["Module"] == name and module["collection"] == name
    assert missing == []


def test_overview_lists_everything_for_admin_and_little_for_staff(client, env):
    admin = client.get("/api/data-export/overview", headers=_admin(env)).json()
    keys = {m["key"] for m in admin}
    assert {"invoices", "gst_returns", "roc_companies", "trademark_sphere", "attendance", "passwords", "stock_items", "tm_hearings"} <= keys
    assert "users" not in keys and "aiweave_provider_accounts" not in keys and "desktop_screenshots" not in keys
    assert len(keys) > 200
    assert next(m for m in admin if m["key"] == "journal_entries")["export_only"] is True
    staff = client.get("/api/data-export/overview", headers=headers(env[2], f"{T}-viewer")).json()
    assert not any(m["key"] in {"stock_items", "gst_returns", "bank_transactions"} for m in staff)


def test_generic_collection_round_trips_with_every_field(client, env):
    doc = {"id": "st-1", "company_id": T, "name": "Laptop", "qty": 3, "rate": 45999.5, "active": True,
           "tags": ["a", "b"], "meta": {"warehouse": {"rack": 7}, "notes": None}, "created_at": "2026-12-01T10:00:00+00:00",
           "history": [{"on": "2026-12-02", "qty": 1}, {"on": "2026-12-03", "qty": 2}]}
    original, restored = _round_trip(client, env, "stock_items", "stock_items", doc)
    assert restored == original


@pytest.mark.parametrize("key,collection,doc", [
    ("invoices", "invoices", {"id": "inv-1", "company_id": T, "invoice_no": "INV-9", "invoice_type": "invoice", "client_name": "Acme",
                              "grand_total": 11800.0, "items": [{"desc": "Audit", "qty": 1, "rate": 10000, "gst": 18}, {"desc": "ROC", "qty": 2, "rate": 0}]}),
    ("roc_companies", "roc_companies", {"id": "roc-1", "company_id": T, "company_name": "Acme Pvt Ltd", "cin": "U12345MH2020PTC111111",
                                        "directors": [{"name": "A", "din": "00000001"}], "shareholders": []}),
    ("trademark_sphere", "trademark_sphere", {"id": "tm-1", "company_id": T, "mark_name": "ACME", "application_no": "5555555", "class_no": 35,
                                              "timeline": [{"on": "2026-01-01", "event": "Filed"}]}),
    ("attendance", "attendance", {"id": "at-1", "company_id": T, "user_id": "u1", "date": "2026-12-10", "status": "present"}),
    ("gst_returns", "gst_returns", {"id": "gr-1", "company_id": T, "gstin": "27AAACT2882H1Z7", "return_type": "GSTR-3B", "period": "112026", "data": {"tax": 1.5}}),
    ("tm_hearings", "tm_hearings", {"id": "th-1", "company_id": T, "tm_id": "tm-1", "hearing_date": "2026-12-20", "notes": "x"}),
])
def test_main_pages_round_trip_unchanged(client, env, key, collection, doc):
    original, restored = _round_trip(client, env, key, collection, doc)
    assert restored == original


def test_vault_passwords_stay_encrypted_and_intact(client, env):
    doc = {"id": "pw-1", "company_id": T, "client_name": "Acme", "portal_name": "GST", "username": "acme", "password": "gAAAAABencryptedtext=="}
    original, restored = _round_trip(client, env, "passwords", "passwords", doc)
    assert restored["password"] == "gAAAAABencryptedtext==" and restored == original


def test_secrets_never_reach_a_generic_workbook(client, env):
    raw = env[1]
    run(raw.whatsapp_hub_contacts.insert_one({"id": "w1", "company_id": T, "name": "Priya", "phone": "9999999999",
                                              "api_key": "sk-live-123", "session_token": "tok", "nested": {"client_secret": "s3", "ok": 1}}))
    body = _export(client, env, "whatsapp_hub_contacts")
    wb = load_workbook(io.BytesIO(body))
    text = json.dumps([[c for c in row] for ws in wb.worksheets for row in ws.iter_rows(values_only=True)], default=str)
    assert "sk-live-123" not in text and "s3" not in text.replace("s30", "") and "tok" not in text.replace("token", "")
    assert "Priya" in text and "9999999999" in text


def test_ledger_data_is_export_only_with_links_kept(client, env):
    raw = env[1]
    run(raw.journal_entries.insert_one({"id": "je-1", "company_id": T, "voucher_no": "JV-1", "narration": "x", "posting_id": "p-9"}))
    run(raw.journal_lines.insert_one({"id": "jl-1", "company_id": T, "journal_id": "je-1", "account_id": "a1", "debit": 100.0, "credit": 0}))
    body = _export(client, env, "journal_entries", ["je-1"])
    wb = load_workbook(io.BytesIO(body))
    text = json.dumps([list(r) for ws in wb.worksheets if ws.title != "_records" for r in ws.iter_rows(values_only=True)], default=str)
    assert "posting_id" in text and "journal_id" in text and "p-9" in text and "JV-1" in text
    r = client.post("/api/data-export/import", headers=_admin(env), files={"file": ("x.xlsx", body)}, data={"company_map": "{}"})
    assert r.status_code == 400 and "export-only" in r.json()["detail"]
    assert client.post("/api/data-export/import/preview", headers=_admin(env), files={"file": ("x.xlsx", body)}).status_code == 400


def test_credentials_and_sessions_cannot_be_exported_or_imported(client, env):
    for key in ("users", "aiweave_provider_accounts", "gst_gsp_sessions", "desktop_screenshots", "not_a_collection", "../etc"):
        r = client.post(f"/api/data-export/{key}/export", headers=_admin(env), json={})
        assert r.status_code in (404, 422), (key, r.status_code)


def test_staff_cannot_export_or_import_administrator_data(client, env):
    H = headers(env[2], f"{T}-viewer")
    assert client.post("/api/data-export/stock_items/export", headers=H, json={}).status_code == 403
    body = _export(client, env, "stock_items")
    assert client.post("/api/data-export/import", headers=H, files={"file": ("x.xlsx", body)}, data={"company_map": "{}"}).status_code == 403


def test_other_licensee_records_are_never_exported(client, env):
    raw = env[1]
    run(raw.leases.insert_one({"id": "ls-mine", "company_id": T, "name": "mine"}))
    run(raw.leases.insert_one({"id": "ls-other", "company_id": "someone-else", "name": "theirs"}))
    wb = load_workbook(io.BytesIO(_export(client, env, "leases")))
    text = json.dumps([list(r) for r in wb.worksheets[0].iter_rows(values_only=True)], default=str)
    assert "mine" in text and "theirs" not in text
