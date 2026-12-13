"""Share a mark's status as a branded PDF (download / WhatsApp) and create tasks only when both modules are licensed."""
import asyncio
import io
import sys
import types
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_share as sh  # noqa: E402
import backend.tm_tasks as tt  # noqa: E402


def user(mods=(), owner=False):
    return types.SimpleNamespace(id="u1", role="admin", company_id="c1", licensed_modules=list(mods), is_platform_owner=owner)


def test_licence_gate_needs_both_modules():
    assert not tt.tasks_enabled(user(["taskosphere"]))
    assert not tt.tasks_enabled(user(["compliance"]))
    assert not tt.tasks_enabled(user([]))
    assert tt.tasks_enabled(user(["taskosphere", "compliance"]))
    assert tt.tasks_enabled(user(["Tasks", "CompliGenie", "finix"]))          # aliases and case
    with pytest.raises(HTTPException) as e:
        tt._need_enabled(user(["taskosphere"]))
    assert e.value.status_code == 403


def test_due_dates_start_early_for_replies_and_renewals():
    from datetime import date
    today = date(2026, 12, 13)
    assert tt.due_for("reply", date(2027, 1, 14), today) == date(2027, 1, 7)
    assert tt.due_for("reply", date(2026, 12, 16), today) == today          # never in the past
    assert tt.due_for("hearing", date(2027, 1, 14), today) == date(2027, 1, 14)
    assert tt.due_for("renewal", date(2027, 3, 1), today) == date(2027, 1, 30)


def test_phone_numbers_are_normalised():
    assert sh._digits("98765 43210") == "919876543210"
    assert sh._digits("+91 98765-43210") == "919876543210"
    assert sh._digits("12345") == ""


def test_pdf_is_a_real_branded_pdf():
    s = {"word_mark": "ACME BRANDS", "application_number": "5605716", "class_number": "35", "status": "Objected", "stage": "Objected",
         "client": "Acme Foods", "proprietor": "Acme Foods Pvt Ltd", "filing_date": "2022-09-12", "valid_upto": "", "goods": "Foods",
         "next": {"kind": "reply", "date": "2027-01-14", "days_left": 32}}
    firm = {"name": "Desai And Co", "address": "Surat", "contact": "a@b.c", "logo": "", "tagline": "Trade mark attorneys", "footer": "Desai footer"}
    pdf = sh.status_pdf(s, firm)
    assert pdf[:5] == b"%PDF-" and len(pdf) > 2000
    msg = sh.default_message(s, "Desai And Co")
    assert "ACME BRANDS" in msg and "Objected" in msg and "14 Jan 2027" in msg and msg.rstrip().endswith("Desai And Co")


