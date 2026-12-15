import io

from openpyxl import Workbook

from backend.gst_annual import parsers as P
from backend.gst_annual.exports import unit_mismatch_warnings


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _tb(unit_line):
    top = [["SPECTEVO HEALTHCARE PRIVATE LIMITED"], ["Trial balance as at 31/03/2026"]] + ([[unit_line]] if unit_line else [])
    return _xlsx(top + [["Ledger", "Group", "Debit", "Credit"], ["Sales", "Revenue from operations", 0, 151.15],
                        ["Purchases", "Direct expenses", 40.5, 0], ["Total", "", 40.5, 151.15]])


def test_trial_balance_in_hundreds_is_read_in_rupees():
    doc = P.parse_file("tb.xlsx", _tb("In ₹ Hundreds"))[0]
    led = {r["ledger"]: r for r in doc["meta"]["ledgers"]}
    assert led["Sales"]["credit"] == 15115.0 and led["Purchases"]["debit"] == 4050.0     # 151.15 hundreds = 15,115 rupees
    assert doc["meta"]["unit"] == 100.0 and any("hundreds" in w and "100" in w for w in doc["warnings"])


def test_other_units_and_no_unit():
    assert P.parse_file("tb.xlsx", _tb("(Rs. in lakhs)"))[0]["meta"]["ledgers"][0]["credit"] == 15115000.0
    assert P.parse_file("tb.xlsx", _tb("Amount in thousands"))[0]["meta"]["ledgers"][0]["credit"] == 151150.0
    plain = P.parse_file("tb.xlsx", _tb(None))[0]
    assert plain["meta"]["ledgers"][0]["credit"] == 151.15 and "unit" not in plain["meta"]      # no heading: left as it is
    rupees = P.parse_file("tb.xlsx", _tb("In ₹"))[0]
    assert rupees["meta"]["ledgers"][0]["credit"] == 151.15


class _G9:
    def __init__(self, v):
        self.v = v

    def f(self, *_):
        return self.v


def test_unscaled_books_are_flagged_for_confirmation():
    ds = {"fs": {"revenue_from_operations": 856881.37}, "tb": []}
    w = unit_mismatch_warnings(ds, _G9(85688137.0))
    assert len(w) == 1 and "hundreds" in w[0]["msg"] and "confirm" in w[0]["msg"].lower()
    assert unit_mismatch_warnings({"fs": {"revenue_from_operations": 85688137.0}, "tb": []}, _G9(85688137.0)) == []
    assert unit_mismatch_warnings({"fs": {"revenue_from_operations": 80000000.0}, "tb": []}, _G9(85688137.0)) == []   # ordinary 7% gap
