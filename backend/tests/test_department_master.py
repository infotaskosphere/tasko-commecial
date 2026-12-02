"""Admin → Departments: built-ins, custom departments, archive/restore, safe delete."""
import asyncio
import uuid

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402
from fastapi import HTTPException  # noqa: E402

import backend.server  # noqa: F401,E402
from backend import department_master as dm  # noqa: E402
from backend.models import User  # noqa: E402

ADMIN = User.model_validate({"id": "u-admin", "email": "a@x.in", "full_name": "A", "role": "admin"})


@pytest.fixture
def raw(monkeypatch):
    database = AsyncMongoMockClient()[f"dept_{uuid.uuid4().hex[:8]}"]
    monkeypatch.setattr(dm, "db", database)
    return database


def run(coro):
    return asyncio.run(coro)


def codes(rows, active_only=False):
    return [d["code"] for d in rows if d["is_active"] or not active_only]


def test_built_ins_are_listed_with_both_codes(raw):
    rows = run(dm.list_departments(True, ADMIN))["departments"]
    assert codes(rows) == ["GST", "IT", "ACC", "TDS", "ROC", "TM", "MSME", "FEMA", "DSC", "OTHER"]
    it = rows[1]
    assert (it["task_key"], it["full_name"], it["builtin"], it["is_active"]) == ("income_tax", "Income Tax", True, True)


def test_archive_and_restore_a_built_in(raw):
    run(dm.update_department("FEMA", dm.DepartmentPatch(is_active=False), ADMIN))
    active = run(dm.list_departments(False, ADMIN))["departments"]
    assert "FEMA" not in codes(active)
    every = run(dm.list_departments(True, ADMIN))["departments"]
    assert [d for d in every if d["code"] == "FEMA"][0]["is_active"] is False
    # Records tagged FEMA still get a friendly label.
    assert run(dm.department_label_map())["fema"] == "FEMA"
    run(dm.update_department("fema", dm.DepartmentPatch(is_active=True), ADMIN))
    assert "FEMA" in codes(run(dm.list_departments(False, ADMIN))["departments"])
    with pytest.raises(HTTPException) as err:
        run(dm.delete_department("FEMA", ADMIN))
    assert err.value.status_code == 400


def test_rename_and_reorder_a_built_in(raw):
    run(dm.update_department("ACC", dm.DepartmentPatch(full_name="Accounts & Audit", sort_order=-1), ADMIN))
    rows = run(dm.list_departments(True, ADMIN))["departments"]
    assert rows[0]["code"] == "ACC" and rows[0]["full_name"] == "Accounts & Audit"


def test_custom_department_lifecycle(raw):
    created = run(dm.create_department(dm.DepartmentCreate(name="Legal", full_name="Legal & Secretarial"), ADMIN))
    assert (created["code"], created["task_key"], created["builtin"]) == ("LEGAL", "legal", False)
    rows = run(dm.list_departments(False, ADMIN))["departments"]
    assert codes(rows)[-1] == "LEGAL"
    assert {"value": "legal", "label": "Legal"} in run(dm.active_task_departments())

    with pytest.raises(HTTPException) as dup:
        run(dm.create_department(dm.DepartmentCreate(name="legal"), ADMIN))
    assert dup.value.status_code == 409

    # In use by a staff member and a task → delete refused with the reason.
    run(raw.users.insert_one({"id": "s1", "departments": ["LEGAL"]}))
    run(raw.tasks.insert_one({"id": "t1", "category": "legal"}))
    with pytest.raises(HTTPException) as used:
        run(dm.delete_department("LEGAL", ADMIN))
    assert used.value.status_code == 409 and "1 staff" in used.value.detail and "1 tasks" in used.value.detail

    run(raw.users.delete_many({}))
    run(raw.tasks.delete_many({}))
    assert run(dm.delete_department("LEGAL", ADMIN))["deleted"] is True
    assert "LEGAL" not in codes(run(dm.list_departments(True, ADMIN))["departments"])


def test_codes_never_collide_with_built_ins(raw):
    made = run(dm.create_department(dm.DepartmentCreate(name="I.T.", full_name="IT Support"), ADMIN))
    assert made["code"] not in dm.BUILTIN_CODES and made["code"].startswith("I_T")


def test_at_least_one_department_stays_active(raw):
    for d in dm.BUILTIN_DEPARTMENTS[:-1]:
        run(dm.update_department(d["code"], dm.DepartmentPatch(is_active=False), ADMIN))
    with pytest.raises(HTTPException):
        run(dm.update_department("OTHER", dm.DepartmentPatch(is_active=False), ADMIN))


def test_hr_departments_without_a_code_join_the_same_list(raw):
    run(raw.departments.insert_one({"id": "hr-1", "name": "Human Resources", "is_active": True}))
    rows = run(dm.list_departments(True, ADMIN))["departments"]
    hr = [d for d in rows if d["id"] == "hr-1"][0]
    assert (hr["code"], hr["task_key"], hr["builtin"]) == ("HUMAN_RESOURCES", "human_resources", False)
