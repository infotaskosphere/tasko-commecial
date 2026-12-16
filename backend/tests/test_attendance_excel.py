"""Attendance Excel export / import.

Round trip (export -> import into another company), validation messages, create vs update vs
unchanged, rules shared with the Attendance page (late after 10:40, Sunday), access control and
the summary sheet. The workbook format must stay identical in Final-Taskosphere-3.
"""
import asyncio
import io
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException, UploadFile
from mongomock_motor import AsyncMongoMockClient
from openpyxl import Workbook, load_workbook

import backend.server  # noqa: F401  (loads api_router before the route modules)
from backend import attendance_excel as ax
try:                                                   # tasko-commecial keeps payroll in its own module
    from backend.server_modules.routes import salary_reports as sr
except ImportError:                                    # Final-Taskosphere-3 keeps it in server.py
    import backend.server as sr
try:
    import backend.attendance_rules  # noqa: F401  (month-summary fields exist only with the shared rules)
    NEW_RULES = True
except ImportError:
    NEW_RULES = False

IST = ZoneInfo("Asia/Kolkata")


def _go(coro):
    try:
        return asyncio.run(coro)
    finally:
        asyncio.set_event_loop(asyncio.new_event_loop())


def _utc(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(timezone.utc)


async def _body(resp) -> bytes:
    out = b""
    async for chunk in resp.body_iterator:
        out += chunk
    return out


USERS = [
    {"id": "u1", "full_name": "Asha Mehta", "email": "asha@x.com", "role": "staff", "employee_code": "E01",
     "punch_in_time": "10:30", "grace_time": "00:10", "punch_out_time": "19:00", "monthly_salary": 30000,
     "departments": ["Audit"]},
    {"id": "u2", "full_name": "Ravi Shah", "email": "ravi@x.com", "role": "staff", "employee_code": "E02",
     "monthly_salary": 20000},
    {"id": "adm", "full_name": "Owner", "email": "owner@x.com", "role": "admin"},
]


def _records():
    ok = {"user_id": "u1", "date": "2026-11-02", "status": "present", "punch_in": _utc(2026, 11, 2, 10, 28),
          "punch_out": _utc(2026, 11, 2, 19, 5), "duration_minutes": 517, "is_late": False,
          "punched_out_early": False, "overtime_minutes": 5, "location_type": "office"}
    late = {"user_id": "u1", "date": "2026-11-03", "status": "present", "punch_in": _utc(2026, 11, 3, 10, 52),
            "punch_out": _utc(2026, 11, 3, 19, 0), "duration_minutes": 488, "is_late": True,
            "punched_out_early": False, "overtime_minutes": 0, "admin_note": "Bus delay"}
    half = {"user_id": "u1", "date": "2026-11-04", "status": "half_day", "is_half_day": True,
            "punch_in": _utc(2026, 11, 4, 10, 30), "punch_out": _utc(2026, 11, 4, 14, 0), "duration_minutes": 210,
            "punched_out_early": True}
    absent = {"user_id": "u1", "date": "2026-11-05", "status": "absent", "auto_marked": True, "duration_minutes": 0}
    leave = {"user_id": "u1", "date": "2026-11-06", "status": "leave", "leave_type": "full_day",
             "leave_reason": "Family function", "duration_minutes": 0}
    wfh = {"user_id": "u2", "date": "2026-11-02", "status": "wfh", "location_type": "wfh",
           "punch_in": _utc(2026, 11, 2, 10, 0), "punch_out": _utc(2026, 11, 2, 19, 0), "duration_minutes": 540}
    return [ok, late, half, absent, leave, wfh]


def _world(monkeypatch, users=USERS, records=None):
    mdb = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(ax, "db", mdb)
    monkeypatch.setattr(sr, "db", mdb)
    _go(mdb.users.insert_many([dict(u) for u in users]))
    rows = [dict(r) for r in (records if records is not None else _records())]
    if rows:
        _go(mdb.attendance.insert_many(rows))
    return mdb


ADMIN = SimpleNamespace(id="adm", role="admin", full_name="Owner", permissions={})


def _export(req, user=ADMIN):
    resp = _go(ax.export_attendance_excel(req, current_user=user))
    return _go(_body(resp)), resp


def _sheet_rows(content, name="Attendance"):
    ws = load_workbook(io.BytesIO(content), data_only=True)[name]
    rows = list(ws.iter_rows(values_only=True))
    return rows[0], [dict(zip(rows[0], r)) for r in rows[1:]]


def _upload(content, name="a.xlsx"):
    return UploadFile(file=io.BytesIO(content), filename=name)


def _import(content, dry=True, name="a.xlsx", existing="update", user=ADMIN):
    return _go(ax.import_attendance_excel(file=_upload(content, name), dry_run="true" if dry else "false",
                                          existing=existing, current_user=user))


def _xlsx(headers, rows, sheet="Attendance"):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(headers)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------------------- export
def test_export_has_every_detail_and_summary_without_salary(monkeypatch):
    _world(monkeypatch)
    content, resp = _export(ax.ExportRequest(month="2026-11", everyone=True))
    assert "attachment" in resp.headers["content-disposition"] and ".xlsx" in resp.headers["content-disposition"]
    head, rows = _sheet_rows(content)
    for needed in ("Employee", "Email", "Date", "Status", "Punch In", "Punch Out", "Duration (min)", "Late",
                   "Early Out", "Half Day", "Leave Type", "Leave Reason", "Admin Note", "Work Location", "Source"):
        assert needed in head
    assert len(rows) == 6
    asha = {r["Date"].date().isoformat(): r for r in rows if r["Email"] == "asha@x.com"}
    assert asha["2026-11-02"]["Punch In"] == datetime(2026, 11, 2, 10, 28)     # shown in IST
    assert asha["2026-11-02"]["Late"] == "No" and asha["2026-11-03"]["Late"] == "Yes"
    assert asha["2026-11-03"]["Admin Note"] == "Bus delay"
    assert asha["2026-11-04"]["Status"] == "Half Day" and asha["2026-11-04"]["Half Day"] == "Yes"
    assert asha["2026-11-05"]["Auto-Marked"] == "Yes"
    assert asha["2026-11-06"]["Leave Reason"] == "Family function"
    assert asha["2026-11-02"]["Day"] == "Mon" and asha["2026-11-02"]["Department"] == "Audit"

    wb = load_workbook(io.BytesIO(content))
    assert wb.sheetnames[0] == "Attendance" and "Info" in wb.sheetnames and "Summary" in wb.sheetnames
    info = {r[0]: r[1] for r in wb["Info"].iter_rows(values_only=True) if r[0]}
    assert info["Format"] == ax.FORMAT_MARKER and info["Format version"] == ax.FORMAT_VERSION

    s_head, s_rows = _sheet_rows(content, "Summary")
    assert not any("salary" in str(h).lower() or "payable" in str(h).lower() for h in s_head)
    a = next(r for r in s_rows if r["Email"] == "asha@x.com")
    assert a["Month"] == "2026-11" and a["Days in month"] == 30
    assert a["Half days"] >= 1
    if NEW_RULES:
        assert a["Sundays / holidays"] >= 5


def test_export_period_and_single_employee_filter(monkeypatch):
    recs = _records() + [{"user_id": "u1", "date": "2026-12-01", "status": "present",
                          "punch_in": _utc(2026, 12, 1, 10, 0), "punch_out": _utc(2026, 12, 1, 19, 0)}]
    _world(monkeypatch, records=recs)
    c1, r1 = _export(ax.ExportRequest(month="2026-11", user_ids=["u2"]))
    _h, rows = _sheet_rows(c1)
    assert [r["Email"] for r in rows] == ["ravi@x.com"]
    assert "Ravi_Shah" in r1.headers["content-disposition"]
    c2, _ = _export(ax.ExportRequest(from_date="2026-11-30", to_date="2026-12-02", everyone=True))
    assert [r["Date"].date().isoformat() for r in _sheet_rows(c2)[1]] == ["2026-12-01"]
    with pytest.raises(HTTPException) as e:
        _export(ax.ExportRequest(from_date="2025-01-01", to_date="2026-12-31"))
    assert e.value.status_code == 400


def test_export_access_rules(monkeypatch):
    _world(monkeypatch)
    staff = SimpleNamespace(id="u2", role="staff", full_name="Ravi", permissions={})
    # staff: only their own rows even when asking for everyone
    _h, rows = _sheet_rows(_export(ax.ExportRequest(month="2026-11", everyone=True), staff)[0])
    assert {r["Email"] for r in rows} == {"ravi@x.com"}
    with pytest.raises(HTTPException) as e:
        _export(ax.ExportRequest(month="2026-11", user_ids=["u1"]), staff)
    assert e.value.status_code == 403
    granted = SimpleNamespace(id="u2", role="staff", full_name="Ravi", permissions={"view_other_attendance": ["u1"]})
    assert len(_sheet_rows(_export(ax.ExportRequest(month="2026-11", user_ids=["u1"]), granted)[0])[1]) == 5


def test_import_and_template_are_admin_only():
    staff = SimpleNamespace(id="u2", role="staff")
    with pytest.raises(HTTPException) as e:
        _go(ax.require_admin()(staff))
    assert e.value.status_code == 403
    for path in ("/attendance/import", "/attendance/import-template"):
        route = next(r for r in ax.router.routes if r.path == path)
        names = [getattr(d.call, "__qualname__", "") for d in route.dependant.dependencies]
        assert any("require_admin" in n for n in names), (path, names)
    export = next(r for r in ax.router.routes if r.path == "/attendance/export-excel")
    assert not any("require_admin" in getattr(d.call, "__qualname__", "") for d in export.dependant.dependencies)


# --------------------------------------------------------------- round trip, both directions
def test_round_trip_into_a_fresh_company_recreates_every_record(monkeypatch):
    _world(monkeypatch)
    content, _ = _export(ax.ExportRequest(month="2026-11", everyone=True))

    # a second company: same people (matched by email) but different internal ids and no attendance yet
    other = [dict(u, id="n" + u["id"]) for u in USERS]
    mdb2 = _world(monkeypatch, users=other, records=[])
    prev = _import(content)
    assert prev["dry_run"] is True and prev["counts"]["create"] == 6 and prev["counts"]["error"] == 0
    assert _go(mdb2.attendance.count_documents({})) == 0                       # preview wrote nothing

    done = _import(content, dry=False)
    assert done["applied"]["create"] == 6 and done["applied"]["failed"] == 0
    got = {(r["user_id"], r["date"]): r for r in _go(mdb2.attendance.find({}, {"_id": 0}).to_list(100))}
    ok = got[("nu1", "2026-11-02")]
    assert ok["status"] == "present" and ok["is_late"] is False and ok["duration_minutes"] == 517
    assert ok["punch_in"].replace(tzinfo=timezone.utc) == _utc(2026, 11, 2, 10, 28)
    assert ok["edited_by"] == "adm" and ok["source"] == "excel"
    assert got[("nu1", "2026-11-03")]["is_late"] is True and got[("nu1", "2026-11-03")]["admin_note"] == "Bus delay"
    assert got[("nu1", "2026-11-04")]["status"] == "half_day" and got[("nu1", "2026-11-04")]["is_half_day"] is True
    assert got[("nu1", "2026-11-05")]["status"] == "absent" and got[("nu1", "2026-11-05")]["punch_in"] is None
    assert got[("nu1", "2026-11-06")]["leave_type"] == "full_day"
    assert got[("nu1", "2026-11-06")]["leave_reason"] == "Family function"
    assert got[("nu2", "2026-11-02")]["status"] == "wfh" and got[("nu2", "2026-11-02")]["location_type"] == "wfh"

    # importing the same file again changes nothing
    again = _import(content)
    assert again["counts"] == {"create": 0, "update": 0, "unchanged": 6, "skip": 0, "error": 0}


def test_export_then_import_into_same_company_is_all_unchanged(monkeypatch):
    _world(monkeypatch)
    content, _ = _export(ax.ExportRequest(month="2026-11", everyone=True))
    out = _import(content)
    assert out["counts"] == {"create": 0, "update": 0, "unchanged": 6, "skip": 0, "error": 0}


# ----------------------------------------------------------------------- update behaviour
def test_edited_cells_update_only_what_changed(monkeypatch):
    mdb = _world(monkeypatch)
    content, _ = _export(ax.ExportRequest(month="2026-11", user_ids=["u1"]))
    wb = load_workbook(io.BytesIO(content))
    ws = wb["Attendance"]
    head = [c.value for c in ws[1]]
    col = {h: i + 1 for i, h in enumerate(head)}
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, col["Date"]).value.date() == date(2026, 11, 5):          # absent -> present
            ws.cell(r, col["Status"]).value = "Present"
            ws.cell(r, col["Punch In"]).value = datetime(2026, 11, 5, 10, 33)
            ws.cell(r, col["Punch Out"]).value = datetime(2026, 11, 5, 19, 10)
            ws.cell(r, col["Late"]).value = None
            ws.cell(r, col["Admin Note"]).value = "Marked by mistake"
    buf = io.BytesIO()
    wb.save(buf)
    prev = _import(buf.getvalue())
    assert prev["counts"]["update"] == 1 and prev["counts"]["unchanged"] == 4
    item = next(i for i in prev["items"] if i["action"] == "update")
    assert item["date"] == "2026-11-05"
    fields = {c["field"] for c in item["changes"]}
    assert {"Status", "Punch In", "Punch Out", "Admin Note"} <= fields

    _import(buf.getvalue(), dry=False)
    rec = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-05"}, {"_id": 0}))
    assert rec["status"] == "present" and rec["auto_marked"] is False
    assert rec["is_late"] is False                          # 10:33 is inside the 10:40 grace limit
    assert rec["duration_minutes"] == 517 and rec["admin_note"] == "Marked by mistake"
    # the other days were not touched
    assert _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-03"}, {"_id": 0}))["is_late"] is True


