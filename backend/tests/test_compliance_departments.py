"""Who sees and changes which compliance: own departments, plus the ones ticked in the Permission Matrix (to look at)."""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

from backend import compliance as core, compliance_exchange, compliance_receipts
from backend.compliance_due_feed import in_tracker_scope
from backend.dependencies import get_current_user
from backend.models import User

ALL = ["ROC", "GST", "ITR", "TDS", "AUDIT", "PF_ESIC", "PT", "OTHER"]


def person(role="staff", depts=("GST",), **perms):
    return User.model_construct(id="u-" + role, role=role, full_name="P", email="p@x.in", departments=list(depts),
                                permissions={"can_view_compliance": True, "can_manage_compliance": True, **perms})


@pytest.fixture
def api(monkeypatch):
    store = AsyncMongoMockClient()["t"]
    for m in (core, compliance_exchange, compliance_receipts):
        monkeypatch.setattr(m, "db", store)
    monkeypatch.setattr(core._dependencies, "db", store)

    async def seed():
        for c in ("ROC", "GST"):
            await store.compliance_masters.insert_one({"id": c, "name": f"{c} work", "category": c, "due_date": "2027-01-31", "govt_fees": True})
            await store.compliance_assignments.insert_one({"id": f"a-{c}", "compliance_id": c, "client_id": "c1", "client_name": "Sample Foods Pvt Ltd",
                                                           "status": "not_started", "govt_fees_amount": 300})
            await store.standalone_govt_fees.insert_one({"id": f"f-{c}", "client_id": "c1", "title": c, "category": c, "amount": 5, "created_by": "x"})
        await store.clients.insert_one({"id": "c1", "company_name": "Sample Foods Pvt Ltd"})

    asyncio.run(seed())
    app = FastAPI()
    app.include_router(core.router)

    def go(user, method, path, **kw):
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app).request(method, "/compliance" + path, **kw)
    return go


def names(res):
    assert res.status_code == 200, res.text
    body = res.json()
    return sorted(r.get("category") or r.get("compliance_id") for r in (body if isinstance(body, list) else body["items"]))


def test_scope_rule():
    gst = person(view_compliance_departments=["ROC", "NOT-A-DEPARTMENT"])
    assert core.get_allowed_categories(gst) == ["ROC", "GST"]
    assert core.get_allowed_categories(gst, write=True) == ["GST"]
    assert core.get_allowed_categories(person(depts=["IT", "ACC"])) == ["ITR", "AUDIT", "PF_ESIC", "PT"]
    assert core.get_allowed_categories(person(depts=["Audit"])) == ["AUDIT"]       # a department the firm made itself
    assert core.get_allowed_categories(person(depts=[])) == []
    assert core.get_allowed_categories(person(role="manager", depts=["ROC"])) == ["ROC"]
    assert core.get_allowed_categories(person(role="admin", depts=[])) is None


def test_every_department_sees_only_its_own(api):
    gst = person()
    assert names(api(gst, "GET", "/")) == ["GST"]
    assert names(api(gst, "GET", "/company-search?q=sample foods")) == ["GST"]
    assert names(api(gst, "GET", "/standalone-govt-fees")) == ["GST"]
    assert names(api(gst, "GET", "/by-client/c1")) == ["GST"]
    figures = api(gst, "GET", "/dashboard/summary").json()
    assert (figures["total_compliance_types"], figures["allowed_categories"], figures["own_categories"]) == (1, ["GST"], ["GST"])
    for path in ("/ROC/assignments", "/ROC/comments", "/ROC/monthly-summary"):
        assert api(gst, "GET", path).status_code == 403, path
        assert api(gst, "GET", path.replace("ROC", "GST")).status_code == 200, path


def test_a_ticked_department_can_be_seen_but_not_changed(api):
    gst = person(view_compliance_departments=["ROC"], can_delete_data=True)
    assert names(api(gst, "GET", "/")) == ["GST", "ROC"]
    assert names(api(gst, "GET", "/company-search?q=sample")) == ["GST", "ROC"]
    for path in ("/ROC/assignments", "/ROC/comments", "/ROC/monthly-summary"):
        assert api(gst, "GET", path).status_code == 200, path
    for method, path, body in (("PATCH", "/{}/close", None), ("PATCH", "/{}", {"name": "x"}), ("POST", "/{}/comments", {"text": "hi"}),
                               ("PATCH", "/{}/assignments/a-{}", {"status": "filed"}),
                               ("PATCH", "/{}/assignments/a-{}/govt-fee", {"govt_fees_amount": 1})):
        assert api(gst, method, path.format("ROC", "ROC"), json=body).status_code == 403, path
        assert api(gst, method, path.format("GST", "GST"), json=body).status_code == 200, path
    assert api(gst, "PATCH", "/standalone-govt-fees/f-ROC", json={"amount": 9}).status_code == 403
    assert api(gst, "PATCH", "/standalone-govt-fees/f-GST", json={"amount": 9}).status_code == 200
    assert api(gst, "POST", "/", json={"name": "New", "category": "ROC"}).status_code == 403


def test_whoever_makes_invoices_still_gets_every_fee(api):
    biller = person(depts=["ACC"], can_manage_invoices=True)
    assert names(api(biller, "GET", "/by-client/c1?govt_fees=true")) == ["GST", "ROC"]
    assert names(api(biller, "GET", "/standalone-govt-fees?client_id=c1")) == ["GST", "ROC"]
    assert api(biller, "PATCH", "/ROC/assignments/a-ROC/govt-fee", json={"reimbursed": True}).status_code == 200
    assert api(biller, "PATCH", "/ROC/close").status_code == 403


def test_admin_sees_and_changes_everything(api):
    boss = person(role="admin", depts=[])
    assert names(api(boss, "GET", "/")) == ["GST", "ROC"]
    assert api(boss, "PATCH", "/ROC/close").json()["is_closed"] is True
    assert api(boss, "GET", "/company-search?q=s").json() == {"items": []}


def test_finished_or_closed_work_is_not_overdue(api):
    boss = person(role="admin", depts=[])
    late = lambda: api(boss, "GET", "/dashboard/summary").json()["overdue"]
    for cid in ("ROC", "GST"):
        api(boss, "PATCH", f"/{cid}", json={"due_date": "2020-01-31"})
    assert late() == 2
    api(boss, "PATCH", "/GST/assignments/a-GST", json={"status": "filed"})
    assert late() == 1
    api(boss, "PATCH", "/ROC/close")
    assert late() == 0


def test_the_calendar_keeps_to_the_same_departments():
    rows = [{"category": "GST"}, {"category": "Income Tax"}, {"category": "ROC"}, {"category": "Trademark"}]
    codes = {"GST": "GST", "ROC": "ROC", "INCOME TAX": "ITR"}
    assert in_tracker_scope(person(view_compliance_departments=["ITR"]), rows, codes) == rows[:2]
    assert in_tracker_scope(person(role="admin"), rows, codes) == rows
