"""WhatsApp Hub: contact names, and what an open page receives when a message arrives.

Names used to reach the Hub as if they were chats: every named contact was stamped "active just now", jumped to the top
of the inbox, and an empty chat was created for each contact in the phone book. Names are now a separate push that only
renames chats that already exist."""
from datetime import datetime, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "hnx", "hny"
S1, S2 = "wa_names_1", "wa_names_2"
URL = "/api/whatsapp/hub/webhook/"


@pytest.fixture(scope="module")
def env():
    with swapped_database("hub_names") as e:
        raw = e[1]
        for co, name in ((CO, "Names Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.whatsapp_sessions.insert_many([{"session_id": S1, "company_id": CO}, {"session_id": S2, "company_id": CO2}]))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def fresh_client_lists():
    from backend import whatsapp_hub as hub
    hub._crm_maps.clear()
    hub._CRM_FILL_AT.clear()
    yield


def jid(n):
    return f"91982502{n:04d}@s.whatsapp.net"


T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def chat(env, co, n, name, **extra):
    doc = {"company_id": co, "jid": jid(n), "phone": jid(n).split("@")[0], "display_name": name, "unread_count": 0,
           "session_id": S1 if co == CO else S2, "last_message_at": T0, **extra}
    run(env[1].whatsapp_hub_contacts.insert_one(doc))


def stored(env, n, co=CO):
    return run(env[1].whatsapp_hub_contacts.find_one({"company_id": co, "jid": jid(n)}))


def names(api, items, session=S1):
    r = api.post(URL + "contact-names", json={"session_id": session, "session_label": "Office", "names": items})
    assert r.status_code == 200, r.text
    return r.json()


def item(n, name, tier=2):
    return {"jid": jid(n), "phone": jid(n).split("@")[0], "display_name": name, "tier": tier}


def test_a_saved_name_replaces_a_phone_number_and_a_self_set_name(api, env):
    chat(env, CO, 1, jid(1).split("@")[0])                    # shown as a number
    chat(env, CO, 2, "~Ramesh")                                # a name the person set for themselves
    out = names(api, [item(1, "Ramesh Sharma (CA)"), item(2, "Anita Patel")])
    assert out["renamed"] == 2
    assert stored(env, 1)["display_name"] == "Ramesh Sharma (CA)" and stored(env, 1)["name_source"] == "saved"
    assert stored(env, 2)["display_name"] == "Anita Patel"


def test_names_never_create_a_chat_and_never_move_a_chat_in_the_list(api, env):
    chat(env, CO, 3, "919825020003")
    before = stored(env, 3)["last_message_at"]
    out = names(api, [item(3, "Neha Shah"), item(4, "Not a chat yet"), item(5, "Another")])
    assert out["renamed"] == 1
    assert stored(env, 3)["last_message_at"] == before         # still "last active" when it really was
    assert stored(env, 4) is None and stored(env, 5) is None   # the phone book is not turned into chats
    assert run(env[1].whatsapp_hub_contacts.count_documents({"company_id": CO, "jid": {"$in": [jid(4), jid(5)]}})) == 0


def test_a_self_set_name_only_fills_a_missing_name_and_never_replaces_a_real_one(api, env):
    chat(env, CO, 6, "Vikram Desai")
    chat(env, CO, 7, "919825020007")
    out = names(api, [item(6, "~Vik", tier=1), item(7, "~Mehul", tier=1)])
    assert out["renamed"] == 1
    assert stored(env, 6)["display_name"] == "Vikram Desai"
    assert stored(env, 7)["display_name"] == "~Mehul" and stored(env, 7)["name_source"] == "push"


def test_a_name_set_by_hand_is_left_alone_and_digits_are_never_a_name(api, env):
    chat(env, CO, 8, "My own label", name_locked=True)
    chat(env, CO, 9, "Kiran Joshi")
    out = names(api, [item(8, "Whatever WhatsApp says"), item(9, "919825020009"), {"jid": "120363000000000001@g.us", "display_name": "A group", "tier": 2}])
    assert out["renamed"] == 0
    assert stored(env, 8)["display_name"] == "My own label" and stored(env, 9)["display_name"] == "Kiran Joshi"


def test_sending_the_same_names_again_changes_nothing(api, env):
    chat(env, CO, 10, "919825020010")
    assert names(api, [item(10, "Pooja Mehta")])["renamed"] == 1
    assert names(api, [item(10, "Pooja Mehta")])["renamed"] == 0
    assert names(api, [item(10, "Pooja Mehta Shah")])["renamed"] == 1      # renamed in the phone book: follows


def test_one_firms_names_never_rename_another_firms_chat(api, env):
    chat(env, CO, 11, "919825020011")
    chat(env, CO2, 11, "919825020011")
    names(api, [item(11, "Name from firm one")], session=S1)
    assert stored(env, 11, CO)["display_name"] == "Name from firm one"
    assert stored(env, 11, CO2)["display_name"] == "919825020011"


def test_number_only_chats_are_named_from_the_firms_own_clients_and_staff(api, env):
    run(env[1].clients.insert_one({"company_id": CO, "company_name": "Shah Traders", "phone": "9825020020",
                                   "contact_persons": [{"name": "Hitesh Shah", "phone": "+91 98250 20021"}]}))
    run(env[1].users.update_one({"company_id": CO, "id": f"{CO}-admin"}, {"$set": {"phone": "9825020022", "full_name": "Staff Member"}}))
    chat(env, CO, 20, "919825020020")
    chat(env, CO, 21, "+91 98250 20021")
    chat(env, CO, 22, "919825020022")
    chat(env, CO, 23, "Already Named")
    out = names(api, [])
    assert out["named_from_clients"] >= 2
    assert stored(env, 20)["display_name"] == "Shah Traders" and stored(env, 20)["name_source"] == "crm"
    assert stored(env, 21)["display_name"] == "Hitesh Shah (Shah Traders)"
    assert stored(env, 23)["display_name"] == "Already Named"
    # the phone book's name still wins over the one from Clients once it arrives
    assert names(api, [item(20, "Shah Bhai (Traders)")])["renamed"] == 1
    assert stored(env, 20)["display_name"] == "Shah Bhai (Traders)"


def test_client_names_of_one_firm_never_name_a_chat_of_another_firm(api, env):
    run(env[1].clients.insert_one({"company_id": CO, "company_name": "Firm One Client", "phone": "9825020030"}))
    run(env[1].clients.insert_one({"company_id": CO2, "company_name": "Firm Two Client", "phone": "9825020030"}))
    chat(env, CO, 30, "919825020030")
    chat(env, CO2, 30, "919825020030")
    names(api, [], session=S1)
    names(api, [], session=S2)
    assert stored(env, 30, CO)["display_name"] == "Firm One Client"
    assert stored(env, 30, CO2)["display_name"] == "Firm Two Client"


def test_a_new_chat_from_a_known_client_number_is_named_straight_away(api, env):
    run(env[1].clients.insert_one({"company_id": CO, "company_name": "Desai & Co", "phone": "9825020040"}))
    r = api.post(URL + "message", json={"session_id": S1, "jid": jid(40), "message_id": "c-40", "body": "Hello", "timestamp": 1765950000})
    assert r.status_code == 200, r.text
    assert stored(env, 40)["display_name"] == "Desai & Co"


def _page(co):
    from types import SimpleNamespace
    from backend import whatsapp_hub as hub
    return hub._subscribe_sse(SimpleNamespace(company_id=co, id=f"{co}-admin", role="admin"))


def test_a_new_message_event_carries_the_message_and_the_chat_entry(api, env):
    from backend import whatsapp_hub as hub

    q = _page(CO)
    try:
        r = api.post(URL + "message", json={"session_id": S1, "jid": jid(50), "message_id": "live-50", "body": "Please send the GST challan",
                                            "contact_name": "Rakesh Jain", "timestamp": 1765950000, "media_type": None})
        assert r.status_code == 200, r.text
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        assert [e["event"] for e in events] == ["message"]
        data = events[0]["data"]
        assert data["jid"] == jid(50) and data["body"] == "Please send the GST challan"        # what older pages read
        assert data["message"]["message_id"] == "live-50" and data["message"]["direction"] == "in"
        assert data["message"]["id"] and data["message"]["timestamp"].startswith("2025-12-")
        assert data["contact"]["display_name"] == "Rakesh Jain" and data["contact"]["last_message_at"] == data["message"]["timestamp"]
        assert data["contact"]["latest_message"]["body"] == "Please send the GST challan"
    finally:
        hub._sse_queues.remove(q)


def test_the_conversation_can_return_only_what_is_new_and_is_otherwise_unchanged(api, env):
    for i in (1, 2, 3):
        api.post(URL + "message", json={"session_id": S1, "jid": jid(60), "message_id": f"conv-{i}", "body": f"message {i}", "timestamp": 1765950000 + i})
    h = headers(env[2], f"{CO}-admin")
    full = api.get(f"/api/whatsapp/hub/conversations/{jid(60)}", headers=h)
    assert full.status_code == 200, full.text
    assert [m["body"] for m in full.json()["messages"]] == ["message 1", "message 2", "message 3"]
    assert full.json()["contact"]["jid"] == jid(60)
    first_id = full.json()["messages"][0]["id"]
    newer = api.get(f"/api/whatsapp/hub/conversations/{jid(60)}?after={first_id}", headers=h).json()["messages"]
    assert [m["body"] for m in newer] == ["message 2", "message 3"]
    last_id = full.json()["messages"][-1]["id"]
    assert api.get(f"/api/whatsapp/hub/conversations/{jid(60)}?after={last_id}", headers=h).json()["messages"] == []
    older = api.get(f"/api/whatsapp/hub/conversations/{jid(60)}?before={last_id}", headers=h).json()["messages"]
    assert [m["body"] for m in older] == ["message 1", "message 2"]


def test_the_inbox_still_lists_chats_with_their_total_and_names_number_only_chats_in_the_background(api, env):
    run(env[1].clients.insert_one({"company_id": CO, "company_name": "Background Client", "phone": "9825020070"}))
    chat(env, CO, 70, "919825020070")
    out = api.get("/api/whatsapp/hub/inbox?limit=500", headers=headers(env[2], f"{CO}-admin"))
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["total"] >= 1 and len(body["contacts"]) == body["total"] and all("display_name" in c for c in body["contacts"])
    from backend import whatsapp_hub as hub
    assert hub._CRM_FILL_AT, "a page load should have scheduled the naming of number-only chats"


def test_times_in_the_live_event_look_like_the_times_the_server_otherwise_sends(api, env):
    """The page adds the "Z" to a time itself; a time ending "+00:00" made the new bubble and the chat row show no time."""
    from backend import whatsapp_hub as hub

    q = _page(CO)
    try:
        api.post(URL + "message", json={"session_id": S1, "jid": jid(70), "message_id": "tm-70", "body": "time check", "timestamp": 1765950000})
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        live = events[0]["data"]
        h = headers(env[2], f"{CO}-admin")
        fetched = api.get(f"/api/whatsapp/hub/conversations/{jid(70)}", headers=h).json()["messages"][0]
        assert live["message"]["timestamp"] == fetched["timestamp"]                      # same text as a normal load
        for value in (live["message"]["timestamp"], live["contact"]["last_message_at"], live["contact"]["latest_message"]["timestamp"]):
            assert not value.endswith(("Z", "+00:00")) and "+" not in value
    finally:
        hub._sse_queues.remove(q)
