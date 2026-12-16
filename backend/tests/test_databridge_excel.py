"""Databridge spreadsheet side: column matching, grouping rows into invoices, masters checks."""
from io import BytesIO

from openpyxl import Workbook, load_workbook

from backend import databridge_excel as dx
from backend import databridge_tally as dt
from backend.tally_groups import GROUPS


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_header_row_found_below_a_title_block():
    data = _xlsx([["Purchase register - FY 2025-26"], [], ["Bill No", "Bill Date", "Supplier Name", "Taxable Value", "CGST", "SGST", "Total"],
                  ["B1", "14-06-2025", "Shree Traders", 10000, 900, 900, 11800]])
    t = dx.read_table(data, "reg.xlsx")
    assert t["headers"][0] == "Bill No" and t["header_row"] == 3 and len(t["rows"]) == 1


def test_auto_map_uses_keywords_then_saved_mapping():
    heads = ["Bill No", "Bill Date", "Supplier Name", "GSTIN of Supplier", "Taxable Value", "CGST", "SGST", "IGST", "Total", "Mystery"]
    m = {x["column"]: x for x in dx.auto_map(heads)}
    assert m["Bill No"]["field"] == "invoice_no" and m["Bill No"]["how"] == "auto"
    assert m["Supplier Name"]["field"] == "party_name" and m["GSTIN of Supplier"]["field"] == "party_gstin"
    assert m["Total"]["field"] == "total" and m["Mystery"]["field"] == ""
    again = {x["column"]: x for x in dx.auto_map(heads, {"Mystery": "round_off"})}
    assert again["Mystery"]["field"] == "round_off" and again["Mystery"]["how"] == "saved"


def test_no_field_is_used_for_two_columns():
    out = dx.auto_map(["Date", "Invoice Date", "Name"])
    assert [x["field"] for x in out].count("invoice_date") == 1


def test_rows_become_invoices_with_gst_from_rate_and_state():
    heads = ["Inv", "Date", "Customer", "GSTIN", "Taxable", "GST %", "Total"]
    rows = [["S1", "2025-07-01", "Mehta Stores", "24AABCM1234F1Z5", 10000, 18, 11800],
            ["S2", "2025-07-02", "Delhi Co", "07AABCD1234F1Z5", 10000, 18, 11800]]
    out = dx.invoices_from_rows(heads, rows, {"invoice_no": "Inv", "invoice_date": "Date", "party_name": "Customer",
                                              "party_gstin": "GSTIN", "taxable": "Taxable", "gst_rate": "GST %", "total": "Total"},
                                "sales", own_state_code="24")
    a, b = out["invoices"]
    assert (a["cgst"], a["sgst"], a["igst"]) == (900.0, 900.0, 0.0)          # same state
    assert (b["cgst"], b["sgst"], b["igst"]) == (0.0, 0.0, 1800.0)           # other state
    assert out["problems"] == []
    for d in (a, b):
        assert dt.check_voucher(dt.invoice_voucher(d), "2025-26") == []


def test_rows_with_the_same_invoice_no_become_items_of_one_invoice():
    heads = ["Inv", "Date", "Party", "Item", "Qty", "Rate", "Amount", "GST%", "Total"]
    rows = [["P1", "01/08/2025", "Shree Traders", "Pen", 100, 20, 2000, 18, 4720],
            ["P1", "01/08/2025", "Shree Traders", "Book", 50, 40, 2000, 18, 4720]]
    out = dx.invoices_from_rows(heads, rows, {"invoice_no": "Inv", "invoice_date": "Date", "party_name": "Party", "item_name": "Item",
                                              "qty": "Qty", "rate": "Rate", "taxable": "Amount", "gst_rate": "GST%", "total": "Total"},
                                "purchase", own_state_code="24")
    assert len(out["invoices"]) == 1
    d = out["invoices"][0]
    assert d["mode"] == "item" and [i["name"] for i in d["items"]] == ["Pen", "Book"] and d["taxable"] == 4000.0
    assert d["total"] == 4720.0 and d["cgst"] == 360.0 and d["sgst"] == 360.0 and out["problems"] == []


