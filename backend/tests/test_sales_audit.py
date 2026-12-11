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
