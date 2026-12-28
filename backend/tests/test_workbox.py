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
    assert say(env, "todo send the notice").startswith("📝 *Add this to-do?*\nsend the notice")
    assert rows(env, "todos") == []
    assert say(env, "yes").startswith("✅ *To-do added*")
    say(env, "lead Neha Rao")
    assert say(env, "no") == "👍 Not added."
    assert rows(env, "leads") == [] and len(rows(env, "todos")) == 1
    say(env, "todo something else")
    assert say(env, "yes", now=NOW + timedelta(hours=1)) is None           # the question has lapsed


def test_plain_sentences_are_always_confirmed(env, monkeypatch):
    run(env[1].workbox.update_one({"user_id": ME}, {"$set": {"settings.plain_text": True}}))
    assert say(env, "remind me to renew the licence friday").startswith("📝 *Add this to-do?*\nrenew the licence")
    say(env, "no")

    from backend import whatsapp_lead_ai as ai

    async def fake(prompt):
        return "none" if "holiday" in prompt else "todo call the bank today"
    monkeypatch.setattr(ai, "_call_gemini", fake)
    monkeypatch.setattr(ai, "_call_groq", fake)
    assert say(env, "holiday was nice") is None
    assert say(env, "need to ring the bank").startswith("📝 *Add this to-do?*")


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


def departments_of(env, **who):
    from backend import auth_cache

    for uid, codes in who.items():
        run(env[1].users.update_one({"id": {"me": ME, "sen": STAFF, "kapoor": f"{CO}-r2", "kabir": f"{CO}-k"}[uid]},
                                    {"$set": {"departments": codes}}))
    auth_cache.clear()


def test_workbox_opens_a_menu_and_task_lists_every_name(env):
    departments_of(env, sen=["GST"], kapoor=["ACC"], kabir=["GST"])
    reply = say(env, "WorkBox")
    assert isinstance(reply, wb.Card) and reply == wb.MENU
    names = say(env, "1")                                       # no "who is it for" step
    assert names.startswith("*Select a name*\n1. Me\n2. Kabir Das (GST)\n3. Riya Kapoor (Accounts)\n4. Riya Sen (GST)\n")
    assert say(env, "2") == "*What is the task?*"
    assert say(env, "Lead generation report").startswith("*When is it due?*\n1. Today\n2. Tomorrow\n3. Friday, 6 Mar\n4. No date")
    assert say(env, "2") == "*Priority?*\n1. High\n2. Medium\n3. Low"
    assert say(env, "soon").startswith("🤔 Reply with one of these")
    check = say(env, "1")
    assert check == ("📝 *Add this task?*\nLead generation report\nFor: Kabir Das\nDue: tomorrow\nPriority: High\n\n"
                     "1. Add\n2. Change something\n3. Cancel")
    assert rows(env, "tasks") == []
    assert say(env, "2") == "*Change what?*\n1. Person\n2. Task\n3. Due date\n4. Priority"
    assert say(env, "4").startswith("*Priority?*")
    assert "Priority: Low" in say(env, "3")
    assert say(env, "1").endswith("Reply *undo* to remove it, or *workbox* to add another.")
    (task,) = rows(env, "tasks")
    assert (task["assigned_to"], task["priority"], task["title"]) == (f"{CO}-k", "low", "Lead generation report")


def test_a_task_for_a_department(env):
    departments_of(env, sen=["GST"], kapoor=["ACC"], kabir=["GST"])
    asked = say(env, "create a task for GST")
    assert asked == ("*GST department. Who should do it?*\n1. Kabir Das\n2. Riya Sen\n3. Everyone in GST (one shared task)\n"
                     "4. Me, marked as GST")
    say(env, "3"), say(env, "Reconcile GSTR-2B"), say(env, "5 Mar 4pm")
    check = say(env, "medium")
    assert "For: everyone in GST (Kabir Das, Riya Sen)\nDepartment: GST\nDue: Thu 5 Mar, 4:00 pm\nPriority: Medium" in check
    say(env, "add")
    (task,) = rows(env, "tasks")
    assert task["assigned_to"] == f"{CO}-k" and task["sub_assignees"] == [STAFF] and task["categories"] == ["gst"]
    assert say(env, "task for Accounts").startswith("*Accounts department. Who should do it?*\n1. Riya Kapoor\n2. Me, marked as")
    assert say(env, "cancel") == "👍 Not added."


