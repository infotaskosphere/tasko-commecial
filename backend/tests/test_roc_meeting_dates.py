"""Meeting dates read from uploaded resolutions, minutes, notices and MCA forms. Every name here is made up."""
import asyncio
import io

import pytest
from docx import Document

from backend import roc_meeting_dates as dates
from backend import roc_meeting_link as link
from backend import roc_other_papers as papers
from backend import roc_sphere

NAME = "SAMPLE ORCHARD PRIVATE LIMITED"
OFFICE = "PLOT NO. 11-12, ROAD NO. 3, SAMPLE ESTATE, SAMPLETOWN-390001, INDIA"


def found(text):
    return [(m["kind"], m["date"]) for m in dates.find(text)]


def word(*paragraphs, table=()):
    doc = Document()
    for line in paragraphs:
        doc.add_paragraph(line)
    if table:
        cells = doc.add_table(rows=len(table), cols=1)
        for i, line in enumerate(table):
            cells.cell(i, 0).text = line
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


@pytest.mark.parametrize("text, expected", [
    (f"CERTIFIED TRUE COPY OF THE RESOLUTION PASSED AT THE MEETING OF THE BOARD OF DIRECTORS OF {NAME} HELD AT THE "
     f"REGISTERED OFFICE SITUATED AT {OFFICE} ON 23RD FEBRUARY, 2026 AT 11:00 A.M.", [("board", "2026-02-23")]),
    ("Extract of the minutes of the meeting of the Board of directors of M/s. Sample Orchard Pvt. Ltd. Held at Plot No. - 11-12, "
     "Sampletown. on -14 - 02 - 2026 at 11.00 - A.M.", [("board", "2026-02-14")]),
    (f"NOTICE IS HEREBY GIVEN THAT AN EXTRA-ORDINARY GENERAL MEETING OF {NAME} WILL BE HELD ON 17TH MARCH, 2026 AT 11.00 A.M.",
     [("egm", "2026-03-17")]),
    (f"RESOLUTION PASSED AT THE EXTRA-ORDINARY MEETING OF THE MEMBERS OF {NAME} HELD AT {OFFICE} ON 17th MARCH, 2026",
     [("egm", "2026-03-17")]),
    ("The Chairman informed that the Board of Directors of the company at its meeting held on, 23th February, 2026 decided it.",
     [("board", "2026-02-23")]),
    ("appointed at the Annual General Meeting of the Company, held on 307™ SEPTEMBER, 2025 for the year", [("agm", "2025-09-30")]),
    ("The Board Meeting was held on Monday, the 5th day of January, 2026.", [("board", "2026-01-05")]),
    ("A meeting of the Designated Partners was held on May 4, 2025 at the office.", [("partner", "2025-05-04")]),
    ("Minutes of the Board Meeting dated 12.08.2025", [("board", "2025-08-12")]),
])
def test_the_meeting_and_its_day_are_read(text, expected):
    assert found(text) == expected


@pytest.mark.parametrize("text", [
    "The meeting of the Board of Directors was held at the office. RESOLVED THAT the lease runs from 01/04/2025.",
    "A meeting of the Audit Committee of the Board was held on 12/08/2025.",
    "Office held on lease since 12/08/2025 by the Board of Directors.",
    "Date: 23/02/2026   Place: Sampletown   A copy is held on record.",
    "He is to hold office till the Annual General Meeting to be held in the year 2030.",
    "The Board Meeting was held on 31/02/2026.",
])
def test_other_dates_are_left_alone(text):
    assert found(text) == []


def test_a_filed_adt_1_gives_the_board_meeting_and_the_agm():
    text = ("Form No. ADT-1 3 (d) If yes, date of AGM (DD/MM/YYYY) 30/09/2025 4 (a) Date of appointment 30/09/2025 "
            "Declaration I am authorised by the Board of Directors of the Company vide resolution number* dated 02 "
            "(DD/MM/YYYY)*29/09/2025 to sign this form")
    assert found(text) == [("board", "2025-09-29"), ("agm", "2025-09-30")]


