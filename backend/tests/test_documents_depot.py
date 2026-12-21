"""Documents Depot: WhatsApp group requests answered from the client's own Drive folder, with three document lists
(Send automatically / Staff approves first / Admin only) enforced on the server."""
import time

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import documents_depot as dd  # noqa: E402
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "ddx", "ddy"
GROUP = "120363000000000001@g.us"
SESSION = "wa_test_session"
RULES = dd.default_rules()


def F(fid, name, path=(), size="1000", mime="application/pdf"):
    return {"id": fid, "name": name, "mimeType": mime, "size": size, "modifiedTime": "2026-01-01T00:00:00Z", "path": list(path)}


TREE = [
    F("f_gstcert", "GST Registration Certificate.pdf", ["Compliance"]),
    F("f_pan1", "PAN Card - Sharma Traders.pdf", ["KYC"]),
    F("f_pan2", "PAN Card - Director.pdf", ["KYC"]),
    F("f_g3b_sep", "GSTR3B Sep 2025.pdf", ["GST", "Returns"]),
    F("f_g3b_oct", "GSTR3B Oct 2025.pdf", ["GST", "Returns"]),
    F("f_g3b_nov", "GSTR3B Nov 2025.pdf", ["GST", "Returns"]),
    F("f_bank", "Statement Oct.pdf", ["Banking", "Bank Statements"]),
    F("f_bs", "Balance Sheet 2024-25.pdf", ["Restricted", "Final"]),
    F("f_udyam", "Udyam Certificate.pdf", ["Compliance"]),
    F("f_hidden", "Udyam Certificate Old.pdf", ["Compliance"]),
    F("f_big", "ITR 2024-25 Acknowledgement.pdf", ["IT"], size=str(40 * 1024 * 1024)),
    F("f_lease", "Lease deed Shop 4.pdf", ["Agreements"]),
]
OUTSIDE = F("f_outside", "Other client PAN.pdf", ["X"])


class Fake:
    def __init__(self):
        self.media, self.text = [], []
        self.tree = list(TREE)

    def install(self, mp):
        mp.setattr(dd, "_list_tree_sync", lambda root: {"files": [dict(f) for f in self.tree], "capped": False})
        dd._TREE_CACHE.clear()

        def meta(fid, root):
            for f in self.tree:
                if f["id"] == fid:
                    return dict(f)
            return None
        mp.setattr(dd, "_meta_sync", meta)

        def dl(fid, root, max_bytes):
            f = next(x for x in self.tree if x["id"] == fid)
            if int(f["size"]) > max_bytes:
                raise ValueError("too_big")
            return b"%PDF-fake", "application/pdf", f["name"]
        mp.setattr(dd, "_download_sync", dl)

        import backend.whatsapp_integration as wi

        async def media(path, payload, *a, **k):
            assert path == "/send-media-base64" and payload["base64"]
            self.media.append((payload["sessionId"], payload["to"], payload["filename"]))
            return {"success": True, "messageId": f"out{len(self.media)}"}
        mp.setattr(wi, "_bridge_post_large", media)

        async def text(path, payload, *a, **k):
            assert path == "/send"
            self.text.append((payload["sessionId"], payload["to"], payload["message"]))
            return {"success": True, "messageId": f"txt{len(self.text)}"}
        mp.setattr(wi, "_bridge_post", text)

        async def sendable(user, session_id):
            return session_id
        mp.setattr(wi, "resolve_sendable_session", sendable)


@pytest.fixture(autouse=True)
def _office_open_and_no_guide_post(monkeypatch):
    """These tests are about answering requests: keep the office open and do not post the group guide on linking.
    Office hours and the guide message have their own tests in test_documents_depot_guide.py."""
    monkeypatch.setattr(dd, "in_office", lambda g, now=None: True)
    monkeypatch.setitem(dd.DEFAULT_GUIDE, "auto_post_new", False)


