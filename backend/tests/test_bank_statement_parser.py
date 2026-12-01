"""Statement layouts modelled on the exports of the main Indian banks."""
import io
from datetime import datetime

import pytest

from backend import bank_statement_parser as bp


def _txns(result):
    return [(t["date"], t["debit"], t["credit"], t["balance_after"]) for t in result["transactions"]]


def _ok(result, rows):
    assert result["check"]["rows"] == rows, result["check"]
    assert result["check"]["breaks"] == 0, result["check"]
    assert result["check"]["ok"], result["check"]


def test_hdfc_text_export_with_banner_and_star_row():
    text = (
        "HDFC BANK Ltd.\tPage No .: 1\n"
        "MR MANTHAN DESAI\tAccount No :50100123456789\n"
        "Statement From : 01/04/26 To : 30/04/26\n"
        "\n"
        "Date\tNarration\tChq./Ref.No.\tValue Dt\tWithdrawal Amt.\tDeposit Amt.\tClosing Balance\n"
        "********\t********\t********\t********\t********\t********\t********\n"
        "01/04/26\tNEFT CR-HDFC0000001-PRODIGIST\tN091261234\t01/04/26\t\t1,18,000.00\t2,18,000.00\n"
        "02/04/26\tUPI-AMAZON PAY-AMAZONUPI@APL-\t0000612345678901\t02/04/26\t2,499.00\t\t2,15,501.00\n"
        "\tYESB0APLUPI-612345678901-PAYMENT\t\t\t\t\t\n"
        "05/04/26\tCHQ PAID-MICR CLG-RENT APRIL\t000123\t05/04/26\t40,000.00\t\t1,75,501.00\n"
        "\n"
        "STATEMENT SUMMARY :-\n"
        "Opening Balance\tDr Count\tCr Count\tDebits\tCredits\tClosing Bal\n"
        "1,00,000.00\t2\t1\t42,499.00\t1,18,000.00\t1,75,501.00\n"
    ).encode()
    r = bp.parse_file(text, "Acct_Statement_XX6789.xls")
    _ok(r, 3)
    assert _txns(r)[1] == ("2026-04-02", 2499.0, 0.0, 215501.0)
    assert "YESB0APLUPI" in r["transactions"][1]["description"]  # wrapped narration kept
    assert r["opening_balance"] == 100000.0 and r["closing_balance"] == 175501.0


def test_sbi_tab_separated_xls_with_text_dates():
    text = (
        "Account Name\t:\tMANTHAN DESAI AND ASSOCIATES\n"
        "Account Number\t:\t_00000012345678901\n"
        "Balance as on 1 Apr 2026\t:\t50,000.00\n"
        "\n"
        "Txn Date\tValue Date\tDescription\tRef No./Cheque No.\t        Debit\tCredit\tBalance\n"
        "1 Apr 2026\t1 Apr 2026\tBY TRANSFER-NEFT*HDFC0000240*N091*CLIENT A--\tTRANSFER FROM 9999\t\t25,000.00\t75,000.00\n"
        "3 Apr 2026\t3 Apr 2026\tTO TRANSFER-UPI/DR/612345/ELECTRICITY--\tTRANSFER TO 8888\t1,250.50\t\t73,749.50\n"
        "3 Apr 2026\t3 Apr 2026\tATM WDL-ATM CASH 1234 VADODARA--\t\t5,000.00\t\t68,749.50\n"
    ).encode()
    r = bp.parse_file(text, "sbi.xls")
    _ok(r, 3)
    assert _txns(r)[1] == ("2026-04-03", 1250.5, 0.0, 73749.5)
    assert r["opening_balance"] == 50000.0


def test_icici_csv_newest_first_with_inr_headers():
    csv = (
        "DETAILED STATEMENT\n"
        "Transactions List - MANTHAN DESAI (INR) - 123405001234\n"
        "S No.,Value Date,Transaction Date,Cheque Number,Transaction Remarks,Withdrawal Amount (INR ),Deposit Amount (INR ),Balance (INR )\n"
        '3,10/04/2026,10/04/2026,-,"BIL/ONL/000123/GST PAYMENT",18000.00,0.00,"1,32,000.00"\n'
        '2,08/04/2026,08/04/2026,-,"MMT/IMPS/612/CLIENT B",0.00,50000.00,"1,50,000.00"\n'
        '1,01/04/2026,01/04/2026,-,"INT PD:01-03-2026 TO 31-03-2026",0.00,1234.00,"1,00,000.00"\n'
    ).encode()
    r = bp.parse_file(csv, "OpTransactionHistory.csv")
    _ok(r, 3)
    assert [t[0] for t in _txns(r)] == ["2026-04-01", "2026-04-08", "2026-04-10"]  # put in date order
    assert r["opening_balance"] == 98766.0 and r["closing_balance"] == 132000.0


