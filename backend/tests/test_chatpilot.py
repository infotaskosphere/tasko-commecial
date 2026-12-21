"""EngageX ChatPilot: automatic question-and-answer replies on a chosen WhatsApp number, with checklists, quotations and
leads, and the safety rules (off until switched on, groups ignored, quiet after a staff reply, STOP, blocked numbers)."""
import time
from datetime import datetime, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import chatpilot as cp  # noqa: E402
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "cpx"
SESSION = "wa_cp_session"
JID = "919825012345@s.whatsapp.net"


class Fake:
    def __init__(self):
        self.text, self.media = [], []

    def install(self, mp):
        import backend.whatsapp_integration as wi

        async def text(path, payload, *a, **k):
            self.text.append((payload["to"], payload["message"]))
            return {"success": True, "messageId": f"t{len(self.text)}"}

        async def media(path, payload, *a, **k):
            assert payload["base64"] and payload["mimeType"] == "application/pdf"
            self.media.append((payload["to"], payload["filename"]))
            return {"success": True, "messageId": f"m{len(self.media)}"}

        async def sendable(user, session_id):
            return session_id
        mp.setattr(wi, "_bridge_post", text)
        mp.setattr(wi, "_bridge_post_large", media)
        mp.setattr(wi, "resolve_sendable_session", sendable)

    @property
    def last(self):
        return self.text[-1][1] if self.text else ""


@pytest.fixture(scope="module")
def env():
    with swapped_database("chatpilot") as e:
        raw = e[1]
        seed_company(raw, CO, "Shah & Co")
        mods = ["finix", "proposals", "engagex", "records"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {"can_access_engagex": True, "can_view_engagex_whatsapp": True}}}))
        yield e


@pytest.fixture()
def fake(monkeypatch):
    f = Fake()
    f.install(monkeypatch)
    return f


def scoped(coro_fn):
    tok = set_authenticated_company(CO)
    try:
        return run(coro_fn())
    finally:
        reset_authenticated_company(tok)


def setup(**over):
    s = cp.clean_settings({"enabled": True, "session_ids": [SESSION], "firm_name": "Shah & Co", "quotation_company_id": CO,
                           "human_pause_hours": 12, **over})
    for sv in s["services"]:
        if sv["name"] == "GST Registration":
            sv["price"] = 2500
    s.update(over)

    async def go():
        await cp.db[cp.SETTINGS].delete_many({})
        await cp.db[cp.CHATS].delete_many({})
        await cp.db[cp.EVENTS].delete_many({})
        await cp.db.leads.delete_many({})
        await cp.db.quotations.delete_many({})
        await cp.db.whatsapp_hub_messages.delete_many({})
        await cp.db[cp.SETTINGS].insert_one({**s, "_key": "main", "updated_by": f"{CO}-admin"})
    scoped(go)


def say(text, jid=JID, name=None, session=SESSION):
    return scoped(lambda: cp.handle_message(session_id=session, jid=jid, message_id=f"x{time.time_ns()}", text=text, sender_name=name))


def leads():
    return scoped(lambda: cp.db.leads.find({}, {"_id": 0}).to_list(50))


# ───────────────────────── flows ─────────────────────────

def test_nothing_happens_until_switched_on_and_never_in_groups(env, fake):
    setup(enabled=False)
    assert say("hi") is None and fake.text == []
    setup()
    assert say("hi", jid="120363000000000001@g.us") is None
    assert say("hi", session="another_number") is None
    assert fake.text == []


def test_greeting_menu_and_documents_checklist_creates_a_lead(env, fake):
    setup()
    say("Hello", name="Ramesh Shah")
    assert "Welcome to *Shah & Co*" in fake.last and "Hello Ramesh" in fake.last and "1️⃣" in fake.last
    say("1")
    assert "Which service" in fake.last and "Trademark Registration" in fake.last
    n = [sv["name"] for sv in cp.enabled_services(cp.clean_settings({}))].index("Trademark Registration") + 1
    say(str(n))
    assert "Documents needed for Trademark Registration" in fake.last and "Reply *2* for a quotation" in fake.last
    rows = leads()
    assert len(rows) == 1 and rows[0]["phone"] == "919825012345" and rows[0]["contact_name"] == "Ramesh Shah"
    assert rows[0]["services"] == ["Trademark Registration"] and rows[0]["checklist_sent"] is True and rows[0]["source"] == "whatsapp_chatpilot"


