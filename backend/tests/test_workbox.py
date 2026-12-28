"""ChatPilot > WorkBox: tasks, to-dos and leads added by messaging your own WhatsApp number, through the web app's API."""
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import workbox as wb  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "wbx"
ME, STAFF = f"{CO}-admin", f"{CO}-viewer"
SESSION = "wa_wb_session"
SELF = "919800000001@s.whatsapp.net"
NOW = datetime(2026, 3, 2, 4, 30, tzinfo=timezone.utc)      # Monday 2 March 2026, 10:00 am IST


@pytest.fixture(scope="module")
def env():
    with swapped_database("workbox") as e:
        app, raw, dep = e
        seed_company(raw, CO, "Sample & Co")
        mods = ["finix", "proposals", "engagex", "records", "taskosphere"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        for uid, name in ((ME, "Asha Verma"), (STAFF, "Riya Sen")):
            run(raw.users.update_one({"id": uid}, {"$set": {"full_name": name}}))
        for uid, name in ((f"{CO}-r2", "Riya Kapoor"), (f"{CO}-k", "Kabir Das")):
            doc = run(raw.users.find_one({"id": STAFF}, {"_id": 0}))
            run(raw.users.insert_one({**doc, "id": uid, "email": f"{uid}@{CO}.test", "full_name": name}))
        run(raw.whatsapp_sessions.insert_one({"session_id": SESSION, "company_id": CO, "added_by": ME}))
        yield e


@pytest.fixture(autouse=True)
def clean(env):
    raw = env[1]
    for name in ("workbox", "tasks", "todos", "leads", "reminders"):
        run(raw[name].delete_many({}))
    run(raw.workbox.insert_one({"user_id": ME, "settings": {"enabled": True, "confirm_first": False, "plain_text": False}}))


_n = [0]


def say(env, text, *, now=NOW, message_id=None, session=SESSION):
    _n[0] += 1
    return run(wb.handle(env[0], session_id=session, message_id=message_id or f"m{_n[0]}", text=text, now=now))


def rows(env, name):
    return run(env[1][name].find({}, {"_id": 0}).to_list(50))


def test_reading_dates_times_names_and_priority():
    item = wb.parse_item("task", "File GSTR-3B for Sample Traders FY 2025-26 @Riya tomorrow 5pm high", NOW)
    assert item == {"kind": "task", "title": "File GSTR-3B for Sample Traders FY 2025-26", "names": ["Riya"],
                    "priority": "high", "day": "2026-03-03", "clock": "17:00"}
    cases = {
        "Pay challan by 28/12": ("Pay challan", "2026-12-28", ""),
        "Visit High Court on 5 Mar at 11:30": ("Visit High Court", "2026-03-05", "11:30"),
        "Send 10-11 reconciliation friday": ("Send 10-11 reconciliation", "2026-03-06", ""),
        "Renew DSC in 2 weeks": ("Renew DSC", "2026-03-16", ""),
        "File return due 15-01-2027": ("File return", "2027-01-15", ""),
        "Old date 1 jan": ("Old date", "2027-01-01", ""),
        "Call now 9am": ("Call now", "2026-03-03", "09:00"),          # 9 am has passed: tomorrow
        "Balance sheet of 3 firms": ("Balance sheet of 3 firms", "", ""),
    }
    for text, (title, day, clock) in cases.items():
        got = wb.parse_item("todo", text, NOW)
        assert (got["title"], got["day"], got["clock"]) == (title, day, clock), text
    lead = wb.parse_item("lead", "Amit Shah +91 98250 00000 trademark", NOW)
    assert (lead["name"], lead["phone"], lead["about"]) == ("Amit Shah", "9825000000", "trademark")
    lead = wb.parse_item("lead", "Sample Traders, GST registration", NOW)
    assert (lead["name"], lead["phone"], lead["about"]) == ("Sample Traders", "", "GST registration")
    for note in ("Buy milk", "list of things", "done with the audit", "help me later", "Task-force meeting"):
        assert wb.command_of(note)[0] is None, note
    assert wb.command_of("To do: call bank") == ("todo", "call bank")


def test_task_for_a_colleague_and_undo(env):
    reply = say(env, "task File GSTR-3B for Sample Traders @Kabir tomorrow 5pm high")
    assert reply == ("✅ *Task added*\nFile GSTR-3B for Sample Traders\nFor: Kabir Das\nDue: tomorrow, 5:00 pm\nPriority: High\n"
                     "Reply *undo* to remove it.")
    (task,) = rows(env, "tasks")
    assert (task["assigned_to"], task["created_by"], task["priority"]) == (f"{CO}-k", ME, "high")
    assert str(task["due_date"]).startswith("2026-03-03T11:30")
    assert say(env, "undo").startswith("🗑️ Removed: File GSTR-3B")
    assert rows(env, "tasks") == []


def test_two_people_with_one_name_are_asked_about(env):
    assert say(env, "task Call the client @Riya").startswith("🤔 Which Riya?\n1. ")
    assert rows(env, "tasks") == []
    assert say(env, "Kapoor is busy") is None                 # not an answer: stays a note
    assert "For: " in say(env, "2")
    (task,) = rows(env, "tasks")
    assert task["assigned_to"] in (STAFF, f"{CO}-r2")


def test_todo_with_a_reminder_list_and_done(env):
    assert say(env, "todo call the bank today 4pm") == (
        "✅ *To-do added*\ncall the bank\nReminder: today, 4:00 pm\nReply *undo* to remove it.")
    (todo,), (reminder,) = rows(env, "todos"), rows(env, "reminders")
    assert todo["user_id"] == ME and reminder["user_id"] == ME and reminder["remind_at"].startswith("2026-03-02T10:30")
    say(env, "task Prepare invoice today")
    listed = say(env, "list")
    assert listed.startswith("*Due today*\n1. call the bank\n2. Prepare invoice")
    assert say(env, "done 2") == "✅ Done: Prepare invoice"
    assert rows(env, "tasks")[0]["status"] == "completed"
    assert say(env, "done 1") == "✅ Done: call the bank"
    assert rows(env, "todos")[0]["is_completed"] is True
    assert say(env, "list") == "🎉 Nothing is due today."
    assert say(env, "done 7").startswith("🤔")


def test_lead_is_added_once_per_number(env):
    reply = say(env, "lead Amit Shah 98250 00000 trademark")
    assert reply == ("✅ *Lead added in LeadSense*\nAmit Shah, 98250 00000\nService: Trademark Registration\n"
                     "Reply *undo* to remove it.")
    assert say(env, "lead Amit 9825000000 gst registration").startswith("✅ *Lead updated in LeadSense*\nAmit Shah")
    (lead,) = rows(env, "leads")
    assert lead["services"] == ["Trademark Registration", "GST Registration"] and lead["source"] == "whatsapp"


def test_off_until_switched_on_private_notes_and_repeats(env):
    run(env[1].workbox.delete_many({}))
    assert say(env, "task Something") is None and rows(env, "tasks") == []
    client = TestClient(env[0])
    h = headers(env[2], ME)
    assert client.get("/api/engagex/whatsapp/workbox", headers=h).json()["settings"]["enabled"] is False
    client.put("/api/engagex/whatsapp/workbox", headers=h, json={"enabled": True})
    assert say(env, "PAN of the client is with Kabir") is None
    assert "seen" not in (rows(env, "workbox")[0]) or rows(env, "workbox")[0]["seen"] == []      # nothing kept
    assert say(env, "todo one", message_id="same")
    assert say(env, "todo one", message_id="same") is None and len(rows(env, "todos")) == 1
    assert say(env, "todo two", session="wa_unknown") is None
    old = (NOW - timedelta(days=2)).timestamp()
    assert run(wb.handle(env[0], session_id=SESSION, message_id="old", text="todo late", timestamp=old, now=NOW)) is None


def test_ask_before_adding(env):
    run(env[1].workbox.update_one({"user_id": ME}, {"$set": {"settings.confirm_first": True}}))
    assert say(env, "todo send the notice").startswith("📝 Shall I add this to-do?\nsend the notice")
    assert rows(env, "todos") == []
    assert say(env, "yes").startswith("✅ *To-do added*")
    say(env, "lead Neha Rao")
    assert say(env, "no") == "👍 Not added."
    assert rows(env, "leads") == [] and len(rows(env, "todos")) == 1
    say(env, "todo something else")
    assert say(env, "yes", now=NOW + timedelta(hours=1)) is None           # the question has lapsed


def test_plain_sentences_are_always_confirmed(env, monkeypatch):
    run(env[1].workbox.update_one({"user_id": ME}, {"$set": {"settings.plain_text": True}}))
    assert say(env, "remind me to renew the licence friday").startswith("📝 Shall I add this to-do?\nrenew the licence")
    say(env, "no")

    from backend import whatsapp_lead_ai as ai

    async def fake(prompt):
        return "none" if "holiday" in prompt else "todo call the bank today"
    monkeypatch.setattr(ai, "_call_gemini", fake)
    monkeypatch.setattr(ai, "_call_groq", fake)
    assert say(env, "holiday was nice") is None
    assert say(env, "need to ring the bank").startswith("📝 Shall I add this to-do?")


def test_try_adds_nothing_and_the_page_lists_what_came_in(env, monkeypatch):
    client = TestClient(env[0])
    h = headers(env[2], ME)
    res = client.post("/api/engagex/whatsapp/workbox/try", headers=h, json={"message": "task Draft the reply @Kabir tomorrow"})
    assert "Draft the reply" in res.json()["reply"] and "not added" in res.json()["reply"]
    assert rows(env, "tasks") == []
    say(env, "todo pay rent")

    async def sessions():
        return [{"sessionId": SESSION, "status": "connected", "phoneNumber": "919800000001"}]
    from backend import whatsapp_integration as wi

    monkeypatch.setattr(wi, "_get_cached_sessions", sessions)
    page = client.get("/api/engagex/whatsapp/workbox", headers=h).json()
    assert page["number"] == {"phone": "919800000001", "connected": True, "user": "Asha Verma"}
    assert [(r["kind"], r["title"], r["status"]) for r in page["recent"]] == [("todo", "pay rent", "Added")]
    # someone who has not connected a number sees that, not another person's items
    other = client.get("/api/engagex/whatsapp/workbox", headers=headers(env[2], STAFF))
    assert other.status_code in (200, 403)
    if other.status_code == 200:
        assert other.json()["number"] is None and other.json()["recent"] == []


def test_nobody_outside_the_server_can_act_as_someone(env):
    from backend.internal_actor import acting_user

    client = TestClient(env[0])
    say(env, "todo check the lock")
    assert acting_user() == ""                                             # nothing lingers after a message
    res = client.get("/api/todos", headers={"Authorization": "Bearer in-process"})
    assert res.status_code == 401
    run(env[1].users.update_one({"id": ME}, {"$set": {"is_active": False}}))
    from backend import auth_cache

    auth_cache.clear()
    try:
        assert say(env, "todo after being switched off") is None and len(rows(env, "todos")) == 1
    finally:
        run(env[1].users.update_one({"id": ME}, {"$set": {"is_active": True}}))
        auth_cache.clear()


def test_the_bridge_webhook_replies_on_the_same_chat(env, monkeypatch):
    from backend import whatsapp_integration as wi

    sent = []

    async def post(path, payload, *a, **k):
        sent.append((path, payload))
        return {"success": True}
    monkeypatch.setattr(wi, "_bridge_post", post)
    body = wb.SelfMessage(session_id=SESSION, message_id="hook1", jid=SELF, text="help")
    run(wb._answer(env[0], body))
    assert sent == [("/send", {"to": SELF, "message": wb.HELP, "sessionId": SESSION})]
    monkeypatch.setenv("WA_BRIDGE_SECRET", "bridge-secret-for-tests")
    client = TestClient(env[0])
    res = client.post("/api/whatsapp/hub/webhook/self-message", json=body.model_dump())
    assert res.status_code in (401, 403)                                   # only the bridge may call it
