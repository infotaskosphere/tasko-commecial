"""What the report itself lists (members, directors, board meetings) and the abbreviations scans carry.

Every name and number here is made up."""
from backend import roc_reader_parse as parse
from backend import roc_reader_review as review_of
from backend import roc_related


def line(text, page=1, top=0):
    words, left = [], 0
    for word in text.split():
        words.append(parse.Word(word, 95.0, (left, top, left + 12 * len(word), top + 20)))
        left += 12 * len(word) + 12
    return parse.Line(page, words)


def page(*texts, number=1, scanned=False):
    return parse.Page(number, [line(t, number, top=i * 30) for i, t in enumerate(texts)], scanned=scanned)


def test_trade_payables_written_with_short_forms():
    for text in ("(i) Total O/s dues of ME and SE", "Total outstanding dues of micro enterprises",
                 "Total outstanding dues of MSME"):
        assert __import__("re").search(parse.ROWS["payables_msme"][1], text, 2), text
    assert __import__("re").search(parse.ROWS["payables_other"][1], "(ii) Total O/s dues of creditors other than ME and SE", 2)


def test_member_list_with_names_running_on():
    rows = parse.parse_member_list([page(
        "SHARE HOLDER LIST AS ON 31/03/2026", "SR.NO. NAME OF MEMBER No. of Shares TOTAL PAID % of total Shares",
        "1 ASHA 6,000 60,000 60.00 %", "BHIMRAO KULKARNI", "2 RAVI NARAYAN IYER 4000 40,000 40.00 %",
        "LIST OF DIRECTORS AS ON 31/03/2026", "1 00000011 ASHA BHIMRAO KULKARNI 15/11/2018")])
    assert [(r["name"], r["shares"].value) for r in rows] == [("ASHA BHIMRAO KULKARNI", 6000), ("RAVI NARAYAN IYER", 4000)]
    assert review_of._whole_list(rows, 100000.0)                 # 10,000 shares of Rs. 10
    assert review_of._whole_list(rows, 0.0)                      # or the percentages make up the whole
    assert not review_of._whole_list(rows[:1], 100000.0)         # half a list is not taken


def test_capital_printed_in_hundreds_still_agrees_with_the_shares():
    assert review_of._capital_slack({"unit": 100, "paise": 0}) == 50
    assert review_of._capital_slack({"unit": 1}) == 1


def test_director_table_names_both_signatories():
    found = parse.parse_audit_report([page(
        "LIST OF DIRECTORS AS ON 31/03/2026", "SR. NO. DIN NAME OF DIRECTOR DATE OF APPOINTMENT",
        "1 00000011 ASHA BHIMRAO KULKARNI 15/11/2018", "2 00000012 RAVI NARAYAN IYER 15/11/2018",
        "DIN : 00000011", "DIN : 00000012")])
    assert {d["din"].value: d["name"] for d in found["directors"]} == {
        "00000011": "ASHA BHIMRAO KULKARNI", "00000012": "RAVI NARAYAN IYER"}


def test_company_name_as_the_report_mostly_writes_it():
    whole = "ACME BIOSCIENCE PRIVATE LIMITED  To the members of ACME BIO SCIENCE PRIVATE LIMITED  For ACME BIOSCIENCE PRIVATE LIMITED"
    assert parse._usual_spelling("ACME BIO SCIENCE PRIVATE LIMITED", whole) == "ACME BIOSCIENCE PRIVATE LIMITED"
    assert parse._usual_spelling("OTHER NAME LIMITED", whole) == "OTHER NAME LIMITED"


def test_borrowings_note_headed_note_and_lettered_items():
    notes = page("Note: 4: Long Term Borrowings (Rupees in Hundreds)", "Particulars 31 March, 2026 31 March, 2025",
                 "(A)Term Loans", "(a) From Banks - -", "(B) Unsecured Loans", "(a) From Related Parties 66,000 11,000",
                 "Total 66,000 11,000", number=2)
    face = {"current": parse.Found(66000.0, 95.0, 1), "previous": None}
    got = parse.borrowings([notes], {"bs": [], "pl": []}, 2, 0, {"long_term_borrowings": face})
    assert {k: f.value for k, f in got["long_term_borrowings"].items()} == {("unsecured", "related parties"): 66000.0}


