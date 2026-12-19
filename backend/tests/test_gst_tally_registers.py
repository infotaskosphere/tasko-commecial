"""Tally exports for GSTR-9 / 9C: registers saved as ".xls" that are xlsx inside, the columnar Sales / Purchase
Register (one column per ledger after "Gross Total"), the "Group: Fixed Assets" ledger-vouchers report, and 9C
reasons that must add up to the un-reconciled amounts."""
import datetime as dt
import io

from openpyxl import Workbook

from backend.gst_annual import engine as E
from backend.gst_annual import parsers as P
from backend.gst_annual import portal_files as PF
from backend.gst_annual import tables as T

HEAD = ["SPECTEVO HEALTH CARE PRIVATE LIMITED", "F1-B", "City Square Complex", "Surat"]


def _xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def sales_register() -> bytes:
    d = dt.datetime(2025, 4, 1)
    return _xlsx([[h] for h in HEAD] + [["Sales Register"], ["1-Apr-25 to 31-Mar-26"],
        ["Date", "Particulars", "Buyer", "Voucher Type", "Voucher No.", "Voucher Ref. No.", "GSTIN/UIN", "Value", "Gross Total",
         "Sales", "CGST", "SGST", "ROUNDING OFF", "IGST"],
        [d, "Reetvi Pharmacy", "Reetvi Pharmacy", "Sales", "A000001", "", "24ABIHS9567F1ZM", 7129.5, 7985, 7129.5, 427.77, 427.77, 0.04, None],
        [d, "Orion Medical", "Orion Medical", "Sales", "A000003", "", "", 1000, 1050, 1000, 25, 25, None, None],
        # 5% and 12% items in one invoice, one Sales and one CGST ledger: effective 8.5%
        [d, "Basil Pharma", "Basil Pharma", "Sales", "A000004", "", "24AAMCB3834E2ZU", 2000, 2170, 2000, 85, 85, None, None],
        [d, "Zero Tax", "Zero Tax", "Sales", "A000017", "", "", 3414.91, 3414.91, 3414.91, None, None, None, None],
        [None, "Grand Total", "", "", "", "", "", 13544.41, 14619.91, 13544.41, 537.77, 537.77, 0.04, None]])


def purchase_register() -> bytes:
    d = dt.datetime(2025, 4, 2)
    hdr = ["Date", "Particulars", "Supplier", "Voucher Type", "Voucher No.", "Supplier Invoice No.", "Supplier Invoice Date", "GSTIN/UIN",
           "Value", "Addl. Cost", "Gross Total", "Purchase", "IGST", "Sundry Creditors", "ROUNDING OFF", "Transportation Expenses",
           "RCM Payable", "CGST", "SGST", "Air Conditioner", "Printing and Stationary Expenses", "Accounting Fees"]
    blank = [None] * (len(hdr) - 11)

    def row(vals, **cols):
        r = list(vals) + list(blank)
        for k, v in cols.items():
            r[hdr.index(k.replace("_", " "))] = v
        return r
    return _xlsx([[h] for h in HEAD] + [["Purchase Register"], ["1-Apr-25 to 31-Mar-26"], hdr,
        row([d, "Medishri", "Medishri", "Purchase", "J000027", "J000027", d, "06AAHCM7522R1ZV", 2000, None, 2246], Purchase=2000, IGST=246),
        # accounting-mode voucher: no Value, amount only in the expense ledger column; no supplier invoice number / date
        row([d, "Vinay Roadlines", "Vinay Roadlines", "Purchase", "PWN-1", "", None, "02AAACV6045R1Z1", None, None, 8640],
            Transportation_Expenses=8640, IGST=432, RCM_Payable=432),
        row([dt.datetime(2026, 1, 23), "Backbone Sales", "Backbone Sales", "Purchase", "39", "39", dt.datetime(2026, 1, 23),
             "24AGYPP4482H1ZQ", None, None, 33500], **{"Air_Conditioner": 28389.84, "CGST": 2555.08, "SGST": 2555.08}),
        row([d, "Print House", "Print House", "Purchase", "P-1", "P-1", d, "24AAAAA0000A1Z5", None, None, 1180],
            Printing_and_Stationary_Expenses=1000, CGST=90, SGST=90),
        row([None, "Grand Total", "", "", "", "", None, ""] + [None] * 3)])


def fixed_assets() -> bytes:
    return _xlsx([[h] for h in HEAD] + [["Group: Fixed Assets"], [""], ["1-Apr-25 to 31-Mar-26"], [""],
        ["Ledger:", "Air Conditioner", "1-Apr-25 to 31-Mar-26"],
        ["Date", "Particulars", None, "Narration", "Vch Type", "Vch No.", "Debit", "Credit"],
        [dt.datetime(2025, 4, 1), "To", "Opening Balance", None, None, 387789.98, None, None],
        [dt.datetime(2026, 1, 23), "To", "Backbone Sales", "", "Purchase", "39", 28389.84, None],
        [dt.datetime(2026, 3, 31), "By", "Depreciation", "", "Journal", "1027", None, 71147]])


def test_xlsx_saved_as_xls_is_a_workbook_not_an_archive():
    content = sales_register()
    assert PF.is_office_zip(content)
    assert PF.archive_kind("Sales_Register.xls", content) == ""
    docs = P.parse_file("Sales_Register.xls", content)
    assert len(docs) == 1 and docs[0]["doc_type"] == "SALES_REGISTER", docs[0]["warnings"]