@pytest.fixture(scope="module")
def env():
    with swapped_database("documents_depot") as e:
        raw = e[1]
        for co, name in ((CO, "Depot Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        # the viewer is staff with the platform default permissions (may open Documents); "noaccess" has it switched off
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {}}}))
        base = run(raw.users.find_one({"id": f"{CO}-viewer"}, {"_id": 0}))
        run(raw.users.insert_one({**base, "id": f"{CO}-noaccess", "email": f"noaccess@{CO}.test", "permissions": {"can_view_documents": False}}))
        run(raw.clients.insert_many([
            {"id": "cl1", "company_id": CO, "company_name": "Sharma Traders Pvt Ltd", "drive_folder_id": "ROOT", "drive_folder_name": "Sharma Traders",
             "contact_persons": [{"name": "Ramesh Sharma", "phone": "+91 98250 11111"}, {"name": "Accounts", "phone": "98250 22222"}]},
            {"id": "cl2", "company_id": CO, "company_name": "No Folder Co"},
            {"id": "o1", "company_id": CO2, "company_name": "Other Firm Client", "drive_folder_id": "ROOT2"},
        ]))
        run(raw.whatsapp_hub_contacts.insert_many([
            {"company_id": CO, "jid": GROUP, "display_name": "Sharma Traders - Accounts", "is_group": True, "session_id": SESSION},
            {"company_id": CO, "jid": "120363000000000002@g.us", "display_name": "Another Group", "is_group": True, "session_id": SESSION},
            {"company_id": CO2, "jid": "120363999@g.us", "display_name": "Other firm group", "is_group": True, "session_id": "wa_other"},
        ]))
        yield e


@pytest.fixture()
def fake(monkeypatch):
    f = Fake()
    f.install(monkeypatch)
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    return f


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def feed(text, sender="9825011111", mid=None, jid=GROUP, name="Ramesh Sharma"):
    tok = set_authenticated_company(CO)
    try:
        return run(dd.handle_group_message(session_id=SESSION, jid=jid, message_id=mid or f"m{time.time_ns()}", sender_phone=sender,
                                           sender_name=name, text=text, group_subject="Sharma Traders - Accounts"))
    finally:
        reset_authenticated_company(tok)


# ───────────────────────── pure logic ─────────────────────────

def test_requests_are_recognised_and_chatter_is_not():
    for t in ("please send GST registration certificate", "Need PAN card copy", "GSTR-3B for October bhej do", "pls share balance sheet 2024-25"):
        assert dd.looks_like_request(t, RULES), t
    for t in ("Good morning sir", "Payment done, please check", "ok thanks", "call me", "send me your location"):
        assert not dd.looks_like_request(t, RULES), t


def test_document_type_and_period_are_read_from_the_message():
    types = dd.doc_types_in("please send GSTR-3B for October 2025 and the bank statement", RULES)
    assert {t["id"] for t in types} == {"gst_returns", "bank"}
    p = dd.period_in("GSTR-3B for October, balance sheet 2024-25")
    assert p["months"] == ["oct"] and p["fy"] == "2024-25"
    assert dd.period_in("ITR AY 24-25")["fy"] == "2024-25" or dd.period_in("ITR fy 24-25")["fy"] == "2024-25"
    assert dd.period_in("may i have the PAN")["months"] == []


def test_strictest_list_wins_for_a_file():
    safe = dd.default_rules()
    t, why = dd.file_tier(F("a", "Bank statement.pdf", ["Docs"]), safe, set())
    assert (t, why) == ("admin", "listed")
    assert dd.file_tier(F("a", "PAN Card.pdf", ["KYC"]), safe, set())[0] == "auto"
    assert dd.file_tier(F("a", "PAN Card.pdf", ["Restricted"]), safe, set()) == ("admin", "restricted_folder")
    assert dd.file_tier(F("a", "PAN Card.pdf", ["KYC"]), safe, {"a"}) == ("admin", "hidden_in_portal")
    # a file on two lists takes the stricter one
    assert dd.file_tier(F("a", "PAN card and bank statement.pdf"), safe, set())[0] == "admin"
    # a file on no list is never automatic
    assert dd.file_tier(F("a", "Holiday photo.pdf"), safe, set()) == ("approve", "unlisted")
    safe["safety"]["unlisted"] = "admin"
    assert dd.file_tier(F("a", "Holiday photo.pdf"), safe, set())[0] == "admin"
    safe["safety"]["restricted_folder"] = False
    assert dd.file_tier(F("a", "PAN Card.pdf", ["Restricted"]), safe, set())[0] == "auto"


def test_the_request_can_make_a_file_stricter_but_never_weaker():
    types = dd.doc_types_in("send the bank statement for October", RULES)
    cands = dd.rank_files([F("x", "Oct 2025 statement of account scan.pdf")], types, ["october"], dd.period_in("October"), RULES, set())
    assert cands and cands[0]["tier"] == "admin"
    cands = dd.rank_files([F("p", "PAN Card.pdf", ["Restricted"])], dd.doc_types_in("send pan card", RULES), [], {"months": [], "fy": None}, RULES, set())
    assert cands[0]["tier"] == "admin"


