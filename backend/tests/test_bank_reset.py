"""Resetting a bank account's statement: bank lines and their ledger entries go, sales and their payments stay."""
import asyncio
import types

import pytest
from fastapi import HTTPException

from backend.tests.test_tds_shortfall import inv, _chart, _balances, USER  # noqa: F401  (fixture reuse)


def run(coro):
    return asyncio.run(coro)


def test_reset_keeps_sales_and_their_payments(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.bank_accounts.insert_one({"id": "B1", "company_id": "C1", "bank_name": "HDFC"})
        await inv.db.invoices.insert_many([
            {"id": "S1", "company_id": "C1", "invoice_no": "INV-1", "client_name": "Shah", "invoice_type": "tax_invoice", "status": "sent",
             "invoice_date": "2026-12-01", "total_taxable": 10000, "total_gst": 1800, "grand_total": 11800, "amount_paid": 0, "amount_due": 11800},
            {"id": "S2", "company_id": "C1", "invoice_no": "INV-2", "client_name": "Mehta", "invoice_type": "tax_invoice", "status": "sent",
             "invoice_date": "2026-12-01", "total_taxable": 20000, "total_gst": 3600, "grand_total": 23600, "amount_paid": 0, "amount_due": 23600}])
        # S1 is paid by a recorded payment (not from the bank); S2 is settled from the bank statement
        await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", amount=11800, payment_date="2026-12-05", payment_mode="cash"), USER)
        await inv.db.purchase_invoices.insert_one({"id": "P1", "company_id": "C1", "invoice_no": "X/1", "supplier_name": "Raj", "invoice_date": "2026-12-01",
                                                   "status": "outstanding", "taxable_amount": 5000, "total_gst": 900, "grand_total": 5900,
                                                   "amount_paid": 0.0, "amount_due": 5900.0})
        await inv.db.bank_transactions.insert_many([
            {"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-11", "description": "NEFT MEHTA", "debit": 0.0, "credit": 23600.0},
            {"id": "T2", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-11", "description": "NEFT RAJ", "debit": 5900.0, "credit": 0.0},
            {"id": "T3", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-11", "description": "MISC", "debit": 0.0, "credit": 100.0}])
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="sale", matched_id="S2", matched_label="Mehta"), USER)
        await ba.manual_match_transaction("T2", ManualMatchInput(matched_type="purchase", matched_id="P1", matched_label="Raj"), USER)
        before = await _balances(inv.db)
        assert before["1010"] != 0

        pv = await ba.reset_bank_preview("B1", USER)
        assert pv["transactions"] == 3 and pv["sales_invoices_set_back"] == 1 and pv["purchase_bills_set_back"] == 1 and pv["can_reset"]
        with pytest.raises(HTTPException):                                   # must type RESET
            await ba.reset_bank_account("B1", ba.ResetBankInput(confirm="yes"), USER)
        assert await inv.db.bank_transactions.count_documents({}) == 3

        res = await ba.reset_bank_account("B1", ba.ResetBankInput(confirm="reset"), USER)
        assert res["transactions_removed"] == 3 and res["journal_entries_removed"] >= 2
        assert await inv.db.bank_transactions.count_documents({}) == 0
        b = await _balances(inv.db)
        assert round(sum(b.values()), 2) == 0                                 # the books still balance
        # sales and their payments are untouched
        assert await inv.db.invoices.count_documents({}) == 2
        assert await inv.db.payments.count_documents({"invoice_id": "S1"}) == 1
        s1 = await inv.db.invoices.find_one({"id": "S1"})
        assert s1["status"] == "paid" and s1["amount_paid"] == 11800
        # the invoice and the bill the bank had settled are open again, ready to be matched afresh
        s2 = await inv.db.invoices.find_one({"id": "S2"})
        assert s2["status"] != "paid" and s2["amount_due"] == 23600
        p1 = await inv.db.purchase_invoices.find_one({"id": "P1"})
        assert p1["payment_status"] != "paid"
        # nothing from the bank is left in the ledger
        assert await inv.db.journal_entries.count_documents({"source": "bank"}) == 0
    run(go())


def test_reset_refused_in_locked_period(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.bank_accounts.insert_one({"id": "B1", "company_id": "C1"})
        await inv.db.invoices.insert_one({"id": "S2", "company_id": "C1", "invoice_no": "INV-2", "client_name": "Mehta", "invoice_type": "tax_invoice",
                                          "status": "sent", "invoice_date": "2026-12-01", "total_taxable": 20000, "total_gst": 3600,
                                          "grand_total": 23600, "amount_paid": 0, "amount_due": 23600})
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-11",
                                                   "description": "NEFT MEHTA", "debit": 0.0, "credit": 23600.0})
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="sale", matched_id="S2", matched_label="Mehta"), USER)
        await inv.db.accounting_locks.insert_one({"company_id": "C1", "is_active": True, "locked_until_date": "2026-12-31"})
        pv = await ba.reset_bank_preview("B1", USER)
        assert not pv["can_reset"] and pv["blocked_by_lock"] >= 1
        with pytest.raises(HTTPException):
            await ba.reset_bank_account("B1", ba.ResetBankInput(confirm="RESET"), USER)
        assert await inv.db.bank_transactions.count_documents({}) == 1
    run(go())
