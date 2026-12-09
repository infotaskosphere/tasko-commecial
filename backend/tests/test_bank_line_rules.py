"""Lines the bank writes itself: charges and interest."""
import pytest

from backend import bank_line_rules as r


@pytest.mark.parametrize("desc,debit,credit,category", [
    ("SMS ALERT CHARGES Q1", 12, 0, "bank_charges"),
    ("ATM WDL CHARGES", 25, 0, "bank_charges"),
    ("CHQ BOOK ISSUE CHARGES", 50, 0, "bank_charges"),
    ("MIN BAL CHARGES", 590, 0, "bank_charges"),
    ("INT.PD:01-01-2026 TO 31-03-2026", 0, 320.5, "interest_income"),
    ("CREDIT INTEREST CAPITALISED", 0, 10, "interest_income"),
    ("INTEREST DEBITED OD A/C", 1500, 0, "interest_expense"),
    ("CGST@9% ON CHARGES", 1.8, 0, "gst_on_charges"),
    ("UPI/12345/SCHOOL FEE", 5000, 0, None),          # a payment to a party, not a bank charge
    ("NEFT-ABC-LEGAL CHARGES", 5000, 0, None),
    ("INTEREST ON LOAN PAID", 0, 5, None),
    ("Salary July", 5000, 0, None),
])
def test_classify(desc, debit, credit, category):
    got = r.classify_bank_line(desc, debit, credit)
    assert (got or {}).get("category") == category


def test_only_charges_and_interest_income_post_automatically():
    assert r.classify_bank_line("ATM WDL CHARGES", 25, 0)["auto"]
    assert r.classify_bank_line("INT.PD 01-01-2026", 0, 5)["auto"]
    assert not r.classify_bank_line("CGST@9% ON CHARGES", 1.8, 0)["auto"]
    assert not r.classify_bank_line("INTEREST DEBITED OD A/C", 1500, 0)["auto"]


def test_pick_head_respects_type_and_skips_suspense():
    coa = [{"id": "1", "name": "Suspense Account", "code": "9998", "type": "liability"},
           {"id": "2", "name": "Interest Expense", "type": "expense"},
           {"id": "3", "name": "Interest Income", "type": "income"},
           {"id": "4", "name": "Bank Charges", "type": "expense"}]
    assert r.pick_head(r.classify_bank_line("INT.PD 01-01-2026", 0, 5), coa)["id"] == "3"
    assert r.pick_head(r.classify_bank_line("ATM WDL CHARGES", 25, 0), coa)["id"] == "4"
    assert r.pick_head(r.classify_bank_line("ATM WDL CHARGES", 25, 0), [coa[0]]) is None
