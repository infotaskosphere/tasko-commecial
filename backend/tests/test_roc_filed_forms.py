"""Last year's filed MCA forms, uploaded under "Other documents". Every name and number here is made up."""
import asyncio
import io

from fastapi import HTTPException, UploadFile
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from backend import roc_filed_forms as filed
from backend import roc_reader as rr

CIN = "U85100MH2023NPL000001"
PAGE = (612, 792)


def pdf(draw) -> bytes:
    out = io.BytesIO()
    sheet = canvas.Canvas(out, pagesize=PAGE)
    sheet.setFont("Helvetica", 8)
    draw(sheet)
    sheet.save()
    return out.getvalue()


def row(sheet, y, label, value=""):
    sheet.drawString(30, y, label)
    if value:
        sheet.drawString(420, y, value)


def yes_no(sheet, y, label, answer):
    row(sheet, y, label)
    for word, x in (("Yes", 431), ("No", 521)):
        sheet.drawString(x, y, word)
        sheet.circle(x - 7, y + 3, 5, stroke=1, fill=0)
        if word == answer:
            sheet.circle(x - 7, y + 3, 2, stroke=0, fill=1)


def grid(sheet, y, rows, widths):
    table = Table(rows, colWidths=widths, style=TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0)), ("FONTSIZE", (0, 0), (-1, -1), 7)]))
    table.wrapOn(sheet, *PAGE)
    table.drawOn(sheet, 30, y)


def aoc4(name="SAMPLE CARE FOUNDATION", cin=CIN, member="000123"):
    def draw(c):
        row(c, 760, "Form No. AOC-4")
        row(c, 740, "Corporate Identity Number (CIN)", cin)
        row(c, 720, "Name of the company", name)
        row(c, 670, "To (DD/MM/YYYY)", "31/03/2025")
        row(c, 645, "9 SRN of Form ADT-1  AA0000001     Number of Auditors 1")
        row(c, 625, "(a) Income-tax PAN of auditor or auditor's firm", "ABCDE1234F")
        row(c, 600, "(c) Membership number of auditor or auditor's firm's registration number", member)
        row(c, 575, "(e) Address of the auditor or auditor's firm")
        row(c, 555, "Address Line 1", "12, SAMPLE CHAMBERS,")
        row(c, 535, "Address Line 2", "TEST ROAD,")
        row(c, 505, "City", "PUNE")
        row(c, 485, "State/UT", "Maharashtra")
        yes_no(c, 450, "12 (a) Whether company is maintaining books of account and other relevant books", "No")
        yes_no(c, 420, "1 Whether maintenance of cost records by the company has been mandated", "No")
        grid(c, 300, [["category code", "Description of the category", "Turnover", "Code of 8 digits", "Description", "Turnover"],
                      ["9993", "HUMAN HEALTH SERVICES", "1000", "99935900", "Other social\nservices", "1000"]],
             [70, 130, 60, 80, 130, 60])

    return pdf(draw)


def mgt7(pan="AB******1K", year="2025"):
    def draw(c):
        row(c, 760, "Form No. MGT-7")
        row(c, 740, "Corporate Identity Number (CIN)", CIN)
        row(c, 720, "(b) To date) (DD/MM/YYYY)", f"31/03/{year}")
        row(c, 700, "Latitude details 18.500")
        row(c, 685, "Longitude details 73.800")
        row(c, 660, "(b) Permanent Account Number (PAN) of the company", pan)
        row(c, 640, "(e) Website", "www.samplecare.org")
        row(c, 615, "iv Date of Incorporation (DD/MM/YYYY)", "22/11/2023")
        row(c, 590, "(b) Category of the Company", "Company limited by shares")
        row(c, 560, "(b) If yes, date of AGM (DD/MM/YYYY)", f"28/09/{year}")
        grid(c, 420, [["S. No.", "Group code", "Description of group", "Business Activity\nCode", "Description of activity", "% of turnover"],
                      ["1", "Q", "Human health and social work", "88", "Social work", "100"]], [40, 80, 140, 70, 140, 60])

    return pdf(draw)


COMPANY = {"cin": CIN, "name": "Sample Care Foundation", "mem_no": "123", "frn": ""}


def test_the_financial_statement_form_gives_the_auditor_boxes_and_the_product_codes():
    one = filed.read("aoc.pdf", aoc4())
    assert (one["kind"], one["fy_end"], one["cin"]) == ("AOC-4", 2025, CIN)
    boxes = one["boxes"]
    assert boxes["adt1_srn"] == "AA0000001" and boxes["auditor_pan"] == "ABCDE1234F"
    assert (boxes["auditor_city"], boxes["auditor_state"]) == ("PUNE", "Maharashtra")
    assert (boxes["books_electronic"], boxes["cost_records"]) == ("No", "No")
    assert (boxes["product_code"], boxes["product_code8"], boxes["product_desc8"]) == ("9993", "99935900", "Other social services")
    assert one["auditor_address"] == "12, SAMPLE CHAMBERS, TEST ROAD" and "000123" in one["auditor_ids"]