def test_existing_records_can_be_left_alone(monkeypatch):
    _world(monkeypatch)
    f = _xlsx(["Email", "Date", "Status"], [["asha@x.com", "02-Nov-2026", "Absent"]])
    out = _import(f, existing="skip")
    assert out["counts"]["skip"] == 1 and out["items"][0]["note"].startswith("A record already exists")


# ---------------------------------------------------------------------------- rules + parsing
def test_blank_late_flag_uses_the_shared_late_rule(monkeypatch):
    mdb = _world(monkeypatch, records=[])
    f = _xlsx(["Employee", "Email", "Date", "Status", "Punch In", "Punch Out"], [
        ["Asha", "asha@x.com", "2026-11-02", "Present", "10:40", "7:00 PM"],     # exactly at the limit: on time
        ["Asha", "asha@x.com", "2026-11-03", "Present", "10:41 AM", "19:00"],    # one minute over
        ["Ravi", "ravi@x.com", "2026-11-02", "Present", "10.35", "18:00"],       # default 10:30 + 10, early out < 19:00
    ])
    out = _import(f, dry=False)
    assert out["counts"]["error"] == 0 and out["applied"]["create"] == 3
    g = lambda u, d: _go(mdb.attendance.find_one({"user_id": u, "date": d}, {"_id": 0}))
    assert g("u1", "2026-11-02")["is_late"] is False
    assert g("u1", "2026-11-03")["is_late"] is True
    assert g("u2", "2026-11-02")["is_late"] is False and g("u2", "2026-11-02")["punched_out_early"] is True
    assert g("u1", "2026-11-02")["duration_minutes"] == 500            # 10:40 -> 19:00


