"""Attendance rules shared by the Attendance page, People Matrix and payroll.

Covers: the single late-punch rule (web + biometric), Saturday as a working day and
Sunday as the weekly holiday (absent job, expected hours, ranking helper), the new
month-summary fields on the salary report, and GET /attendance/month-summary access.
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from mongomock_motor import AsyncMongoMockClient

import backend.server  # noqa: F401  (loads api_router before the route modules)
from backend import attendance_identix as identix
from backend import attendance_rules as rules
from backend.server_modules import attendance_jobs as jobs
from backend.server_modules import helpers
from backend.server_modules.routes import attendance_routes as att_routes
from backend.server_modules.routes import salary_reports as sr

IST = ZoneInfo("Asia/Kolkata")


def _go(coro):
    try:
        return asyncio.run(coro)
    finally:
        asyncio.set_event_loop(asyncio.new_event_loop())


def _ist(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=IST)


# --------------------------------------------------------------------------- late rule
@pytest.mark.parametrize(
    "user,punch,expected",
    [
        ({}, _ist(2026, 11, 3, 10, 40), False),            # exactly at 10:30 + 10 min
        ({}, _ist(2026, 11, 3, 10, 41), True),
        ({}, _ist(2026, 11, 3, 9, 55), False),
        ({"punch_in_time": None, "grace_time": None}, _ist(2026, 11, 3, 10, 45), True),
        ({"punch_in_time": None, "grace_time": None}, _ist(2026, 11, 3, 10, 35), False),
        ({"punch_in_time": "09:30", "grace_time": "00:15"}, _ist(2026, 11, 3, 9, 46), True),
        ({"punch_in_time": "09:30", "grace_time": "00:15"}, _ist(2026, 11, 3, 9, 45), False),
        ({"punch_in_time": "garbage", "grace_time": "??"}, _ist(2026, 11, 3, 10, 41), True),
    ],
)
def test_late_rule_defaults_when_config_missing(user, punch, expected):
    assert rules.is_late_punch_in(user, punch) is expected


def test_web_and_biometric_use_the_same_rule():
    for user in ({}, {"punch_in_time": None, "grace_time": None}, {"punch_in_time": "09:00", "grace_time": "00:05"}):
        for hh, mm in ((8, 59), (9, 5), (9, 6), (10, 39), (10, 41), (11, 0)):
            p = _ist(2026, 11, 3, hh, mm)
            assert att_routes.check_is_late(user, p) == identix._late_for_user(user, p) == rules.is_late_punch_in(user, p)


def test_none_grace_no_longer_means_never_late():
    # Before: a None value raised inside the try block and the web check returned False for everyone.
    assert att_routes.check_is_late({"punch_in_time": "10:30", "grace_time": None}, _ist(2026, 11, 3, 11, 30)) is True


# --------------------------------------------------------------------- working-day rule
def test_saturday_is_a_working_day_and_sunday_is_not():
    sat, sun, mon = date(2026, 12, 12), date(2026, 12, 13), date(2026, 12, 14)
    assert sat.weekday() == 5 and sun.weekday() == 6
    assert rules.is_working_day(sat) and rules.is_working_day(mon)
    assert not rules.is_working_day(sun)
    assert not rules.is_working_day(sat, {"2026-12-12"})  # confirmed company holiday


def test_sundays_in_month():
    assert rules.sundays_in_month(2026, 12) == ["2026-12-06", "2026-12-13", "2026-12-20", "2026-12-27"]
    assert rules.sundays_in_month(2026, 11) == ["2026-11-01", "2026-11-08", "2026-11-15", "2026-11-22", "2026-11-29"]


def test_expected_hours_counts_saturday():
    # Mon 2 Nov .. Sun 8 Nov 2026: Mon-Sat = 6 days of 8.5h
    assert helpers._expected_hours_pure("2026-11-02", "2026-11-08", "10:30", "19:00", set()) == 51.0
    # a holiday on Saturday removes that day
    assert helpers._expected_hours_pure("2026-11-02", "2026-11-08", "10:30", "19:00", {"2026-11-07"}) == 42.5


@pytest.fixture
def absent_world(monkeypatch):
    mdb = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(jobs, "db", mdb)
    _go(mdb.users.insert_many([
        {"id": "u1", "full_name": "A", "is_active": True, "status": "active"},
        {"id": "u2", "full_name": "B", "is_active": True, "status": "active"},
    ]))
    return mdb


def test_absent_job_marks_saturday_but_skips_sunday(absent_world):
    sat = _go(jobs._mark_absent_for_date("2026-12-12"))
    assert sat["skipped"] is False and sat["marked"] == 2
    sun = _go(jobs._mark_absent_for_date("2026-12-13"))
    assert sun["skipped"] is True and "Sunday" in sun["reason"]
    assert _go(absent_world.attendance.count_documents({"date": "2026-12-13"})) == 0


def test_targeted_mark_absent_on_saturday_works(absent_world):
    res = _go(jobs._mark_absent_for_date("2026-12-12", target_user_id="u1", actor_user_id="admin"))
    assert res["marked"] == 1


# ----------------------------------------------------------------- salary / month summary
def _punch(y, m, d, hin, min_, hout=19, mout=0, late=False):
    return {
        "punch_in": _ist(y, m, d, hin, min_).astimezone(timezone.utc),
        "punch_out": _ist(y, m, d, hout, mout).astimezone(timezone.utc),
        "is_late": late,
        "status": "present",
    }


@pytest.fixture
def payroll_world(monkeypatch):
    """November 2026 (30 days; Sundays 1, 8, 15, 22, 29) for one salaried user."""
    mdb = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(sr, "db", mdb)
    user = {"id": "u1", "full_name": "Asha", "email": "a@x.com", "role": "staff",
            "monthly_salary": 30000, "punch_in_time": "10:30", "grace_time": "00:10"}
    _go(mdb.users.insert_one(dict(user)))
    recs = []
    d = date(2026, 11, 1)
    while d <= date(2026, 11, 30):
        if d.weekday() != 6:
            r = {"user_id": "u1", "date": d.isoformat(), **_punch(d.year, d.month, d.day, 10, 28)}
            if d.day == 3:
                r = {"user_id": "u1", "date": d.isoformat(), **_punch(2026, 11, 3, 10, 45, late=True)}   # late only
            elif d.day == 4:
                r = {"user_id": "u1", "date": d.isoformat(), **_punch(2026, 11, 4, 10, 28, hout=17, mout=30)}  # early only
            elif d.day == 5:
                r = {"user_id": "u1", "date": d.isoformat(), **_punch(2026, 11, 5, 10, 50, hout=17, mout=0, late=True)}  # both
            elif d.day == 6:
                r = {"user_id": "u1", "date": d.isoformat(), "status": "half_day", "is_half_day": True}
            recs.append(r)
        d += timedelta(days=1)
    _go(mdb.attendance.insert_many(recs))
    return mdb, user


def test_month_summary_fields_add_up(payroll_world):
    _, user = payroll_world
    rep = _go(sr._compute_salary_report_for_user(user, 2026, 11, {}))
    assert rep["month_total_days"] == 30
    assert rep["month_off_days"] == 5 and rep["month_working_days"] == 25
    assert rep["sunday_dates"][0] == "2026-11-01" and len(rep["sunday_dates"]) == 5
    assert rep["present_days"] == 21
    assert rep["half_days"] == 1                   # explicit half day only (unchanged field)
    assert rep["punch_half_days"] == 2             # late-only + early-out-only
    assert rep["punch_absent_days"] == 1           # late + early-out on the same day
    assert rep["half_day_total"] == 3
    assert rep["absent_total"] == 1
    assert rep["holiday_days"] == 5
    assert rep["total_deduction_days"] == 2.5      # 0.5 + 0.5 + 1 + 0.5: salary rule unchanged
    assert (rep["present_days"] + rep["half_day_total"] + rep["absent_total"] + rep["holiday_days"]
            == (date(2026, 11, 30) - date(2026, 11, 1)).days + 1)


def test_confirmed_saturday_holiday_is_an_off_day(payroll_world):
    _, user = payroll_world
    holidays = {"2026-11-14": {"date": "2026-11-14", "name": "Festival", "type": "full"}}
    rep = _go(sr._compute_salary_report_for_user(user, 2026, 11, holidays))
    assert rep["month_off_days"] == 6 and rep["month_working_days"] == 24
    assert rep["holiday_days"] == 6


def test_missing_saturday_record_counts_as_absent(payroll_world):
    mdb, user = payroll_world
    _go(mdb.attendance.delete_one({"user_id": "u1", "date": "2026-11-07"}))   # a Saturday
    rep = _go(sr._compute_salary_report_for_user(user, 2026, 11, {}))
    assert rep["absent_total"] == 2
    assert rep["total_deduction_days"] == 3.5


def test_month_summary_endpoint_hides_salary_and_checks_access(payroll_world, monkeypatch):
    mdb, _ = payroll_world
    _go(mdb.users.insert_one({"id": "u2", "full_name": "Bob", "role": "staff", "monthly_salary": 10000}))

    admin = SimpleNamespace(id="adm", role="admin", permissions={})
    staff = SimpleNamespace(id="u2", role="staff", permissions={})

    out = _go(sr.get_attendance_month_summary(user_id="u1", month="2026-11", current_user=admin))
    for hidden in ("monthly_salary", "per_day_salary", "deduction_amount", "payable_salary"):
        assert hidden not in out
    assert out["half_day_total"] == 3 and out["month_working_days"] == 25 and len(out["days"]) == 30

    # a staff member sees their own month, never someone else's without the permission
    own = _go(sr.get_attendance_month_summary(user_id=None, month="2026-11", current_user=staff))
    assert own["user_id"] == "u2"
    with pytest.raises(HTTPException) as exc:
        _go(sr.get_attendance_month_summary(user_id="u1", month="2026-11", current_user=staff))
    assert exc.value.status_code == 403

    granted = SimpleNamespace(id="u2", role="staff", permissions={"view_other_attendance": ["u1"]})
    ok = _go(sr.get_attendance_month_summary(user_id="u1", month="2026-11", current_user=granted))
    assert ok["user_id"] == "u1"


def test_manager_needs_permission_and_team_scope(payroll_world, monkeypatch):
    async def fake_team(_id):
        return ["u1"]

    monkeypatch.setattr(sr, "get_team_user_ids", fake_team)
    no_perm = SimpleNamespace(id="m1", role="manager", permissions={})
    with pytest.raises(HTTPException):
        _go(sr.get_attendance_month_summary(user_id="u1", month="2026-11", current_user=no_perm))
    with_perm = SimpleNamespace(id="m1", role="manager", permissions={"can_view_attendance": True})
    assert _go(sr.get_attendance_month_summary(user_id="u1", month="2026-11", current_user=with_perm))["user_id"] == "u1"
    with pytest.raises(HTTPException):
        _go(sr.get_attendance_month_summary(user_id="outsider", month="2026-11", current_user=with_perm))


def test_bad_month_is_rejected(payroll_world):
    admin = SimpleNamespace(id="adm", role="admin", permissions={})
    with pytest.raises(HTTPException) as exc:
        _go(sr.get_attendance_month_summary(user_id="u1", month="2026-13", current_user=admin))
    assert exc.value.status_code == 400
