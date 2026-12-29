"""Profit shown by accounts in hundreds, a tax credit printed without its sign, and where each proofreading point leads."""
from backend import roc_compliance as rc
from backend import roc_reader_solve as solve
from backend.roc_proofread import proofread

from backend.tests.test_roc_compliance import _body


def _options(**values):
    out = {}
    for key, value in values.items():
        option = solve.Option(float(value), None, 0)
        option.score = 1.0
        out[key] = [option]
    return out


def test_a_tax_credit_printed_without_its_sign_is_read_as_a_credit():
    # in hundreds: 8146 - 2300 + 190 is 6036, the statement prints 6035
    read = _options(profit_before_tax=8146, current_tax=2300, deferred_tax=190, profit_after_tax=6035)
    best, agreed = solve.profit(read, {}, set(), {})
    assert best["deferred_tax"].value == -190 and "profit_after_tax" in agreed


def test_a_tax_charge_stays_a_charge():
    read = _options(profit_before_tax=8146, current_tax=2300, deferred_tax=190, profit_after_tax=5656)
    assert solve.profit(read, {}, set(), {})[0]["deferred_tax"].value == 190


def _accounts(deferred="(19000)", **changes):
    """Made-up accounts in hundreds: the printed totals are Rs. 100 away from the sum of the lines."""
    figures = {"revenue": "30000000", "other_income": "200000", "total_expenses": "29385500", "current_tax": "230000",
               "deferred_tax": deferred}
    statements = [["Revenue from operations", "30000000", "20000000"], ["Other income", "200000", "100000"],
                  ["Total expenses", "29385500", "19000000"], ["Profit before tax", "814600", "1100100"],
                  ["Current tax", "230000", "300000"], ["Profit after tax", "603500", "800100"]]
    return _body(figures=figures, previous={**figures, "revenue": "20000000", "other_income": "100000",
                                           "total_expenses": "19000000", "current_tax": "300000", "deferred_tax": "0"},
                 statements=statements, **changes)


def _found(body, pages=None):
    pages = pages or [dict(p) for p in rc.build_documents(body)]
    return proofread(body, rc._data(body), pages)


def _about_profit(found):
    return [f for f in found if (f.get("fix") or {}).get("kind") == "figures"]


def test_the_printed_profit_is_quoted_where_only_rounding_differs():
    body = _accounts()
    data = rc._data(body)
    assert data["fin"]["pbt"] == "814600" and data["fin"]["pat_abs"] == "603500" and data["prev"]["pat_abs"] == "800100"
    assert not _about_profit(_found(body))


def test_a_wrong_tax_sign_is_offered_with_the_figure_that_settles_it():
    found, = _about_profit(_found(_accounts(deferred="19000")))
    assert found["level"] == "fix" and found["doc"] == "directors_report" and found["find"] == "565500"
    assert found["fix"] == {"kind": "figures", "year": "current", "printed": 603500.0, "worked": 565500.0,
                            "slack": 200.0, "suggest": {"deferred_tax": "(19000)"}}


def test_a_profit_corrected_by_hand_on_the_page_is_not_held_back():
    body = _accounts(deferred="19000", documents=["directors_report"])
    page = dict(rc.build_documents(body)[0])
    page["html"] = page["html"].replace("565500", "6,03,500")
    found, = _about_profit(_found(body, [page]))
    assert found["level"] == "check" and "corrected on the page" in found["text"]
    page["html"] += "<p>Reserves: Rs. 565500/-</p>"          # one place left behind
    found, = _about_profit(_found(body, [page]))
    assert found["level"] == "fix" and found["find"] == "565500" and "still shows" in found["text"]


def test_meeting_dates_lead_to_the_date_to_correct():
    body = _accounts(meeting_dates=["2025-04-25", "2025-11-30", "2025-02-25"])
    meetings = {f["fix"]["value"]: f["fix"]["suggest"] for f in _found(body) if (f.get("fix") or {}).get("kind") == "meeting"}
    assert meetings == {"2025-02-25": "2026-02-25", "2025-11-30": ""}


def test_capital_the_accounts_rounded_off_is_not_a_difference():
    def said(shares):
        body = _accounts(members=[{"name": "Asha Sample", "folio": "1", "shares": shares, "address": "1 Road"}],
                         details={"paid_up_capital": "600500"}, documents=["list_shareholders"])
        return [f for f in _found(body) if "paid-up capital" in f["text"]]

    assert not said("60053")                       # Rs. 600530 against Rs. 600500
    assert said("60500")[0]["fix"] == {"kind": "section", "tab": "mgt", "section": "members"}


def test_blanks_leave_highlighted_and_signature_lines_do_not():
    from backend.roc_proofread import yellow_blanks

    out = yellow_blanks("<p>Place: __________</p><p>Sign: ________________</p>")
    assert out == ('<p>Place: <span style="background-color:#ffff00">__________</span></p><p>Sign: ________________</p>')


def test_the_preview_says_what_to_highlight():
    import asyncio

    marks = asyncio.run(rc.preview(_accounts(deferred="19000", documents=["directors_report"]), user=None))["marks"]
    assert marks == [{"doc": "directors_report", "find": "565500"}]