def test_month_and_year_choose_the_right_file():
    types = dd.doc_types_in("GSTR-3B for October 2025", RULES)
    cands = dd.rank_files([dict(f) for f in TREE], types, [], dd.period_in("GSTR-3B for October 2025"), RULES, set())
    assert cands[0]["file_id"] == "f_g3b_oct" and cands[0]["score"] - cands[1]["score"] >= dd.CLEAR_GAP


def test_rules_are_cleaned_and_a_clash_keeps_the_stricter_list():
    c = dd.clean_rules({"lists": {"auto": [{"label": "PAN card"}, {"label": "Photos"}], "admin": [{"label": "pan  CARD"}], "approve": []},
                        "safety": {"unlisted": "nonsense", "max_file_mb": 999}})
    assert [i["label"] for i in c["lists"]["admin"]] == ["pan CARD"] and [i["label"] for i in c["lists"]["auto"]] == ["Photos"]
    assert c["safety"]["unlisted"] == "approve" and c["safety"]["max_file_mb"] == 18
    assert "Photos" in c["lists"]["auto"][0]["keywords"]


# ───────────────────────── groups ─────────────────────────

def test_staff_without_documents_access_is_refused_everywhere(api, env, fake):
    for path in ("/groups", "/requests", "/rules"):
        assert api.get("/api/documents-depot" + path, headers=H(env, "noaccess")).status_code == 403, path
    assert api.post("/api/documents-depot/requests/x/send", json={"file_id": "f"}, headers=H(env, "noaccess")).status_code == 403


def test_only_admin_or_manager_links_a_group_and_it_needs_someone_who_may_ask(api, env, fake):
    body = {"group_jid": GROUP, "client_id": "cl1", "requesters": [{"name": "Ramesh Sharma", "phone": "+91 98250 11111"}]}
    assert api.post("/api/documents-depot/groups", json=body, headers=H(env, "viewer")).status_code == 403
    assert api.post("/api/documents-depot/groups", json={**body, "requesters": []}, headers=H(env)).status_code == 400
    assert api.post("/api/documents-depot/groups", json={**body, "group_jid": "123@s.whatsapp.net"}, headers=H(env)).status_code == 400
    opts = api.get("/api/documents-depot/groups/options", headers=H(env)).json()
    assert {g["jid"] for g in opts["groups"]} == {GROUP, "120363000000000002@g.us"}      # not the other firm's group
    assert [p["phone"] for p in next(c for c in opts["clients"] if c["id"] == "cl1")["people"]] == ["9825011111", "9825022222"]
    assert "o1" not in {c["id"] for c in opts["clients"]}
    r = api.post("/api/documents-depot/groups", json=body, headers=H(env))
    assert r.status_code == 201, r.text
    assert r.json()["watching"] is True and r.json()["session_id"] == SESSION and r.json()["requesters"][0]["phone"] == "9825011111"
    assert api.post("/api/documents-depot/groups", json=body, headers=H(env)).status_code == 409
    items = api.get("/api/documents-depot/groups", headers=H(env, "viewer")).json()
    assert items["can_manage"] is False and len(items["items"]) == 1 and items["items"][0]["drive_folder_name"] == "Sharma Traders"
    assert api.get("/api/documents-depot/groups", headers=H(env, co=CO2)).json()["items"] == []


def test_folder_status_and_set_folder_never_overwrites(api, env, fake):
    gid = api.get("/api/documents-depot/groups", headers=H(env)).json()["items"][0]["id"]
    d = api.get(f"/api/documents-depot/groups/{gid}/folder", headers=H(env)).json()
    assert d == {"status": "found", "files": len(TREE), "capped": False, "name": "Sharma Traders"}
    assert api.post(f"/api/documents-depot/groups/{gid}/folder", json={"folder_id_or_url": "NEW"}, headers=H(env)).status_code == 409


# ───────────────────────── requests ─────────────────────────

def test_a_message_from_someone_not_listed_or_a_group_not_watched_does_nothing(api, env, fake):
    assert feed("please send PAN card", sender="9000000000") is None
    gid = api.get("/api/documents-depot/groups", headers=H(env)).json()["items"][0]["id"]
    assert api.patch(f"/api/documents-depot/groups/{gid}/watching", json={"watching": False}, headers=H(env, "viewer")).status_code == 403
    assert api.patch(f"/api/documents-depot/groups/{gid}/watching", json={"watching": False}, headers=H(env)).status_code == 200
    assert feed("please send GST registration certificate") is None
    assert api.patch(f"/api/documents-depot/groups/{gid}/watching", json={"watching": True}, headers=H(env)).status_code == 200
    assert run(env[1].depot_requests.count_documents({})) == 0 and fake.media == []


