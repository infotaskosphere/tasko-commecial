"""Documents Depot: the "Choose a group" list is filled by asking the firm's connected WhatsApp number directly,
so it does not depend on the bridge having pushed the groups into the Hub first."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from backend import documents_depot as dd  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "dgx", "dgy"
S1, S2, SOTHER = "wa_111", "wa_222", "wa_other"
G1, G2, G3 = "120363000000000011@g.us", "120363000000000012@g.us", "120363000000000013@g.us"


class Bridge:
    def __init__(self):
        self.sessions = [{"sessionId": S1, "status": "connected"}, {"sessionId": SOTHER, "status": "connected"}]
        self.groups = {S1: [{"jid": G1, "subject": "Sharma Traders - Accounts", "participants": [{"jid": "9825011111@s.whatsapp.net"}], "created_at": 1700000000},
                            {"jid": G2, "subject": "Patel Hardware & CA"}],
                       SOTHER: [{"jid": G3, "subject": "Someone else's group"}]}
        self.calls, self.fail = [], None

    def install(self, mp):
        import backend.whatsapp_integration as wi

        async def sessions():
            return [dict(s) for s in self.sessions]

        async def get(path, retries=3):
            self.calls.append(path)
            if self.fail:
                raise self.fail
            sid = path.split("/")[2]
            return {"groups": [dict(g) for g in self.groups.get(sid, [])]}
        mp.setattr(wi, "_get_cached_sessions", sessions)
        mp.setattr(wi, "_bridge_get", get)
        dd._last_group_pull.clear()


@pytest.fixture(scope="module")
def env():
    with swapped_database("documents_depot_groups") as e:
        raw = e[1]
        for co, name in ((CO, "Groups Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.whatsapp_sessions.insert_many([
            {"session_id": S1, "company_id": CO, "label": "Office"},
            {"session_id": SOTHER, "company_id": CO2, "label": "Other firm"},
        ]))
        run(raw.clients.insert_one({"id": "cl1", "company_id": CO, "company_name": "Sharma Traders Pvt Ltd"}))
        yield e


@pytest.fixture()
def bridge(monkeypatch):
    b = Bridge()
    b.install(monkeypatch)
    return b


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def opts(api, env, refresh=False, who="admin", co=CO):
    r = api.get("/api/documents-depot/groups/options" + ("?refresh=true" if refresh else ""), headers=H(env, who, co))
    assert r.status_code == 200, r.text
    return r.json()


def test_empty_hub_is_filled_from_the_connected_number(api, env, bridge):
    o = opts(api, env)
    assert {g["jid"] for g in o["groups"]} == {G1, G2}
    assert {g["name"] for g in o["groups"]} == {"Sharma Traders - Accounts", "Patel Hardware & CA"}
    assert all(g["session_id"] == S1 for g in o["groups"]) and o["groups_problem"] is None
    assert bridge.calls == [f"/sessions/{S1}/groups"]                      # only this firm's number was asked
    # saved for this firm only, so the Hub inbox and linking both see them
    assert len(run(env[1].whatsapp_hub_contacts.find({"company_id": CO, "is_group": True}).to_list(50))) == 2
    assert run(env[1].whatsapp_hub_contacts.count_documents({"company_id": CO2})) == 0
    assert run(env[1].whatsapp_hub_groups.count_documents({"company_id": CO})) == 2


def test_other_firm_never_sees_these_groups_or_uses_this_number(api, env, bridge):
    opts(api, env)                                                          # firm 1 stores its groups
    bridge.calls.clear()
    o2 = opts(api, env, co=CO2)
    assert {g["jid"] for g in o2["groups"]} == {G3}
    assert bridge.calls == [f"/sessions/{SOTHER}/groups"]


def test_a_group_added_later_shows_after_refresh_but_not_every_second(api, env, bridge):
    opts(api, env, refresh=True)
    bridge.groups[S1].append({"jid": "120363000000000099@g.us", "subject": "Brand new group"})
    bridge.calls.clear()
    assert "Brand new group" not in {g["name"] for g in opts(api, env, refresh=True)["groups"]}      # asked a moment ago: not asked again
    assert bridge.calls == []
    dd._last_group_pull.clear()
    assert "Brand new group" in {g["name"] for g in opts(api, env, refresh=True)["groups"]}
    assert len(bridge.calls) == 1


def test_number_not_connected_says_so_in_plain_words(api, env, bridge):
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": CO}))
    bridge.sessions = [{"sessionId": S1, "status": "disconnected"}]
    o = opts(api, env)
    assert o["groups"] == [] and "not connected" in o["groups_problem"] and bridge.calls == []


def test_no_number_set_up_says_so(api, env, bridge):
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": "dgz"}))
    seed = env[1].whatsapp_sessions
    run(seed.update_one({"session_id": S1}, {"$set": {"company_id": "dgz"}}))      # the number is no longer this firm's
    try:
        o = opts(api, env)
        assert o["groups"] == [] and "No WhatsApp number is set up" in o["groups_problem"]
    finally:
        run(seed.update_one({"session_id": S1}, {"$set": {"company_id": CO}}))


def test_bridge_error_is_explained_and_never_breaks_the_page(api, env, bridge):
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": CO}))
    bridge.fail = HTTPException(502, "WA bridge error: boom")
    o = opts(api, env)
    assert o["groups"] == [] and "did not give its group list" in o["groups_problem"] and "boom" in o["groups_problem"]


def test_zero_groups_on_a_working_number(api, env, bridge):
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": CO}))
    bridge.groups[S1] = []
    o = opts(api, env)
    assert o["groups"] == [] and "not in any group" in o["groups_problem"]


def test_legacy_number_with_no_company_but_added_by_this_firms_user(api, env, bridge):
    """Older numbers were saved without a company; they still belong to the user who added them."""
    run(env[1].whatsapp_hub_contacts.delete_many({"company_id": CO}))
    admin = run(env[1].users.find_one({"id": f"{CO}-admin"}, {"_id": 0, "id": 1}))
    run(env[1].whatsapp_sessions.update_one({"session_id": S1}, {"$set": {"company_id": "", "added_by": admin["id"]}}))
    try:
        assert {g["jid"] for g in opts(api, env)["groups"]} == {G1, G2}
    finally:
        run(env[1].whatsapp_sessions.update_one({"session_id": S1}, {"$set": {"company_id": CO}, "$unset": {"added_by": ""}}))


def test_only_admin_or_manager_may_load_options(api, env, bridge):
    assert api.get("/api/documents-depot/groups/options", headers=H(env, "viewer")).status_code == 403
