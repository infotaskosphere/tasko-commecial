"""Audited financial statements for GSTR-9C: amounts read with the unit that applies where they stand.

Regression: statements "In ` Hundreds" (the ₹ sign comes out of the PDF as a back-tick) were read as rupees, so
Table 5A got turnover 100 times too small; the first "Total Income" in the file (the tax computation) was taken
for the P&L's.
"""
import io

import pytest

from backend.gst_annual.parsers import _unit_on_line, parse_file, parse_financials_pdf


def _pdf(pages):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for lines in pages:
        y = 800
        for line in lines:
            c.drawString(40, y, line)
            y -= 16
        c.showPage()
    c.save()
    return buf.getvalue()


TAX_PAGE = [
    "COMPUTATION OF TOTAL INCOME",
    "Profit Before Tax As Per Profit And Loss Account 1,18,81,381",
    "Income From Other Sources 5,56,208",
    "Total Income 1,26,79,963",
]
PL_PAGE = [
    "STATEMENT OF PROFIT AND LOSS FOR THE YEAR ENDED 31/03/2026",
    "In ` Hundreds except earning per share",
    "Particulars Note No. For the Year Ended 31/03/2026 For the Year Ended 31/03/2025",
    "Revenue from operations 16 856881.37 589885.83",
    "Other income 17 5562.08 4850.79",
    "Total Income 862443.45 594736.62",
    "Total expenses 743629.64 507944.32",
    "Tax expense: 24",
    "Profit before tax 118813.81 86792.30",
    "Basic 21.04 15.99",
]
BS_PAGE = [
    "BALANCE SHEET AS AT 31/03/2026",
    "In ` Hundreds",
    "Trade receivables 13 118967.52 142762.11",
    "Inventories 12 9258.14 11052.46",
]
NOTES_PAGE = [
    "NOTES ON ACCOUNTS FOR THE YEAR ENDED MARCH 31, 2026",
    "Note No. 16 Revenue from operations",
    "In ` Hundreds",
    "SALES 856881.37 589885.83",
    "HETA JAY DESAI 189000 47.25 189000 47.25",
    "Note No. 25 Earnings per equity share",
    "In `",
    "Basic EPS Before Extra Ordinary Item 21.04 15.99",
    "Note No. 26 Advances",
    "In ` Hundreds",
    "Advances from customers 1500.00 900.00",
]


@pytest.mark.parametrize("line,unit", [
    ("In ` Hundreds", 100.0),
    ("In ` Hundreds except earning per share", 100.0),
    ("as at 31/03/2026 In ` Hundreds", 100.0),
    ("(₹ in lakhs)", 1e5),
    ("Amount in Rs. Lakhs", 1e5),
    ("Rs. in Crores", 1e7),
    ("(Figures in ₹ '000)", 1e3),
    ("All amounts in INR thousands", 1e3),
    ("In `", 1.0),
    ("(Amount in ₹)", 1.0),
    ("Revenue from operations 16 856881.37 589885.83", None),
    ("The company has not taken any loans", None),
])
def test_unit_headings(line, unit):
    assert _unit_on_line(line) == unit


def test_statements_in_hundreds_are_read_in_rupees():
    meta = parse_financials_pdf(_pdf([TAX_PAGE, PL_PAGE, BS_PAGE, NOTES_PAGE]))
    f = meta["figures"]
    assert f["revenue_from_operations"] == 85688137.0          # 856881.37 × 100, not 8,56,881.37
    assert meta["previous_year"]["revenue_from_operations"] == 58988583.0
    assert f["other_income"] == 556208.0
    assert f["total_income"] == 86244345.0                     # the P&L's, not the tax computation's 1,26,79,963
    assert f["profit_before_tax"] == 11881381.0                 # equals the tax computation: no warning
    assert f["trade_receivables"] == 11896752.0
    assert f["advance_from_customers"] == 150000.0
    assert meta["warnings"] == []
    assert "× 100" in meta["sources"]["revenue_from_operations"] and "page 2" in meta["sources"]["revenue_from_operations"]

    by_caption = {(ln["page"], ln["caption"]): ln for ln in meta["lines"]}
    assert by_caption[(4, "SALES")]["current"] == 85688137.0
    assert by_caption[(4, "Basic EPS Before Extra Ordinary Item")]["current"] == 21.04   # "In `": rupees again
    assert by_caption[(2, "Basic")]["current"] == 21.04                                 # EPS never scaled
    assert by_caption[(4, "HETA JAY DESAI")]["values"] == [189000.0, 47.25, 189000.0, 47.25]  # shares and %
    assert by_caption[(1, "Total Income")]["current"] == 12679963.0 and by_caption[(1, "Total Income")]["unit"] == 1.0
    assert not any(ln["caption"].startswith("Tax expense") for ln in meta["lines"])  # a note reference, no amount


def test_missing_unit_heading_is_worked_out_from_the_tax_computation():
    pl = [ln for ln in PL_PAGE if "Hundreds" not in ln]
    meta = parse_financials_pdf(_pdf([TAX_PAGE, pl]))
    assert meta["figures"]["revenue_from_operations"] == 85688137.0
    assert any("units of 100" in w for w in meta["warnings"])


def test_total_income_that_does_not_add_up_is_flagged():
    pl = [ln.replace("862443.45", "862000.00") for ln in PL_PAGE]
    meta = parse_financials_pdf(_pdf([pl]))
    assert any("is not revenue from operations plus other income" in w for w in meta["warnings"])


def test_lakhs_statement_and_upload_path():
    pages = [["STATEMENT OF PROFIT AND LOSS FOR THE YEAR ENDED 31 MARCH 2026", "(₹ in lakhs)",
              "Revenue from operations 18 1,234.56 1,100.00", "Other income 19 10.00 5.00", "Total income 1,244.56 1,105.00"]]
    doc = parse_file("fs.pdf", _pdf(pages))[0]
    assert doc["doc_type"] == "AUDITED_FINANCIALS_PDF"
    assert doc["meta"]["figures"]["revenue_from_operations"] == 123456000.0
    assert doc["warnings"] == []


def test_scanned_pdf_is_reported_not_guessed():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.rect(10, 10, 100, 100)
    c.showPage()
    c.save()
    meta = parse_financials_pdf(buf.getvalue())
    assert meta["figures"] == {} and "no readable text" in meta["warnings"][0]
