"""A bank deposit whose money is already booked by a hand-entered receipt is linked to it, not posted twice."""
import asyncio

import pytest
from fastapi import HTTPException

from backend.tests.test_tds_shortfall import inv, _chart, _balances, USER  # noqa: F401


def run(coro):
    return asyncio.run(coro)


def test_link_bank_line_to_manual_receipt(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_one({"id": "S1", "company_id": "C1", "invoice_no": "INV-1", "client_name": "Shah", "invoice_type": "tax_invoice",
                                          "status": "sent", "invoice_date": "2026-12-01", "total_taxable": 10000, "total_gst": 1800,
                                          "grand_total": 11800, "amount_paid": 0, "amount_due": 11800})
        r = await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", amount=11800, payment_date="2026-12-05", payment_mode="neft"), USER)
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-06",
                                                   "description": "NEFT SHAH", "debit": 0.0, "credit": 11800.0})
        # matching normally is refused, and the message points to the link
        with pytest.raises(HTTPException) as e:
            await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="sale", matched_id="S1", matched_label="Shah"), USER)
        assert e.value.status_code == 409 and "Link to receipt" in e.value.detail
        cand = await ba.link_receipt_candidates("T1", "S1", USER)
        assert cand["receipts"][0]["fits"] and cand["receipts"][0]["id"] == r["id"]
        before = await _balances(inv.db)

        await ba.link_bank_line_to_receipt("T1", ba.LinkReceiptInput(payment_id=r["id"]), USER)
        t = await inv.db.bank_transactions.find_one({"id": "T1"})
        assert t["matched_type"] == "sale" and t["linked_payment_id"] == r["id"] and not t.get("journal_entry_id")
        assert (await inv.db.payments.find_one({"id": r["id"]}))["bank_txn_id"] == "T1"
        assert await _balances(inv.db) == before                          # nothing posted twice
        # the same receipt cannot be tied to a second bank line
        await inv.db.bank_transactions.insert_one({"id": "T2", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-06",
                                                   "description": "DUP", "debit": 0.0, "credit": 11800.0})
        with pytest.raises(HTTPException):
            await ba.link_bank_line_to_receipt("T2", ba.LinkReceiptInput(payment_id=r["id"]), USER)

        # unmatching removes only the link: the receipt, its entry and the paid invoice stay
        await ba.unmatch_transaction("T1", ba.UnmatchInput(), USER)
        assert await _balances(inv.db) == before
        assert "bank_txn_id" not in await inv.db.payments.find_one({"id": r["id"]})
        s1 = await inv.db.invoices.find_one({"id": "S1"})
        assert s1["status"] == "paid" and s1["amount_due"] == 0
    run(go())


def test_link_from_suspense_removes_the_parking_entry(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_one({"id": "S1", "company_id": "C1", "invoice_no": "INV-1", "client_name": "Shah", "invoice_type": "tax_invoice",
                                          "status": "sent", "invoice_date": "2026-12-01", "total_taxable": 10000, "total_gst": 1800,
                                          "grand_total": 11800, "amount_paid": 0, "amount_due": 11800})
        r = await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", amount=11800, payment_date="2026-12-05", payment_mode="neft"), USER)
        await inv.db.bank_transactions.insert_one({"id": "T1", "company_id": "C1", "bank_account_id": "B1", "date": "2026-12-06",
                                                   "description": "NEFT SHAH", "debit": 0.0, "credit": 11800.0})
        sus = await inv.db.chart_of_accounts.find_one({"company_id": "C1", "code": "9998"})
        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="suspense", matched_id=sus["id"], matched_label="Suspense"), USER)
        b = await _balances(inv.db)
        assert b["1010"] == 11800 * 2 and b["9998"] == -11800            # Bank is double counted while parked
        # a receipt that does not fit the amount is refused
        with pytest.raises(HTTPException):
            await ba.link_bank_line_to_receipt("T1", ba.LinkReceiptInput(payment_id="nope"), USER)
        await ba.link_bank_line_to_receipt("T1", ba.LinkReceiptInput(payment_id=r["id"]), USER)
        b = await _balances(inv.db)
        assert b["1010"] == 11800 and b.get("9998", 0) == 0               # one Bank entry, Suspense cleared
        assert round(sum(b.values()), 2) == 0
    run(go())