def test_the_annual_return_gives_stable_facts_and_leaves_starred_values_out():
    one = filed.read("mgt.pdf", mgt7())
    assert one["boxes"] == {"latitude": "18.500", "longitude": "73.800", "website": "www.samplecare.org",
                            "company_category": "Company limited by shares", "previous_agm_date": "2025-09-28",
                            "activity_group": "Q", "activity_group_desc": "Human health and social work",
                            "activity_code": "88", "activity_desc": "Social work", "activity_turnover": "100"}
    assert one["incorporated"] == "2023-11-22" and "*" not in str(one["boxes"])


def test_forms_are_put_together_for_the_right_company_only():
    found = [filed.read("aoc.pdf", aoc4()), filed.read("mgt.pdf", mgt7()),
             filed.read("theirs.pdf", aoc4(name="OTHER TEST PRIVATE LIMITED", cin="U11111MH2010PTC000002")),
             filed.read("note.pdf", pdf(lambda c: [row(c, 700 - 20 * i, "A letter about something else altogether") for i in range(5)]))]
    out = filed.combine(found, COMPANY, 2026)
    assert out["boxes"]["adt1_srn"] == "AA0000001" and out["boxes"]["previous_agm_date"] == "2025-09-28"
    assert out["incorporated"] == "2023-11-22" and out["auditor_address"].startswith("12, SAMPLE")
    notes = " ".join(out["notes"])
    assert "theirs.pdf: this is OTHER TEST PRIVATE LIMITED's form" in notes and "note.pdf: not one of" in notes
    assert "AOC-4 (FY 2024-25)" in notes and "MGT-7 (FY 2024-25)" in notes


def test_another_auditors_details_are_not_carried_over():
    out = filed.combine([filed.read("aoc.pdf", aoc4(member="999999"))], COMPANY, 2026)
    assert not {"auditor_pan", "auditor_city", "adt1_srn"} & set(out["boxes"]) and not out["auditor_address"]
    assert out["boxes"]["product_code"] == "9993" and "another auditor" in " ".join(out["notes"])


def test_last_agm_date_only_from_the_year_just_before():
    old = filed.read("mgt.pdf", mgt7(year="2023"))
    assert "previous_agm_date" not in filed.combine([old], COMPANY, 2026)["boxes"]


def test_an_unreadable_file_is_reported_not_raised():
    out = filed.combine([filed.read("broken.pdf", b"not a pdf")], COMPANY, 2026)
    assert out["boxes"] == {} and "broken.pdf: could not be read" in out["notes"][0]


def test_other_documents_can_be_sent_on_their_own(monkeypatch):
    started = []

    class Companies:
        async def find_one(self, query):
            return {"id": query["id"], "cin": CIN, "company_name": "Sample Care Foundation"}

    monkeypatch.setattr(rr.roc_sphere, "COMPANIES", Companies())
    monkeypatch.setattr(rr, "_begin", lambda user, company, uploads, cards: started.append(uploads) or {"job_id": "j"})
    send = lambda name: asyncio.run(rr.start(
        "c1", master=None, certificate=None, audit=None, financials=None, shareholders=None, kyc=None, names="[]", user=None,
        other=[UploadFile(io.BytesIO(aoc4()), filename=name)], fy_start=2025, mem_no="000123"))
    send("last year.pdf")
    assert started[0]["facts"] == {"cin": CIN, "name": "Sample Care Foundation", "mem_no": "000123", "frn": "", "fy_end": 2026}
    assert started[0]["cards_for"] == [] and started[0]["other"][0][0] == "last year.pdf"
    try:
        send("last year.xlsx")
        raise AssertionError("accepted")
    except HTTPException as e:
        assert e.status_code == 400

    # and the reading itself, in its own process as on the server
    result = rr._read({}, started[0], [])
    assert result["filed"]["boxes"]["product_code"] == "9993" and result["matched"] == {}


LLPIN = "AAA-0002"


