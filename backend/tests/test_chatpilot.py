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


LEGACY = {"details_when": "needed", "use_whatsapp_name": True}     # the first version's flow: details only when needed


def setup(**over):
    over.setdefault("details_together", False)
    if "details" not in over:
        over = {**LEGACY, **over}
        over["details"] = [{"key": "name", "required": True}] + ([{"key": "email"}] if over.get("ask_email", True) else [])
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
    assert "Documents needed for Trademark Registration" in fake.last and "What next? Reply with a number" in fake.last and "2️⃣ Get a quotation" in fake.last
    rows = leads()
    assert len(rows) == 1 and rows[0]["phone"] == "919825012345" and rows[0]["contact_name"] == "Ramesh Shah"
    assert rows[0]["services"] == ["Trademark Registration"] and rows[0]["checklist_sent"] is True and rows[0]["source"] == "whatsapp_chatpilot"


def test_direct_question_jumps_to_the_checklist(env, fake):
    setup()
    say("what documents are required for gst registration?")
    assert "Documents needed for GST Registration" in fake.last and "PAN card (compulsory)" in fake.last    # the LeadSense list
    assert fake.media == [(JID, "GST registration - Document Checklist.pdf")]


def test_quotation_is_created_sent_as_pdf_and_moves_the_lead_to_proposal(env, fake):
    setup()
    say("What are your fees for GST registration?")
    assert fake.last == "May I have your name, please?"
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
    assert fake.last == "May I have your name, please?"
    say("Kavita Rao")
    assert "e-mail" in fake.last
    say("skip")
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


def test_an_emoji_is_answered_once_and_never_counts_as_not_understood(env, fake):
    setup()
    say("😉")                                             # a first message of only an emoji is greeted
    assert "Welcome to *Shah & Co*" in fake.last
    say("1")
    assert "Which service" in fake.last
    n = len(fake.text)
    say("👍")                                             # mid-question: the question again
    assert len(fake.text) == n + 1 and "Which service" in fake.last
    for e in ("🙏", "?", "😀😀"):                          # a run of emojis gets no more replies, and no handover
        say(e)
    assert len(fake.text) == n + 1
    say("1")
    assert "Documents needed for" in fake.last
    say("🙏")
    assert fake.last.startswith("🙂")


def test_an_emoji_while_details_are_awaited_asks_again(env, fake):
    setup(details_when="start", details_together=True, use_whatsapp_name=False,
          details=[{"key": "name", "required": True}, {"key": "email"}])
    say("Hi")
    n = len(fake.text)
    say("😉")
    assert len(fake.text) == n + 1 and "name" in fake.last.lower()
    say("Ramesh Shah")
    assert len(fake.text) == n + 2 and "mail" in fake.last.lower()


def send(media_type, text, **kw):
    return scoped(lambda: cp.handle_message(session_id=SESSION, jid=JID, message_id=f"m{time.time_ns()}", text=text, media_type=media_type, **kw))


def test_ok_thanks_and_hi_are_never_a_wrong_answer(env, fake):
    setup()
    say("Hello")
    for word in ("ok", "thanks", "thank you", "ok"):
        say(word)
    assert fake.last == cp.DEFAULT_MESSAGES["youre_welcome"] and len(fake.text) == 2
    say("3")
    say("hi")                                             # waiting for the requirement: asked again, not taken as it
    say("ok")
    chat = scoped(lambda: cp.db[cp.CHATS].find_one({}, {"_id": 0}))
    assert chat["step"] == "ask_requirement" and not chat.get("detail_misses") and not chat.get("requirement")


def test_photos_voice_notes_and_stickers_are_answered(env, fake):
    setup()
    send("image", "[image]")                              # first message: acknowledged, then welcomed
    assert fake.text[0][1] == cp.DEFAULT_MESSAGES["file_received"] and "Welcome to" in fake.last
    n = len(fake.text)
    send("image", "[image]")                              # an album gets one reply
    send("document", "[pan.pdf]")
    assert len(fake.text) == n
    send("audio", "[voice message]")
    assert fake.last == cp.DEFAULT_MESSAGES["voice_received"]
    send("sticker", "[sticker]")
    assert fake.last.startswith("🙂")
    send(None, "📊 Poll: Lunch? (Yes / No)")
    assert fake.last == cp.DEFAULT_MESSAGES["other_received"]
    assert not scoped(lambda: cp.db[cp.CHATS].find_one({}, {"_id": 0})).get("requirement")