def test_axis_short_headers_dr_cr_bal():
    csv = (
        "Tran Date,CHQNO,PARTICULARS,DR,CR,BAL,SOL\n"
        "01-04-2026,,UPI/P2A/612345/SUPPLIER X/Payment,15000.00,,85000.00,1234\n"
        "02-04-2026,,NEFT/AXIS/CLIENT C/INV 101,,59000.00,144000.00,1234\n"
        "02-04-2026,,GST @18% ON CHARGES,18.00,,143982.00,1234\n"
        "Transaction Total,,,15018.00,59000.00,,\n"
    ).encode()
    r = bp.parse_file(csv, "axis.csv")
    _ok(r, 3)
    assert _txns(r)[2] == ("2026-04-02", 18.0, 0.0, 143982.0)


def test_kotak_single_amount_with_dr_cr_column_and_cr_suffix_balance():
    csv = (
        "Sl. No.,Date,Description,Chq / Ref No.,Amount,Dr / Cr,Balance,Dr / Cr\n"
        "1,01-04-2026,Opening Balance,,,,\"10,000.00\",CR\n"
        "2,02-04-2026,UPI/RAZORPAY/412345,UPI-412345,\"2,000.00\",DR,\"8,000.00\",CR\n"
        "3,03-04-2026,NEFT CLIENT D,NEFT-998,\"5,000.00\",CR,\"13,000.00\",CR\n"
    ).encode()
    r = bp.parse_file(csv, "kotak.csv")
    _ok(r, 2)
    assert _txns(r) == [("2026-04-02", 2000.0, 0.0, 8000.0), ("2026-04-03", 0.0, 5000.0, 13000.0)]
    assert r["opening_balance"] == 10000.0


def test_bob_amount_with_suffix_and_overdraft_balance():
    csv = (
        "TRAN DATE,NARRATION,CHQ.NO.,WITHDRAWAL(DR),DEPOSIT(CR),BALANCE(INR)\n"
        "01/04/2026,TRF TO VENDOR,,\"1,500.00\",,\"500.00Dr\"\n"
        "02/04/2026,CASH DEP,,,\"2,000.00\",\"1,500.00Cr\"\n"
    ).encode()
    r = bp.parse_file(csv, "bob.csv")
    _ok(r, 2)
    assert r["transactions"][0]["balance_after"] == -500.0
    assert r["opening_balance"] == 1000.0


def test_debit_credit_read_backwards_is_corrected_by_running_balance():
    csv = (
        "Date,Particulars,Amount,Balance\n"
        "01/04/2026,RECEIPT FROM Y,1000,10000\n"
        "02/04/2026,PAYMENT TO X,1000,9000\n"   # positive amount but the balance fell: a debit
        "03/04/2026,RECEIPT FROM Z,500,9500\n"
    ).encode()
    r = bp.parse_file(csv, "plain.csv")
    _ok(r, 3)
    assert r["check"]["swapped"] == 1
    assert _txns(r)[1] == ("2026-04-02", 1000.0, 0.0, 9000.0)


def test_pnb_html_table_saved_as_xls():
    pytest.importorskip("lxml")
    html = (
        "<html><body><table><tr><td>Account Statement</td></tr></table>"
        "<table>"
        "<tr><th>Transaction Date</th><th>Cheque Number</th><th>Withdrawal</th><th>Deposit</th><th>Balance</th><th>Narration</th></tr>"
        "<tr><td>01/04/2026</td><td></td><td>100.00</td><td></td><td>900.00 Cr.</td><td>SMS CHARGES</td></tr>"
        "<tr><td>02/04/2026</td><td></td><td></td><td>1,100.00</td><td>2,000.00 Cr.</td><td>NEFT IN</td></tr>"
        "</table></body></html>"
    ).encode()
    r = bp.parse_file(html, "pnb.xls")
    _ok(r, 2)


def test_spreadsheet_ml_xls():
    ns = 'xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"'
    rows = [["Date", "Particulars", "Debit", "Credit", "Balance"],
            ["01-04-2026", "OPENING", "", "", ""],
            ["02-04-2026", "CHARGES", "50.00", "", "950.00"],
            ["03-04-2026", "NEFT", "", "1050.00", "2000.00"]]
    xml = f'<?xml version="1.0"?><Workbook {ns}><Worksheet ss:Name="S"><Table>' + "".join(
        "<Row>" + "".join(f'<Cell><Data ss:Type="String">{c}</Data></Cell>' for c in r) + "</Row>" for r in rows
    ) + "</Table></Worksheet></Workbook>"
    r = bp.parse_file(xml.encode(), "union.xls")
    _ok(r, 2)