@pytest.fixture
def firm(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_share_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    for mod in (sh, tt):
        monkeypatch.setattr(mod, "db", new)
    return new


def run(c):
    return asyncio.run(c)


def test_preview_uses_firm_profile_and_client_phone(firm, monkeypatch):
    async def go():
        await firm.companies.insert_one({"id": "c1", "name": "Desai And Co", "phone": "99999 11111", "email": "x@y.z", "address": "Ring Road", "city": "Surat"})
        await firm.clients.insert_one({"id": "cl1", "company_name": "Acme Foods", "phone": "98765 43210"})
        await firm.trademark_sphere.insert_one({"id": "t1", "word_mark": "ACME", "application_number": "1", "tm_status": "Registered", "client_name": "Acme Foods", "client_id": "cl1"})
        monkeypatch.setattr(sh, "_calendar_events", lambda *a, **k: _async([]))

        async def wa(u):
            return {"connected": True, "session_id": "s1"}
        monkeypatch.setattr(sh, "whatsapp_state", wa)
        monkeypatch.setattr(sh, "_need_view", lambda u: None)
        out = await sh.preview("t1", user())
        assert out["phone"] == "919876543210" and out["firm"]["name"] == "Desai And Co" and out["whatsapp"]["connected"]
        assert "Ring Road" in out["firm"]["address"]
    run(go())


async def _async(v):
    return v


def test_whatsapp_not_connected_blocks_send_with_a_reason(firm, monkeypatch):
    async def go():
        await firm.trademark_sphere.insert_one({"id": "t1", "word_mark": "ACME", "application_number": "1", "tm_status": "Registered"})
        monkeypatch.setattr(sh, "_need_view", lambda u: None)

        async def off(u):
            return {"connected": False, "reason": "No WhatsApp number is connected. Connect one in Admin, WhatsApp."}
        monkeypatch.setattr(sh, "whatsapp_state", off)
        with pytest.raises(HTTPException) as e:
            await sh.send_whatsapp("t1", sh.WhatsAppShare(to="98765 43210", message="hi"), user())
        assert e.value.status_code == 409 and "Admin" in e.value.detail
        with pytest.raises(HTTPException) as e2:
            await sh.send_whatsapp("t1", sh.WhatsAppShare(to="123456789", message="hi"), user())
        assert e2.value.status_code == 400
    run(go())


def test_send_builds_pdf_and_passes_it_to_the_whatsapp_sender(firm, monkeypatch):
    import backend.whatsapp_integration as wa
    seen = {}

    async def fake_send(req, u):
        seen["req"] = req
        return {"success": True, "filename": req.filename}
    monkeypatch.setattr(wa, "send_media", fake_send)

    async def go():
        await firm.trademark_sphere.insert_one({"id": "t1", "word_mark": "ACME", "application_number": "1", "tm_status": "Registered"})
        monkeypatch.setattr(sh, "_need_view", lambda u: None)
        monkeypatch.setattr(sh, "_calendar_events", lambda *a, **k: _async([]))

        async def on(u):
            return {"connected": True, "session_id": "s1"}
        monkeypatch.setattr(sh, "whatsapp_state", on)
        out = await sh.send_whatsapp("t1", sh.WhatsAppShare(to="98765 43210", message="Status attached"), user())
        assert out["ok"] and out["to"] == "919876543210"
        r = seen["req"]
        assert r.mime_type == "application/pdf" and r.caption == "Status attached" and r.session_id == "s1" and r.filename.endswith(".pdf")
        assert base64_is_pdf(r.base64)
        assert (await firm.trademark_sphere.find_one({"id": "t1"}))["last_shared_to"] == "919876543210"
    run(go())


def base64_is_pdf(b):
    import base64
    return base64.b64decode(b)[:5] == b"%PDF-"


def test_task_creation_is_licence_gated_deduped_and_linked(firm, monkeypatch):
    created = []

    async def fake_create(task_data, current_user):
        created.append(task_data)
        await firm.tasks.insert_one({"id": f"task{len(created)}"})
        return types.SimpleNamespace(id=f"task{len(created)}")
    import backend.server_modules.routes.task_routes as tr
    monkeypatch.setattr(tr, "create_task", fake_create)
    monkeypatch.setattr(tt, "_need_view", lambda u: None)
    when = (datetime.now(tt.IST).date() + timedelta(days=20)).isoformat()

    async def go():
        await firm.trademark_sphere.insert_one({"id": "t1", "word_mark": "ACME", "application_number": "55", "client_name": "Acme Foods"})
        evs = [{"tm_id": "t1", "kind": "reply", "date": when, "days_left": 20}]
        monkeypatch.setattr(tt, "_calendar_events", lambda *a, **k: _async(evs))
        with pytest.raises(HTTPException) as e:
            await tt.create(tt.TaskIn(tm_id="t1", kind="reply"), user(["taskosphere"]))
        assert e.value.status_code == 403 and not created
        ok = user(["taskosphere", "compliance"])
        out = await tt.create(tt.TaskIn(tm_id="t1", kind="reply"), ok)
        assert out["created"] and "File reply to examination report: ACME (App 55)" == out["title"]
        due = datetime.fromisoformat(when).date() - timedelta(days=7)
        assert created[0].due_date == due.isoformat() and created[0].priority == "high" and created[0].type == "trademark"
        again = await tt.create(tt.TaskIn(tm_id="t1", kind="reply"), ok)
        assert again["created"] is False and len(created) == 1
        lk = await tt.links("t1", ok)
        assert lk["links"]["t1"][0]["kind"] == "reply"
        assert (await tt.links("t1", user(["taskosphere"])))["links"] == {}          # nothing shown when the feature is off
        await firm.tasks.delete_one({"id": "task1"})                                   # task deleted: a new one may be made
        assert (await tt.create(tt.TaskIn(tm_id="t1", kind="reply"), ok))["created"]
        with pytest.raises(HTTPException):
            await tt.create(tt.TaskIn(tm_id="t1", kind="hearing"), ok)                 # no hearing date known
    run(go())
