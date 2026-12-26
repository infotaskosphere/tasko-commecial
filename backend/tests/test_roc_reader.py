"""Reading the year's papers for ROC filing. Every name and number here is made up."""
import io

import openpyxl

from backend import roc_reader_parse as parse
from backend import roc_reader_review as review
from backend import roc_sphere


def line(text, page=1, conf=95.0, top=0, gap_after=()):
    """A line of words ten pixels a letter; a word whose position is in gap_after is followed by a wide gap."""
    words, x = [], 0
    for i, w in enumerate(text.split(" ")):
        words.append(parse.Word(w, conf, (x, top, x + len(w) * 10, top + 20)))
        x += len(w) * 10 + (400 if i in gap_after else 10)
    return parse.Line(page, words)


def page(*texts, number=1):
    return parse.Page(number, [line(t, number, top=i * 30) for i, t in enumerate(texts)], scanned=False)


def test_this_years_column_is_taken_even_when_the_heading_is_misread():
    sheet = page("Balance Sheet As At 31% March, 2026", "Particulars Note 31% March, 2026 31°t March, 2025",
                 "Share Capital 3 7,000.00 7,000.00", "Reserves and Surplus 4 (3,000.00) (5,000.00)",
                 "Total 4,000.00 2,000.00")
    fin = parse.parse_financials([sheet])
    assert fin["columns"] == 2
    assert fin["rows"]["share_capital"]["current"].value == 7000
    assert fin["rows"]["reserves"]["current"].value == -3000
    assert fin["rows"]["reserves"]["previous"].value == -5000


def test_a_figure_split_in_two_and_a_numbered_label():
    label, values = parse.split_row(line("(a) Share capital 1 ,000.00 1 ,000.00"), 2)
    assert label.lower().startswith("share capital")
    assert [v[0] for v in values] == [1000.0, 1000.0]


def test_the_auditor_is_read_from_his_own_side_of_the_signature_block():
    lines = [line("To the Members of SAMPLE TRADERS PRIVATE LIMITED"),
             line("For ABC AND ASSOCIATES For and on behalf of the Board", gap_after={3}),
             line("Ravi Mehta Kiran Shah", gap_after={1}),
             line("(Partner) Director", gap_after={0})]
    for i, x in enumerate(lines):
        for w in x.words:
            w.box = (w.box[0], i * 30, w.box[2], i * 30 + 20)
    found = parse.parse_audit_report([parse.Page(1, lines, scanned=False)])
    assert found["company_name"].value == "SAMPLE TRADERS PRIVATE LIMITED"
    assert found["firm_name"].value == "ABC AND ASSOCIATES"
    assert found["auditor_name"].value == "RAVI MEHTA"


def test_directors_from_the_excel_master_data():
    book = openpyxl.Workbook()
    ws = book.active
    ws.append(["Director/SignatoryDetails"])
    ws.append(["Sr. No", "DIN/PAN", "Name", "Designation", "Category", "Date of Appointment", "Cessation Date", "Signatory"])
    ws.append([1, "01234567", "Asha Rao", "Director", "Professional", "13/11/2022", "-", "Yes"])
    ws.append([2, "ABCDE1234F", "A Manager", "Manager", "-", "13/11/2022", "-", "Yes"])
    raw = io.BytesIO()
    book.save(raw)
    people = roc_sphere.extract_mca_master_data("master.xlsx", raw.getvalue())["_directors"]
    assert [(p["name"], p["din"]) for p in people] == [("ASHA RAO", "01234567")]


def test_the_client_directory_is_filled_but_never_overwritten_unasked():
    client = {"company_name": "Sample Traders", "email": "own@example.com", "pan": "",
              "contact_persons": [{"name": "Asha Rao", "designation": "Director", "phone": "900", "din": ""},
                                  {"name": "Old Person", "designation": "Director", "din": "00000009"}]}
    values = {"company_name": "SAMPLE TRADERS PRIVATE LIMITED", "email": "mca@example.com", "pan": "ABCDE1234F"}
    changes = {c["key"]: c["action"] for c in review.directory_changes(
        client, values, [{"name": "ASHA RAO", "din": "01234567"}])}
    assert changes["company_name"] == "ask"
    assert changes["email"] == "keep"
    assert changes["pan"] == "add"
    assert changes["director:01234567"] == "add"
    assert changes["flag:00000009"] == "flag"


def test_balance_sheet_that_does_not_add_up_is_reported():
    sheet = page("Balance Sheet As At 31 March 2026", "Share Capital 1,000.00", "Reserves and Surplus 500.00",
                 "Total 9,999.00")
    problems = parse.check_financials(parse.parse_financials([sheet]))
    assert any(p["key"].startswith("total") and p["added"] == 1500 for p in problems)


