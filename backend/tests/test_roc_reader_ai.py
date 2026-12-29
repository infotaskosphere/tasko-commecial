"""The second reading by AI and how the two readings are judged. Every name and number here is made up; nothing is sent."""
import asyncio
import json

import pytest
from fastapi import HTTPException

from backend import roc_reader, roc_reader_ai as ai_reader, roc_reader_parse as parse, roc_reader_review as review_of

BALANCE = {"share_capital": (10000, 10000), "reserves": (5000, 4000), "payables_other": (2000, 1000),
           "cash": (12000, 11000), "trade_receivables": (5000, 4000)}
PROFIT = {"revenue": (9000, 8000), "total_expenses": (7000, 6500), "profit_before_tax": (2000, 1500),
          "current_tax": (500, 300), "profit_after_tax": (1500, 1200)}
TOTALS = {"total_liabilities": (17000, 15000), "total_assets": (17000, 15000)}


def answer(**more):
    figures = [{"key": k, "current": c, "previous": p, "page": 3} for k, (c, p) in {**BALANCE, **PROFIT, **TOTALS}.items()]
    return {"unit": "hundreds", "figures": figures, **more}


def reading(**more):
    return ai_reader.clean(answer(**more))


def rules(skip=(), change=None):
    rows = {k: {"current": parse.Found(c, 80.0, 2), "previous": parse.Found(p, 80.0, 2)}
            for k, (c, p) in {**BALANCE, **PROFIT}.items() if k not in skip}
    for key, value in (change or {}).items():
        rows[key]["current"] = parse.Found(value, 80.0, 2)
    totals = [{"current": parse.Found(c, 95.0, 2), "previous": parse.Found(p, 95.0, 2)} for c, p in TOTALS.values()]
    return {"rows": rows, "totals": totals, "unit": 100, "unit_name": "Hundreds", "paise": 0, "has_statements": True,
            "columns": 2, "lines": []}


def test_only_well_formed_values_survive():
    got = reading(details={"udin": "26 000000 ABCDEF1234", "cin": "not a cin", "signed_on": "2026-09-01", "frn": "123456W"},
                  directors=[{"din": "0000 0011", "name": "Asha Kulkarni"}, {"din": "123", "name": "X"}],
                  board_meetings=["25/04/2025", "someday"])
    assert got["details"]["udin"] == "26000000ABCDEF1234" and got["details"]["cin"] == ""
    assert got["details"]["signed_on"] == "01/09/2026"
    assert [d["din"] for d in got["directors"]] == ["00000011"] and got["meetings"] == ["2025-04-25"]


def test_a_line_the_rules_missed_is_taken_when_the_statements_then_add_up():
    tally = {}
    fin, asked = ai_reader.merge_statements(rules(skip=("payables_other",)), reading(), tally)
    assert fin["rows"]["payables_other"]["current"].value == 2000 and not parse.check_financials(fin)
    assert tally == {"taken": 1, "whole": True, "sound": True} and not asked


def test_a_layout_the_rules_cannot_read_at_all():
    empty = {"rows": {}, "totals": [], "unit": 1, "unit_name": "Rupees", "has_statements": False, "lines": []}
    tally = {}
    fin, _ = ai_reader.merge_statements(empty, reading(), tally)
    assert fin["unit"] == 100 and fin["has_statements"] and not parse.check_financials(fin) and tally["sound"]


def test_figures_that_add_up_are_not_overruled():
    fin, asked = ai_reader.merge_statements(rules(), ai_reader.clean(
        answer(figures=[{"key": "revenue", "current": 9900, "previous": 8000, "page": 3}])), {})
    assert fin["rows"]["revenue"]["current"].value == 9000 and asked[0]["proved"]


def test_the_adding_up_reading_keeps_what_only_the_rules_saw():
    ours = rules(change={"cash": 12900})
    ours["rows"]["exceptional"] = {"current": parse.Found(0, 80.0, 2), "previous": parse.Found(0, 80.0, 2)}
    fin, _ = ai_reader.merge_statements(ours, reading(), {})
    assert fin["rows"]["cash"]["current"].value == 12000 and "exceptional" in fin["rows"] and not parse.check_financials(fin)


def test_two_readings_that_neither_prove_are_asked_about():
    wrong = answer()
    for row in wrong["figures"]:
        if row["key"] == "cash":
            row["current"] = 12500
    fin, asked = ai_reader.merge_statements(rules(change={"cash": 12900}), ai_reader.clean(wrong), {})
    assert [(a["key"], a["ours"], a["theirs"], a["proved"]) for a in asked] == [("cash", 12900, 12500, False)]


