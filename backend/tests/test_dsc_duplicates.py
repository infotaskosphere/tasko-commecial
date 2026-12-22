"""A DSC already in the register is not added again (the same token added twice from "Add DSC")."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "co-dsc-dup"


@pytest.fixture(scope="module")
def env():
    with swapped_database("dsc_duplicates") as e:
        seed_company(e[1], CO, "DSC Dup Firm")
        mods = ["records", "taskosphere", "clientsync"]
        run(e[1].commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env):
    return headers(env[2], f"{CO}-admin")


def body(**kw):
    b = {"holder_name": "SONALI MANTHAN DESAI", "dsc_type": "Class 3", "associated_with": "MS ADVISORY SERVICES LLP",
         "issue_date": "2025-10-15T18:30:00.000Z", "expiry_date": "2027-10-15T18:30:00.000Z"}
    b.update(kw)
    return b


def test_the_same_dsc_is_not_added_twice_unless_asked(api, env):
    first = api.post("/api/dsc", json=body(), headers=H(env))
    assert first.status_code == 200, first.text
    # the screenshot case: other spacing / case, "class 3", a shorter firm name, the same expiry day
    again = api.post("/api/dsc", json=body(holder_name="Sonali  Manthan Desai", dsc_type="class 3", associated_with="MS ADVISORY SERVICE",
                                           expiry_date="2027-10-16"), headers=H(env))
    assert again.status_code == 409 and "already in the register" in again.json()["detail"]
    assert "16 Oct 2027" in again.json()["detail"]
    # "Mrs." in front is still the same person
    assert api.post("/api/dsc", json=body(holder_name="Mrs. Sonali Manthan Desai"), headers=H(env)).status_code == 409
    # a renewed DSC (new expiry) is a different certificate
    assert api.post("/api/dsc", json=body(expiry_date="2029-10-15T18:30:00.000Z"), headers=H(env)).status_code == 200
    # the person can still add it on purpose
    forced = api.post("/api/dsc", json=body(), params={"allow_duplicate": "true"}, headers=H(env))
    assert forced.status_code == 200


def test_serial_numbers_decide_when_both_are_known(api, env):
    a = api.post("/api/dsc", json=body(holder_name="RITA GOSWAMI", serial_number="00 1A2B 3C"), headers=H(env))
    assert a.status_code == 200
    # the same serial, written differently: a duplicate even with another name
    assert api.post("/api/dsc", json=body(holder_name="R GOSWAMI", serial_number="1a2b3c"), headers=H(env)).status_code == 409
    # another token of the same person with the same expiry (a different serial): allowed
    assert api.post("/api/dsc", json=body(holder_name="RITA GOSWAMI", serial_number="9F9F"), headers=H(env)).status_code == 200


def test_editing_a_dsc_is_not_blocked_by_an_old_duplicate(api, env):
    rows = api.get("/api/dsc", params={"search": "SONALI"}, headers=H(env)).json()
    rows = rows.get("data", rows) if isinstance(rows, dict) else rows
    one = next(r for r in rows if str(r.get("expiry_date", "")).startswith("2027"))
    edit = {k: one.get(k) for k in ("holder_name", "dsc_type", "associated_with", "issue_date", "expiry_date", "serial_number")}
    edit["notes"] = "Kept in drawer 2"
    assert api.put(f"/api/dsc/{one['id']}", json=edit, headers=H(env)).status_code == 200
    # but changing one into a copy of another is stopped
    renewed = next(r for r in rows if str(r.get("expiry_date", "")).startswith("2029"))
    clash = dict(edit, expiry_date=one["expiry_date"])
    assert api.put(f"/api/dsc/{renewed['id']}", json=clash, headers=H(env)).status_code == 409
