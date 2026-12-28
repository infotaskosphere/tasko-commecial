"""Full-fidelity Excel export / import for module records.

One workbook per module (clients, products, tasks, leads, ...):

  <Module>       one row per record, a column for every field
  <child>        one sheet per list of records inside a record (e.g. contact
                 persons, DSC details, line items), linked by "Ref #"
  People         every user the records mention (id, email, name), so
                 assignments can be re-linked by email in another app
  Info           format marker, module, source, counts
  _records       (very hidden) the exact stored record as Extended JSON

On import every untouched cell takes its exact original value from _records
(types, nesting and precision unchanged); a cell the user edited wins. Records
keep their id, so cross-references (task -> client) survive, and records that
already exist are skipped. Company and user references are re-linked to this
installation (company by id / GSTIN / name or the user's choice, people by
email). Tenant / licence / ledger / posting fields are never exported or
accepted.

Coverage: the curated modules below (named pages) plus EVERY other business
collection of the licensee through a generic descriptor (see _module). Secrets
(passwords, tokens, API keys) are never written to a workbook. Ledger and audit
collections (journal entries and lines, voucher / posting / lock tables, audit
logs) are export-only: their records are written complete, but import is
refused because loading them raw would bypass double-entry checks and period
locks. Move those with the full .onx backup.

This module is identical in tasko-commecial, Final-Taskosphere-3 and
Onenexa_software, so a file exported by one imports into the others.
"""
from __future__ import annotations

import io
import json
import logging
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from bson import json_util
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

from backend import dependencies as _deps
from backend.dependencies import db, get_current_user
from backend.models import User
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Module data export"])

FORMAT_MARKER = "TASKOSPHERE_MODULE_EXPORT"
FORMAT_VERSION = 1
RECORDS_SHEET = "_records"
CELL_LIMIT = 32_000          # Excel's per-cell limit is 32,767 characters
JSON_OPTS = json_util.JSONOptions(json_mode=json_util.JSONMode.CANONICAL, tz_aware=True)

# module key -> label, collection, permission module, duplicate key, column order
MODULES: Dict[str, dict] = {
    "clients": {"label": "Clients", "collection": "clients", "perm": "clients",
                "key": ("company_name", "gstin"),
                "first": ["company_name", "client_type", "gstin", "pan", "email", "phone", "address", "city",
                          "state", "pincode", "services", "status"]},
    "products": {"label": "Products & Services", "collection": "products", "perm": "invoicing",
                 "key": ("name",), "first": ["name", "hsn_sac", "unit", "unit_price", "gst_rate", "is_service", "category"]},
    "tasks": {"label": "Tasks", "collection": "tasks", "perm": "tasks",
              "key": ("title", "due_date", "client_id"),
              "first": ["title", "description", "client_id", "assigned_to", "status", "priority", "due_date", "category"]},
    "leads": {"label": "Leads", "collection": "leads", "perm": "leads",
              "key": ("company_name", "phone", "email"),
              "first": ["company_name", "contact_name", "phone", "email", "status", "source", "services", "assigned_to"]},
    "quotations": {"label": "Quotations", "collection": "quotations", "perm": "quotations",
                   "key": ("quotation_no",), "first": ["quotation_no", "client_name", "status", "subject"]},
    "due_dates": {"label": "Due Dates", "collection": "due_dates", "perm": "compliance",
                  "key": ("title", "due_date", "client_id"),
                  "first": ["title", "due_date", "category", "department", "client_id", "status", "assigned_to"]},
    "dsc_register": {"label": "DSC Register", "collection": "dsc_register", "perm": "dsc_register",
                     "key": ("holder_name", "serial_number", "expiry_date"),
                     "first": ["holder_name", "dsc_type", "serial_number", "issue_date", "expiry_date", "current_status"]},
    "visits": {"label": "Client Visits", "collection": "visits", "perm": "clients",
               "key": ("client_id", "visit_date", "purpose"),
               "first": ["client_name", "client_id", "visit_date", "visit_time", "purpose", "status", "assigned_to"]},
    "compliance_masters": {"label": "Compliance Masters", "collection": "compliance_masters", "perm": "compliance",
                           "key": ("name", "fy_year", "period_label"),
                           "first": ["name", "category", "frequency", "fy_year", "period_label", "due_date"],
                           # per-client status rows live in their own collection
                           "related": {"client_status": ("compliance_assignments", "compliance_id")}},
    "purchase_invoices": {"label": "Purchase Invoices", "collection": "purchase_invoices", "perm": "invoicing",
                          "key": ("supplier_gstin", "invoice_no", "supplier_name"),
                          "first": ["invoice_no", "invoice_date", "supplier_name", "supplier_gstin", "taxable_amount",
                                    "total_gst", "grand_total"]},
    "salary_employees": {"label": "Payroll Employees", "collection": "salary_employees", "perm": "salary_slips",
                         "key": ("employee_code", "name"),
                         "first": ["employee_code", "name", "designation", "department", "date_of_joining", "pan", "uan"]},
}

