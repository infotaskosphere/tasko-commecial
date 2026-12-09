"""Text-only PDF statements (rows as plain lines, no table grid)."""
from backend import bank_statement_parser as bp

PAGE1 = """HDFC BANK LTD
Account No: 50100123456789
Statement of account for the period 01/04/2026 to 30/04/2026
Date Narration Chq./Ref.No. Value Dt Withdrawal Amt. Deposit Amt. Closing Balance
Opening Balance 50,000.00
01/04/26 NEFT-ABC TRADERS-N123456789 01/04/26 1,000.00 51,000.00
02/04/26 UPI-RAHUL-98765432@okhdfc-PAYMENT 02/04/26 2,500.00 48,500.00
FOR OFFICE SUPPLIES
Page 1 of 2
"""
PAGE2 = """03/04/26 ATM WDL CHARGES 03/04/26 25.00 48,475.00
04/04/26 INT.PD:01-01-2026 TO 31-03-2026 04/04/26 320.50 48,795.50
Closing Balance 48,795.50
"""
def test_text_pdf_lines():
    r, _ = bp.parse_pdf_text([PAGE1, PAGE2])
    t = r["transactions"]
    assert len(t) == 4, t
    assert [(x["debit"], x["credit"]) for x in t] == [(0.0,1000.0),(2500.0,0.0),(25.0,0.0),(0.0,320.5)]
    assert "OFFICE SUPPLIES" in t[1]["description"]
    assert r["opening_balance"] == 50000.0 and r["closing_balance"] == 48795.5
    assert r["check"]["ok"] and r["check"]["breaks"] == 0

def test_text_pdf_cr_dr_suffix_and_newest_first():
    page = """01/05/2026 Salary credit 40,000.00 Cr 90,000.00 Cr
03/05/2026 Rent paid 15,000.00 Dr 60,000.00 Cr
02/05/2026 Electricity 15,000.00 Dr 75,000.00 Cr
"""
    r, _ = bp.parse_pdf_text([page])
    assert [t["date"] for t in r["transactions"]] == ["2026-05-01","2026-05-02","2026-05-03"]
    assert r["check"]["breaks"] == 0
    assert r["closing_balance"] == 60000.0

def test_text_pdf_first_row_direction_from_opening():
    page = """Opening Balance 10,000.00
05-06-2026 Cash deposit 5,000.00 15,000.00
06-06-2026 Cheque 20,000.00 Chq 1234 8,000.00
"""
    r, _ = bp.parse_pdf_text([page])
    assert r["transactions"][0]["credit"] == 5000.0
