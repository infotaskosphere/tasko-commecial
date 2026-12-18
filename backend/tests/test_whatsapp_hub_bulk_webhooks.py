"""WhatsApp Hub: the chats and groups the bridge pushes after a number connects.

The database is far from the app server, so the old row-by-row saving took minutes for a few hundred chats, the bridge
gave up after 15 seconds and the Hub stayed empty ("0 chats - 0 groups"). These tests pin the results and the speed."""
import asyncio
import time
from datetime import datetime, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tenant_runtime import TenantAwareCollection  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "hbx", "hby"
S1, S2 = "wa_hub_1", "wa_hub_2"
URL = "/api/whatsapp/hub/webhook/"


@pytest.fixture(scope="module")
def env():
    with swapped_database("hub_bulk") as e:
        raw = e[1]
        for co, name in ((CO, "Hub Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.whatsapp_sessions.insert_many([{"session_id": S1, "company_id": CO}, {"session_id": S2, "company_id": CO2}]))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def jid(n):
    return f"91982501{n:04d}@s.whatsapp.net"


def count(env, coll, **q):
    return run(getattr(env[1], coll).count_documents(q))


def test_chats_and_messages_are_saved_for_the_right_firm_and_are_idempotent(api, env):
    run(env[1].whatsapp_hub_contacts.insert_one({"company_id": CO, "jid": jid(1), "display_name": "Ramesh Sharma", "phone": "9825010001", "unread_count": 5, "session_id": S1}))
    body = {"session_id": S1, "session_label": "Office",
            "contacts": [{"jid": jid(1), "phone": "9825010001", "display_name": "9825010001", "last_message_at": "2026-12-17T05:00:00Z"},   # worse name must not replace the real one
                         {"jid": jid(2), "phone": "9825010002", "display_name": "Anita Patel", "last_message_at": "2026-12-17T06:00:00Z"},
                         {"jid": "120363000000000001@g.us", "display_name": "Sharma Traders - Accounts", "is_group": True}],
            "messages": [{"jid": jid(2), "message_id": "m1", "body": "old", "timestamp": 1765950000, "direction": "in", "contact_name": "Anita Patel"},
                         {"jid": jid(2), "message_id": "m2", "body": "newest", "timestamp": 1765960000, "direction": "in"},
                         {"jid": jid(2), "message_id": "m1", "body": "old again (duplicate id)", "timestamp": 1765950000},
                         {"jid": jid(3), "message_id": "m3", "body": "from a chat not in the contact list", "timestamp": 1765955000, "contact_name": "Neha Shah"}]}
    r = api.post(URL + "bulk-sync", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "contacts_upserted": 3, "messages_stored": 3}
    assert count(env, "whatsapp_hub_contacts", company_id=CO) == 4 and count(env, "whatsapp_hub_contacts", company_id=CO2) == 0
    c1 = run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(1)}))
    assert c1["display_name"] == "Ramesh Sharma" and c1["unread_count"] == 5
    c2 = run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(2)}))
    assert c2["display_name"] == "Anita Patel" and c2["latest_message"]["body"] == "newest" and c2["unread_count"] == 0
    assert run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(3)}))["display_name"] == "Neha Shah"
    assert run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": "120363000000000001@g.us"}))["is_group"] is True
    assert count(env, "whatsapp_hub_messages", company_id=CO) == 3
    # the very same push again changes nothing and stores no message twice
    again = api.post(URL + "bulk-sync", json=body).json()
    assert again["messages_stored"] == 0 and count(env, "whatsapp_hub_messages", company_id=CO) == 3 and count(env, "whatsapp_hub_contacts", company_id=CO) == 4


def test_groups_push_saves_groups_and_chats_for_the_right_firm(api, env):
    groups = [{"jid": f"1203630000000{n:05d}@g.us", "subject": f"Client group {n}", "owner": "x", "participants": [{"jid": jid(n), "phone": f"98250{n:05d}"}]} for n in range(1, 41)]
    groups.append({"jid": "not-a-group@s.whatsapp.net", "subject": "ignored"})
    r = api.post(URL + "groups", json={"session_id": S2, "groups": groups})
    assert r.status_code == 200 and r.json()["groups_stored"] == 40
    assert count(env, "whatsapp_hub_groups", company_id=CO2) == 40 and count(env, "whatsapp_hub_groups", company_id=CO) == 0
    assert count(env, "whatsapp_hub_contacts", company_id=CO2, is_group=True) == 40
    api.post(URL + "groups", json={"session_id": S2, "groups": groups})            # again: still 40, nothing doubled
    assert count(env, "whatsapp_hub_groups", company_id=CO2) == 40 and count(env, "whatsapp_hub_contacts", company_id=CO2) == 40