def test_a_caption_that_asks_something_is_answered(env, fake):
    setup()
    say("Hello")
    send("image", "documents for gst registration?")
    assert "Documents needed for GST Registration" in fake.last


def test_messages_sent_together_are_welcomed_once(env, fake):
    setup()

    async def both():
        import asyncio
        await asyncio.gather(*(cp.handle_message(session_id=SESSION, jid=JID, message_id=f"g{i}", text="Hello") for i in range(2)))
    scoped(both)
    assert sum("Welcome to" in m for _, m in fake.text) == 1


def test_a_handed_over_chat_starts_again_after_a_quiet_day(env, fake):
    setup()
    say("call me")
    scoped(lambda: cp.db[cp.CHATS].update_many({}, {"$set": {"last_in_at": "2020-01-01T00:00:00+00:00"}}))
    say("Hello")
    assert "Welcome to" in fake.last


def test_three_misunderstood_messages_go_to_the_team(env, fake):
    setup()
    say("hi")
    say("blah")
    say("zzz qqq")
    assert fake.last.startswith(cp.DEFAULT_MESSAGES["not_understood"]) and "1️⃣" in fake.last
    say("ugh")
    assert fake.last == cp.DEFAULT_MESSAGES["handoff"]


def test_own_questions_are_answered(env, fake):
    setup(faqs=[{"question": "Office timings", "keywords": ["timing", "timings", "office hours"], "answer": "{firm_name} is open 10 to 7."}])
    say("what are your office timings")
    assert fake.last.startswith("Shah & Co is open 10 to 7.") and "What next" in fake.last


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


# ───────────────────────── details sequence and editable records ─────────────────────────

SEQ = [{"key": "name", "required": True}, {"key": "mobile"}, {"key": "email"}]


def test_details_are_asked_first_in_the_firms_order(env, fake):
    setup(details=SEQ, details_when="start")
    say("hi", name="Rams")                      # the WhatsApp profile name is not used unless chosen
    assert "few details first" in fake.text[-2][1] and fake.last == "May I have your name, please?"
    say("Ramesh Shah")
    assert "best one to call you on" in fake.last and "skip" in fake.last
    say("98250 99999")
    assert "e-mail" in fake.last
    say("not-an-email")
    assert "doesn't look like an e-mail" in fake.last
    say("skip")
    assert "Thank you, Ramesh!" in fake.last and "1️⃣" in fake.last
    chat = scoped(lambda: cp.db[cp.CHATS].find_one({}, {"_id": 0}))
    assert chat["name"] == "Ramesh Shah" and chat["mobile"] == "919825099999" and chat["skipped"] == ["email"] and chat["wa_name"] == "Rams"


def test_order_and_required_details_can_be_changed(env, fake):
    setup(details=[{"key": "email", "required": True}, {"key": "name"}, {"key": "mobile", "enabled": False}], details_when="start")
    say("hello")
    assert "e-mail" in fake.last and "skip" not in fake.last          # required: no skip offered
    say("skip")
    assert "doesn't look like an e-mail" in fake.last
    say("me@example.com")
    assert fake.last == "May I have your name, please?" + cp.DEFAULT_MESSAGES["skip_hint"]
    say("skip")
    assert "1️⃣" in fake.last                    # mobile is switched off, so the menu comes next


def test_a_direct_question_waits_for_the_details_then_is_answered(env, fake):
    setup(details=SEQ, details_when="start")
    say("What documents are required for GST registration?")
    say("Priya Mehta")
    say("yes")                                   # this WhatsApp number
    say("priya@example.com")
    assert "Documents needed for GST Registration" in fake.last
    lead = leads()[0]
    assert lead["contact_name"] == "Priya Mehta" and lead["email"] == "priya@example.com" and "alternate_phone" not in lead


def test_another_mobile_goes_on_the_lead(env, fake):
    setup(details=[{"key": "name", "required": True}, {"key": "mobile"}], details_when="needed")
    say("hi")
    say("3")
    say("Need help with GST notice reply for my shop, it is urgent")
    say("Anil Jain")
    say("my number is 9426012345")
    assert "noted your requirement" in fake.last
    lead = leads()[0]
    assert lead["alternate_phone"] == "919426012345" and "Mobile to call: +919426012345" in lead["notes"]


