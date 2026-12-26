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


def test_computer_turned_on_alerts_reach_the_super_admin_and_the_numbers_set(api, env, monkeypatch):
    """The desktop app says when its computer was switched on; OneNexa records it once and e-mails and WhatsApps the
    Super Admin and the people an Admin set."""
    from datetime import datetime, timedelta, timezone
    from backend import desktop_power_alerts as pa

    admin, staff = headers(env[2], f"{CO}-admin"), headers(env[2], f"{CO}-viewer")
    assert api.get("/api/desktop/power-alerts/settings", headers=staff).status_code == 403
    d = api.get("/api/desktop/power-alerts/settings", headers=admin).json()
    assert d["enabled"] is True and d["notify_super_admin"] is True and d["on_wake"] is False
    assert api.put("/api/desktop/power-alerts/settings", headers=admin, json={**d, "emails": ["not-an-email"]}).status_code == 400
    s = api.put("/api/desktop/power-alerts/settings", headers=admin,
                json={**d, "emails": ["Partner@Firm.in"], "phones": ["98250 12345"]}).json()
    assert s["emails"] == ["partner@firm.in"] and s["phones"] == ["919825012345"]

    us = signin(api, f"{CO}-viewer@{CO}.test", agent="agent-pc1").json()
    dev = {"Authorization": f"Bearer {us['token']}"}
    sent = []
    async def fake_alert(company_id, ev, settings):
        sent.append(ev)
        return {"email": [], "whatsapp": []}
    monkeypatch.setattr(pa, "send_alert", fake_alert)
    boot = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    r = api.post("/api/desktop/power-event", headers=dev, json={"agent_id": "agent-pc1", "kind": "boot", "at": boot, "machine_name": "RECEPTION-PC"})
    assert r.status_code == 200 and r.json()["alert"] is True, r.text
    # The app restarting, or a retry, reports the same start again: one event, one alert.
    again = api.post("/api/desktop/power-event", headers=dev, json={"agent_id": "agent-pc1", "kind": "boot", "at": boot})
    assert again.json().get("duplicate") is True
    # Waking from sleep is recorded but not alerted unless asked for.
    w = api.post("/api/desktop/power-event", headers=dev, json={"agent_id": "agent-pc1", "kind": "wake", "at": datetime.now(timezone.utc).isoformat()})
    assert w.json()["alert"] is False
    events = api.get("/api/desktop/power-events", headers=admin).json()["items"]
    assert [e["kind"] for e in events] == ["wake", "boot"] and events[1]["machine_name"]   # the name OneNexa knows the computer by
    # An impossible time is refused.
    assert api.post("/api/desktop/power-event", headers=dev, json={"agent_id": "agent-pc1", "kind": "boot",
                                                                  "at": "2020-01-01T00:00:00Z"}).status_code == 400


def test_power_alert_text_and_recipients(env, monkeypatch):
    """The alert goes to the Super Admin's own e-mail and mobile first, then the extra ones; by e-mail and WhatsApp."""
    from backend import desktop_power_alerts as pa
    from backend.server_modules.routes import email_service_routes as mail
    import backend.whatsapp_integration as wa

    mails, msgs = [], []
    async def fake_mail(to, subject, body):
        mails.append((to, subject, body))
    async def fake_post(path, payload):
        msgs.append(payload)
    async def fake_session(company_id):
        return "sess-1"
    monkeypatch.setattr(mail, "send_email", fake_mail)
    monkeypatch.setattr(wa, "_bridge_post", fake_post)
    monkeypatch.setattr(pa, "_firm_whatsapp_session", fake_session)
    async def recips(company_id, s):
        return ["owner@firm.in", "partner@firm.in"], ["919825012345"]
    monkeypatch.setattr(pa, "_recipients", recips)
    ev = {"kind": "boot", "at": "2026-12-22T03:42:00+00:00", "machine_name": "RECEPTION-PC", "user_name": "Riya Shah"}
    out = run(pa.send_alert(CO, ev, {"by_email": True, "by_whatsapp": True}))
    assert out == {"email": ["owner@firm.in", "partner@firm.in"], "whatsapp": ["919825012345"]}
    assert "RECEPTION-PC (Riya Shah) was turned on at 09:12 AM, Tue 22 Dec 2026" in msgs[0]["message"]
    assert msgs[0]["to"] == "919825012345@s.whatsapp.net" and msgs[0]["sessionId"] == "sess-1"
    assert mails[0][1] == "RECEPTION-PC was turned on"


def test_latest_agent_matches_the_agent_in_the_repository():
    import json
    from pathlib import Path
    from backend import desktop_agent_setup as setup
    package = Path(__file__).resolve().parents[2] / "dsc-agent" / "package.json"
    assert setup.LATEST_AGENT == json.loads(package.read_text())["version"]


def test_only_a_switched_on_computer_with_an_older_agent_asks_for_the_update(monkeypatch):
    import asyncio
    from datetime import timedelta
    from types import SimpleNamespace
    from backend import dependencies, desktop_agent_setup as setup
    now = setup.pairing._now()

    def agents(*rows):
        class Found:
            async def to_list(self, n):
                return [r for r in rows if r["last_heartbeat"] >= self.since]

        class Agents:
            def find(self, query, *_):
                found = Found()
                found.since = query["last_heartbeat"]["$gte"]
                return found
        monkeypatch.setattr(dependencies, "db", SimpleNamespace(desktop_agents=Agents()))
        return asyncio.run(setup._outdated("u1"))

    on, off = now.isoformat(), (now - timedelta(hours=2)).isoformat()
    assert agents({"machine_name": "PC1", "agent_version": "4.7.0", "last_heartbeat": on}) == {
        "machine_name": "PC1", "version": "4.7.0", "latest": setup.LATEST_AGENT}
    assert agents({"machine_name": "PC1", "agent_version": setup.LATEST_AGENT, "last_heartbeat": on}) is None
    assert agents({"machine_name": "PC1", "agent_version": "4.7.0", "last_heartbeat": off}) is None
