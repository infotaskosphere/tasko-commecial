"""A licensee admin must see every user that belongs to the licensee."""
import asyncio
from types import SimpleNamespace

import pytest
from mongomock_motor import AsyncMongoMockClient

from backend import commercial_tenant_scope as cts
from backend import dependencies as deps
from backend import licensee_user_links as luls
from backend import tenant_runtime as tr

CUSTOMER = "cust-1"
LICENSE = "lic-1"
MAIN_CO = "co-main"
SECOND_CO = "co-second"


def _go(coro):
    try:
        return asyncio.run(coro)
    finally:  # older tests in this suite use get_event_loop()
        asyncio.set_event_loop(asyncio.new_event_loop())


def _user(uid, **over):
    doc = {"id": uid, "email": f"{uid}@example.com", "full_name": uid, "role": "staff", "status": "active"}
    doc.update(over)
    return doc


@pytest.fixture
def world(monkeypatch):
    client = AsyncMongoMockClient()
    raw = client["t"]
    monkeypatch.setattr(deps, "_raw_db", raw, raising=False)
    monkeypatch.setattr(deps, "client", client, raising=False)
    luls._LAST_RUN.clear()
    monkeypatch.setattr(luls, "platform_owner_emails", lambda: {"owner@platform.test"})
    audits = []

    async def fake_audit(user, action, module, record_id, old_data=None, new_data=None):
        audits.append((action, record_id, new_data))

    monkeypatch.setattr(deps, "create_audit_log", fake_audit, raising=False)

    tokens = [
        cts.set_authenticated_customer(CUSTOMER),
        cts._current_license_id.set(LICENSE),
        tr.set_authenticated_company(MAIN_CO),
        tr.set_tenant_company_ids([MAIN_CO, SECOND_CO]),
    ]
    admin = SimpleNamespace(id="adm", email="adm@example.com", role="admin", license_id=LICENSE,
                            commercial_customer_id=CUSTOMER, company_id=MAIN_CO)

    async def seed():
        await raw.companies.insert_many([
            {"id": MAIN_CO, "commercial_customer_id": CUSTOMER},
            {"id": SECOND_CO, "commercial_customer_id": CUSTOMER},
            {"id": "co-other", "commercial_customer_id": "cust-2"},
            # issued under the customer id the licence was generated with
            {"id": "co-legacy", "commercial_customer_id": "cust-legacy", "license_id": LICENSE},
        ])
        await raw.commercial_licenses.insert_one({"id": LICENSE, "customer_id": "cust-legacy"})
        await raw.users.insert_many([
            _user("ok", company_id=MAIN_CO, commercial_customer_id=CUSTOMER),
            _user("nostamp", company_id=MAIN_CO),
            _user("blank", company_id=SECOND_CO, commercial_customer_id=""),
            _user("co_stamp", company_id=MAIN_CO, commercial_customer_id=MAIN_CO),
            _user("lic_stamp", company_id=SECOND_CO, commercial_customer_id=LICENSE),
            _user("by_license", company_id="co-unknown", license_id=LICENSE),
            _user("legacy_stamp", company_id="co-legacy", commercial_customer_id="cust-legacy"),
            _user("no_company", commercial_customer_id=CUSTOMER),
            # right customer stamp, but a company the licensee does not own: hidden by the company scope
            _user("stale_company", company_id="co-gone", commercial_customer_id=CUSTOMER),
            _user("foreign_company", company_id="co-other", commercial_customer_id=CUSTOMER),
            _user("other_customer", company_id=MAIN_CO, commercial_customer_id="cust-2"),
            _user("other_tenant", company_id="co-other", commercial_customer_id="cust-2"),
            _user("other_tenant_blank", company_id="co-other"),
            _user("no_link_at_all"),
            _user("owner", company_id=MAIN_CO, email="owner@platform.test"),
            _user("platform", company_id=MAIN_CO, commercial_customer_id="platform-owner"),
            _user("internal", company_id=MAIN_CO, is_internal_commercial_admin=True),
            _user("super", company_id=MAIN_CO, role="superadmin"),
        ])

        await raw.attendance.insert_many([
            {"id": "a1", "user_id": "nostamp", "date": "2026-12-01"},                       # no company -> MAIN_CO
            {"id": "a2", "user_id": "blank", "date": "2026-12-01", "company_id": ""},        # blank -> SECOND_CO
            {"id": "a3", "user_id": "by_license", "date": "2026-12-01", "company_id": None},  # unknown co -> login co
            {"id": "a4", "user_id": "ok", "date": "2026-12-01", "company_id": SECOND_CO},    # already stamped: keep
            {"id": "a5", "user_id": "other_tenant", "date": "2026-12-01"},                   # someone else's: keep
            {"id": "a6", "user_id": "no_link_at_all", "date": "2026-12-01"},                 # unattributable: keep
            {"id": "a7", "user_id": "owner", "date": "2026-12-01"},
            {"id": "a8", "user_id": "stale_company", "date": "2026-12-01"},                  # moved user -> login co
        ])

    _go(seed())
    yield SimpleNamespace(raw=raw, client=client, admin=admin, audits=audits)
    for tok, reset in zip(
        reversed(tokens),
        [tr.reset_tenant_company_ids, tr.reset_authenticated_company, cts._current_license_id.reset, cts.reset_authenticated_customer],
    ):
        reset(tok)