def test_real_xlsx_with_excel_dates_two_row_header_and_dateless_same_day_rows():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["IDFC FIRST BANK"])
    ws.append(["Statement period 01-Apr-2026 to 30-Apr-2026"])
    ws.append(["Transaction", "Particulars", "Withdrawal", "Deposit", "Balance"])
    ws.append(["Date", "", "Amount", "Amount", ""])
    ws.append([datetime(2026, 4, 1), "IMPS CLIENT E", None, 10000, 60000])
    ws.append([None, "BANK CHARGES", 59, None, 59941])          # same day, date printed once
    ws.append([46116, "NEFT SUPPLIER", 941, None, 59000])       # Excel serial for 2026-04-04
    buf = io.BytesIO()
    wb.save(buf)
    r = bp.parse_file(buf.getvalue(), "idfc.xlsx")
    _ok(r, 3)
    assert [t[0] for t in _txns(r)] == ["2026-04-01", "2026-04-01", "2026-04-04"]
    assert r["opening_balance"] == 50000.0


def test_breaks_are_reported_not_hidden():
    csv = (
        "Date,Narration,Debit,Credit,Balance\n"
        "01/04/2026,A,100,,900\n"
        "02/04/2026,B,100,,700\n"   # a row between these is missing from the file
    ).encode()
    r = bp.parse_file(csv, "gap.csv")
    assert r["check"]["breaks"] == 1 and not r["check"]["ok"]


@pytest.mark.parametrize("raw,iso", [
    ("01/04/2026", "2026-04-01"), ("1-4-26", "2026-04-01"), ("01.04.2026", "2026-04-01"),
    ("01-Apr-2026", "2026-04-01"), ("01 Apr 26", "2026-04-01"), ("Apr 01, 2026", "2026-04-01"),
    ("2026-04-01 00:00:00", "2026-04-01"), ("01/04/2026 10:22:11", "2026-04-01"), ("1st Apr 2026", "2026-04-01"),
    ("46113", "2026-04-01"), ("Opening Balance", ""), ("Page 1 of 3", ""), ("", ""),
])
def test_dates(raw, iso):
    assert bp.parse_date(raw) == iso


@pytest.mark.parametrize("raw,val", [
    ("1,23,456.78", 123456.78), ("1,000.00 Cr", 1000.0), ("1,000.00 Dr", -1000.0), ("1000.00Dr.", -1000.0),
    ("-1,000", -1000.0), ("1,000-", -1000.0), ("(1,000.00)", -1000.0), ("₹ 2,500", 2500.0), ("INR 75.5", 75.5),
    ("Rs. 10", 10.0), ("", None), ("-", None), ("NIL", None),
])
def test_amounts(raw, val):
    assert bp.parse_amount(raw) == val


def test_description_header_is_not_taken_as_credit():
    assert bp.classify_header("Description") == "description"
    assert bp.classify_header("Dr / Cr") == "type"
    assert bp.classify_header("Withdrawal Amt.") == "debit"
    assert bp.classify_header("Deposit Amount (INR )") == "credit"
    assert bp.classify_header("Chq./Ref.No.") == "reference"
    assert bp.classify_header("Value Dt") == "value_date"
    assert bp.classify_header("Closing Balance") == "balance"


def _statement_pdf(password=None, rows=60, ruled=True):
    """A multi-page text PDF statement in the usual table layout (header repeated on each page)."""
    rl = pytest.importorskip("reportlab")  # noqa: F841
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
    from reportlab.lib.styles import getSampleStyleSheet

    data = [["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    bal = 100000.0
    for i in range(rows):
        day = 1 + i % 28
        if i % 3 == 0:
            bal += 1000 + i
            data.append([f"{day:02d}/05/26", f"NEFT CR CLIENT {i}", f"N{i:06d}", "", f"{1000 + i:,.2f}", f"{bal:,.2f}"])
        else:
            bal -= 100 + i
            data.append([f"{day:02d}/05/26", f"UPI DR VENDOR {i}", f"U{i:06d}", f"{100 + i:,.2f}", "", f"{bal:,.2f}"])
    data[1:] = sorted(data[1:], key=lambda r: r[0])  # keep date order
    # recompute balances in the sorted order
    bal = 100000.0
    for r in data[1:]:
        bal += float(r[4].replace(",", "") or 0) - float(r[3].replace(",", "") or 0)
        r[5] = f"{bal:,.2f}"
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, encrypt=password)
    t = Table(data, repeatRows=1)
    if ruled:
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey)]))
    doc.build([Paragraph("HDFC BANK — Statement of account", getSampleStyleSheet()["Title"]), t])
    return buf.getvalue(), data


@pytest.mark.parametrize("ruled", [True, False])
def test_text_pdf_tables_read_without_ai_over_several_pages(ruled):
    pytest.importorskip("pdfplumber")
    pdf, data = _statement_pdf(rows=90, ruled=ruled)
    r, _texts = bp.parse_pdf_tables(pdf)
    assert r is not None
    _ok(r, 90)
    assert r["closing_balance"] == float(data[-1][5].replace(",", ""))


def test_password_protected_pdf():
    pytest.importorskip("pdfplumber")
    pdf, _ = _statement_pdf(password="DESAI1980", rows=5)
    with pytest.raises(bp.PasswordRequired):
        bp.parse_pdf_tables(pdf)
    r, _ = bp.parse_pdf_tables(pdf, password="DESAI1980")
    _ok(r, 5)
