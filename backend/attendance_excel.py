"""Attendance → Excel export and Excel → Attendance import.

Identical in tasko-commecial and Final-Taskosphere-3, so a workbook exported by one app imports
into the other (same sheets, headers and format marker).

Export   POST /attendance/export-excel
    One workbook:
      Attendance  one row per employee per day: employee, email, code, department, date, day,
                  status, punch in / out (IST), duration, late, early out, half day, leave type
                  and reason, overtime, work location, geofence result, punch locations,
                  auto-marked, source / device, proof note, admin note, who edited and when.
      Summary     per employee per month, counted by the payroll rules (present, half days
                  including late / early-out half days, absent, late, early out, Sundays and
                  holidays, deduction days). Never contains salary figures.
      Holidays    declared holidays inside the period.
      Info        format marker, period, who exported, counts, import instructions.

Import   GET  /attendance/import-template     blank template with examples
         POST /attendance/import              preview (dry_run, the default) or apply
    The Attendance sheet is read back: employees are matched by Email (or Employee Code, or a
    unique Employee name); every row is checked; then, per employee and date, a record is
    created or updated exactly like the admin "edit attendance" action. Columns that cannot be
    imported (Day, Hours, Edited by …) are ignored. Administrators only.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel

from backend.dependencies import db, get_current_user, get_team_user_ids, get_user_permissions, require_admin
from backend.models import User
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Attendance Excel"])

IST = ZoneInfo("Asia/Kolkata")
FORMAT_MARKER = "TASKOSPHERE_ATTENDANCE_EXPORT"
FORMAT_VERSION = 1
SHEET = "Attendance"
MAX_ROWS = 20000
MAX_BYTES = 15 * 1024 * 1024
MAX_RANGE_DAYS = 366
MAX_SUMMARY_PEOPLE = 300

NAVY = "0D3B66"
STATUS_LABELS = {"present": "Present", "absent": "Absent", "half_day": "Half Day", "leave": "Leave", "late": "Late", "wfh": "WFH"}
STATUS_FILLS = {"present": "DCFCE7", "absent": "FEE2E2", "half_day": "EDE9FE", "leave": "FEE2E2", "late": "FFEDD5", "wfh": "E0F2FE"}
STATUS_KEYS = {
    "present": "present", "p": "present", "attended": "present", "office": "present",
    "absent": "absent", "a": "absent", "ab": "absent",
    "halfday": "half_day", "half": "half_day", "hd": "half_day", "h": "half_day",
    "leave": "leave", "l": "leave", "onleave": "leave", "fulldayleave": "leave", "cl": "leave", "sl": "leave", "pl": "leave",
    "late": "late", "latearrival": "late",
    "wfh": "wfh", "workfromhome": "wfh", "remote": "wfh",
}
NON_WORKING_STATUS = {"holiday", "weeklyoff", "weekoff", "sunday", "off", "publicholiday", "wo"}
LEAVE_TYPES = {"full_day", "half_day_morning", "half_day_afternoon", "early_leave"}
HALF_LEAVE_TYPES = {"half_day_morning", "half_day_afternoon"}

# key, header, width, kind (text | date | datetime | int | num | bool)
COLUMNS: List[Tuple[str, str, int, str]] = [
    ("employee_name", "Employee", 24, "text"),
    ("email", "Email", 30, "text"),
    ("employee_code", "Employee Code", 14, "text"),
    ("department", "Department", 18, "text"),
    ("date", "Date", 13, "date"),
    ("day", "Day", 6, "text"),
    ("status", "Status", 11, "text"),
    ("punch_in", "Punch In", 20, "datetime"),
    ("punch_out", "Punch Out", 20, "datetime"),
    ("duration_minutes", "Duration (min)", 13, "int"),
    ("hours", "Hours", 8, "num"),
    ("is_late", "Late", 7, "bool"),
    ("punched_out_early", "Early Out", 10, "bool"),
    ("is_half_day", "Half Day", 9, "bool"),
    ("leave_type", "Leave Type", 18, "text"),
    ("leave_reason", "Leave Reason", 28, "text"),
    ("early_leave_time", "Early Leave Time", 14, "text"),
    ("overtime_minutes", "Overtime (min)", 13, "int"),
    ("location_type", "Work Location", 13, "text"),
    ("location_verified", "Location Verified", 15, "bool"),
    ("punch_in_location", "Punch-In Location", 30, "text"),
    ("punch_out_location", "Punch-Out Location", 30, "text"),
    ("auto_marked", "Auto-Marked", 11, "bool"),
    ("source", "Source", 11, "text"),
    ("device_name", "Device", 16, "text"),
    ("proof_note", "Proof Note", 26, "text"),
    ("admin_note", "Admin Note", 28, "text"),
    ("edited_by", "Edited By", 20, "text"),
    ("edited_at", "Edited At", 20, "datetime"),
]
HEADERS = {k: h for k, h, _w, _t in COLUMNS}
KINDS = {k: t for k, _h, _w, t in COLUMNS}
# Written by the export for reading only; an import ignores them.
READ_ONLY = {"day", "hours", "edited_by", "edited_at", "source", "device_name", "proof_note", "auto_marked",
             "punch_in_location", "punch_out_location", "department", "location_verified"}

ALIASES: Dict[str, Tuple[str, ...]] = {
    "employee_name": ("employee", "employeename", "name", "fullname", "staff", "staffname", "member"),
    "email": ("email", "emailid", "emailaddress", "loginemail", "mail"),
    "employee_code": ("employeecode", "empcode", "employeeid", "empid", "staffcode", "code"),
    "department": ("department", "dept"),
    "date": ("date", "attendancedate", "workdate"),
    "day": ("day", "weekday"),
    "status": ("status", "attendance", "attendancestatus"),
    "punch_in": ("punchin", "punchintime", "in", "intime", "checkin", "checkintime", "login", "timein"),
    "punch_out": ("punchout", "punchouttime", "out", "outtime", "checkout", "checkouttime", "logout", "timeout"),
    "duration_minutes": ("durationmin", "durationminutes", "duration", "minutes", "workedminutes"),
    "hours": ("hours", "hoursworked", "workinghours"),
    "is_late": ("late", "islate", "latearrival"),
    "punched_out_early": ("earlyout", "earlyoutflag", "punchedoutearly", "leftearly"),
    "is_half_day": ("halfday", "ishalfday"),
    "leave_type": ("leavetype", "typeofleave"),
    "leave_reason": ("leavereason", "reason"),
    "early_leave_time": ("earlyleavetime", "earlyleaveat"),
    "overtime_minutes": ("overtimemin", "overtimeminutes", "overtime"),
    "location_type": ("worklocation", "locationtype", "workmode"),
    "location_verified": ("locationverified", "geofence"),
    "punch_in_location": ("punchinlocation",),
    "punch_out_location": ("punchoutlocation",),
    "auto_marked": ("automarked", "automarkedabsent"),
    "source": ("source",),
    "device_name": ("device", "devicename"),
    "proof_note": ("proofnote",),
    "admin_note": ("adminnote", "note", "notes", "remarks", "remark", "comment", "comments"),
    "edited_by": ("editedby",),
    "edited_at": ("editedat",),
}
HEAD_KEY = {alias: field for field, names in ALIASES.items() for alias in names}


class ImportFileError(Exception):
    """The file cannot be read at all (wrong type, too large, no Attendance sheet)."""


# ──────────────────────────────────────────────────────────────────────────────────────────
# small helpers
# ──────────────────────────────────────────────────────────────────────────────────────────
def _key(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _as_utc(v: Any) -> Optional[datetime]:
    """A stored timestamp (aware, naive-UTC from Mongo, or ISO text) as an aware UTC datetime."""
    if v is None or v == "":
        return None
    try:
        if isinstance(v, datetime):
            dt = v
        else:
            dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except Exception:
        return None


def _to_ist_naive(v: Any) -> Optional[datetime]:
    """IST wall-clock time to the nearest second (Excel keeps fractions of a second as float noise)."""
    dt = _as_utc(v)
    if not dt:
        return None
    dt = (dt + timedelta(milliseconds=500)).replace(microsecond=0)
    return dt.astimezone(IST).replace(tzinfo=None)


def _place(v: Any) -> str:
    """'lat, lng (address)' from a stored location dict."""
    if not isinstance(v, dict):
        return _text(v)
    lat, lng = v.get("latitude", v.get("lat")), v.get("longitude", v.get("lng"))
    parts = []
    if lat is not None and lng is not None:
        parts.append(f"{lat}, {lng}")
    addr = v.get("address") or v.get("name")
    if addr:
        parts.append(f"({addr})")
    return " ".join(parts)


def _yes(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    s = _key(v)
    if s in ("yes", "y", "true", "1", "t", "late", "on", "x", "tick"):
        return True
    if s in ("no", "n", "false", "0", "f", "off"):
        return False
    return None


def _date(v: Any) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _text(v)
    if not s:
        return None
    s = s.split("T")[0] if re.match(r"^\d{4}-\d{2}-\d{2}T", s) else s
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y",
                "%d-%m-%y", "%d/%m/%y", "%b %d, %Y", "%a, %b %d, %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


_TIME_RE = re.compile(r"^(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?\s*([ap]\.?m\.?)?$", re.I)


def _clock(v: Any) -> Optional[time]:
    """A time of day from a time cell, an Excel day-fraction or text such as 10:28, 10.28 am, 18:05:30."""
    if isinstance(v, datetime):
        return v.time().replace(microsecond=0)
    if isinstance(v, time):
        return v.replace(microsecond=0)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= float(v) < 1:
        secs = int(round(float(v) * 86400))
        return time(secs // 3600 % 24, secs // 60 % 60, secs % 60)
    m = _TIME_RE.match(_text(v))
    if not m:
        return None
    h, mi, se, ap = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "").lower().replace(".", "")
    if ap:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap == "pm" else 0)
    if h > 23 or mi > 59 or se > 59:
        return None
    return time(h, mi, se)


def _stamp(v: Any, on: date) -> Tuple[Optional[datetime], Optional[str]]:
    """(aware UTC datetime, error) for a Punch In / Out cell. A bare time uses the row date; times are IST."""
    if _blank(v):
        return None, None
    naive: Optional[datetime] = None
    if isinstance(v, datetime):
        naive = v
    else:
        s = _text(v)
        if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}", s):
            try:
                naive = datetime.fromisoformat(s.replace("Z", ""))
            except ValueError:
                naive = None
        elif re.match(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\s+\d", s):
            d, _, t = s.partition(" ")
            dd, tt = _date(d), _clock(t.strip())
            naive = datetime.combine(dd, tt) if dd and tt else None
    if naive is None:
        t = _clock(v)
        if t is None:
            return None, f"Time '{_text(v)}' is not readable (use e.g. 10:28 or 10:28 AM)"
        naive = datetime.combine(on, t)
    naive = (naive + timedelta(milliseconds=500)).replace(microsecond=0)
    if naive.tzinfo is not None:
        return naive.astimezone(timezone.utc), None
    return naive.replace(tzinfo=IST).astimezone(timezone.utc), None


def _int(v: Any) -> Optional[int]:
    if _blank(v):
        return None
    try:
        return int(round(float(str(v).replace(",", ""))))
    except ValueError:
        return None


def _late_rule(user: dict, punch_in_ist: datetime) -> bool:
    """Late = after punch-in time + grace (defaults 10:30 + 00:10). Uses the app's shared rule when it has one."""
    try:
        from backend.attendance_rules import is_late_punch_in

        return is_late_punch_in(user, punch_in_ist)
    except ImportError:
        pass
    def mins(value: Any, default: str) -> int:
        for cand in (value, default):
            try:
                t = datetime.strptime(str(cand).strip(), "%H:%M")
                return t.hour * 60 + t.minute
            except Exception:
                continue
        return 0
    deadline = mins(user.get("punch_in_time"), "10:30") + mins(user.get("grace_time"), "00:10")
    midnight = punch_in_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    return punch_in_ist > midnight + timedelta(minutes=deadline)


