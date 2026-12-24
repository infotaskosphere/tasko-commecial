"""A licensee's machine is registered in its own database: punches must land
there, and its existing staff list links people without typing IDs."""
import pytest
from fastapi.testclient import TestClient

import backend.run as run_module
from backend import attendance_identix as ai
from backend import dependencies
from backend.tenant_database_manager import tenant_database_name
from backend.tenant_runtime import TenantAwareDatabase

CUSTOMER = "cus-" + "a" * 32
SIBLING = "company-second"
URL = "/iclock/cdata?SN=MACHINE1"


@pytest.fixture
def env(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    client = mongomock_motor.AsyncMongoMockClient()
    raw = client["identix_central"]
    monkeypatch.setattr(dependencies, "_raw_db", raw)
    monkeypatch.setattr(ai, "db", TenantAwareDatabase(raw, mongo_client=client))
    return raw, client[tenant_database_name(CUSTOMER)]


async def _seed(raw, own):
    await raw.commercial_license_customers.insert_one(
        {"id": CUSTOMER, "tenant_database_name": tenant_database_name(CUSTOMER), "tenant_database_status": "ready"})
    for company in (CUSTOMER, SIBLING):
        await raw.companies.insert_one({"id": company, "commercial_customer_id": CUSTOMER})
    await own.identix_devices.insert_one(
        {"id": "dev", "serial_number": "MACHINE1", "company_id": CUSTOMER, "is_active": True, "name": "Main"})
    for uid, name, company in (("u1", "Asha Shah", CUSTOMER), ("u2", "Ravi  Mehta", SIBLING), ("u3", "Neel Desai", CUSTOMER)):
        await raw.users.insert_one({"id": uid, "full_name": name, "company_id": company,
                                    "commercial_customer_id": CUSTOMER, "is_active": True})


@pytest.mark.asyncio
async def test_punches_and_staff_list_go_to_the_licensees_database(env):
    raw, own = env
    await _seed(raw, own)
    client = TestClient(run_module.app)

    # A punch before anyone is linked is kept, in the licensee's database.
    assert client.post(URL + "&table=ATTLOG", content="5\t2026-12-24 09:55:00\t0\t1\n").status_code == 200
    assert await own.identix_attendance.count_documents({}) == 1
    assert await raw.identix_attendance.count_documents({}) == 0

    # The first contact asks the machine for its staff.
    assert "DATA QUERY USERINFO" in client.get("/iclock/getrequest?SN=MACHINE1").text

    staff = ("USER PIN=5\tName=ravi mehta\tPri=0\tPasswd=1234\tCard=99\n"
             "USER PIN=6\tName=Neel\tPri=0\n")
    assert client.post(URL + "&table=OPERLOG", content=staff).status_code == 200
    device = await own.identix_devices.find_one({"id": "dev"})
    assert device["machine_users"] == [{"pin": 5, "name": "ravi mehta"}, {"pin": 6, "name": "Neel"}]

    # The exact name is linked, and the waiting punch is filed under that person's company.
    assert (await raw.users.find_one({"id": "u2"}))["identix_uid"] == 5
    assert (await raw.users.find_one({"id": "u3"})).get("identix_uid") is None
    day = await own.attendance.find_one({"user_id": "u2"})
    assert day["status"] == "present" and day["company_id"] == SIBLING


@pytest.mark.asyncio
async def test_new_ids_skip_people_already_on_the_machine(env):
    raw, own = env
    await _seed(raw, own)
    from backend import identix_machine_staff as staff
    from backend.tenant_runtime import set_authenticated_company, set_authenticated_tenant_database, \
        reset_authenticated_company, reset_authenticated_tenant_database
    company = set_authenticated_company(CUSTOMER)
    database = set_authenticated_tenant_database(tenant_database_name(CUSTOMER))
    try:
        assert await staff.unread_machine(ai.db) == "Main"
        await staff.save_machine_users(ai.db, {"id": "dev"}, [{"pin": 1, "name": "A"}, {"pin": 2, "name": "B"}])
        assert await staff.unread_machine(ai.db) is None
        assert await staff.next_machine_id(ai.db) == 3
    finally:
        reset_authenticated_tenant_database(database)
        reset_authenticated_company(company)


@pytest.mark.asyncio
async def test_serial_held_by_a_licensee_cannot_be_taken(env):
    raw, own = env
    await _seed(raw, own)
    assert await ai._serial_registered_elsewhere("machine1", "someone-else") is True
