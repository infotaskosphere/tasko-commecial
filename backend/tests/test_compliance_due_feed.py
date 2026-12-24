"""A compliance's due date shows in the calendar and dashboard without being copied."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backend.compliance_due_feed import compliance_due_entries

SOON = (date.today() + timedelta(days=5)).isoformat()
ADMIN = SimpleNamespace(role="admin", departments=[])


@pytest.mark.asyncio
async def test_compliance_dates_are_listed_once_with_the_right_state():
    mongomock_motor = pytest.importorskip("mongomock_motor")
    db = mongomock_motor.AsyncMongoMockClient()["feed"]
    for row in ({"id": "open", "name": "GSTR-9", "category": "GST"},
                {"id": "done", "name": "ADT 3", "category": "ROC"},
                {"id": "shut", "name": "PAS 6", "category": "ROC", "is_closed": True},
                {"id": "linked", "name": "From calendar", "category": "ROC", "calendar_due_date_id": "dd1"}):
        await db.compliance_masters.insert_one({**row, "due_date": SOON})
    await db.compliance_masters.insert_one({"id": "none", "name": "DIR-12", "category": "ROC", "due_date": None})
    await db.compliance_assignments.insert_one({"compliance_id": "open", "status": "not_started"})
    await db.compliance_assignments.insert_one({"compliance_id": "done", "status": "filed"})

    rows = await compliance_due_entries(db, ADMIN, [{"id": "dd1", "title": "From calendar", "due_date": SOON}])
    assert {r["id"]: r["status"] for r in rows} == {
        "compliance:open": "pending", "compliance:done": "completed", "compliance:shut": "completed"}

    gst_only = SimpleNamespace(role="staff", departments=["GST"], permissions={"can_view_compliance": True})
    assert [r["id"] for r in await compliance_due_entries(db, gst_only, [])] == ["compliance:open"]
    no_access = SimpleNamespace(role="staff", departments=["GST"], permissions={})
    assert await compliance_due_entries(db, no_access, []) == []
