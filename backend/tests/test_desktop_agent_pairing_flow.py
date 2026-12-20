"""Taskosphere Agent: a computer is paired once and then shows in Activity Tracker > Desktop agent.

Covers the whole server side of what the agent does after installation: start pairing (no login), the signed-in user
approves it in the browser, the agent claims its device credential, reports a heartbeat, and the computer is listed
for that user. The device credential opens only the agent's own routes."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "dap"
AGENT = "agent-pairing-test-01"


@pytest.fixture(scope="module")
def env():
    with swapped_database("desktop_pairing") as e:
        raw = e[1]
        seed_company(raw, CO, "Pairing Firm")
        mods = ["finix", "records", "taskosphere"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {}}}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def test_install_pair_report_and_show_in_activity_tracker(api, env):
    dep = env[2]
    staff = headers(dep, f"{CO}-viewer")
    # 1. the freshly installed agent asks for a pairing code (it has no login yet)
    start = api.post("/api/desktop/pair/start", json={"agent_id": AGENT, "machine_name": "OFFICE-PC-7", "agent_version": "4.4.1", "os_user": "priya"})
    assert start.status_code == 200, start.text
    code, claim = start.json()["code"], start.json()["claim_token"]
    assert api.post("/api/desktop/pair/claim", json={"code": code, "claim_token": claim}).json()["status"] == "pending"
    # 2. the browser page shows the computer, and the signed-in staff member connects it
    details = api.get(f"/api/desktop/pair/{code}", headers=staff)
    assert details.status_code == 200 and details.json()["machine_name"] == "OFFICE-PC-7"
    ok = api.post(f"/api/desktop/pair/{code}/approve", headers=staff)
    assert ok.status_code == 200 and ok.json()["connected"] is True, ok.text
    # 3. the agent collects its own credential
    got = api.post("/api/desktop/pair/claim", json={"code": code, "claim_token": claim}).json()
    assert got["status"] == "approved" and got["token"].startswith("tsa_")
    device = {"Authorization": f"Bearer {got['token']}"}
    # 4. it reports in
    hb = api.post("/api/desktop/agent/heartbeat", json={"agent_id": AGENT, "user_id": f"{CO}-viewer", "machine_name": "OFFICE-PC-7",
                                                         "hostname": "OFFICE-PC-7", "agent_version": "4.4.1"}, headers=device)
    assert hb.status_code == 200, hb.text
    # 5. the computer shows for that staff member (what Activity Tracker > Desktop agent asks for)
    listed = api.get("/api/desktop/agents", params={"user_id": f"{CO}-viewer"}, headers=headers(dep, f"{CO}-admin"))
    assert listed.status_code == 200, listed.text
    body = listed.json()
    agents = body.get("agents") if isinstance(body, dict) else body
    assert any(a.get("agent_id") == AGENT for a in agents), body
    # the device credential opens the agent's own routes only
    assert api.get(f"/api/desktop/depot-share/poll?agent_id={AGENT}&sharing=0", headers=device).status_code == 200
    assert api.get("/api/clients", headers=device).status_code in (401, 403)


def test_a_pairing_code_cannot_be_claimed_with_the_wrong_secret(api, env):
    start = api.post("/api/desktop/pair/start", json={"agent_id": "agent-pairing-test-02", "machine_name": "PC-8"}).json()
    api.post(f"/api/desktop/pair/{start['code']}/approve", headers=headers(env[2], f"{CO}-viewer"))
    bad = api.post("/api/desktop/pair/claim", json={"code": start["code"], "claim_token": "x" * 40})
    assert bad.status_code in (400, 401, 403, 404) or bad.json().get("status") != "approved"