def test_every_message_is_editable_including_menu_labels(env, fake):
    msgs = {"menu_quote": "Fee estimate", "welcome_details": "Namaste from {firm_name}!", "ask_name": "Aapka naam?", "skip_hint": ""}
    setup(details=[{"key": "name"}], details_when="start", messages=msgs)
    say("hi")
    assert fake.text[-2][1] == "Namaste from Shah & Co!" and fake.last == "Aapka naam?"
    say("Ravi")
    assert "2️⃣ Fee estimate" in fake.last
    for key in cp.DEFAULT_MESSAGES:
        assert key in cp.clean_settings({})["messages"]


def test_chat_record_can_be_edited_and_the_lead_follows(env, fake):
    setup()
    api = TestClient(env[0], raise_server_exceptions=False)
    staff = headers(env[2], f"{CO}-viewer")
    say("documents for gst registration", name="Wrong Name")
    cid = scoped(lambda: cp.db[cp.CHATS].find_one({}, {"_id": 0}))["id"]
    base = "/api/engagex/whatsapp/chatpilot/chats/"
    from urllib.parse import quote
    r = api.patch(base + quote(cid, safe=""), headers=staff, json={"email": "bad"})
    assert r.status_code == 400
    r = api.patch(base + quote(cid, safe=""), headers=staff,
                  json={"name": "Suresh Patel", "mobile": "98250 55555", "email": "suresh@example.com", "service": "Trademark Registration", "note": "Prefers calls after 6"})
    assert r.status_code == 200, r.text
    assert r.json()["lead_updated"] and r.json()["chat"]["mobile"] == "919825055555"
    lead = leads()[0]
    assert lead["contact_name"] == "Suresh Patel" and lead["email"] == "suresh@example.com" and lead["alternate_phone"] == "919825055555"
    assert "Trademark Registration" in lead["services"] and "Prefers calls after 6" in lead["notes"]
    r = api.get(base + quote(cid, safe="") + "/messages", headers=staff)
    assert r.status_code == 200 and any(m["by"] == "chatpilot" for m in r.json()["messages"])


# ───────────────────────── known numbers, shortcuts, service order ─────────────────────────

def add_client():
    scoped(lambda: cp.db.clients.insert_one({"id": "cl1", "company_name": "Patel Traders", "phone": "079 2655 0000",
                                             "contact_persons": [{"name": "Hitesh Patel", "phone": "+91 98250 12345", "email": "hitesh@patel.in"}]}))


def drop_clients():
    scoped(lambda: cp.db.clients.delete_many({}))


def test_known_numbers_only_get_answers_to_document_or_quotation_requests(env, fake):
    setup(answer="known_on_request", details=SEQ, details_when="start", ask_email=False)
    add_client()
    try:
        assert say("Hi, how are you?")["sent"] == [] and fake.text == []          # no greeting for a known client
        say("1")
        assert fake.text == []                                                    # no menu either
        say("please send documents required for gst registration")
        assert "Documents needed for GST Registration" in fake.last and "What next" not in fake.last   # no details asked, no options
        say("what is the fee for gst registration")
        assert fake.media and "Hitesh" in fake.last
        q = scoped(lambda: cp.db.quotations.find_one({}, {"_id": 0}))
        assert q["client_id"] == "cl1" and q["client_email"] == "hitesh@patel.in"
        assert leads() == []                                                      # clients are not added as leads
        n = len(fake.text)
        say("thanks")
        assert len(fake.text) == n
        # an unknown number still gets the full flow
        say("hi", jid="919999000111@s.whatsapp.net")
        assert "few details first" in fake.text[-2][1]
    finally:
        drop_clients()


def test_only_unknown_numbers_mode_never_answers_known_ones_except_a_shortcut(env, fake):
    setup(answer="new_only")
    add_client()
    try:
        assert say("documents for gst registration") is None
        say("#gst")
        assert "Documents needed for GST Registration" in fake.last
    finally:
        drop_clients()


def test_shortcuts_send_the_checklist_at_once(env, fake):
    setup(details=SEQ, details_when="start")
    say("#trademark")
    assert "Documents needed for Trademark Registration" in fake.last and len(fake.text) == 1   # no welcome, no details
    say("#checklist")
    assert "Which service" in fake.last
    say("1")
    assert "Documents needed for" in fake.last
    # a shortcut works even while the team is talking in the chat
    scoped(lambda: cp.db.whatsapp_hub_messages.insert_one({"jid": JID, "session_id": SESSION, "direction": "out", "body": "hello",
                                                           "timestamp": datetime.now(timezone.utc)}))
    assert say("hi") is None
    say("#dsc")
    assert "Digital Signature" in fake.last