def test_tally_sales_register_values_rates_and_nil():
    recs = P.parse_file("Sales_Register.xls", sales_register())[0]["records"]
    by = {r["inv_no"]: r for r in recs}
    assert len(recs) == 4  # grand total skipped
    assert by["A000001"]["txval"] == 7129.5 and by["A000001"]["rate"] == 12.0 and by["A000001"]["cat"] == "B2B"
    assert by["A000003"]["rate"] == 5.0 and by["A000003"]["cat"] == "B2C"
    assert by["A000004"]["rate"] is None  # mixed rates: split later in 9C Table 9
    assert by["A000017"]["cat"] == "NIL" and by["A000017"]["txval"] == 3414.91


def test_tally_purchase_register_ledger_columns():
    doc = P.parse_file("Purchase_Register.xls", purchase_register())[0]
    assert doc["doc_type"] == "PURCHASE_REGISTER"
    by = {r["inv_no"]: r for r in doc["records"]}
    assert by["J000027"]["txval"] == 2000 and by["J000027"]["iamt"] == 246 and by["J000027"]["ledger"] == "Purchase"
    rcm = by["PWN-1"]  # voucher number used when the supplier invoice number is blank; voucher date when its date is blank
    assert rcm["rcm"] and rcm["cat"] == "RCM" and rcm["txval"] == 8640 and rcm["iamt"] == 432 and rcm["date"] == "2025-04-02"
    assert by["39"]["ledger"] == "Air Conditioner" and by["39"]["camt"] == 2555.08
    # ledger columns are never taken as the ledger / description / RCM flag of every row
    assert by["P-1"]["ledger"] == "Printing and Stationary Expenses" and not by["P-1"]["rcm"]


def test_tally_fixed_asset_ledger_report_and_capital_goods():
    fa = P.parse_file("FIX_ASSETS.xls", fixed_assets())[0]
    assert fa["doc_type"] == "FIXED_ASSET_REGISTER"
    assert fa["meta"]["assets"] == [{"asset": "Air Conditioner", "inv_no": "39", "inv_key": "", "vch_no": "39", "vch_type": "Purchase",
                                     "date": "2026-01-23", "cost": 28389.84, "supplier": "Backbone Sales"}]
    pr = P.parse_file("Purchase_Register.xls", purchase_register())[0]
    ds = E.build_dataset([pr, fa], "2025-26")
    cls = {l["inv_no"]: l for l in E.classify_purchases(ds)["lines"]}
    assert cls["39"]["itc_type"] == "cg" and "fixed asset" in cls["39"]["reason"]
    assert cls["P-1"]["itc_type"] == "ip"  # stationery is goods
    assert cls["PWN-1"]["itc_type"] == "is"  # transport service
    assert E.classify_itc({"ledger": "Mobile Phone"}, set())[0] == "cg"
    assert E.classify_itc({"ledger": "Mobile Phone Expenses"}, set())[0] == "is"
    assert E.classify_itc({"ledger": "Furnitures"}, set())[0] == "cg"
    for led in ("Consultancy Fees", "Advertisement Expenses", "Accounting Fees", "Seminar & Conference Expenses", "Software Expenses"):
        assert E.classify_itc({"ledger": led}, set())[0] == "is", led


def test_mixed_rate_split_keeps_value_and_tax():
    parts = T.split_by_slab({"txval": 2000.0, "iamt": 0.0, "camt": 85.0, "samt": 85.0, "csamt": 0.0})
    assert [p[0] for p in parts] == [5.0, 12.0]
    assert round(sum(p[1]["txval"] for p in parts), 2) == 2000.0
    assert round(sum(p[1]["camt"] + p[1]["samt"] for p in parts), 2) == 170.0
    for rate, p in parts:
        assert abs(100 * (p["camt"] + p["samt"]) / p["txval"] - rate) < 1e-6


def test_bridge_reasons_close_exactly_and_ai_plugs_are_rejected():
    docs = [P.parse_file("Sales_Register.xls", sales_register())[0], P.parse_file("Purchase_Register.xls", purchase_register())[0],
            {"doc_type": "TRIAL_BALANCE", "records": [], "meta": {"ledgers": [{"ledger": "Sales", "group": "Sales Accounts",
                                                                              "debit": 0, "credit": 13000.0, "net": -13000.0}]}}]
    ds = E.build_dataset(docs, "2025-26")
    cls = E.classify_purchases(ds)
    r37 = E.rule37(ds)
    zero = {"rule42": E.zero(), "rule43": E.zero()}
    g9 = T.build_gstr9(ds, cls, r37, zero, {})
    g9c = T.build_gstr9c(ds, g9, cls, {})
    out, inw = E.outward(ds), E.inward(ds)
    br = T.bridge(ds, g9, g9c, out, inw, cls)
    for table in ("6", "8", "10", "13", "15"):
        diff = T.unreconciled_amount(g9c, table)
        if abs(diff) >= 1:
            assert abs(sum(i["amount"] for i in br[table]) - diff) < 0.01, table
            rules = E.rule_reasons(table, diff, br[table])
            assert abs(sum(i["amount"] for i in rules) - diff) < 0.01
    # 9C Table 9: no fractional "8.5%" row; reverse-charge tax on inward supplies is included
    rate_rows = [r for r in g9c.order if r.startswith("9-") and r[2:3].isdigit()]
    assert "9-5" in rate_rows and "9-12" in rate_rows and "9-5RC" in rate_rows  # GTA under RCM at 5%
    assert not any("." in r for r in rate_rows)
    # validation: reasons that do not add up are an error, however they were drafted
    from backend.gst_annual import exports as X
    bad = {"6": [{"text": "plug", "amount": -771205956.65, "source": "ai"}]}
    v = X.validate(g9, g9c, "24ABICS8968B1Z1", {"17": [], "18": []}, 6, True, bad)
    assert any("Reasons add up to" in e["msg"] for e in v["errors"])
