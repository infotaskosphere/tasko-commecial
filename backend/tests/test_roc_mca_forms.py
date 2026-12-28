"""The drafts of ADT-1, MGT-7A, MGT-7, LLP Form 8 and Form 11, and the LLP accounts they take figures from.
Every name and number here is made up."""
import io
import re
import shutil
import subprocess

import pytest

from backend import roc_compliance as rc
from backend import roc_llp_accounts as accounts
from backend import roc_llp_forms as llp_forms
from backend.roc_proofread import proofread


def company(**changes):
    body = dict(
        name="Sample Mills Private Limited", cin="U17110GJ2002PTC000009", office="12 Sample Market, Surat 395010", email="a@sample.example",
        fy_start=2025, place="Surat", report_date="2026-09-01", agm_date="2026-09-30", meeting_dates=["2025-04-02", "2025-08-20"],
        people=[{"name": "Asha Sample", "din": "00000001", "designation": "Managing Director", "appointed": "2011-06-14"},
                {"name": "Kiran Sample", "din": "00000002", "appointed": "2025-07-01"}],
        members=[{"name": "Asha Sample", "shares": "5000"}, {"name": "Kiran Sample", "shares": "4000"},
                 {"name": "Example Holdings Private Limited", "shares": "15000"}],
        auditor={"name": "CA Sample Auditor", "mem_no": "000000", "address": "7 Sample Plaza, Surat 395001"},
        details={"authorized_capital": "1500000", "paid_up_capital": "240000", "company_type": "private", "firm_name": "Sample & Co",
                 "frn": "000000W"},
        documents=["adt1_form", "mgt7a_form", "mgt7_form"])
    body.update(changes)
    return rc.ComplianceIn(**body)


def llp(**changes):
    body = dict(
        entity="llp", name="Sample Cafe LLP", cin="AAA-0001", office="1 Sample Road, Surat 395004", email="x@sample.example",
        fy_start=2025, place="Surat",
        people=[{"name": "Asha Sample", "din": "00000001", "contribution": "150000", "interests": [{"cin": "AAB-0002", "name": "Other Sample LLP"}]},
                {"name": "Kiran Sample", "din": "00000002", "contribution": "250000"},
                {"name": "Vijay Sample", "din": "00000003", "contribution": "10000", "designated": False}],
        accounts={"contribution": ["410000", "410000"], "prov_other": ["12000", "0"], "cash": ["422000", "410000"],
                  "dom_services": ["700000", ""], "admin": ["650000", ""], "tax_provision": ["15600", ""]},
        documents=["llp_form8", "llp_form11"])
    body.update(changes)
    return rc.ComplianceIn(**body)


def text_of(body, key):
    page = next(d for d in rc.build_documents(body) if d["key"] == key)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page["html"]))


def test_adt1_takes_the_company_the_auditor_and_the_five_years():
    text = text_of(company(), "adt1_form")
    for wanted in ("U17110GJ2002PTC000009", "SAMPLE MILLS PRIVATE LIMITED", "Sample &amp; Co", "000000W", "01/04/2026", "31/03/2031",
                   "Appointment of Auditors in AGM", "30/09/2026", "395001"):
        assert wanted in text, wanted
    again = text_of(company(aoc={"previous_years": "2", "appointment_nature": "Re-appointment of Auditors in AGM"}), "adt1_form")
    assert "Re-appointment of Auditors in AGM" in again and "01/04/2024" in again and "(s) FY End Date" in again


def test_mgt7_finds_the_holding_company_and_the_new_director():
    text = text_of(company(aoc={"public_holders": "Example Holdings Private Limited", "female_members": "1"}), "mgt7_form")
    assert "EXAMPLE HOLDINGS PRIVATE LIMITED" in text and "Holding" in text and "62.50" in text
    assert "Total number of shareholders (promoters) 2" in text and "Total number of shareholders (other than promoters) 1" in text
    assert "Managing Director" in text and "KIRAN SAMPLE 00000002 Director 01/07/2025 Appointment" in text
    # the director appointed in July was not entitled to attend the April meeting
    assert "1 02/04/2025 1 1 100.00 2 20/08/2025 2 2 100.00" in text


def test_the_annual_returns_show_what_was_typed():
    body = company(aoc={"telephone": "0261-000000", "activity_code": "13", "resolution_no": "04"})
    for key in ("mgt7a_form", "mgt7_form"):
        html = next(d for d in rc.build_documents(body) if d["key"] == key)["html"]
        assert "0261-000000" in text_of(body, key) and "vide resolution number*" in text_of(body, key) and ">04<" in html


