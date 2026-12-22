"""The Activity Tracker reads every place activity is recorded: the web app (activity_logs), the desktop agent's daily
report (computer_activity) and full report (desktop_activity), and sign-ins (security_events). It read only
staff_activity before, which nothing writes, so it showed 0% and no events for everyone."""
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "act"


@pytest.fixture(scope="module")
def env():
    with swapped_database("activity_feed") as e:
        seed_company(e[1], CO, "Activity Firm")
        mods = ["taskosphere", "people"]
        run(e[1].commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def test_the_tracker_shows_web_computer_and_sign_in_activity(api, env):
    raw = env[1]
    uid = f"{CO}-viewer"
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    at = datetime.fromisoformat(f"{today}T10:00:00+05:30").astimezone(timezone.utc)
    run(raw.activity_logs.insert_many([
        {"user_id": uid, "company_id": CO, "app_name": "OneNexa (web)", "url": "https://onenexa.in/tasks", "category": "productivity",
         "duration_seconds": 30, "created_at": (at + timedelta(minutes=i)).isoformat()} for i in range(20)]))
    run(raw.computer_activity.insert_one({"user_id": uid, "company_id": CO, "date": today, "activeSeconds": 7200,
                                          "topApps": [{"name": "EXCEL", "category": "neutral", "seconds": 5000},
                                                      {"name": "chrome", "category": "neutral", "seconds": 1600},
                                                      {"name": "Netflix", "category": "unproductive", "seconds": 600},
                                                      {"name": "Idle", "category": "neutral", "seconds": 300}]}))
    run(raw.security_events.insert_one({"event_type": "login_success", "actor_id": uid, "company_id": CO,
                                        "created_at": (at - timedelta(minutes=5)).isoformat()}))
    admin = headers(env[2], f"{CO}-admin")
    s = api.get("/api/activity/summary", params={"date_from": today, "date_to": today + "T23:59:59"}, headers=admin)
    assert s.status_code == 200, s.text
    mine = {r["user_id"]: r for r in s.json()}[uid]
    assert mine["active_duration"] == 7200                         # the computer's time, not the web's 10 minutes
    assert mine["idle_duration"] == 300
    assert [a["name"] for a in mine["apps_list"]][:2] == ["EXCEL", "chrome"]
    assert mine["websites"]["onenexa.in"] == 600
    assert 0 < mine["productivity_percent"] < 100 and round(mine["productivity_percent"]) == round(100 * 6600 / 7200)
    ev = api.get(f"/api/activity/user/{uid}", params={"date_from": today, "date_to": today + "T23:59:59", "limit": 500}, headers=admin)
    assert ev.status_code == 200, ev.text
    kinds = [e["type"] for e in ev.json()]
    assert "login" in kinds and kinds.count("web") == 20
    assert all(e.get("timestamp") for e in ev.json())
    # Another day: nothing.
    other = api.get("/api/activity/summary", params={"date_from": "2020-01-01", "date_to": "2020-01-01T23:59:59"}, headers=admin)
    assert all(r["user_id"] != uid for r in other.json())


def test_a_person_without_access_still_cannot_see_others(api, env):
    staff = headers(env[2], f"{CO}-viewer")
    assert api.get(f"/api/activity/user/{CO}-admin", headers=staff).status_code == 403


def test_the_desktop_agent_heartbeat_is_saved(api, env):
    """Every heartbeat failed: user_id was written by $set and $setOnInsert at once."""
    admin = headers(env[2], f"{CO}-admin")
    r = api.post("/api/desktop/agent/heartbeat", headers=admin, json={
        "agent_id": "agent-hb-1", "user_id": f"{CO}-admin", "machine_name": "PC-1", "hostname": "PC-1", "platform": "win32",
        "os_version": "Windows 10", "agent_version": "4.6.4", "cpu_usage": 12.5, "mem_usage_mb": 210, "uptime_seconds": 600,
        "internet_connected": True})
    assert r.status_code == 200, r.text
    doc = run(env[1].desktop_agents.find_one({"agent_id": "agent-hb-1"}))
    assert doc["status"] == "online" and doc["agent_version"] == "4.6.4" and doc["user_id"] == f"{CO}-admin"