# More named pages (kept apart from MODULES, which has Final-Taskosphere-3 fixture files).
# perm=None means "administrators only".
EXTRA_MODULES: Dict[str, dict] = {
    "invoices": {"label": "Sales Invoices", "collection": "invoices", "perm": "invoicing", "group": "Finix",
                 "key": ("invoice_no", "invoice_type"),
                 "first": ["invoice_no", "invoice_type", "invoice_date", "due_date", "client_name", "status",
                           "grand_total", "amount_paid", "amount_due"]},
    "payments": {"label": "Payments Received", "collection": "payments", "perm": "invoicing", "group": "Finix",
                 "key": (), "first": ["payment_date", "amount", "mode", "reference"]},
    "purchase_payments": {"label": "Payments Made", "collection": "purchase_payments", "perm": "invoicing", "group": "Finix",
                          "key": (), "first": ["payment_date", "amount", "mode", "reference"]},
    "bank_accounts": {"label": "Bank Accounts", "collection": "bank_accounts", "perm": None, "group": "Finix",
                      "key": ("account_number", "bank_name"), "first": ["bank_name", "account_name", "account_number", "ifsc"]},
    "bank_transactions": {"label": "Bank Transactions", "collection": "bank_transactions", "perm": None, "group": "Finix",
                          "key": (), "first": ["date", "description", "debit", "credit", "balance"]},
    "chart_of_accounts": {"label": "Chart of Accounts", "collection": "chart_of_accounts", "perm": None, "group": "Finix",
                          "key": ("code", "name"), "first": ["code", "name", "type", "parent_id"]},
    "journal_entries": {"label": "Journal Entries", "collection": "journal_entries", "perm": None, "group": "Finix",
                        "key": (), "export_only": True, "first": ["voucher_no", "date", "narration"],
                        "related": {"lines": ("journal_lines", "journal_id")}},
    "passwords": {"label": "Password Vault", "collection": "passwords", "perm": "password_vault", "group": "Records",
                  "key": (), "keep_secrets": True,
                  "first": ["client_name", "portal_name", "username", "url", "department"],
                  "note": "Stored passwords stay encrypted; they open only in an installation that uses the same encryption key."},
    "documents": {"label": "Document Register", "collection": "documents", "perm": "document_register", "group": "Records",
                  "key": (), "first": ["document_name", "client_name", "category", "status"]},
    "attendance": {"label": "Attendance", "collection": "attendance", "perm": "attendance", "group": "People Matrix",
                   "key": (), "first": ["user_id", "date", "status", "check_in", "check_out"]},
    "salary_slips": {"label": "Salary Slips", "collection": "salary_slips", "perm": "salary_slips", "group": "People Matrix",
                     "key": (), "first": ["employee_name", "month", "year", "net_pay"]},
    "roc_companies": {"label": "ROC Sphere Companies", "collection": "roc_companies", "perm": "roc_sphere", "group": "ROC Sphere",
                      "key": ("cin",), "first": ["company_name", "cin", "category", "registered_address", "status"]},
    "roc_documents": {"label": "ROC Documents", "collection": "roc_documents", "perm": "roc_sphere", "group": "ROC Sphere",
                      "key": (), "first": ["company_id", "title", "doc_type", "created_at"]},
    "trademark_sphere": {"label": "Trademarks (My Portfolio)", "collection": "trademark_sphere", "perm": None, "group": "Trademark Sphere",
                         "key": ("application_no",), "first": ["mark_name", "application_no", "class_no", "status", "client_name"]},
    "gst_returns": {"label": "GST Returns", "collection": "gst_returns", "perm": None, "group": "GST Sphere",
                    "key": (), "first": ["gstin", "return_type", "period", "status"]},
    "todos": {"label": "To-dos", "collection": "todos", "perm": "tasks", "group": "Taskosphere",
              "key": ("title", "due_date"), "first": ["title", "status", "due_date"]},
}

