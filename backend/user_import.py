"""Users page → Import: bulk create / update users from Excel or CSV. Identical in tasko-commecial and
Final-Taskosphere-3; each app passes an adapter that does the actual create / update / approve with its own
rules (licence limits, tenant, role rules), so an import can never do more than the Users page itself.

Flow: parse the file -> validate every row -> plan (create / update / no change / error) -> with dry_run
stop and return the plan, otherwise apply the valid rows one by one and return per-row results plus an
Excel results file (which carries the temporary passwords generated for new users, once).

The file can be the import template or a Users export filled in: the header row is found by its "Email"
column, title rows above it are skipped, and columns that cannot be imported (Created on, Approved by …)
are listed as ignored."""
from __future__ import annotations

import base64
import csv
import io
import re
import secrets
import string
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple
from backend.request_speed import aside

MAX_ROWS = 1000
MAX_BYTES = 5 * 1024 * 1024
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9-]{1,63})+$")
TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)(?:[:.]\d\d)?\s*(am|pm)?$", re.I)

# canonical field -> accepted header spellings (compared lower-case, letters and digits only)
ALIASES: Dict[str, Tuple[str, ...]] = {
    "full_name": ("name", "fullname", "employeename", "username", "membername"),
    "email": ("email", "emailid", "emailaddress", "loginemail", "mail"),
    "phone": ("phone", "mobile", "phonenumber", "mobilenumber", "mobileno", "phoneno", "contact", "contactnumber"),
    "role": ("role", "userrole"),
    "departments": ("departments", "department", "dept"),
    "designation": ("designation", "title", "jobtitle"),
    "employee_code": ("employeecode", "empcode", "employeeid", "empid", "staffcode"),
    "reporting_manager": ("reportingmanager", "manager", "reportsto"),
    "joining_date": ("joiningdate", "dateofjoining", "doj", "joinedon"),
    "training_period_end": ("trainingperiodends", "trainingperiodend", "trainingends", "trainingenddate"),
    "birthday": ("birthday", "dateofbirth", "dob", "birthdate"),
    "punch_in_time": ("punchin", "punchintime", "intime"),
    "grace_time": ("gracetime", "grace"),
    "punch_out_time": ("punchout", "punchouttime", "outtime"),
    "monthly_salary": ("monthlysalary", "salary", "ctcmonthly", "grosssalary"),
    "password": ("password", "temporarypassword", "initialpassword"),
    "status": ("status",),
    "active": ("active", "isactive", "enabled"),
}
LABELS = {
    "full_name": "Name", "email": "Email", "phone": "Phone", "role": "Role", "departments": "Departments",
    "designation": "Designation", "employee_code": "Employee code", "reporting_manager": "Reporting manager",
    "joining_date": "Joining date", "training_period_end": "Training period ends", "birthday": "Birthday",
    "punch_in_time": "Punch in", "grace_time": "Grace time", "punch_out_time": "Punch out",
    "monthly_salary": "Monthly salary", "password": "Password", "status": "Status", "active": "Active",
}
DATE_FIELDS = {"joining_date", "training_period_end", "birthday"}
TIME_FIELDS = {"punch_in_time", "grace_time", "punch_out_time"}
HEAD_KEY = {alias: field for field, names in ALIASES.items() for alias in names}


class ImportFileError(ValueError):
    pass