def test_one_clear_match_on_the_automatic_list_is_sent_without_approval(api, env, fake):
    r = feed("please send GST registration certificate", mid="auto1")
    assert r["status"] == "auto_sent" and fake.media == [(SESSION, GROUP, "GST Registration Certificate.pdf")]
    assert run(env[1].depot_audit.count_documents({"action": "auto_sent"})) == 1
    assert run(env[1].whatsapp_hub_messages.count_documents({"sent_by": "documents_depot", "direction": "out"})) == 1
    # the same WhatsApp message arriving twice makes one request
    assert feed("please send GST registration certificate", mid="auto1") is None
    assert run(env[1].depot_requests.count_documents({"message_id": "auto1"})) == 1 and len(fake.media) == 1


def test_two_matching_files_are_never_sent_on_their_own(api, env, fake):
    r = feed("need PAN card copy", mid="pan1")
    assert r["status"] == "pending" and len(r["candidates"]) == 2 and r["suggested_file_id"] is None and fake.media == []


def test_staff_approval_sends_the_best_match_once(api, env, fake):
    r = feed("pls send GSTR-3B for October 2025", mid="g3b1")
    assert r["status"] == "pending" and r["tier"] == "approve" and r["suggested_file_id"] == "f_g3b_oct" and fake.media == []
    q = api.get("/api/documents-depot/requests", headers=H(env, "viewer")).json()
    card = next(x for x in q["items"] if x["id"] == r["id"])
    assert card["tags"] == ["GST returns", "October"] and card["candidates"][0]["name"] == "GSTR3B Oct 2025.pdf"
    ok = api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_g3b_oct"}, headers=H(env, "viewer"))
    assert ok.status_code == 200 and fake.media == [(SESSION, GROUP, "GSTR3B Oct 2025.pdf")]
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_g3b_oct"}, headers=H(env, "viewer")).status_code == 409
    row = run(env[1].depot_audit.find_one({"action": "sent", "request_id": r["id"]}))
    assert row["by_name"] and row["file_name"] == "GSTR3B Oct 2025.pdf"


def test_admin_only_request_staff_cannot_see_or_send_and_the_group_gets_a_portal_link(api, env, fake):
    r = feed("please send bank statement for October", mid="bank1")
    assert r["admin_only"] is True and r["tier"] == "admin"
    assert len(fake.text) == 1 and "https://app.example.test/client-portal" in fake.text[0][2] and fake.media == []
    staff = next(x for x in api.get("/api/documents-depot/requests", headers=H(env, "viewer")).json()["items"] if x["id"] == r["id"])
    assert all(c["locked"] and c["name"] is None and c["file_id"] is None for c in staff["candidates"]) and staff["suggested_file_id"] is None
    assert "f_bank" not in str(staff) and "Statement Oct" not in str(staff)
    # staff cannot send it by any route, including by naming a file themselves
    for fid in ("f_bank", "f_g3b_oct", "f_lease"):
        assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": fid}, headers=H(env, "viewer")).status_code == 403
    assert fake.media == []
    admin = next(x for x in api.get("/api/documents-depot/requests", headers=H(env)).json()["items"] if x["id"] == r["id"])
    assert admin["candidates"][0]["name"] == "Statement Oct.pdf"
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_bank"}, headers=H(env)).status_code == 200
    assert fake.media == [(SESSION, GROUP, "Statement Oct.pdf")]
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_bank"}, headers=H(env)).status_code == 409


def test_a_file_in_a_restricted_folder_is_admin_only_even_when_asked_politely(api, env, fake):
    r = feed("send the balance sheet 2024-25", mid="bs1")
    assert r["candidates"][0]["file_id"] == "f_bs" and r["candidates"][0]["tier"] == "admin" and r["admin_only"] is True
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_bs"}, headers=H(env, "viewer")).status_code == 403
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_bs"}, headers=H(env)).status_code == 200