def llp_form8(day="2025-3-31", llpin=LLPIN):
    def draw(c):
        row(c, 760, "LLP Form No. 8")
        row(c, 740, "2 Statement of Account and Solvency as at (DD/MM/YYYY)", day)
        row(c, 720, "3(a) Limited Liability Partnership Identification Number (LLPIN)", llpin)
        row(c, 700, "(b) Name of Limited Liability Partnership (LLP)", "SAMPLE PARTNERS LLP")
        row(c, 680, "(d) Jurisdiction of Police Station", "Sample Police Station")
        for y, label, now, before in ((640, "Contribution received", "200,000", "100,000"), (620, "Reserves and surplus", "47,000", "(10,000)"), (600, "Cash and cash equivalents", "247,000", "90,000"),
                                      (560, "Other income", "59,000", "0"), (520, "Profit transferred to Partners account", "-1,000", "0")):
            row(c, y, label)
            c.drawString(274, y - 8, now)
            c.drawString(430, y - 8, before)

    return pdf(draw)


def llp_form11():
    def draw(c):
        row(c, 760, "LLP Form No. 11")
        row(c, 740, "(b) Financial year (To date) (DD/MM/YYYY)", "31/03/2025")
        row(c, 720, "2 LLP identification number (LLPIN)", LLPIN)
        row(c, 700, "3 (a) Name of the Limited Liability Partnership (LLP)", "SAMPLE PARTNERS LLP")
        row(c, 680, "(c) Jurisdiction of Police Station for the registered office", "Sample Police Station")
        row(c, 660, "4 Business Classification (Business/ Profession/Service)", "Service")
        row(c, 640, "5 Principal business activities of the LLP", "62")
        row(c, 620, "(d) Total contribution received from all the partners", "200000")
        row(c, 580, "(a) Designation", "Designated Partner")
        row(c, 560, "(b) Designated Partner Identification number (DPIN)/ Income tax permanent account")
        row(c, 554, "", "00000011")
        row(c, 535, "(c) Name", "ASHA SAMPLE")
        row(c, 515, "(d) Date of Appointment (DD/MM/YYYY)", "05/09/2024")
        row(c, 495, "(i) Obligation of contribution", "100000")
        row(c, 450, "Body Corporate details")
        row(c, 430, "(l) Date of Appointment(DD/MM/YYYY)")

    return pdf(draw)


LLP = {"llp": True, "cin": LLPIN, "name": "Sample Partners LLP"}


def test_last_years_llp_forms_give_the_boxes_the_partners_and_last_years_figures():
    out = filed.combine([filed.read("f8.pdf", llp_form8()), filed.read("f11.pdf", llp_form11())], LLP, 2026)
    assert out["boxes"] == {"police_station": "Sample Police Station", "classification": "Service", "activity_code": "62",
                            "contribution_received": "200000"}
    assert out["partners"] == [{"designated": True, "din": "00000011", "name": "ASHA SAMPLE", "appointed": "2024-09-05", "contribution": "100000"}]
    # the form closes a year earlier: its current column is this year's "last year"
    assert out["accounts"]["contribution"] == ["", "200000"] and out["accounts"]["cash"] == ["", "247000"]
    assert out["accounts"]["to_partners"] == ["", "-1000"]
    this_year = filed.combine([filed.read("f8.pdf", llp_form8(day="2026-3-31"))], LLP, 2026)
    assert this_year["accounts"]["contribution"] == ["200000", "100000"]


def test_llp_forms_of_another_llp_or_on_a_company_are_left_out():
    other = filed.combine([filed.read("f8.pdf", llp_form8(llpin="BBB-0003"))], LLP, 2026)
    assert not other["accounts"] and "not this company's" in other["notes"][0]
    company = filed.combine([filed.read("f8.pdf", llp_form8())], COMPANY, 2026)
    assert not company["accounts"] and "LLP form" in company["notes"][0]
    on_llp = filed.combine([filed.read("aoc.pdf", aoc4())], LLP, 2026)
    assert not on_llp["boxes"] and "company form" in on_llp["notes"][0]


def test_the_llp_reading_takes_last_years_forms(monkeypatch):
    started = []

    class Companies:
        async def find_one(self, query):
            return {"id": query["id"], "llpin": LLPIN, "company_name": "Sample Partners LLP"}

    monkeypatch.setattr(rr.roc_sphere, "COMPANIES", Companies())
    monkeypatch.setattr(rr, "_begin", lambda user, company, uploads, cards: started.append(uploads) or {"job_id": "j"})
    asyncio.run(rr.start_llp("c3", master=None, certificate=None, deed=None, accounts=None, kyc=None, names="[]", user=_admin(),
                             other=[UploadFile(io.BytesIO(llp_form11()), filename="last.pdf")], fy_start=2025))
    assert started[0]["facts"] == {"llp": True, "cin": LLPIN, "name": "Sample Partners LLP", "fy_end": 2026}
    result = rr._read({}, started[0], [])
    assert result["filed"]["boxes"]["activity_code"] == "62" and result["notes"][0].startswith("Read LLP Form 11 (FY 2024-25)")


def _admin():
    from backend.models import User
    return User(id="u", email="a@example.com", full_name="Sample Admin", role="admin")