def test_shortcuts_are_cleaned_and_unique():
    s = cp.clean_settings({"services": [{"name": "A", "shortcut": "GST Reg!"}, {"name": "B", "shortcut": "#gstreg"}, {"name": "C", "shortcut": "#checklist"}]})
    assert [x["shortcut"] for x in s["services"]] == ["#gstreg", "", ""]
    assert cp.clean_settings({})["services"][0]["shortcut"] == "#gst"


def test_service_order_is_the_order_people_see(env, fake):
    base = cp.clean_settings({})["services"]
    reordered = [base[-2], base[0]] + base[1:-2]
    setup(services=reordered)
    say("hi")
    say("1")
    lines = fake.last.split("\n")
    assert lines[1] == f"1. {base[-2]['name']}" and lines[2] == f"2. {base[0]['name']}"


def test_hub_reply_shortcut_and_staff_send_checklist(env, fake):
    setup()
    text = scoped(lambda: cp.expand_shortcut("#gst"))
    assert text.startswith("📋 *Documents needed for GST Registration*") and "Reply" not in text
    assert scoped(lambda: cp.expand_shortcut("#gst please")) is None and scoped(lambda: cp.expand_shortcut("hello")) is None
    api = TestClient(env[0], raise_server_exceptions=False)
    staff = headers(env[2], f"{CO}-viewer")
    url = "/api/engagex/whatsapp/chatpilot/send-checklist"
    assert api.post(url, headers=staff, json={"session_id": SESSION, "to": "123", "service": "GST Registration"}).status_code == 400
    r = api.post(url, headers=staff, json={"session_id": SESSION, "to": "98250 77777", "service": "GST Registration", "note": "Hello Mr. Shah,"})
    assert r.status_code == 200, r.text
    assert fake.text[-1][0] == "919825077777@s.whatsapp.net" and fake.text[-1][1].startswith("Hello Mr. Shah,")



# ───────────────────────── understanding answers, owner alerts, learning ─────────────────────────

def chat_doc(jid=JID):
    return scoped(lambda: cp.db[cp.CHATS].find_one({"id": f"{SESSION}|{jid}"}, {"_id": 0}))


def test_the_real_conversation_from_the_phone_is_understood(env, fake):
    """Asked for the name, the person sent a contact number, then a forwarded e-mail, then the clinic's name."""
    setup(details=[{"key": "name", "required": True}, {"key": "email", "required": True}], details_when="start")
    say("Mobile and email needed")
    assert fake.last == "May I have your name, please?"
    say("Contact : +91 8209062932")
    c = chat_doc()
    assert c["mobile"] == "918209062932" and not c.get("name")
    assert fake.last == "May I have your name, please?"                # asks again for the name, not "didn't get"
    say("Dranupama.co.in@gmail.com")
    c = chat_doc()
    assert c["email"] == "dranupama.co.in@gmail.com" and not c.get("name")   # an e-mail is never taken as the name
    assert fake.last == "May I have your name, please?"
    say("Dr Anupama Medical Aesthetic Clinic")
    c = chat_doc()
    assert c["name"] == "Dr Anupama Medical Aesthetic Clinic"
    assert "1️⃣" in fake.last                                          # all details in: the menu, no e-mail error


def test_a_business_name_sent_when_the_email_was_asked_is_kept_as_the_name(env, fake):
    setup(details=[{"key": "email", "required": True}, {"key": "name"}], details_when="start")
    say("hi")
    say("Dr Anupama Medical Aesthetic Clinic")
    assert chat_doc()["name"] == "Dr Anupama Medical Aesthetic Clinic" and "e-mail" in fake.last


def test_name_and_email_in_one_message(env, fake):
    setup(details=[{"key": "name", "required": True}, {"key": "email"}], details_when="start", details_together=True)
    say("hi")
    assert "name and e-mail in one message" in fake.last and "Name: Ramesh Shah" in fake.last
    say("Name: Priya Mehta\nEmail: priya@example.com")
    c = chat_doc()
    assert c["name"] == "Priya Mehta" and c["email"] == "priya@example.com" and "1️⃣" in fake.last
    setup(details=[{"key": "name", "required": True}, {"key": "email"}], details_when="start", details_together=True)
    say("hi")
    say("priya@example.com Priya Mehta")                               # any order, no labels
    c = chat_doc()
    assert c["name"] == "Priya Mehta" and c["email"] == "priya@example.com"


