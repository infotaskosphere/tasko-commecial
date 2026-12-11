"""A short payment that fits a TDS rate: detection, the confirmed split on sales and purchase, and its ledger entries."""
import asyncio
import sys
import types
import warnings

import pytest
from fastapi import HTTPException

from backend import tds_shortfall as sf

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a")


def run(coro):
    return asyncio.run(coro)


def test_detect_matches_rate_on_taxable_value():
    r = sf.detect(40000, 47200, 43200, "2026-12-11")           # 4,000 short = 10% of taxable
    assert r["shortfall"] == 4000
    secs = {(m["section"], m["rate"]) for m in r["matches"]}
    assert ("194J", 10.0) in secs and ("194I", 10.0) in secs
    two = sf.detect(20000, 23600, 23200, "2026-12-11")         # 400 short = 2%
    assert {"194C", "194J", "194I", "194H"} <= {m["section"] for m in two["matches"]}
    assert sf.detect(20000, 23600, 23200, "2026-12-11")["matches"][0]["gap"] == 0
    assert sf.detect(40000, 47200, 43199.2, "2026-12-11")["matches"], "TDS rounded to the rupee still matches"


def test_detect_leaves_ordinary_part_payments_alone():
    assert sf.detect(40000, 47200, 40000, "2026-12-11")["matches"] == []      # 7,200 short is not a TDS rate
    assert sf.detect(40000, 47200, 47200, "2026-12-11")["matches"] == []      # paid in full
    assert sf.detect(40000, 47200, 47400, "2026-12-11")["matches"] == []      # overpaid
    assert sf.detect(0, 47200, 43200, "2026-12-11")["matches"] == []          # no taxable value known
    assert sf.detect(40000, 47200, 0, "2026-12-11")["matches"] == []          # nothing paid


def test_verify_rejects_what_does_not_hold():
    assert sf.verify(40000, 47200, 43200, 4000, "194J", "2026-12-11")["rate"] == 10.0
    for args in [(40000, 47200, 43200, 4000, "194Z"),        # unknown section
                 (40000, 47200, 43200, 3000, "194J"),        # amount does not close the bill
                 (40000, 47200, 40000, 7200, "194J"),        # closes the bill but is not a TDS rate
                 (40000, 47200, 43200, 0, "194J")]:
        with pytest.raises(ValueError):
            sf.verify(*args, "2026-12-11")