# Never written to or read from a workbook: credentials, live sessions, device registrations, bulky binary data.
NEVER_EXPORT = {
    "users", "backup_jobs", "client_portal_reset_tokens", "copilot_sessions", "customer_usage", "identix_devices",
    "company_drive_connections", "company_drive_oauth_states", "session_manager", "desktop_devices", "desktop_pairings",
    "app_settings", "desktop_screenshots", "embeddings", "vector_embeddings", "dashboard_cache",
    "aiweave_provider_accounts", "gst_gsp_sessions", "client_portal_users", "sessions", "refresh_tokens",
}
# Records are written complete, but cannot be loaded back from Excel (see module docstring).
EXPORT_ONLY = {
    "journal_entries", "journal_lines", "posting_history", "posting_audit", "voucher_history", "voucher_counters",
    "voucher_numbers", "accounting_audit", "accounting_audit_trail", "accounting_audit_locks", "accounting_audit_sequences",
    "accounting_locks", "accounting_sequences", "accounting_posting_failures", "audit_logs", "password_access_logs",
    "gst_audit_logs", "workflow_audit", "fy_closings",
}
_GROUP_PREFIXES = (
    ("gst_", "GST Sphere"), ("itc_", "GST Sphere"), ("tm_", "Trademark Sphere"), ("trademark_", "Trademark Sphere"),
    ("roc_", "ROC Sphere"), ("aiweave_", "AIWeave"), ("desktop_", "Desktop Agent"), ("whatsapp_", "Messaging"),
    ("telegram_", "Messaging"), ("salary_", "People Matrix"), ("bank_", "Finix"), ("finix_", "Finix"), ("ai_", "AI"),
    ("compliance", "CompliGenie"), ("client_", "ClientSync"), ("leave", "People Matrix"), ("tds_", "Finix"),
    ("stock_", "Finix"), ("fx_", "Finix"), ("journal", "Finix"), ("accounting_", "Finix"), ("voucher_", "Finix"),
    ("posting_", "Finix"), ("gstin", "GST Sphere"), ("mis_", "MIS"), ("workflow_", "Automation"),
    ("approval_", "Automation"), ("automation_", "Automation"), ("einvoice_", "Finix"), ("ewaybill_", "Finix"),
)
_GROUP_EXACT = {
    "tasks": "Taskosphere", "todos": "Taskosphere", "reminders": "Taskosphere", "visits": "ClientSync", "clients": "ClientSync",
    "leads": "LeadSense", "quotations": "LeadSense", "invoices": "Finix", "payments": "Finix", "purchases": "Finix",
    "purchase_invoices": "Finix", "purchase_payments": "Finix", "purchase_returns": "Finix", "chart_of_accounts": "Finix",
    "attendance": "People Matrix", "holidays": "People Matrix", "departments": "People Matrix", "designations": "People Matrix",
    "identix_attendance": "People Matrix", "interview_candidates": "People Matrix", "staff_activity": "People Matrix",
    "performance_reviews": "People Matrix", "due_dates": "CompliGenie", "dsc_register": "Records", "passwords": "Records",
    "documents": "Records", "knowledge_base": "Records",
}
_SECRET_KEY_RE = re.compile(r"(password|passwd|secret|token|api_?key|private_?key|otp|credential|authorization|bearer)", re.I)


def _group_of(name: str) -> str:
    if name in _GROUP_EXACT:
        return _GROUP_EXACT[name]
    for prefix, group in _GROUP_PREFIXES:
        if name.startswith(prefix):
            return group
    return "Other"


def _generic_module(key: str) -> Optional[dict]:
    """Any other business collection of the licensee: every field exported, administrators only."""
    from backend import tenant_runtime

    if key in NEVER_EXPORT or key not in tenant_runtime.TENANT_COLLECTIONS or not re.fullmatch(r"[a-z0-9_]{2,64}", key):
        return None
    return {"label": _humanize(key), "collection": key, "perm": None, "key": (), "first": [], "group": _group_of(key),
            "generic": True}


def _is_export_only(key: str, module: dict) -> bool:
    return bool(module.get("export_only") or module.get("collection") in EXPORT_ONLY or key in EXPORT_ONLY)


def _drop_secrets(doc: Any) -> Any:
    if isinstance(doc, dict):
        return {k: _drop_secrets(v) for k, v in doc.items() if not _SECRET_KEY_RE.search(str(k))}
    if isinstance(doc, list):
        return [_drop_secrets(v) for v in doc]
    return doc


_PROTECTED_KEYS = {"_id", "tenant_id", "tenant_database_name", "license_id", "licence_id",
                   "commercial_customer_id", "journal_entry_id", "journal_id", "posting_id"}
_SYSTEM_KEY_PARTS = ("tenant", "license", "licence", "commercial_customer", "journal", "posting",
                     "ledger_", "accounting_", "voucher_id", "_hash", "sync_")


_TENANT_ONLY_PARTS = ("tenant", "license", "licence", "commercial_customer")


def _is_system_key(key: str, tenant_only: bool = False) -> bool:
    """tenant_only: export-only ledger data keeps its journal / posting links, only tenant identity goes."""
    k = str(key or "")
    if tenant_only:
        return k in {"_id", "tenant_id", "tenant_database_name", "license_id", "licence_id", "commercial_customer_id"} \
            or any(part in k for part in _TENANT_ONLY_PARTS)
    if k in _PROTECTED_KEYS:
        return True
    if k.endswith("_company_id") or k.endswith("_customer_id"):
        return True
    return any(part in k for part in _SYSTEM_KEY_PARTS)


def _clean(doc: Any, tenant_only: bool = False) -> Any:
    """Drop system / tenant keys at every level (company_id itself is handled separately)."""
    if isinstance(doc, dict):
        return {k: _clean(v, tenant_only) for k, v in doc.items() if not _is_system_key(k, tenant_only)}
    if isinstance(doc, list):
        return [_clean(v, tenant_only) for v in doc]
    return doc


_ACRONYMS = {"Dsc": "DSC", "Gst": "GST", "Hsn": "HSN", "Sac": "SAC", "Pan": "PAN", "Tds": "TDS", "Id": "ID"}


def _humanize(field: str) -> str:
    return " ".join(_ACRONYMS.get(w, w) for w in str(field).replace("_", " ").strip().title().split())


def _is_child_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(x, dict) for x in value)