def test_the_hub_inbox_lists_what_was_pushed(api, env):
    h = headers(env[2], f"{CO}-admin")
    inbox = api.get("/api/whatsapp/hub/inbox?limit=50", headers=h).json()
    assert {jid(1), jid(2), jid(3), "120363000000000001@g.us"} <= {c["jid"] for c in inbox["contacts"]} and inbox["total"] >= 4
    only_groups = api.get("/api/whatsapp/hub/inbox?groups_only=true", headers=h).json()
    assert [c["display_name"] for c in only_groups["contacts"]] == ["Sharma Traders - Accounts"]


def test_the_same_chat_listed_twice_in_one_push_is_saved_once(api, env):
    both = [{"jid": jid(77), "display_name": "9825010077", "last_message_at": "2026-12-17T01:00:00Z"},
            {"jid": jid(77), "display_name": "Mehul Shah", "last_message_at": "2026-12-17T02:00:00Z"}]
    r = api.post(URL + "bulk-sync", json={"session_id": S1, "contacts": both, "messages": []})
    assert r.status_code == 200 and r.json()["contacts_upserted"] == 1
    assert run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(77)}))["display_name"] == "Mehul Shah"
    g = {"jid": "120363000000007777@g.us", "subject": "Twice"}
    assert api.post(URL + "groups", json={"session_id": S1, "groups": [g, g]}).json()["groups_stored"] == 1


def test_a_number_with_no_company_takes_the_company_of_the_user_who_added_it(api, env):
    """Numbers saved without a company used to receive their chats with no company on them, so nobody's Hub could see them."""
    run(env[1].whatsapp_sessions.insert_one({"session_id": "wa_legacy", "company_id": None, "added_by": f"{CO}-admin"}))
    r = api.post(URL + "bulk-sync", json={"session_id": "wa_legacy", "contacts": [{"jid": jid(900), "display_name": "Legacy Client"}], "messages": []})
    assert r.status_code == 200
    assert run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(900)}))["display_name"] == "Legacy Client"
    assert run(env[1].whatsapp_sessions.find_one({"session_id": "wa_legacy"}))["company_id"] == CO           # remembered on the number
    inbox = api.get("/api/whatsapp/hub/inbox?limit=300", headers=headers(env[2], f"{CO}-admin")).json()
    assert jid(900) in {c["jid"] for c in inbox["contacts"]}
    assert count(env, "whatsapp_hub_contacts", company_id=CO2, jid=jid(900)) == 0


def test_a_number_added_by_the_platform_owner_is_saved_in_the_owners_workspace(api, env, monkeypatch):
    from backend import dependencies as deps

    base = run(env[1].users.find_one({"id": f"{CO}-admin"}, {"_id": 0}))
    run(env[1].users.insert_one({**base, "id": "owner-1", "email": "info.taskosphere@gmail.com", "company_id": "stale-owner-company"}))
    seen = []

    async def canonical(user):
        seen.append(user.id)
        data = user.model_dump()
        data["company_id"] = "owner-workspace"
        return type(user).model_validate(data)
    monkeypatch.setattr(deps, "_canonicalize_platform_owner_company", canonical)
    run(env[1].whatsapp_sessions.insert_one({"session_id": "wa_owner", "company_id": None, "added_by": "owner-1"}))
    r = api.post(URL + "groups", json={"session_id": "wa_owner", "groups": [{"jid": "120363000000005555@g.us", "subject": "Owner group"}]})
    assert r.status_code == 200 and r.json()["groups_stored"] == 1 and seen == ["owner-1"]
    assert run(env[1].whatsapp_hub_groups.find_one({"company_id": "owner-workspace", "jid": "120363000000005555@g.us"}))["subject"] == "Owner group"
    assert run(env[1].whatsapp_sessions.find_one({"session_id": "wa_owner"}))["company_id"] == "owner-workspace"
    api.post(URL + "groups", json={"session_id": "wa_owner", "groups": [{"jid": "120363000000005556@g.us", "subject": "Second"}]})
    assert seen == ["owner-1"]                                   # the second push did not work the company out again


