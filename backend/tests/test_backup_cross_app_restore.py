"""A backup made by Final-Taskosphere-3 restores into a commercial licensee with
every record unchanged, every billing company kept, and encrypted secrets
readable; a commercial backup of a licensee with two companies round-trips too.

fixtures/final_taskosphere3_backup.onenexa was produced by Final-Taskosphere-3's
own backup code from fixtures/final_taskosphere3_backup_seed.py (password
"Backup#Pass1"), with its vault/mailbox secrets encrypted under FT3's key.
"""
import importlib.util
import json
import os
from datetime import datetime

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

HERE = os.path.dirname(__file__)
FIXTURE = os.path.join(HERE, "fixtures", "final_taskosphere3_backup.onenexa")
_spec = importlib.util.spec_from_file_location("ft3_seed", os.path.join(HERE, "fixtures", "final_taskosphere3_backup_seed.py"))
seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed)

ALL_MODULES = ["taskosphere", "records", "proposals", "finix", "people_matrix", "compliance",
               "automation", "analytics", "roc_sphere", "trademark_sphere", "engagex"]


def _norm(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None).isoformat()
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if k != "_id"}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


def _remap(v, mapping):
    if isinstance(v, str):
        return mapping.get(v, v)
    if isinstance(v, dict):
        return {k: _remap(x, mapping) for k, x in v.items()}
    if isinstance(v, list):
        return [_remap(x, mapping) for x in v]
    return v


def _diff(want, got, path=""):
    out = []
    if isinstance(want, dict) and isinstance(got, dict):
        for k in want:
            if k not in got:
                out.append(f"{path}.{k} lost")
            else:
                out += _diff(want[k], got[k], f"{path}.{k}")
    elif isinstance(want, list) and isinstance(got, list) and len(want) == len(got):
        for i, (a, b) in enumerate(zip(want, got)):
            out += _diff(a, b, f"{path}[{i}]")
    elif want != got:
        out.append(f"{path}: {json.dumps(want, default=str)[:60]} -> {json.dumps(got, default=str)[:60]}")
    return out


def _licensee(raw, co):
    seed_company(raw, co, name=f"{co} before restore")
    run(raw.commercial_licenses.update_one({"id": f"lic-{co}"}, {"$set": {"modules": ALL_MODULES, "licensed_modules": ALL_MODULES}}))


@pytest.fixture()
def env():
    with swapped_database("cross_app_restore") as e:
        from backend import backup_restore as br
        raw = e[1]
        original = br.client
        br.client = type("C", (), {"__getitem__": lambda self, n: raw})()
        try:
            yield e
        finally:
            br.client = original