def test_validation_messages(monkeypatch):
    _world(monkeypatch, records=[])
    tomorrow_far = (datetime.now(IST).date() + timedelta(days=900)).isoformat()
    f = _xlsx(["Employee", "Email", "Date", "Status", "Punch In", "Punch Out"], [
        ["x", "nobody@x.com", "2026-11-02", "Present", "10:00", "19:00"],          # unknown email
        ["Asha", "asha@x.com", "not a date", "Present", "10:00", "19:00"],          # bad date
        ["Asha", "asha@x.com", "2026-11-03", "Holidayish", "10:00", "19:00"],       # bad status
        ["Asha", "asha@x.com", "2026-11-04", "Present", "19:00", "10:00"],          # out before in
        ["Asha", "asha@x.com", "2026-11-05", "Present", "ten o'clock", "19:00"],    # unreadable time
        ["Asha", "asha@x.com", tomorrow_far, "Present", "10:00", "19:00"],          # absurd future date
        ["Asha", "asha@x.com", "2026-11-06", "Present", "10:00", "19:00"],
        ["Asha", "asha@x.com", "2026-11-06", "Absent", "", ""],                     # duplicate employee + date
        ["Asha", "asha@x.com", "2026-11-08", "Holiday", "", ""],                    # not an attendance record
    ])
    out = _import(f)
    by_row = {i["row"]: i for i in out["items"]}
    assert "No employee with email nobody@x.com" in by_row[2]["errors"][0]
    assert "Date" in by_row[3]["errors"][0]
    assert "not recognised" in by_row[4]["errors"][0]
    assert "before Punch In" in by_row[5]["errors"][0]
    assert "not readable" in by_row[6]["errors"][0]
    assert "outside the allowed range" in by_row[7]["errors"][0]
    assert by_row[8]["action"] == "create"
    assert "row 8" in by_row[9]["errors"][0]
    assert by_row[10]["action"] == "skip"
    assert out["counts"] == {"create": 1, "update": 0, "unchanged": 0, "skip": 1, "error": 7}

    # errors never block the good rows when applying
    done = _import(f, dry=False)
    assert done["applied"]["create"] == 1