def test_word_papers_are_read_and_only_this_company_s_count():
    mine = word(f"MINUTES OF THE EXTRA ORDINARY GENERAL MEETING OF {NAME} HELD AT {OFFICE} ON 17TH MARCH, 2026",
                table=["The Board of Directors at its meeting held on 23rd February, 2026 proposed this."])
    theirs = word("MEETING OF THE BOARD OF DIRECTORS OF ANOTHER PRIVATE LIMITED HELD ON 02/02/2026")
    forms, cards, others = papers.sort([("minutes.docx", mine), ("other.docx", theirs),
                                        ("moa.docx", word(f"MEMORANDUM OF ASSOCIATION OF {NAME}"))], lambda _: None)
    assert not forms and not cards
    filed = papers.add_to({}, others, {"name": "Sample Orchard Pvt. Ltd."})
    assert [(m["kind"], m["date"], m["files"]) for m in filed["meetings"]] == [
        ("board", "2026-02-23", ["minutes.docx"]), ("egm", "2026-03-17", ["minutes.docx"])]
    assert filed["meetings_elsewhere"] == ["other.docx"]
    assert filed["notes"] == ["moa.docx: nothing for these documents was found in it."]


def test_a_name_wrapped_onto_two_lines_is_still_the_company():
    text = "MINUTES OF THE BOARD MEETING OF SAMPLE ORCHARD\nPRIVATE LIMITED HELD ON 12/08/2025"
    paper = papers._meetings("m.pdf", text, dates.find(text))
    assert papers.meetings_of([paper], {"name": NAME})[0] == [{"kind": "board", "date": "2025-08-12", "files": ["m.pdf"]}]
    assert papers.meetings_of([paper], {"name": "Another Private Limited"}) == ([], ["m.pdf"])


class Companies:
    def __init__(self, row):
        self.row = row

    async def find_one(self, *_):
        return dict(self.row)

    async def update_one(self, _query, change, upsert=False):
        self.row.update(change["$set"])


def test_read_dates_join_the_company_s_records_once_and_fill_the_year(monkeypatch):
    company = Companies({"id": "c1", "company_name": NAME, "category": "private", "record_history": [
        # only a notice was drafted here: not proof by itself
        {"id": "r1", "meeting_type": "board", "meeting_date": "2026-02-23", "generated_documents": [{"doc_type": "notice_board"}]}]})
    monkeypatch.setattr(roc_sphere, "COMPANIES", company)
    read = [{"kind": "board", "date": "2026-02-23", "files": ["BR.docx"]}, {"kind": "board", "date": "2026-02-14", "files": ["bank.pdf"]},
            {"kind": "egm", "date": "2026-03-17", "files": ["notice.docx"]}, {"kind": "partner", "date": "2026-03-01", "files": ["x.pdf"]},
            {"kind": "board", "date": "2015-07-24", "files": ["old.pdf"]}]
    before = link.from_register(company.row["record_history"], 2025)
    assert before["meetings"] == []
    taken = asyncio.run(link.record("c1", read, "Tester"))
    assert [m["kind"] for m in taken] == ["board", "board", "egm", "board"]          # a company has no partners' meetings
    asyncio.run(link.record("c1", read, "Tester"))                                  # the same papers again add nothing
    assert len(company.row["record_history"]) == 4
    assert company.row["last_board_meeting_date"] == "2026-02-23"             # the newest one, not the 2015 paper's
    year = link.from_register(company.row["record_history"], 2025)
    assert [m["date"] for m in year["meetings"]] == ["2026-02-14", "2026-02-23"]
    assert year["egms"] == ["2026-03-17"] and year["partner_meetings"] == []


def test_an_llp_keeps_partners_meetings(monkeypatch):
    llp = Companies({"id": "l1", "company_name": "Sample Ventures LLP", "category": "llp", "record_history": []})
    monkeypatch.setattr(roc_sphere, "COMPANIES", llp)
    asyncio.run(link.record("l1", [{"kind": "partner", "date": "2025-05-04", "files": ["r.docx"]},
                                   {"kind": "board", "date": "2025-05-05", "files": ["r.docx"]}], "Tester"))
    assert link.from_register(llp.row["record_history"], 2025)["partner_meetings"] == ["2025-05-04"]
    assert len(llp.row["record_history"]) == 1


@pytest.mark.parametrize("form", ["mgt7_form", "mgt7a_form"])
def test_the_annual_return_lists_the_egm_with_last_year_s_agm(form):
    from backend import roc_compliance as compliance
    body = compliance.ComplianceIn(
        name=NAME, fy_start=2025, documents=[form], egm_dates=["2026-03-17", "2027-01-05", ""],
        people=[{"name": "Asha Sample", "din": "00000001"}], members=[{"name": "Asha Sample", "shares": "10"}])
    assert compliance._data(body)["egms"] == ["17/03/2026"]               # only the year's
    html = compliance.build_documents(body)[0]["html"]
    assert "EXTRA-ORDINARY GENERAL MEETING" in html and "17/03/2026" in html and "ANNUAL GENERAL MEETING" in html
    assert "05/01/2027" not in html