def _render(value: Any) -> Any:
    """Readable cell value. Deterministic, so an untouched cell can be recognised."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, datetime):
        text = value.isoformat()
    elif isinstance(value, date):
        text = value.isoformat()
    elif isinstance(value, list) and all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in value) \
            and not any(isinstance(x, str) and "," in x for x in value):
        text = ", ".join(str(x) for x in value)
    elif isinstance(value, (dict, list)):
        text = json.dumps(json.loads(json_util.dumps(value, json_options=JSON_OPTS)), ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    text = ILLEGAL_CHARACTERS_RE.sub("", text)
    return text[:CELL_LIMIT]


def _same(cell: Any, original: Any) -> bool:
    rendered = _render(original)
    if cell in (None, "") and rendered in (None, ""):
        return True
    if isinstance(rendered, bool) or isinstance(cell, bool):
        return cell is rendered or (isinstance(cell, bool) and isinstance(rendered, bool) and cell == rendered)
    if isinstance(rendered, (int, float)) and isinstance(cell, (int, float)):
        return float(cell) == float(rendered)
    if isinstance(cell, datetime) and isinstance(rendered, str):
        return rendered.startswith(cell.date().isoformat())
    return str(cell if cell is not None else "") == str(rendered if rendered is not None else "")


def _parse_cell(cell: Any, original: Any) -> Any:
    """Typed value for an edited cell, guided by the original value's type."""
    if cell is None or cell == "":
        return None if original is None or not isinstance(original, (list, dict, str)) else (
            [] if isinstance(original, list) else ({} if isinstance(original, dict) else ""))
    if isinstance(cell, datetime):
        if isinstance(original, str) and len(original) == 10:
            return cell.date().isoformat()
        return cell.isoformat() if not isinstance(original, datetime) else cell
    if isinstance(original, bool):
        return cell if isinstance(cell, bool) else str(cell).strip().lower() in {"true", "yes", "1", "y"}
    if isinstance(original, int) and not isinstance(original, bool):
        try:
            f = float(cell)
            return int(f) if f.is_integer() else f
        except (TypeError, ValueError):
            return str(cell)
    if isinstance(original, float):
        try:
            return float(cell)
        except (TypeError, ValueError):
            return str(cell)
    if isinstance(original, (dict, list)):
        text = str(cell).strip()
        try:
            return json_util.loads(text, json_options=JSON_OPTS)
        except Exception:
            if isinstance(original, list):
                return [p.strip() for p in text.split(",") if p.strip()]
            return text
    if isinstance(original, str):
        return str(cell) if not isinstance(cell, float) or not cell.is_integer() else str(int(cell))
    if isinstance(cell, str):
        text = cell.strip()
        if text[:1] in "[{":
            try:
                return json_util.loads(text, json_options=JSON_OPTS)
            except Exception:
                pass
        return cell
    return cell


def _sheet_title(name: str, used: set) -> str:
    base = "".join(ch for ch in name if ch not in '[]:*?/\\')[:31] or "Sheet"
    title, n = base, 2
    while title.lower() in used:
        suffix = f" {n}"
        title, n = base[: 31 - len(suffix)] + suffix, n + 1
    used.add(title.lower())
    return title


def _write_rows(ws, headers: List[str], rows: List[List[Any]]):
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(vertical="center")
    for row in rows:
        ws.append([None] * len(row))
        r = ws.max_row
        for c, value in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c)
            cell.value = value
            if isinstance(value, str):
                cell.data_type = "s"  # never let "=..." text become a formula
    ws.freeze_panes = "B2"
    for idx, h in enumerate(headers, start=1):
        width = min(48, max(10, len(str(h)) + 2))
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width


# ── visibility / context (works in both apps) ────────────────────────────────

async def _company_filter(user: User) -> Optional[dict]:
    try:
        from backend.invoicing import _all_visible_companies_filter  # commercial multi-company scope
    except ImportError:
        return None
    flt = await _all_visible_companies_filter(user)
    return {"company_id": flt} if flt else None


def _require(user: User, module: dict, action: str) -> None:
    role = getattr(user, "role", "")
    if str(getattr(role, "value", role)).lower() == "admin":
        return
    flag = getattr(_deps, "MODULE_ACTION_MAP", {}).get(f"{module['perm']}.{action}")
    perms = _deps.get_user_permissions(user) if hasattr(_deps, "get_user_permissions") else {}
    if flag and perms.get(flag):
        return
    raise HTTPException(status_code=403, detail=f"You need {module['label']} {action} permission for this.")


def _module(key: str) -> dict:
    module = MODULES.get(key) or EXTRA_MODULES.get(key) or _generic_module(str(key or ""))
    if not module:
        raise HTTPException(status_code=404, detail=f"Unknown module '{key}'.")
    return module


async def _companies() -> List[dict]:
    return await db.companies.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}).to_list(10_000)


async def _users(user: Optional[User] = None) -> List[dict]:
    """Users of this installation / licensee only (logins may share an email
    across licensees in the commercial app)."""
    query: dict = {}
    if user is not None:
        flt = await _company_filter(user)
        if flt:
            query = flt
        else:
            try:
                import backend.tenant_runtime  # noqa: F401  (commercial: scope to the login company)
                if getattr(user, "company_id", None):
                    query = {"company_id": user.company_id}
            except ImportError:
                pass
    return await db.users.find(query, {"_id": 0, "id": 1, "email": 1, "full_name": 1, "name": 1}).to_list(50_000)


