"""Corner pop-ups in the desktop software: new tasks given to the person and reminders falling due."""
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "co-desk-alerts"


@pytest.fixture(scope="module")
def env():
    with swapped_database("desktop_alerts") as e:
        seed_company(e[1], CO, "Alerts Firm")
        yield e


def test_new_tasks_and_due_reminders_since_the_last_question(env):
    api = TestClient(env[0], raise_server_exceptions=False)
    h = headers(env[2], f"{CO}-admin")
    me = api.get("/api/auth/me", headers=h).json()
    uid = me.get("id") or me.get("user", {}).get("id")
    first = api.get("/api/desktop/alerts", headers=h).json()
    assert first["alerts"] == [] and first["now"]                       # the starting point: nothing old pops up
    now = datetime.now(timezone.utc)
    t = lambda m: (now + timedelta(minutes=m)).isoformat()             # noqa: E731
    run(env[1].tasks.insert_many([
        {"id": "t1", "company_id": CO, "title": "File GSTR-3B", "assigned_to": uid, "created_by": "boss", "created_by_name": "Rita", "created_at": t(-1)},
        {"id": "t2", "company_id": CO, "title": "My own task", "assigned_to": uid, "created_by": uid, "created_at": t(-1)},
        {"id": "t3", "company_id": CO, "title": "Old task", "assigned_to": uid, "created_by": "boss", "created_at": t(-60)},
        {"id": "t4", "company_id": CO, "title": "Helper on audit", "assigned_to": "x", "sub_assignees": [uid], "created_by": "boss", "created_at": t(-2)},
    ]))
    run(env[1].reminders.insert_many([
        {"id": "r1", "company_id": CO, "user_id": uid, "title": "Call Mehta", "remind_at": t(-1), "is_dismissed": False, "is_fired": False},
        {"id": "r2", "company_id": CO, "user_id": uid, "title": "Tomorrow", "remind_at": t(60 * 24), "is_dismissed": False, "is_fired": False},
        {"id": "r3", "company_id": CO, "user_id": uid, "title": "Dismissed", "remind_at": t(-1), "is_dismissed": True},
    ]))
    got = api.get("/api/desktop/alerts", params={"since": t(-5)}, headers=h).json()
    assert [(a["kind"], a["title"]) for a in got["alerts"]] == [("task", "Helper on audit"), ("task", "File GSTR-3B"), ("reminder", "Call Mehta")]
    assert "From Rita" in got["alerts"][1]["text"]
    # asking does not use up the reminder for the website's own pop-up
    assert run(env[1].reminders.find_one({"id": "r1"}))["is_fired"] is False
    assert api.get("/api/desktop/alerts", params={"since": got["now"]}, headers=h).json()["alerts"] == []