def _key(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


# ── reading the file ─────────────────────────────────────────────────────────


def _sheets(filename: str, content: bytes) -> List[Tuple[str, List[List[Any]]]]:
    if not content:
        raise ImportFileError("The file is empty.")
    if len(content) > MAX_BYTES:
        raise ImportFileError("The file is larger than 5 MB.")
    low = (filename or "").lower()
    if low.endswith((".csv", ".txt")) or not content[:4] == b"PK\x03\x04":
        if low.endswith((".xls",)):
            raise ImportFileError("Old .xls files are not supported — save the sheet as .xlsx or .csv and upload again.")
        if not low.endswith((".csv", ".txt")):
            raise ImportFileError("Upload the import template as .xlsx or a .csv file.")
        text = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return [("Users", [row for row in csv.reader(io.StringIO(text), dialect)])]
    try:
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise ImportFileError("The Excel file could not be opened. Save it again as .xlsx and re-upload.")
    out = []
    for ws in wb.worksheets:
        out.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
    wb.close()
    return out


def _header_row(rows: List[List[Any]]) -> Optional[int]:
    for i, row in enumerate(rows[:15]):
        keys = [_key(c) for c in row]
        if any(HEAD_KEY.get(k) == "email" for k in keys):
            return i
    return None


def read_file(filename: str, content: bytes) -> Dict[str, Any]:
    """{'rows': [{'row': n, field: raw value}], 'ignored': [...], 'permissions': {email: {header: '✓'|''}}, 'perm_headers': []}"""
    sheets = _sheets(filename, content)
    users_sheet = next(((t, r) for t, r in sheets if _key(t) in ("users", "user", "team", "members")), None)
    if users_sheet is None:
        users_sheet = next(((t, r) for t, r in sheets if _header_row(r) is not None), None)
    if users_sheet is None:
        raise ImportFileError("No sheet with an 'Email' column was found. Use the import template or a Users export.")
    title, rows = users_sheet
    h = _header_row(rows)
    if h is None:
        raise ImportFileError(f"Sheet '{title}' has no 'Email' column.")
    cols: Dict[int, str] = {}
    ignored: List[str] = []
    for i, cell in enumerate(rows[h]):
        if _blank(cell):
            continue
        field = HEAD_KEY.get(_key(cell))
        if field and field not in cols.values():
            cols[i] = field
        else:
            ignored.append(str(cell).strip())
    if "full_name" not in cols.values():
        raise ImportFileError("The sheet needs a 'Name' column next to 'Email'.")
    out_rows = []
    for n, row in enumerate(rows[h + 1:], start=h + 2):
        rec = {"row": n}
        for i, field in cols.items():
            rec[field] = row[i] if i < len(row) else None
        if all(_blank(rec.get(f)) for f in cols.values()):
            continue
        out_rows.append(rec)
    if len(out_rows) > MAX_ROWS:
        raise ImportFileError(f"The file has {len(out_rows)} users; import up to {MAX_ROWS} at a time.")
    perms: Dict[str, Dict[str, Any]] = {}
    perm_headers: List[str] = []
    psheet = next((r for t, r in sheets if _key(t) == "permissions"), None)
    if psheet:
        ph = _header_row(psheet)
        if ph is not None:
            head = [str(c).strip() if not _blank(c) else "" for c in psheet[ph]]
            ecol = next(i for i, c in enumerate(head) if HEAD_KEY.get(_key(c)) == "email")
            skip = {i for i, c in enumerate(head) if HEAD_KEY.get(_key(c)) in ("full_name", "email", "role") or _key(c) in ("granted", "")}
            perm_headers = [c for i, c in enumerate(head) if i not in skip]
            for row in psheet[ph + 1:]:
                email = str(row[ecol] or "").strip().lower() if ecol < len(row) else ""
                if email:
                    perms[email] = {head[i]: (row[i] if i < len(row) else None) for i in range(len(head)) if i not in skip}
    return {"rows": out_rows, "ignored": ignored, "permissions": perms, "perm_headers": perm_headers, "sheet": title}


# ── values ───────────────────────────────────────────────────────────────────


def _date(v: Any) -> Optional[str]:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1000 < v < 80000:  # Excel serial in a CSV
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%d-%B-%Y",
                "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("use a date like 01-04-2025")


def _time(v: Any) -> str:
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1:  # Excel time fraction
        mins = round(v * 24 * 60)
        return f"{mins // 60:02d}:{mins % 60:02d}"
    m = TIME_RE.match(str(v).strip())
    if not m:
        raise ValueError("use a time like 10:30")
    hh, mm, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if ap == "pm" and hh < 12:
        hh += 12
    if ap == "am" and hh == 12:
        hh = 0
    return f"{hh:02d}:{mm:02d}"


def _phone(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    if not re.fullmatch(r"[+0-9 ()\-]{6,20}", s):
        raise ValueError("only digits, spaces, + and - are allowed")
    return s


def _money(v: Any) -> float:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        f = float(v)
    else:
        f = float(str(v).replace(",", "").replace("₹", "").strip())
    if f < 0:
        raise ValueError("cannot be negative")
    return round(f, 2)


def _yes(v: Any) -> Optional[bool]:
    s = str(v).strip().lower()
    if s in ("yes", "y", "true", "1", "active", "✓", "✔", "x"):
        return True
    if s in ("no", "n", "false", "0", "inactive", ""):
        return False
    return None


def temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(10)) + secrets.choice("@#$%&*!") + secrets.choice(string.digits)
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw):
            return pw


# ── planning ─────────────────────────────────────────────────────────────────


