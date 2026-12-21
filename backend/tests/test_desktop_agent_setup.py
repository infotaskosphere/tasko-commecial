"""Desktop app first run: sign in on the desktop, the window for each role (Super Admin / Admin / User), the drive rule
(an Admin is offered the drive only while no Super Admin has shared one), the details, and the browser's pop-up."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "dsu"
PASS = "Desk@top123"


@pytest.fixture(scope="module")
def env():
    with swapped_database("desktop_setup") as e:
        from backend.server_modules.routes.auth_routes import get_password_hash

        raw = e[1]
        seed_company(raw, CO, "Setup Firm")
        mods = ["finix", "records", "taskosphere", "documents"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        h = get_password_hash(PASS)
        for uid in (f"{CO}-admin", f"{CO}-viewer"):
            run(raw.users.update_one({"id": uid}, {"$set": {"password": h, "status": "active"}}))
        admin2 = dict(run(raw.users.find_one({"id": f"{CO}-admin"}, {"_id": 0})))
        admin2.update({"id": f"{CO}-admin2", "email": f"admin2@{CO}.test", "full_name": "Second Admin", "identity_type": "licensee_user"})
        run(raw.users.insert_one(admin2))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def signin(api, email, password=PASS, agent="agent-setup-01", **extra):
    return api.post("/api/desktop/signin", json={"email": email, "password": password, "agent_id": agent,
                                                 "machine_name": "OFFICE-PC-1", "agent_version": "4.5.0", "os_user": "x", **extra})


def test_wrong_password_is_refused_and_no_browser_session_is_touched(api, env):
    r = signin(api, f"{CO}-viewer@{CO}.test", "nope")
    assert r.status_code == 401 and "not correct" in r.json()["detail"]
    browser = headers(env[2], f"{CO}-viewer")
    before = api.get("/api/desktop/gate", headers=browser)
    assert before.status_code == 200 and before.json()["required"] is True and before.json()["connected"] is False
    ok = signin(api, f"{CO}-viewer@{CO}.test")
    assert ok.status_code == 200, ok.text
    assert ok.json()["token"].startswith("tsa_") and ok.json()["role"] == "user"
    # the browser stays signed in, and its pop-up now sees the computer
    after = api.get("/api/desktop/gate", headers=browser)
    assert after.status_code == 200 and after.json()["connected"] is True and after.json()["machine_name"] == "OFFICE-PC-1"


def test_each_role_gets_its_window(api, env):
    sa = signin(api, f"{CO}-admin@{CO}.test", agent="agent-sa").json()
    ad = signin(api, f"admin2@{CO}.test", agent="agent-ad").json()
    us = signin(api, f"{CO}-viewer@{CO}.test", agent="agent-us").json()
    assert (sa["role"], ad["role"], us["role"]) == ("super_admin", "admin", "user")
    s = api.get("/api/desktop/setup", headers={"Authorization": f"Bearer {sa['token']}"}).json()
    a = api.get("/api/desktop/setup", headers={"Authorization": f"Bearer {ad['token']}"}).json()
    u = api.get("/api/desktop/setup", headers={"Authorization": f"Bearer {us['token']}"}).json()
    assert s["role_label"] == "Super Admin" and s["offer_drive"] and s["can_skip_drive"] and s["offer_details"]
    assert a["offer_drive"] is True and a["offer_details"] is True          # no Super Admin drive yet
    assert u["offer_drive"] is False and u["offer_details"] is False


def test_admin_is_not_offered_the_drive_once_the_super_admin_shared_one(api, env):
    run(env[1].depot_local_computers.insert_one({"agent_id": "agent-sa", "user_id": f"{CO}-admin", "user_name": "Super", "company_id": CO,
                                                 "machine_name": "OWNER-PC", "sharing": True, "owner_is_admin": True}))
    ad = signin(api, f"admin2@{CO}.test", agent="agent-ad2").json()
    a = api.get("/api/desktop/setup", headers={"Authorization": f"Bearer {ad['token']}"}).json()
    assert a["offer_drive"] is False and a["drive"]["shared_by_super_admin"] is True and a["drive"]["super_admin_computer"] == "OWNER-PC"
    sa = signin(api, f"{CO}-admin@{CO}.test", agent="agent-sa").json()
    s = api.get("/api/desktop/setup", headers={"Authorization": f"Bearer {sa['token']}"}).json()
    assert s["offer_drive"] is True and s["drive"]["shared_from_my_computer"] is True
    run(env[1].depot_local_computers.delete_many({}))


def test_details_are_saved_for_admins_only(api, env):
    sa = signin(api, f"{CO}-admin@{CO}.test", agent="agent-sa").json()
    hdr = {"Authorization": f"Bearer {sa['token']}"}
    assert api.post("/api/desktop/setup/details", headers=hdr, json={"phone": "12"}).status_code == 400
    r = api.post("/api/desktop/setup/details", headers=hdr, json={"phone": "98250 12345", "departments": ["GST", "Audit"], "dsc_held": ["Manthan Desai"]})
    assert r.status_code == 200, r.text
    s = api.get("/api/desktop/setup", headers=hdr).json()
    assert s["details"] == {"phone": "98250 12345", "departments": ["GST", "Audit"], "dsc_held": ["Manthan Desai"]}
    us = signin(api, f"{CO}-viewer@{CO}.test", agent="agent-us").json()
    assert api.post("/api/desktop/setup/details", headers={"Authorization": f"Bearer {us['token']}"}, json={"phone": "9825012345"}).status_code == 403


def test_the_pop_up_can_be_switched_off_or_a_person_exempted(api, env):
    admin, staff = headers(env[2], f"{CO}-admin"), headers(env[2], f"{CO}-viewer")
    assert api.put("/api/desktop/gate/settings", headers=staff, json={"required": False}).status_code == 403
    r = api.put("/api/desktop/gate/settings", headers=admin, json={"required": True, "exempt_user_ids": [f"{CO}-viewer"]})
    assert r.status_code == 200 and r.json()["exempt_user_ids"] == [f"{CO}-viewer"]
    g = api.get("/api/desktop/gate", headers=staff).json()
    assert g["required"] is False and g["exempt"] is True
    api.put("/api/desktop/gate/settings", headers=admin, json={"required": False, "exempt_user_ids": []})
    assert api.get("/api/desktop/gate", headers=staff).json()["required"] is False
    api.put("/api/desktop/gate/settings", headers=admin, json={"required": True, "exempt_user_ids": []})
    assert "can_skip_today" not in api.get("/api/desktop/gate", headers=admin).json()          # nobody can skip it


def test_device_credential_cannot_open_the_browser_side(api, env):
    us = signin(api, f"{CO}-viewer@{CO}.test", agent="agent-us").json()
    assert api.get("/api/desktop/gate", headers={"Authorization": f"Bearer {us['token']}"}).status_code in (401, 403)


def test_an_app_that_stopped_reporting_no_longer_counts(api, env):
    """Uninstalled or not running: the pop-up comes back within minutes, not days."""
    from datetime import datetime, timedelta, timezone

    browser = headers(env[2], f"{CO}-viewer")
    signin(api, f"{CO}-viewer@{CO}.test", agent="agent-old")
    assert api.get("/api/desktop/gate", headers=browser).json()["connected"] is True
    old = datetime.now(timezone.utc) - timedelta(minutes=30)
    run(env[1].desktop_agent_devices.update_many({"user_id": f"{CO}-viewer"}, {"$set": {"last_seen_at": old}}))
    assert api.get("/api/desktop/gate", headers=browser).json()["connected"] is False


def test_the_dsc_register_sees_a_plugged_dsc_through_onenexa(api, env):
    """Chrome can block a page from reaching the app on this computer: the app also tells OneNexa which DSC is
    plugged in, and the DSC Register reads it from there (only while that computer is checking in)."""
    from datetime import datetime, timedelta, timezone

    us = signin(api, f"{CO}-viewer@{CO}.test", agent="agent-dsc").json()
    run(env[1].desktop_agents.update_one({"agent_id": "agent-dsc"}, {"$set": {"agent_id": "agent-dsc", "company_id": CO, "user_id": f"{CO}-viewer"}},
                                         upsert=True))
    dev = {"Authorization": f"Bearer {us['token']}"}
    browser = headers(env[2], f"{CO}-viewer")
    first = api.get("/api/desktop/my-dsc", headers=browser)
    assert first.status_code == 200, first.text
    assert first.json()["plugged"] is False
    cert = {"holder_name": "PRIYA PATEL", "serial_number": "6FB0B4", "expiry_date": "2027-09-01", "uncertain": False}
    r = api.post("/api/desktop/dsc", json={"agent_id": "agent-dsc", "user_id": f"{CO}-viewer", "machine_name": "OFFICE-PC-1",
                                           "plugged": True, "cert": cert}, headers=dev)
    assert r.status_code == 200, r.text
    now = api.get("/api/desktop/my-dsc", headers=browser).json()
    assert now["plugged"] is True and now["cert"]["holder_name"] == "PRIYA PATEL"
    # Two tokens plugged in: both people are offered.
    two = [cert, {"holder_name": "RAMESH SHARMA", "serial_number": "77AA01", "expiry_date": "2028-01-01"}]
    api.post("/api/desktop/dsc", json={"agent_id": "agent-dsc", "user_id": f"{CO}-viewer", "machine_name": "OFFICE-PC-1",
                                       "plugged": True, "cert": cert, "certs": two}, headers=dev)
    got = api.get("/api/desktop/my-dsc", headers=browser).json()
    assert [c["holder_name"] for c in got["certs"]] == ["PRIYA PATEL", "RAMESH SHARMA"]
    # Another person never sees it.
    assert api.get("/api/desktop/my-dsc", headers=headers(env[2], f"{CO}-admin")).json()["plugged"] is False
    # The computer stopped checking in: no longer shown.
    old = datetime.now(timezone.utc) - timedelta(minutes=30)
    run(env[1].desktop_agent_devices.update_many({"agent_id": "agent-dsc"}, {"$set": {"last_seen_at": old}}))
    assert api.get("/api/desktop/my-dsc", headers=browser).json()["plugged"] is False
