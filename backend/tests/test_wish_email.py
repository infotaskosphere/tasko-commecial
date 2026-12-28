"""Birthday and festival emails: managed in Settings → Email, and sent exactly as written."""
from datetime import date

import pytest

pytest.importorskip("mongomock_motor")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import automation_engine as ae  # noqa: E402
from backend import wish_email  # noqa: E402
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "wish"
ADMIN = f"{CO}-admin"
API = "/api/automation"


@pytest.fixture(scope="module")
def env():
    with swapped_database("wishmail") as e:
        app, raw, dep = e
        seed_company(raw, CO, "Sample & Co")
        mods = ["finix", "proposals", "engagex", "records", "taskosphere"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        yield e


@pytest.fixture(autouse=True)
def clean(env):
    raw = env[1]
    for name in ("automation_settings", "pending_client_messages", "clients"):
        run(raw[name].delete_many({}))


@pytest.fixture
def sent(monkeypatch):
    out = []

    async def fake(**kw):
        out.append(kw)
        return {}
    monkeypatch.setattr(wish_email, "send_org_email", fake)
    return out


def web(env):
    return TestClient(env[0]), headers(env[2], ADMIN)


def birthday_client(env, **extra):
    today = date.today()
    run(env[1].clients.insert_one({
        "id": "c1", "company_id": CO, "company_name": "Amit Shah", "client_type": "proprietor", "status": "active",
        "email": "amit@example.com", "birthday": f"1990-{today:%m-%d}", **extra}))


def as_firm(coro):
    token = set_authenticated_company(CO)          # as the daily job does for each firm
    try:
        return run(coro)
    finally:
        reset_authenticated_company(token)


def test_the_approved_text_is_exactly_what_is_sent(env, sent):
    client, auth = web(env)
    saved = client.put(f"{API}/settings", headers=auth, json={
        "birthday_email_subject": "Many happy returns, {name}",
        "birthday_email_template": "Hello {name} {braces},\nfrom {company}", "birthday_wa_enabled": False})
    assert saved.status_code == 200
    birthday_client(env)
    as_firm(ae.run_birthday_automation())
    (waiting,) = client.get(f"{API}/pending-approvals", headers=auth).json()
    assert waiting["subject"] == "Many happy returns, Amit Shah"
    assert waiting["message"] == "Hello Amit Shah {braces},\nfrom Sample & Co"
    assert sent == []
    assert client.post(f"{API}/pending-approvals/{waiting['id']}/approve", headers=auth).json() == {"status": "sent"}
    (mail,) = sent
    assert (mail["company_id"], mail["to_email"], mail["subject"], mail["text_body"]) == (
        CO, "amit@example.com", waiting["subject"], waiting["message"])


def test_a_failed_send_stays_waiting_and_says_why(env, monkeypatch):
    async def refused(**kw):
        raise HTTPException(status_code=502, detail="Could not send from office@example.com: password refused")
    monkeypatch.setattr(wish_email, "send_org_email", refused)
    client, auth = web(env)
    birthday_client(env)
    as_firm(ae.run_birthday_automation())
    (waiting,) = client.get(f"{API}/pending-approvals", headers=auth).json()
    res = client.post(f"{API}/pending-approvals/{waiting['id']}/approve", headers=auth)
    assert res.status_code == 502 and "password refused" in res.json()["detail"]
    assert [m["id"] for m in client.get(f"{API}/pending-approvals", headers=auth).json()] == [waiting["id"]]


def test_old_built_in_wording_is_signed_by_the_firm_and_own_wording_is_kept(env):
    old = "Dear {name},\n\nWishing you a very Happy Diwali!\n\nBest wishes,\nTaskosphere Team"
    run(env[1].automation_settings.insert_one({
        "id": "global", "company_id": CO, "birthday_requires_approval": False,
        "birthday_email_template": wish_email.BIRTHDAY_BODY.replace("{company}", "Taskosphere Team"),
        "festivals": [{"id": "f1", "name": "Diwali", "month_day": "11-08", "email_template": old, "enabled": True},
                      {"id": "f2", "name": "Holi", "month_day": "03-03", "email_template": "My own words", "enabled": True}]}))
    client, auth = web(env)
    got = client.get(f"{API}/settings", headers=auth).json()
    assert got["birthday_email_template"] == wish_email.BIRTHDAY_BODY
    assert [f["email_template"] for f in got["festivals"]] == [wish_email.FESTIVAL_BODY, "My own words"]
    assert got["birthday_email_requires_approval"] is False          # followed the single switch there was before


def test_the_email_approval_switch_is_its_own(env):
    client, auth = web(env)
    client.put(f"{API}/settings", headers=auth, json={"follow_up_enabled": True})
    run(env[1].automation_settings.update_one({"id": "global"}, {"$unset": {"birthday_email_requires_approval": ""}}))
    got = client.put(f"{API}/settings", headers=auth, json={"birthday_requires_approval": False}).json()
    assert (got["birthday_requires_approval"], got["birthday_email_requires_approval"]) == (False, True)


def test_festivals_are_added_edited_and_switched_off_for_email(env, sent):
    client, auth = web(env)
    today = date.today()
    added = client.post(f"{API}/settings/festivals", headers=auth, json={"name": "Founders Day", "month_day": f"{today:%m-%d}"})
    (festival,) = added.json()["festivals"]
    url = f"{API}/settings/festivals/{festival['id']}"
    edited = client.put(url, headers=auth, json={"email_subject": "{festival} at {company}", "email_enabled": True}).json()
    assert edited["festivals"][0]["email_subject"] == "{festival} at {company}"
    assert client.put(url, headers=auth, json={"month_day": "13-40"}).status_code == 422
    client.put(f"{API}/settings", headers=auth, json={"festival_email_requires_approval": False})
    run(env[1].clients.insert_one({"id": "c2", "company_id": CO, "company_name": "Sample Traders", "status": "active",
                                   "email": "traders@example.com"}))
    as_firm(ae.run_festival_greetings())
    assert [(m["to_email"], m["subject"]) for m in sent] == [("traders@example.com", "Founders Day at Sample & Co")]
    client.put(url, headers=auth, json={"email_enabled": False})
    as_firm(ae.run_festival_greetings())
    assert len(sent) == 1


def test_the_send_wish_button_uses_the_saved_wording(env, sent):
    client, auth = web(env)
    client.put(f"{API}/settings", headers=auth, json={"birthday_email_template": "Cheers {name} - {company}"})
    birthday_client(env)
    res = client.post("/api/clients/c1/send-birthday-wish", headers=auth)
    assert res.status_code == 200
    assert [(m["to_email"], m["text_body"]) for m in sent] == [("amit@example.com", "Cheers Amit Shah - Sample & Co")]
    assert client.get(f"{API}/email-sender", headers=auth).json()["company"] == "Sample & Co"
