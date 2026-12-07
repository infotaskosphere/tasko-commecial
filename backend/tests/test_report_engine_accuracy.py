"""Trademark availability report: the gaps found in review stay closed."""
from backend.report_engine import build_report, status_kind


def _row(name, status, cls=9, aid="1"):
    return {"name": name, "status": status, "class": cls, "application_id": aid}


def test_free_text_statuses_are_classified_by_their_words():
    for live in ("Registered", "Registered ", "Accepted & Advertised", "Opposed", "Marked for Exam",
                 "Formalities Chk Pass", "Send to Vienna Codification", "Objected"):
        assert status_kind(live) == "live", live
    for dead in ("Abandoned", "Refused", "Withdrawn", "Removed"):
        assert status_kind(dead) == "dead", dead
    assert status_kind("") == "unknown"


def test_an_identical_accepted_and_advertised_mark_is_a_conflict():
    r = build_report("SPECTEVO", {"results": [_row("SPECTEVO", "Accepted & Advertised")]}, class_filter=9)
    assert r["overall_status"] == "CONFLICT"


def test_one_identical_live_mark_is_not_averaged_away():
    rows = [_row("SPECTEVO", "Registered", aid="1")] + [_row(f"ZZQ{i}X", "Abandoned", aid=str(i + 2)) for i in range(4)]
    r = build_report("SPECTEVO", {"results": rows}, class_filter=9)
    assert r["risk_score"] >= 90


def test_a_search_that_failed_to_load_never_says_available():
    r = build_report("NEWNAME", {"results": [], "failed_pages": [{"page": 1, "class": 9, "status": None}],
                                 "complete": False}, class_filter=9)
    assert r["overall_status"] != "AVAILABLE" and r["search_incomplete"] is True
    assert "not a clearance" in r["headline"] and r["risk_score"] >= 50


def test_a_clean_complete_search_can_still_be_available():
    r = build_report("NEWNAME", {"results": [], "failed_pages": [], "complete": True}, class_filter=9)
    assert r["overall_status"] == "AVAILABLE" and r["search_incomplete"] is False
