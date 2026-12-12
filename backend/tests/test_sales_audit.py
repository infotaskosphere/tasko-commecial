"""Sales audit: the Sales page total and Accounting Reports income are lined up step by step."""
import asyncio
import types

from backend.tests.test_tds_shortfall import inv, _chart, USER  # noqa: F401


def run(coro):
    return asyncio.run(coro)


def _invoice(i, no, taxable, gst, **kw):
    d = {"id": i, "company_id": "C1", "invoice_no": no, "client_name": "Client " + no, "invoice_type": "tax_invoice", "status": "sent",
         "invoice_date": "2026-12-01", "total_taxable": taxable, "total_gst": gst, "grand_total": taxable + gst, "amount_paid": 0, "amount_due": taxable + gst}
    d.update(kw)
    return d


def test_waterfall_explains_the_difference(inv):
    import backend.sales_audit as sa

    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_many([
            _invoice("I1", "INV-1", 10000, 1800), _invoice("I2", "INV-2", 20000, 3600),
            _invoice("CN1", "CN-1", 1000, 180, invoice_type="credit_note"),
            _invoice("X1", "INV-X", 5000, 900, status="cancelled"),
            _invoice("P1", "PRO-1", 7000, 1260, invoice_type="proforma")])
        for i in ("I1", "I2", "CN1", "X1", "P1"):
            await inv.m.sync_invoice_journal_entry(i)
        a = await sa.build_sales_audit("C1", "2026-04-01", "2027-03-31")
        step = {s["key"]: s["amount"] for s in a["steps"]}
        assert step["sales_page"] == 35400.0                      # 11,800 + 23,600, GST included, credit note ignored
        assert step["gst"] == -5400.0 and step["credit_notes"] == -1000.0
        assert step["expected"] == 29000.0 and step["books_sales"] == 29000.0
        assert a["clean"] and a["findings"] == []
        assert a["counts"] == {"regular": 2, "credit_note": 1, "cancelled": 1, "quotation": 1}

        # an invoice edited after posting, one never posted, one posted twice, one whose invoice was deleted
        await inv.db.invoices.update_one({"id": "I1"}, {"$set": {"grand_total": 14160.0, "total_gst": 2160.0}})
        await inv.db.invoices.insert_one(_invoice("I3", "INV-3", 4000, 720))
        dup = await inv.db.journal_entries.find_one({"source": "sale", "source_id": "I2"})
        lines = await inv.db.journal_lines.find({"entry_id": dup["id"]}).to_list(10)
        new = dict(dup); new["id"] = "DUP"; new.pop("_id", None)
        await inv.db.journal_entries.insert_one(new)
        for l in lines:
            l = dict(l); l.pop("_id", None); l["id"] = "L" + l["id"]; l["entry_id"] = "DUP"
            await inv.db.journal_lines.insert_one(l)
        await inv.m.sync_invoice_journal_entry("CN1")
        a = await sa.build_sales_audit("C1", "2026-04-01", "2027-03-31")
        reasons = {f["invoice_no"]: f["reason"] for f in a["findings"]}
        assert reasons["INV-1"] == "amount_differs" and reasons["INV-3"] == "not_in_books" and reasons["INV-2"] == "posted_twice"
        step = {s["key"]: s["amount"] for s in a["steps"]}
        # the waterfall still closes: expected + posting differences = what the books hold
        assert abs(step["expected"] + step["posting"] + step["period"] - step["books_sales"]) < 0.01
        assert not a["clean"]
    run(go())


def test_leftover_reversal_is_shown_and_removed(inv, monkeypatch):
    import backend.sales_audit as sa
    import backend.accounting_core as ac
    monkeypatch.setattr(ac, "require_finix_action", lambda *a, **k: None)

    async def go():
        await _chart(inv)
        await inv.db.invoices.insert_one(_invoice("I1", "INV-1", 10000, 1800))
        await inv.m.sync_invoice_journal_entry("I1")
        sales = await inv.db.chart_of_accounts.find_one({"company_id": "C1", "code": "4000"})
        bank = await inv.db.chart_of_accounts.find_one({"company_id": "C1", "code": "1010"})
        # a reversal whose original entry was deleted: Dr Sales / Cr Bank for 2,000
        await inv.db.journal_entries.insert_one({"id": "R1", "company_id": "C1", "entry_date": "2026-12-03", "narration": "Reversal of GONE", "source": "reversal",
                                                 "source_id": "GONE", "total_debit": 2000.0, "total_credit": 2000.0})
        await inv.db.journal_lines.insert_many([
            {"id": "RL1", "entry_id": "R1", "company_id": "C1", "account_id": sales["id"], "account_name": "Sales", "debit": 2000.0, "credit": 0.0, "entry_date": "2026-12-03"},
            {"id": "RL2", "entry_id": "R1", "company_id": "C1", "account_id": bank["id"], "account_name": "Bank", "debit": 0.0, "credit": 2000.0, "entry_date": "2026-12-03"}])
        a = await sa.build_sales_audit("C1", "2026-04-01", "2027-03-31")
        step = {s["key"]: s["amount"] for s in a["steps"]}
        assert a["leftover_count"] == 1 and a["leftover_total"] == -2000.0 and not a["clean"]
        assert step["leftover"] == -2000.0 and step["books_sales"] == 8000.0         # the Sales line the P&L shows
        assert step["total_income"] == 8000.0 and step["other_income"] == 0.0          # nothing is counted twice

        res = await ac.remove_leftover_reversals(ac.RemoveLeftoverInput(company_id="C1", date_from="2026-04-01", date_to="2027-03-31"), USER)
        assert res["removed"] == 1 and res["removed_total"] == -2000.0 and res["refused"] == []
        assert await inv.db.journal_entries.count_documents({"id": "R1"}) == 0
        a = await sa.build_sales_audit("C1", "2026-04-01", "2027-03-31")
        assert a["leftover_count"] == 0 and a["clean"]
        assert {s["key"]: s["amount"] for s in a["steps"]}["books_sales"] == 10000.0
    run(go())
