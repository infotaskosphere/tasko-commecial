"""WhatsApp Hub: profile pictures of people and groups.

The page asks for the pictures of the chats on screen. A picture is fetched from WhatsApp once, kept with the company's
data and shown through a signed link; WhatsApp is not asked again every time the page opens."""
import base64
import time

import pytest

pytest.importorskip("mongomock_motor")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "hav", "haw"
S1, S2 = "wa_av_1", "wa_av_2"
URL = "/api/whatsapp/hub/webhook/"
API = "/api/whatsapp/hub"
JPEG = b"\xff\xd8\xff\xe0" + b"profile-picture-bytes" * 20


@pytest.fixture(scope="module")
def env():
    with swapped_database("hub_av") as e:
        raw = e[1]
        for co, name in ((CO, "Avatar Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": True}}))
        run(raw.whatsapp_sessions.insert_many([{"session_id": S1, "company_id": CO}, {"session_id": S2, "company_id": CO2}]))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


class Bridge:
    """Stands in for the WhatsApp bridge and counts every question put to it."""
    def __init__(self):
        self.calls = []
        self.answers = {}      # jid -> dict | Exception
        self.default = {"found": True, "mime": "image/jpeg", "b64": base64.b64encode(JPEG).decode()}

    async def get(self, path, retries=3):
        self.calls.append(path)
        jid = path.split("/contacts/")[1].rsplit("/profile-pic-image", 1)[0].replace("%40", "@")
        a = self.answers.get(jid, self.default)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture()
def bridge(monkeypatch):
    b = Bridge()
    monkeypatch.setattr("backend.whatsapp_integration._bridge_get", b.get)
    monkeypatch.setattr("backend.whatsapp_hub._AVATAR_GAP", 0)
    return b


def person(n):
    return f"9198260{n:05d}@s.whatsapp.net"


def group(n):
    return f"1203631{n:05d}@g.us"


def receive(api, jid, session=S1, is_group=False, n=0):
    body = {"session_id": session, "jid": jid, "message_id": f"{jid}-{time.time_ns()}", "body": "hi", "timestamp": 1766000000 + n}
    if is_group:
        body.update({"is_group": True, "group_subject": f"Group {jid[:12]}"})
    assert api.post(URL + "message", json=body).status_code == 200


def who(env, user="admin", co=CO):
    return headers(env[2], f"{co}-{user}")


def ask(api, env, jids, user="admin", co=CO):
    r = api.post(f"{API}/avatars", json={"jids": jids}, headers=who(env, user, co))
    assert r.status_code == 200, r.text
    return r.json()["avatars"]


def inbox(api, env, co=CO):
    return {r["jid"]: r for r in api.get(f"{API}/inbox", headers=who(env, "admin", co)).json()["contacts"]}


def test_a_picture_is_fetched_kept_and_shown_in_the_chat_list(api, env, bridge):
    receive(api, person(1))
    assert inbox(api, env)[person(1)]["profile_pic_url"] is None             # nothing yet
    got = ask(api, env, [person(1)])
    link = got[person(1)]
    assert link and link.startswith("/whatsapp/hub/media/avatar__")
    assert len(bridge.calls) == 1 and "profile-pic-image" in bridge.calls[0] and S1 in bridge.calls[0]
    shown = api.get("/api" + link)                                           # the link works without a login, like a chat photo
    assert shown.status_code == 200 and shown.content == JPEG
    assert shown.headers["content-type"] == "image/jpeg" and "private" in shown.headers["cache-control"]
    assert inbox(api, env)[person(1)]["profile_pic_url"] == link              # and the chat list now carries it


def test_a_group_picture_works_the_same_way(api, env, bridge):
    receive(api, group(1), is_group=True)
    link = ask(api, env, [group(1)])[group(1)]
    assert link and api.get("/api" + link).content == JPEG


def test_the_second_look_does_not_ask_whatsapp_again(api, env, bridge):
    first = ask(api, env, [person(1), group(1)])
    assert bridge.calls == []                                                 # both were kept a moment ago
    assert first[person(1)] and first[group(1)]


def test_a_chat_with_no_picture_is_remembered_for_two_days(api, env, bridge):
    receive(api, person(2))
    bridge.answers[person(2)] = {"found": False, "reason": "none"}
    assert ask(api, env, [person(2)]) == {person(2): None}
    assert len(bridge.calls) == 1
    assert ask(api, env, [person(2)]) == {person(2): None}
    assert len(bridge.calls) == 1                                             # not asked again
    run(env[1].whatsapp_hub_contacts.update_one({"jid": person(2)}, {"$set": {"avatar_checked": time.time() - 3 * 86400}}))
    bridge.answers[person(2)] = bridge.default
    assert ask(api, env, [person(2)])[person(2)]                              # three days on, it is asked again, and now there is one
    assert len(bridge.calls) == 2


def test_a_picture_is_looked_up_again_after_a_week_and_an_unchanged_one_is_not_kept_twice(api, env, bridge, monkeypatch):
    from backend import file_store
    stored = []
    real = file_store.put_file

    async def counting(data, **kw):
        stored.append(kw["name"])
        return await real(data, **kw)

    monkeypatch.setattr(file_store, "put_file", counting)
    run(env[1].whatsapp_hub_contacts.update_one({"jid": person(1)}, {"$set": {"avatar_checked": time.time() - 8 * 86400}}))
    ask(api, env, [person(1)])
    assert len(bridge.calls) == 1 and stored == []                            # asked again, same picture, nothing new kept
    changed = base64.b64encode(JPEG + b"new").decode()
    bridge.answers[person(1)] = {"found": True, "mime": "image/jpeg", "b64": changed}
    run(env[1].whatsapp_hub_contacts.update_one({"jid": person(1)}, {"$set": {"avatar_checked": time.time() - 8 * 86400}}))
    link = ask(api, env, [person(1)])[person(1)]
    assert len(stored) == 1 and api.get("/api" + link).content == JPEG + b"new"


