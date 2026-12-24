"""Referred By / Auditor filters and the full-tracker workbook."""
import asyncio

import pytest
from mongomock_motor import AsyncMongoMockClient

from backend import compliance_exchange as cx
from backend.models import ClientCreate


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def stores(monkeypatch):
    client = AsyncMongoMockClient()
    old, new = client["old"], client["new"]
    monkeypatch.setattr(cx, "db", old)

    async def seed():
        await old.users.insert_one({"id": "u1", "full_name": "Divya"})
        await old.clients.insert_one({"id": "c1", "company_name": "Alpha Pvt Ltd", "referred_by": "Ravi", "auditor": "CA Shah"})
        await old.clients.insert_one({"id": "c2", "company_name": "Beta Pvt Ltd"})
        await old.compliance_masters.insert_one({"id": "m1", "name": "AOC-4", "category": "ROC", "fy_year": "2025-26", "frequency": "annual"})
        for i, cid, name in (("a1", "c1", "Alpha Pvt Ltd"), ("a2", "c2", "Beta Pvt Ltd")):
            await old.compliance_assignments.insert_one({
                "id": i, "compliance_id": "m1", "client_id": cid, "client_name": name, "status": "filed", "assigned_to": "u1",
                "govt_fees_amount": 300.0, "govt_fees_srn": "AC1", "reimbursed": False, "applicability": True,
                "monthly_statuses": {"2026-01": "filed"}, "fee_history": [{"by": "Divya", "amount": 300}],
                "updated_at": "2026-12-01T00:00:00+00:00"})
        await old.compliance_comments.insert_one({"id": "k1", "compliance_id": "m1", "client_id": "c1", "text": "=done", "author_id": "u1"})
        await old.standalone_govt_fees.insert_one({"id": "f1", "client_id": "c1", "title": "Stamp", "category": "ROC", "amount": 50.0})

    run(seed())
    return old, new


def test_client_form_keeps_the_auditor():
    assert ClientCreate(company_name="Alpha", client_type="llp", auditor="CA Shah").auditor == "CA Shah"


def test_filters_and_search(stores):
    async def ids(**kw):
        query = {}
        options = await cx.filter_by_party("m1", query, kw.get("search"), kw.get("ref"), kw.get("aud"))
        return query.get("id", {}).get("$in"), options

    assert run(ids()) == (None, {"referred_by": ["Ravi"], "auditor": ["CA Shah"]})
    assert run(ids(ref="ravi"))[0] == ["a1"]
    assert run(ids(aud="CA Shah"))[0] == ["a1"]
    assert run(ids(search="shah"))[0] == ["a1"]
    assert run(ids(search="beta"))[0] == ["a2"]
    assert run(ids(search="beta", ref="Ravi"))[0] == []


def test_export_then_import_into_a_new_office(stores, monkeypatch):
    old, new = stores
    content = cx.build_workbook(run(cx.collect(None, None)))
    monkeypatch.setattr(cx, "db", new)

    async def seed_new():
        await new.users.insert_one({"id": "n1", "full_name": "Divya"})
        await new.clients.insert_one({"id": "x1", "company_name": "alpha pvt ltd", "referred_by": "Someone else"})

    run(seed_new())
    result = run(cx.load(cx.read_workbook(content), "n1", None))
    assert (result["compliances_added"], result["clients_added"], result["comments_added"], result["fees_added"]) == (1, 2, 1, 1)
    assert result["clients_not_in_db"] == ["Beta Pvt Ltd"]

    async def check():
        a = await new.compliance_assignments.find_one({"id": "a1"})
        assert (a["client_id"], a["assigned_to"], a["status"], a["govt_fees_amount"]) == ("x1", "n1", "filed", 300)
        assert a["monthly_statuses"] == {"2026-01": "filed"} and a["fee_history"][0]["by"] == "Divya"
        assert a["reimbursed"] is False and a["applicability"] is True
        client = await new.clients.find_one({"id": "x1"})
        assert (client["referred_by"], client["auditor"]) == ("Someone else", "CA Shah")  # only the blank one is filled
        assert (await new.compliance_comments.find_one({"id": "k1"}))["text"] == "=done"
        # a change made here after the export survives importing the same file again
        await new.compliance_assignments.update_one({"id": "a1"}, {"$set": {"status": "na", "updated_at": "2026-12-20T00:00:00+00:00"}})

    run(check())
    again = run(cx.load(cx.read_workbook(content), "n1", None))
    assert again["clients_added"] == 0 and again["clients_kept"] == 1 and again["comments_added"] == 0
    assert run(new.compliance_assignments.count_documents({})) == 2
    assert run(new.compliance_assignments.find_one({"id": "a1"}))["status"] == "na"


def test_a_user_only_exports_and_imports_their_categories(stores, monkeypatch):
    old, new = stores
    assert run(cx.collect(None, ["GST"]))["Clients"] == []
    content = cx.build_workbook(run(cx.collect(None, None)))
    monkeypatch.setattr(cx, "db", new)
    result = run(cx.load(cx.read_workbook(content), "n1", ["GST"]))
    assert result["compliances_added"] == 0 and result["clients_added"] == 0 and result["fees_added"] == 0
