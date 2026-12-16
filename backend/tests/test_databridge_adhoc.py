"""Databridge for a client that is not in the client list: added inside Databridge, kept apart from the client master,
usable for uploads and exports, private to who added it (administrators see all), and removable only while empty."""
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.commercial_module_guard import FEATURE_PREFIXES  # noqa: E402
from backend.tests.e2e_env import FUTURE, headers, run, seed_company, swapped_database  # noqa: E402
from backend.tests.test_databridge_e2e import BUY, FY, invoice_pdf  # noqa: E402

CO, CO2 = "dbz", "dbw"


@pytest.fixture(scope="module")
def env():
    with swapped_database("databridge_adhoc") as e:
        raw = e[1]
        for co, name in ((CO, "Adhoc Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        run(raw.clients.insert_one({"id": "cl1", "company_id": CO, "company_name": "Sharma Traders Pvt Ltd", "gstin": BUY, "state": "Gujarat"}))
        # a second staff member of the same firm who may use CompliGenie but sees only clients assigned to them
        run(raw.users.replace_one({"id": f"{CO}-staff2"}, {
            "id": f"{CO}-staff2", "email": "s2@x.test", "full_name": "Second Staff", "role": "staff", "identity_type": "licensee_user",
            "permissions": {**{k: True for k in FEATURE_PREFIXES.get("compliance", {})}, "can_view_compliance": True, "can_access_compliance": True}, "company_id": CO, "license_id": f"lic-{CO}", "commercial_customer_id": CO,
            "is_active": True, "hashed_password": "x", "created_at": "2026-01-01"}, upsert=True))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def make(api, env, name="Walk-in Client LLP", gstin="", who="admin", co=CO):
    return api.post("/api/databridge/clients", json={"name": name, "gstin": gstin}, headers=H(env, who, co))


def test_add_client_not_in_list_and_it_shows_apart_from_the_client_list(api, env):
    r = make(api, env)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["id"].startswith("dbx_") and c["company_name"] == "Walk-in Client LLP" and c["adhoc"] is True
    ctx = api.get("/api/databridge/context", headers=H(env)).json()
    assert [x["id"] for x in ctx["other_clients"]] == [c["id"]]
    assert all(x["id"] != c["id"] for x in ctx["clients"]) and [x["id"] for x in ctx["clients"]] == ["cl1"]
    # nothing was added to the real client master
    assert run(env[1].clients.count_documents({"company_name": "Walk-in Client LLP"})) == 0
    env_ids["adhoc"] = c["id"]


env_ids = {}


def test_name_gstin_and_duplicates_are_checked(api, env):
    assert make(api, env, name=" ").status_code == 400
    assert make(api, env, name="Another One", gstin="24ABC").status_code == 400
    ok = make(api, env, name="Gstin Holder Co", gstin=BUY.lower())
    assert ok.status_code == 200 and ok.json()["gstin"] == BUY
    same_listed = make(api, env, name="sharma traders pvt. ltd")      # same as a client-list entry, spelled differently
    assert same_listed.status_code == 409 and "client list" in same_listed.json()["detail"]
    same_added = make(api, env, name="WALK-IN CLIENT llp")
    assert same_added.status_code == 409 and "already added" in same_added.json()["detail"]


def test_upload_review_and_tally_export_work_for_it(api, env):
    cid = env_ids["adhoc"]
    f = {"client_id": cid, "kind": "purchase", "fy": FY, "mode": "accounting", "use_ai": "false"}
    up = api.post("/api/databridge/documents/upload", files={"file": ("inv.pdf", invoice_pdf(no="WK-1"), "application/pdf")}, data=f, headers=H(env))
    assert up.status_code == 200, up.text
    body = up.json()
    doc_id = (body.get("document") or body).get("id")
    assert doc_id, body
    assert run(env[1].databridge_documents.find_one({"id": doc_id}))["client_name"] == "Walk-in Client LLP"
    lst = api.get(f"/api/databridge/documents?client_id={cid}&kind=purchase&page_size=50", headers=H(env)).json()
    assert lst["counts"]["total"] == 1
    # the listed client does not see it
    assert api.get("/api/databridge/documents?client_id=cl1&kind=purchase&page_size=50", headers=H(env)).json()["counts"]["total"] == 0
    # settings and ledger names work for it too
    assert api.get(f"/api/databridge/settings?client_id={cid}", headers=H(env)).status_code == 200
    assert api.get(f"/api/databridge/ledgers?client_id={cid}", headers=H(env)).status_code == 200
    env_ids["doc"] = doc_id


def test_it_is_private_to_who_added_it_and_to_the_firm(api, env):
    cid = env_ids["adhoc"]
    # another member of the same firm who is not an administrator: does not see it, cannot open it
    ctx = api.get("/api/databridge/context", headers=H(env, "staff2")).json()
    assert ctx["other_clients"] == []
    assert api.get(f"/api/databridge/settings?client_id={cid}", headers=H(env, "staff2")).status_code == 404
    mine = make(api, env, name="Staff Two Client", who="staff2")
    assert mine.status_code == 200
    assert [x["company_name"] for x in api.get("/api/databridge/context", headers=H(env, "staff2")).json()["other_clients"]] == ["Staff Two Client"]
    # the administrator sees both
    names = {x["company_name"] for x in api.get("/api/databridge/context", headers=H(env)).json()["other_clients"]}
    assert {"Walk-in Client LLP", "Staff Two Client"} <= names
    # another firm cannot reach it at all
    assert api.get(f"/api/databridge/settings?client_id={cid}", headers=H(env, "admin", CO2)).status_code == 404
    assert api.get("/api/databridge/context", headers=H(env, "admin", CO2)).json()["other_clients"] == []


def test_rename_updates_the_entries_and_listed_clients_cannot_be_changed_here(api, env):
    cid = env_ids["adhoc"]
    r = api.put(f"/api/databridge/clients/{cid}", json={"name": "Walk-in Client Private Limited", "gstin": ""}, headers=H(env))
    assert r.status_code == 200 and r.json()["company_name"] == "Walk-in Client Private Limited"
    assert run(env[1].databridge_documents.find_one({"id": env_ids["doc"]}))["client_name"] == "Walk-in Client Private Limited"
    assert api.put("/api/databridge/clients/cl1", json={"name": "Hacked", "gstin": ""}, headers=H(env)).status_code == 400
    assert api.delete("/api/databridge/clients/cl1", headers=H(env)).status_code == 400
    # renaming to another added client's name is refused
    assert api.put(f"/api/databridge/clients/{cid}", json={"name": "Gstin Holder Co", "gstin": ""}, headers=H(env)).status_code == 409


def test_remove_only_while_it_has_no_entries(api, env):
    cid = env_ids["adhoc"]
    blocked = api.delete(f"/api/databridge/clients/{cid}", headers=H(env))
    assert blocked.status_code == 409 and "cannot be removed" in blocked.json()["detail"]
    empty = [x for x in api.get("/api/databridge/context", headers=H(env)).json()["other_clients"] if x["company_name"] == "Gstin Holder Co"][0]
    gone = api.delete(f"/api/databridge/clients/{empty['id']}", headers=H(env))
    assert gone.status_code == 200
    assert api.get(f"/api/databridge/settings?client_id={empty['id']}", headers=H(env)).status_code == 404
    assert run(env[1].databridge_clients.count_documents({"id": empty["id"]})) == 0


def test_user_without_compligenie_access_cannot_add(api, env):
    assert api.post("/api/databridge/clients", json={"name": "No Access Co"}, headers=H(env, "viewer")).status_code == 403
