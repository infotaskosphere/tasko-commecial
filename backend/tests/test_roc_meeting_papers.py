"""The certified copy and the minutes follow the office's own layouts. Every name here is made up."""
import asyncio
import io

import pytest
from docx import Document

from backend import roc_resolution_formats as formats
from backend import roc_sphere as rs

COMPANY = {"company_name": "Sample Traders Private Limited", "cin": "U00000XX0000PTC000000", "category": "private",
           "registered_office_address": "1 Sample Road, Sampletown",
           "directors": [{"name": "Asha Sample", "din": "00000001"}, {"name": "Vijay Sample", "din": "00000002"}]}
BANK = next(t for t in rs.MEETING_DRAFT_TEMPLATES if t["key"] == "routine_opening_bank_account")


def words(content):
    document = Document(io.BytesIO(content))
    return [p.text for p in document.paragraphs], [[c.text for c in r.cells] for t in document.tables for r in t.rows]


def bank_item(**values):
    filled = rs._resolve_meeting_template(BANK["key"], values, None)
    return rs.ResolutionItem(particulars=filled["title"], resolution_text=filled["resolution"])


def certified(company=COMPANY, **kw):
    item = kw.pop("item", None) or bank_item(
        account_type="Current Account", bank_name="Sample Bank", branch="Main", operating_instruction="any one of",
        authorised_signatories="Asha Sample, Director\nVijay Sample, Director", authorised_person="Asha Sample, Director")
    req = rs.BoardResolutionRequest(meeting_date="2025-04-15", resolutions=[item], **kw)
    return words(rs.build_board_resolution_doc(company, req, "Someone"))[0]


def test_the_certified_copy_is_laid_out_as_the_adt_1_resolution():
    text = [t for t in certified(chairman="Asha Sample", signing_place="Sampletown", signing_date="2025-04-16") if t.strip()]
    assert text[0].startswith("CERTIFIED TRUE COPY OF RESOLUTION PASSED AT THE MEETING OF THE BOARD OF DIRECTORS OF Sample "
                              "Traders Private Limited HELD ON Tuesday, 15 April 2025, AT 11:00 AM AT THE REGISTERED OFFICE "
                              "OF THE COMPANY SITUATED AT 1 Sample Road, Sampletown")
    assert text[1] == "Opening of a Current Account with Sample Bank"
    assert text[2].startswith("“RESOLVED THAT a Current Account be opened in the name of the Company with Sample Bank, Main Branch")
    assert text[3:5] == ["Asha Sample, Director", "Vijay Sample, Director"]
    assert text[5].startswith("RESOLVED FURTHER THAT Asha Sample, Director,") and text[6].endswith("Company.”")
    closing = "\n".join(text[7:])
    assert closing.startswith("CERTIFIED TRUE COPY OF RESOLUTION\nSample Traders Private Limited")
    for line in ("Asha Sample", "Director", "DIN: 00000001", "PLACE: Sampletown", "Date: 16 April 2025"):
        assert line in closing
    assert not any("ROC Sphere" in line or "Prepared by" in line for line in text)


def test_the_company_letterhead_heads_every_page():
    req = rs.BoardResolutionRequest(meeting_date="2025-04-15", resolutions=[bank_item()])
    document = Document(io.BytesIO(rs.build_board_resolution_doc(dict(COMPANY, email="office@example.com"), req, "x")))
    head = "\n".join(p.text for p in document.sections[0].header.paragraphs)
    for line in ("Sample Traders Private Limited", "REG ADD: 1 Sample Road, Sampletown", "CIN: U00000XX0000PTC000000",
                 "office@example.com"):
        assert line in head


def test_an_empty_box_prints_as_a_blank_and_a_secretary_signs_with_a_membership_number():
    text = certified(item=bank_item(bank_name="", account_type="Current Account"), signatory_name="Meera Sample",
                     signatory_designation="Company Secretary", signing_date="")
    body = "\n".join(text)
    assert "{" not in body
    assert f"Opening of a Current Account with {formats.BLANK}" in text
    assert f"Membership No.: {formats.BLANK}" in body and f"Date: {formats.BLANK}" in body and "Company Secretary" in body


def test_a_page_edited_by_hand_is_what_gets_downloaded():
    req = rs.BoardResolutionRequest(meeting_date="2025-04-15", resolutions=[bank_item()],
                                    edited_html="<p>Changed by hand.</p>", edited_options={"paper": "A4"})
    assert "Changed by hand." in words(rs.edited_doc(req))[0]
    for untouched in (None, "", "<p><br></p>", "<p>&nbsp;</p>"):
        assert rs.edited_doc(req.model_copy(update={"edited_html": untouched})) is None


