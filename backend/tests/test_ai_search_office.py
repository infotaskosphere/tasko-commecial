"""AI Search office data (backend/ai_search_office.py) and AIWeave's account health rules. All data here is made up."""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import ai_search_office as office  # noqa: E402
from backend.ai import aiweave_router as aw  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def test_reading_the_common_wordings():
    read = office.read_rules
    assert read("Which DSCs expire this month?") == ("dsc", {"when": "month"})
    assert read("show expired DSC") == ("dsc", {"when": "expired"})
    assert read("DSC of Asha Rao") == ("dsc", {"when": "all", "name": "Asha Rao"})
    assert read("show my pending tasks") == ("tasks", {"who": "me", "when": "open"})
    assert read("which tasks are overdue?") == ("tasks", {"who": "all", "when": "overdue"})
    assert read("list tasks of Riya") == ("tasks", {"who": "Riya", "when": "open"})
    assert read("show Riya's tasks today") == ("tasks", {"who": "Riya", "when": "today"})
    assert read("What is due this week?") == ("duedates", {"when": "week"})
    assert read("phone number of Sample Traders") == ("client", {"name": "Sample Traders"})
    assert read("how many clients do we have") == ("client_count", {})
    assert read("show open leads") == ("leads", {"which": "open"})
    assert read("which invoices are overdue")[0] == "invoices"
    assert read("how much does Sample Traders owe")[0] == "invoices"
    assert read("create a task to file GSTR-3B @Riya tomorrow") == ("create_task", {"text": "file GSTR-3B @Riya tomorrow"})
    assert read("create a task for Riya to file GSTR-3B") == ("create_task", {"text": "for Riya to file GSTR-3B"})
    assert read("remind me to call the bank tomorrow 4pm") == ("create_todo", {"text": "call the bank tomorrow 4pm"})
    assert read("mark task File GSTR-3B as done") == ("complete_task", {"title": "File GSTR-3B"})


def test_general_questions_and_drafting_stay_with_the_chat():
    for text in ("What is the due date of GSTR-3B?", "Explain the difference between a task and a job",
                 "Draft a polite reminder asking a client for pending TDS documents", "how to apply for a DSC",
                 "What is Section 17(5) of the CGST Act?", "write a Python script for ledgers", "hello"):
        assert office.read_rules(text) is None, text


def test_colleague_named_in_a_title_but_not_a_client():
    team = [{"id": "1", "full_name": "Riya Shah"}, {"id": "2", "full_name": "Dev Patel"}]
    assert office.named_in_title("for Riya to file GSTR-3B", team) == ("file GSTR-3B", team[0])
    assert office.named_in_title("file GSTR-3B for Sample Traders", team) == ("file GSTR-3B for Sample Traders", None)
    # a colleague whose first name is also the first word of a client
    team.append({"id": "3", "full_name": "Sample Admin"})
    assert office.named_in_title("for Riya to file GSTR-3B for Sample Traders tomorrow", team) == ("file GSTR-3B for Sample Traders tomorrow", team[0])
    assert office.named_in_title("file the return for Riya Foods", team) == ("file the return for Riya Foods", None)
    assert office.named_in_title("call the bank for riya tomorrow", team)[1] == team[0]
    assert office.named_in_title("prepare the file for Riya Shah", team) == ("prepare the file", team[0])


def test_periods_money_and_the_planner_answer():
    today = date(2027, 1, 30)
    assert office.window("month", today)[:2] == (today, date(2027, 1, 31))
    assert office.window("next_month", today)[:2] == (date(2027, 2, 1), date(2027, 2, 28))
    assert office.money(1234567.5) == "₹12,34,567.50" and office.money(900) == "₹900"
    assert office.cell("a|b\nc") == "a\\|b c"
    names = ["tasks", "create_todo"]
    assert office.parse_plan('Sure: {"tool":"tasks","args":{"who":"me"}}', names) == ("tasks", {"who": "me"})
    for bad in ('{"tool":"none"}', '{"tool":"dsc"}', "no idea", "{broken"):
        assert office.parse_plan(bad, names) is None


