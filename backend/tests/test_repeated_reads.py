"""Five lists used to ask the database once per row. They now ask once per list; these pin the figures."""
import asyncio
import types
import uuid

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

ADMIN = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a",
                              commercial_customer_id=None, license_id=None, full_name="Admin")


class Counting:
    """The database, noting each read as (collection, method)."""

    def __init__(self, db):
        self._db, self.reads = db, []

    def __getattr__(self, name):
        collection, reads = getattr(self._db, name), self.reads

        class Collection:
            def __getattr__(self, method):
                if method in ("find", "find_one", "count_documents", "aggregate"):
                    reads.append((name, method))
                return getattr(collection, method)

        return Collection()


@pytest.fixture
def data(monkeypatch):
    raw = AsyncMongoMockClient()[f"reads_{uuid.uuid4().hex[:8]}"]
    counting = Counting(raw)

    def use(module):
        monkeypatch.setattr(module, "db", counting)
        return module

    return types.SimpleNamespace(raw=raw, reads=counting.reads, use=use, patch=monkeypatch)


def run(coro):
    return asyncio.run(coro)


def test_bank_accounts(data):
    import backend.bank_accounts as ba
    data.use(ba)

    async def seed():
        for i, opening in enumerate((100.0, 50.0, 7.5)):
            await data.raw.bank_accounts.insert_one({"id": f"b{i}", "company_id": "C1", "opening_balance": opening,
                                                     "created_at": f"2026-04-0{3 - i}"})
        await data.raw.bank_transactions.insert_many([
            # b0: the last row of the latest date carries the balance, by the statement's own order
            {"bank_account_id": "b0", "date": "2026-05-01", "stmt_seq": 9, "credit": 10, "balance_after": 110},
            {"bank_account_id": "b0", "date": "2026-05-02", "stmt_seq": 2, "debit": 5, "balance_after": 105},
            {"bank_account_id": "b0", "date": "2026-05-02", "stmt_seq": 1, "credit": 0, "balance_after": 999},
            # b1: no running balance anywhere, so opening + in - out
            {"bank_account_id": "b1", "date": "2026-05-01", "credit": 20.25, "debit": None},
            {"bank_account_id": "b1", "date": "2026-05-03", "debit": 0.25, "balance_after": None},
        ])

    run(seed())
    got = run(ba.list_bank_accounts(company_id="C1", current_user=ADMIN))
    assert [(a["id"], a["current_balance"], a["transaction_count"]) for a in got] == [
        ("b0", 105, 3), ("b1", 70.0, 2), ("b2", 7.5, 0)]
    assert data.reads.count(("bank_transactions", "find")) == 1


def test_yearly_summary(data):
    import backend.accounting_extended as ae
    data.use(ae)

    class Today(ae.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 30)

    data.patch.setattr(ae, "date", Today)

    def line(account, day, debit=0, credit=0, company="C1"):
        return {"company_id": company, "account_id": account, "entry_date": day, "debit": debit, "credit": credit}

    async def seed():
        await data.raw.chart_of_accounts.insert_many([
            {"company_id": "C1", "id": "inc", "type": "income"}, {"company_id": "C1", "id": "exp", "type": "expense"},
            {"company_id": "C1", "id": "bank", "type": "asset"}])
        await data.raw.journal_lines.insert_many([
            line("inc", "2026-04-01", credit=1000), line("inc", "2027-03-31", debit=100),
            line("exp", "2026-06-15", debit=300), line("bank", "2026-06-15", debit=999),
            line("inc", "2026-03-31", credit=500), line("exp", "2025-04-01", debit=80),
            line("inc", "2025-03-31", credit=7), line("inc", "2026-05-01", credit=4, company="C2")])

    run(seed())
    got = run(ae.yearly_summary(company_id="C1", years=2, current_user=ADMIN))["years"]
    assert [(y["fy"], y["total_income"], y["total_expense"], y["net_profit"]) for y in got] == [
        ("2025-26", 500, 80, 420), ("2026-27", 900, 300, 600)]
    assert data.reads.count(("journal_lines", "find")) == 1
    assert run(ae.yearly_summary(company_id="C1", years=0, current_user=ADMIN)) == {"years": []}


