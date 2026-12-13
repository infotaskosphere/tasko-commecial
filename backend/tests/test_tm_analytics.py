"""Risk scores, portfolio health, analytics numbers and the three report formats."""
import asyncio
import io
import sys
import warnings
from datetime import date

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_analytics as ta  # noqa: E402

warnings.filterwarnings("ignore")
TODAY = date(2026, 12, 13)


def run(c):
    return asyncio.run(c)


def test_risk_score_and_levels():
    assert ta.risk_score("exact", True, "Registered") == 100            # capped
    assert ta.risk_level(ta.risk_score("phonetic", True, "Pending")) == "High"
    assert ta.risk_level(ta.risk_score("contains", False, "Pending")) == "Medium"
    assert ta.risk_level(ta.risk_score("exact", True, "Abandoned")) in ("Low", "Medium")    # a dead mark counts for far less
    assert ta.risk_score("similar", False, "Pending") < ta.risk_score("similar", True, "Pending")
    assert [ta.risk_level(s) for s in (90, 70, 50, 10)] == ["Critical", "High", "Medium", "Low"]


def test_health_score_bounds():
    assert ta.health_score(0, 0, 0, 0) == 100
    assert ta.health_score(2, 1, 3, 4) == 100 - 16 - 10 - 9 - 8
    assert ta.health_score(99, 99, 99, 99) == 100 - 30 - 30 - 25 - 10 == 5


@pytest.fixture
def db(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_an_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    run(new.trademark_sphere.insert_many([
        {"id": "a", "word_mark": "ACME", "application_number": "1", "class_number": "25", "tm_status": "Registered", "filing_date": "2026-11-05", "valid_upto": "2026-12-20"},
        {"id": "b", "word_mark": "BOLT", "application_number": "2", "class_number": "9", "tm_status": "Objected", "exam_report_date": "2026-10-01"},
        {"id": "c", "word_mark": "OLD", "application_number": "3", "class_number": "25", "tm_status": "Registered", "valid_upto": "2026-11-01"},
        {"id": "z", "word_mark": "THEIRS", "application_number": "9", "tm_status": "Pending", "relation": "opposition"},
    ]))
    run(new.tm_lookalikes.insert_many([
        {"id": "l1", "tm_id": "a", "my_mark": "ACME", "their_mark": "ACMEE", "match_type": "exact", "same_class": True, "their_status": "Registered", "state": "new"},
        {"id": "l2", "tm_id": "a", "my_mark": "ACME", "their_mark": "ACMY", "match_type": "similar", "same_class": False, "their_status": "Pending", "state": "dismissed"},
    ]))
    return new


def test_analytics_numbers(db):
    a = run(ta.build_analytics(today=TODAY))
    t = a["tiles"]
    assert t["marks"] == 3 and t["objected"] == 1 and t["renewals_90"] == 1 and t["replies_overdue"] == 1   # opposition-side mark excluded
    assert a["risk_levels"]["Critical"] == 1 and len(a["top_risks"]) == 1                                   # dismissed match ignored
    assert a["top_risks"][0]["action"].startswith("Act now")
    assert a["health"] == ta.health_score(1, 1, 1, 1) and a["trend"][-1] == {"month": "2026-12", "filed": 0}
    assert {"month": "2026-11", "filed": 1} in a["trend"]
    assert run(ta.build_analytics("9", today=TODAY))["tiles"]["marks"] == 1                                  # class filter


def test_reports_open_in_their_apps(db):
    a = run(ta.build_analytics(today=TODAY))
    assert ta.report_pdf(a, "Firm").startswith(b"%PDF")
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(ta.report_xlsx(a)))
    assert {"Summary", "By class", "Risks"} <= set(wb.sheetnames) and wb["Risks"]["B2"].value == a["top_risks"][0]["score"]
    from pptx import Presentation
    assert len(Presentation(io.BytesIO(ta.report_pptx(a))).slides) == 3


def test_weekly_digest_sends_once_a_week(db, monkeypatch):
    sent = []

    async def notify(title, message):
        sent.append(title)
    monkeypatch.setattr(ta, "_notify_managers", notify)
    assert run(ta.send_weekly_digest(TODAY)) is True and run(ta.send_weekly_digest(date(2026, 12, 15))) is False
    assert run(ta.send_weekly_digest(date(2026, 12, 20))) is True and len(sent) == 2
