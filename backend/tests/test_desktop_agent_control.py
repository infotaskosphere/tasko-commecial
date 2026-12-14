"""Desktop agent control: per-employee rules, consent, screenshots, remote commands, report export."""
import asyncio
import base64
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import backend.server  # noqa: F401
from backend import dependencies
from backend import desktop_agent as da
from backend import desktop_agent_control as ctl

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    from bson import ObjectId
    from backend.tenant_runtime import TenantAwareDatabase

    client = mongomock_motor.AsyncMongoMockClient()
    raw = client["agent_ctl_test"]
    monkeypatch.setattr(dependencies, "_raw_db", raw)
    tdb = TenantAwareDatabase(raw, mongo_client=client)
    monkeypatch.setattr(dependencies, "db", tdb)
    monkeypatch.setattr(da, "db", tdb)

    def mk(name, role):
        oid = ObjectId()
        run(raw.users.insert_one({"_id": oid, "id": str(oid), "email": f"{name}@x.test", "full_name": name,
                                  "role": role, "company_id": "c1", "status": "active", "is_active": True}))
        return SimpleNamespace(id=str(oid), role=role, company_id="c1", full_name=name, email=f"{name}@x.test",
                               permissions={})

    admin, emp, other = mk("Admin", "admin"), mk("Priya", "staff"), mk("Raj", "staff")
    for u in (emp, other):
        run(raw.desktop_agents.insert_one({"agent_id": f"agent-{u.full_name}", "user_id": u.id, "company_id": "c1",
                                           "machine_name": f"PC-{u.full_name}", "last_heartbeat": "2026-12-14T00:00:00+00:00"}))
    from backend import tenant_runtime as tr

    token = tr.set_authenticated_company("c1")
    yield tdb, admin, emp, other
    tr.reset_authenticated_company(token)


def shot(agent):
    return ctl.ScreenshotBody(agent_id=agent, image_base64=base64.b64encode(JPEG).decode())


def test_rules_apply_per_employee_over_the_firm_default(env):
    db, admin, emp, other = env
    run(ctl.save_policy("default", ctl.PolicyUpdate(idle_threshold_sec=120, screenshots_enabled=True), admin, db))
    run(ctl.save_policy(emp.id, ctl.PolicyUpdate(idle_threshold_sec=30, screenshot_interval_min=5,
                                                 unproductive_apps=["Netflix ", "netflix"]), admin, db))
    mine = run(ctl.get_effective_policy(emp, db))["policy"]
    theirs = run(ctl.get_effective_policy(other, db))["policy"]
    assert mine["idle_threshold_sec"] == 30 and mine["screenshot_interval_min"] == 5
    assert mine["unproductive_apps"] == ["netflix"]
    assert theirs["idle_threshold_sec"] == 120 and theirs["screenshot_interval_min"] == 15 and theirs["screenshots_enabled"]
    run(ctl.reset_user_policy(emp.id, admin, db))
    assert run(ctl.get_effective_policy(emp, db))["policy"]["idle_threshold_sec"] == 120


def test_staff_cannot_change_rules_and_bad_values_are_refused(env):
    db, admin, emp, _o = env
    with pytest.raises(HTTPException) as err:
        run(ctl.save_policy("default", ctl.PolicyUpdate(idle_threshold_sec=30), emp, db))
    assert err.value.status_code == 403
    with pytest.raises(Exception):
        ctl.PolicyUpdate(idle_threshold_sec=2)
    with pytest.raises(HTTPException) as err:
        run(ctl.save_policy("not-a-user", ctl.PolicyUpdate(idle_threshold_sec=30), admin, db))
    assert err.value.status_code == 404


def test_screenshots_need_both_policy_and_consent(env):
    db, admin, emp, _o = env
    with pytest.raises(HTTPException) as err:
        run(ctl.push_screenshot(shot("agent-Priya"), emp, db))
    assert err.value.status_code == 403  # switched off
    run(ctl.save_policy(emp.id, ctl.PolicyUpdate(screenshots_enabled=True), admin, db))
    state = run(ctl.get_effective_policy(emp, db))
    assert state["consent"]["required"] and not state["screenshots_allowed"]
    with pytest.raises(HTTPException) as err:
        run(ctl.push_screenshot(shot("agent-Priya"), emp, db))
    assert "consent" in err.value.detail
    run(ctl.accept_consent(ctl.ConsentBody(agent_id="agent-Priya"), emp, db))
    assert run(ctl.get_effective_policy(emp, db))["screenshots_allowed"]
    saved = run(ctl.push_screenshot(shot("agent-Priya"), emp, db))
    listed = run(ctl.list_screenshots(None, None, 60, admin, db))["screenshots"]
    assert [s["id"] for s in listed] == [saved["id"]] and "image" not in listed[0]
    assert run(ctl.screenshot_image(saved["id"], admin, db)).body == JPEG
    run(ctl.withdraw_consent(emp, db))  # withdrawing stops screenshots at once
    with pytest.raises(HTTPException):
        run(ctl.push_screenshot(shot("agent-Priya"), emp, db))