def test_absent_and_leave_rows_ignore_punches_and_default_leave_type(monkeypatch):
    mdb = _world(monkeypatch, records=[])
    f = _xlsx(["Email", "Date", "Status", "Punch In", "Leave Type", "Leave Reason"], [
        ["asha@x.com", "2026-11-02", "Absent", "10:00", "", ""],
        ["asha@x.com", "2026-11-03", "Leave", "", "", ""],
        ["asha@x.com", "2026-11-04", "Leave", "", "Half Day Morning", "Dentist"],
    ])
    out = _import(f, dry=False)
    assert out["applied"]["create"] == 3
    assert "ignored" in " ".join(out["items"][0]["warnings"])
    a = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-02"}, {"_id": 0}))
    assert a["punch_in"] is None and a["duration_minutes"] == 0
    b = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-03"}, {"_id": 0}))
    assert b["leave_type"] == "full_day" and b["is_half_day"] is False
    c = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-04"}, {"_id": 0}))
    assert c["leave_type"] == "half_day_morning" and c["is_half_day"] is True and c["leave_reason"] == "Dentist"


def test_matching_by_code_and_unique_name_and_ambiguity(monkeypatch):
    users = USERS + [{"id": "u3", "full_name": "Ravi Shah", "email": "ravi2@x.com", "role": "staff"}]
    _world(monkeypatch, users=users, records=[])
    f = _xlsx(["Employee Code", "Employee", "Date", "Status"], [
        ["E01", "", "2026-11-02", "Absent"],
        ["", "Asha Mehta", "2026-11-03", "Absent"],
        ["", "Ravi Shah", "2026-11-04", "Absent"],          # two Ravis: needs the email
        ["E99", "", "2026-11-05", "Absent"],
    ])
    out = _import(f)
    acts = [i["action"] for i in out["items"]]
    assert acts == ["create", "create", "error", "error"]
    assert "matches 2 employees" in out["items"][2]["errors"][0]
    assert "code E99" in out["items"][3]["errors"][0]