def test_a_number_nobody_added_still_works_as_before(api, env):
    run(env[1].whatsapp_sessions.insert_one({"session_id": "wa_orphan", "company_id": None}))
    r = api.post(URL + "bulk-sync", json={"session_id": "wa_orphan", "contacts": [{"jid": jid(901), "display_name": "X"}], "messages": []})
    assert r.status_code == 200 and r.json()["contacts_upserted"] == 1


def test_opening_an_empty_hub_claims_the_users_own_company_less_number_and_its_saved_chats(api, env):
    """Chats pushed for a number with no company were saved with no company; the reader's own company is written onto them."""
    from backend import whatsapp_hub as hub
    hub._CLAIM_MEMO.clear()
    run(env[1].whatsapp_sessions.insert_many([
        {"session_id": "wa_claim_mine", "company_id": None, "added_by": f"{CO2}-admin"},
        {"session_id": "wa_claim_theirs", "company_id": None, "added_by": f"{CO}-admin"},
    ]))
    for sid, n in (("wa_claim_mine", 950), ("wa_claim_theirs", 951)):
        run(env[1].whatsapp_hub_contacts.insert_one({"jid": jid(n), "session_id": sid, "display_name": f"Orphan {n}", "is_group": False, "last_message_at": datetime.now(timezone.utc)}))
        run(env[1].whatsapp_hub_groups.insert_one({"jid": f"1203639{n:07d}@g.us", "session_id": sid, "subject": f"Orphan group {n}"}))
    # firm CO2's admin opens an empty Hub: only the number added by that firm's own people is claimed
    assert api.get("/api/whatsapp/hub/inbox?session_id=wa_claim_mine", headers=headers(env[2], f"{CO2}-admin")).status_code == 200
    mine = api.get("/api/whatsapp/hub/inbox?session_id=wa_claim_mine", headers=headers(env[2], f"{CO2}-admin")).json()
    assert [c["display_name"] for c in mine["contacts"]] == ["Orphan 950"]
    assert run(env[1].whatsapp_sessions.find_one({"session_id": "wa_claim_mine"}))["company_id"] == CO2
    assert run(env[1].whatsapp_hub_groups.find_one({"session_id": "wa_claim_mine"}))["company_id"] == CO2
    # the number added by the other firm's person is still nobody's: not claimed, and not visible to firm CO2
    assert run(env[1].whatsapp_sessions.find_one({"session_id": "wa_claim_theirs"}))["company_id"] is None
    assert run(env[1].whatsapp_hub_contacts.find_one({"jid": jid(951)})).get("company_id") is None


def test_a_second_number_is_claimed_even_when_the_hub_already_shows_chats_of_the_first(api, env):
    from backend import whatsapp_hub as hub
    hub._CLAIM_MEMO.clear()
    run(env[1].whatsapp_sessions.insert_many([
        {"session_id": "wa_has_chats", "company_id": CO2, "added_by": f"{CO2}-admin"},
        {"session_id": "wa_late_number", "company_id": None, "added_by": f"{CO2}-admin"},
    ]))
    run(env[1].whatsapp_hub_contacts.insert_one({"jid": jid(970), "session_id": "wa_has_chats", "company_id": CO2, "display_name": "Already there", "is_group": False, "last_message_at": datetime.now(timezone.utc)}))
    run(env[1].whatsapp_hub_contacts.insert_one({"jid": jid(971), "session_id": "wa_late_number", "display_name": "Late chat", "is_group": False, "last_message_at": datetime.now(timezone.utc)}))
    first = api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO2}-admin"))
    assert first.status_code == 200
    names = {c["display_name"] for c in api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO2}-admin")).json()["contacts"]}
    assert {"Already there", "Late chat"} <= names
    assert run(env[1].whatsapp_sessions.find_one({"session_id": "wa_late_number"}))["company_id"] == CO2


