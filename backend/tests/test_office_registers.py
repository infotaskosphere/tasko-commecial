"""Staff filed under another company of the firm see the firm's registers; books stay per company."""
import pytest

from backend import tenant_runtime as tr
from backend.commercial_licensee_admin import get_tenant_user_permissions


@pytest.mark.asyncio
async def test_registers_cover_the_firm_and_nothing_else_does():
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["office"]
    rows = [{"id": "1", "company_id": "main"}, {"id": "2", "company_id": "second"}, {"id": "3", "company_id": "stranger"}]
    for name in ("dsc_register", "invoices"):
        await raw[name].insert_many([dict(r) for r in rows])
    dsc = tr.TenantAwareCollection(raw.dsc_register, "dsc_register")
    books = tr.TenantAwareCollection(raw.invoices, "invoices")
    company = tr.set_authenticated_company("second")
    office = tr.set_office_company_ids({"main", "second"})
    try:
        assert {r["id"] for r in await dsc.find({}).to_list(10)} == {"1", "2"}
        assert await dsc.count_documents({}) == 2
        assert [r["id"] for r in await books.find({}).to_list(10)] == ["2"]
        await dsc.update_one({"id": "1"}, {"$set": {"holder_name": "x"}})
        assert (await raw.dsc_register.find_one({"id": "1"}))["company_id"] == "main"  # not moved
        await dsc.delete_many({})  # a broad delete never reaches the other company
        assert {r["id"] async for r in raw.dsc_register.find({})} == {"1", "3"}
    finally:
        tr.reset_office_company_ids(office)
        tr._current_company.reset(company)


def test_switches_the_admin_ticked_are_kept():
    licence = {"id": "l", "modules": ["taskosphere", "records"], "selected_features": {}}
    stored = {"can_view_all_tasks": True, "can_edit_dsc": True, "can_assign_tasks": True,
              "can_delete_data": False, "can_access_finix": True}
    out = get_tenant_user_permissions(None, licence, "staff", stored)
    assert out["can_view_all_tasks"] and out["can_edit_dsc"] and out["can_assign_tasks"]
    assert out["can_delete_data"] is False
    assert out["can_access_finix"] is False  # not licensed: still capped


@pytest.mark.asyncio
async def test_team_activity_shows_the_computers_of_every_company_of_the_firm(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    from types import SimpleNamespace

    from backend import desktop_agent

    raw = mongomock_motor.AsyncMongoMockClient()["agents"]
    await raw.users.insert_one({"id": "u1"})
    await raw.desktop_agents.insert_many([{"agent_id": a, "company_id": c, "user_id": "u1"}
                                          for a, c in (("a", "main"), ("b", "second"), ("c", "stranger"))])
    agents = tr.TenantAwareCollection(raw.desktop_agents, "desktop_agents")
    monkeypatch.setattr(desktop_agent, "db", SimpleNamespace(users=raw.users))
    monkeypatch.setattr(desktop_agent, "is_platform_owner", lambda user: False)
    monkeypatch.setattr(desktop_agent, "_scope_user_query", lambda q: q)
    company = tr.set_authenticated_company("main")
    office = tr.set_office_company_ids({"main", "second"})
    try:
        query = await desktop_agent._desktop_scope_query(SimpleNamespace(company_id="main", id="u1"))
        assert {r["agent_id"] for r in await agents.find(query).to_list(10)} == {"a", "b"}
    finally:
        tr.reset_office_company_ids(office)
        tr._current_company.reset(company)


@pytest.mark.asyncio
async def test_clients_and_firm_tools_are_shared_by_the_firms_companies():
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["shared"]
    rows = [{"id": c, "company_id": c} for c in ("main", "second", "stranger")]
    company = tr.set_authenticated_company("second")
    office = tr.set_office_company_ids({"main", "second"})
    try:
        for name in ("clients", "referrers", "depot_settings", "chatpilot_chats"):
            await raw[name].insert_many([dict(r) for r in rows])
            seen = await tr.TenantAwareCollection(raw[name], name).find({}).to_list(10)
            assert {r["id"] for r in seen} == {"main", "second"}, name
        assert tr.firm_company_filter("second") == {"$in": ["main", "second"]}
        assert tr.firm_company_filter("stranger") == "stranger"
    finally:
        tr.reset_office_company_ids(office)
        tr._current_company.reset(company)