def test_only_what_is_missing_is_asked(env):
    departments_of(env, sen=["GST"], kapoor=["ACC"])
    which = say(env, "create a task for Riya to send the engagement letter tomorrow")
    assert which == "🤔 Which Riya?\n1. Riya Kapoor (Accounts)\n2. Riya Sen (GST)" or which == "🤔 Which Riya?\n1. Riya Sen (GST)\n2. Riya Kapoor (Accounts)"
    assert say(env, "1").startswith("*Priority?*")
    assert "send the engagement letter\nFor: Riya" in say(env, "2")
    say(env, "cancel")
    assert say(env, "task").startswith("*Select a name*")
    say(env, "cancel")
    assert say(env, "todo") == "*What is the to-do?*"
    say(env, "file papers"), say(env, "4")
    assert say(env, "1").startswith("✅ *To-do added*\nfile papers\n")


def test_a_lead_step_by_step(env):
    say(env, "workbox")
    assert say(env, "3") == "*What is the person's or company's name?*"
    assert say(env, "Neha Rao").startswith("*Phone number?*")
    assert say(env, "12345").startswith("🤔 That is not a 10 digit")
    assert say(env, "98250 00001").startswith("*Which service?*")
    assert "Neha Rao, 98250 00001\nService: Trademark Registration" in say(env, "trademark")
    say(env, "1")
    assert rows(env, "leads")[0]["phone"] == "9825000001"


def test_workbox_stays_silent_while_off_and_private_notes_stay_private(env):
    assert say(env, "1") is None and say(env, "work in progress") is None
    run(env[1].workbox.delete_many({}))
    assert say(env, "workbox") is None and say(env, "create a task for GST") is None


def test_try_it_shows_the_questions_and_saves_nothing(env):
    departments_of(env, sen=["GST"], kabir=["GST"])
    client = TestClient(env[0])
    h = headers(env[2], ME)

    def ask(message):
        return client.post("/api/engagex/whatsapp/workbox/try", headers=h, json={"message": message}).json()["reply"]
    assert ask("workbox") == wb.MENU
    assert ask("task").startswith("*Select a name*")
    assert ask("create a task for GST").startswith("*GST department. Who should do it?*")
    assert ask("task File return @GST").startswith("*GST department.")
    assert "(not added, this is a try)" in ask("lead Neha Rao")
    assert rows(env, "tasks") == [] and rows(env, "leads") == [] and not rows(env, "workbox")[0].get("pending")


def test_no_skips_the_phone_but_does_not_drop_the_lead(env):
    say(env, "lead")
    say(env, "Sample Traders")
    assert say(env, "no").startswith("*Which service?*")
    assert say(env, "no").startswith("📝 *Add this lead?*\nSample Traders")


def test_the_menu_goes_out_with_the_logo(env, monkeypatch):
    from backend import whatsapp_integration as wi

    sent = []

    async def large(path, payload, *a, **k):
        sent.append((path, payload["caption"], payload["mimeType"], len(payload["base64"]) > 1000))
        return {"success": True}
    monkeypatch.setattr(wi, "_bridge_post_large", large)
    run(wb._answer(env[0], wb.SelfMessage(session_id=SESSION, message_id="menu1", jid=SELF, text="workbox")))
    assert sent == [("/send-media-base64", wb.MENU, "image/png", True)]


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