def test_direct_question_jumps_to_the_checklist(env, fake):
    setup()
    say("what documents are required for gst registration?")
    assert "Documents needed for GST Registration" in fake.last and "PAN Card" in fake.last


def test_quotation_is_created_sent_as_pdf_and_moves_the_lead_to_proposal(env, fake):
    setup()
    say("What are your fees for GST registration?")
    assert fake.last == cp.DEFAULT_MESSAGES["ask_name"]
    say("my name is Priya Mehta")
    assert "e-mail" in fake.last
    say("priya@example.com")
    assert fake.media and fake.media[0][1].startswith("Quotation_") and fake.media[0][1].endswith(".pdf")
    assert "Total: *₹2,950*" in fake.last          # 2500 + 18% GST
    q = scoped(lambda: cp.db.quotations.find_one({}, {"_id": 0}))
    assert q["status"] == "sent" and q["total"] == 2950 and q["client_email"] == "priya@example.com" and q["source"] == "chatpilot"
    lead = leads()[0]
    assert lead["status"] == "proposal" and lead["quotation_amount"] == 2950 and lead["contact_name"] == "Priya Mehta"
    assert q["lead_id"]


def test_review_mode_keeps_the_quotation_as_a_draft(env, fake):
    setup(quote_mode="review", ask_email=False)
    say("quotation for gst registration", name="Amit")
    assert fake.media == [] and "preparing your quotation" in fake.last
    assert scoped(lambda: cp.db.quotations.find_one({}, {"_id": 0}))["status"] == "draft"


def test_no_price_means_the_team_sends_the_quotation(env, fake):
    setup(ask_email=False)
    say("price for trademark registration", name="Amit Jain")
    assert "our team will send you a quotation" in fake.last and fake.media == []
    assert scoped(lambda: cp.db.quotations.count_documents({})) == 0
    assert "quotation for Trademark Registration" in leads()[0]["notes"]


def test_requirement_in_own_words_becomes_a_lead_with_the_note(env, fake):
    setup()
    say("hi")
    say("3")
    say("I want to start a private limited company with two directors by next month")
    assert fake.last == cp.DEFAULT_MESSAGES["ask_name"]
    say("Kavita Rao")
    assert "noted your requirement" in fake.last
    lead = leads()[0]
    assert "two directors" in lead["notes"] and lead["services"] == ["Company Registration (Pvt. Ltd.)"]


def test_talk_to_team_hands_over_and_stays_quiet(env, fake):
    setup()
    say("can someone call me", name="Neha")
    assert fake.last == cp.DEFAULT_MESSAGES["handoff"]
    count = len(fake.text)
    say("hello?")
    assert len(fake.text) == count
    chat = scoped(lambda: cp.db[cp.CHATS].find_one({}, {"_id": 0}))
    assert chat["step"] == "handoff"


def test_quiet_after_a_staff_reply_from_whatsapp_hub(env, fake):
    setup()
    scoped(lambda: cp.db.whatsapp_hub_messages.insert_one({"jid": JID, "session_id": SESSION, "direction": "out", "body": "Hi, Ramesh here",
                                                           "timestamp": datetime.now(timezone.utc)}))
    assert say("hi") is None and fake.text == []
    # ChatPilot's own messages do not count as a staff reply
    setup()
    say("hi")
    say("1")
    assert len(fake.text) == 2