def test_files_hidden_from_the_client_in_the_portal_become_admin_only_unless_the_switch_is_off(api, env, fake):
    run(env[1].client_drive_visibility.insert_one({"company_id": CO, "portal_user_id": "pu1", "client_id": "cl1", "hidden_ids": ["f_udyam"]}))
    r = feed("send Udyam certificate", mid="udy1")
    assert r["status"] == "pending" and len(r["candidates"]) == 2 and all(c["tier"] == "auto" or c["file_id"] == "f_udyam" for c in r["candidates"])
    assert next(c for c in r["candidates"] if c["file_id"] == "f_udyam")["tier"] == "admin"
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_udyam"}, headers=H(env, "viewer")).status_code == 403
    rules = api.get("/api/documents-depot/rules", headers=H(env)).json()
    rules["safety"]["hidden_in_portal"] = False
    assert api.put("/api/documents-depot/rules", json=rules, headers=H(env)).status_code == 200
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_udyam"}, headers=H(env, "viewer")).status_code == 200


def test_a_file_outside_the_clients_folder_is_refused(api, env, fake):
    r = feed("need pan card copy please", mid="pan2")
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": OUTSIDE["id"]}, headers=H(env)).status_code == 403
    assert fake.media == []


def test_a_file_over_the_size_limit_says_so_and_sends_nothing(api, env, fake):
    r = feed("send ITR 2024-25 acknowledgement", mid="big1")
    c = next(x for x in r["candidates"] if x["file_id"] == "f_big")
    assert c["size"] > 18 * 1024 * 1024
    res = api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_big"}, headers=H(env))
    assert res.status_code == 413 and "18 MB" in res.json()["detail"] and fake.media == []
    assert run(env[1].depot_requests.find_one({"id": r["id"]}))["status"] == "pending"


def test_unlisted_or_unknown_documents_wait_for_a_person(api, env, fake):
    r = feed("please send the lease letter", mid="lease1")
    assert r["status"] == "pending" and r["admin_only"] is False and fake.media == []
    s = api.get(f"/api/documents-depot/requests/{r['id']}/search", params={"q": "lease"}, headers=H(env, "viewer")).json()
    assert [x["name"] for x in s["items"]] == ["Lease deed Shop 4.pdf"] and s["items"][0]["tier"] == "admin" or s["items"][0]["locked"]
    sa = api.get(f"/api/documents-depot/requests/{r['id']}/search", params={"q": "lease"}, headers=H(env)).json()
    assert sa["items"][0]["name"] == "Lease deed Shop 4.pdf" and sa["items"][0]["tier"] == "admin"      # 'deed' is on the Admin only list


def test_reply_ignore_and_tell_admin(api, env, fake):
    r = feed("need pan card copy please", mid="pan3")
    n = len(fake.text)
    assert api.post(f"/api/documents-depot/requests/{r['id']}/reply", json={}, headers=H(env, "viewer")).status_code == 200
    assert fake.text[n][2] == "We will share it shortly."
    assert api.post(f"/api/documents-depot/requests/{r['id']}/tell-admin", headers=H(env, "viewer")).status_code == 200
    assert run(env[1].depot_requests.find_one({"id": r["id"]}))["needs_admin"] is True
    assert api.post(f"/api/documents-depot/requests/{r['id']}/ignore", headers=H(env, "viewer")).status_code == 200
    assert api.post(f"/api/documents-depot/requests/{r['id']}/ignore", headers=H(env, "viewer")).status_code == 409
    assert {x["action"] for x in run(env[1].depot_audit.find({"request_id": r["id"]}).to_list(50))} >= {"replied", "told_admin", "ignored"}


def test_a_client_with_no_drive_folder_gets_a_card_that_says_so(api, env, fake):
    body = {"group_jid": "120363000000000002@g.us", "client_id": "cl2", "anyone": True}
    assert api.post("/api/documents-depot/groups", json=body, headers=H(env)).status_code == 201
    r = feed("please send PAN card", sender="9111111111", jid="120363000000000002@g.us", mid="nf1")
    assert r["note"] == "no_folder" and r["candidates"] == [] and fake.media == []