def test_form8_works_out_the_totals_and_blocks_a_statement_that_does_not_tally():
    text = text_of(llp(), "llp_form8")
    assert "Total 422000 410000" in text                       # liabilities and assets, both years
    assert "Net turnover 700000" in text and "Net profit or net loss (before taxes) 50000" in text and "Profit after tax 34400" in text
    # turnover and contribution are both under the limits
    assert "the turnover does not exceed 40 lakh" in text and "obligation of contribution does not exceed 25 lakh" in text
    assert llp_forms.problems(llp().accounts) == []
    wrong = llp(accounts={"contribution": ["410000", ""], "cash": ["400000", ""]})
    assert "does not tally" in llp_forms.problems(wrong.accounts)[0]
    pages = rc.build_documents(wrong)
    found = proofread(wrong, {**rc._data(wrong), "missing": []}, pages)
    assert any(f["level"] == "fix" and "does not tally" in f["text"] for f in found)


def test_form11_counts_partners_and_lists_their_other_llps():
    text = text_of(llp(), "llp_form11")
    assert "(a) Total number of designated partners 2" in text and "(b) Total number of partners 1" in text
    assert "410000" in text and "OTHER SAMPLE LLP" in text and "AAB-0002" in text
    assert "figures of the year for Form 8" in rc.missing_details(llp(accounts={}))


def _docx(rows, heading=("SAMPLE CAFE LLP", "BALANCE SHEET AS ON 31ST DAY OF MARCH, 2026")):
    from docx import Document
    doc = Document()
    for line in heading:
        doc.add_paragraph(line)
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            table.cell(i, j).text = value
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


SHEET = [
    ["Liabilities", "Amount (Rs.)", "Assets", "Amount (Rs.)"],
    ["Partners' Capital", "", "Fixed Assets", ""],
    ["Asha Sample", "1,50,000", "Furniture", "80,000"],
    ["Kiran Sample", "2,50,000", "Less: Depreciation", "8,000"],
    ["Secured Loans", "", "Current Assets", ""],
    ["Sample Bank", "50,000", "Sundry Debtors", "1,20,000"],
    ["Sundry Creditors", "30,000", "Cash and Bank Balances", "2,95,500"],
    ["Audit fees payable", "7,500", "", ""],
    ["TOTAL", "4,87,500", "TOTAL", "4,87,500"],
]


def test_a_two_sided_balance_sheet_is_read():
    out = accounts.read("accounts.docx", _docx(SHEET))
    got = {k: v[0] for k, v in out["accounts"].items()}
    assert got == {"contribution": "400000", "secured_loans": "50000", "creditors": "30000", "other_liabilities": "7500",
                   "gross_fixed": "80000", "depreciation": "8000", "debtors": "120000", "cash": "295500"}
    assert out["year"] == 2026 and out["llp"] == "SAMPLE CAFE LLP" and out["notes"] == []


def test_two_years_in_a_sheet_one_below_the_other():
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    for row in [["SAMPLE CAFE LLP"], ["Balance Sheet as at 31.03.2026 (Rs. in thousands)"], ["Particulars", "Current year", "Previous year"],
                ["Liabilities"], ["Partners' contribution", 400, 400], ["Reserves and surplus", 25.5, 10], ["Total", 425.5, 410],
                ["Assets"], ["Cash in hand", 425.5, 400], ["Office equipment", 0, 10], ["Total", 425.5, 410]]:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    got = accounts.read("accounts.xlsx", out.getvalue())
    assert got["accounts"]["contribution"] == ["400000", "400000"] and got["accounts"]["reserves"] == ["25500", "10000"]
    assert got["accounts"]["cash"] == ["425500", "400000"] and got["accounts"]["gross_fixed"] == ["0", "10000"]
    assert any("full rupees" in n for n in got["notes"])


def test_a_profit_and_loss_account_is_read():
    rows = [["Expenditure", "Amount", "Income", "Amount"],
            ["To Opening Stock", "10,000", "By Sales", "5,00,000"],
            ["To Purchases", "3,00,000", "By Interest received", "2,000"],
            ["To Salaries", "60,000", "By Closing Stock", "25,000"],
            ["To Rent", "24,000", "", ""],
            ["To Audit Fees", "7,500", "", ""],
            ["To Net Profit", "1,25,500", "", ""],
            ["Total", "5,27,000", "Total", "5,27,000"]]
    got = accounts.read("pl.docx", _docx(rows, ("SAMPLE CAFE LLP", "Profit and Loss Account for the year ended 31st March, 2026")))
    values = {k: v[0] for k, v in got["accounts"].items()}
    assert values == {"purchases": "300000", "personnel": "60000", "admin": "24000", "auditors": "7500", "dom_traded": "500000",
                      "other_income": "2000", "stock_change": "15000"}