def test_chats_of_my_number_saved_under_another_company_are_brought_back_and_other_firms_are_left_alone(api, env):
    from backend import whatsapp_hub as hub
    hub._CLAIM_MEMO.clear()
    run(env[1].whatsapp_sessions.insert_many([
        {"session_id": "wa_misstamped", "company_id": CO2, "added_by": f"{CO2}-admin"},
        {"session_id": "wa_other_firm", "company_id": CO, "added_by": f"{CO}-admin"},
    ]))
    now = datetime.now(timezone.utc)
    run(env[1].whatsapp_hub_contacts.insert_many([
        {"jid": jid(980), "session_id": "wa_misstamped", "company_id": "some-other-company", "display_name": "Wrong company", "is_group": False, "last_message_at": now},
        {"jid": jid(981), "session_id": "wa_misstamped", "company_id": CO2, "display_name": "Right already", "is_group": False, "last_message_at": now},
        {"jid": jid(981), "session_id": "wa_misstamped", "company_id": "some-other-company", "display_name": "Duplicate of a right one", "is_group": False, "last_message_at": now},
        {"jid": jid(982), "session_id": "wa_other_firm", "company_id": CO, "display_name": "Other firm chat", "is_group": False, "last_message_at": now},
    ]))
    run(env[1].whatsapp_hub_messages.insert_one({"jid": jid(980), "session_id": "wa_misstamped", "company_id": "some-other-company", "body": "hello", "timestamp": now}))
    names = {c["display_name"] for c in api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO2}-admin")).json()["contacts"]}
    names = {c["display_name"] for c in api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO2}-admin")).json()["contacts"]}
    assert "Wrong company" in names and "Right already" in names
    assert "Other firm chat" not in names
    # the duplicate of a chat the company already has stays where it was; the other firm's chat is untouched
    assert run(env[1].whatsapp_hub_contacts.find_one({"display_name": "Duplicate of a right one"}))["company_id"] == "some-other-company"
    assert run(env[1].whatsapp_hub_contacts.find_one({"display_name": "Other firm chat"}))["company_id"] == CO
    assert run(env[1].whatsapp_hub_messages.find_one({"jid": jid(980)}))["company_id"] == CO2


def test_the_platform_owner_claims_numbers_he_added_or_nobody_added_in_his_own_workspace(env, monkeypatch):
    from types import SimpleNamespace
    from backend import tenant_runtime as tr, whatsapp_hub as hub

    hub._CLAIM_MEMO.clear()
    run(env[1].whatsapp_sessions.insert_many([
        {"session_id": "wa_own_added", "company_id": None, "added_by": "owner-77"},
        {"session_id": "wa_own_nobody", "company_id": None},
        {"session_id": "wa_own_other", "company_id": None, "added_by": f"{CO}-admin"},       # a company's person added it: not the owner's
        {"session_id": "wa_own_taken", "company_id": CO2, "added_by": "owner-77"},            # already belongs to a company: left alone
    ]))
    run(env[1].whatsapp_hub_contacts.insert_one({"jid": jid(960), "session_id": "wa_own_added", "display_name": "Owner chat"}))
    monkeypatch.setattr(hub, "_is_platform_owner", lambda user: True)
    monkeypatch.setattr(tr, "_owner_default_company_id", lambda: "owner-workspace")
    claimed = run(hub._claim_unowned_numbers(SimpleNamespace(id="owner-77")))
    assert claimed >= 3
    company = {s["session_id"]: s.get("company_id") for s in run(env[1].whatsapp_sessions.find({"session_id": {"$regex": "^wa_own_"}}).to_list(20))}
    assert company == {"wa_own_added": "owner-workspace", "wa_own_nobody": "owner-workspace", "wa_own_other": None, "wa_own_taken": CO2}
    assert run(env[1].whatsapp_hub_contacts.find_one({"jid": jid(960)}))["company_id"] == "owner-workspace"
    # asked again within a minute it does nothing
    assert run(hub._claim_unowned_numbers(SimpleNamespace(id="owner-77"))) == 0


@pytest.fixture()
def slow_database(monkeypatch):
    """Every write waits 40 ms, like a database far away. One after another, 300 chats would take 12+ seconds."""
    real = TenantAwareCollection.update_one

    async def slow(self, *a, **k):
        await asyncio.sleep(0.04)
        return await real(self, *a, **k)
    monkeypatch.setattr(TenantAwareCollection, "update_one", slow)


def test_a_few_hundred_chats_finish_well_inside_the_bridge_timeout_on_a_slow_database(api, env, slow_database):
    contacts = [{"jid": jid(1000 + n), "phone": f"98250{n:05d}", "display_name": f"Client {n}", "last_message_at": "2026-12-17T05:00:00Z"} for n in range(389)]
    t = time.perf_counter()
    r = api.post(URL + "bulk-sync", json={"session_id": S1, "session_label": "Office", "contacts": contacts, "messages": []})
    took = time.perf_counter() - t
    assert r.status_code == 200 and r.json()["contacts_upserted"] == 389
    assert took < 5, f"389 chats took {took:.1f}s; one after another it would take over 15s"
    assert count(env, "whatsapp_hub_contacts", company_id=CO) >= 389