def test_a_busy_account_rests_and_comes_back_but_a_rejected_key_stays_out():
    assert aw.account_state(False, "AUTH_REQUIRED")[0] == "AUTH_REQUIRED"
    for kind in ("RATE_LIMITED", "QUOTA_EXHAUSTED"):
        status, health, until = aw.account_state(False, kind)
        assert status == "CONNECTED" and datetime.fromisoformat(until) < datetime.now(timezone.utc) + timedelta(minutes=16)
    for kind in ("TIMEOUT", "NON_RETRYABLE_ACCOUNT_FAILURE", "CAPACITY_EXHAUSTED"):
        assert aw.account_state(False, kind)[0::2] == ("CONNECTED", None)
    base = {"enabled": True, "health": "UNHEALTHY", "capabilities": ["chat"]}
    payload = aw.Execute(prompt="x", taskType="chat")
    assert aw.eligible({**base, "status": "ERROR"}, payload)             # an account left "ERROR" by the old rules
    assert aw.eligible({**base, "status": "RATE_LIMITED"}, payload)
    assert not aw.eligible({**base, "status": "AUTH_REQUIRED"}, payload)


def test_retired_and_unlisted_models_are_not_tried():
    from backend.ai.omni.selector import CANDIDATE_SELECTOR

    listed = [{"provider": "gemini", "id": "gemini-3.8-flash"}, {"provider": "gemini", "id": "gemini-new-flash"}]
    account = {"provider": "gemini", "retired_models": ["gemini-new-flash"]}
    assert [m.id for m in CANDIDATE_SELECTOR.usable_models(account, listed)] == ["gemini-3.8-flash"]