def _stamps(world):
    async def read():
        return {u["id"]: u.get("commercial_customer_id") async for u in world.raw.users.find({})}
    return _go(read())


def test_restamps_only_the_licensees_own_users(world):
    assert _go(luls.repair_licensee_user_links(world.admin, force=True)) == 6
    stamps = _stamps(world)
    for fixed in ("ok", "nostamp", "blank", "co_stamp", "lic_stamp", "by_license", "legacy_stamp", "no_company"):
        assert stamps[fixed] == CUSTOMER, fixed
    # Someone else's, the Platform Owner's and internal identities stay exactly as they were.
    assert stamps["other_customer"] == "cust-2"
    assert stamps["other_tenant"] == "cust-2"
    assert stamps["other_tenant_blank"] is None
    assert stamps["no_link_at_all"] is None
    assert stamps["stale_company"] == CUSTOMER and stamps["foreign_company"] == CUSTOMER
    assert stamps["owner"] is None
    assert stamps["platform"] == "platform-owner"
    assert stamps["internal"] is None
    assert stamps["super"] is None
    assert world.audits and world.audits[0][0] == "REPAIR_LICENSEE_USER_LINKS"
    assert world.audits[0][2]["restamped_users"] == 6
    assert world.audits[0][2]["attendance_records_stamped"] == 4
    assert world.audits[0][2]["users_moved_to_company"] == 3


def test_second_run_changes_nothing(world):
    _go(luls.repair_licensee_user_links(world.admin, force=True))
    assert _go(luls.repair_licensee_user_links(world.admin, force=True)) == 0
    assert len(world.audits) == 1


def test_throttled_unless_forced(world):
    assert _go(luls.repair_licensee_user_links(world.admin)) == 6
    _go(world.raw.users.insert_one(_user("late", company_id=MAIN_CO)))
    assert _go(luls.repair_licensee_user_links(world.admin)) == 0  # inside the interval
    assert _go(luls.repair_licensee_user_links(world.admin, force=True)) == 1


def test_only_a_licensee_admin_repairs(world):
    manager = SimpleNamespace(**{**vars(world.admin), "role": "manager"})
    assert _go(luls.repair_licensee_user_links(manager, force=True)) == 0
    owner = SimpleNamespace(**{**vars(world.admin), "email": "owner@platform.test", "is_platform_owner": True})
    assert _go(luls.repair_licensee_user_links(owner, force=True)) == 0
    assert _stamps(world)["nostamp"] is None


def test_never_fails_the_caller(world, monkeypatch):
    class Boom:
        def __getattr__(self, name):
            raise RuntimeError("db down")

    monkeypatch.setattr(deps, "_raw_db", Boom(), raising=False)
    assert _go(luls.repair_licensee_user_links(world.admin, force=True)) == 0


def test_old_attendance_gets_its_employees_company(world):
    _go(luls.repair_licensee_user_links(world.admin, force=True))

    async def read():
        return {r["id"]: r.get("company_id") async for r in world.raw.attendance.find({})}

    rows = _go(read())
    assert rows["a1"] == MAIN_CO       # the employee's own company
    assert rows["a2"] == SECOND_CO
    assert rows["a3"] == MAIN_CO       # employee's company unknown -> the login company
    assert rows["a4"] == SECOND_CO     # an existing stamp is never changed
    assert rows["a5"] is None          # another tenant's employee
    assert rows["a6"] is None          # nothing ties this user to the licensee
    assert rows["a7"] is None          # Platform Owner identity


def _companies(world):
    async def read():
        return {u["id"]: u.get("company_id") async for u in world.raw.users.find({})}
    return _go(read())


def test_users_in_a_company_the_licensee_does_not_own_are_moved_to_its_login_company(world):
    _go(luls.repair_licensee_user_links(world.admin, force=True))
    companies = _companies(world)
    # right customer, company unknown / missing -> the licensee's login company
    for moved in ("no_company", "stale_company", "by_license"):
        assert companies[moved] == MAIN_CO, moved
    # right customer but the company belongs to another customer: left for a human to look at
    assert companies["foreign_company"] == "co-other"
    # everything already inside the licensee's companies stays where it was
    assert companies["blank"] == SECOND_CO and companies["legacy_stamp"] == "co-legacy"
    # someone else's users are never moved
    assert companies["other_tenant"] == "co-other" and companies["other_tenant_blank"] == "co-other"
    assert companies["no_link_at_all"] is None


def test_attendance_is_stamped_in_the_licensees_own_database_when_it_has_one(world):
    async def seed_tenant():
        await world.client["tnt_x"].attendance.insert_many([
            {"id": "t1", "user_id": "nostamp", "date": "2026-12-01"},
            {"id": "t2", "user_id": "ok", "date": "2026-12-01", "company_id": MAIN_CO},
        ])

    _go(seed_tenant())
    token = tr.set_authenticated_tenant_database("tnt_x")
    try:
        _go(luls.repair_licensee_user_links(world.admin, force=True))
    finally:
        tr.reset_authenticated_tenant_database(token)

    async def read():
        tenant = {r["id"]: r.get("company_id") async for r in world.client["tnt_x"].attendance.find({})}
        central = {r["id"]: r.get("company_id") async for r in world.raw.attendance.find({})}
        return tenant, central

    tenant, central = _go(read())
    assert tenant == {"t1": MAIN_CO, "t2": MAIN_CO}
    assert central["a1"] is None  # the shared database is not touched for a tenant that has its own
