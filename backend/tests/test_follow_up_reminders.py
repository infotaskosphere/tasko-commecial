import datetime as dt

import mongomock_motor

from backend import automation_engine as ae
from backend.tests.e2e_env import run


def test_only_clients_that_went_quiet_get_a_follow_up_reminder(monkeypatch):
    raw = mongomock_motor.AsyncMongoMockClient()["fu"]
    now = dt.datetime.now(dt.timezone.utc)
    run(raw.clients.insert_many([
        {"id": "never", "company_name": "NEVER CONTACTED LTD", "status": "active", "assigned_to": "u1"},
        {"id": "quiet", "company_name": "QUIET LLP", "status": "active", "assigned_to": "u1"},
        {"id": "fresh", "company_name": "FRESH CO", "status": "active", "assigned_to": "u1"},
        {"id": "nobody", "company_name": "UNASSIGNED", "status": "active"},
    ]))
    run(raw.client_activities.insert_many([
        {"client_id": "quiet", "type": "call", "created_at": (now - dt.timedelta(days=45)).isoformat()},
        {"client_id": "fresh", "type": "note", "created_at": (now - dt.timedelta(days=2)).isoformat()},
    ]))
    sent = []

    async def fake_notify(**kw):
        sent.append(kw)

    async def settings():
        return {"follow_up_enabled": True, "follow_up_days_threshold": 30}
    monkeypatch.setattr(ae, "db", raw)
    monkeypatch.setattr(ae, "create_notification", fake_notify)
    monkeypatch.setattr(ae, "_get_settings", settings)
    run(ae.run_follow_up_reminders())
    assert [n["message"].split(" — ")[0] for n in sent] == ["QUIET LLP"]
    assert "no contact in 45d" in sent[0]["message"] and sent[0]["user_id"] == "u1"