@pytest.fixture
def inv(monkeypatch):
    import backend.dependencies as dep
    import backend.invoicing as m
    new = AsyncMongoMockClient()["tds_sf_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):   # also modules loaded by an earlier test
            monkeypatch.setattr(mod, "db", new)
    monkeypatch.setattr(dep, "db", new)
    monkeypatch.setattr(m, "require_finix_action", lambda *a, **k: None)
    return types.SimpleNamespace(m=m, db=new)


async def _balances(db, company="C1"):
    codes = {a["id"]: a["code"] for a in await db.chart_of_accounts.find({"company_id": company}).to_list(500)}
    out = {}
    for l in await db.journal_lines.find({}).to_list(5000):
        c = codes.get(l["account_id"])
        out[c] = round(out.get(c, 0) + l["debit"] - l["credit"], 2)
    return out


async def _chart(inv):
    import backend.accounting_core as ac
    ac._acct_id_cache.clear()
    ac._ensured_coa_companies.clear()
    await ac.ensure_default_chart_of_accounts("C1", "u1")


def test_sales_receipt_with_tds(inv):
    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_one({
            "id": "S1", "company_id": "C1", "invoice_no": "INV-42", "client_name": "Shah & Co", "invoice_type": "tax_invoice",
            "status": "sent", "invoice_date": "2026-12-01", "total_taxable": 40000, "total_gst": 7200, "grand_total": 47200,
            "amount_paid": 0, "amount_due": 47200})
        chk = await inv.m.tds_shortfall_check(inv.m.TdsShortfallCheck(side="sale", invoice_id="S1", amount=43200,
                                                                     payment_date="2026-12-11"), USER)
        assert chk["shortfall"] == 4000 and chk["matches"] and chk["account"] == "TDS Receivable"
        # an amount that fits no rate is not offered as TDS
        none = await inv.m.tds_shortfall_check(inv.m.TdsShortfallCheck(side="sale", invoice_id="S1", amount=40000), USER)
        assert none["matches"] == []
        # received + TDS above what is due, or an unknown section, is refused and nothing is saved
        for bad in (dict(amount=43200, tds_section="194J", tds_amount=7200), dict(amount=40000, tds_section="194Z", tds_amount=3000)):
            with pytest.raises(HTTPException):
                await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", payment_date="2026-12-11", payment_mode="bank", **bad), USER)
        assert await inv.db.payments.count_documents({}) == 0
        # TDS typed on the receipt need not match a standard rate: 40,000 in bank + 3,000 TDS leaves 4,200 due
        part = await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", amount=40000, payment_date="2026-12-11",
                                                             payment_mode="bank", tds_section="194J", tds_amount=3000), USER)
        row = await inv.db.invoices.find_one({"id": "S1"})
        assert row["status"] == "partially_paid" and row["amount_due"] == 4200 and row["tds_received"] == 3000
        await inv.m.delete_payment(part["id"], USER)
        assert (await inv.db.invoices.find_one({"id": "S1"}))["tds_received"] == 0
        res = await inv.m.record_payment(inv.m.PaymentCreate(invoice_id="S1", amount=43200, payment_date="2026-12-11",
                                                            payment_mode="bank", tds_section="194J", tds_amount=4000), USER)
        assert res["tds_payment_id"]
        b = await _balances(inv.db)
        assert b["1010"] == 43200 and b["1250"] == 4000          # cash in the bank, TDS as a receivable
        assert b["1100"] == 0                                  # the invoice journal and both receipt legs clear the receivable
        assert round(sum(v for v in b.values()), 2) == 0            # every entry balances
        row = await inv.db.invoices.find_one({"id": "S1"})
        assert row["status"] == "paid" and row["amount_due"] == 0 and row["amount_paid"] == 47200
        # deleting the receipt removes the TDS entry with it and reopens the invoice
        await inv.m.delete_payment(res["id"], USER)
        assert await inv.db.payments.count_documents({}) == 0
        assert (await inv.db.invoices.find_one({"id": "S1"}))["amount_due"] == 47200
        b = await _balances(inv.db)
        assert b.get("1010", 0) == 0 and b.get("1250", 0) == 0 and b["1100"] == 47200       # bank and TDS reversed; the invoice stands
    run(go())


def test_purchase_payment_with_tds(inv):
    async def go():
        await _chart(inv)
        await inv.db.purchase_invoices.insert_one({
            "id": "P1", "company_id": "C1", "invoice_no": "AB/221", "supplier_name": "Raj Transport", "invoice_date": "2026-12-01",
            "status": "outstanding", "taxable_amount": 20000, "total_gst": 3600, "grand_total": 23600,
            "amount_paid": 0.0, "amount_due": 23600.0})
        chk = await inv.m.tds_shortfall_check(inv.m.TdsShortfallCheck(side="purchase", invoice_id="P1", amount=23200), USER)
        assert chk["shortfall"] == 400 and chk["account"] == "TDS Payable" and chk["matches"]
        with pytest.raises(HTTPException):
            await inv.m.update_purchase_invoice_status("P1", {"status": "paid", "amount": 23200, "tds_section": "194J", "tds_amount": 300,
                                                      "payment_date": "2026-12-11"}, USER)
        res = await inv.m.update_purchase_invoice_status("P1", {"status": "paid", "amount": 23200, "payment_mode": "bank",
                                                        "tds_section": "194C", "tds_amount": 400, "payment_date": "2026-12-11"}, USER)
        assert res["status"] == "paid" and res["amount_due"] == 0 and res["tds_payment_id"]
        b = await _balances(inv.db)
        assert b["2000"] == 23600 and b["1010"] == -23200 and b["2201"] == -400     # payable cleared, bank paid, TDS owed
        assert round(sum(v for v in b.values()), 2) == 0                              # every entry balances
        await inv.m.delete_purchase_payment(res["payment_id"], USER)
        assert await inv.db.purchase_payments.count_documents({}) == 0
        assert (await inv.db.purchase_invoices.find_one({"id": "P1"}))["amount_due"] == 23600
        assert all(abs(v) < 0.001 for v in (await _balances(inv.db)).values())
    run(go())


