"""Excel export of the team (Users page). Identical in tasko-commecial and Final-Taskosphere-3.

The list of users comes from the app's own GET /users logic, so the export never shows anyone the viewer
could not already see. Only a fixed set of fields is written: passwords, tokens, 2FA secrets, face /
fingerprint data and other keys stored on the user record are never part of the file. Salary and the
permission matrix are included for admins only."""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROLE_LABELS = {"admin": "Admin", "manager": "Manager", "staff": "Staff"}
STATUS_LABELS = {"active": "Active", "pending_approval": "Pending approval", "rejected": "Rejected", "inactive": "Inactive"}

# permission keys whose label reads better spelt out
PERM_LABELS = {
    "can_view_user_page": "View user directory", "can_manage_users": "Manage users", "can_edit_users": "Edit users",
    "can_download_reports": "Export data", "can_view_all_dsc": "View all DSC", "can_edit_dsc": "Edit DSC",
    "can_view_all_leads": "View all leads", "can_view_passwords": "View passwords", "can_edit_passwords": "Edit passwords",
    "can_view_audit_logs": "View audit logs", "can_connect_email": "Connect email", "can_manage_settings": "Manage settings",
    "can_view_gst_reconciliation": "GST reconciliation", "can_view_roc_sphere": "View ROC Sphere",
    "can_manage_roc_sphere": "Manage ROC Sphere",
}


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple, set)):
        return ", ".join(_text(x) for x in v if x not in (None, ""))
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return str(v).strip()


def _when(v: Any) -> Any:
    """A real Excel date / date-time where the stored value is one; otherwise the text as stored."""
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, date):
        return v
    s = str(v).strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        d = d.replace(tzinfo=None)
        return d.date() if len(s) <= 10 else d
    except ValueError:
        pass
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return s


def _perm_label(key: str) -> str:
    if key in PERM_LABELS:
        return PERM_LABELS[key]
    words = re.sub(r"^can_", "", key).replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def _role(u: dict) -> str:
    return ROLE_LABELS.get(str(u.get("role") or "").lower(), _text(u.get("role")).title())


def _status(u: dict) -> str:
    s = str(u.get("status") or "").lower()
    if s in STATUS_LABELS:
        return STATUS_LABELS[s]
    return "Active" if u.get("is_active", True) else "Inactive"


def user_columns(users: List[dict], names: Dict[str, str], is_admin: bool) -> List[Tuple[str, Any, int]]:
    """(header, getter, width). Optional columns only appear when at least one user has a value."""
    cols: List[Tuple[str, Any, int]] = [
        ("Name", lambda u: _text(u.get("full_name")), 26),
        ("Email", lambda u: _text(u.get("email")), 32),
        ("Phone", lambda u: _text(u.get("phone")), 16),
        ("Role", _role, 11),
        ("Custom role", lambda u: _text(u.get("role_key")), 16),
        ("Departments", lambda u: _text(u.get("departments")), 24),
        ("Designation", lambda u: _text(u.get("designation")), 18),
        ("Employee code", lambda u: _text(u.get("employee_code") or u.get("employee_id")), 14),
        ("Reporting manager", lambda u: names.get(str(u.get("reporting_manager_id") or ""), ""), 22),
        ("Company", lambda u: _text(u.get("company_name")), 24),
        ("Status", _status, 16),
        ("Active", lambda u: "Yes" if u.get("is_active", True) else "No", 8),
        ("Joining date", lambda u: _when(u.get("joining_date")), 13),
        ("Training period ends", lambda u: _when(u.get("training_period_end")), 13),
        ("Birthday", lambda u: _when(u.get("birthday")), 12),
        ("Punch in", lambda u: _text(u.get("punch_in_time")), 9),
        ("Grace time", lambda u: _text(u.get("grace_time")), 9),
        ("Punch out", lambda u: _text(u.get("punch_out_time")), 9),
        ("Approved by", lambda u: names.get(str(u.get("approved_by") or ""), _text(u.get("approved_by"))), 20),
        ("Approved on", lambda u: _when(u.get("approved_at")), 17),
        ("Created on", lambda u: _when(u.get("created_at")), 17),
    ]
    if is_admin:
        cols.append(("Monthly salary", lambda u: u.get("monthly_salary") if isinstance(u.get("monthly_salary"), (int, float))
                     and not isinstance(u.get("monthly_salary"), bool) else None, 14))
    always = {"Name", "Email", "Phone", "Role", "Departments", "Status", "Active", "Joining date", "Created on"}
    return [c for c in cols if c[0] in always or any(c[1](u) not in (None, "") for u in users)]


