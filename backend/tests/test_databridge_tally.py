"""Databridge Tally writer: vouchers balance, XML is well formed and shaped the way Tally's import expects."""
import xml.etree.ElementTree as ET

from backend import databridge_tally as dt


def _purchase(**kw):
    d = {
        "id": "d1", "kind": "purchase", "mode": "accounting", "party_name": "Shree Traders",
        "party_gstin": "24AABCS1234F1Z5", "invoice_no": "INV-101", "invoice_date": "2025-06-14",
        "taxable": 10000.0, "cgst": 900.0, "sgst": 900.0, "igst": 0, "cess": 0, "total": 11800.0,
        "charges": [], "ledgers": {},
    }
    d.update(kw)
    return d


def _net(v):
    return round(sum(e["amount"] for e in v["entries"]), 2)


def test_purchase_accounting_balances_and_signs():
    v = dt.invoice_voucher(_purchase())
    assert v["vtype"] == "Purchase" and _net(v) == 0
    party = next(e for e in v["entries"] if e["role"] == "party")
    assert party["amount"] == 11800.0                      # supplier credited
    goods = next(e for e in v["entries"] if e["role"] == "goods")
    assert goods["amount"] == -10000.0 and goods["ledger"] == "Purchases"
    assert {e["ledger"] for e in v["entries"]} >= {"Input CGST", "Input SGST"}
    assert dt.check_voucher(v, "2025-26") == []


def test_sales_flips_sides_and_uses_output_ledgers():
    v = dt.invoice_voucher(_purchase(kind="sales", party_name="Mehta Stores"))
    assert v["vtype"] == "Sales" and _net(v) == 0
    assert next(e for e in v["entries"] if e["role"] == "party")["amount"] == -11800.0     # customer debited
    assert next(e for e in v["entries"] if e["role"] == "goods")["amount"] == 10000.0
    assert {"Output CGST", "Output SGST"} <= {e["ledger"] for e in v["entries"]}


def test_round_off_goes_to_its_own_line():
    v = dt.invoice_voucher(_purchase(total=11800.4))
    ro = next(e for e in v["entries"] if e["role"] == "round_off")
    assert ro["amount"] == -0.4 and _net(v) == 0         # bill is higher than taxable + GST -> extra cost -> debit
    v2 = dt.invoice_voucher(_purchase(total=11799.6))
    assert next(e for e in v2["entries"] if e["role"] == "round_off")["amount"] == 0.4 and _net(v2) == 0


def test_discount_freight_and_tds_balance():
    d = _purchase(mode="item", taxable=124650.0, cgst=0, sgst=0, igst=22437.0, total=147087.0,
                  items=[{"name": "Steel rod", "unit": "Kg", "qty": 1000, "rate": 125, "amount": 125000.0, "hsn": "7214"}],
                  charges=[{"label": "Discount", "amount": -1200.0}, {"label": "Freight", "amount": 850.0}],
                  tds={"amount": 1246.5, "ledger": ""})
    v = dt.invoice_voucher(d)
    assert abs(_net(v) - 125000.0) < 0.005          # the items carry the goods side
    assert dt.check_voucher(v, "2025-26") == []
    by = {e["role"]: e for e in v["entries"]}
    assert by["party"]["amount"] == 145840.5 and by["tds"]["amount"] == 1246.5
    disc = next(e for e in v["entries"] if e["ledger"] == "Discount Received")
    frt = next(e for e in v["entries"] if e["ledger"] == "Freight Inward")
    assert disc["amount"] == 1200.0 and frt["amount"] == -850.0                 # discount credited, freight debited
    x = dt.build_vouchers_xml([v], "Acme")["xml"]
    assert dt.verify_xml(x, 1) == []


def test_totals_that_do_not_add_up_are_blocked():
    v = dt.invoice_voucher(_purchase(total=13000.0))
    codes = {p["code"] for p in dt.check_voucher(v)}
    assert "totals_mismatch" in codes


def test_date_outside_fy_and_missing_party():
    v = dt.invoice_voucher(_purchase(invoice_date="2024-01-02"))
    assert "date_outside_fy" in {p["code"] for p in dt.check_voucher(v, "2025-26")}
    v = dt.invoice_voucher(_purchase(party_name=""))
    assert "party_missing" in {p["code"] for p in dt.check_voucher(v)}