def test_flexible_headers_dates_times_and_csv(monkeypatch):
    mdb = _world(monkeypatch, records=[])
    csv_text = ("Email ID,Attendance Date,Attendance,In Time,Out Time,Remarks\n"
                "asha@x.com,03/11/2026,P,9:55 AM,6:30 PM,from csv\n"
                "asha@x.com,04-Nov-2026,hd,10:30,14:00,\n").encode()
    out = _import(csv_text, dry=False, name="rows.csv")
    assert out["counts"]["error"] == 0 and out["applied"]["create"] == 2
    a = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-03"}, {"_id": 0}))
    assert a["status"] == "present" and a["admin_note"] == "from csv" and a["is_late"] is False
    assert a["punched_out_early"] is True            # 18:30 is before the 19:00 shift end
    b = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-04"}, {"_id": 0}))
    assert b["status"] == "half_day" and b["is_half_day"] is True


def test_excel_native_dates_and_time_fractions(monkeypatch):
    mdb = _world(monkeypatch, records=[])
    f = _xlsx(["Email", "Date", "Status", "Punch In", "Punch Out"], [
        ["asha@x.com", datetime(2026, 11, 9), "Present", 0.4375, 0.8125],      # 10:30 and 19:30 as day fractions
    ])
    out = _import(f, dry=False)
    assert out["counts"]["error"] == 0
    r = _go(mdb.attendance.find_one({"user_id": "u1", "date": "2026-11-09"}, {"_id": 0}))
    assert r["duration_minutes"] == 540 and r["is_late"] is False and r["overtime_minutes"] == 30