class Adapter:
    """What an app provides. Every write goes through the app's own user functions."""

    allowed_roles: Tuple[str, ...] = ("staff", "manager", "admin")
    min_password: int = 8                     # the app's own minimum for a new password
    supported: Tuple[str, ...] = ()           # optional fields this app stores (designation, employee_code, …)
    self_id: str = ""
    self_email: str = ""
    perm_keys: Tuple[str, ...] = ()           # permission keys that may be set from the Permissions sheet
    perm_label: Callable[[str], str] = staticmethod(lambda k: k)
    users: List[dict] = []                    # users the importer can see (for matching and reporting managers)

    async def find_hidden(self, email: str) -> Optional[dict]:  # same email in the company but not visible
        return None

    async def create(self, fields: Dict[str, Any], permissions: Optional[Dict[str, bool]]) -> str:
        raise NotImplementedError

    async def update(self, user: dict, changes: Dict[str, Any]) -> None:
        raise NotImplementedError

    async def set_status(self, user_id: str, active: bool) -> None:
        raise NotImplementedError


COMPARE = ("full_name", "phone", "role", "departments", "designation", "employee_code", "reporting_manager_id",
           "joining_date", "training_period_end", "birthday", "punch_in_time", "grace_time", "punch_out_time", "monthly_salary")


def _same(a: Any, b: Any) -> bool:
    """New value from the file vs the stored one (dates compared by day, numbers by value, lists as sets)."""
    if isinstance(a, list) or isinstance(b, list):
        return sorted(map(str, a or [])) == sorted(map(str, b or []))
    if a in (None, "") or b in (None, ""):
        return a in (None, "") and b in (None, "")
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return abs(float(a) - float(b)) < 0.005
        except (TypeError, ValueError):
            return False
    sa, sb = str(a).strip(), str(b).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", sa) and re.match(r"^\d{4}-\d{2}-\d{2}", sb):
        return sa[:10] == sb[:10]
    return sa == sb


def _validate(raw: dict, ad: Adapter, names: Dict[str, str]) -> Tuple[Dict[str, Any], List[str], List[str], Optional[bool]]:
    fields: Dict[str, Any] = {}
    errors: List[str] = []
    warns: List[str] = []
    active: Optional[bool] = None
    for field, value in raw.items():
        if field == "row" or _blank(value):
            continue
        label = LABELS.get(field, field)
        try:
            if field == "email":
                email = str(value).strip().lower()
                if not EMAIL_RE.match(email):
                    raise ValueError("not a valid email address")
                fields["email"] = email
            elif field == "full_name":
                name = re.sub(r"\s+", " ", str(value)).strip()
                if len(name) > 120:
                    raise ValueError("longer than 120 characters")
                fields["full_name"] = name
            elif field == "role":
                role = str(value).strip().lower()
                role = {"user": "staff", "employee": "staff", "administrator": "admin"}.get(role, role)
                if role not in ("staff", "manager", "admin"):
                    raise ValueError(f"must be one of: {', '.join(r.title() for r in ad.allowed_roles)}")
                fields["role"] = role  # whether this importer may give the role is checked against the user below
            elif field == "departments":
                fields["departments"] = [d.strip() for d in re.split(r"[,;/|]", str(value)) if d.strip()]
            elif field in DATE_FIELDS:
                fields[field] = _date(value)
            elif field in TIME_FIELDS:
                fields[field] = _time(value)
            elif field == "phone":
                fields["phone"] = _phone(value)
            elif field == "monthly_salary":
                fields["monthly_salary"] = _money(value)
            elif field == "password":
                pw = str(value)
                if len(pw) < ad.min_password:
                    raise ValueError(f"must be at least {ad.min_password} characters")
                fields["password"] = pw
            elif field in ("designation", "employee_code"):
                if field in ad.supported:
                    fields[field] = str(value).strip()[:120]
                else:
                    warns.append(f"{label} is not stored in this app — ignored")
            elif field == "reporting_manager":
                if "reporting_manager_id" not in ad.supported:
                    warns.append("Reporting manager is not stored in this app — ignored")
                    continue
                key = str(value).strip().lower()
                mid = names.get(key)
                if not mid:
                    raise ValueError(f"'{value}' is not one of your users (use their email or exact name)")
                fields["reporting_manager_id"] = mid
            elif field == "status":
                s = str(value).strip().lower()
                if s in ("active", "approved"):
                    active = True
                elif s in ("inactive", "deactivated", "disabled"):
                    active = False
                elif s not in ("pending approval", "pending_approval", "pending", "rejected"):
                    raise ValueError("must be Active or Inactive")
            elif field == "active" and active is None:
                active = _yes(value)
        except (ValueError, TypeError) as exc:
            msg = str(exc)
            if "could not convert" in msg or "invalid literal" in msg:
                msg = "must be a number"
            errors.append(f"{label}: {msg}")
    if "email" not in fields and not any("Email" in e for e in errors):
        errors.append("Email is required")
    return fields, errors, warns, active