# ── through the real app ────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def env():
    with swapped_database("office") as (app, raw, dep):
        seed_company(raw, "ofc")
        mods = ["aiweave", "taskosphere", "records"]
        pages = {"aiweave": ["can_view_aiweave"], "taskosphere": ["can_view_tasks", "can_view_todo_dashboard", "can_view_reminders"],
                 "records": ["can_view_all_dsc", "can_view_clients_page"]}
        run(raw.commercial_licenses.update_one({"customer_id": "ofc"}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": pages}}))
        flags = {"can_access_aiweave": True, "can_view_aiweave": True, "can_access_taskosphere": True, "can_access_records": True,
                 "can_view_tasks": True, "can_edit_tasks": True,
                 "can_view_todo_dashboard": True}
        for uid, name, extra in (("ofc-admin", "Meera Boss", {"can_view_all_dsc": True}), ("ofc-viewer", "Riya Shah", {})):
            run(raw.users.update_one({"id": uid}, {"$set": {"full_name": name, "permissions": {**flags, **extra},
                                                            "licensed_modules": mods, "selected_features": pages}}))
        yield {"app": app, "db": raw, "dep": dep, "client": TestClient(app)}


@pytest.fixture(autouse=True)
def clean(request):
    if "env" in request.fixturenames:
        raw = request.getfixturevalue("env")["db"]
        for name in ("tasks", "todos", "leads", "reminders", "dsc_register", "ai_search_cards", "aiweave_conversations"):
            run(raw[name].delete_many({}))


def auth(env, who):
    return headers(env["dep"], {"boss": "ofc-admin", "riya": "ofc-viewer"}[who])


def ask(env, who, text):
    res = env["client"].post("/api/v2/copilot/office/ask", json={"message": text}, headers=auth(env, who))
    assert res.status_code == 200, res.text
    return res.json()


def confirm(env, who, card, cancel=False):
    return env["client"].post("/api/v2/copilot/office/confirm", headers=auth(env, who), json={"card_id": card, "cancel": cancel})


def test_a_task_is_added_only_after_confirm_and_only_once(env):
    out = ask(env, "boss", "create a task for Riya to file GSTR-3B for Sample Traders tomorrow 5pm high")
    card = out["reply"]["proposal"]
    assert dict(card["summary"])["For"] == "Riya Shah" and dict(card["summary"])["Priority"] == "High"
    assert card["title"] == "New task" and dict(card["summary"])["Task"] == "file GSTR-3B for Sample Traders"
    assert run(env["db"]["tasks"].count_documents({})) == 0

    assert confirm(env, "boss", card["id"]).json() == {"state": "done", "result": "✅ Task added."}
    assert confirm(env, "boss", card["id"]).status_code == 409
    assert run(env["db"]["tasks"].count_documents({})) == 1

    listed = ask(env, "riya", "show my pending tasks")["reply"]
    assert "file GSTR-3B for Sample Traders" in listed["content"] and listed["office"] is True
    assert listed["link"]["path"] == "/tasks"


def test_someone_elses_card_cannot_be_used_and_cancel_adds_nothing(env):
    card = ask(env, "boss", "remind me to call the bank tomorrow")["reply"]["proposal"]["id"]
    assert confirm(env, "riya", card).status_code == 404
    assert confirm(env, "boss", card, cancel=True).json()["state"] == "cancelled"
    assert confirm(env, "boss", card).status_code == 409
    assert run(env["db"]["todos"].count_documents({})) == 0


def test_only_the_last_few_cards_are_kept_and_no_chat_is_stored(env):
    for n in range(office.MAX_CARDS + 3):
        ask(env, "boss", f"remind me to call number {n}")
    doc = run(env["db"]["ai_search_cards"].find_one({"user_id": "ofc-admin"}))
    assert len(doc["cards"]) == office.MAX_CARDS
    ask(env, "boss", "show my pending tasks")
    assert run(env["db"]["aiweave_conversations"].count_documents({})) == 0


def test_without_the_page_permission_nothing_is_shown(env):
    reply = ask(env, "riya", "Which DSCs expire this month?")["reply"]
    assert "does not have access to DSC Register" in reply["content"] and "link" not in reply


def test_ordinary_questions_are_not_handled(env):
    assert ask(env, "boss", "What is Section 17(5) of the CGST Act?") == {"handled": False}


def test_dsc_answer_lists_only_the_period_asked_and_never_the_password(env):
    for name, days in (("Asha Rao", 3), ("Kabir Das", 200)):
        run(env["db"]["dsc_register"].insert_one({
            "id": name, "holder_name": name, "dsc_password": "made-up-secret", "expiry_date": (TODAY + timedelta(days=days)).isoformat(),
            "issue_date": "2025-01-01", "current_status": "IN", "created_by": "ofc-admin", "company_id": "ofc"}))
    reply = ask(env, "boss", "which DSCs expire in the next 30 days?")["reply"]
    assert "Asha Rao" in reply["content"] and "Kabir Das" not in reply["content"]
    assert "made-up-secret" not in reply["content"]


def test_testing_all_accounts_records_who_really_answered(env, monkeypatch):
    from backend.ai.omni.adapters.base import ProviderError
    from backend.ai.omni.adapters.registry import ADAPTER_REGISTRY

    class Stub:
        def __init__(self, provider):
            self.provider = provider

        async def send_request(self, account, key, model, req, timeout=60.0):
            if self.provider == "groq":
                raise ProviderError("AUTH_REQUIRED", "bad key sk-abcdefgh12345678", 401, False)
            if model == "gemini-old-flash":
                raise ProviderError("NON_RETRYABLE_ACCOUNT_FAILURE", "This model is no longer available to new users", 404, False)

    async def discovered(row, key):
        return [{"provider": row["provider"], "id": i} for i in (["gemini-old-flash", "gemini-3.8-flash"] if row["provider"] == "gemini" else ["llama-9-test"])]

    monkeypatch.setattr(ADAPTER_REGISTRY, "get_adapter", Stub)
    monkeypatch.setattr(aw, "discover", discovered)
    aw._LAST_CHECK.clear()
    for pid in ("gemini", "groq"):
        run(env["db"].aiweave_provider_accounts.insert_one({
            "id": f"acc-{pid}", "scope_type": "company", "scope_id": "ofc", "company_id": "ofc", "provider": pid, "name": pid,
            "enabled": True, "status": "ERROR", "health": "UNHEALTHY", "allowed_task_types": ["*"], "allowed_users": ["*"],
            "allowed_companies": ["ofc"], "credential_encrypted": "", "capabilities": []}))
    assert env["client"].post("/api/aiweave/accounts/check", headers=auth(env, "riya")).status_code == 403
    res = env["client"].post("/api/aiweave/accounts/check", headers=auth(env, "boss"))
    assert res.status_code == 200, res.text
    rows = {r["provider"]: r for r in res.json()}
    assert rows["gemini"]["check"]["ok"] and rows["gemini"]["check"]["model"] == "gemini-3.8-flash"
    assert rows["gemini"]["status"] == "CONNECTED"
    assert not rows["groq"]["check"]["ok"] and "key was rejected" in rows["groq"]["check"]["reason"]
    assert "sk-abcdefgh" not in res.text
    assert env["client"].post("/api/aiweave/accounts/check", headers=auth(env, "boss")).status_code == 429
    run(env["db"].aiweave_provider_accounts.delete_many({}))


# ── the search box at the top ───────────────────────────────────────────────

def find(env, who, query, category="all"):
    res = env["client"].get("/api/v2/search", params={"query": query, "category": category}, headers=auth(env, who))
    assert res.status_code == 200, res.text
    return res.json()


def test_the_top_search_finds_what_the_person_may_see(env):
    db = env["db"]
    run(db.clients.delete_many({}))
    run(db.clients.insert_many([
        {"id": "c1", "company_id": "ofc", "company_name": "Sample Traders", "client_type": "proprietor", "gstin": "24AAAAA0001A1Z5", "status": "active",
         "created_by": "ofc-admin", "created_at": "2026-12-01T00:00:00+00:00",
         "contact_persons": [{"name": "Asha Rao", "designation": "Owner"}]},
        {"id": "c2", "company_id": "elsewhere", "company_name": "Sample Of Another Firm"}]))
    run(db.tasks.insert_one({"id": "t1", "company_id": "ofc", "title": "GST return", "client_id": "c1", "client_name": "Sample Traders",
                             "status": "pending", "assigned_to": "ofc-admin", "created_by": "ofc-admin", "created_at": datetime.now(timezone.utc).isoformat()}))
    run(db.dsc_register.insert_one({"id": "d1", "company_id": "ofc", "holder_name": "Asha Rao", "associated_with": "Sample Traders",
                                    "issue_date": "2026-01-01T00:00:00+00:00", "expiry_date": "2027-06-01T00:00:00+00:00", "current_status": "IN", "created_by": "ofc-admin",
                                    "created_at": "2026-12-01T00:00:00+00:00"}))
    boss = find(env, "boss", "sample trad")
    assert [c["title"] for c in boss["clients"]] == ["Sample Traders"] and boss["clients"][0]["open_task_count"] == 1
    assert [t["title"] for t in boss["tasks"]] == ["GST return"]
    assert [d["title"] for d in boss["documents"]] == ["DSC of Asha Rao"]
    assert [p["company_name"] for p in find(env, "boss", "asha", "clients")["individuals"]] == ["Sample Traders"]
    assert find(env, "boss", "0001A1")["clients"][0]["id"] == "c1"
    assert find(env, "boss", "another firm")["total"] == 0
    profile = env["client"].get("/api/v2/search/client/c1", headers=auth(env, "boss"))
    assert profile.status_code == 200 and profile.json()["client"]["company_name"] == "Sample Traders"
    assert env["client"].get("/api/v2/search/client/c2", headers=auth(env, "boss")).status_code == 404
    riya = find(env, "riya", "sample trad")                 # no Clients page, no DSC Register, not her task
    assert riya["clients"] == [] and riya["documents"] == [] and riya["tasks"] == []
    assert env["client"].get("/api/v2/search/client/c1", headers=auth(env, "riya")).status_code == 404


def test_a_created_invoice_counts_as_unpaid():
    class Fake:
        user, now = None, datetime.now(timezone.utc)
        today = TODAY

        async def api(self, method, path, **kw):
            day = (TODAY - timedelta(days=3)).isoformat()
            base = {"invoice_type": "tax_invoice", "grand_total": 100, "amount_due": 100, "due_date": day}
            return {"invoices": [{**base, "invoice_no": "A1", "client_name": "Sample Traders", "status": "draft"},
                                 {**base, "invoice_no": "A2", "client_name": "Demo", "status": "paid", "amount_due": 0},
                                 {**base, "invoice_no": "A3", "client_name": "Demo", "status": "cancelled"}]}

    said = run(office.look_invoices(Fake(), {"which": "unpaid"}))
    assert "A1" in said and "A2" not in said and "A3" not in said
