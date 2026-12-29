import asyncio
from types import SimpleNamespace as NS

from backend import answer_cache, client_list_cache
from backend import dependencies
from backend.server import app  # noqa: F401 - the route modules load through the server
from backend.server_modules.routes import dashboard_ops


def test_dashboard_numbers_are_reused_until_a_record_changes(monkeypatch):
    worked_out = []

    async def impl(user):
        worked_out.append(user.id)
        return {"total_tasks": len(worked_out)}

    monkeypatch.setattr(dashboard_ops, "_get_dashboard_stats_impl", impl)
    monkeypatch.setattr(dashboard_ops, "db", dependencies.db)
    monkeypatch.setattr(client_list_cache, "_watching", True)
    answer_cache.clear()
    user = NS(id="u1", role="admin", company_id="c1", commercial_customer_id="", departments=[], permissions={})

    async def run():
        first = await dashboard_ops.get_dashboard_stats(current_user=user)
        again = await dashboard_ops.get_dashboard_stats(current_user=user)
        client_list_cache.changed("tasks")
        after = await dashboard_ops.get_dashboard_stats(current_user=user)
        return first, again, after

    first, again, after = asyncio.run(run())
    answer_cache.clear()
    assert first == again == {"total_tasks": 1}
    assert after == {"total_tasks": 2}