# ── export ───────────────────────────────────────────────────────────────────

def _collect_user_refs(value: Any, user_ids: set, found: set):
    if isinstance(value, str):
        if value in user_ids:
            found.add(value)
    elif isinstance(value, dict):
        for v in value.values():
            _collect_user_refs(v, user_ids, found)
    elif isinstance(value, list):
        for v in value:
            _collect_user_refs(v, user_ids, found)


def build_workbook(module_key: str, docs: List[dict], companies: List[dict], users: List[dict],
                   source: str = "") -> bytes:
    module = _module(module_key)
    tenant_only = _is_export_only(module_key, module)
    docs = [_clean({k: v for k, v in d.items() if k != "_id"}, tenant_only) for d in docs]
    if not module.get("keep_secrets"):
        docs = [_drop_secrets(d) for d in docs]
    comp_by_id = {c.get("id"): c for c in companies if c.get("id")}
    user_by_id = {u.get("id"): u for u in users if u.get("id")}

    main_fields: List[str] = []
    child_fields: Dict[str, List[str]] = {}
    seen_main, has_company = set(), False
    for d in docs:
        for k, v in d.items():
            if k == "company_id":
                has_company = True
            if _is_child_list(v) or k in child_fields:
                if _is_child_list(v):
                    cols = child_fields.setdefault(k, [])
                    for item in v:
                        for ck in item:
                            if ck not in cols and not _is_system_key(ck, tenant_only):
                                cols.append(ck)
                continue
            if k not in seen_main:
                seen_main.add(k)
                main_fields.append(k)
    main_fields = [f for f in main_fields if f not in child_fields]
    first = [f for f in module["first"] if f in seen_main]
    main_fields = first + sorted(f for f in main_fields if f not in first and f not in ("id", "company_id")) + \
        [f for f in ("id",) if f in seen_main]

    wb = Workbook()
    used: set = set()
    ws = wb.active
    ws.title = _sheet_title(module["label"], used)
    headers = ["Ref #"] + (["Company", "Company GSTIN"] if has_company else []) + main_fields
    rows = []
    for i, d in enumerate(docs, start=1):
        comp = comp_by_id.get(d.get("company_id")) or {}
        rows.append([i] + ([comp.get("name") or "", comp.get("gstin") or ""] if has_company else [])
                    + [_render(d.get(f)) for f in main_fields])
    _write_rows(ws, headers, rows)

    child_titles = {}
    for field, cols in child_fields.items():
        cws = wb.create_sheet(_sheet_title(_humanize(field), used))
        child_titles[field] = cws.title
        crow = []
        for i, d in enumerate(docs, start=1):
            for n, item in enumerate(d.get(field) or [], start=1):
                if isinstance(item, dict):
                    crow.append([i, n] + [_render(item.get(c)) for c in cols])
        _write_rows(cws, ["Ref #", "Item #"] + cols, crow)

    found: set = set()
    for d in docs:
        _collect_user_refs(d, set(user_by_id), found)
    pws = wb.create_sheet(_sheet_title("People", used))
    _write_rows(pws, ["User Id", "Email", "Name"],
                [[uid, user_by_id[uid].get("email") or "", user_by_id[uid].get("full_name") or user_by_id[uid].get("name") or ""]
                 for uid in sorted(found)])

    info = wb.create_sheet(_sheet_title("Info", used))
    _write_rows(info, ["Key", "Value"], [
        ["Format", FORMAT_MARKER], ["Version", FORMAT_VERSION], ["Module", module_key],
        ["Label", module["label"]], ["Records", len(docs)], ["Source", source],
        ["Exported At", datetime.now(timezone.utc).isoformat()],
        ["Child Sheets", json.dumps(child_titles)],
        ["Note", "Edit cells freely. Untouched cells re-import exactly; rows you delete are not imported."],
        ["Import", "Export only: this data cannot be loaded back from Excel; use the full backup (.onx)." if tenant_only else "Can be imported"],
        ["Page Note", module.get("note") or ""],
    ])

    rec = wb.create_sheet(RECORDS_SHEET)
    rec.append(["Ref #", "Part", "JSON"])
    for i, d in enumerate(docs, start=1):
        payload = json_util.dumps(d, json_options=JSON_OPTS)
        for part, start in enumerate(range(0, len(payload), CELL_LIMIT)):
            rec.append([i, part, payload[start:start + CELL_LIMIT]])
            rec.cell(row=rec.max_row, column=3).data_type = "s"
    rec.sheet_state = "veryHidden"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _is_admin_user(user: User) -> bool:
    role = getattr(user, "role", "")
    return str(getattr(role, "value", role)).lower() == "admin"


def _can(user: User, module: dict, action: str) -> bool:
    try:
        _require(user, module, action)
        return True
    except HTTPException:
        return False