def test_a_udin_the_scan_has_spaced_out_is_still_read():
    found = parse.parse_audit_report([page("Membership No. 111222", "UDIN: 26333444ABCDEF 1234", "Place: SURAT")])
    assert found["udin"].value == "26333444ABCDEF1234"


def test_a_client_is_found_however_the_name_is_typed(monkeypatch):
    import asyncio

    async def clients():
        return [{"id": "k1", "company_name": "Sample Traders Pvt. Ltd.", "cin": ""},
                {"id": "k2", "company_name": "Other Sample Private Limited", "cin": "U51909GJ2021PTC000009"}]

    monkeypatch.setattr(roc_sphere, "_all_clients", clients)
    ask = lambda name, number="": asyncio.run(roc_sphere.match_client(name, number, current_user=None))["match"]
    assert ask("SAMPLE TRADERS PRIVATE LIMITED")["client_id"] == "k1"
    assert ask("Typed differently", "u51909gj2021ptc000009")["client_id"] == "k2"
    assert ask("Other Sample Private Limited", "U51909GJ2022PTC000010") is None
    assert ask("Brand New Company Private Limited") is None


def test_board_meetings_and_attendance_reach_the_directors_report():
    from backend import roc_compliance as rc
    body = rc.ComplianceIn(people=[{"name": "Asha Sample", "din": "00000001"}, {"name": "Kiran Sample", "din": "00000002"}],
                           meeting_count=4, meeting_dates=["2025-12-15", "2025-06-28"], meeting_absent=[["Kiran Sample"]],
                           documents=["directors_report", "bm_attendance"])
    d = rc._data(body)
    assert (d["meeting_count"], d["meetings"]) == ("4", ["28/06/2025", "15/12/2025", "", ""])
    assert d["meeting_present"] == ["2", "1", "2", "2"]
    assert [(x["attended"], x["attendance"]) for x in d["people"]] == [("4", "100%"), ("3", "75%")]
    assert "board meeting dates" in rc.missing_details(body)
    assert sum(doc["key"].startswith("bm_attendance") for doc in rc.build_documents(body)) == 4


def test_no_meetings_entered_leaves_blanks_not_zero():
    from backend import roc_compliance as rc
    body = rc.ComplianceIn(people=[{"name": "Asha Sample"}], meeting_count=0, documents=["directors_report"])
    d = rc._data(body)
    assert d["meeting_count"] == "" and d["people"][0]["attendance"] == ""
    assert "number of board meetings" in rc.missing_details(body)


def test_mbp1_lists_each_directors_other_entities():
    from backend import roc_compliance as rc
    body = rc.ComplianceIn(people=[{"name": "Asha Sample", "din": "00000001", "relative": "Ravi Sample", "address": "1 Sample Road",
                                    "interests": [{"cin": "aaa-0001", "name": "Sample Ventures LLP", "nature": "Designated partner"}]},
                                   {"name": "Kiran Sample"}],
                           fy_start=2025, place="Surat", meeting_dates=["2025-04-01"], meeting_count=1, documents=["mbp1", "interest_list"])
    pages = {d["key"]: d["html"] for d in rc.build_documents(body)}
    assert list(pages) == ["mbp1_1", "mbp1_2", "interest_list_1", "interest_list_2"]
    assert "SAMPLE VENTURES LLP" in pages["mbp1_1"] and "RAVI SAMPLE" in pages["mbp1_1"] and "01/04/2025" in pages["mbp1_1"]
    assert "NIL" in pages["mbp1_2"] and "NIL" in pages["interest_list_2"]


def test_dates_that_break_the_act_are_pointed_out():
    from backend import roc_compliance as rc
    body = rc.ComplianceIn(fy_start=2025, meeting_count=3, meeting_dates=["2025-04-01", "2025-10-01", "2026-04-05"], agm_date="2026-10-15")
    said = " ".join(rc.warnings(body))
    for part in ("outside FY", "at least 4", "More than 120 days", "after 30 September"):
        assert part in said
    good = rc.ComplianceIn(fy_start=2025, meeting_count=4, meeting_dates=["2025-04-01", "2025-06-15", "2025-09-05", "2025-12-15"], agm_date="2026-09-30")
    assert rc.warnings(good) == []


def test_shareholder_address_is_split_from_the_name():
    from backend.roc_reader import _name_and_address
    assert _name_and_address("Asha Sample R/O- 1 Sample Road,\nSurat") == ("Asha Sample", "1 Sample Road, Surat")
    assert _name_and_address("Asha Sample") == ("Asha Sample", "")


