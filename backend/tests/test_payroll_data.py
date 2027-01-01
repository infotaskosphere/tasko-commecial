"""Payroll details are kept with the firm's records: the same on every computer, never mixed between firms, sensitive
numbers encrypted, and a newer save by someone else is never overwritten."""
import json

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

URL = "/api/payroll/data"
RAVI = {"code": "E1", "pan": "abcde1234f", "aadhaar": "111122223333", "monthlyTds": "500", "junk": "x",
        "structure": {"basic": "18000", "hra": 12000, "other": 5}, "pf": {"uan": "100000000001"},
        "bank": {"accountNumber": "000123456789", "ifsc": "samp0000001"}}


@pytest.fixture()
def env():
    with swapped_database("payroll_data") as e:
        for co, gstin in (("f1", "24AAACT2882H1Z7"), ("f2", "")):
            seed_company(e[1], co, co, gstin)
            run(e[1].commercial_licenses.update_one({"customer_id": co}, {"$set": {
                "modules": ["people_matrix"], "licensed_modules": ["people_matrix"]}}))
        yield e


def call(env, who, method, path="", body=None):
    api = TestClient(env[0], raise_server_exceptions=False)
    return api.request(method, URL + path, json=body, headers=headers(env[2], who))


def month(staff, status="draft", base=None, net=100):
    return {"month": 12, "year": 2026, "status": status, "inputs": {s: {"lopDays": 1} for s in staff}, "base": base,
            "lines": [{"employeeId": s, "netPay": net} for s in staff], "summary": {"net": net}}


def test_saved_details_come_back_for_the_firm_only_and_secrets_are_encrypted(env):
    saved = call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": RAVI})
    assert saved.status_code == 200, saved.text
    seen = call(env, "f1-admin", "GET").json()
    person = seen["people"]["f1-viewer"]
    assert person["pan"] == "ABCDE1234F" and person["bank"]["accountNumber"] == "000123456789" and person["monthlyTds"] == 500
    assert person["structure"]["basic"] == 18000 and "other" not in person["structure"] and "junk" not in person
    assert seen["companyState"]["code"] == "24"
    raw = json.dumps(run(env[1].payroll_people.find_one({"user_id": "f1-viewer"})), default=str)
    assert "ABCDE1234F" not in raw and "111122223333" not in raw and "000123456789" not in raw
    other = call(env, "f2-admin", "GET").json()
    assert other["people"] == {} and other["companyState"]["code"] == ""
    assert call(env, "f2-admin", "PUT", "/people/f1-viewer", {"data": RAVI}).status_code == 404


def test_an_older_copy_never_overwrites_a_newer_save(env):
    first = call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": RAVI}).json()["updatedAt"]
    assert call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": RAVI}).status_code == 409
    assert call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": RAVI, "base": first}).status_code == 200
    one = call(env, "f1-admin", "PUT", "/settings", {"data": {"pt": {"state": "GJ"}}}).json()["updatedAt"]
    assert call(env, "f1-admin", "PUT", "/settings", {"data": {}}).status_code == 409
    assert call(env, "f1-admin", "PUT", "/settings", {"data": {"pt": {"state": "KA"}}, "base": one}).status_code == 200
    assert call(env, "f1-admin", "GET").json()["settings"] == {"pt": {"state": "KA"}}
    done = call(env, "f1-admin", "PUT", "/runs", month(["f1-viewer"], "finalised")).json()
    stale = call(env, "f1-admin", "PUT", "/runs", month(["f1-viewer"], "draft", None, 5))
    assert stale.status_code == 409 and "kept" in stale.json()["detail"]
    assert call(env, "f1-admin", "PUT", "/runs", month(["f1-viewer"], "draft", done["updatedAt"])).status_code == 200
    assert len(call(env, "f1-admin", "GET").json()["runs"]) == 1


def test_details_left_in_a_browser_fill_gaps_and_another_firms_are_not_taken(env):
    call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": {**RAVI, "code": "SERVER"}})
    got = call(env, "f1-admin", "POST", "/import", {
        "people": {"f1-viewer": {**RAVI, "code": "OLD"}, "f1-admin": RAVI, "f2-admin": RAVI},
        "runs": [month(["f1-viewer"]), {**month(["f2-admin"]), "month": 11}], "settings": {"pt": {"state": "GJ"}}}).json()
    assert sorted(got["people"]) == ["f1-admin", "f1-viewer"] and got["runs"] == ["2026-12"] and got["unknown"] == 2
    seen = call(env, "f1-admin", "GET").json()
    assert seen["people"]["f1-viewer"]["code"] == "SERVER" and set(seen["people"]) == {"f1-admin", "f1-viewer"}
    assert [r["month"] for r in seen["runs"]] == [12] and seen["settings"]["pt"]["state"] == "GJ"
    call(env, "f1-admin", "POST", "/import", {"people": {"f1-viewer": {**RAVI, "code": "NEW"}}, "replace": True})
    assert call(env, "f1-admin", "GET").json()["people"]["f1-viewer"]["code"] == "NEW"
    nobody = call(env, "f2-admin", "POST", "/import", {"people": {"f1-viewer": RAVI}, "settings": {"pt": {}}}).json()
    assert nobody["people"] == [] and nobody["settings"] is False


def test_staff_see_only_what_they_are_allowed(env):
    call(env, "f1-admin", "PUT", "/people/f1-viewer", {"data": RAVI})
    call(env, "f1-admin", "PUT", "/people/f1-admin", {"data": RAVI})
    call(env, "f1-admin", "PUT", "/runs", month(["f1-viewer", "f1-admin"], "finalised"))

    def allow(**perms):
        run(env[1].users.update_one({"id": "f1-viewer"}, {"$set": {"permissions": perms}}))
        return call(env, "f1-viewer", "GET")

    assert allow(can_view_payroll=False).status_code == 403
    seen = allow(can_access_people_matrix=True, can_view_payroll=True, can_manage_payroll=False)
    assert seen.status_code == 200, seen.text
    assert set(seen.json()["people"]) == {"f1-viewer"}
    assert [x["employeeId"] for x in seen.json()["runs"][0]["lines"]] == ["f1-viewer"] and "summary" not in seen.json()["runs"][0]
    assert call(env, "f1-viewer", "PUT", "/people/f1-viewer", {"data": RAVI}).status_code == 403
    every = allow(can_access_people_matrix=True, can_view_payroll=True, can_manage_payroll=True)
    assert set(every.json()["people"]) == {"f1-viewer", "f1-admin"}
