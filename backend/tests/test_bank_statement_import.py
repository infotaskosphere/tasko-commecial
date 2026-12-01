"""Statement import end to end: running-balance summary, opening/closing balance, overlapping
re-uploads, and money never counted twice for invoices that were 'paid' on paper (imports)."""
import asyncio
import io
import sys
import types
import uuid
import warnings

import pytest
from starlette.datastructures import Headers, UploadFile

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

warnings.filterwarnings("ignore")
ADMIN = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a",
                              commercial_customer_id=None, license_id=None, full_name="Admin")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(monkeypatch):
    import backend.dependencies as dep
    import backend.accounting_core as ac
    import backend.invoicing as inv
    import backend.bank_accounts as ba
    new = AsyncMongoMockClient()[f"bank_import_{uuid.uuid4().hex[:8]}"]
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
    monkeypatch.setattr(ba, "require_finix_action", lambda *a, **k: None)

    async def _no_audit(*a, **k):
        return None

    monkeypatch.setattr(ba, "_log_recon_audit", _no_audit)
    run(ac.ensure_default_chart_of_accounts("C1", "u1"))
    run(new.bank_accounts.insert_one({"id": "ba1", "company_id": "C1", "bank_name": "HDFC", "opening_balance": 0.0,
                                      "created_at": "2026-04-01T00:00:00+00:00"}))
    return types.SimpleNamespace(db=new, inv=inv, ba=ba, ac=ac)


def _upload(text: str, name="stmt.csv"):
    return UploadFile(io.BytesIO(text.encode()), filename=name, headers=Headers({"content-type": "text/csv"}))


STATEMENT = (
    "Date,Narration,Chq./Ref.No.,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
    "10/05/26,NEFT CR-SHIVAM SALES AGENCY-INV PDV/1,N1001,,11800.00,61800.00\n"
    "11/05/26,BANK CHARGES,,500.00,,61300.00\n"
)


async def _bank_gl(env) -> float:
    ids = [a["id"] for a in await env.db.chart_of_accounts.find({"company_id": "C1", "code": "1010"}).to_list(10)]
    lines = await env.db.journal_lines.find({"account_id": {"$in": ids}}).to_list(None)
    return round(sum(l["debit"] - l["credit"] for l in lines), 2)


def _paid_on_paper_invoice():
    return {"id": "inv1", "invoice_no": "PDV/1", "company_id": "C1", "client_name": "SHIVAM SALES AGENCY",
            "invoice_date": "2026-05-05", "grand_total": 11800.0, "total_gst": 1800.0, "amount_paid": 11800.0,
            "amount_due": 0.0, "status": "paid", "invoice_type": "tax_invoice", "created_by": "u1"}


def test_bank_receipt_settles_imported_paid_invoice_instead_of_counting_twice(env):
    async def go():
        await env.db.invoices.insert_one(_paid_on_paper_invoice())
        await env.inv._reconcile_and_sync_all_sales_and_payments_impl("C1")  # creates the system receipt
        assert await env.db.payments.count_documents({"invoice_id": "inv1", "auto_generated": True}) == 1
        assert await _bank_gl(env) == 11800.0

        out = await env.ba.upload_statement("ba1", file=_upload(STATEMENT), auto_match=True, password=None, current_user=ADMIN)
        assert out["success"] and out["transactions_saved"] == 2
        assert out["statement"]["opening_balance"] == 50000.0 and out["statement"]["closing_balance"] == 61300.0
        assert out["statement"]["check"]["ok"]

        receipt = await env.db.bank_transactions.find_one({"credit": 11800.0})
        assert receipt["matched_type"] == "sale" and receipt["matched_id"] == "inv1"
        assert await env.db.payments.count_documents({"invoice_id": "inv1", "auto_generated": True}) == 0
        # Bank in the books: the receipt once, less the charges (parked in Suspense)
        assert await _bank_gl(env) == 11800.0 - 500.0
        # The clean-up must not put the system receipt back
        await env.inv._reconcile_and_sync_all_sales_and_payments_impl("C1")
        assert await _bank_gl(env) == 11300.0

        acct = await env.db.bank_accounts.find_one({"id": "ba1"})
        assert acct["opening_balance"] == 50000.0 and acct["last_statement"]["closing_balance"] == 61300.0
    run(go())


def test_overlapping_reupload_skips_only_true_duplicates_and_closing_is_last_row(env):
    async def go():
        await env.ba.upload_statement("ba1", file=_upload(STATEMENT), auto_match=False, password=None, current_user=ADMIN)
        second = STATEMENT + (
            "11/05/26,UPI DR-TEA STALL,N1001,20.00,,61280.00\n"     # same reference as an old row: still new
            "12/05/26,NEFT CR-CLIENT Z,N2002,,720.00,62000.00\n"
        )
        out = await env.ba.upload_statement("ba1", file=_upload(second), auto_match=False, password=None, current_user=ADMIN)
        assert out["duplicates_skipped"] == 2 and out["transactions_saved"] == 2
        accounts = await env.ba.list_bank_accounts(company_id="C1", current_user=ADMIN)
        assert accounts[0]["current_balance"] == 62000.0
        assert accounts[0]["transaction_count"] == 4
    run(go())


def test_gap_between_statements_is_reported(env):
    async def go():
        await env.ba.upload_statement("ba1", file=_upload(STATEMENT), auto_match=False, password=None, current_user=ADMIN)
        later = ("Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
                 "01/07/26,NEFT CR,,1000.00,70000.00\n")          # opens at 69,000, not 61,300
        out = await env.ba.upload_statement("ba1", file=_upload(later), auto_match=False, password=None, current_user=ADMIN)
        assert any("may be missing" in w for w in out["warnings"])
    run(go())


def test_rematch_moves_old_suspense_line_to_the_invoice(env):
    async def go():
        await env.db.invoices.insert_one(_paid_on_paper_invoice())
        await env.inv._reconcile_and_sync_all_sales_and_payments_impl("C1")
        # As the old import did: the receipt line parked in Suspense.
        txn = {"id": "t1", "bank_account_id": "ba1", "company_id": "C1", "date": "2026-05-10",
               "description": "NEFT CR-SHIVAM SALES AGENCY", "reference": "N1001", "debit": 0.0, "credit": 11800.0,
               "balance_after": 61800.0, "stmt_seq": 1}
        sid = await env.ac.get_default_account_id("C1", "9998")
        txn["journal_entry_id"] = await env.ba._auto_post_for_match("C1", txn, {"type": "suspense", "id": sid, "label": "Unclassified"}, "u1")
        txn.update({"matched_type": "suspense", "matched_id": sid, "matched_label": "Unclassified", "auto_suspensed": True})
        await env.db.bank_transactions.insert_one(dict(txn))
        assert await _bank_gl(env) == 23600.0  # counted twice

        out = await env.ba.rematch_parked_lines("ba1", current_user=ADMIN)
        assert out["settled"] == 1
        assert await _bank_gl(env) == 11800.0
        t = await env.db.bank_transactions.find_one({"id": "t1"})
        assert t["matched_type"] == "sale" and t["matched_id"] == "inv1"
    run(go())