def test_trademark_agents(data):
    import backend.trademark_portfolio as tm
    data.use(tm)

    async def seed():
        await data.raw.tm_agents.insert_many([{"agent_code": c, "created_at": i} for i, c in enumerate(("A1", "B2", "C3"))])
        await data.raw.trademark_sphere.insert_many([
            {"agent_codes": ["A1", "B2"]}, {"agent_codes": ["A1", "A1"]}, {"agent_codes": "B2"}, {"agent_codes": []}])

    run(seed())
    got = run(tm.list_agents(user=ADMIN))
    assert [(a["agent_code"], a["applications"]) for a in got] == [("A1", 2), ("B2", 2), ("C3", 0)]
    assert data.reads.count(("trademark_sphere", "find")) == 1
    assert ("trademark_sphere", "count_documents") not in data.reads


def test_gst_annual_batches(data):
    import backend.gst_annual.bulk as bulk
    data.use(bulk)

    async def seed():
        await data.raw.gst_annual_batches.insert_many([
            {"id": "x", "created_at": 2, "return_ids": ["r1", "r2", "r3", "gone"]},
            {"id": "y", "created_at": 1, "return_ids": ["r3"]}, {"id": "z", "created_at": 0}])
        await data.raw.gst_annual_returns.insert_many([
            {"id": "r1", "status": "Filed", "snapshot": {"risk_level": "High"}},
            {"id": "r2", "status": "Draft", "snapshot": {"risk_level": "Low"}},
            {"id": "r3", "status": "Filed", "snapshot": {}}])

    run(seed())
    got = run(bulk.list_batches(current_user=ADMIN))
    assert [(b["id"], b["count"], b["filed"], b["computed"], b["high_risk"]) for b in got] == [
        ("x", 3, 2, 2, 1), ("y", 1, 1, 0, 0), ("z", 0, 0, 0, 0)]
    assert data.reads.count(("gst_annual_returns", "find")) == 1


def test_databridge_history(data):
    import backend.accounting_lock as lock
    import backend.databridge as dbr
    import backend.databridge_finix as finix
    data.use(dbr)
    data.use(finix)
    asked = []

    async def locked_through(company):
        asked.append(company)
        return lock._coerce_date("2026-04-30") if company == "F2" else None

    async def allow(*a, **k):
        return None

    data.patch.setattr(lock, "active_lock_through", locked_through)
    data.patch.setattr(dbr, "require_use", lambda user: None)
    data.patch.setattr(dbr, "get_client", allow)

    def batch(i, ids, company="F1", target="finix", status="active"):
        return {"id": i, "client_id": "K", "created_at": i, "target": target, "status": status,
                "entry_ids": ids, "finix_company_id": company, "source_ids": ["s"]}

    async def seed():
        await data.raw.databridge_batches.insert_many([
            batch("1", ["e1"]), batch("2", ["e2", "missing"]), batch("3", ["e3"]), batch("4", ["e4"]),
            batch("5", ["e1"], company="F2"), batch("6", []), batch("7", ["e1"], status="undone"),
            batch("8", ["e1"], target="tally")])
        await data.raw.journal_entries.insert_many([
            {"id": "e1", "entry_date": "2026-04-10"}, {"id": "e2", "entry_date": "2026-05-10"},
            {"id": "e3", "has_adjustment_history": True}, {"id": "e4", "reversed": True}])

    run(seed())
    got = run(dbr.list_batches(client_id="K", page=1, page_size=30, current_user=ADMIN))
    why = {r["id"]: r.get("undo_blocked", "not asked") for r in got["batches"]}
    assert why["1"] is None
    assert "removed" in why["2"] and "Adjustment Note" in why["3"] and "reversed" in why["4"]
    assert why["5"] == "Books are locked through 30-04-2026, and this batch has entries on or before that date."
    assert why["6"] == "This batch has nothing posted in Finix."
    assert why["7"] == why["8"] == "not asked"
    assert all("entry_ids" not in r and "source_ids" not in r for r in got["batches"])
    assert data.reads.count(("journal_entries", "find")) == 1 and sorted(asked) == ["F1", "F2"]
