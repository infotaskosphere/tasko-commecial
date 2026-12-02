"""Licence issuance creates the licence invoice from commercial code; the ledger sync that
follows clears old posting failures with an update whose query names the company but whose
$set does not. That must not be refused as cross-company owner access."""
import asyncio
import uuid

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from backend import tenant_runtime as tr  # noqa: E402

ISSUER = "issuer-company-1"


def _run_as_module(module_name, coro_factory):
    """Run coro_factory() from a frame whose module looks like `module_name`."""
    scope = {"__name__": module_name, "factory": coro_factory}
    exec(compile("async def _call():\n    return await factory()\n", module_name, "exec"), scope)
    return scope["_call"]()


def _owner_request_without_allow_list(go):
    tokens = [tr.set_platform_owner(True), tr.set_platform_owner_company_ids([]),
              tr.set_authenticated_company("platform-owner-session")]
    try:
        return asyncio.run(go())
    finally:
        tr.reset_authenticated_company(tokens[2])
        tr.reset_platform_owner_company_ids(tokens[1])
        tr.reset_platform_owner(tokens[0])


def _db():
    client = AsyncMongoMockClient()
    raw = client[f"cc_{uuid.uuid4().hex[:8]}"]
    return raw, tr.TenantAwareDatabase(raw, mongo_client=client)


def test_commercial_flow_can_resolve_posting_failures_for_the_issuer_company():
    raw, db = _db()

    async def go():
        await raw.accounting_posting_failures.insert_one(
            {"company_id": ISSUER, "source": "sale", "source_id": "inv-1", "status": "POSTING_FAILED"})
        await _run_as_module("backend.commercial_onboarding", lambda: db.accounting_posting_failures.update_many(
            {"company_id": ISSUER, "source": "sale", "source_id": "inv-1", "status": "POSTING_FAILED"},
            {"$set": {"status": "SUPERSEDED"}}))
        return await raw.accounting_posting_failures.find_one({"source_id": "inv-1"})

    assert _owner_request_without_allow_list(go)["status"] == "SUPERSEDED"


def test_outside_commercial_code_the_owner_guard_still_refuses():
    raw, db = _db()

    async def go():
        await db.accounting_posting_failures.update_many(
            {"company_id": ISSUER, "status": "POSTING_FAILED"}, {"$set": {"status": "SUPERSEDED"}})

    with pytest.raises(HTTPException) as err:
        _owner_request_without_allow_list(go)
    assert err.value.status_code == 403


def test_commercial_flow_cannot_use_an_operator_filter_to_update_many_companies():
    raw, db = _db()

    async def go():
        await _run_as_module("backend.commercial_onboarding", lambda: db.accounting_posting_failures.update_many(
            {"company_id": {"$ne": ""}}, {"$set": {"status": "SUPERSEDED"}}))

    with pytest.raises(HTTPException):
        _owner_request_without_allow_list(go)