def _perm_flags(email: str, sheet: Dict[str, Dict[str, Any]], label_to_key: Dict[str, str]) -> Optional[Dict[str, bool]]:
    row = sheet.get(email)
    if row is None:
        return None
    flags = {}
    for header, value in row.items():
        key = label_to_key.get(_key(header))
        if key:
            flags[key] = _yes(value) is True
    return flags


async def run_import(filename: str, content: bytes, ad: Adapter, dry_run: bool = True, activate_new: bool = False) -> Dict[str, Any]:
    parsed = read_file(filename, content)
    by_email = {str(u.get("email") or "").strip().lower(): u for u in ad.users if u.get("email")}
    names: Dict[str, str] = {}
    for u in ad.users:
        if u.get("id"):
            if u.get("email"):
                names[str(u["email"]).strip().lower()] = str(u["id"])
            if u.get("full_name"):
                names.setdefault(str(u["full_name"]).strip().lower(), str(u["id"]))
    label_to_key = {_key(ad.perm_label(k)): k for k in ad.perm_keys}
    label_to_key.update({_key(k): k for k in ad.perm_keys})
    unknown_perm_cols = [h for h in parsed["perm_headers"] if _key(h) not in label_to_key]

    seen: Dict[str, int] = {}
    plan: List[Dict[str, Any]] = []
    for raw in parsed["rows"]:
        fields, errors, warns, active = _validate(raw, ad, names)
        email = fields.get("email", str(raw.get("email") or "").strip())
        item: Dict[str, Any] = {"row": raw["row"], "email": email, "name": fields.get("full_name") or "", "errors": errors,
                                "warnings": warns, "changes": [], "action": "error"}
        if email and email in seen:
            errors.append(f"Same email as row {seen[email]} — each user once")
        elif email:
            seen[email] = raw["row"]
        existing = by_email.get(email)
        if not existing and not errors and email:
            hidden = await ad.find_hidden(email)
            if hidden:
                errors.append("A user with this email already exists in your company")
        flags = _perm_flags(email, parsed["permissions"], label_to_key) if email else None
        is_self = bool(existing and (str(existing.get("id")) == ad.self_id or email == ad.self_email.lower()))
        role = fields.get("role")
        if role and role not in ad.allowed_roles and not (existing and str(existing.get("role") or "").lower() == role):
            errors.append(f"Role: must be one of: {', '.join(r.title() for r in ad.allowed_roles)}")
        if errors:
            plan.append(item)
            continue
        if existing:
            item["user_id"] = str(existing.get("id"))
            item["name"] = item["name"] or existing.get("full_name") or ""
            changes = {k: v for k, v in fields.items() if k in COMPARE and not _same(v, existing.get(k))}
            if "password" in fields:
                changes["password"] = fields["password"]
            if is_self:
                for k in ("role",):
                    if k in changes:
                        changes.pop(k)
                        warns.append("Your own role is not changed by an import")
                if active is not None or flags:
                    warns.append("Your own status and permissions are not changed by an import")
                active, flags = None, None
            if flags:
                current = existing.get("permissions") or {}
                diff = {k: v for k, v in flags.items() if bool(current.get(k)) != v}
                if diff:
                    changes["permissions"] = {**current, **diff}
                    item["permission_changes"] = len(diff)
            status_change = None
            if active is not None:
                is_on = bool(existing.get("is_active", True)) and str(existing.get("status") or "active") == "active"
                if active != is_on:
                    status_change = active
            item["status_change"] = status_change
            item["changes"] = [LABELS.get(k, "Permissions" if k == "permissions" else k.replace("_id", "").replace("_", " ").title())
                               for k in changes if k != "password"] + (["Password"] if "password" in changes else []) + \
                              (["Status → " + ("Active" if status_change else "Inactive")] if status_change is not None else [])
            item["_changes"] = changes
            item["action"] = "update" if (changes or status_change is not None) else "unchanged"
        else:
            if not fields.get("full_name"):
                errors.append("Name is required for a new user")
                plan.append(item)
                continue
            if active is False:
                warns.append("New users start as pending approval; 'Inactive' ignored")
            item["action"] = "create"
            item["_fields"] = fields
            item["_flags"] = flags
            item["activate"] = bool(activate_new or active)
            item["changes"] = ["New user"] + (["Approve & activate"] if item["activate"] else ["Pending approval"])
        plan.append(item)

    summary = {k: sum(1 for p in plan if p["action"] == k) for k in ("create", "update", "unchanged", "error")}
    out: Dict[str, Any] = {"dry_run": dry_run, "sheet": parsed["sheet"], "ignored_columns": parsed["ignored"],
                           "unknown_permission_columns": unknown_perm_cols, "summary": summary}
    if dry_run:
        out["rows"] = [_public(p) for p in plan]
        return out

    results = []
    for p in plan:
        res = _public(p)
        res["result"] = "skipped" if p["action"] in ("unchanged", "error") else "failed"
        try:
            if p["action"] == "create":
                fields = dict(p["_fields"])
                generated = None
                if not fields.get("password"):
                    generated = fields["password"] = temp_password()
                new_id = await ad.create(fields, p.get("_flags"))
                res.update(result="created", user_id=new_id)
                if generated:
                    res["temporary_password"] = generated
                if p.get("activate"):
                    try:
                        await ad.set_status(new_id, True)
                        res["result"] = "created & activated"
                    except Exception as exc:  # licence limit etc.: the user stays pending
                        res["warnings"] = res["warnings"] + [f"Created but not activated: {_reason(exc)}"]
            elif p["action"] == "update":
                existing = next(u for u in ad.users if str(u.get("id")) == p["user_id"])
                if p["_changes"]:
                    await ad.update(existing, p["_changes"])
                res["result"] = "updated"
                if p.get("status_change") is not None:
                    try:
                        await ad.set_status(p["user_id"], p["status_change"])
                    except Exception as exc:
                        res["warnings"] = res["warnings"] + [f"Status not changed: {_reason(exc)}"]
        except Exception as exc:
            res["result"] = "failed"
            res["errors"] = res["errors"] + [_reason(exc)]
        results.append(res)
    out["rows"] = results
    out["summary"] = {
        "created": sum(1 for r in results if r["result"].startswith("created")),
        "activated": sum(1 for r in results if r["result"] == "created & activated"),
        "updated": sum(1 for r in results if r["result"] == "updated"),
        "unchanged": sum(1 for r in results if r["action"] == "unchanged"),
        "failed": sum(1 for r in results if r["result"] == "failed" or (r["action"] == "error")),
    }
    out["result_file"] = base64.b64encode((await aside(results_workbook, results))).decode()
    return out


