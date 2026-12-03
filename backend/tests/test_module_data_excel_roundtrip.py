"""Full module Excel export/import (backend/module_data_excel.py).

fixtures/ft3_module_exports/*.xlsx were exported by Final-Taskosphere-3 from
fixtures/final_taskosphere3_backup_seed.py. Every record must import into a
commercial licensee unchanged (apart from re-linked company / user ids), a
re-import must add nothing, edits made in Excel must win, and a commercial
export must import back.
"""
import importlib.util
import io
import json
import os
from datetime import datetime

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend.module_data_excel import MODULES  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

HERE = os.path.dirname(__file__)
FIXTURES = os.path.join(HERE, "fixtures", "ft3_module_exports")
_spec = importlib.util.spec_from_file_location("ft3_seed", os.path.join(HERE, "fixtures", "final_taskosphere3_backup_seed.py"))
seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed)

T, BETA, RIYA = "co-mx", "co-mx-beta", "co-mx-riya"
ALL_MODULES = ["taskosphere", "records", "proposals", "finix", "people_matrix", "compliance",
               "automation", "analytics", "roc_sphere", "trademark_sphere"]
# Expected re-linking: Alpha -> chosen company, Beta -> same-named company,
# Riya -> same-email user, the FT3 owner (no such email here) -> importer.
MAPPING = {seed.CO_A: T, seed.CO_B: BETA, seed.STAFF: RIYA, seed.ADMIN: f"{T}-admin"}


def _norm(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None).isoformat()
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if k != "_id"}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


def _remap(v):
    if isinstance(v, str):
        return MAPPING.get(v, v)
    if isinstance(v, dict):
        return {k: _remap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_remap(x) for x in v]
    return v


def _diff(want, got, path=""):
    out = []
    if isinstance(want, dict) and isinstance(got, dict):
        for k in want:
            out += [f"{path}.{k} lost"] if k not in got else _diff(want[k], got[k], f"{path}.{k}")
    elif isinstance(want, list) and isinstance(got, list) and len(want) == len(got):
        for i, (a, b) in enumerate(zip(want, got)):
            out += _diff(a, b, f"{path}[{i}]")
    elif want != got or type(want) is not type(got):
        out.append(f"{path}: {want!r} -> {got!r}")
    return out


@pytest.fixture(scope="module")
def env():
    with swapped_database("module_excel") as e:
        raw = e[1]
        seed_company(raw, T, name="Alpha Firm")
        run(raw.commercial_licenses.update_one({"id": f"lic-{T}"}, {"$set": {"modules": ALL_MODULES, "licensed_modules": ALL_MODULES}}))
        run(raw.companies.insert_one({"id": BETA, "name": "Beta Legal LLP", "gstin": "27AABFB9876C1Z5",
                                      "commercial_customer_id": T, "license_id": f"lic-{T}"}))
        run(raw.users.insert_one({"id": RIYA, "email": "Staff@FT3.example", "full_name": "Riya", "role": "staff",
                                  "company_id": T, "license_id": f"lic-{T}", "commercial_customer_id": T, "is_active": True}))
        yield e


@pytest.fixture(scope="module")
def client(env):
    return TestClient(env[0], raise_server_exceptions=False)


def _import(client, env, body, company_map=None):
    H = headers(env[2], f"{T}-admin")
    preview = client.post("/api/data-export/import/preview", headers=H, files={"file": ("x.xlsx", body)})
    assert preview.status_code == 200, preview.text
    r = client.post("/api/data-export/import", headers=H, files={"file": ("x.xlsx", body)},
                    data={"company_map": json.dumps(company_map or {})})
    assert r.status_code == 200, r.text
    return preview.json(), r.json()


@pytest.mark.parametrize("key", list(MODULES))
def test_final_taskosphere3_module_export_imports_unchanged(client, env, key):
    raw = env[1]
    body = open(os.path.join(FIXTURES, f"ft3_{key}.xlsx"), "rb").read()
    preview, result = _import(client, env, body, {"Alpha & Co": T})
    assert result["errors"] == [] and result["imported"] == preview["new"] > 0
    collection = MODULES[key]["collection"]
    problems = []
    for src in seed.docs()[collection]:
        got = run(raw[collection].find_one({"id": src["id"]}))
        assert got is not None, f"{key}/{src['id']} missing"
        problems += [f"{src['id']}{d}" for d in _diff(_remap(_norm(src)), _norm(got))]
    for rel_field, (rel_coll, _fk) in (MODULES[key].get("related") or {}).items():
        for src in seed.docs().get(rel_coll, []):
            got = run(raw[rel_coll].find_one({"id": src["id"]}))
            assert got is not None, f"{rel_coll}/{src['id']} missing"
            problems += [f"{rel_coll}/{src['id']}{d}" for d in _diff(_remap(_norm(src)), _norm(got))]
    assert problems == []
    # Importing the same file again adds nothing.
    _, again = _import(client, env, body, {"Alpha & Co": T})
    assert again["imported"] == 0 and again["skipped_duplicates"] == preview["records"]


def test_edits_in_excel_win_and_untouched_values_stay_exact(client, env):
    raw = env[1]
    wb = load_workbook(os.path.join(FIXTURES, "ft3_clients.xlsx"))
    ws = wb["Clients"]
    col = {c.value: c.column for c in ws[1]}
    ws.append([None] * ws.max_column)
    r = ws.max_row
    ws.cell(row=r, column=col["company_name"]).value = "Kapoor Traders"
    ws.cell(row=r, column=col["gstin"]).value = "24AAPCK7777Q1Z3"
    ws.cell(row=r, column=col["services"]).value = "GST, TDS"
    for c in range(1, ws.max_column + 1):  # drop both FT3 clients (already imported above)
        ws.cell(row=2, column=c).value = ws.cell(row=3, column=c).value = None
    out = io.BytesIO()
    wb.save(out)
    _, result = _import(client, env, out.getvalue())
    assert result["imported"] == 1
    new = run(raw.clients.find_one({"company_name": "Kapoor Traders"}))
    assert new["services"] == ["GST", "TDS"] and new["gstin"] == "24AAPCK7777Q1Z3" and new["id"]
    assert new["company_id"] == T


def test_commercial_export_round_trips(client, env):
    raw = env[1]
    H = headers(env[2], f"{T}-admin")
    r = client.post("/api/data-export/clients/export", headers=H, json={"ids": ["cl-1"]})
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert {"Clients", "Contact Persons", "DSC Details", "Assignments", "People", "Info"} <= set(wb.sheetnames)
    assert wb["_records"].sheet_state == "veryHidden"
    original = _norm(run(raw.clients.find_one({"id": "cl-1"})))
    run(raw.clients.delete_one({"id": "cl-1"}))
    _, result = _import(client, env, r.content)
    assert result["imported"] == 1
    restored = _norm(run(raw.clients.find_one({"id": "cl-1"})))
    restored.pop("imported_at"), original.pop("imported_at")
    assert restored == original