def test_a_picture_that_was_taken_down_is_no_longer_shown(api, env, bridge):
    bridge.answers[group(1)] = {"found": False, "reason": "none"}
    run(env[1].whatsapp_hub_contacts.update_one({"jid": group(1)}, {"$set": {"avatar_checked": time.time() - 8 * 86400}}))
    assert ask(api, env, [group(1)]) == {group(1): None}
    assert inbox(api, env)[group(1)]["profile_pic_url"] is None


def test_a_failure_is_not_taken_as_no_picture_and_is_retried_after_a_few_minutes(api, env, bridge):
    receive(api, person(3))
    bridge.answers[person(3)] = HTTPException(503, "No session")
    assert ask(api, env, [person(3)]) == {}                                    # left out, so the page asks again later
    assert len(bridge.calls) == 1
    assert ask(api, env, [person(3)]) == {person(3): None}                     # not hammered
    assert len(bridge.calls) == 1
    run(env[1].whatsapp_hub_contacts.update_one({"jid": person(3)}, {"$set": {"avatar_retry_after": time.time() - 1}}))
    bridge.answers[person(3)] = bridge.default
    assert ask(api, env, [person(3)])[person(3)]


@pytest.mark.parametrize("n,answer", enumerate([
    {"found": True, "mime": "text/html", "b64": base64.b64encode(b"<script>x</script>").decode()},
    {"found": True, "mime": "image/svg+xml", "b64": base64.b64encode(b"<svg/>").decode()},
    {"found": True, "mime": "image/jpeg", "b64": "%%%not base64%%%"},
    {"found": True, "mime": "image/jpeg", "b64": ""},
    {"found": True, "mime": "image/jpeg", "b64": base64.b64encode(b"x" * (400 * 1024 + 1)).decode()},
    {"found": False, "reason": "error"},
    "garbage",
]))
def test_an_answer_that_is_not_a_small_picture_is_never_kept(api, env, bridge, n, answer):
    jid = person(50 + n)  # one contact per case; hash() changes per run and made cases share a contact
    receive(api, jid)
    bridge.answers[jid] = answer
    assert ask(api, env, [jid]) == {}
    row = run(env[1].whatsapp_hub_contacts.find_one({"jid": jid}))
    assert not row.get("avatar_ref")


def test_what_may_be_asked_is_limited_and_checked(api, env, bridge):
    assert api.post(f"{API}/avatars", json="nope", headers=who(env)).json() == {"avatars": {}}
    assert api.post(f"{API}/avatars", content=b"not json", headers=who(env)).json() == {"avatars": {}}
    assert api.post(f"{API}/avatars", json={"jids": "x@y"}, headers=who(env)).json() == {"avatars": {}}
    junk = ["", "no-at-sign", "a@", 5, None, "x" * 200 + "@s.whatsapp.net"]
    assert ask(api, env, junk) == {}
    assert ask(api, env, [person(900)]) == {person(900): None}                 # a chat that does not exist: nothing, no question to WhatsApp
    assert bridge.calls == []
    many = [person(1000 + i) for i in range(40)]
    for j in many:
        receive(api, j)
    answered = ask(api, env, many)
    assert len(answered) == 15 and len(bridge.calls) == 15                     # only the first fifteen are looked at


def test_one_firm_never_gets_another_firms_pictures(api, env, bridge):
    receive(api, person(2000), session=S2)
    link_b = ask(api, env, [person(2000)], co=CO2)[person(2000)]
    assert link_b and S2 in bridge.calls[-1]
    calls = len(bridge.calls)
    assert ask(api, env, [person(2000)], co=CO) == {person(2000): None}        # firm one has no such chat
    assert len(bridge.calls) == calls
    assert all(r["profile_pic_url"] != link_b for r in inbox(api, env, CO).values())
    mine = api.get("/api" + ask(api, env, [person(1)], co=CO)[person(1)])
    assert mine.content in (JPEG, JPEG + b"new")
    other_name = link_b.split("?")[0].rsplit("/", 1)[1]
    stolen = api.get(f"/api/whatsapp/hub/media/{other_name}?" + ask(api, env, [person(1)])[person(1)].split("?", 1)[1])   # firm one's signature on firm two's file
    assert stolen.status_code in (401, 404)


def test_access_is_required_and_nothing_internal_is_sent(api, env, bridge):
    assert api.post(f"{API}/avatars", json={"jids": [person(1)]}).status_code in (401, 403)
    run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": False}}))
    try:
        assert api.post(f"{API}/avatars", json={"jids": [person(1)]}, headers=who(env, "viewer")).status_code == 403
    finally:
        run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$set": {"wa_hub_access": True}}))
    for r in inbox(api, env).values():
        assert not any(k in r for k in ("avatar_ref", "avatar_checked", "avatar_retry_after"))
    c = api.get(f"{API}/conversations/{person(1)}", headers=who(env)).json()["contact"]
    assert not any(k in c for k in ("avatar_ref", "avatar_checked", "avatar_retry_after"))
    assert c["profile_pic_url"] and c["profile_pic_url"].startswith("/whatsapp/hub/media/avatar__")


def test_a_new_message_does_not_lose_the_kept_picture(api, env, bridge):
    before = inbox(api, env)[person(1)]["profile_pic_url"]
    receive(api, person(1), n=99)
    assert inbox(api, env)[person(1)]["profile_pic_url"] == before and before
