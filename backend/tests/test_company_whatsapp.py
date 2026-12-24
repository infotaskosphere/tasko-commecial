"""A number listed on a company's profile is usable there, even if another company of the same firm connected it."""
import pytest

from backend import company_whatsapp as cw
from backend import tenant_runtime as tr


@pytest.mark.asyncio
async def test_listed_numbers_open_only_those_chats_of_the_same_firm():
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["wa"]
    await raw.companies.insert_one({"id": "second", "whatsapp_numbers": cw.clean_numbers("+91 90000 00001, 9000000003")})
    await raw.whatsapp_sessions.insert_many([
        {"session_id": "s1", "company_id": "main", "phone_number": "919000000001"},
        {"session_id": "s2", "company_id": "main", "phone_number": "919000000002"},
        {"session_id": "s3", "company_id": "stranger", "phone_number": "919000000003"},
    ])
    cw.forget()
    shared = await cw.shared_sessions(raw, {"main", "second"}, "second")
    assert shared == {"s1": "main"}

    await raw.whatsapp_hub_messages.insert_many([
        {"id": i, "session_id": s, "company_id": c}
        for i, s, c in (("mine", "own", "second"), ("shared", "s1", "main"), ("private", "s2", "main"))])
    chats = tr.TenantAwareCollection(raw.whatsapp_hub_messages, "whatsapp_hub_messages")
    company = tr.set_authenticated_company("second")
    token = tr.set_shared_whatsapp(shared)
    try:
        assert {r["id"] for r in await chats.find({}).to_list(10)} == {"mine", "shared"}
        await chats.insert_one({"id": "reply", "session_id": "s1"})
        assert (await raw.whatsapp_hub_messages.find_one({"id": "reply"}))["company_id"] == "main"
    finally:
        tr.reset_shared_whatsapp(token)
        tr._current_company.reset(company)