def test_please_call_me_while_asked_for_email_hands_over_and_alerts_the_owner(env, fake, monkeypatch):
    import backend.whatsapp_integration as wi

    async def sessions():
        return [{"id": SESSION, "phoneNumber": "919016621382"}]
    monkeypatch.setattr(wi, "_get_cached_sessions", sessions)
    setup(details=[{"key": "name", "required": True}, {"key": "email", "required": True}], details_when="start",
          alert_numbers=["98250 00999"])
    say("hi")
    say("Ramesh Shah")
    assert "e-mail" in fake.last
    say("Please call me")
    sent_to = [to for to, _ in fake.text]
    assert "919016621382@s.whatsapp.net" in sent_to and "919825000999@s.whatsapp.net" in sent_to   # self-message + alert number
    alert = next(m for to, m in fake.text if to == "919016621382@s.whatsapp.net")
    assert "please call" in alert and "Ramesh Shah" in alert and "+919825012345" in alert and "Please call me" in alert
    assert any(m == cp.DEFAULT_MESSAGES["handoff"] for to, m in fake.text if to == JID)
    assert chat_doc()["step"] == "handoff"


def test_a_reply_quoting_an_earlier_question_answers_it(env, fake):
    setup(details=[{"key": "name", "required": True}, {"key": "email"}], details_when="start")
    say("hi")
    name_q = fake.last
    say("Ravi Kumar")
    assert "e-mail" in fake.last
    # they quote the name question to correct their name
    scoped(lambda: cp.handle_message(session_id=SESSION, jid=JID, message_id="q1", text="Ravindra Kumar", quoted_text=name_q))
    assert chat_doc()["name"] == "Ravi Kumar"          # name already there: a correction is made on the Chats tab
    say("ravi@example.com")
    assert chat_doc()["email"] == "ravi@example.com"


def test_learns_a_wording_after_the_person_rephrases(env, fake):
    setup(details=[], details_when="needed")
    scoped(lambda: cp.db.assistant_learning.delete_many({}))
    say("hi")
    say("paperwork for my small unit")              # not understood
    assert fake.last.startswith(cp.DEFAULT_MESSAGES["not_understood"])
    say("documents for msme registration")
    assert "Documents needed for MSME / Udyam Registration" in fake.last
    learned = scoped(lambda: cp.db.assistant_learning.find_one({"scope": "chatpilot"}, {"_id": 0}))
    assert learned["meaning"] == {"intent": "checklist", "service": "MSME / Udyam Registration"} and learned["source"] == "auto"
    # someone else writes the same thing: understood the first time
    say("paperwork for my small unit", jid="919700000001@s.whatsapp.net")
    assert "Documents needed for MSME / Udyam Registration" in fake.last


def test_team_teaching_from_the_page(env, fake):
    setup(details=[], details_when="needed")
    scoped(lambda: cp.db.assistant_learning.delete_many({}))
    api = TestClient(env[0], raise_server_exceptions=False)
    staff = headers(env[2], f"{CO}-viewer")
    base = "/api/engagex/whatsapp/chatpilot/learning"
    say("hi")
    say("bhav kya hai")
    r = api.get(base, headers=staff)
    assert r.status_code == 200 and any(u["text"] == "bhav kya hai" for u in r.json()["unknown"])
    r = api.post(base, headers=staff, json={"phrase": "bhav kya hai", "meaning": {"intent": "quote"}})
    assert r.status_code == 200, r.text
    assert api.post(base, headers=staff, json={"phrase": "x y z", "meaning": {"intent": "nonsense"}}).status_code == 400
    say("bhav kya hai")
    assert "Which service" in fake.last
    lid = api.get(base, headers=staff).json()["learned"][0]["id"]
    assert all(u["text"] != "bhav kya hai" for u in api.get(base, headers=staff).json()["unknown"])
    assert api.delete(f"{base}/{lid}", headers=staff).status_code == 200
    assert api.get(base, headers=staff).json()["learned"] == []
