"""Sales returns and purchase returns reach GSTR-9 / 9C: as their own uploads, or as return vouchers in the registers."""
import io

import pytest

openpyxl = pytest.importorskip("openpyxl")

from backend.gst_annual import engine as E  # noqa: E402
from backend.gst_annual import parsers as P  # noqa: E402

HEAD = ["Invoice No", "Invoice Date", "GSTIN of Recipient", "Customer Name", "Voucher Type", "Taxable Value", "IGST", "CGST", "SGST"]


def xlsx(title, rows, head=HEAD, sheet="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    if title:
        ws.append([title])
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docs_of(name, content, hint):
    return [{"doc_type": d["doc_type"], "records": d["records"], "meta": d["meta"]} for d in P.parse_file(name, content, hint)]


def test_a_sales_return_voucher_in_the_sales_register_is_a_credit_note():
    content = xlsx("Sales Register 2025-26", [
        ["S-1", "2025-05-10", "24ABCDE1234F1Z5", "Mehta Traders", "Sales", 100000, 0, 9000, 9000],
        ["SR-1", "2025-06-02", "24ABCDE1234F1Z5", "Mehta Traders", "Sales Return", -20000, 0, -1800, -1800],
    ])
    docs = docs_of("sales.xlsx", content, "SALES_REGISTER")
    assert docs[0]["doc_type"] == "SALES_REGISTER"
    by = {r["inv_no"]: r for r in docs[0]["records"]}
    assert by["S-1"]["doc"] == "INV" and by["SR-1"]["doc"] == "CN" and by["SR-1"]["txval"] == 20000


def test_returns_uploaded_separately_become_credit_notes_for_gstr9():
    sret = xlsx("Sales Return Register", [["CN-7", "2025-08-01", "24ABCDE1234F1Z5", "Mehta Traders", "", 5000, 0, 450, 450]])
    head = ["Invoice No", "Invoice Date", "GSTIN of Supplier", "Supplier Name", "Voucher Type", "Taxable Value", "IGST", "CGST", "SGST"]
    pret = xlsx("Purchase Returns", [["PR-3", "2025-09-01", "27PQRSX5678K1Z2", "Steel Co", "", 8000, 1440, 0, 0]], head)
    s = docs_of("sales_returns.xlsx", sret, "SALES_RETURN_REGISTER")
    p = docs_of("purchase_returns.xlsx", pret, "PURCHASE_RETURN_REGISTER")
    assert s[0]["doc_type"] == "SALES_RETURN_REGISTER" and p[0]["doc_type"] == "PURCHASE_RETURN_REGISTER"
    # a returns sheet dropped in the plain sales zone is still read as returns
    assert docs_of("sr.xlsx", sret, "SALES_REGISTER")[0]["doc_type"] == "SALES_RETURN_REGISTER"
    ds = E.build_dataset(s + p, "2025-26")
    assert [(r["doc"], r["txval"]) for r in ds["sales"]] == [("CN", 5000)]
    assert [(r["doc"], r["iamt"]) for r in ds["purchases"]] == [("CN", 1440)]


def test_a_register_named_for_the_gst_return_is_not_taken_as_returns():
    content = xlsx("Sales register for GST return filing", [["S-9", "2025-05-10", "", "Walk-in", "Sales", 1000, 0, 90, 90]])
    assert docs_of("s.xlsx", content, None)[0]["doc_type"] == "SALES_REGISTER"