def test_rules_only_an_admin_can_change_and_they_take_effect(api, env, fake):
    got = api.get("/api/documents-depot/rules", headers=H(env, "viewer")).json()
    assert got["can_edit"] is False and [i["label"] for i in got["lists"]["admin"]][:1] == ["Bank statements"]
    assert api.put("/api/documents-depot/rules", json=got, headers=H(env, "viewer")).status_code == 403
    got["lists"]["auto"] = [i for i in got["lists"]["auto"] if i["id"] != "udyam"]
    got["lists"]["admin"].append({"label": "Lease letter"})
    got["safety"]["unlisted"] = "admin"
    assert api.put("/api/documents-depot/rules", json=got, headers=H(env)).status_code == 200
    r = feed("please send the holiday brochure copy", mid="u1")
    assert r["status"] == "pending"
    again = api.get("/api/documents-depot/rules", headers=H(env, "viewer")).json()
    assert again["safety"]["unlisted"] == "admin" and any(i["label"] == "Lease letter" for i in again["lists"]["admin"])
    assert api.get("/api/documents-depot/rules", headers=H(env, co=CO2)).json()["safety"]["unlisted"] == "approve"   # other firm unaffected
    assert api.get("/api/documents-depot/audit", headers=H(env, "viewer")).status_code == 403
    assert api.get("/api/documents-depot/audit", headers=H(env)).json()["items"]


def test_other_firms_never_see_these_requests(api, env, fake):
    q = api.get("/api/documents-depot/requests", params={"status": "all"}, headers=H(env, co=CO2)).json()
    assert q["items"] == [] and q["counts"] == {"pending": 0, "done": 0}


def test_the_whatsapp_webhook_hands_group_messages_to_the_depot_inside_the_right_company(api, env, fake, monkeypatch):
    from backend.tenant_runtime import authenticated_company_id

    run(env[1].whatsapp_sessions.insert_one({"session_id": SESSION, "company_id": CO, "status": "connected"}))
    seen = []
    monkeypatch.setattr(dd, "schedule_group_message", lambda **kw: seen.append((kw, authenticated_company_id())))
    r = api.post("/api/whatsapp/hub/webhook/message", json={
        "jid": GROUP, "session_id": SESSION, "message_id": "web1", "body": "please send PAN card copy", "is_group": True,
        "sender_phone": "9825011111", "contact_name": "Ramesh Sharma", "group_subject": "Sharma Traders - Accounts"})
    assert r.status_code == 200 and len(seen) == 1
    kw, company = seen[0]
    assert company == CO and kw["jid"] == GROUP and kw["text"] == "please send PAN card copy" and kw["sender_phone"] == "9825011111" and kw["session_id"] == SESSION
    # a one-to-one chat is never handed over
    api.post("/api/whatsapp/hub/webhook/message", json={"jid": "9825011111@s.whatsapp.net", "session_id": SESSION, "message_id": "dm1",
                                                       "body": "please send PAN card", "is_group": False, "sender_phone": "9825011111"})
    assert len(seen) == 1
    # and the handler really runs for what was handed over
    tok = set_authenticated_company(CO)
    try:
        got = run(dd.handle_group_message(**kw))
    finally:
        reset_authenticated_company(tok)
    assert got and got["status"] == "pending" and got["sender_phone"] == "9825011111"
    assert run(env[1].depot_requests.find_one({"message_id": "web1"}))["company_id"] == CO


# ───────────────────────── learning ─────────────────────────

def test_the_file_the_team_picked_is_suggested_next_time(api, env, fake):
    run(env[1].assistant_learning.delete_many({}))
    r = feed("need PAN card copy", mid="learn1")
    assert r["suggested_file_id"] is None and len(r["candidates"]) == 2            # two PAN files: unclear
    assert api.post(f"/api/documents-depot/requests/{r['id']}/send", json={"file_id": "f_pan2"}, headers=H(env, "viewer")).status_code == 200
    r2 = feed("need the PAN card copy please", mid="learn2")                      # same request, a little different
    assert r2["suggested_file_id"] == "f_pan2" and r2["candidates"][0]["learned"] is True
    learned = api.get("/api/documents-depot/learning", headers=H(env, "viewer")).json()
    row = learned["files"][0]
    assert row["meaning"]["file_id"] == "f_pan2" and row["client_name"] == "Sharma Traders Pvt Ltd"
    assert api.delete(f"/api/documents-depot/learning/{row['id']}", headers=H(env, "viewer")).status_code == 200
    r3 = feed("need PAN card copy", mid="learn3")
    assert r3["suggested_file_id"] is None


def test_a_message_marked_not_a_request_is_not_picked_up_again(api, env, fake):
    run(env[1].assistant_learning.delete_many({}))
    r = feed("send me the PAN card joke you told", mid="nr1")
    assert r and r["status"] == "pending"
    assert api.post(f"/api/documents-depot/requests/{r['id']}/ignore", json={"not_request": True}, headers=H(env, "viewer")).status_code == 200
    assert feed("send me the PAN card joke you told", mid="nr2") is None
    assert feed("need PAN card copy", mid="nr3") is not None                      # real requests still come in
