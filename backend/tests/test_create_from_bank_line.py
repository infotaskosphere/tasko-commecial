"""Create the invoice / bill a bank line belongs to, then match the line to it: posted once, document settled."""
import asyncio

from backend.tests.test_tds_shortfall import inv, _chart, _balances, USER  # noqa: F401


def run(coro):
    return asyncio.run(coro)


ITEM = {"description": "Professional fees", "hsn_sac": "", "quantity": 1, "unit": "service", "unit_price": 29500, "discount_pct": 0, "gst_rate": 0,
        "taxable_value": 29500, "cgst_rate": 0, "sgst_rate": 0, "igst_rate": 0, "cgst_amount": 0, "sgst_amount": 0, "igst_amount": 0,
        "total_amount": 29500, "item_details": ""}


def test_sales_invoice_created_from_a_bank_receipt(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-11-28",
                                                   "description": "UPI SUMIT DH", "debit": 0.0, "credit": 29500.0})
        # exactly what the Create invoice form posts from the bank line
        body = inv.m.InvoiceCreate(invoice_type="tax_invoice", company_id="C1", invoice_no="INV/26-27/200", client_name="SUMIT DH",
                                   invoice_date="2026-11-28", items=[ITEM], status="sent", subtotal=29500, total_taxable=29500,
                                   total_gst=0, grand_total=29500, amount_paid=0, amount_due=29500)
        created = await inv.m.create_invoice(body, USER)
        sid = created.id if hasattr(created, "id") else created["id"]
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="sale", matched_id=sid, matched_label="INV/26-27/200 · SUMIT DH"), USER)
        b = await _balances(inv.db)
        assert b["1010"] == 29500 and b["4000"] == -29500            # money in Bank, revenue booked once
        assert b.get("1100", 0) == 0                                 # Receivables raised and cleared
        assert round(sum(b.values()), 2) == 0
        s = await inv.db.invoices.find_one({"id": sid})
        assert s["status"] == "paid" and s["amount_due"] == 0
        t = await inv.db.bank_transactions.find_one({"id": "T1"})
        assert t["matched_type"] == "sale" and t["matched_id"] == sid and t["journal_entry_id"]
    run(go())


def test_purchase_bill_created_from_a_bank_payment(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-11-28",
                                                   "description": "NEFT VENDOR", "debit": 5900.0, "credit": 0.0})
        async def _masters(user):
            return [{"id": "C1", "name": "Alpha Co"}]
        monkeypatch.setattr(inv.m, "_master_companies", _masters)
        out = await inv.m.create_purchase_invoice(inv.m.PurchaseInvoiceCreate(
            company_id="C1", supplier_name="VENDOR", invoice_no="B-1", invoice_date="2026-11-28",
            taxable_amount=5000, total_gst=900, cgst_amount=450, sgst_amount=450, grand_total=5900), USER)
        pid = out["purchase_invoice"]["id"]
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="purchase", matched_id=pid, matched_label="B-1 · VENDOR"), USER)
        b = await _balances(inv.db)
        assert b["1010"] == -5900 and b.get("2000", 0) == 0          # paid out of Bank, Payables raised and cleared
        assert round(sum(b.values()), 2) == 0
        p = await inv.db.purchase_invoices.find_one({"id": pid})
        assert p["payment_status"] == "paid" and p["paid_amount"] == 5900 and p["paid_bank_txn_id"] == "T1"
        assert (await inv.db.bank_transactions.find_one({"id": "T1"}))["matched_id"] == pid
        assert p["status"] == "paid" and p["amount_paid"] == 5900 and p["amount_due"] == 0       # what the Purchase register shows
        await ba.unmatch_transaction("T1", ba.UnmatchInput(), USER)
        p = await inv.db.purchase_invoices.find_one({"id": pid})
        assert p["status"] == "outstanding" and p["amount_paid"] == 0 and p["amount_due"] == 5900
    run(go())