def test_stop_blocked_numbers_and_existing_clients(env, fake):
    setup()
    say("hi")
    say("STOP")
    assert "won't get automatic replies" in fake.last
    n = len(fake.text)
    say("hi")
    assert len(fake.text) == n
    setup(blocked_numbers=["98250 12345"])
    assert say("hi") is None
    setup(answer="new_only")
    scoped(lambda: cp.db.clients.insert_one({"id": "c1", "company_name": "Existing", "phone": "+91 98250 12345"}))
    assert say("hi") is None
    scoped(lambda: cp.db.clients.delete_many({}))


def test_three_misunderstood_messages_go_to_the_team(env, fake):
    setup()
    say("hi")
    say("hmm")
    say("ok?")
    assert fake.last == cp.DEFAULT_MESSAGES["not_understood"]
    say("ugh")
    assert fake.last == cp.DEFAULT_MESSAGES["handoff"]


def test_own_questions_are_answered(env, fake):
    setup(faqs=[{"question": "Office timings", "keywords": ["timing", "timings", "office hours"], "answer": "{firm_name} is open 10 to 7."}])
    say("what are your office timings")
    assert fake.last == "Shah & Co is open 10 to 7."


def test_settings_are_cleaned():
    s = cp.clean_settings({"answer": "x", "quote_mode": "y", "human_pause_hours": 9999, "messages": {"welcome": "  ", "handoff": "Hold on"},
                           "services": [{"name": "A", "price": "-5"}, {"name": "a"}], "faqs": [{"question": "", "keywords": [], "answer": "x"}]})
    assert s["answer"] == "everyone" and s["quote_mode"] == "send" and s["human_pause_hours"] == 168
    assert s["messages"]["welcome"] == cp.DEFAULT_MESSAGES["welcome"] and s["messages"]["handoff"] == "Hold on"
    assert [x["name"] for x in s["services"]] == ["A"] and s["services"][0]["price"] == 0 and s["faqs"] == []
    assert any(x["name"] == "GST Registration" and x["checklist"] for x in cp.clean_settings({})["services"])


# ───────────────────────── the page's API ─────────────────────────

def test_api_settings_simulator_and_access(env, fake):
    setup(enabled=False)
    api = TestClient(env[0], raise_server_exceptions=False)
    admin, staff = headers(env[2], f"{CO}-admin"), headers(env[2], f"{CO}-viewer")
    base = "/api/engagex/whatsapp/chatpilot"
    r = api.get(f"{base}/settings", headers=staff)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_manage"] is False and body["defaults"]["messages"]["welcome"]
    s = body["settings"]
    s.update({"enabled": True, "session_ids": [SESSION]})
    assert api.put(f"{base}/settings", headers=staff, json={"settings": s}).status_code == 403
    r = api.put(f"{base}/settings", headers=admin, json={"settings": {**s, "session_ids": []}})
    assert r.status_code == 400
    r = api.put(f"{base}/settings", headers=admin, json={"settings": s})
    assert r.status_code == 200, r.text and r.json()["settings"]["enabled"] is True

    r = api.post(f"{base}/simulate", headers=staff, json={"text": "hi", "reset": True, "name": "Test"})
    assert r.status_code == 200, r.text
    assert "Welcome" in r.json()["replies"][0]["text"]
    r = api.post(f"{base}/simulate", headers=staff, json={"text": "documents for gst registration"})
    assert "Documents needed for GST Registration" in r.json()["replies"][0]["text"]
    assert r.json()["actions"] and "lead" in r.json()["actions"][0].lower()
    assert fake.text == [] and leads() == []          # the simulator sends nothing and creates nothing

    say("hi", name="Real Person")
    r = api.get(f"{base}/chats", headers=staff)
    chats = r.json()["chats"]
    assert len(chats) == 1 and chats[0]["name"] == "Real Person"         # the simulator chat is not listed
    cid = chats[0]["id"]
    assert api.post(f"{base}/chats/{cid}/pause", headers=staff).status_code == 200
    assert say("1") is None
    assert api.post(f"{base}/chats/{cid}/resume", headers=staff).status_code == 200
    r = api.get(f"{base}/stats", headers=staff)
    assert r.status_code == 200 and r.json()["counts"]["chat_started"] == 1