def test_the_same_file_in_two_boxes_is_read_once(monkeypatch):
    from backend import roc_reader as rr
    seen = {}
    monkeypatch.setattr(rr, "_in_own_process", lambda job, work: seen.update(work) or {})
    rr._read({}, {"audit": [("a.pdf", b"one"), ("a again.pdf", b"one"), ("a2.pdf", b"three")],
                  "financials": [("b.pdf", b"one")], "certificate": [("c.pdf", b"two")]})
    assert seen["pdfs"] == [("certificate", b"two"), ("audit", b"one"), ("audit", b"three")]


def test_several_files_on_one_card_are_read_as_one(monkeypatch):
    import io
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas
    from backend import roc_reader as rr

    def pdf(text, pages):
        out = io.BytesIO()
        page = canvas.Canvas(out)
        for n in range(pages):
            for i, words in enumerate(["INDEPENDENT AUDITOR'S REPORT", "To the Members of SAMPLE TRADERS PRIVATE LIMITED",
                                       f"{text} page {n + 1} of the statements for the year ended 31st March 2026"]):
                page.drawString(40, 780 - 20 * i, words)
            page.showPage()
        page.save()
        return out.getvalue()

    result = rr._in_own_process({}, {"pdfs": [("audit", pdf("First", 2)), ("audit", pdf("Second", 1))],
                                     "master": {}, "holders": []})
    assert result["files"]["audit"] == {"pages": 3, "scanned": 0, "turned": 0, "parts": [2, 1]}

    rows = {"one": [{"name": "ASHA SAMPLE", "shares_held": 10, "address": "", "folio_no": "1"}],
            "two": [{"name": "Asha Sample", "shares_held": 10, "address": "1 Sample Road", "folio_no": ""},
                    {"name": "RAVI SAMPLE", "shares_held": 5, "address": "", "folio_no": "2"}]}
    monkeypatch.setattr(rr, "_shareholder_rows", lambda name, raw: rows[name])
    merged = rr._merged_holders([("one", b""), ("two", b"")])
    assert [(r["address"], r["folio_no"]) for r in merged] == [("1 Sample Road", "1"), ("", "2")]
    monkeypatch.setattr(rr.roc_sphere, "extract_mca_master_data", lambda name, raw: {
        "one": {"cin": "A", "email": "", "directors": [{"din": "01", "name": "Asha"}]},
        "two": {"cin": "B", "email": "a@sample.test", "directors": [{"din": "01", "name": "ASHA"}, {"din": "02", "name": "Ravi"}]}}[name])
    master = rr._merged_master([("one", b""), ("two", b"")])
    assert (master["cin"], master["email"], [d["din"] for d in master["directors"]]) == ("A", "a@sample.test", ["01", "02"])


def test_each_person_gets_the_card_closest_to_the_name():
    from backend import roc_reader_review as review_of
    people = [{"director": "Asha Ravi Sample", "address": "1 Sample Road"},
              {"director": "Meena Ravi Sample", "address": "2 Sample Road"}]
    assert review_of.address_of("SAMPLE MEENA RAVI", people, "director") == "2 Sample Road"
    assert review_of.address_of("Kiran Other", people, "director") == ""
    assert review_of.card_names(["Asha Sample"], ["SAMPLE ASHA", "Kiran Other"]) == ["Asha Sample", "Kiran Other"]


def test_the_reading_runs_in_its_own_process_and_reports_progress():
    import io
    import pdfplumber  # noqa: F401  (the worker needs it)
    from reportlab.pdfgen import canvas
    from backend import roc_reader as rr
    out = io.BytesIO()
    page = canvas.Canvas(out)
    for i, line in enumerate(["INDEPENDENT AUDITOR'S REPORT", "To the Members of SAMPLE TRADERS PRIVATE LIMITED",
                              "Report on the audit of the financial statements for the year ended 31st March 2026"]):
        page.drawString(40, 780 - 20 * i, line)
    page.save()
    job = {}
    result = rr._in_own_process(job, {"pdfs": [("audit", out.getvalue())], "master": {}, "holders": []})
    assert result["files"] == {"audit": {"pages": 1, "scanned": 0, "turned": 0}}
    assert job["progress"] == "Checking the figures"


def test_words_in_a_figure_box_do_not_break_the_save():
    from backend import roc_reader_review as review_of

    review = {"unit": 100000, "figures": [{"key": "revenue", "label": "Revenue from operations", "current": None}],
              "balance": [], "doubts": []}
    typed = {"row:revenue": "Rupees in lakhs"}
    assert review_of.figure_inputs(review, typed) == {}
    assert review_of.bad_figures(review, typed) == ["Revenue from operations"]
    assert review_of.figure_inputs(review, {"row:revenue": "Rs. 12.50"}) == {"revenue": "1250000"}
    assert review_of.to_number("(3,000)") == -3000 and review_of.to_number("NIL") == 0