def _restore(client, dep, admin, path, password):
    with open(path, "rb") as fh:
        r = client.post("/api/app-backup/restore", headers=headers(dep, admin),
                        files={"backup": (os.path.basename(path), fh, "application/octet-stream")},
                        data={"password": password, "confirmation": "RESTORE"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("fixture", [FIXTURE, FIXTURE.replace(".onenexa", ".onx")], ids=["onenexa", "onx"])
def test_final_taskosphere3_backup_restores_unchanged(env, fixture):
    app, raw, dep = env
    T = "co-tenant"
    _licensee(raw, T)
    client = TestClient(app, raise_server_exceptions=False)
    result = _restore(client, dep, f"{T}-admin", fixture, "Backup#Pass1")

    assert set(result["restored_company_ids"]) == {T, seed.CO_B}
    assert result["secrets_reencrypted"] == 2 and result["secrets_unreadable"] == 0

    from backend import email_integration as em
    from backend import passwords as pw
    mapping = {seed.CO_A: T, seed.ADMIN: f"{T}-admin"}
    problems = []
    for name, rows in seed.docs().items():
        for src in rows:
            got = run(raw[name].find_one({"id": mapping.get(src["id"], src["id"])}))
            if got is None:
                problems.append(f"{name}/{src['id']} missing")
                continue
            want = _remap(_norm(src), mapping)
            if name == "users" and src["id"] == seed.ADMIN:
                for k in ("password", "email", "full_name", "role"):
                    want.pop(k, None)  # the restoring admin keeps their own login
            for (col, rid, field), plain in seed.PLAINTEXT_SECRETS.items():
                if col == name and rid == src["id"]:
                    want.pop(field)
                    decrypt = pw._decrypt if col == "passwords" else (lambda c: em._fernet.decrypt(c.encode()).decode())
                    assert decrypt(got[field]) == plain, f"{col}.{field} unreadable"
            problems += [f"{name}/{src['id']}{d}" for d in _diff(want, _norm(got))]
    assert problems == []

    # Visible through the app: both companies, each with its own invoice and client.
    H = headers(dep, f"{T}-admin")
    assert sorted(c["name"] for c in client.get("/api/companies", headers=H).json()) == ["Alpha & Co", "Beta Legal LLP"]
    listed = client.get("/api/invoices?page_size=50", headers=H).json()
    listed = listed.get("invoices") or listed.get("items") or listed.get("data") if isinstance(listed, dict) else listed
    assert sorted((i["invoice_no"], i["company_id"]) for i in listed) == [("ALP/26-27/001", T), ("BLL/26-27/001", seed.CO_B)]
    assert client.get("/api/passwords/pw-1/reveal", headers=H).json()["password"] == "GstPortal@2026!"


def test_commercial_backup_keeps_every_company(env, tmp_path):
    app, raw, dep = env
    from backend import backup_restore as br
    from backend import passwords as pw
    from backend.models import User

    src, dst = "co-src", "co-dst"
    _licensee(raw, src)
    _licensee(raw, dst)
    extra = "co-src-second"
    run(raw.companies.insert_one({"id": extra, "name": "Second Legal Co", "gstin": "29AAACS1234Q1Z5",
                                  "commercial_customer_id": src, "license_id": f"lic-{src}"}))
    run(raw.invoices.insert_many([
        {"id": "s-inv-1", "invoice_no": "S/001", "company_id": src, "grand_total": 1180.0,
         "items": [{"description": "Audit", "hsn_sac": "998221", "gst_rate": 18.0, "quantity": 1, "unit_price": 1000.0}]},
        {"id": "s-inv-2", "invoice_no": "S2/001", "company_id": extra, "grand_total": 2360.0,
         "items": [{"description": "ROC filing", "hsn_sac": "998222", "gst_rate": 18.0, "quantity": 2, "unit_price": 1000.0}]},
    ]))
    run(raw.passwords.insert_one({"id": "s-pw", "portal_name": "MCA", "company_id": extra,
                                  "password_encrypted": pw._encrypt("Mca#2026")}))

    # staff + attendance: the source licensee keeps them, so ids collide on restore
    run(raw.users.insert_one({"id": "src-staff", "email": "staff@src.test", "full_name": "Src Staff", "role": "staff",
                              "company_id": src, "license_id": f"lic-{src}", "commercial_customer_id": src}))
    run(raw.attendance.create_index([("user_id", 1), ("date", 1)], unique=True))
    run(raw.attendance.insert_one({"id": "s-att", "user_id": "src-staff", "date": "2026-11-02", "status": "present", "company_id": src}))
    run(raw.tasks.insert_one({"id": "s-task", "title": "File return", "assigned_to": "src-staff", "client_id": "s-cl", "company_id": src}))
    run(raw.clients.insert_one({"id": "s-cl", "company_name": "Src Client", "company_id": src}))
    dst_email = run(raw.users.find_one({"id": f"{dst}-admin"}))["email"]
    run(raw.journal_entries.create_index([("idempotency_key", 1)], unique=True, sparse=True))
    run(raw.journal_entries.insert_one({"id": "s-ob", "idempotency_key": f"ob_{src}_2026-27", "source": "opening_balance", "company_id": src}))
    user_doc = run(raw.users.find_one({"id": f"{src}-admin"}, {"_id": 0}))
    admin = User(**{k: v for k, v in user_doc.items() if k in User.model_fields})
    out, manifest = run(br._build_archive(admin, "Pass#123", None, None))
    assert manifest["source_company_ids"] == [src, extra]
    path = tmp_path / "commercial.onenexa"
    path.write_bytes(open(out, "rb").read())

    client = TestClient(app, raise_server_exceptions=False)
    result = _restore(client, dep, f"{dst}-admin", str(path), "Pass#123")
    assert result["secrets_reencrypted"] == 1
    # The second company belongs to another licensee, so it is copied under a new id.
    second_id = next(cid for cid in result["restored_company_ids"] if cid != dst)
    assert second_id != extra
    second = run(raw.companies.find_one({"id": second_id}))
    assert second["name"] == "Second Legal Co" and second["commercial_customer_id"] == dst
    copied = {d["invoice_no"]: d for d in run(raw.invoices.find({"company_id": {"$in": [dst, second_id]}}).to_list(10))}
    assert copied["S/001"]["company_id"] == dst
    assert copied["S2/001"]["company_id"] == second_id
    assert copied["S2/001"]["items"][0]["hsn_sac"] == "998222"
    # Staff come across as the destination's own users; links stay consistent.
    dst_users = {u["id"] for u in run(raw.users.find({"company_id": dst}).to_list(50))}
    att = run(raw.attendance.find_one({"company_id": dst, "date": "2026-11-02"}))
    task = run(raw.tasks.find_one({"company_id": dst, "title": "File return"}))
    client_ = run(raw.clients.find_one({"company_id": dst, "company_name": "Src Client"}))
    assert att["user_id"] in dst_users and att["user_id"] != "src-staff"
    assert task["assigned_to"] == att["user_id"] and task["client_id"] == client_["id"]
    # Ids inside posting keys follow the record (no clash, and no double posting later).
    assert run(raw.journal_entries.find_one({"company_id": dst, "source": "opening_balance"}))["idempotency_key"] == f"ob_{dst}_2026-27"
    assert result.get("skipped_duplicate_records") == {}
    # The restoring administrator keeps the email they sign in with.
    assert run(raw.users.find_one({"id": f"{dst}-admin"}))["email"] == dst_email
    # The source licensee's own records are untouched.
    assert run(raw.invoices.find_one({"id": "s-inv-2", "company_id": extra})) is not None
    assert run(raw.companies.find_one({"id": extra}))["commercial_customer_id"] == src