def test_a_big_groups_push_is_fast_on_a_slow_database(api, env, slow_database):
    groups = [{"jid": f"1203631{n:08d}@g.us", "subject": f"Group {n}", "participants": [{"jid": jid(n), "phone": "x"}] * 30} for n in range(150)]
    t = time.perf_counter()
    r = api.post(URL + "groups", json={"session_id": S1, "groups": groups})
    took = time.perf_counter() - t
    assert r.status_code == 200 and r.json()["groups_stored"] == 150
    assert took < 5, f"150 groups took {took:.1f}s; one after another it would take over 12s"


def test_the_depot_group_list_is_fast_on_a_slow_database(api, env, slow_database, monkeypatch):
    import backend.whatsapp_integration as wi
    from backend import documents_depot as dd

    async def sessions():
        return [{"sessionId": S1, "status": "connected"}]

    async def get(path, retries=3):
        return {"groups": [{"jid": f"1203632{n:08d}@g.us", "subject": f"Live group {n}"} for n in range(120)]}
    monkeypatch.setattr(wi, "_get_cached_sessions", sessions)
    monkeypatch.setattr(wi, "_bridge_get", get)
    dd._last_group_pull.clear()
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": CO, "is_group": True}))
    t = time.perf_counter()
    r = api.get("/api/documents-depot/groups/options?refresh=true", headers=headers(env[2], f"{CO}-admin"))
    took = time.perf_counter() - t
    assert r.status_code == 200 and len([g for g in r.json()["groups"] if g["name"].startswith("Live group")]) == 120
    assert took < 5, f"120 groups took {took:.1f}s on a slow database"


# ── a licensee that has its own database ─────────────────────────────────────

CO3, S3 = "hbz", "wa_hub_own_db"


@pytest.fixture(scope="module")
def own_db(env):
    """A firm whose business data lives in its own database (the central registry marks it ready)."""
    from backend.tenant_database_manager import tenant_database_name
    raw = env[1]
    seed_company(raw, CO3, "Own Database Co")
    mods = ["finix", "records", "taskosphere"]
    run(raw.commercial_licenses.update_one({"customer_id": CO3}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
    name = tenant_database_name(CO3)
    run(raw.commercial_license_customers.insert_one({"id": CO3, "tenant_database_name": name, "tenant_database_status": "ready"}))
    run(raw.whatsapp_sessions.insert_one({"session_id": S3, "company_id": CO3, "added_by": f"{CO3}-admin"}))
    return raw.client[name]


def test_pushes_for_a_firm_with_its_own_database_are_saved_there_and_its_hub_shows_them(api, env, own_db):
    body = {"session_id": S3, "session_label": "Office",
            "contacts": [{"jid": jid(300), "phone": "9825030000", "display_name": "Own DB Client", "last_message_at": "2026-12-17T06:00:00Z"},
                         {"jid": "120363000000030000@g.us", "display_name": "Own DB Group", "is_group": True}]}
    assert api.post(URL + "bulk-sync", json=body).status_code == 200
    assert run(own_db.whatsapp_hub_contacts.count_documents({"company_id": CO3})) == 2       # saved in the firm's own database
    assert count(env, "whatsapp_hub_contacts", company_id=CO3) == 0                          # nothing left in the shared one
    got = api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO3}-admin")).json()
    assert {c["display_name"] for c in got["contacts"]} == {"Own DB Client", "Own DB Group"}
    # a live message goes the same way
    live = {"session_id": S3, "jid": jid(300), "message_id": "live-1", "body": "hello from the client", "direction": "in", "timestamp": 1765960000, "contact_name": "Own DB Client"}
    assert api.post(URL + "message", json=live).status_code == 200
    assert run(own_db.whatsapp_hub_messages.count_documents({"company_id": CO3, "message_id": "live-1"})) == 1
    assert count(env, "whatsapp_hub_messages", message_id="live-1") == 0


def test_chats_already_saved_in_the_shared_database_are_moved_to_the_firms_own_database(api, env, own_db, monkeypatch):
    from backend import whatsapp_hub as hub
    monkeypatch.setattr(hub, "_RUN_HEAL_IN_BACKGROUND", False)
    hub._CLAIM_MEMO.clear()
    raw = env[1]
    now = datetime.now(timezone.utc)
    run(raw.whatsapp_hub_contacts.insert_many([
        {"jid": jid(310), "session_id": S3, "company_id": CO3, "display_name": "Saved in the shared database", "is_group": False, "last_message_at": now},
        {"jid": jid(311), "session_id": S3, "company_id": CO3, "display_name": "Also shared", "is_group": False, "last_message_at": now},
        {"jid": jid(312), "session_id": S1, "company_id": CO, "display_name": "Another firm's chat", "is_group": False, "last_message_at": now},   # never touched
    ]))
    run(raw.whatsapp_hub_messages.insert_one({"jid": jid(310), "session_id": S3, "company_id": CO3, "message_id": "old-shared", "body": "arrived while it was misrouted", "timestamp": now}))
    api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO3}-admin"))
    names = {c["display_name"] for c in api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO3}-admin")).json()["contacts"]}
    assert {"Saved in the shared database", "Also shared", "Own DB Client"} <= names and "Another firm's chat" not in names
    assert run(own_db.whatsapp_hub_messages.count_documents({"message_id": "old-shared"})) == 1
    assert run(raw.whatsapp_hub_contacts.find_one({"jid": jid(310)})).get("moved_to_tenant_db")
    assert not run(raw.whatsapp_hub_contacts.find_one({"jid": jid(312)})).get("moved_to_tenant_db")
    # asked again, nothing is copied twice
    hub._CLAIM_MEMO.clear()
    api.get("/api/whatsapp/hub/inbox", headers=headers(env[2], f"{CO3}-admin"))
    assert run(own_db.whatsapp_hub_messages.count_documents({"message_id": "old-shared"})) == 1
    assert run(own_db.whatsapp_hub_contacts.count_documents({"jid": jid(310)})) == 1