def permission_keys(users: Iterable[dict]) -> List[str]:
    keys = set()
    for u in users:
        for k, v in (u.get("permissions") or {}).items():
            if k.startswith("can_") and isinstance(v, bool):
                keys.add(k)
    return sorted(keys, key=_perm_label)


def build_users_workbook(users: List[dict], all_users: List[dict], is_admin: bool, company: str = "",
                         exported_by: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    names = {str(u.get("id")): _text(u.get("full_name")) or _text(u.get("email")) for u in all_users if u.get("id")}
    users = sorted(users, key=lambda u: (_text(u.get("full_name")) or _text(u.get("email"))).lower())
    navy, thin = "1F3A5F", Side(style="thin", color="D5DCE6")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)

    def put(ws, row: int, col: int, value: Any):
        c = ws.cell(row=row, column=col, value=value)
        if isinstance(value, str):
            c.data_type = "s"  # a name or note that starts with "=" stays text, never a formula
        elif isinstance(value, datetime):
            c.number_format = "dd-mmm-yyyy hh:mm"
        elif isinstance(value, date):
            c.number_format = "dd-mmm-yyyy"
        elif isinstance(value, (int, float)):
            c.number_format = "#,##0.00"
        c.border = box
        return c

    def header(ws, row: int, labels: List[str]):
        for i, label in enumerate(labels, start=1):
            c = ws.cell(row=row, column=i, value=label)
            c.data_type = "s"
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=navy)
            c.alignment = Alignment(vertical="center", wrap_text=True)
            c.border = box
        ws.row_dimensions[row].height = 30

    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    cols = user_columns(users, names, is_admin)
    title = f"Team — {company}" if company else "Team"
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=14, color=navy)
    stamp = datetime.now().strftime("%d-%b-%Y %H:%M")
    sub = ws.cell(row=2, column=1, value=f"{len(users)} user(s) · exported {stamp}" + (f" by {exported_by}" if exported_by else ""))
    sub.data_type = "s"
    sub.font = Font(italic=True, color="64748B")
    header(ws, 4, [c[0] for c in cols])
    for r, u in enumerate(users, start=5):
        for i, (_h, get, _w) in enumerate(cols, start=1):
            put(ws, r, i, get(u))
    for i, (_h, _g, w) in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "B5"
    if users:
        ws.auto_filter.ref = f"A4:{get_column_letter(len(cols))}{4 + len(users)}"

    if is_admin:
        keys = permission_keys(users)
        ps = wb.create_sheet("Permissions")
        ps.cell(row=1, column=1, value="Permissions by user (✓ = granted)").font = Font(bold=True, size=13, color=navy)
        header(ps, 3, ["Name", "Email", "Role"] + [_perm_label(k) for k in keys] + ["Granted"])
        for r, u in enumerate(users, start=4):
            perms = u.get("permissions") or {}
            put(ps, r, 1, _text(u.get("full_name")))
            put(ps, r, 2, _text(u.get("email")))
            put(ps, r, 3, _role(u))
            granted = 0
            for i, k in enumerate(keys, start=4):
                on = perms.get(k) is True
                granted += on
                c = put(ps, r, i, "✓" if on else "")
                c.alignment = Alignment(horizontal="center")
            put(ps, r, 4 + len(keys), granted)
            ps.cell(row=r, column=4 + len(keys)).number_format = "0"
        ps.column_dimensions["A"].width = 26
        ps.column_dimensions["B"].width = 30
        ps.column_dimensions["C"].width = 10
        for i in range(4, 5 + len(keys)):
            ps.column_dimensions[get_column_letter(i)].width = 12
            ps.cell(row=3, column=i).alignment = Alignment(text_rotation=90, horizontal="center", vertical="bottom")
        if keys:
            ps.row_dimensions[3].height = 150
        ps.freeze_panes = "D4"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def filter_ids(users: List[dict], ids: Optional[List[str]]) -> List[dict]:
    """Keep the users the page is showing (search / tab), never anyone outside the viewer's own list."""
    if not ids:
        return users
    wanted = {str(i) for i in ids}
    return [u for u in users if str(u.get("id")) in wanted]