def test_a_total_that_does_not_add_up_is_said():
    rows = [["Liabilities", "Amount", "Assets", "Amount"], ["Partners' Capital", "1,00,000", "Cash", "90,000"],
            ["TOTAL", "1,00,000", "TOTAL", "1,00,000"]]
    assert any("add up to 90,000" in n for n in accounts.read("a.docx", _docx(rows))["notes"])


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice is not installed")
def test_an_old_word_file_is_read(tmp_path):
    # made from a web page: LibreOffice keeps that table when saving as old Word, which it does not for python-docx's
    rows = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in SHEET)
    path = tmp_path / "accounts.html"
    path.write_text("<html><body><p>SAMPLE CAFE LLP</p><p>BALANCE SHEET AS ON 31ST DAY OF MARCH, 2026</p>"
                    f"<table border='1'>{rows}</table></body></html>", encoding="utf-8")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path / 'profile'}", "--headless", "--infilter=HTML (StarWriter)",
                    "--convert-to", "doc:MS Word 97", "--outdir", str(tmp_path), str(path)], check=True, capture_output=True, timeout=180)
    got = accounts.read("accounts.doc", (tmp_path / "accounts.doc").read_bytes())
    assert got["accounts"]["cash"][0] == "295500" and got["accounts"]["contribution"][0] == "400000"


def test_no_appointment_is_written_while_the_five_years_run():
    body = company(auditor_since="2023", appointing=False, documents=["agm_notice", "directors_report"])
    notice = text_of(body, "agm_notice")
    assert "To receive, consider and adopt" in notice and "To appoint Statutory Auditors" not in notice
    text = text_of(body, "directors_report")
    assert "appointed as Auditors of the Company at the Annual General Meeting held in 2023" in text
    assert "to be held in 2028" in text and "re-appointment" not in text
    assert "date the auditor was appointed by the Board" not in rc.missing_details(body)


def test_after_five_years_the_auditor_is_appointed_again():
    body = company(auditor_since="2021", appointing=True, documents=["agm_notice", "directors_report", "adt1_form"])
    assert "To appoint Statutory Auditors" in text_of(body, "agm_notice")
    assert "re-appointment for a further term of five years" in text_of(body, "directors_report")
    form = text_of(body, "adt1_form")
    assert "Re-appointment of Auditors in AGM" in form and "01/04/2021" in form and "31/03/2031" in form


def test_an_unchosen_year_is_pointed_out_before_downloading():
    body = company(auditor_unasked=True, documents=["adt1_form"])
    found = proofread(body, {**rc._data(body), "missing": []}, rc.build_documents(body))
    assert any(f["level"] == "check" and "ADT-1 is taken as due" in f["text"] for f in found)


def test_who_signs_and_what_is_attached_to_the_annual_return():
    body = company(certifier={"name": "CS Sample Secretary", "cp_no": "CP-SAMPLE", "mem_no": "A-SAMPLE"})
    text = text_of(body, "mgt7_form")                   # the signature block, though Form MGT-8 is not due
    assert "A-SAMPLE" in text and "CP-SAMPLE" in text and "CS Sample Secretary" not in text
    assert "A-SAMPLE" not in text_of(company(), "mgt7_form")
    big = company(details={"paid_up_capital": "100000000", "company_type": "private"}, members=[])
    assert "Form MGT-8" in text_of(big, "mgt7a_form")
    assert "Form MGT-8" not in text_of(company(), "mgt7a_form")


def test_rotation_is_worked_out_from_the_capital():
    cell = lambda **d: text_of(company(details={**d}), "adt1_form").split("section 139(2) ")[1].split(" ")[0]
    assert cell(company_type="private", paid_up_capital="500000000") == "Yes" and cell(company_type="public", paid_up_capital="100000000") == "Yes"
    assert cell(company_type="private", paid_up_capital="100000000") == "No"


def test_mgt8_certifies_what_is_known_of_the_company():
    body = company(certifier={"name": "CS Sample Secretary", "cp_no": "0000", "mem_no": "000000"}, documents=["mgt8_form"])
    text = text_of(body, "mgt8_form")
    for wanted in ("SAMPLE MILLS PRIVATE LIMITED", "U17110GJ2002PTC000009", "31/03/2026", "a Private Limited company having share capital",
                   "has not entered into any contract or arrangement with related parties", "made appointment of auditor",
                   "section 135 of the Act relating to Corporate Social Responsibility are not applicable", "CS Sample Secretary"):
        assert wanted in text, wanted
    typed = company(aoc={"m8_dividend": "The company declared an interim dividend."}, appointing=False, auditor_since="2023", documents=["mgt8_form"])
    text = text_of(typed, "mgt8_form")
    assert "declared an interim dividend" in text and "not declared any dividend" not in text
    assert "No appointment of auditor was due" in text and "held in 2023" in text