def test_file_level_problems_are_plain_errors(monkeypatch):
    _world(monkeypatch, records=[])
    for content, name in ((b"hello", "x.txt.exe"), (b"not a zip", "x.xlsx"),
                          (_xlsx(["Foo", "Bar"], [[1, 2]]), "x.xlsx")):
        with pytest.raises(HTTPException) as e:
            _import(content, name=name)
        assert e.value.status_code == 400 and e.value.detail
    big = _xlsx(["Email", "Date", "Status"], [["asha@x.com", "2026-11-02", "Absent"]])
    with pytest.raises(HTTPException):
        _import(big + b"0" * (ax.MAX_BYTES + 1))


def test_template_reads_back_through_the_importer(monkeypatch):
    _world(monkeypatch, records=[], users=[
        {"id": "u1", "full_name": "Asha Mehta", "email": "asha@example.com", "role": "staff"},
        {"id": "u2", "full_name": "Ravi Shah", "email": "ravi@example.com", "role": "staff"},
        ADMIN.__dict__ | {"email": "o@x.com"}])
    content = ax.template_workbook()
    assert load_workbook(io.BytesIO(content)).sheetnames == ["Attendance", "How to fill"]
    out = _import(content)
    assert out["counts"]["error"] == 0 and out["counts"]["create"] == 4
    assert [i["status"] for i in out["items"]] == ["Present", "Late", "Leave", "Half Day"]


def test_apply_reports_counts(monkeypatch):
    _world(monkeypatch, records=[])
    f = _xlsx(["Email", "Date", "Status"], [["asha@x.com", "2026-11-02", "Absent"]])
    out = _import(f, dry=False)
    assert out["applied"] == {"create": 1, "update": 0, "failed": 0}