def test_bank_match_with_tds_sale_and_purchase_and_unmatch(inv, monkeypatch):
    import backend.bank_accounts as ba
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.purchase_invoices.insert_one({
            "id": "P1", "company_id": "C1", "invoice_no": "AB/221", "supplier_name": "Raj Transport", "invoice_date": "2026-12-01",
            "status": "outstanding", "taxable_amount": 20000, "total_gst": 3600, "grand_total": 23600, "amount_paid": 0.0, "amount_due": 23600.0})
        await inv.db.invoices.insert_one({
            "id": "S1", "company_id": "C1", "invoice_no": "INV-42", "client_name": "Shah & Co", "invoice_type": "tax_invoice",
            "status": "sent", "invoice_date": "2026-12-01", "total_taxable": 40000, "total_gst": 7200, "grand_total": 47200,
            "amount_paid": 0, "amount_due": 47200})
        await inv.db.bank_transactions.insert_many([
            {"id": "T1", "company_id": "C1", "date": "2026-12-11", "description": "NEFT RAJ TRANSPORT", "debit": 23200.0, "credit": 0.0},
            {"id": "T2", "company_id": "C1", "date": "2026-12-11", "description": "NEFT SHAH AND CO", "debit": 0.0, "credit": 43200.0}])
        # a split that is not a TDS rate is refused and leaves the line untouched
        with pytest.raises(HTTPException):
            await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="purchase", matched_id="P1", matched_label="Raj",
                                                                    tds_section="194J", tds_amount=300), USER)
        assert (await inv.db.bank_transactions.find_one({"id": "T1"})).get("matched_type") is None

        await ba.manual_match_transaction("T1", ManualMatchInput(matched_type="purchase", matched_id="P1", matched_label="Raj",
                                                                tds_section="194C", tds_amount=400), USER)
        await ba.manual_match_transaction("T2", ManualMatchInput(matched_type="sale", matched_id="S1", matched_label="Shah",
                                                                tds_section="194J", tds_amount=4000), USER)
        b = await _balances(inv.db)
        assert b["1010"] == 43200 - 23200                    # bank: in 43,200, out 23,200
        assert b["2201"] == -400 and b["1250"] == 4000       # TDS owed to government / TDS credit we claim
        assert b["2000"] == 23600                            # the supplier is cleared in full
        assert b["1100"] == -47200                           # receivable cleared for the full invoice (43,200 + 4,000 TDS)
        assert round(sum(b.values()), 2) == 0
        p = await inv.db.purchase_invoices.find_one({"id": "P1"})
        s = await inv.db.invoices.find_one({"id": "S1"})
        assert p["payment_status"] == "paid" and p["paid_amount"] == 23600
        assert s["status"] == "paid" and s["amount_paid"] == 47200 and s["amount_due"] == 0
        # unmatching puts everything back
        await ba.unmatch_transaction("T1", ba.UnmatchInput(), USER)
        await ba.unmatch_transaction("T2", ba.UnmatchInput(), USER)
        b = await _balances(inv.db)
        assert abs(b.get("1010", 0) + b.get("2201", 0) + b.get("1250", 0)) < 0.001 and b.get("1010", 0) == 0
        assert (await inv.db.invoices.find_one({"id": "S1"}))["amount_due"] == 47200
        assert (await inv.db.bank_transactions.find_one({"id": "T2"}))["tds_amount"] == 0
    run(go())