def test_accounts_in_lakhs_and_other_units_become_full_rupees():
    from backend import roc_reader_parse as parse
    from backend import roc_reader_review as review_of

    assert review_of.in_rupees("1.1", 100000) == "110000"
    assert review_of.in_rupees(-2.345, 1000) == "-2345"
    assert review_of.in_rupees("", 100) == ""
    for heading, unit in (("(Rupees in Lakhs)", 100000), ("Rs. in Lacs", 100000), ("(₹ in hundreds)", 100),
                          ("Amount in Thousands", 1000), ("(₹ in '000)", 1000), ("Rs. in 00", 100),
                          ("(Amount in ₹)", 1)):
        assert parse.parse_financials([page(heading)])["unit"] == unit, heading
    review = {"unit": 1, "unit_name": "Rupees"}
    assert review_of.with_unit(review, "Lakhs")["unit"] == 100000
    assert review_of.with_unit(review, "nonsense") is review


def test_a_loss_after_tax_of_earlier_years_and_lost_decimal_points():
    fin = parse.parse_financials([page(
        "Balance sheet as at 31 March 2026", "(Rupees in lakhs)", "31 March 2026 31 March 2025",
        "Share capital 2 5.00 5.00", "Surplus 3 21.40 | 20.15", "Deferred tax assets (net) 9 2.10 _ 1.90",
        "Cash and bank balances 12 325 4.60"), page(
        "Statement of profit and loss", "31 March 2026 31 March 2025", "Revenue from operations 14 250.75 240.10 .",
        "Total expenses 240.75 228.00", "Profit before tax 10.00 12.10", "ws Current tax 4.00 -",
        "Deferred tax (credit) (0.50) (1.20)", "(Excess) / short provision for tax relating to prior years 7.25 -",
        "Profit for the year (0.75) 13.30", number=2)])
    now = {k: r["current"].value for k, r in fin["rows"].items()}
    assert now["revenue"] == 250.75
    assert (now["cash"], now["reserves"], now["deferred_tax_asset"]) == (3.25, 21.4, 2.1)
    assert (now["current_tax"], now["earlier_tax"], now["profit_after_tax"]) == (4.0, 7.25, -0.75)
    assert not [p for p in parse.check_financials(fin) if p["key"].startswith("profit")]


def test_related_party_transactions_are_read_from_the_note():
    found = parse.parse_related_parties([page(
        "Name of Related party Relationship", "Asha Sample Director", "Ravi Sample Relative of Director",
        "Nature of Transaction Related Party 31 March 2026 31 March 2025", "Transactions during the year:",
        "Rent paid", "Asha Sample 1.20 1.20", "Sale of services", "Ravi Sample - 2.00",
        "Borrowing taken during the year", "Ravi Sample 3.10 4.00", "Outstanding balance as at year-end:",
        "Asha Sample 8.00 8.50")])
    assert [(r["party"], r["nature"], r["amount"]) for r in found] == [
        ("Asha Sample", "Rent paid", 1.2), ("Ravi Sample", "Borrowing taken during the year", 3.1)]


def test_kyc_cards_can_be_added_on_their_own(monkeypatch):
    import asyncio
    import io
    from fastapi import HTTPException, UploadFile
    from backend import roc_reader as rr

    started = []

    class Companies:
        async def find_one(self, query):
            return {"id": query["id"]}

    monkeypatch.setattr(rr.roc_sphere, "COMPANIES", Companies())
    monkeypatch.setattr(rr, "_begin", lambda user, company, uploads, cards: started.append((uploads, cards)) or {"job_id": "j"})
    card = lambda: [UploadFile(io.BytesIO(b"card"), filename="aadhaar.png")]
    send = lambda **over: asyncio.run(rr.start("c1", **{**dict(master=None, certificate=None, audit=None, financials=None,
                                                             shareholders=None, kyc=card(), names="[]", user=None), **over}))
    send(names='["ASHA SAMPLE", "MEENA SHAH"]')
    assert started[0][0] == {"cards_for": ["ASHA SAMPLE", "MEENA SHAH"]} and len(started[0][1]) == 1
    for refused in (dict(), dict(names='["ASHA SAMPLE"]', kyc=None)):
        try:
            send(**refused)
            raise AssertionError("accepted")
        except HTTPException as e:
            assert e.status_code == 400
