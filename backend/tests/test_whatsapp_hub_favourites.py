"""WhatsApp Hub: favourite groups.

Each person stars their own groups. The Favourites tab asks the server for them directly (the chat list only holds the
newest few hundred chats, so a quiet group would otherwise drop out), and nobody is ever told who else starred a chat."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "hfx", "hfy"
S1, S2 = "wa_fav_1", "wa_fav_2"
URL = "/api/whatsapp/hub/webhook/"
API = "/api/whatsapp/hub"


@pytest.fixture(scope="module")
def env():
    with swapped_database("hub_fav") as e:
        raw = e[1]
        for co, name in ((CO, "Fav Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": True}}))   # a second person with Hub access
        run(raw.whatsapp_sessions.insert_many([{"session_id": S1, "company_id": CO}, {"session_id": S2, "company_id": CO2}]))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def gid(n):
    return f"1203630{n:05d}@g.us"


def person(n):
    return f"9198250{n:05d}@s.whatsapp.net"


def receive_group(api, n, ts, session=S1):
    r = api.post(URL + "message", json={"session_id": session, "jid": gid(n), "message_id": f"g{n}-{session}-{ts}", "body": f"hello {n}",
                                        "timestamp": ts, "is_group": True, "group_subject": f"Group {n}"})
    assert r.status_code == 200, r.text


def receive_person(api, n, ts):
    r = api.post(URL + "message", json={"session_id": S1, "jid": person(n), "message_id": f"p{n}", "body": "hi", "timestamp": ts})
    assert r.status_code == 200, r.text


def who(env, co="admin", c=CO):
    return headers(env[2], f"{c}-{co}")


def inbox(api, env, co="admin", c=CO, **q):
    r = api.get(f"{API}/inbox", params=q, headers=who(env, co, c))
    assert r.status_code == 200, r.text
    return r.json()["contacts"]


def star(api, env, jid, on=True, co="admin", c=CO, **extra):
    return api.patch(f"{API}/conversations/{jid}/favorite", json={"favorite": on, **extra}, headers=who(env, co, c))


def test_a_group_can_be_starred_and_shows_in_the_favourites_list(api, env):
    for n in (1, 2, 3):
        receive_group(api, n, 1765950000 + n)
    assert star(api, env, gid(2)).json() == {"ok": True, "favorite": True}
    rows = inbox(api, env)
    flags = {r["jid"]: r["favorite"] for r in rows}
    assert flags[gid(2)] is True and flags[gid(1)] is False and flags[gid(3)] is False
    only = inbox(api, env, favorites_only="true")
    assert [r["jid"] for r in only] == [gid(2)]


def test_a_quiet_favourite_is_found_even_when_the_normal_list_would_not_reach_it(api, env):
    for n in range(10, 16):
        receive_group(api, n, 1765960000 + n)            # newer chats push group 2 down the list
    assert star(api, env, gid(2)).json()["favorite"] is True
    newest_two = [r["jid"] for r in inbox(api, env, limit=2)]
    assert gid(2) not in newest_two                      # the normal list, cut to the newest chats, no longer reaches it
    assert [r["jid"] for r in inbox(api, env, favorites_only="true", limit=2)] == [gid(2)]


def test_favourites_are_newest_first_and_can_be_removed(api, env):
    assert star(api, env, gid(12)).status_code == 200
    assert [r["jid"] for r in inbox(api, env, favorites_only="true")] == [gid(12), gid(2)]
    assert star(api, env, gid(12), on=False).json() == {"ok": True, "favorite": False}
    assert [r["jid"] for r in inbox(api, env, favorites_only="true")] == [gid(2)]
    assert star(api, env, gid(12), on=False).status_code == 200      # un-starring twice is harmless
    assert star(api, env, gid(2)).status_code == 200                 # starring twice is harmless
    assert [r["jid"] for r in inbox(api, env, favorites_only="true")] == [gid(2)]


def test_each_person_has_their_own_favourites(api, env):
    assert star(api, env, gid(3)).status_code == 200                 # admin
    mine = {r["jid"] for r in inbox(api, env, favorites_only="true")}
    assert mine == {gid(2), gid(3)}
    other = inbox(api, env, co="viewer", favorites_only="true")      # a second person in the same firm
    assert other == []
    assert all(r["favorite"] is False for r in inbox(api, env, co="viewer"))
    assert star(api, env, gid(14), co="viewer").status_code == 200
    assert [r["jid"] for r in inbox(api, env, co="viewer", favorites_only="true")] == [gid(14)]
    assert gid(14) not in {r["jid"] for r in inbox(api, env, favorites_only="true")}


def test_nobody_is_told_who_else_starred_a_chat(api, env):
    for co in ("admin", "viewer"):
        for r in inbox(api, env, co=co):
            assert "favorited_by" not in r
    r = api.get(f"{API}/conversations/{gid(2)}", headers=who(env))
    assert r.status_code == 200
    contact = r.json()["contact"]
    assert "favorited_by" not in contact and contact["favorite"] is True
    r = api.get(f"{API}/conversations/{gid(2)}", headers=who(env, "viewer"))
    assert "favorited_by" not in r.json()["contact"] and r.json()["contact"]["favorite"] is False
    assert f"{CO}-admin" not in r.text and f"{CO}-viewer" not in r.text


def test_a_new_message_does_not_remove_a_favourite(api, env):
    receive_group(api, 2, 1765970000)
    receive_group(api, 2, 1765970100)
    row = [r for r in inbox(api, env) if r["jid"] == gid(2)][0]
    assert row["favorite"] is True and row["unread_count"] >= 2
    assert gid(2) in {r["jid"] for r in inbox(api, env, favorites_only="true")}


def test_one_firm_can_not_star_or_see_the_chats_of_another(api, env):
    receive_group(api, 40, 1765980000, session=S2)                   # a group in the other firm
    assert star(api, env, gid(40)).status_code == 404                # not found in this firm's own data
    assert star(api, env, gid(40), c=CO2).status_code == 200
    assert [r["jid"] for r in inbox(api, env, c=CO2, favorites_only="true")] == [gid(40)]
    assert gid(40) not in {r["jid"] for r in inbox(api, env, favorites_only="true")}


def test_a_chat_that_does_not_exist_is_not_found_and_access_is_still_required(api, env):
    assert star(api, env, gid(999)).status_code == 404
    no_access = api.patch(f"{API}/conversations/{gid(2)}/favorite", json={"favorite": True})
    assert no_access.status_code in (401, 403)
    run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": False}}))
    try:
        assert star(api, env, gid(2), co="viewer").status_code == 403
        assert api.get(f"{API}/inbox", params={"favorites_only": "true"}, headers=who(env, "viewer")).status_code == 403
    finally:
        run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": True}}))


def test_a_message_on_another_number_in_between_does_not_stop_the_star(api, env):
    receive_group(api, 50, 1765990000, session=S1)
    run(env[1].whatsapp_sessions.insert_one({"session_id": "wa_fav_1b", "company_id": CO}))
    receive_group(api, 50, 1765990100, session="wa_fav_1b")          # the chat moves to the second number after the list was loaded
    assert star(api, env, gid(50)).status_code == 200
    rows = [r for r in inbox(api, env) if r["jid"] == gid(50)]
    assert len(rows) == 1 and rows[0]["favorite"] is True
