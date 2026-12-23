"""The token password given when a DSC is added is also kept in the Password Vault (one entry per DSC)."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "co-dsc-vault"


@pytest.fixture(scope="module")
def env():
    with swapped_database("dsc_vault") as e:
        seed_company(e[1], CO, "DSC Vault Firm")
        mods = ["records", "taskosphere", "clientsync"]
        run(e[1].commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        yield e


def test_password_goes_to_the_vault_and_follows_changes(env):
    api = TestClient(env[0], raise_server_exceptions=False)
    h = headers(env[2], f"{CO}-admin")
    body = {"holder_name": "RITA MANISH GOSWAMI", "associated_with": "MS ADVISORY", "dsc_password": "tok-1234",
            "serial_number": "772E41", "issue_date": "2026-11-04", "expiry_date": "2028-11-04"}
    made = api.post("/api/dsc", json=body, headers=h)
    assert made.status_code == 200, made.text

    def entries():
        r = api.get("/api/passwords", headers=h)
        assert r.status_code == 200, r.text
        return [e for e in r.json() if "DSC" in e["tags"]]

    [entry] = entries()
    assert entry["portal_name"] == "DSC token - RITA MANISH GOSWAMI" and entry["has_password"]
    assert api.get(f"/api/passwords/{entry['id']}/reveal", headers=h).json()["password"] == "tok-1234"

    changed = api.put(f"/api/dsc/{made.json()['id']}", json={**body, "dsc_password": "tok-9999"}, headers=h)
    assert changed.status_code == 200, changed.text
    [same] = entries()
    assert same["id"] == entry["id"]
    assert api.get(f"/api/passwords/{entry['id']}/reveal", headers=h).json()["password"] == "tok-9999"
