"""Single source of truth for the attendance rules shared by every screen.

Before this module the "is this punch-in late?" rule was written twice (web
punch-in and biometric sync) and the "which days are working days?" rule was
written four times, with Saturday treated differently in each place. Payroll
(see ``salary_reports._compute_salary_report_for_user``) has always treated
Saturday as a normal working day and Sunday as the weekly holiday, so these
helpers follow that policy:

* Sunday is the weekly holiday (``WEEKLY_OFF_WEEKDAY``).
* Every other day, Saturday included, is a working day unless a confirmed
  company holiday falls on it.
* A punch-in is late when it is after ``punch_in_time`` + ``grace_time``
  (defaults 10:30 + 00:10, so after 10:40 AM).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Iterable, Optional

WEEKLY_OFF_WEEKDAY = 6  # Monday=0 ... Sunday=6

DEFAULT_PUNCH_IN_TIME = "10:30"
DEFAULT_GRACE_TIME = "00:10"


def hhmm_to_minutes(value: Optional[str], default: str) -> int:
    """Minutes after midnight for an ``HH:MM`` string; falls back to ``default``
    for a missing or malformed value (``None``, ``""``, ``"abc"``)."""
    for candidate in (value, default):
        try:
            parsed = datetime.strptime(str(candidate).strip(), "%H:%M")
            return parsed.hour * 60 + parsed.minute
        except Exception:
            continue
    return 0


def late_deadline_minutes(user: Optional[dict]) -> int:
    """Minutes after midnight (IST) after which a punch-in counts as late."""
    user = user or {}
    return hhmm_to_minutes(user.get("punch_in_time"), DEFAULT_PUNCH_IN_TIME) + hhmm_to_minutes(
        user.get("grace_time"), DEFAULT_GRACE_TIME
    )


def is_late_punch_in(user: Optional[dict], punch_in_ist: datetime) -> bool:
    """True when ``punch_in_ist`` is after the user's punch-in time + grace.

    A missing / ``None`` / malformed ``punch_in_time`` or ``grace_time`` falls
    back to the company default instead of silently reporting "never late".
    """
    deadline = late_deadline_minutes(user)
    midnight = punch_in_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    return punch_in_ist > midnight + timedelta(minutes=deadline)


def is_weekly_off(day: date) -> bool:
    """True for the automatic weekly holiday (Sunday)."""
    return day.weekday() == WEEKLY_OFF_WEEKDAY


def is_working_day(day: date, holiday_dates: Optional[Iterable[str]] = None) -> bool:
    """Working day = not Sunday and not a confirmed company holiday."""
    if is_weekly_off(day):
        return False
    return day.isoformat() not in set(holiday_dates or ())


def sundays_in_month(year: int, month: int) -> list:
    """ISO dates of every Sunday in the month, in order."""
    import calendar

    last = calendar.monthrange(year, month)[1]
    return [
        date(year, month, d).isoformat()
        for d in range(1, last + 1)
        if is_weekly_off(date(year, month, d))
    ]
