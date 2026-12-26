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