def test_copies_of_a_group_in_a_firms_own_database_are_removed_and_cannot_come_back(api, env, own_db, monkeypatch):
    """Each group showed two or three times: the firm's own database had no one-copy-per-chat rule."""
    from backend import whatsapp_hub as hub
    monkeypatch.setattr(hub, "_RUN_HEAL_IN_BACKGROUND", False)
    hub._INDEXED_DBS.clear()
    hub._INDEX_RETRY_AT.clear()
    g = "120363000000099999@g.us"
    now = datetime.now(timezone.utc)
    for name in ("whatsapp_hub_contacts", "whatsapp_hub_groups"):   # a database as it was before the rule existed
        try:
            run(own_db[name].drop_index("uq_company_jid"))
        except Exception:
            pass
    run(own_db.whatsapp_hub_contacts.insert_many([
        {"jid": g, "session_id": S3, "company_id": CO3, "display_name": "Surat Textile Networking", "is_group": True, "last_message_at": now},
        {"jid": g, "session_id": S3, "company_id": CO3, "display_name": "Surat Textile Networking", "is_group": True, "last_message_at": now},
        {"jid": g, "session_id": S3, "company_id": CO3, "display_name": "Surat Textile Networking", "is_group": True},
    ]))
    run(own_db.whatsapp_hub_messages.insert_many([
        {"jid": g, "session_id": S3, "company_id": CO3, "message_id": "dup-m", "body": "same message", "timestamp": now},
        {"jid": g, "session_id": S3, "company_id": CO3, "message_id": "dup-m", "body": "same message", "timestamp": now},
    ]))
    assert run(own_db.whatsapp_hub_contacts.count_documents({"jid": g})) == 3
    # a push for the number prepares the database: copies go, the rule is in place
    assert api.post(URL + "bulk-sync", json={"session_id": S3, "contacts": [{"jid": jid(901), "display_name": "Someone"}]}).status_code == 200
    assert run(own_db.whatsapp_hub_contacts.count_documents({"jid": g})) == 1
    assert run(own_db.whatsapp_hub_messages.count_documents({"message_id": "dup-m"})) == 1
    from pymongo.errors import DuplicateKeyError
    with pytest.raises(DuplicateKeyError):
        run(own_db.whatsapp_hub_contacts.insert_one({"jid": g, "session_id": S3, "company_id": CO3, "display_name": "again"}))
    # the group appears once in the Hub and in the Depot list
    got = api.get("/api/whatsapp/hub/inbox?groups_only=true", headers=headers(env[2], f"{CO3}-admin")).json()["contacts"]
    assert [c["jid"] for c in got].count(g) == 1