def test_different_units_are_never_mixed():
    tally = {}
    fin, asked = ai_reader.merge_statements(rules(), ai_reader.clean(answer(unit="thousands")), tally)
    assert tally == {"unit_differs": 1000} and not asked and fin["rows"]["cash"]["current"].value == 12000


def test_related_rows_missed_or_unreadable_are_filled_and_marked():
    ours = [{"party": "ASHA KULKARNI", "relation": "Relative of director", "nature": "Salary", "amount": 3700.0,
             "sure": False, "unit": 100},
            {"party": "ACME PHARMA", "relation": "", "nature": "Sales", "amount": 0.0, "sure": False, "unit": 100}]
    got = reading(related_unit="hundreds", related_parties=[
        {"party": "Asha Kulkarni", "nature": "Salary", "amount": 3700}, {"party": "Acme Pharma", "nature": "Sales", "amount": 33.78},
        {"party": "Acme Labs", "nature": "Purchase", "amount": 900}])
    notes = []
    rows = ai_reader.merge_related(ours, got, 100, notes)
    assert [(r["party"], r["amount"], r["sure"]) for r in rows] == [
        ("ASHA KULKARNI", 3700.0, True), ("ACME PHARMA", 33.78, False), ("ACME LABS", 900.0, False)]
    assert not notes


def test_meetings_follow_the_reports_own_count():
    got = reading(board_meetings=["25/04/2025", "14/06/2025", "15/12/2025"])
    assert ai_reader.merge_meetings(["2025-04-25", "2025-12-05"], 3, got, 2026)[0] == ["2025-04-25", "2025-06-14", "2025-12-15"]
    assert ai_reader.merge_meetings([], 0, got, 2024)[0] == []            # not this year's dates


def test_the_review_uses_the_second_reading_and_says_so():
    got = reading(details={"company_name": "ACME PRIVATE LIMITED", "udin": "26000000ABCDEF1234"},
                  directors=[{"din": "00000011", "name": "Asha Kulkarni"}],
                  shareholders=[{"name": "Asha Kulkarni", "shares": 100000}])
    review = review_of.build_review({}, {}, [], None, got)
    assert review["checks"][0]["title"] == "Read a second time by AI."
    assert {r["key"] for r in review["balance"]} >= {"share_capital", "cash"} and review["unit_name"] == "Hundreds"
    assert [d["din"] for d in review["directors"]] == ["00000011"]
    assert review["shareholders"][0]["shares"] == 100000
    asked = {d["key"]: d["reason"] for d in review["doubts"]}
    assert "Only the AI reader" in asked["udin"]                          # a UDIN seen once is confirmed by a person


def test_a_reading_that_failed_is_said_and_nothing_else_changes():
    review = review_of.build_review({}, {}, [], None, None, "The Gemini quota or credit is used up.")
    assert review["checks"][0]["title"] == "The AI reading did not run."


class Reply:
    def __init__(self, status, body=None):
        self.status_code, self.body, self.text = status, body, ""

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(self.body)}]}}]}


def test_only_the_files_given_are_sent_and_a_refused_schema_is_asked_again(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    sent = []

    def post(url, headers, json, timeout):
        sent.append((url, headers, json))
        return Reply(400) if len(sent) == 1 else Reply(200, answer())

    got = ai_reader.read([("Audit report", b"%PDF-1")], post)
    assert got["rows"]["cash"]["current"] == 12000 and len(sent) == 2
    assert "test-key" not in sent[0][0] and sent[0][1]["x-goog-api-key"] == "test-key"
    assert "responseSchema" not in sent[1][2]["generationConfig"]
    assert sum("inline_data" in p for p in sent[1][2]["contents"][0]["parts"]) == 1
    with pytest.raises(ai_reader.AiError):
        ai_reader.read([("Audit report", b"%PDF-1")], lambda *a, **k: Reply(429))


def test_off_until_the_server_and_the_office_both_switch_it_on(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("ROC_AI_READER", raising=False)
    assert not ai_reader.switched_on()
    assert asyncio.run(roc_reader._ai_wanted()) is False
    admin = type("U", (), {"role": "admin", "id": "u"})()
    with pytest.raises(HTTPException):
        asyncio.run(roc_reader.set_ai_setting(roc_reader.AiSetting(on=True), admin))
    with pytest.raises(HTTPException):
        asyncio.run(roc_reader.set_ai_setting(roc_reader.AiSetting(on=True), type("U", (), {"role": "staff", "id": "s"})()))
    monkeypatch.setenv("ROC_AI_READER", "on")
    assert ai_reader.switched_on()