def _reason(exc: Exception) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict) and detail.get("message"):
        return str(detail["message"])
    return str(exc) or type(exc).__name__


def _public(p: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in p.items() if not k.startswith("_")}


# ── workbooks ────────────────────────────────────────────────────────────────

GUIDE = [
    ("Name", "Required for new users", "Riya Sharma"),
    ("Email", "Required. Used to find existing users — a matching email is updated, a new one is created", "riya@yourfirm.in"),
    ("Phone", "Optional", "9876543210"),
    ("Role", "Staff, Manager{admin}. Blank = Staff for new users", "Staff"),
    ("Departments", "Optional. Separate several with commas", "GST, ROC"),
    ("Designation", "Optional{sup_designation}", "Article assistant"),
    ("Employee code", "Optional{sup_employee_code}", "EMP-014"),
    ("Reporting manager", "Optional — email or exact name of an existing user{sup_reporting_manager_id}", "manager@yourfirm.in"),
    ("Joining date", "Optional. 01-04-2025 or 2025-04-01", "01-04-2025"),
    ("Training period ends", "Optional date", "30-06-2025"),
    ("Birthday", "Optional date", "14-08-1998"),
    ("Punch in", "Optional. 24-hour time; default 10:30", "10:30"),
    ("Grace time", "Optional; default 00:10", "00:10"),
    ("Punch out", "Optional; default 19:00", "19:00"),
    ("Monthly salary", "Optional number", "25000"),
    ("Password", "Optional, at least {min_pw} characters. Blank = a temporary password is created and shown in the results file", ""),
    ("Status", "Existing users only: Active or Inactive. New users start as pending approval unless you tick 'Approve & activate'", "Active"),
]