def _shift_end(user: dict, on: datetime) -> datetime:
    try:
        t = datetime.strptime(str(user.get("punch_out_time") or "19:00"), "%H:%M")
    except ValueError:
        t = datetime.strptime("19:00", "%H:%M")
    return on.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)


# ──────────────────────────────────────────────────────────────────────────────────────────
# export
# ──────────────────────────────────────────────────────────────────────────────────────────
_THIN = Side(style="thin", color="D5DCE6")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = PatternFill("solid", fgColor=NAVY)
_HEAD_FONT = Font(bold=True, color="FFFFFF", size=10)


def _style_header(ws, row: int, count: int) -> None:
    for c in range(1, count + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill, cell.font, cell.border = _HEAD_FILL, _HEAD_FONT, _BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 28


def _record_row(rec: dict, person: dict, names: Dict[str, str]) -> Dict[str, Any]:
    status = rec.get("status") or ("present" if rec.get("punch_in") else "absent")
    d = _date(rec.get("date"))
    pin, pout = _to_ist_naive(rec.get("punch_in")), _to_ist_naive(rec.get("punch_out"))
    minutes = rec.get("duration_minutes")
    if minutes is None and pin and pout:
        minutes = max(0, int((pout - pin).total_seconds() // 60))
    proof = rec.get("proof") if isinstance(rec.get("proof"), dict) else {}
    depts = person.get("departments") or person.get("department") or ""
    if isinstance(depts, (list, tuple)):
        depts = ", ".join(str(x) for x in depts if x)
    return {
        "employee_name": person.get("full_name") or person.get("name") or "",
        "email": person.get("email") or "",
        "employee_code": person.get("employee_code") or "",
        "department": depts,
        "date": d,
        "day": d.strftime("%a") if d else "",
        "status": STATUS_LABELS.get(status, str(status).replace("_", " ").title()),
        "punch_in": pin,
        "punch_out": pout,
        "duration_minutes": minutes,
        "hours": round(minutes / 60, 2) if isinstance(minutes, (int, float)) else None,
        "is_late": bool(rec.get("is_late")),
        "punched_out_early": bool(rec.get("punched_out_early")),
        "is_half_day": bool(rec.get("is_half_day") or status == "half_day"),
        "leave_type": rec.get("leave_type") or "",
        "leave_reason": rec.get("leave_reason") or "",
        "early_leave_time": rec.get("early_leave_time") or "",
        "overtime_minutes": rec.get("overtime_minutes"),
        "location_type": rec.get("location_type") or "",
        "location_verified": (None if rec.get("location_verified") is None else bool(rec.get("location_verified"))),
        "punch_in_location": _place(rec.get("location")),
        "punch_out_location": _place(rec.get("punch_out_location")),
        "auto_marked": bool(rec.get("auto_marked")),
        "source": rec.get("source") or "",
        "device_name": rec.get("device_name") or "",
        "proof_note": proof.get("note") or "",
        "admin_note": rec.get("admin_note") or "",
        "edited_by": names.get(str(rec.get("edited_by") or ""), rec.get("edited_by") or ""),
        "edited_at": _to_ist_naive(rec.get("edited_at")),
    }


def build_workbook(records: Iterable[dict], people: Dict[str, dict], holidays: List[dict], summaries: List[dict],
                   meta: Dict[str, Any]) -> bytes:
    names = {uid: (p.get("full_name") or p.get("email") or uid) for uid, p in people.items()}
    rows = []
    for rec in records:
        rows.append(_record_row(rec, people.get(str(rec.get("user_id")), {}), names))
    rows.sort(key=lambda r: ((r["employee_name"] or "").lower(), r["date"] or date.min))

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    for c, (_k, header, width, _t) in enumerate(COLUMNS, 1):
        ws.cell(row=1, column=c, value=header)
        ws.column_dimensions[get_column_letter(c)].width = width
    _style_header(ws, 1, len(COLUMNS))
    for r, row in enumerate(rows, 2):
        status_key = _key(row["status"])
        fill = PatternFill("solid", fgColor=STATUS_FILLS.get(STATUS_KEYS.get(status_key, ""), "FFFFFF"))
        for c, (k, _h, _w, kind) in enumerate(COLUMNS, 1):
            v = row.get(k)
            if kind == "bool":
                v = "" if v is None else ("Yes" if v else "No")
            cell = ws.cell(row=r, column=c, value=v)
            cell.border = _BORDER
            if kind == "date":
                cell.number_format = "dd-mmm-yyyy"
            elif kind == "datetime":
                cell.number_format = "dd-mmm-yyyy hh:mm AM/PM"
            elif kind == "num":
                cell.number_format = "0.00"
            if k == "status":
                cell.fill, cell.font = fill, Font(bold=True)
    ws.freeze_panes = "F2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(len(rows), 1) + 1}"

    if summaries:
        s = wb.create_sheet("Summary")
        cols = [("Employee", 24), ("Email", 30), ("Month", 10), ("Days in month", 13), ("Sundays / holidays", 17),
                ("Working days", 13), ("Present (full days)", 17), ("Half days", 10), ("Absent", 9),
                ("Late logins", 11), ("Early outs", 11), ("Deduction days", 14)]
        for c, (h, w) in enumerate(cols, 1):
            s.cell(row=1, column=c, value=h)
            s.column_dimensions[get_column_letter(c)].width = w
        _style_header(s, 1, len(cols))
        for r, x in enumerate(summaries, 2):
            vals = [x.get("full_name"), x.get("email"), x.get("month"), x.get("month_total_days"),
                    x.get("month_off_days"), x.get("month_working_days"), x.get("present_days"),
                    x.get("half_day_total"), x.get("absent_total"), x.get("late_days"), x.get("early_out_days"),
                    x.get("total_deduction_days")]
            for c, v in enumerate(vals, 1):
                s.cell(row=r, column=c, value=v).border = _BORDER
        s.freeze_panes = "A2"

    if holidays:
        h = wb.create_sheet("Holidays")
        for c, (hd, w) in enumerate((("Date", 14), ("Holiday", 32), ("Type", 12), ("Status", 12)), 1):
            h.cell(row=1, column=c, value=hd)
            h.column_dimensions[get_column_letter(c)].width = w
        _style_header(h, 1, 4)
        for r, x in enumerate(sorted(holidays, key=lambda z: z.get("date") or ""), 2):
            d = _date(x.get("date"))
            h.cell(row=r, column=1, value=d).number_format = "dd-mmm-yyyy"
            h.cell(row=r, column=2, value=x.get("name") or "")
            h.cell(row=r, column=3, value="Half Day" if x.get("type") == "half_day" else "Full Day")
            h.cell(row=r, column=4, value=str(x.get("status") or "").title())

    info = wb.create_sheet("Info")
    info.column_dimensions["A"].width = 26
    info.column_dimensions["B"].width = 90
    lines = [
        ("Format", FORMAT_MARKER), ("Format version", FORMAT_VERSION), ("Exported on", meta.get("exported_on", "")),
        ("Exported by", meta.get("exported_by", "")), ("Period", meta.get("period", "")),
        ("Employees", meta.get("employees", "")), ("Attendance rows", len(rows)), ("", ""),
        ("Re-importing this file", "Attendance > Import Excel. Rows are matched by Email and Date; changed rows update the "
                                   "existing record, new rows are added, identical rows are left alone."),
        ("Times", "All times are Indian Standard Time (IST). A time without a date uses the Date column."),
        ("Status values", "Present, Absent, Half Day, Leave, Late, WFH. Late = Present with the Late flag."),
        ("Ignored on import", "Day, Hours, Department, Location Verified, Punch locations, Auto-Marked, Source, Device, "
                              "Proof Note, Edited By, Edited At. Proof photos and documents are not exported."),
    ]
    for r, (a, b) in enumerate(lines, 1):
        info.cell(row=r, column=1, value=a).font = Font(bold=True)
        info.cell(row=r, column=2, value=b).alignment = Alignment(wrap_text=True, vertical="top")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def template_workbook() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    cols = [k for k, *_ in COLUMNS if k not in READ_ONLY or k in ("day",)]
    cols = ["employee_name", "email", "date", "status", "punch_in", "punch_out", "is_late", "is_half_day",
            "leave_type", "leave_reason", "location_type", "admin_note"]
    widths = {k: w for k, _h, w, _t in COLUMNS}
    for c, k in enumerate(cols, 1):
        ws.cell(row=1, column=c, value=HEADERS[k])
        ws.column_dimensions[get_column_letter(c)].width = widths[k]
    _style_header(ws, 1, len(cols))
    ex = [
        ["Asha Mehta", "asha@example.com", date(2026, 12, 1), "Present", "10:28 AM", "7:02 PM", "No", "No", "", "", "office", ""],
        ["Asha Mehta", "asha@example.com", date(2026, 12, 2), "Late", "10:52 AM", "7:00 PM", "Yes", "No", "", "", "office", "Bus delay"],
        ["Asha Mehta", "asha@example.com", date(2026, 12, 3), "Leave", "", "", "", "", "full_day", "Family function", "", ""],
        ["Ravi Shah", "ravi@example.com", date(2026, 12, 1), "Half Day", "10:30 AM", "2:00 PM", "", "Yes", "", "", "office", ""],
    ]
    for r, row in enumerate(ex, 2):
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=c, value=v)
            if isinstance(v, date):
                cell.number_format = "dd-mmm-yyyy"
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to fill")
    help_ws.column_dimensions["A"].width = 24
    help_ws.column_dimensions["B"].width = 100
    notes = [
        ("Required", "Date, plus Email (or Employee Code, or a unique Employee name) to find the person."),
        ("Status", "Present, Absent, Half Day, Leave, Late or WFH. Late is Present with the Late flag."),
        ("Punch In / Out", "IST. Write 10:28, 10:28 AM or a full date and time. Leave blank for Absent and Leave."),
        ("Late / Half Day", "Yes or No. If Late is blank it is worked out from the employee's punch-in time and grace time."),
        ("Leave Type", "full_day, half_day_morning, half_day_afternoon or early_leave (blank = full_day)."),
        ("Existing records", "A date that already has a record is updated with what you filled in; blank cells keep the old value."),
        ("Other columns", "You can also import a full export of this page: the extra columns are read or ignored as noted on its Info sheet."),
    ]
    for r, (a, b) in enumerate(notes, 1):
        help_ws.cell(row=r, column=1, value=a).font = Font(bold=True)
        help_ws.cell(row=r, column=2, value=b).alignment = Alignment(wrap_text=True, vertical="top")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ──────────────────────────────────────────────────────────────────────────────────────────
# import: read, validate, plan, apply
# ──────────────────────────────────────────────────────────────────────────────────────────
def _sheets(filename: str, content: bytes) -> List[Tuple[str, List[List[Any]]]]:
    name = (filename or "").lower()
    if len(content) > MAX_BYTES:
        raise ImportFileError("The file is larger than 15 MB. Split it into months and import them one by one.")
    if name.endswith(".csv") or name.endswith(".txt"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1")
        return [("CSV", [list(r) for r in csv.reader(io.StringIO(text))])]
    if not (name.endswith(".xlsx") or name.endswith(".xlsm")):
        raise ImportFileError("Upload an Excel file (.xlsx) or a CSV file.")
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ImportFileError(f"The Excel file could not be opened ({exc.__class__.__name__}).")
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        out.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
    return out


def _header_row(rows: List[List[Any]]) -> Optional[int]:
    for i, row in enumerate(rows[:15]):
        keys = {HEAD_KEY.get(_key(c)) for c in row if not _blank(c)}
        if "date" in keys and ({"email", "employee_name", "employee_code"} & keys):
            return i
    return None


def read_file(filename: str, content: bytes) -> Dict[str, Any]:
    sheets = _sheets(filename, content)
    ordered = sorted(sheets, key=lambda s: 0 if _key(s[0]) == "attendance" else 1)
    for title, rows in ordered:
        h = _header_row(rows)
        if h is None:
            continue
        heads = [HEAD_KEY.get(_key(c)) if not _blank(c) else None for c in rows[h]]
        ignored = [str(c).strip() for c, f in zip(rows[h], heads) if not _blank(c) and f is None]
        data = []
        for n, row in enumerate(rows[h + 1:], start=h + 2):
            if all(_blank(c) for c in row):
                continue
            rec: Dict[str, Any] = {}
            for f, v in zip(heads, row):
                if f and f not in rec:
                    rec[f] = v
            data.append((n, rec))
        if len(data) > MAX_ROWS:
            raise ImportFileError(f"The sheet has {len(data)} rows; the limit is {MAX_ROWS}. Import it in parts.")
        return {"sheet": title, "rows": data, "ignored_columns": ignored,
                "columns": [HEADERS[f] for f in heads if f]}
    raise ImportFileError("No sheet with a Date column and an Email (or Employee) column was found. "
                          "Download the template and copy your rows into it.")


def _index_people(users: List[dict]) -> Dict[str, Any]:
    by_email, by_code, by_name = {}, {}, {}
    for u in users:
        if u.get("email"):
            by_email[str(u["email"]).strip().lower()] = u
        if u.get("employee_code"):
            by_code[_key(u["employee_code"])] = u
        nm = _key(u.get("full_name"))
        if nm:
            by_name.setdefault(nm, []).append(u)
    return {"email": by_email, "code": by_code, "name": by_name}


def _find_person(raw: Dict[str, Any], idx: Dict[str, Any]) -> Tuple[Optional[dict], Optional[str]]:
    email = _text(raw.get("email")).lower()
    if email:
        u = idx["email"].get(email)
        return (u, None) if u else (None, f"No employee with email {email}")
    code = _key(raw.get("employee_code"))
    if code:
        u = idx["code"].get(code)
        return (u, None) if u else (None, f"No employee with code {_text(raw.get('employee_code'))}")
    name = _key(raw.get("employee_name"))
    if name:
        hits = idx["name"].get(name) or []
        if len(hits) == 1:
            return hits[0], None
        return (None, f"Name '{_text(raw.get('employee_name'))}' matches {len(hits)} employees; add the Email") if hits else \
               (None, f"No employee named {_text(raw.get('employee_name'))}")
    return None, "Email (or Employee Code / name) is missing"


def _validate_row(n: int, raw: Dict[str, Any], idx: Dict[str, Any], today: date) -> Dict[str, Any]:
    item: Dict[str, Any] = {"row": n, "errors": [], "warnings": [], "fields": {}}
    person, err = _find_person(raw, idx)
    if err:
        item["errors"].append(err)
    d = _date(raw.get("date"))
    if d is None:
        item["errors"].append("Date is missing or not readable (use e.g. 01-Dec-2026 or 2026-12-01)")
    elif d.year < 2000 or d > today + timedelta(days=366):
        item["errors"].append(f"Date {d.isoformat()} is outside the allowed range")
    item["employee"] = (person or {}).get("full_name") or _text(raw.get("employee_name")) or _text(raw.get("email"))
    item["email"] = (person or {}).get("email") or _text(raw.get("email"))
    item["date"] = d.isoformat() if d else _text(raw.get("date"))
    item["user_id"] = (person or {}).get("id")
    if item["errors"]:
        return item

    # status
    skey = _key(raw.get("status"))
    if skey in NON_WORKING_STATUS:
        item["skip"] = "Holiday / week off rows are not attendance records"
        item["status"] = "holiday"
        return item
    status = STATUS_KEYS.get(skey)
    late_flag, half_flag = _yes(raw.get("is_late")), _yes(raw.get("is_half_day"))
    if status is None:
        if _blank(raw.get("status")):
            status = "present" if not _blank(raw.get("punch_in")) else None
            if status is None:
                item["errors"].append("Status is missing")
        else:
            item["errors"].append(f"Status '{_text(raw.get('status'))}' is not recognised (Present, Absent, Half Day, Leave, Late, WFH)")
    if item["errors"]:
        return item
    f = item["fields"]
    work_mode = _text(raw.get("location_type")).lower() or None
    if status == "late":
        late_flag = True
    if status == "wfh":
        work_mode = "wfh"
    leave_type_in = _text(raw.get("leave_type")).lower().replace(" ", "_").replace("-", "_")
    if status == "present" and half_flag and not leave_type_in:
        status = "half_day"
        item["warnings"].append("Half Day = Yes, so the status is saved as Half Day")
    item["status"] = status
    f["status"] = status

    pin, e1 = _stamp(raw.get("punch_in"), d)
    pout, e2 = _stamp(raw.get("punch_out"), d)
    item["errors"] += [e for e in (e1, e2) if e]
    if pin and pout and pout < pin:
        item["errors"].append("Punch Out is before Punch In")
    if pin and pin.astimezone(IST).date() > today:
        item["errors"].append("Punch In is in the future")
    if item["errors"]:
        return item

    person = person or {}
    if status in ("absent", "leave"):
        if pin or pout:
            item["warnings"].append("Punch times ignored for an Absent / Leave row")
        f.update(punch_in=None, punch_out=None, duration_minutes=0, is_late=False, is_half_day=False,
                 punched_out_early=False, overtime_minutes=0, is_early_leave=False, early_leave_time=None)
        if status == "leave":
            lt = _text(raw.get("leave_type")).lower().replace(" ", "_").replace("-", "_") or "full_day"
            if lt not in LEAVE_TYPES:
                item["warnings"].append(f"Leave type '{_text(raw.get('leave_type'))}' not recognised; full_day used")
                lt = "full_day"
            f["leave_type"] = lt
            f["leave_reason"] = _text(raw.get("leave_reason")) or "Leave (imported)"
            f["is_half_day"] = lt in HALF_LEAVE_TYPES
        else:
            f.update(leave_type=None, leave_reason=None)
    else:
        if pin:
            f["punch_in"] = pin
        if pout:
            f["punch_out"] = pout
        minutes = None
        if pin and pout:
            minutes = max(0, int((pout - pin).total_seconds() // 60))
        else:
            minutes = _int(raw.get("duration_minutes"))
            if minutes is None and not _blank(raw.get("hours")):
                try:
                    minutes = int(round(float(raw.get("hours")) * 60))
                except (TypeError, ValueError):
                    minutes = None
        if minutes is not None:
            f["duration_minutes"] = minutes
        if pin and late_flag is None:
            late_flag = _late_rule(person, pin.astimezone(IST).replace(tzinfo=None))
        if late_flag is not None:
            f["is_late"] = late_flag
        if status == "half_day":
            half_flag = True
        if half_flag is not None:
            f["is_half_day"] = bool(half_flag)
        out_early = _yes(raw.get("punched_out_early"))
        if pout:
            pout_ist = pout.astimezone(IST).replace(tzinfo=None)
            if out_early is None:
                out_early = pout_ist < _shift_end(person, pout_ist)
            ot = _int(raw.get("overtime_minutes"))
            f["overtime_minutes"] = ot if ot is not None else max(0, int((pout_ist - _shift_end(person, pout_ist)).total_seconds() // 60))
        if out_early is not None:
            f["punched_out_early"] = out_early
        if leave_type_in:
            if leave_type_in in LEAVE_TYPES:
                f["leave_type"] = leave_type_in
            else:
                item["warnings"].append(f"Leave type '{_text(raw.get('leave_type'))}' not recognised; ignored")
        if not _blank(raw.get("leave_reason")):
            f["leave_reason"] = _text(raw.get("leave_reason"))
        if status != "half_day" and not half_flag and not leave_type_in:
            f.update(leave_type=None, leave_reason=None, is_early_leave=False, early_leave_time=None)
    if (person or {}).get("is_active") is False or (person or {}).get("status") == "inactive":
        item["warnings"].append("Employee is inactive")
    if work_mode:
        f["location_type"] = work_mode
    if not _blank(raw.get("early_leave_time")):
        f["early_leave_time"] = _text(raw.get("early_leave_time"))
    if not _blank(raw.get("admin_note")):
        f["admin_note"] = _text(raw.get("admin_note"))
    return item


_MINUTE_FIELDS = {"duration_minutes", "overtime_minutes"}


def _same(a: Any, b: Any, field: str = "") -> bool:
    if field in _MINUTE_FIELDS and isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 1          # a truncated vs rounded minute is not a change
    if isinstance(a, datetime) or isinstance(b, datetime):
        x, y = _as_utc(a), _as_utc(b)
        return bool(x and y and abs((x - y).total_seconds()) < 60) or (x is None and y is None)
    if a in (None, "") and b in (None, "", False, 0):
        return True
    if b in (None, "") and a in (None, "", False, 0):
        return True
    return a == b


def plan_import(rows: List[Tuple[int, Dict[str, Any]]], users: List[dict], existing: Dict[Tuple[str, str], dict],
                today: date, existing_mode: str = "update") -> Dict[str, Any]:
    idx = _index_people(users)
    items, seen = [], {}
    for n, raw in rows:
        it = _validate_row(n, raw, idx, today)
        if not it["errors"] and it.get("user_id") and it.get("date"):
            k = (it["user_id"], it["date"])
            if k in seen:
                it["errors"].append(f"Same employee and date as row {seen[k]}")
            else:
                seen[k] = n
        if it["errors"]:
            it["action"] = "error"
        elif it.get("skip"):
            it["action"] = "skip"
        else:
            old = existing.get((it["user_id"], it["date"]))
            if old is None:
                it["action"] = "create"
            elif existing_mode == "skip":
                it["action"] = "skip"
                it["skip"] = "A record already exists for this date"
            else:
                changes = [{"field": HEADERS.get(_fk) or _fk.replace("_", " ").title(),
                            "old": _show(old.get(_fk), _fk), "new": _show(nv, _fk)}
                           for _fk, nv in it["fields"].items() if not _same(old.get(_fk), nv, _fk)]
                it["changes"] = changes
                it["action"] = "update" if changes else "unchanged"
        items.append(it)
    counts = {a: sum(1 for i in items if i["action"] == a) for a in ("create", "update", "unchanged", "skip", "error")}
    return {"items": items, "counts": counts, "total": len(items)}


def _show(v: Any, field: str = "") -> Any:
    if field == "status" and isinstance(v, str):
        return STATUS_LABELS.get(v, v)
    if isinstance(v, datetime):
        return _to_ist_naive(v).strftime("%d-%b-%Y %I:%M %p") if _as_utc(v) else str(v)
    return v


def public_item(it: Dict[str, Any]) -> Dict[str, Any]:
    f = it.get("fields") or {}
    return {
        "row": it["row"], "employee": it.get("employee"), "email": it.get("email"), "date": it.get("date"),
        "status": STATUS_LABELS.get(it.get("status"), it.get("status")), "action": it["action"],
        "errors": it["errors"], "warnings": it["warnings"], "note": it.get("skip"),
        "punch_in": _show(f.get("punch_in")) if f.get("punch_in") else None,
        "punch_out": _show(f.get("punch_out")) if f.get("punch_out") else None,
        "changes": it.get("changes") or [],
    }


async def apply_plan(plan: Dict[str, Any], actor: User, imported_name: str) -> Dict[str, int]:
    now = datetime.now(timezone.utc)
    done = {"create": 0, "update": 0, "failed": 0}
    for it in plan["items"]:
        if it["action"] not in ("create", "update"):
            continue
        fields = dict(it["fields"])
        fields.update(edited_by=actor.id, edited_at=now.isoformat(), auto_marked=False, imported_from_excel=True)
        on_insert = {"id": str(uuid.uuid4()), "source": "excel", "created_at": now.isoformat()}
        try:
            await db.attendance.update_one(
                {"user_id": it["user_id"], "date": it["date"]},
                {"$set": fields, "$setOnInsert": on_insert}, upsert=True)
            done[it["action"]] += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Attendance import row %s failed: %s", it["row"], exc)
            it["action"] = "error"
            it["errors"].append("Could not be saved")
            done["failed"] += 1
    try:
        from backend.dependencies import create_audit_log  # type: ignore
    except Exception:  # noqa: BLE001
        try:
            from backend.server_modules.helpers import create_audit_log  # type: ignore
        except Exception:  # noqa: BLE001
            create_audit_log = None
    if create_audit_log:
        try:
            await create_audit_log(actor, action="IMPORT_ATTENDANCE_EXCEL", module="attendance",
                                   record_id=imported_name, old_data=None, new_data=dict(done))
        except Exception:  # noqa: BLE001
            logger.debug("audit log skipped", exc_info=True)
    return done


# ──────────────────────────────────────────────────────────────────────────────────────────
# routes
# ──────────────────────────────────────────────────────────────────────────────────────────
class ExportRequest(BaseModel):
    month: Optional[str] = None          # YYYY-MM
    from_date: Optional[str] = None      # YYYY-MM-DD
    to_date: Optional[str] = None
    user_ids: Optional[List[str]] = None  # empty / missing + everyone=True = every employee you may see
    everyone: bool = False
    include_summary: bool = True


def _period(req: ExportRequest) -> Tuple[date, date]:
    today = datetime.now(IST).date()
    if req.from_date or req.to_date:
        a, b = _date(req.from_date) or _date(req.to_date), _date(req.to_date) or _date(req.from_date)
        if not a or not b:
            raise HTTPException(status_code=400, detail="from_date / to_date must be YYYY-MM-DD")
    elif req.month:
        try:
            y, m = (int(x) for x in req.month.split("-"))
            a = date(y, m, 1)
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=400, detail="month must be YYYY-MM")
        b = (a.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    else:
        a = today.replace(day=1)
        b = (a.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    if a > b:
        a, b = b, a
    if (b - a).days + 1 > MAX_RANGE_DAYS:
        raise HTTPException(status_code=400, detail=f"Choose a period of at most {MAX_RANGE_DAYS} days")
    return a, b


async def _viewable_ids(current_user: User, wanted: Optional[List[str]], everyone: bool) -> List[str]:
    """Employees this user may export: admin = any in the company; manager = own + team; others = own + granted."""
    role = (current_user.role or "").lower()
    perms = get_user_permissions(current_user) or {}
    if role == "admin":
        if wanted and not everyone:
            return list(dict.fromkeys(wanted))
        docs = await db.users.find({}, {"_id": 0, "id": 1}).to_list(5000)
        return [d["id"] for d in docs if d.get("id")]
    if role == "manager" and perms.get("can_view_attendance"):
        allowed = set((perms.get("view_other_attendance") or []) + await get_team_user_ids(current_user.id))
    else:
        allowed = set(perms.get("view_other_attendance") or [])
    allowed.add(current_user.id)
    if wanted and not everyone:
        bad = [u for u in wanted if u not in allowed]
        if bad:
            raise HTTPException(status_code=403, detail="You may not export that employee's attendance")
        return list(dict.fromkeys(wanted))
    return sorted(allowed) if everyone else [current_user.id]


async def _summaries(user_docs: List[dict], start: date, end: date) -> List[dict]:
    """Per-month payroll-rule totals via the app's own salary report; silently skipped if unavailable."""
    try:
        try:
            from backend.server_modules.routes import salary_reports as mod  # tasko-commecial
        except ImportError:
            import backend.server as mod  # Final-Taskosphere-3 keeps it inline
        compute, holiday_data = mod._compute_salary_report_for_user, mod._get_confirmed_holiday_data
    except Exception:  # noqa: BLE001
        return []
    months, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out = []
    for (yy, mm) in months[:12]:
        first = date(yy, mm, 1)
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        try:
            hol = await holiday_data(first.isoformat(), last.isoformat())
            for u in user_docs[:MAX_SUMMARY_PEOPLE]:
                rep = await compute(u, yy, mm, hol)
                rep.pop("days", None)
                # Older payroll reports (Final-Taskosphere-3) lack the month-summary fields: derive them.
                rep.setdefault("month_total_days", rep.get("total_working_days"))
                rep.setdefault("half_day_total", rep.get("half_days"))
                rep.setdefault("absent_total", rep.get("absent_days"))
                rep.setdefault("month_off_days", rep.get("holiday_days") or 0)
                if rep.get("month_working_days") is None and rep.get("month_total_days") is not None:
                    rep["month_working_days"] = rep["month_total_days"] - (rep.get("month_off_days") or 0)
                out.append(rep)
        except Exception:  # noqa: BLE001
            logger.debug("summary sheet skipped", exc_info=True)
            return []
    return out


@router.post("/attendance/export-excel")
async def export_attendance_excel(req: ExportRequest, current_user: User = Depends(get_current_user)):
    start, end = _period(req)
    ids = await _viewable_ids(current_user, req.user_ids, req.everyone)
    if not ids:
        raise HTTPException(status_code=404, detail="No employees to export")
    user_docs = await db.users.find({"id": {"$in": ids}}, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0, "hashed_password": 0}).to_list(5000)
    people = {u["id"]: u for u in user_docs if u.get("id")}
    records = await db.attendance.find(
        {"user_id": {"$in": list(people)}, "date": {"$gte": start.isoformat(), "$lte": end.isoformat()}},
        {"_id": 0}).to_list(200000)
    holidays = await db.holidays.find(
        {"date": {"$gte": start.isoformat(), "$lte": end.isoformat()}}, {"_id": 0}).to_list(2000)
    summaries = await _summaries(sorted(user_docs, key=lambda u: (u.get("full_name") or "").lower()), start, end) \
        if req.include_summary else []
    content = (await aside(build_workbook, records, people, holidays, summaries, {
        "exported_on": datetime.now(IST).strftime("%d-%b-%Y %I:%M %p IST"),
        "exported_by": getattr(current_user, "full_name", "") or getattr(current_user, "email", ""),
        "period": f"{start.strftime('%d-%b-%Y')} to {end.strftime('%d-%b-%Y')}",
        "employees": ", ".join(sorted((u.get("full_name") or u.get("email") or "") for u in people.values()))[:900],
    }))
    who = (next(iter(people.values())).get("full_name") or "Employee").replace(" ", "_") if len(people) == 1 else "All_Employees"
    safe = re.sub(r"[^A-Za-z0-9_.-]", "", who) or "Attendance"
    fname = f"Attendance_{safe}_{start.isoformat()}_to_{end.isoformat()}.xlsx"
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/attendance/import-template")
async def attendance_import_template(current_user: User = Depends(require_admin())):
    return StreamingResponse(
        io.BytesIO((await aside(template_workbook))),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Attendance_Import_Template.xlsx"'})


@router.post("/attendance/import")
async def import_attendance_excel(
    file: UploadFile = File(...),
    dry_run: str = Form("true"),
    existing: str = Form("update"),
    current_user: User = Depends(require_admin()),
):
    """Preview (dry_run, the default) or apply an attendance import. Administrators only."""
    content = await read_upload(file, MAX_BYTES)
    try:
        parsed = read_file(file.filename or "attendance.xlsx", content)
    except ImportFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    users = await db.users.find({}, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0, "hashed_password": 0}).to_list(5000)
    uids = {u["id"] for u in users if u.get("id")}
    # Fetch only the dates present in the file for the employees it mentions.
    wanted_dates = sorted({d for d in (_date(r.get("date")) for _n, r in parsed["rows"]) if d})
    existing_docs: Dict[Tuple[str, str], dict] = {}
    if wanted_dates and uids:
        docs = await db.attendance.find(
            {"user_id": {"$in": list(uids)}, "date": {"$gte": wanted_dates[0].isoformat(), "$lte": wanted_dates[-1].isoformat()}},
            {"_id": 0}).to_list(500000)
        existing_docs = {(d["user_id"], d["date"]): d for d in docs if d.get("user_id") and d.get("date")}
    plan = plan_import(parsed["rows"], users, existing_docs, datetime.now(IST).date(),
                       "skip" if str(existing).lower() == "skip" else "update")
    apply_now = str(dry_run).lower() in ("false", "0", "no")
    done = None
    if apply_now:
        done = await apply_plan(plan, current_user, file.filename or "attendance.xlsx")
        plan["counts"] = {a: sum(1 for i in plan["items"] if i["action"] == a) for a in ("create", "update", "unchanged", "skip", "error")}
    return {
        "dry_run": not apply_now,
        "sheet": parsed["sheet"],
        "ignored_columns": parsed["ignored_columns"],
        "counts": plan["counts"],
        "total": plan["total"],
        "applied": done,
        "items": [public_item(i) for i in plan["items"]][:5000],
    }