def test_back_and_menu_work_instead_of_silence(env):
    say(env, "workbox")
    assert say(env, "4").startswith("🎉 Nothing is due today.")
    for words in ("Go back", "Previous menu", "Main menu"):          # nothing open: the menu, not silence
        assert say(env, words) == wb.MENU, words
    say(env, "2"), say(env, "Renew the licence")
    assert say(env, "back") == "*What is the to-do?*"
    assert say(env, "Renew the trade licence").startswith("*When is it due?*")
    assert say(env, "2").startswith("📝 *Add this to-do?*")
    assert say(env, "go back").startswith("*When is it due?*")
    assert say(env, "menu") == wb.MENU
    assert rows(env, "todos") == []
    later = NOW + timedelta(minutes=20)                              # not using it any more: a private note
    assert say(env, "go back", now=later) is None and say(env, "menu", now=later) is None


def test_an_unknown_phrase_is_asked_once_and_remembered(env):
    assert say(env, "pending work") is None                          # not using WorkBox: nothing is asked
    say(env, "workbox")
    asked = say(env, "pending work")
    assert asked.startswith("🤔 I did not get *pending work*. What did you mean?\n1. Add a task")
    assert say(env, "4").startswith("👍 I will remember that *pending work* means this.\n\n🎉 Nothing is due today.")
    later = NOW + timedelta(days=2)
    assert say(env, "Pending work!", now=later) == "🎉 Nothing is due today."
    say(env, "workbox")
    assert say(env, "buy milk").startswith("🤔 I did not get")
    assert say(env, "6") == "👍 Kept as your note. I will not ask about it again."
    say(env, "workbox")
    assert say(env, "buy milk") is None
    assert say(env, "Spoke to the auditor about the closing stock and he will revert on Monday") is None


def test_an_ignored_question_is_not_repeated(env):
    say(env, "workbox")
    assert say(env, "blue file").startswith("🤔 I did not get")
    assert say(env, "red file") is None and say(env, "green file") is None


def test_a_learned_word_can_carry_the_task(env):
    say(env, "workbox"), say(env, "kaam")
    assert say(env, "1").startswith("👍 I will remember that *kaam* means this.\n\n*Select a name*")
    say(env, "cancel")
    assert say(env, "kaam: File the annual return").startswith("*Select a name*")


def test_a_nickname_is_explained_once(env):
    asked = say(env, "task Send the draft @Bunty")
    assert asked.startswith("🤔 I don't know anyone called Bunty in your team. Who is it? I will remember.\n1. Me\n")
    number = next(line.split(".")[0] for line in asked.splitlines() if "Kabir Das" in line)
    assert "For: Kabir Das" in say(env, number)
    assert "For: Kabir Das" in say(env, "task Send the final copy @bunty")
    assert [t["assigned_to"] for t in rows(env, "tasks")] == [f"{CO}-k", f"{CO}-k"]


def test_the_page_shows_what_was_learned_and_can_forget_it(env):
    app, raw, dep = env
    run(raw.workbox.update_one({"user_id": ME}, {"$set": {
        "learned": [{"said": "pending work", "does": "list"}],
        "aliases": [{"said": "bunty", "id": f"{CO}-k", "name": "Kabir Das"}]}}))
    client, auth = TestClient(app), headers(dep, ME)
    got = client.get("/api/engagex/whatsapp/workbox", headers=auth).json()["learned"]
    assert got == {"phrases": [{"said": "pending work", "does": "What is due today"}],
                   "names": [{"said": "bunty", "name": "Kabir Das"}]}
    for kind, said in (("phrase", "pending work"), ("name", "bunty")):
        assert client.post("/api/engagex/whatsapp/workbox/forget", headers=auth, json={"kind": kind, "said": said}).status_code == 200
    assert client.get("/api/engagex/whatsapp/workbox", headers=auth).json()["learned"] == {"phrases": [], "names": []}
    assert say(env, "pending work") is None