def template_workbook(ad: Adapter, permission_sheet: bool = True) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    sup = set(ad.supported)
    rows = [g for g in GUIDE if not (g[0] == "Designation" and "designation" not in sup)
            and not (g[0] == "Employee code" and "employee_code" not in sup)
            and not (g[0] == "Reporting manager" and "reporting_manager_id" not in sup)]
    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    navy = "1F3A5F"
    for i, (h, _note, _ex) in enumerate(rows, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=navy)
        c.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(28, len(h) + 8))
    ws.freeze_panes = "A2"
    roles = ",".join(r.title() for r in ad.allowed_roles)
    role_col = get_column_letter([r[0] for r in rows].index("Role") + 1)
    dv = DataValidation(type="list", formula1=f'"{roles}"', allow_blank=True)
    dv.add(f"{role_col}2:{role_col}{MAX_ROWS + 1}")
    ws.add_data_validation(dv)
    st_col = get_column_letter([r[0] for r in rows].index("Status") + 1)
    dv2 = DataValidation(type="list", formula1='"Active,Inactive"', allow_blank=True)
    dv2.add(f"{st_col}2:{st_col}{MAX_ROWS + 1}")
    ws.add_data_validation(dv2)
    for col in ("Phone", "Employee code", "Password"):
        if col in [r[0] for r in rows]:
            letter = get_column_letter([r[0] for r in rows].index(col) + 1)
            for r in range(2, 202):
                ws[f"{letter}{r}"].number_format = "@"

    g = wb.create_sheet("How to fill")
    g.append(["Column", "What to enter", "Example"])
    for c in g[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=navy)
    admin_txt = ", Admin" if "admin" in ad.allowed_roles else ""
    for h, note, ex in rows:
        note = note.replace("{admin}", admin_txt).replace("{min_pw}", str(ad.min_password))
        note = re.sub(r"\{sup_[a-z_]+\}", "", note)
        g.append([h, note, ex])
    g.append([])
    g.append(["Tips", "Fill one user per row on the 'Users' sheet. You can also export users, edit the file and import it back. "
                      "Blank cells never erase existing data. Upload shows a preview before anything is saved.", ""])
    g.column_dimensions["A"].width = 22
    g.column_dimensions["B"].width = 90
    g.column_dimensions["C"].width = 24
    for row in g.iter_rows(min_row=2):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    if permission_sheet and ad.perm_keys:
        p = wb.create_sheet("Permissions")
        head = ["Name", "Email"] + [ad.perm_label(k) for k in ad.perm_keys]
        p.append(["Optional: put ✓ (or Yes) for each permission to grant; leave blank to remove it. Only users listed here are changed."])
        p.append([])
        p.append(head)
        for c in p[3]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=navy)
        for i in range(3, len(head) + 1):
            p.cell(row=3, column=i).alignment = Alignment(text_rotation=90, horizontal="center", vertical="bottom")
            p.column_dimensions[get_column_letter(i)].width = 6
        p.column_dimensions["A"].width = 24
        p.column_dimensions["B"].width = 28
        p.row_dimensions[3].height = 150
        p.freeze_panes = "C4"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def results_workbook(results: List[Dict[str, Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Import results"
    has_pw = any(r.get("temporary_password") for r in results)
    head = ["Row", "Name", "Email", "Result", "Changes", "Errors / notes"] + (["Temporary password"] if has_pw else [])
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
    fills = {"created": "DCFCE7", "created & activated": "DCFCE7", "updated": "DBEAFE", "failed": "FEE2E2", "skipped": "F1F5F9"}
    for r in results:
        result = r["result"] if not (r["action"] == "error") else "failed"
        line = [r["row"], r.get("name") or "", r.get("email") or "", result, ", ".join(r.get("changes") or []),
                "; ".join((r.get("errors") or []) + (r.get("warnings") or []))]
        if has_pw:
            line.append(r.get("temporary_password") or "")
        ws.append(line)
        for c in ws[ws.max_row]:
            if isinstance(c.value, str):
                c.data_type = "s"
        ws.cell(row=ws.max_row, column=4).fill = PatternFill("solid", fgColor=fills.get(result, "FFFFFF"))
    for letter, w in zip("ABCDEFG", (6, 24, 30, 18, 36, 60, 20)):
        ws.column_dimensions[letter].width = w
    if has_pw:
        ws.cell(row=ws.max_row + 2, column=1, value="Temporary passwords are shown only in this file. Share them privately "
                                                    "and ask each user to change it after the first login.").font = Font(italic=True, color="B45309")
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
