"""GSTR-9 workspace settings (tolerance, fuzzy matching) and the upload-zone hint."""
import io

from openpyxl import Workbook

from backend.gst_annual import engine as E
from backend.gst_annual import parsers as P


def _rec(inv_no, txval, tax, gstin="24AABCS1234K1Z5"):
    num_key = "".join(ch for ch in inv_no if ch.isdigit()).lstrip("0")
    return {"gstin": gstin, "doc": "INV", "inv_no": inv_no, "inv_key": P.norm_invoice(inv_no)[0], "num_key": num_key,
            "txval": txval, "iamt": tax, "camt": 0, "samt": 0, "csamt": 0, "date": "2025-05-01", "name": "S"}


def test_tolerance_decides_matched_vs_mismatch():
    books, portal = [_rec("INV-7", 1000, 180)], [_rec("INV-7", 1004, 180)]
    assert E.match(books, portal)[0]["status"] == "mismatch"
    assert E.match(books, portal, tol=5)[0]["status"] == "matched"


def test_fuzzy_off_keeps_exact_numbers_only():
    books, portal = [_rec("INV/25-26/0042", 1000, 180)], [_rec("42", 1000, 180)]
    assert E.match(books, portal)[0]["how"] in ("fuzzy", "number+amount")
    rows = E.match(books, portal, fuzzy=False)
    assert {r["status"] for r in rows} == {"books_only", "portal_only"}


def test_settings_are_sanitised():
    s = E.settings_of({"settings": {"tolerance": "-3", "fuzzy": 0, "evil": 1, "auto_ai": True}})
    assert s["tolerance"] == 0 and s["fuzzy"] is False and "evil" not in s and s["auto_ai"] is True
    assert E.settings_of(None) == E.DEFAULT_SETTINGS


def _register_xlsx():
    wb = Workbook()
    ws = wb.active
    ws.append(["Invoice No", "Date", "GSTIN", "Party", "Taxable Value", "IGST", "CGST", "SGST"])
    ws.append(["A-1", "01-05-2025", "24AABCS1234K1Z5", "Party", 1000, 0, 90, 90])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_upload_zone_settles_sales_vs_purchase_but_not_content():
    content = _register_xlsx()
    assert P.parse_file("register.xlsx", content, "PURCHASE_REGISTER")[0]["doc_type"] == "PURCHASE_REGISTER"
    assert P.parse_file("register.xlsx", content, "SALES_REGISTER")[0]["doc_type"] == "SALES_REGISTER"
    # a register dropped in the trial-balance box is still read as a register
    assert P.parse_file("register.xlsx", content, "TRIAL_BALANCE")[0]["doc_type"] in P.REGISTERS