def test_every_ready_made_draft_has_its_full_wording_and_named_boxes():
    assert {t["key"] for t in rs.MEETING_DRAFT_TEMPLATES} == set(formats.FORMATS)
    for template in rs.MEETING_DRAFT_TEMPLATES:
        assert template["resolution"].startswith("RESOLVED THAT") and template["title"]
        text = "\n".join(formats.paragraphs(template["resolution"]))
        assert "{" not in text and "}" not in text and text.startswith("“RESOLVED THAT") and text.endswith("”")


def test_text_without_the_opening_words_gets_them_once():
    assert formats.paragraphs("a thing be done") == ["“RESOLVED THAT a thing be done.”"]
    assert formats.paragraphs("RESOLVED THAT a thing be done.") == ["“RESOLVED THAT a thing be done.”"]


def test_board_minutes_have_the_details_the_attendance_and_the_action_points():
    req = rs.MinutesRequest(meeting_date="2025-04-15", chairman="Asha Sample", directors_present=["Asha Sample"],
                            directors_absent=["Vijay Sample"], meeting_number="4", closing_time="12:00 Noon",
                            action_points=["File the form | Vijay Sample | 30 April", ""],
                            resolutions=[rs.ResolutionItem(particulars="Bank account", resolution_text="an account be opened")])
    text, rows = words(rs.build_minutes_doc(COMPANY, req, "Someone"))
    assert ["Meeting No.", "4"] in rows and ["Chairman", "Asha Sample"] in rows
    assert ["Asha Sample", "Chairman", "Present, in person"] in rows and ["Vijay Sample", "Director", "Leave of absence"] in rows
    assert ["1", "File the form", "Vijay Sample", "30 April"] in rows
    body = "\n".join(text)
    assert "1 of the 2 directors were present" in body and "Votes: Passed unanimously." in body
    assert "requisite quorum" not in body        # one of two is not a quorum, so none is claimed
    assert "closed the meeting at 12:00 Noon" in body and "Prepared by" not in body


@pytest.mark.parametrize("kind,heading", [("agm", "36TH ANNUAL GENERAL MEETING"), ("egm", "36TH EXTRA-ORDINARY GENERAL MEETING")])
def test_general_meeting_minutes_read_as_a_minute_book(kind, heading):
    req = rs.MinutesRequest(meeting_type=kind, meeting_date="2025-09-30", meeting_number="36", chairman="Asha Sample",
                            directors_present=["Asha Sample"], members_in_person="4", members_by_proxy="1",
                            shares_represented="10,000",
                            resolutions=[rs.ResolutionItem(particulars="Adoption of accounts", resolution_text="the accounts be adopted",
                                                           votes="For 5, against 0")])
    text, rows = words(rs.build_minutes_doc(COMPANY, req, "Someone"))
    assert text[0].startswith(f"MINUTES OF THE {heading} OF SAMPLE TRADERS PRIVATE LIMITED HELD ON TUESDAY, 30 SEPTEMBER 2025")
    body = "\n".join(text)
    assert "4 members were present in person, including authorised representatives, and 1 by proxy, holding 10,000" in body
    assert "1. Adoption of accounts (__________ Resolution)" in body
    assert "1. Adoption of accounts" in body and "Votes: For 5, against 0" in body and ["Asha Sample", "Chairman"] in rows


def test_minutes_carry_the_mode_the_background_and_the_book_page():
    req = rs.MinutesRequest(meeting_date="2025-04-15", chairman="Vijay Sample", directors_present=["Asha Sample", "Vijay Sample"],
                            video_attendees=["Asha Sample"], first_page=12,
                            resolutions=[rs.ResolutionItem(particulars="Bank account", resolution_text="an account be opened",
                                                           background="The present account no longer meets the need.")])
    content = rs.build_minutes_doc(COMPANY, req, "Someone")
    text, rows = words(content)
    people = [r for r in rows if len(r) == 3 and r[2].startswith("Present")]
    assert people == [["Vijay Sample", "Chairman", "Present, in person"], ["Asha Sample", "Director", "Present, by video conferencing"]]
    body = "\n".join(text)
    assert "The present account no longer meets the need." in body and "requisite quorum being present" in body
    assert 'w:start="12"' in Document(io.BytesIO(content)).sections[0]._sectPr.xml