def test_board_meetings_of_the_year_from_the_table():
    pages = [page("Directors report for the year ended 31st March, 2026",
                  "14. Number of Board Meetings conducted during the year",
                  "The Board met Three times during the Financial Year.",
                  "Sr. No. Date of Board Meeting", "1 25/04/2025 2 2", "z, | 14/06/2025 2 2", "3. 30/11/2025 2 2",
                  "Date: 01/09/2026")]
    assert parse.parse_board_meetings(pages) == {"dates": ["2025-04-25", "2025-06-14", "2025-11-30"], "said": 3}


def test_a_half_covered_date_is_read_again_not_guessed():
    pages = [page("for the year ended 31st March, 2026", "19. Number of meetings of the Board of Directors",
                  "The Board duly met 03 (Three) times", "1. 01/04/2025 2 2", "[' 5/12/2025 2", "3. 05/03/2026 2 2",
                  scanned=True)]
    assert parse.parse_board_meetings(pages)["dates"] == ["2025-04-01", "2026-03-05"]
    again = lambda p: ["Date of Meeting", "01/04/2025", "15/12/2025", "05/03/2026"]
    assert parse.parse_board_meetings(pages, again)["dates"] == ["2025-04-01", "2025-12-15", "2026-03-05"]


def test_related_party_row_with_an_unreadable_amount_is_kept():
    grid = {"columns": [(0, 1)] * 5, "boxes": {}, "rows": [
        ["Sr. No.", "Name of RP", "Relation", "Particulars", "Amount Rs."],
        ["1", "ASHA KULKARNI", "Relative", "Salary", "3700"],
        ["2", "ACME PHARMA", "Related Party Firm hj Company", "Sales", "DoU7S"]]}
    rows, _, _ = roc_related.rows_of(grid)
    assert [(r["party"], r["amount"], r["sure"]) for r in rows] == [("ASHA KULKARNI", 3700.0, True), ("ACME PHARMA", 0.0, False)]
    assert rows[1]["relation"] == "Related Party Firm / Company"
    scan = page("2 ACME PHARMA Related Party Sales 33.78", "1 ACME OTHER Related Party Sales 50", scanned=True)
    assert roc_related._from_line(scan, rows[1]) == 33.78


def test_one_party_is_spelled_as_the_report_writes_it():
    rows = [{"party": "ACME SCIEINCE"}, {"party": "ACME SCIENCE"}]
    roc_related._one_spelling(rows, "Purchase - Acme Science  Sales - Acme Science")
    assert {r["party"] for r in rows} == {"ACME SCIENCE"}


def test_report_meetings_are_recorded_only_for_the_company_the_report_names(monkeypatch):
    import asyncio
    from backend import roc_reader, roc_sphere

    class Companies:
        async def find_one(self, query):
            return {"company_name": "Acme Bioscience Private Limited", "cin": "U00000XX2000PTC000000"}

    monkeypatch.setattr(roc_sphere, "COMPANIES", Companies())
    result = {"fields": {"company_name": {"value": "ACME BIOSCIENCE PRIVATE LIMITED"}},
              "report_meetings": ["2025-04-25", "2025-06-14"], "report_files": ["audit.pdf"]}
    had = [{"kind": "board", "date": "2025-04-25", "files": ["minutes.docx"]}]
    got = asyncio.run(roc_reader._with_report_meetings("c", result, had))
    assert got == [had[0], {"kind": "board", "date": "2025-06-14", "files": ["audit.pdf"]}]
    result["fields"] = {"company_name": {"value": "ANOTHER COMPANY LIMITED"}}
    assert asyncio.run(roc_reader._with_report_meetings("c", result, had)) == had