def test_screenshot_rejects_other_computers_bad_files_and_staff_viewing(env):
    db, admin, emp, other = env
    run(ctl.save_policy("default", ctl.PolicyUpdate(screenshots_enabled=True), admin, db))
    run(ctl.accept_consent(ctl.ConsentBody(), emp, db))
    with pytest.raises(HTTPException) as err:
        run(ctl.push_screenshot(shot("agent-Raj"), emp, db))  # someone else's computer
    assert err.value.status_code == 404
    bad = ctl.ScreenshotBody(agent_id="agent-Priya", image_base64=base64.b64encode(b"<html>").decode())
    with pytest.raises(HTTPException) as err:
        run(ctl.push_screenshot(bad, emp, db))
    assert err.value.status_code == 400
    with pytest.raises(HTTPException) as err:
        run(ctl.list_screenshots(None, None, 60, emp, db))
    assert err.value.status_code == 403


def test_remote_commands_are_delivered_once_and_gated(env):
    db, admin, emp, other = env
    lock = run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="lock"), admin, db))["command"]
    run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="sync_now"), admin, db))
    with pytest.raises(HTTPException):
        run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="format_disk"), admin, db))
    with pytest.raises(HTTPException) as err:
        run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="lock"), emp, db))
    assert err.value.status_code == 403
    with pytest.raises(HTTPException) as err:
        run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="screenshot_now"), admin, db))
    assert err.value.status_code == 409  # screenshots off
    assert run(ctl.pull_commands("agent-Raj", other, db))["commands"] == []  # not their computer's commands
    got = run(ctl.pull_commands("agent-Priya", emp, db))["commands"]
    assert [c["type"] for c in got] == ["lock", "sync_now"]
    assert run(ctl.pull_commands("agent-Priya", emp, db))["commands"] == []
    run(ctl.command_result(lock["id"], ctl.CommandResult(ok=True), emp, db))
    done = run(ctl.list_commands("agent-Priya", 50, admin, db))["commands"]
    assert {c["status"] for c in done} == {"done", "delivered"}
    with pytest.raises(HTTPException):
        run(ctl.command_result(lock["id"], ctl.CommandResult(), other, db))


def test_remote_lock_can_be_switched_off_per_employee(env):
    db, admin, emp, _o = env
    run(ctl.save_policy(emp.id, ctl.PolicyUpdate(allow_remote_lock=False), admin, db))
    with pytest.raises(HTTPException) as err:
        run(ctl.send_command(ctl.CommandBody(agent_id="agent-Priya", type="lock"), admin, db))
    assert err.value.status_code == 403


def test_agent_report_export_has_every_field_in_excel_and_csv(env):
    db, admin, emp, _o = env
    run(db.desktop_activity.insert_one({"user_id": emp.id, "company_id": "c1", "date": "2026-12-14",
                                        "topApps": [{"name": "chrome", "seconds": 90}], "idleSeconds": 12, "extra_field": "kept"}))
    res = run(da.export_reports("activity", None, None, "xlsx", admin, db))
    from io import BytesIO
    from openpyxl import load_workbook
    ws = load_workbook(BytesIO(res.body)).active
    header = [c.value for c in ws[1]]
    assert {"topApps", "idleSeconds", "extra_field"} <= set(header)
    row = dict(zip(header, [c.value for c in ws[2]]))
    assert row["extra_field"] == "kept" and "chrome" in row["topApps"]
    csv_res = run(da.export_reports("activity", None, None, "csv", admin, db))
    assert b"extra_field" in csv_res.body and csv_res.media_type.startswith("text/csv")
    assert run(da.export_reports("agents", None, None, "json", admin, db))["count"] == 2