def test_invoice_numbers_continue_the_sales_sequence(inv, monkeypatch):
    """The number offered on the bank-line form is the next one after the last sale; saving it moves the sequence on,
    and a clashing number is refused."""
    import pytest
    from fastapi import HTTPException

    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_one({"id": "OLD", "company_id": "C1", "invoice_no": "INV/26-27/129", "client_name": "X", "invoice_type": "tax_invoice",
                                          "status": "sent", "invoice_date": "2026-11-01", "grand_total": 100, "amount_paid": 0, "amount_due": 100})

        async def nxt():
            r = await inv.m.get_next_invoice_number(company_id="C1", invoice_type="tax_invoice", prefix="INV", separator="/", include_fy=True,
                                                    fy_format="short", include_month=False, number_padding=3, current_user=USER)
            return r["invoice_no"]

        async def make(no):
            return await inv.m.create_invoice(inv.m.InvoiceCreate(invoice_type="tax_invoice", company_id="C1", invoice_no=no, client_name="SUMIT",
                                                                  invoice_date="2026-11-28", items=[ITEM], status="sent", grand_total=29500,
                                                                  total_taxable=29500, amount_due=29500), USER)
        n1 = await nxt()
        assert n1.endswith("/130"), n1
        await make(n1)
        n2 = await nxt()
        assert n2.endswith("/131"), n2                            # the sequence moved on from the invoice just created
        with pytest.raises(HTTPException) as e:
            await make(n1)                                        # the same number cannot be used twice
        assert e.value.status_code == 400
    run(go())


def test_created_invoice_larger_than_the_bank_line_stays_part_paid_and_unmatch_restores(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-11-28",
                                                   "description": "UPI", "debit": 0.0, "credit": 29500.0})
        item = {**ITEM, "gst_rate": 18, "cgst_rate": 9, "sgst_rate": 9, "cgst_amount": 2655, "sgst_amount": 2655, "total_amount": 34810}
        created = await inv.m.create_invoice(inv.m.InvoiceCreate(invoice_type="tax_invoice", company_id="C1", invoice_no="INV/26-27/300", client_name="SUMIT",
                                             invoice_date="2026-11-28", items=[item], status="sent", total_taxable=29500, total_gst=5310,
                                             grand_total=34810, amount_due=34810), USER)
        sid = created.id if hasattr(created, "id") else created["id"]
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="sale", matched_id=sid, matched_label="x"), USER)
        s = await inv.db.invoices.find_one({"id": sid})
        b = await _balances(inv.db)
        print("PART", s["status"], s["amount_paid"], s["amount_due"], b)
        assert s["status"] == "partially_paid" and s["amount_paid"] == 29500 and s["amount_due"] == 5310
        assert b["1010"] == 29500 and b["1100"] == 5310 and b["4000"] == -29500 and b["2100"] == -5310 if "2100" in b else True
        await ba.unmatch_transaction("T1", ba.UnmatchInput(), USER)
        s = await inv.db.invoices.find_one({"id": sid})
        b = await _balances(inv.db)
        assert s["status"] == "sent" and s["amount_due"] == 34810 and b.get("1010", 0) == 0
        assert b["1100"] == 34810                                  # the sale itself stays in the books, only the receipt is undone
    run(go())


def test_old_bank_settled_bill_is_healed_when_the_register_loads(inv):
    async def go():
        await inv.db.purchase_invoices.insert_one({"id": "P1", "company_id": "C1", "supplier_name": "V", "invoice_no": "B", "grand_total": 5900,
                                                   "status": "outstanding", "amount_paid": 0, "amount_due": 5900,
                                                   "payment_status": "paid", "paid_amount": 5900, "paid_bank_txn_id": "T9"})
        await inv.db.purchase_invoices.insert_one({"id": "P2", "company_id": "C1", "supplier_name": "V", "invoice_no": "C", "grand_total": 100,
                                                   "status": "outstanding", "amount_paid": 0, "amount_due": 100})
        assert await inv.m._heal_bank_settled_purchases({"company_id": "C1"}) == 1
        p = await inv.db.purchase_invoices.find_one({"id": "P1"})
        assert p["status"] == "paid" and p["amount_paid"] == 5900 and p["amount_due"] == 0
        assert (await inv.db.purchase_invoices.find_one({"id": "P2"}))["status"] == "outstanding"      # untouched
        assert await inv.m._heal_bank_settled_purchases({"company_id": "C1"}) == 0                     # idempotent
    run(go())
