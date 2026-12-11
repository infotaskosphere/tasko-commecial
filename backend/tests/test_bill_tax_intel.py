import asyncio
import uuid

from backend import bill_tax_intel as bti
from backend import purchase_reader as pr
from backend.dependencies import db

PRO_BILL = """TAX INVOICE
Shah and Associates LLP  GSTIN: 24AAAFS1234C1Z5
Invoice No: SA/26-27/041   Date: 12/06/2026
Bill To: Acme Pvt Ltd  GSTIN: 24AABCA1234D1Z9
Sr  Description                 HSN/SAC   Qty   Rate     Amount
1   Professional fees - audit   998221    1   50000.00   50000.00
CGST 9%  4500.00
SGST 9%  4500.00
Total  59000.00
"""


def test_hsn_sac_labelled_and_in_a_column():
    assert [c["code"] for c in bti.find_hsn_sac("Item HSN: 8471  SAC 998314")] == ["8471", "998314"]
    codes = bti.find_hsn_sac(PRO_BILL)
    assert codes[0]["code"] == "998221" and codes[0]["kind"] == "SAC"
    # a PIN code in the address is not an HSN
    assert bti.find_hsn_sac("Plot 4, Surat 395007\nGST No 24AAAFS1234C1Z5") == []
    assert not bti.valid_hsn_sac("12345") and not bti.valid_hsn_sac("0012") and bti.valid_hsn_sac("84713010")


def test_gst_rate_from_amounts_printed_rate_and_mixed():
    slabs = bti.slabs_on("2026-06-12")
    assert bti.rate_from_amounts(50000, 9000, slabs) == 18.0
    assert bti.rate_from_amounts(10000, 1500, slabs) is None            # odd rate: do not invent a slab
    assert bti.printed_rates(PRO_BILL) == [18.0]
    r = {"taxable_amount": 50000, "total_gst": 9000, "invoice_date": "2026-06-12"}
    out = bti.analyse(r, PRO_BILL)
    assert out["gst_rate"] == 18.0 and out["primary_hsn_sac"] == "998221" and not out["mixed_rate"]
    # mixed rates are flagged, not forced onto one slab
    mixed = "Item A CGST 2.5% SGST 2.5%  Item B CGST 9% SGST 9%"
    out = bti.analyse({"taxable_amount": 1000, "total_gst": 115, "invoice_date": "2026-06-12"}, mixed)
    assert out["mixed_rate"] and out["gst_rate"] is None and any(w["code"] == "mixed_rate" for w in out["warnings"])
    # amounts and printed rate disagreeing is a warning
    out = bti.analyse({"taxable_amount": 1000, "total_gst": 180, "invoice_date": "2026-06-12"}, "IGST 12%")
    assert any(w["code"] == "rate_mismatch" for w in out["warnings"])
    # no GST and no code: rate 0, no HSN warning
    out = bti.analyse({"taxable_amount": 500, "total_gst": 0, "invoice_date": "2026-06-12"}, "Electricity bill")
    assert out["gst_rate"] == 0.0 and not out["warnings"]


def test_line_items_are_cleaned_and_checked_against_the_total():
    slabs = bti.slabs_on("2026-06-12")
    items = bti.clean_line_items([{"description": "Cable", "hsn_sac": "8544 ", "taxable_amount": "1,000", "gst_rate": 18},
                                  {"description": "Odd", "hsn_sac": "12", "taxable_amount": 500, "gst_rate": 17.3}, "junk"], slabs)
    assert items[0]["hsn_sac"] == "8544" and items[0]["taxable_amount"] == 1000.0 and items[0]["gst_rate"] == 18.0
    assert items[1]["hsn_sac"] == "" and items[1]["gst_rate"] is None
    out = bti.analyse({"taxable_amount": 5000, "total_gst": 900, "invoice_date": "2026-06-12",
                       "line_items": [{"description": "Cable", "hsn_sac": "8544", "taxable_amount": 1000, "gst_rate": 18}]}, "")
    assert any(w["code"] == "lines_not_total" for w in out["warnings"])


def test_tds_section_from_sac_and_wording():
    assert bti.tds_section_hint({"supplier_name": "Shah LLP"}, PRO_BILL)["section"] == "194J"
    adv = bti.tds_section_hint({"supplier_name": "Ad Agency", "tax_intel": {"hsn_sac": [{"code": "998361"}]}}, "")
    assert adv["section"] == "194C"                                       # advertising is a contract, not 194J
    assert bti.tds_section_hint({"supplier_name": "Landlord"}, "Monthly rent for office premises")["section"] == "194I"
    assert bti.tds_section_hint({"supplier_name": "Broker"}, "Commission on sale")["section"] == "194H"
    assert bti.tds_section_hint({"supplier_name": "MSEB", "document_type": "utility_bill"}, "rent") is None
    assert bti.tds_section_hint({"supplier_name": "Hardware store"}, "Cables and switches HSN 8544") is None
    assert bti.deductee_type("24AAAFS1234C1Z5", "") == "company"          # PAN type C
    assert bti.deductee_type("24ABCPS1234D1Z5", "") == "individual"       # PAN type P
    assert bti.deductee_type("", "Acme Pvt Ltd") == "company" and bti.deductee_type("", "Ramesh Traders") is None


def test_tds_amount_uses_the_years_payments_and_the_payee_type():
    co = f"co-{uuid.uuid4().hex[:6]}"
    gstin = "24AAAFS1234C1Z5"

    async def run():
        res = {"supplier_name": "Shah and Associates LLP", "supplier_gstin": gstin, "invoice_date": "2026-06-12",
               "taxable_amount": 40000.0, "total_gst": 7200.0, "document_type": "tax_invoice",
               "tax_intel": {"hsn_sac": [{"code": "998221"}]}}
        first = await bti.suggest_tds(db, co, res, "")
        assert first["section"] == "194J" and first["applicable"] is False          # 40,000 < 50,000 threshold
        await db.purchase_invoices.insert_one({"id": f"p-{co}", "company_id": co, "supplier_gstin": gstin, "invoice_date": "2026-05-01",
                                               "grand_total": 23600.0, "total_gst": 3600.0, "status": "approved"})
        second = await bti.suggest_tds(db, co, res, "")
        assert second["paid_earlier_this_year"] == 20000.0 and second["applicable"] is True
        assert second["rate"] == 0.10 and second["amount"] == 4000.0                  # 10% of the 40,000 taxable, not of the GST-inclusive total
        # a bill from the previous financial year does not count
        await db.purchase_invoices.update_one({"id": f"p-{co}"}, {"$set": {"invoice_date": "2026-03-20"}})
        assert (await bti.suggest_tds(db, co, res, ""))["applicable"] is False
        # 194H has no configured rate: section named, no amount invented
        h = await bti.suggest_tds(db, co, {**res, "tax_intel": {}, "supplier_name": "Broker"}, "Brokerage on sale")
        assert h["section"] == "194H" and h["amount"] == 0.0 and h["requires_review"] and h.get("note")
    asyncio.run(run())


def test_reader_returns_tax_intel_for_a_text_invoice():
    out = asyncio.run(pr.read_purchase_invoice(PRO_BILL.encode(), "bill.txt", [], use_ai=False))
    ti = out["tax_intel"]
    assert ti["primary_hsn_sac"] == "998221" and ti["gst_rate"] == 18.0
    assert "tax_text" in out          # popped by the caller, never sent to the browser
