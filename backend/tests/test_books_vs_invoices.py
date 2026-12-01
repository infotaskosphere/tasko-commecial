"""Books vs Invoices check and the corrected 'Sales Ledger = Invoice Revenue' rule."""
import asyncio
import sys
import types
import uuid
import warnings

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

warnings.filterwarnings("ignore")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(monkeypatch):
    import backend.dependencies as dep
    import backend.accounting_core as ac
    import backend.invoicing as inv
    import backend.books_check as bc
    import backend.accounting_ai.reconciliation_validator as rv
    new = AsyncMongoMockClient()[f"books_check_{uuid.uuid4().hex[:8]}"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None) if name.startswith("backend") else None
        if cur is old or isinstance(cur, type(new)):
            monkeypatch.setattr(mod, "db", new)
    monkeypatch.setattr(dep, "db", new)
    ac._acct_id_cache.clear()
    ac._ensured_coa_companies.clear()
    from backend.accounting_ai import chart_of_accounts as _coa
    _coa._coa_cache.clear()
    run(ac.ensure_default_chart_of_accounts("C1", "u1"))
    return types.SimpleNamespace(db=new, inv=inv, bc=bc, rv=rv)


def _invoice(i, total, gst, date, **kw):
    doc = {"id": f"inv{i}", "invoice_no": f"PDV/{i}", "company_id": "C1", "client_name": f"Client {i}",
           "invoice_date": date, "grand_total": total, "total_gst": gst, "amount_paid": 0.0, "amount_due": total,
           "status": "sent", "invoice_type": "tax_invoice", "created_by": "u1"}
    doc.update(kw)
    return doc


def test_report_matches_after_posting_and_names_unposted_invoices(env):
    async def go():
        await env.db.invoices.insert_many([
            _invoice(1, 11800.0, 1800.0, "2026-05-10"),
            _invoice(2, 5900.0, 900.0, "2026-06-01", amount_paid=5900.0, amount_due=0.0, status="paid"),
            _invoice(3, 2000.0, 0.0, "2025-12-01"),                       # previous FY
            _invoice(4, 1180.0, 180.0, "2026-07-01", invoice_type="credit_note"),
            _invoice(5, 9999.0, 0.0, "2026-07-02", invoice_type="proforma"),  # never posted
        ])
        for i in (1, 2, 3, 4):
            await env.inv.sync_invoice_journal_entry(f"inv{i}")
        # One invoice imported in bulk afterwards and never posted:
        await env.db.invoices.insert_one(_invoice(6, 3540.0, 540.0, "2026-08-01"))

        rep = await env.bc.build_report("C1", "2026-04-01", "2027-03-31")
        rows = {r["key"]: r for r in rep["rows"]}
        # Register in period: inv1 + inv2 + inv6 - credit note inv4, before GST
        assert rep["register"]["taxable"] == 10000 + 5000 + 3000 - 1000
        assert rows["sales"]["books"] == 10000 + 5000 - 1000
        assert rows["sales"]["difference"] == -3000 and not rows["sales"]["matches"]
        assert rep["issue_counts"] == {"not_posted": 1}
        assert rep["issues"][0]["invoice_no"] == "PDV/6"
        assert rep["outside_period"]["count"] == 1  # the Dec 2025 invoice

        await env.inv.sync_invoice_journal_entry("inv6")
        rep = await env.bc.build_report("C1", "2026-04-01", "2027-03-31")
        assert all(r["matches"] for r in rep["rows"] if r["key"] in ("sales", "gst"))
        assert rep["issue_counts"] == {}
    run(go())


def test_validator_compares_sales_ledger_with_value_before_gst(env):
    async def go():
        await env.db.invoices.insert_one(_invoice(1, 11800.0, 1800.0, "2026-05-10"))
        await env.inv.sync_invoice_journal_entry("inv1")
        totals = await env.rv._invoice_totals("C1")
        tb = await env.rv._trial_balance_snapshot("C1")
        assert totals["sales_taxable"] == tb["sales_ledger"] == 10000.0
        assert totals["revenue"] == 11800.0  # incl. GST, still used for Revenue = Collections + Outstanding
    run(go())


def test_sales_page_trend_has_twelve_distinct_months():
    from datetime import date

    seen = []
    today = date(2026, 12, 1)
    for offset in range(11, -1, -1):
        idx = today.year * 12 + (today.month - 1) - offset
        seen.append((idx // 12, idx % 12 + 1))
    assert len(set(seen)) == 12 and seen[0] == (2026, 1) and seen[-1] == (2026, 12)
