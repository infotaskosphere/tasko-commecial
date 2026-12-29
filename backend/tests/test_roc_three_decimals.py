"""Accounts printed in thousands to three decimals, as a new company's first accounts often are.
Every name and number here is made up."""
from backend import roc_aoc4_parse
from backend import roc_compliance as rc
from backend import roc_compliance_text as text
from backend import roc_mgt_forms as mgt
from backend import roc_reader as reader
from backend import roc_reader_parse as parse


def line(words, page=1, top=0, conf=95.0):
    out, x = [], 0
    for w in words.split(" "):
        out.append(parse.Word(w, conf, (x, top, x + len(w) * 10, top + 20)))
        x += len(w) * 10 + 10
    return parse.Line(page, out)


def page(number, *texts, scanned=False):
    return parse.Page(number, [line(t, number, top=i * 30) for i, t in enumerate(texts)], scanned=scanned)


def accounts(*extra_note_lines):
    sheet = page(1, "BALANCE SHEET AS AT 31ST MARCH, 2026", "(RS. IN '000)", "PARTICULARS NOTE 31/03/2026",
                 "(a) Share Capital 1a 2000.000", "(b) Reserves & Surplus 1b -31.250", "(a) Long Term Borrowings 2a 7500.375",
                 "(a) Short Term Borrowings 3a 1612.125", "(b) Trade Payables 3b 4100.000",
                 "(c) Other Current Liabilities 3c 18.750", "TOTAL 15200.000",
                 "(i) Capital Work in Progress 4ai 6000.000", "(a) Inventories 5a 9000.000",
                 "(b) Cash and Cash Equivalents 5b 200.000", "TOTAL 15200.000")
    loss = page(2, "STATEMENT OF PROFIT AND LOSS FOR THE YEAR ENDED 31ST MARCH, 2026", "(RS. IN '000)",
                "PARTICULARS NOTE 31/03/2026", "Revenue from Operations 0.000", "Other Income 6 1.500", "Total Income 1.500",
                "Finance Costs 0.250", "Other Expenses 8 32.500", "Total Expenses 32.750", "Profit before tax -31.250",
                "Profit after tax -31.250")
    notes = page(3, "NOTES FORMING PART OF FINANCIAL STATEMENTS", "Share Capital",
                 "Authorised Share Capital (3,00,000 shares of Rs 10 each) 3000.000",
                 *(extra_note_lines or ("2a —_ Long Term Borrowings", "Secured Borrowings", "Term Loans From Banks 5000.125",
                                        "Unsecured Borrowings", "Loans and Advances from Related Parties",
                                        "From Directors 2500.250", "1 7500.375", "3a Short Term Borrowings",
                                        "Current Maturities of Secured Long Term Borrowings",
                                        "Term Loans From Banks 1612,125", "1612.125", "3b Trade Payables")))
    return [sheet, loss, notes]


def test_thousands_to_three_decimals_are_read_and_add_up():
    fin = parse.parse_financials(accounts())
    now = {k: v["current"].value for k, v in fin["rows"].items() if v.get("current")}
    assert (fin["unit"], fin["paise"]) == (1000, 3)
    assert now["share_capital"] == 2000.0 and now["reserves"] == -31.25 and now["long_term_borrowings"] == 7500.375
    assert now["total_expenses"] == 32.75 and now["other_income"] == 1.5 and now["revenue"] == 0
    assert fin["authorised"].value == 3000.0
    assert not [c for c in parse.check_financials(fin) if "tall" in str(c).lower() and not c.get("ok", True)]


def test_the_notes_say_which_borrowings_are_secured_and_from_whom():
    got = parse.parse_financials(accounts())["borrowings"]
    assert {k: v.value for k, v in got["long_term_borrowings"].items()} == {
        ("secured", "banks"): 5000.125, ("unsecured", "related parties"): 2500.25}
    assert {k: v.value for k, v in got["short_term_borrowings"].items()} == {("secured", "banks"): 1612.125}


def test_a_split_that_does_not_add_up_is_left_out():
    got = parse.parse_financials(accounts("2a Long Term Borrowings", "Secured Borrowings", "Term Loans From Banks 4000.000",
                                          "3b Trade Payables"))["borrowings"]
    assert got == {}


