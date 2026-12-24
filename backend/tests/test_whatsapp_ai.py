"""AI only reads the message and picks from the firm's own lists; it never writes a reply or releases a file itself."""
import asyncio

from backend import chatpilot, documents_depot as depot, wa_ai

SETTINGS = chatpilot.clean_settings({"faqs": [{"question": "Office timing?", "answer": "We are open 10 to 7."}]})


def _answers(monkeypatch, value):
    async def fake(prompt):
        return value
    monkeypatch.setattr(wa_ai, "ask_json", fake)


def test_chatpilot_ai_picks_only_from_the_firms_lists(monkeypatch):
    service = chatpilot.enabled_services(SETTINGS)[0]["name"]
    chat = {}
    _answers(monkeypatch, {"intent": "answer", "question": 0, "meaning": "Asks when the office opens", "answer": "made up"})
    got = asyncio.run(chatpilot.ai_meaning("office kab khulta hai", SETTINGS, chat))
    assert got["answer"] == "We are open 10 to 7." and chat["decoded"] == "Asks when the office opens"
    _answers(monkeypatch, {"intent": "answer", "question": 9})
    assert asyncio.run(chatpilot.ai_meaning("something else", SETTINGS, {})) is None
    _answers(monkeypatch, {"intent": "checklist", "service": service})
    assert asyncio.run(chatpilot.ai_meaning("kaunse kagaz chahiye", SETTINGS, {}))["service"] == service
    _answers(monkeypatch, {"intent": "quote", "service": "Not offered"})
    assert asyncio.run(chatpilot.ai_meaning("rate batao", SETTINGS, {}))["service"] is None
    assert asyncio.run(chatpilot.ai_meaning("rate batao", {**SETTINGS, "ai": False}, {})) is None


def test_depot_ai_keeps_only_listed_types_and_the_strictest_rule(monkeypatch):
    rules = depot.default_rules()
    auto, admin = rules["lists"]["auto"][0], rules["lists"]["admin"][0]
    _answers(monkeypatch, {"is_request": True, "types": [admin["id"], "invented"], "months": ["jun", "xx"], "financial_year": "2023-99"})
    got = asyncio.run(depot.ai_request("woh wala kagaz bhejo", rules))
    assert got["types"] == [admin["id"]] and got["months"] == ["jun"] and got["fy"] is None
    types = depot.request_types(auto["keywords"][0], rules, got["types"])
    assert depot.strictest(*[t["tier"] for t in types]) == "admin"
    _answers(monkeypatch, {"is_request": False})
    assert asyncio.run(depot.ai_request("thank you sir", rules)) is None


def test_reading_inside_files_never_allows_automatic_sending(monkeypatch):
    rules = depot.default_rules()
    wanted = rules["lists"]["auto"][0]
    monkeypatch.setattr(depot, "_pdf_text_sync", lambda fid, root: f"{wanted['keywords'][0]} {wanted['label']}" if fid == "a" else "nothing")
    files = [{"id": i, "name": f"scan{i}.pdf", "path": [], "size": "100", "mimeType": "application/pdf"} for i in ("a", "b")]
    found = asyncio.run(depot.content_matches(files, "root", depot.request_types("", rules, [wanted["id"]]), [], {}, rules, set(), "auto"))
    assert [c["file_id"] for c in found] == ["a"] and found[0]["tier"] == "approve" and found[0]["read_inside"]