def test_the_depot_group_list_shows_each_group_once_even_if_copies_were_saved(env):
    from fastapi.testclient import TestClient
    from backend import documents_depot as dd
    raw = env[1]
    g = "120363000000088888@g.us"
    run(raw.whatsapp_hub_contacts.insert_many([
        {"jid": g, "session_id": S1, "company_id": CO, "display_name": "Twice saved", "is_group": True},
        {"jid": g, "session_id": S1, "company_id": CO, "display_name": "Twice saved", "is_group": True},
    ]))
    api = TestClient(env[0], raise_server_exceptions=False)
    r = api.get("/api/documents-depot/groups/options", headers=headers(env[2], f"{CO}-admin"))
    assert r.status_code == 200, r.text
    assert [x["jid"] for x in r.json()["groups"]].count(g) == 1


def _page(co):
    from types import SimpleNamespace
    from backend import whatsapp_hub as hub
    return hub._subscribe_sse(SimpleNamespace(company_id=co, id=f"{co}-admin", role="admin"))


def _drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def test_a_groups_push_tells_open_pages_so_the_group_list_updates_by_itself(api, env):
    from backend import whatsapp_hub as hub

    q = _page(CO)
    try:
        r = api.post(URL + "groups", json={"session_id": S1, "groups": [{"jid": "120363000000000077@g.us", "subject": "New client group", "participants": []}]})
        assert r.status_code == 200 and r.json()["groups_stored"] == 1
        assert _drain(q) == [{"event": "groups", "data": {"session_id": S1, "groups": 1}}]     # nothing about the group or its members is sent
        api.post(URL + "groups", json={"session_id": S1, "groups": []})
        assert q.empty()                                                                         # nothing stored, nothing announced
    finally:
        hub._sse_queues.remove(q)


def test_live_events_reach_only_the_company_that_owns_the_number(api, env):
    """Another firm's page must never receive a message preview, a sync or a group change from this firm's number."""
    from backend import whatsapp_hub as hub

    mine, other = _page(CO), _page(CO2)
    try:
        r = api.post(URL + "message", json={"session_id": S1, "jid": jid(5), "message_id": "live-1", "body": "Please send the GST challan", "timestamp": 1765950000})
        assert r.status_code == 200, r.text
        api.post(URL + "bulk-sync", json={"session_id": S1, "contacts": [{"jid": jid(6), "display_name": "Someone"}], "messages": []})
        api.post(URL + "groups", json={"session_id": S1, "groups": [{"jid": "120363000000000078@g.us", "subject": "Private client group", "participants": []}]})
        got = [e["event"] for e in _drain(mine)]
        assert got == ["message", "sync", "groups"]
        assert _drain(other) == []                                                              # the other firm sees nothing at all
        api.post(URL + "message", json={"session_id": S2, "jid": jid(7), "message_id": "live-2", "body": "Hello from firm two", "timestamp": 1765950001})
        assert [e["event"] for e in _drain(other)] == ["message"] and _drain(mine) == []
    finally:
        hub._sse_queues.remove(mine)
        hub._sse_queues.remove(other)


def test_events_nobody_can_place_and_users_without_a_company_get_nothing_but_the_platform_owner_sees_all(api, env, monkeypatch):
    from types import SimpleNamespace
    from backend import whatsapp_hub as hub

    firm, nobody = _page(CO), _page("")
    monkeypatch.setattr(hub, "_is_platform_owner", lambda u: getattr(u, "role", "") == "platform_owner")
    owner = hub._subscribe_sse(SimpleNamespace(company_id="owner-ws", id="o1", role="platform_owner"))
    try:
        hub._push_sse("message", {"jid": "x"}, "")                        # the number's company could not be found
        assert _drain(firm) == [] and _drain(nobody) == []
        assert [e["event"] for e in _drain(owner)] == ["message"]
        hub._push_sse("message", {"jid": "x"}, CO)
        assert len(_drain(firm)) == 1 and _drain(nobody) == [] and len(_drain(owner)) == 1
    finally:
        for q in (firm, nobody, owner):
            hub._sse_queues.remove(q)