def test_secured_loan_and_unsecured_break_up_reach_aoc4():
    d = {"statements": [["Long term borrowings", "7500375", ""], ["Short term borrowings", "1612125", ""],
                        ["Long term borrowings - secured, banks", "5000125", ""],
                        ["Long term borrowings - unsecured, related parties", "2500250", ""],
                        ["Short term borrowings - secured, banks", "1612125", ""]], "details": {}, "accounts": {}}
    acc = rc.forms._Accounts(d)
    assert acc.borrowed("long_term_borrowings", 0, "secured") == 5000125
    assert acc.borrowed("long_term_borrowings", 0, "unsecured", "related parties") == 2500250
    assert acc.borrowed("short_term_borrowings", 0, "unsecured") == 0
    d["statements"][0][1] = "9999999"           # the line changed by hand: the notes' split no longer applies
    assert rc.forms._Accounts(d).borrowed("long_term_borrowings", 0, "secured") is None


def test_the_signature_date_and_date_of_incorporation_are_read():
    pages = [page(1, "To the Members of SAMPLE FOUNDRY PRIVATE LIMITED",
                  "The Company is a private limited company incorporated on January 6, 2026, and",
                  "For XYZ & Co.", "Chartered Accountants", "Firm Registration No: 000000W", "Pune, 03rd October, 2026")]
    found = parse.parse_audit_report(pages)
    assert found["signed_on"].value == "03/10/2026"
    assert found["date_of_incorporation"].value in ("2026-01-06", "06/01/2026")


def test_a_printed_footer_and_stamp_are_kept_out_of_the_report_text():
    def sheet(n, body):
        lines = [line(body, n, top=600)]
        lines.append(line(f"12 Example Chambers Station Road Sampletown {'oe' * n}", n, top=1900))
        lines.append(line("fos FR No \\", n, top=1000))
        return parse.Page(n, lines, scanned=True)
    kept = [t for _, t, _ in roc_aoc4_parse._lines([sheet(n, f"Paragraph number {w} of the report.")
                                                    for n, w in enumerate(("one", "two", "three", "four"), 1)])]
    assert not [t for t in kept if "Chambers" in t or "FR No" in t]
    assert len([t for t in kept if t.startswith("Paragraph")]) == 4


def test_the_firm_is_appointed_not_the_partner():
    d = {"auditor": {"name": "CA A SAMPLE", "title": "CHARTERED ACCOUNTANT", "mem_no": "000000", "firm": "XYZ & CO.",
                     "frn": "000000W", "address": "Pune", "role": "Partner"}}
    assert text.auditor_heading(d["auditor"]).startswith("M/s. XYZ &amp; CO.") or "M/s. XYZ" in text.auditor_heading(d["auditor"])
    assert "000000W" in text.auditor_named(d["auditor"]) and "A SAMPLE" not in text.auditor_named(d["auditor"])
    alone = {"name": "CA A SAMPLE", "title": "CHARTERED ACCOUNTANT", "mem_no": "000000"}
    assert "A SAMPLE (MEM NO. 000000)" in text.auditor_named(alone)


def test_a_new_companys_shares_are_shown_as_coming_in():
    d = {"face_value": "10", "details": {"paid_up_capital": "2000000"}, "members": [], "first_year": True,
         "statements": [["Share capital", "2000000", ""]], "accounts": {}}
    c = mgt._capital(d, rc.forms._Accounts(d))
    assert c["before"] == 0 and c["first"] and c["paid"] == 2000000


def test_a_number_picked_in_the_pop_up_is_accepted():
    assert reader.Approved(values={"authorized_capital": 3000000.0, "signed_on": "03/10/2026"}).values == {
        "authorized_capital": "3000000", "signed_on": "03/10/2026"}


def test_figures_that_cannot_be_relied_on_are_said_plainly():
    def said(**more):
        return " ".join(rc.warnings(rc.ComplianceIn(fy_start=2025, documents=["aoc4_form"], **more)))
    assert "was not read" in said() and "all nil or blank" in said()
    assert "does not tally" in said(statements=[["Share capital", "100", ""], ["Cash", "90", ""]],
                                    figures={"total_expenses": "5"})
    assert "tally" not in said(statements=[["Share capital", "100", ""], ["Cash", "100", ""]], figures={"total_expenses": "5"})
    late = said(auditor_bm_date="2026-12-31", details={"signed_on": "03/10/2026"})
    assert "after the auditor signed" in late