def test_vouchers_xml_shape_matches_tally_import():
    v = dt.invoice_voucher(_purchase())
    out = dt.build_vouchers_xml([v], "Acme & Sons")
    root = ET.fromstring(out["xml"].encode())
    assert root.tag == "ENVELOPE"
    assert root.findtext("./HEADER/TALLYREQUEST") == "Import Data"
    assert root.findtext("./BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "Vouchers"
    assert root.findtext("./BODY/IMPORTDATA/REQUESTDESC/STATICVARIABLES/SVCURRENTCOMPANY") == "Acme & Sons"
    vch = root.find(".//TALLYMESSAGE/VOUCHER")
    assert vch.get("VCHTYPE") == "Purchase" and vch.get("ACTION") == "Create"
    assert vch.findtext("DATE") == "20250614" and vch.findtext("VOUCHERNUMBER") == "INV-101"
    assert vch.findtext("PARTYGSTIN") == "24AABCS1234F1Z5"
    ledgers = vch.findall("LEDGERENTRIES.LIST")
    assert ledgers[0].findtext("LEDGERNAME") == "Shree Traders"
    assert ledgers[0].find("BILLALLOCATIONS.LIST/NAME").text == "INV-101"
    assert dt.verify_xml(out["xml"], 1) == []


def test_item_mode_writes_inventory_entries_with_allocations():
    d = _purchase(kind="sales", mode="item", taxable=2000.0, cgst=180.0, sgst=180.0, total=2360.0,
                  items=[{"name": "Pen", "unit": "Nos", "qty": 100, "rate": 20, "amount": 2000.0}])
    v = dt.invoice_voucher(d)
    assert dt.check_voucher(v) == []
    root = ET.fromstring(dt.build_vouchers_xml([v], "")["xml"].encode())
    vch = root.find(".//VOUCHER")
    assert vch.findtext("ISINVOICE") == "Yes" and vch.findtext("PERSISTEDVIEW") == "Invoice Voucher View"
    inv = vch.find("ALLINVENTORYENTRIES.LIST")
    assert inv.findtext("STOCKITEMNAME") == "Pen" and inv.findtext("ACTUALQTY") == " 100 Nos"
    assert inv.findtext("RATE") == "20.00/Nos" and inv.findtext("ACCOUNTINGALLOCATIONS.LIST/LEDGERNAME") == "Sales"
    assert dt.verify_xml(dt.build_vouchers_xml([v], "")["xml"]) == []


def test_bank_payment_receipt_contra():
    pay = dt.bank_voucher({"id": "b1", "date": "2025-07-02", "debit": 5000, "credit": 0, "ledger": "Rent",
                           "narration": "NEFT to landlord"}, "HDFC Bank")
    assert pay["vtype"] == "Payment" and _net(pay) == 0
    assert next(e for e in pay["entries"] if e["ledger"] == "Rent")["amount"] == -5000.0
    assert next(e for e in pay["entries"] if e["ledger"] == "HDFC Bank")["amount"] == 5000.0
    rec = dt.bank_voucher({"id": "b2", "date": "2025-07-03", "debit": 0, "credit": 7500, "ledger": "Mehta Stores"}, "HDFC Bank")
    assert rec["vtype"] == "Receipt" and next(e for e in rec["entries"] if e["ledger"] == "HDFC Bank")["amount"] == -7500.0
    con = dt.bank_voucher({"id": "b3", "date": "2025-07-04", "debit": 20000, "credit": 0, "ledger": "SBI Bank", "vtype": "Contra"}, "HDFC Bank")
    assert con["vtype"] == "Contra" and _net(con) == 0 and dt.check_voucher(con, "2025-26") == []
    xml = dt.build_vouchers_xml([pay, rec, con], "")["xml"]
    assert dt.verify_xml(xml, 3) == []


def test_masters_file_lists_each_ledger_once_with_groups():
    v1 = dt.invoice_voucher(_purchase())
    v2 = dt.invoice_voucher(_purchase(invoice_no="INV-102"))
    m = dt.collect_masters([v1, v2])
    names = [l["name"] for l in m["ledgers"]]
    assert len(names) == len(set(names))
    groups = {l["name"]: l["group"] for l in m["ledgers"]}
    assert groups["Shree Traders"] == "Sundry Creditors" and groups["Purchases"] == "Purchase Accounts"
    assert groups["Input CGST"] == "Duties & Taxes"
    out = dt.build_masters_xml(m, "Acme")
    root = ET.fromstring(out["xml"].encode())
    assert root.findtext("./BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "All Masters"
    party = next(l for l in root.iter("LEDGER") if l.get("NAME") == "Shree Traders")
    assert party.findtext("PARENT") == "Sundry Creditors" and party.findtext("PARTYGSTIN") == "24AABCS1234F1Z5"
    cg = next(l for l in root.iter("LEDGER") if l.get("NAME") == "Input CGST")
    assert cg.findtext("GSTDUTYHEAD") == "Central Tax"
    assert dt.verify_xml(out["xml"]) == []


def test_item_masters_include_unit_and_stock_item():
    d = _purchase(mode="item", taxable=2000.0, cgst=180.0, sgst=180.0, total=2360.0,
                  items=[{"name": "Pen", "unit": "Nos", "qty": 100, "amount": 2000.0, "hsn": "9608"}])
    m = dt.collect_masters([dt.invoice_voucher(d)])
    assert m["units"] == ["Nos"] and m["items"][0]["name"] == "Pen"
    root = ET.fromstring(dt.build_masters_xml(m)["xml"].encode())
    assert root.find(".//UNIT").get("NAME") == "Nos"
    assert root.find(".//STOCKITEM/BASEUNITS").text == "Nos"


def test_special_characters_are_escaped_and_control_chars_dropped():
    v = dt.invoice_voucher(_purchase(party_name="Tom & Jerry <Pvt> \x07Ltd"))
    xml = dt.build_vouchers_xml([v], "")["xml"]
    root = ET.fromstring(xml.encode())
    assert root.findtext(".//LEDGERENTRIES.LIST/LEDGERNAME") == "Tom & Jerry <Pvt> Ltd"


def test_split_into_files_of_250():
    parts = dt.split_for_files([{}] * 782, 250)
    assert [len(p) for p in parts] == [250, 250, 250, 32]


def test_unbalanced_voucher_is_caught_by_verify():
    v = dt.invoice_voucher(_purchase())
    v["entries"][0]["amount"] += 5
    xml = dt.build_vouchers_xml([v], "")["xml"]
    assert any("not 0.00" in p for p in dt.verify_xml(xml))
    assert "not_balanced" in {p["code"] for p in dt.check_voucher(v)}


def test_register_xlsx_has_both_sheets():
    from io import BytesIO
    from openpyxl import load_workbook
    v = dt.invoice_voucher(_purchase())
    wb = load_workbook(BytesIO(dt.build_register_xlsx([v], {"client": "Acme", "fy": "2025-26"})))
    assert wb.sheetnames == ["Vouchers", "Ledger lines"]
    assert wb["Vouchers"]["E5"].value == "Shree Traders"
    assert wb["Ledger lines"].max_row >= 5