def test_the_board_notice_states_what_ss1_asks():
    req = rs.MeetingNoticeRequest(meeting_date="2025-04-15", notice_date="2025-04-01", meeting_number="3",
                                  contact="secretary@example.com", agenda_items=["Accounts"])
    body = "\n".join(words(rs.build_notice_doc(COMPANY, req, "Someone"))[0])
    assert "the 3rd meeting of the Board of Directors" in body and "Tuesday, 15 April 2025" in body
    assert "Registered Office of the Company at 1 Sample Road, Sampletown" in body
    assert "inform secretary@example.com" in body and "shorter notice" not in body and "ROC Sphere" not in body
    late = req.model_copy(update={"notice_date": "2025-04-12"})
    assert "shorter notice" in "\n".join(words(rs.build_notice_doc(COMPANY, late, "Someone"))[0])


def test_a_notice_written_up_after_the_meeting_leaves_its_date_blank():
    req = rs.MeetingNoticeRequest(meeting_date="2020-04-15", agenda_items=["Accounts"])
    body = "\n".join(words(rs.build_notice_doc(COMPANY, req, "Someone"))[0])
    assert f"Date of notice: {formats.BLANK}" in body and "shorter notice" not in body


@pytest.mark.parametrize("kind,ordinary", [("agm", True), ("egm", False)])
def test_adopting_the_accounts_is_ordinary_business_only_at_the_annual_meeting(kind, ordinary):
    item = rs.ResolutionItem(particulars="Adoption of financial statements (Ordinary Resolution)",
                             resolution_text="RESOLVED THAT the accounts be adopted.", ordinary_business=True)
    req = rs.MeetingNoticeRequest(meeting_type=kind, meeting_date="2099-09-30", special_business=[item])
    body = "\n".join(words(rs.build_notice_doc(COMPANY, req, "Someone"))[0])
    assert ("ORDINARY BUSINESS" in body) is ordinary and ("SPECIAL BUSINESS" in body) is not ordinary
    assert ("explanatory statement" in body) is not ordinary


def test_a_notice_item_from_a_ready_made_draft_is_numbered_once(monkeypatch):
    seen = {}

    async def company(*_a, **_k):
        return dict(COMPANY, id="c1")

    def build(_company, req, _who):
        seen["req"] = req
        return b""

    monkeypatch.setattr(rs, "COMPANIES", type("Companies", (), {"find_one": staticmethod(company)})())
    monkeypatch.setattr(rs, "build_notice_doc", build)
    monkeypatch.setattr(rs, "_preview", lambda content: content)
    item = rs.ResolutionItem(particulars="Bank account", resolution_text="RESOLVED THAT an account be opened.")
    req = rs.MeetingNoticeRequest(meeting_date="2099-04-15", template_key="routine_opening_bank_account",
                                  special_business=[item])
    asyncio.run(rs.generate_notice("c1", req, None, preview=True))
    assert seen["req"].agenda_items == [] and len(seen["req"].special_business) == 1


def test_meeting_papers_download_together_each_in_its_own_page_setup(monkeypatch):
    import zipfile

    from pypdf import PdfReader

    from backend import roc_compliance as rc

    async def noop(*a, **k):
        return None

    async def body_of(response):
        return b"".join([chunk async for chunk in response.body_iterator])

    monkeypatch.setattr(rc.document_log, "record", noop)
    body = rc.DownloadIn(company="Sample Traders Private Limited", name="Sample Traders Private Limited", pages=[
        rc.PageIn(key="meeting_board-resolution", title="Board Resolution", html="<p>Resolution page</p>", folder="Meeting documents",
                  options={"base_font": "Cambria", "base_size": 11}),
        rc.PageIn(key="meeting_minutes", title="Minutes of Meeting", html="<p>Minutes page</p>", folder="Meeting documents",
                  options={"base_font": "Times New Roman", "base_size": 12}, first_page=7),
    ])

    async def run(kind, files="word"):
        response = await rc.download(body, kind, files, None)
        return response.headers["content-disposition"], await body_of(response)

    name, data = asyncio.run(run("zip"))
    assert "Meeting papers - Sample Traders Private Limited.zip" in name
    packed = zipfile.ZipFile(io.BytesIO(data))
    resolution, minutes = (Document(io.BytesIO(packed.read(n))) for n in packed.namelist())
    assert resolution.styles["Normal"].font.name == "Cambria" and minutes.styles["Normal"].font.name == "Times New Roman"
    foot = lambda doc: " ".join(p.text for p in doc.sections[0].footer.paragraphs)
    assert "Chairman's initials" in foot(minutes) and "Chairman's initials" not in foot(resolution)

    name, data = asyncio.run(run("pdf"))
    assert "Meeting papers" in name
    assert len(PdfReader(io.BytesIO(data)).pages) == 2