@router.get("/data-export/modules")
async def list_modules(current_user: User = Depends(get_current_user)):
    """Curated pages everyone with access may use (kept for older clients)."""
    return [{"key": k, "label": m["label"]} for k, m in MODULES.items()]


@router.get("/data-export/overview")
async def modules_overview(current_user: User = Depends(get_current_user)):
    """Every module this user may export, grouped, with how many records each holds."""
    from backend import tenant_runtime

    named = list(MODULES) + list(EXTRA_MODULES)
    keys = named + sorted(k for k in tenant_runtime.TENANT_COLLECTIONS if k not in named)
    flt = dict(await _company_filter(current_user) or {})
    out = []
    for key in keys:
        try:
            module = _module(key)
        except HTTPException:
            continue
        if not _can(current_user, module, "view"):
            continue
        try:
            count = await db[module["collection"]].count_documents(flt)
        except Exception:
            count = 0
        out.append({"key": key, "label": module["label"], "group": module.get("group") or _group_of(key),
                    "records": count, "can_import": (not _is_export_only(key, module)) and _can(current_user, module, "create"),
                    "export_only": _is_export_only(key, module), "note": module.get("note") or ""})
    out.sort(key=lambda m: (m["group"], m["label"]))
    return out


@router.post("/data-export/{module_key}/export")
async def export_module(module_key: str, body: Optional[dict] = None, current_user: User = Depends(get_current_user)):
    module = _module(module_key)
    _require(current_user, module, "view")
    query: dict = dict(await _company_filter(current_user) or {})
    ids = [str(i) for i in ((body or {}).get("ids") or []) if i]
    if ids:
        query["id"] = {"$in": ids}
    docs = await db[module["collection"]].find(query).to_list(200_000)
    for field, (coll, fk) in (module.get("related") or {}).items():
        ids_ = [d.get("id") for d in docs if d.get("id")]
        rel_q = dict(await _company_filter(current_user) or {})
        rel_q[fk] = {"$in": ids_}
        grouped: Dict[str, list] = {}
        for rel in await db[coll].find(rel_q).to_list(500_000):
            rel.pop("_id", None)
            grouped.setdefault(rel.get(fk), []).append(rel)
        for d in docs:
            if grouped.get(d.get("id")):
                d[field] = grouped[d.get("id")]
    content = (await aside(build_workbook, module_key, docs, await _companies(), await _users(current_user),
                             source=str(getattr(_deps, "DB_NAME", "") or "")))
    name = f"{module['label'].replace(' & ', '_').replace(' ', '_')}_Full_Export_{datetime.now().strftime('%d-%b-%Y')}.xlsx"
    return StreamingResponse(io.BytesIO(content),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ── import ───────────────────────────────────────────────────────────────────

def _sheet_dicts(ws) -> List[dict]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    out = []
    for row in rows[1:]:
        if row is None or all(v in (None, "") for v in row):
            continue
        out.append({h: v for h, v in zip(headers, row) if h})
    return out


def _ref(value: Any) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _type_guides(records: List[dict]) -> Dict[str, Any]:
    """field -> a non-empty sample value, so typed-in rows get the column's type."""
    guides: Dict[str, Any] = {}
    for rec in records:
        for k, v in (rec or {}).items():
            if k not in guides and v not in (None, "", [], {}):
                guides[k] = v
    return guides


def _merge(cells: dict, original: Optional[dict], skip: set, guides: Optional[Dict[str, Any]] = None) -> dict:
    out = dict(original or {})
    for header, cell in cells.items():
        if header in skip:
            continue
        orig = (original or {}).get(header)
        if original is not None and header in original and _same(cell, orig):
            continue
        if orig is None and cell in (None, ""):
            continue  # blank cell and nothing stored before: leave the field out
        guide = orig if orig is not None else (guides or {}).get(header)
        value = _parse_cell(cell, guide)
        if isinstance(guide, list) and isinstance(value, str):
            value = [p.strip() for p in value.split(",") if p.strip()]
        if value is None and header not in out:
            continue
        out[header] = value
    return out


def parse_workbook(content: bytes) -> dict:
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read the Excel file: {exc}") from exc
    info_ws = next((wb[n] for n in wb.sheetnames if n.lower() == "info"), None)
    info = {str(r.get("Key")): r.get("Value") for r in _sheet_dicts(info_ws)} if info_ws else {}
    if info.get("Format") != FORMAT_MARKER:
        raise HTTPException(status_code=400, detail="This file is not a full module export from Taskosphere.")
    module_key = str(info.get("Module") or "")
    module = _module(module_key)
    try:
        child_titles = json.loads(info.get("Child Sheets") or "{}")
    except Exception:
        child_titles = {}

    originals: Dict[int, dict] = {}
    if RECORDS_SHEET in wb.sheetnames:
        parts: Dict[int, List[Tuple[int, str]]] = {}
        for row in list(wb[RECORDS_SHEET].iter_rows(values_only=True))[1:]:
            if not row or row[0] is None:
                continue
            parts.setdefault(_ref(row[0]), []).append((_ref(row[1]) or 0, str(row[2] or "")))
        for ref, chunks in parts.items():
            try:
                originals[ref] = json_util.loads("".join(c for _, c in sorted(chunks)), json_options=JSON_OPTS)
            except Exception:
                logger.warning("Unreadable original record %s in import file", ref)

    main_guides = _type_guides(list(originals.values()))
    main_title = next((n for n in wb.sheetnames if n not in {RECORDS_SHEET} and n.lower() not in {"info", "people"}
                       and n not in child_titles.values()), None)
    if not main_title:
        raise HTTPException(status_code=400, detail="The records sheet is missing from this file.")
    records, seen_refs = [], set()
    for row in _sheet_dicts(wb[main_title]):
        ref = _ref(row.get("Ref #"))
        original = originals.get(ref) if ref is not None and ref not in seen_refs else None
        if ref is not None:
            seen_refs.add(ref)
        doc = _merge(row, original, {"Ref #", "Company", "Company GSTIN"}, main_guides)
        doc["__ref"], doc["__company_label"], doc["__company_gstin"] = ref, row.get("Company"), row.get("Company GSTIN")
        records.append(doc)

    for field, title in child_titles.items():
        if title not in wb.sheetnames:
            continue  # sheet removed: keep the original lists
        child_guides = _type_guides([item for o in originals.values() for item in (o.get(field) or [])
                                     if isinstance(item, dict)])
        grouped: Dict[int, list] = {}
        for row in _sheet_dicts(wb[title]):
            ref = _ref(row.get("Ref #"))
            if ref is None:
                continue
            grouped.setdefault(ref, []).append(row)
        for doc in records:
            ref = doc["__ref"]
            orig_list = (originals.get(ref) or {}).get(field) if ref is not None else None
            orig_list = orig_list if isinstance(orig_list, list) else []
            rows = sorted(grouped.get(ref, []), key=lambda r: _ref(r.get("Item #")) or 0)
            items = []
            for row in rows:
                n = _ref(row.get("Item #"))
                orig = orig_list[n - 1] if n and 0 < n <= len(orig_list) and isinstance(orig_list[n - 1], dict) else None
                items.append(_merge(row, orig, {"Ref #", "Item #"}, child_guides))
            if items or ref in grouped or orig_list:
                doc[field] = items

    people = []
    people_ws = next((wb[n] for n in wb.sheetnames if n.lower() == "people"), None)
    if people_ws is not None:
        people = [{"id": str(r.get("User Id") or ""), "email": str(r.get("Email") or ""), "name": str(r.get("Name") or "")}
                  for r in _sheet_dicts(people_ws) if r.get("User Id")]
    return {"module": module_key, "label": module["label"], "records": records, "people": people, "info": info}


def _replace_strings(value: Any, mapping: Dict[str, str]) -> Any:
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [_replace_strings(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _replace_strings(v, mapping) for k, v in value.items()}
    return value


def _norm(v: Any) -> str:
    return " ".join(str(v or "").lower().replace(".", " ").split())


def _dup_key(module: dict, doc: dict) -> Optional[tuple]:
    key = tuple(_norm(doc.get(f)) for f in module["key"])
    return key if any(key) else None


async def _plan(parsed: dict, user: User, company_map: Dict[str, str], override: str) -> dict:
    module = _module(parsed["module"])
    companies = await _companies()
    by_id = {c["id"]: c for c in companies if c.get("id")}
    by_gstin = {str(c.get("gstin") or "").strip().upper(): c for c in companies if c.get("gstin")}
    by_name = {_norm(c.get("name")): c for c in companies if c.get("name")}

    users = await _users(user)
    users_by_email = {str(u.get("email") or "").strip().lower(): u for u in users if u.get("email")}
    user_map, unmatched = {}, []
    for p in parsed["people"]:
        target = users_by_email.get(p["email"].strip().lower()) if p["email"] else None
        if target:
            user_map[p["id"]] = target["id"]
        elif p["id"] not in {u.get("id") for u in users}:
            user_map[p["id"]] = str(user.id)
            unmatched.append(p)

    existing = await db[module["collection"]].find(dict(await _company_filter(user) or {}),
                                                   {"_id": 0, **{f: 1 for f in ("id",) + tuple(module["key"])}}).to_list(500_000)
    existing_ids = {e.get("id") for e in existing if e.get("id")}
    existing_keys = {k for k in (_dup_key(module, e) for e in existing) if k}

    current_company = str(getattr(user, "company_id", "") or "")
    company_labels: Dict[str, dict] = {}
    plan, file_keys = [], set()
    for raw in parsed["records"]:
        doc = {k: v for k, v in raw.items() if not k.startswith("__")}
        label = str(raw.get("__company_label") or "").strip()
        gstin = str(raw.get("__company_gstin") or "").strip().upper()
        source_company = str(doc.get("company_id") or "")
        target = None
        if override:
            target = by_id.get(override)
        elif label and company_map.get(label):
            target = by_id.get(company_map[label])
        else:
            target = by_id.get(source_company) or by_gstin.get(gstin) or by_name.get(_norm(label))
        if label or source_company:
            entry = company_labels.setdefault(label or source_company, {
                "label": label or source_company, "gstin": gstin, "ref": source_company, "count": 0,
                "suggested_company_id": (target or {}).get("id") if not override else None})
            entry["count"] += 1
        doc = _replace_strings(doc, user_map)
        doc = _clean(doc)
        company_id = (target or {}).get("id") or override or current_company
        if company_id:
            doc["company_id"] = company_id
        else:
            doc.pop("company_id", None)
        related = {}
        for field in (module.get("related") or {}):
            rows = doc.pop(field, None)
            if isinstance(rows, list):
                related[field] = [dict(r, company_id=company_id) if company_id else dict(r)
                                  for r in rows if isinstance(r, dict)]
        key = _dup_key(module, doc)
        status = "new"
        if doc.get("id") and doc["id"] in existing_ids:
            status = "duplicate"
        elif key and (key in existing_keys or key in file_keys):
            status = "duplicate"
        if key:
            file_keys.add(key)
        plan.append({"doc": doc, "status": status, "label": label, "related": related})
    return {"plan": plan, "companies": list(company_labels.values()), "unmatched_people": unmatched}


async def _insert_related(module: dict, doc: dict, related: dict, now: str, user: User) -> int:
    count = 0
    for field, rows in related.items():
        coll, fk = module["related"][field]
        for row in rows:
            row = dict(row)
            row[fk] = doc["id"]
            if not str(row.get("id") or "").strip():
                row["id"] = str(uuid.uuid4())
            elif await db[coll].find_one({"id": row["id"]}, {"_id": 1}):
                continue
            row.setdefault("created_at", now)
            row["imported_at"] = now
            await db[coll].insert_one(row)
            count += 1
    return count


def _refuse_export_only(key: str, module: dict) -> None:
    if _is_export_only(key, module):
        raise HTTPException(status_code=400, detail=f"{module['label']} is export-only: ledger and audit data cannot be loaded from Excel. "
                                                    "Use the full backup (.onx) to move it.")


@router.post("/data-export/import/preview")
async def preview_import(file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    parsed = (await aside(parse_workbook, await read_upload(file, refuse=True)))
    module = _module(parsed["module"])
    _refuse_export_only(parsed["module"], module)
    _require(current_user, module, "create")
    result = await _plan(parsed, current_user, {}, "")
    child_counts: Dict[str, int] = {}
    for item in result["plan"]:
        for k, v in list(item["doc"].items()) + list(item.get("related", {}).items()):
            if _is_child_list(v):
                child_counts[_humanize(k)] = child_counts.get(_humanize(k), 0) + len(v)
    return {
        "module": parsed["module"], "label": parsed["label"], "source": parsed["info"].get("Source"),
        "records": len(result["plan"]),
        "new": sum(1 for p in result["plan"] if p["status"] == "new"),
        "duplicates": sum(1 for p in result["plan"] if p["status"] == "duplicate"),
        "child_rows": child_counts,
        "companies": result["companies"],
        "unmatched_people": result["unmatched_people"],
        "sample": [
            {k: v for k, v in p["doc"].items() if not isinstance(v, (list, dict))} for p in result["plan"][:5]
        ],
    }


@router.post("/data-export/import")
async def import_module(
    file: UploadFile = File(...),
    company_map: str = Form("{}"),
    company_id: str = Form(""),
    current_user: User = Depends(get_current_user),
):
    parsed = (await aside(parse_workbook, await read_upload(file, refuse=True)))
    module = _module(parsed["module"])
    _refuse_export_only(parsed["module"], module)
    _require(current_user, module, "create")
    try:
        cmap = {str(k): str(v) for k, v in (json.loads(company_map or "{}") or {}).items() if v}
    except Exception:
        cmap = {}
    result = await _plan(parsed, current_user, cmap, (company_id or "").strip())
    now = datetime.now(timezone.utc).isoformat()
    imported, skipped, errors, related_imported = 0, 0, [], 0
    collection = db[module["collection"]]
    for index, item in enumerate(result["plan"], start=1):
        if item["status"] == "duplicate":
            skipped += 1
            continue
        doc = item["doc"]
        if not str(doc.get("id") or "").strip():
            doc["id"] = str(uuid.uuid4())
        doc.setdefault("created_at", now)
        doc.setdefault("created_by", str(current_user.id))
        doc["imported_at"] = now
        inserted = False
        try:
            await collection.insert_one(dict(doc))
            inserted = True
        except Exception as exc:  # e.g. the id is taken by a record you cannot see
            if "duplicate" in str(exc).lower():
                doc["id"] = str(uuid.uuid4())
                try:
                    await collection.insert_one(dict(doc))
                    inserted = True
                except Exception as exc2:  # noqa: BLE001
                    errors.append(f"Row {index}: {exc2}")
            else:
                errors.append(f"Row {index}: {exc}")
        if inserted:
            imported += 1
            try:
                related_imported += await _insert_related(module, doc, item.get("related") or {}, now, current_user)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Row {index} (related rows): {exc}")
    return {
        "module": parsed["module"], "label": parsed["label"], "imported": imported,
        "skipped_duplicates": skipped, "errors": errors[:50], "related_imported": related_imported,
        "people_reassigned_to_you": [p.get("name") or p.get("email") for p in result["unmatched_people"]],
    }
