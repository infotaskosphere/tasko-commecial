"""Hearing cause-list reading/matching and the portfolio search filter."""
from backend import tm_hearings
from backend.trademark_portfolio import search_filter

CAUSE_LIST = """
<html><body>
<table class="t"><thead><tr>
  <th>Application Number</th><th>Hearing Room</th><th>Agent Name</th><th>Applicant Name</th>
  <th>Hearing Date (dd-mm-yyyy)</th><th>Hearing Slot</th><th>Application Type</th>
</tr></thead><tbody>
<tr><td>6084436</td><td>Hearing Room</td><td>HARDIK SANGHAVI</td><td>VASAI LIVE NEWS</td><td>08-12-2026</td>
    <td>Morning (10:00 AM TO 01:30 PM)</td><td>National Application(Objected)</td></tr>
<tr><td>4796294</td><td>Hearing Room 2</td><td>SOMEONE ELSE</td><td>ACME PVT LTD</td><td>08-12-2026</td>
    <td>Afternoon (02:30 PM TO 05:00 PM)</td><td>National Application(Review)</td></tr>
<tr><td>5111111</td><td>Hearing Room</td><td>MANTHAN DESAI</td><td>BETA LLP</td><td>09-12-2026</td>
    <td>Morning (10:00 AM TO 01:30 PM)</td><td>Opposition</td></tr>
<tr><td>not a number</td><td></td><td></td><td></td><td>08-12-2026</td><td></td><td></td></tr>
</tbody></table></body></html>
"""


def test_parse_cause_list_reads_columns_by_heading():
    rows = tm_hearings.parse_cause_list(CAUSE_LIST)
    assert [r["application_number"] for r in rows] == ["6084436", "4796294", "5111111"]
    first = rows[0]
    assert first["hearing_date"] == "2026-12-08"
    assert first["agent_name"] == "HARDIK SANGHAVI"
    assert first["applicant_name"] == "VASAI LIVE NEWS"
    assert first["slot"].startswith("Morning")
    assert first["application_type"] == "National Application(Objected)"
    assert first["room"] == "Hearing Room"


def test_match_by_application_number_and_agent_name():
    rows = tm_hearings.parse_cause_list(CAUSE_LIST)
    portfolio = {"4796294": {"id": "tm-1", "application_number": "4796294", "word_mark": "ACME"}}
    found = tm_hearings.match_hearings(rows, portfolio, ["Manthan Desai", "R. Shah"])
    by_no = {h["application_number"]: h for h in found}
    assert set(by_no) == {"4796294", "5111111"}
    assert by_no["4796294"]["matched_by"] == "application" and by_no["4796294"]["word_mark"] == "ACME"
    assert by_no["4796294"]["kind"] == "review"
    assert by_no["5111111"]["matched_by"] == "agent name" and by_no["5111111"]["kind"] == "opposition"


def test_short_agent_names_do_not_match_everyone():
    rows = tm_hearings.parse_cause_list(CAUSE_LIST)
    assert tm_hearings.match_hearings(rows, {}, ["Shah", "R. Sh"]) == []


def test_hearing_kind():
    assert tm_hearings.hearing_kind("National Application(Objected)") == "objection"
    assert tm_hearings.hearing_kind("Rectification") == "rectification"
    assert tm_hearings.hearing_kind("OPPOSITION hearing") == "opposition"


def test_search_filter_numbers_match_exactly():
    flt = search_filter("4796294, 4779643\n4744083", "all")
    assert flt == {"application_number": {"$in": ["4796294", "4779643", "4744083"]}}


def test_search_filter_fields():
    owner = search_filter("Spectevo Healthcare", "owner")
    assert {list(c)[0] for c in owner["$or"]} == {"proprietor", "applicant_name", "client_name", "company_name"}
    mark = search_filter("taskosphere", "mark")
    assert mark == {"$or": [{"word_mark": {"$regex": "taskosphere", "$options": "i"}}]}
    status = search_filter("Opposed", "status")
    assert status["$or"][0]["tm_status"]["$regex"] == "Opposed"
    everything = search_filter("acme (india)", "all")
    fields = {list(c)[0] for c in everything["$or"]}
    assert {"application_number", "word_mark", "proprietor", "tm_status"} <= fields
    assert everything["$or"][0][list(everything["$or"][0])[0]]["$regex"] == r"acme\ \(india\)"


def test_search_filter_text_with_digits_is_contains():
    flt = search_filter("Brand 2020", "all")
    assert "$or" in flt