def test_total_that_does_not_match_is_reported_not_hidden():
    heads = ["Inv", "Date", "Party", "Taxable", "CGST", "SGST", "Total"]
    out = dx.invoices_from_rows(heads, [["B1", "2025-08-01", "X Ltd", 1000, 90, 90, 1500]],
                                {"invoice_no": "Inv", "invoice_date": "Date", "party_name": "Party", "taxable": "Taxable",
                                 "cgst": "CGST", "sgst": "SGST", "total": "Total"}, "purchase")
    assert any("differs" in p["message"] for p in out["problems"])


def test_bad_date_and_missing_invoice_number_are_reported():
    heads = ["Inv", "Date", "Party", "Taxable"]
    out = dx.invoices_from_rows(heads, [["", "2025-08-01", "X Ltd", 1000], ["B2", "not a date", "X Ltd", 1000]],
                                {"invoice_no": "Inv", "invoice_date": "Date", "party_name": "Party", "taxable": "Taxable"}, "purchase")
    msgs = " ".join(p["message"] for p in out["problems"])
    assert "no invoice number" in msgs and "not understood" in msgs


def test_gst_rate_wise_ledgers_split_goods_lines():
    heads = ["Inv", "Date", "Party", "Taxable", "GST %", "Total"]
    rows = [["B1", "2025-08-01", "X Ltd", 1000, 5, 1050], ["B1", "2025-08-01", "X Ltd", 2000, 18, 2360]]
    out = dx.invoices_from_rows(heads, rows, {"invoice_no": "Inv", "invoice_date": "Date", "party_name": "Party", "taxable": "Taxable",
                                              "gst_rate": "GST %", "total": "Total"}, "purchase", "24", {"5": "Purchase 5%", "18": "Purchase 18%"})
    d = out["invoices"][0]
    assert {g["ledger"] for g in d["goods_lines"]} == {"Purchase 5%", "Purchase 18%"}
    v = dt.invoice_voucher(d)
    assert {"Purchase 5%", "Purchase 18%"} <= {e["ledger"] for e in v["entries"]} and dt.check_voucher(v) == []


def test_indian_date_forms():
    assert dx.parse_date("14-06-2025") == "2025-06-14" and dx.parse_date("14/6/25") == "2025-06-14"
    assert dx.parse_date("14-Jun-2025") == "2025-06-14" and dx.parse_date("") == ""


def test_masters_template_roundtrip_and_checks():
    wb = load_workbook(BytesIO(dx.masters_template()))
    assert wb.sheetnames[:2] == ["Ledgers", "Stock items"]
    rows = [{"row": 2, "name": "Shree Traders", "group": "sundry creditors", "gstin": "24AABCS1234F1Z5"},
            {"row": 3, "name": "Old Party", "group": "Sundry Debtors", "gstin": ""},
            {"row": 4, "name": "Bank X", "group": "Bank Account", "gstin": ""},
            {"row": 5, "name": "Weird", "group": "Creditors", "gstin": ""},
            {"row": 6, "name": "Shree Traders", "group": "Sundry Creditors", "gstin": ""},
            {"row": 7, "name": "Bad GST", "group": "Sundry Debtors", "gstin": "1234"}]
    out = dx.check_ledger_rows(rows, ["old party"], GROUPS.keys())
    st = [r["status"] for r in out]
    assert st == ["new", "exists", "fix", "fix", "fix", "fix"]
    assert out[0]["group"] == "Sundry Creditors"
    assert out[2]["suggestion"] == "Bank Accounts" and out[3]["suggestion"] == "Sundry Creditors"
    assert "twice" in out[4]["message"] and "GSTIN" in out[5]["message"]


def test_template_file_is_read_back():
    got = dx.read_masters_workbook(dx.masters_template(), "t.xlsx")
    assert got["ledgers"][0]["name"] == "Shree Traders" and got["items"][0]["unit"] == "Kg"


def test_item_rows_check_units_and_duplicates():
    out = dx.check_item_rows([{"row": 2, "name": "Pen", "unit": "pcs"}, {"row": 3, "name": "Pen", "unit": "Nos"},
                              {"row": 4, "name": "Rod", "unit": ""}, {"row": 5, "name": "Old", "unit": "Kg"}], ["old"])
    assert [r["status"] for r in out] == ["new", "fix", "fix", "exists"] and out[0]["unit"] == "Nos"
