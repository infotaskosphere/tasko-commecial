"""Dashboard numbers must equal what the list pages show (and include imported data)."""
import asyncio
import contextvars

import pytest

import backend.server  # noqa: F401
from backend.models import User
from backend.server_modules.routes import client_management as cm
from backend.server_modules.routes import dashboard_ops as dash


@pytest.fixture
def env(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["dash_counts"]
    monkeypatch.setattr(cm, "db", raw)
    monkeypatch.setattr(dash, "db", raw)

    async def team(_uid):
        return ["staff2"]

    monkeypatch.setattr(cm, "get_team_user_ids", team)
    monkeypatch.setattr(dash, "get_team_user_ids", team)

    async def users_scope(_user, q):
        return q

    monkeypatch.setattr(dash, "_scope_users_query_by_company", users_scope, raising=False)
    clients = [{"id": f"c{i:03d}", "company_name": f"Client {i:03d}", "status": "active", "client_type": "llp",
                "created_by": "admin1", "assigned_to": "staff2" if i < 5 else None,
                "created_at": "2026-11-01T00:00:00+00:00"} for i in range(150)]
    clients[0]["status"] = "inactive"
    clients[1]["approval_status"] = "pending"
    asyncio.run(raw.clients.insert_many(clients))
    return raw


def _user(uid, role="staff", **perms):
    return User(id=uid, email=f"{uid}@example.com", role=role, full_name=uid, company_id="co1", permissions=perms)


def test_plain_client_list_returns_everyone_not_just_100(env):
    admin = _user("admin1", role="admin")
    everyone = asyncio.run(cm.get_clients(current_user=admin, page=1, page_size=None))
    assert len(everyone) == 150
    paged = asyncio.run(cm.get_clients(current_user=admin, page=2, page_size=100))
    assert len(paged) == 50  # the Clients page still loads in pages


@pytest.mark.parametrize("user,expected", [
    (_user("admin1", role="admin"), 150),
    (_user("viewer", can_view_all_clients=True), 149),         # pending one hidden (not an approver)
    (_user("mgr", role="manager"), 4),                         # team's 5 clients minus the pending one
])
def test_dashboard_total_equals_clients_page(env, user, expected):
    count = asyncio.run(cm.count_clients(current_user=user))
    listed = asyncio.run(cm.get_clients(current_user=user, page=1, page_size=None))
    stats = asyncio.run(dash._get_dashboard_stats_impl(user))
    assert count["total"] == len(listed) == stats.total_clients == expected


def test_count_splits_active_and_pending(env):
    out = asyncio.run(cm.count_clients(current_user=_user("admin1", role="admin")))
    assert out == {"total": 150, "active": 149, "inactive": 1, "pending_approval": 1}


def test_scheduler_runs_coroutine_jobs_on_the_app_loop(monkeypatch):
    """Coroutine jobs used to run via asyncio.run() on a new loop and crash ("attached to a
    different loop"); they must run on the app loop with the tenant context intact."""
    import threading

    from backend import server as srv
    from backend.server_modules import scheduler_jobs as sj
    from backend.tenant_runtime import authenticated_company_id

    seen = {}
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(srv, "app_event_loop", loop, raising=False)
        monkeypatch.setattr(sj, "_tenant_targets", lambda: [("cus1", "coA", None), ("cus1", "coB", None)])

        async def job():
            seen.setdefault("loops", set()).add(id(asyncio.get_running_loop()))
            seen.setdefault("companies", []).append(authenticated_company_id())

        def job_factory():
            return job()

        sj._per_tenant(job_factory)()
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
    assert seen["loops"] == {id(loop)}
    assert seen["companies"] == ["coA", "coB"]


def test_import_schedules_books_catch_up_once_per_company(monkeypatch):
    from backend import invoicing as inv

    calls = []

    async def fake_now(cid):
        calls.append(cid)
        if cid == "pdv" and calls.count("pdv") == 1:
            inv.schedule_books_catch_up("pdv", delay=0.01)  # a later chunk lands mid-run
        await asyncio.sleep(0)

    monkeypatch.setattr(inv, "run_books_reconcile_now", fake_now)

    async def scenario():
        inv.schedule_books_catch_up("pdv", delay=0.01)
        inv.schedule_books_catch_up("pdv", delay=0.01)   # same import, before the run: shares it
        inv.schedule_books_catch_up("mda", delay=0.01)
        await asyncio.sleep(0.2)

    asyncio.run(scenario())
    assert sorted(calls) == ["mda", "pdv", "pdv"]  # one extra pdv run for the mid-run chunk only
