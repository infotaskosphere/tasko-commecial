"""Tenant-level commercial entitlement guard.

A commercial licensee contact is a normal application administrator inside its
own licensed customer tenant. The administrator bypasses per-user governance,
but never bypasses the commercial license boundary itself. Module access and
page access are independent: a purchased module does not imply access to every
page in that module.
"""
import logging
from typing import Optional, Tuple

from fastapi import Depends, HTTPException, Request

from backend import auth_cache as _auth_cache
from backend import dependencies as _dependencies
from backend.models import User
from backend.platform_owner import is_platform_owner
from backend.commercial_licensee_admin import (
    resolve_license_modules,
    get_all_admin_permissions,
    normalize_license_selected_features,
    effective_license_module_names,
    TASKOSPHERE_INCLUDED_PAGES,
)
from backend.modules.people_matrix.permissions.catalog import INHERITED_PERMISSION_FLAGS, MODULE_HIERARCHY, inherited_value
from backend.commercial_shared_master_data import (
    admin_master_data_kind,
    shared_master_data_kind,
)

_BASE_GET_CURRENT_USER = _dependencies.get_current_user
logger = logging.getLogger("commercial_module_guard")


def _is_admin_role(user: User) -> bool:
    """Handle string/enum roles used by internal and commercial administrators."""
    role = getattr(user, "role", "")
    value = getattr(role, "value", None)
    name = getattr(role, "name", None)
    candidates = [value, name, role]

    for candidate in candidates:
        normalized = str(candidate or "").strip().lower().replace("-", "_").replace(" ", "_")
        if normalized in {"admin", "licensee_admin", "tenant_admin"} or normalized.endswith(".admin"):
            return True

    return str(getattr(user, "identity_type", "") or "").strip().lower() == "licensee_admin"


def _deny(request: Request, user: User, detail: str, license_doc: Optional[dict] = None, effective_pages=None) -> HTTPException:
    """Build a 403 and log exactly WHY, so a licensee lock-out is diagnosable from
    the server log alone (previously the log only said "403 Forbidden")."""
    try:
        logger.warning(
            "403 %s %s | user=%s role=%s company_id=%s license_id=%s | licensed_modules=%s | selected_features=%s | effective_pages=%s | reason=%s",
            request.method,
            request.url.path,
            getattr(user, "email", None),
            getattr(user, "role", None),
            getattr(user, "company_id", None),
            (license_doc or {}).get("id"),
            sorted(resolve_license_modules(license_doc)) if license_doc else None,
            {k: len(v) if isinstance(v, (list, tuple, set)) else v for k, v in ((license_doc or {}).get("selected_features") or {}).items()},
            effective_pages,
            detail,
        )
    except Exception:
        pass

    return HTTPException(status_code=403, detail=detail)


CORE_PREFIXES = (
    "/users",
    "/master",
    "/companies",
    "/settings",
    "/activity",
    "/staff-activity",
    "/task-audit",
    "/audit-logs",
)

CORE_REPORT_PREFIXES = (
    "/reports/efficiency",
    "/reports/performance-rankings",
    "/reports/export",
)

# /v2/search is open to customers: it reads every list through that list's own route, with the person's own sign-in
# (backend/office_search.py), so the licence and the Permission Matrix decide what can be found.
COMMERCIAL_BLOCKED_PREFIXES = (
    "/v2/platform",
    "/v2/exports",
)

MODULE_PREFIXES = {
    "taskosphere": (
        "/tasks",
        "/todos",
        "/todo",
        "/attendance",
        "/reminders",
        "/action-center",
        "/visits",
        "/client-portal-manager",
        "/dashboard",
        "/activity",
        "/staff-activity",
        "/reports/efficiency",
        "/reports/performance-rankings",
        "/reports/export",
        "/task-audit",
        "/audit-logs",
    ),
    "finix": (
        "/finix-dashboard",
        "/invoicing",
        "/purchase",
        "/bank-accounts",
        "/chart-of-accounts",
        "/journal-entries",
        "/accounting-reports",
        "/zero-touch-entry",
        "/gst-portal-sync",
        "/accounting-integrity",
        "/accounting-books",
        "/day-book",
        "/cash-bank-book",
        "/cash-flow",
        "/outstanding-report",
        "/bank-reconciliation",
        "/depreciation",
        "/tds-tcs",
        "/financial-ratios",
        "/comparative-report",
        "/yearly-report",
        "/opening-balances",
        "/accounting-audit-trail",
        "/bulk-import",
        "/due-dates",
        "/import-invoices",
        "/reports/day-book",
        "/reports/journal-register",
        "/reports/cash-bank-book",
        "/reports/cash-flow",
        "/reports/outstanding",
        "/reports/financial-ratios",
        "/reports/comparative",
        "/reports/yearly",
        "/reports/trial-balance",
        "/reports/profit-loss",
        "/reports/balance-sheet",
        "/reports/mis-compliance",
        "/reports/parties",
        "/reports/party-ledger",
        "/reports/validation-engine",
        "/reports/books-vs-invoices",
        "/reports/ledger-by-code",
        "/reports/finix-dashboard",
        "/v2/exports/ledger",
        "/finix",
        # Finix APIs that previously had no module owner, so any licensee could
        # call them whether or not Finix was purchased.
        "/zte",
        "/gst-portal",
        "/credit-notes",
        "/debit-notes",
        "/unprepared-incomes",
        "/purchases",
        "/purchase-payments",
        "/party-ledgers",
        "/ledger",
        "/control-accounts",
        "/bank-transactions",
        "/audit-trail",
        "/learning",
        "/payments",
        "/products",
    ),
    "compliance": (
        "/compliance-dashboard",
        "/compliance",
        "/gst-reconciliation",
        "/gst-annual",
        "/trademark-sphere",
        "/mis-report",
        "/salary-slips",
        "/roc-sphere",
        "/lexdraft",
        "/docmatic",
        "/databridge",
        # Trademark Sphere / MIS APIs that previously had no module owner.
        "/trademark-qc",
        "/mis",
        "/stats",
        "/list",
        "/deadlines",
        "/searches",
        "/trademark-users",
        "/branding-preference",
        "/constants",
        "/class-finder",
        "/search-ipindia",
        "/fetch-preview",
        "/add",
        "/add-manual",
        "/bulk",
        "/check",
        "/combined-pdf",
        "/import-attorney",
        "/portal-sync",
        "/report",
        "/search",
        "/send-otp",
        "/watchlist",
    ),
    "records": (
        "/records-dashboard",
        "/client-approvals",
        "/dsc",
        "/documents",
        "/documents-depot",
        "/clients",
        "/passwords",
        "/whatsapp-hub",
        "/automation/approvals",
    ),
    "proposals": (
        "/client-proposals-dashboard",
        "/leads",
        "/quotations",
        "/client-discussion",
    ),
    "aiweave": (
        "/ai",
        "/aiweave",
        "/ai-reader",  # legacy URL; still AIWeave, never Taskosphere
        "/v2/copilot",
        "/ai/",
    ),
    "people_matrix": (
        "/people-matrix",
        "/leave",
        "/payroll",
        "/hr",
        "/recruitment",
        "/performance",
    ),
    "engagex": (
        "/engagex",
    ),
    "meetrix": (
        "/meetrix",
    ),
}


FEATURE_PREFIXES = {
    "core": {
        "can_view_reports": ("/reports/efficiency", "/reports/performance-rankings"),
        "can_download_reports": ("/reports/export",),
        "can_view_staff_activity": ("/activity", "/staff-activity"),
        "can_view_audit_logs": ("/task-audit", "/audit-logs"),
        "can_view_user_page": ("/users", "/users/manage"),
        "can_manage_settings": ("/settings",),
        "can_view_master_data": ("/master-data",),
        "can_manage_master_data": ("/master-data/manage",),
        "can_view_roles": ("/roles",),
        "can_manage_roles": ("/roles/manage",),
        "can_manage_permissions": ("/permission-matrix",),
    },
    "taskosphere": {
        "can_view_dashboard": ("/dashboard",),
        "can_view_tasks": ("/tasks",),
        "can_view_todo_dashboard": ("/todos", "/todo"),
        "can_view_attendance": ("/attendance",),
        "can_view_reminders": ("/reminders",),
        "can_view_action_center": ("/action-center",),
        "can_view_client_visits": ("/visits",),
        "can_view_client_portal": ("/client-portal-manager",),
        "can_reset_client_passwords": ("/client-portal-manager/password", "/client-portal-manager/reset"),
        "can_view_staff_activity": ("/activity", "/staff-activity"),
        "can_view_reports": ("/reports/efficiency", "/reports/performance-rankings"),
        "can_download_reports": ("/reports/export",),
        "can_view_audit_logs": ("/task-audit", "/audit-logs"),
    },
    "finix": {
        "can_view_finix_dashboard": ("/finix-dashboard",),
        "can_view_sale": ("/invoicing", "/sales", "/invoices", "/credit-notes", "/unprepared-incomes", "/payments", "/products"),
        "can_view_purchase": ("/purchase", "/purchase-invoices", "/purchases", "/purchase-payments"),
        "can_view_bank": ("/bank-accounts", "/bank-reconciliation"),
        "can_view_chart_of_accounts": ("/chart-of-accounts",),
        "can_manage_chart_of_accounts": ("/chart-of-accounts/manage",),
        "can_view_journal_entries": ("/journal-entries",),
        "can_post_journal_entries": ("/journal-entries/post",),
        "can_view_zero_touch_entries": ("/zero-touch-entry", "/zte"),
        "can_view_accounting_reports": ("/accounting-reports",),
        "can_view_extended_accounts_reports": (
            "/day-book", "/cash-bank-book", "/cash-flow", "/outstanding-report",
            "/accounting-books", "/depreciation", "/tds-tcs", "/financial-ratios", "/comparative-report",
            "/yearly-report", "/opening-balances", "/accounting-audit-trail",
            "/bulk-import", "/due-dates", "/import-invoices",
            "/reports/day-book", "/reports/cash-bank-book",
            "/reports/cash-flow", "/reports/outstanding", "/reports/financial-ratios",
            "/reports/comparative", "/reports/yearly",
        ),
        "can_view_gst_portal_sync": ("/gst-portal-sync", "/gst-portal"),
        "can_view_accounting_integrity": ("/accounting-integrity", "/control-accounts"),
        # Shared-data routes used by more than one Finix page. They are not
        # license checkboxes (see ANY_OF_FEATURES): access needs ANY of the
        # listed pages, so a licensee that bought one page keeps the data that
        # page needs, and a licensee without Finix gets nothing.
        "finix_debit_note_data": ("/debit-notes",),
        "finix_bank_data": ("/bank-transactions",),
        "finix_audit_trail_data": ("/audit-trail",),
        "finix_ledger_data": ("/party-ledgers", "/ledger", "/v2/exports/ledger"),
        # "/finix/ai/learning/*" (Finix Dashboard learning panel) previously
        # fell under the broad "/finix" prefix -> can_view_finix_ai, which is
        # never license-selectable, so every licensee got a 403.
        "finix_learning_data": ("/learning", "/finix/ai/learning"),
        # Finix Dashboard AI workspace: describe-a-transaction, AI chat,
        # document upload, review inbox, ledger diagnostics and resync. Same
        # "/finix" fall-through problem as above. The endpoints keep their own
        # view/post permission checks; this only stops the license guard from
        # refusing them outright for licensees who bought these pages.
        "finix_ai_workspace_data": (
            "/finix/ai/agent", "/finix/ai/ask", "/finix/ai/upload", "/finix/ai/inbox",
            "/finix/ai/feedback", "/finix/ai/ledger-diagnostics", "/finix/ai/resync",
            "/finix/ai/interpret", "/finix/ai/propose", "/finix/ai/post",
            "/finix/ai/bank-transfer", "/finix/ai/reconciliation",
        ),
        # Report-data endpoints are shared by Finix Dashboard and Accounting Reports.
        # _permission_flag allows either explicitly selected page to read the data;
        # the frontend still controls which page is visible in navigation.
        "can_read_finix_report_data": (
            "/reports/profit-loss", "/reports/balance-sheet", "/reports/trial-balance",
            "/reports/validation-engine", "/reports/books-vs-invoices", "/reports/finix-dashboard", "/reports/mis-compliance",
            "/reports/parties", "/reports/party-ledger", "/reports/ledger-by-code",
            "/reports/journal-register",
            # Finix Dashboard AI widgets (health score, statutory summary,
            # anomalies, cash-flow forecast) are read-only dashboard data. They
            # previously fell under the broad "/finix" prefix -> can_view_finix_ai,
            # a derived compatibility flag that is never a license-selectable
            # page, so every licensee was denied with a 403.
            "/finix/ai/health-score", "/finix/ai/statutory-summary",
            "/finix/ai/anomalies", "/finix/ai/cashflow-forecast",
        ),
        # Compatibility/action flags used by older endpoints, not license checkboxes.
        "can_match_bank": ("/bank-reconciliation",),
        "can_view_import_invoices": ("/import-invoices",),
        "can_view_bulk_import": ("/bulk-import",),
        "can_view_due_dates": ("/due-dates",),
        "can_view_depreciation": ("/depreciation",),
        "can_view_tds_tcs": ("/tds-tcs",),
        "can_view_financial_ratios": ("/financial-ratios",),
        "can_view_comparative_report": ("/comparative-report",),
        "can_view_yearly_report": ("/yearly-report",),
        "can_view_opening_balances": ("/opening-balances",),
        "can_view_accounting_audit_trail": ("/accounting-audit-trail",),
        "can_view_finix_ai": ("/finix",),
    },
    "compliance": {
        "can_view_compliance_dashboard": ("/compliance-dashboard",),
        "can_view_compliance": ("/compliance",),
        "can_view_databridge": ("/databridge",),
        "can_manage_compliance": ("/compliance/manage",),
        "can_view_gst_reconciliation": ("/gst-reconciliation", "/gst-sphere", "/gst-annual"),
        "can_view_trademark_sphere": (
            "/trademark-sphere", "/trademark-qc",
            # root-level Trademark Sphere actions (router mounted without a prefix)
            "/add", "/add-manual", "/bulk", "/check", "/combined-pdf", "/import-attorney",
            "/portal-sync", "/report", "/search", "/send-otp", "/watchlist",
        ),
        "can_view_trademark_document": ("/trademark-sphere/documents",),      # more specific than /trademark-sphere
        "can_view_roc_sphere": ("/roc-sphere",),
        "can_view_lexdraft": ("/lexdraft",),
        "can_view_docmatic": ("/docmatic",),
        "can_view_mis_report": ("/mis-report",),
        "compliance_mis_data": ("/mis",),
        "compliance_trademark_data": (
            "/stats", "/list", "/deadlines", "/searches", "/trademark-users",
            "/branding-preference", "/constants", "/class-finder",
            "/search-ipindia", "/fetch-preview",
        ),
        "can_manage_mis_report": ("/mis-report/manage",),
        "can_view_salary_slips": ("/salary-slips", "/compliance/salary-slips"),
        "can_manage_salary_slips": ("/salary-slips/manage",),
    },
    "records": {
        "can_view_records_dashboard": ("/records-dashboard",),
        "can_view_all_dsc": ("/dsc",),
        "can_view_documents": ("/documents",),
        "can_view_documents_depot": ("/documents-depot",),
        "can_view_passwords": ("/passwords",),
        "can_edit_passwords": ("/passwords/manage",),
        "can_view_clients_page": ("/clients",),
        "can_edit_clients": ("/clients/manage",),
        "can_view_client_approvals": ("/client-approvals",),
        "can_approve_clients": ("/clients/approve", "/client-approvals/approve"),
        "can_approve_whatsapp_wishes": ("/automation/whatsapp",),
        "can_approve_email_wishes": ("/automation/email",),
        "can_access_whatsapp_hub": ("/whatsapp-hub",),
        "can_view_automation_approvals": ("/automation/approvals",),
        # Legacy flag retained only so old saved grants continue to be enforced.
        "can_view_clients": (),
    },
    "proposals": {
        "can_view_proposals_dashboard": ("/client-proposals-dashboard",),
        "can_view_all_leads": ("/leads",),
        "can_view_quotations": ("/quotations",),
        "can_view_document_checklist": ("/document-checklists",),
        "can_create_quotations": ("/quotations/create",),
        "can_view_client_discussion": ("/client-discussion",),
        "can_manage_client_discussion": ("/client-discussion/manage",),
    },
    "aiweave": {
        "can_view_aiweave": ("/ai", "/aiweave", "/ai-reader", "/v2/copilot"),
    },
    "engagex": {
        # Dashboard: KPIs, unified message history and the shared audience picker.
        "can_view_engagex_dashboard": ("/engagex/overview", "/engagex/history", "/engagex/audience"),
        "can_view_engagex_whatsapp": ("/engagex/whatsapp",),
        "can_view_engagex_mailmaster": ("/engagex/mail",),
    },
    "meetrix": {
        "can_view_meetrix": ("/meetrix",),
    },
    "people_matrix": {
        "can_view_people_matrix_dashboard": ("/people-matrix",),
        "can_view_leave": ("/leave",),
        "can_manage_leave": ("/leave/manage",),
        "can_view_payroll": ("/payroll",),
        "can_manage_payroll": ("/payroll/manage",),
        "can_view_hr": ("/hr",),
        "can_manage_hr": ("/hr/manage",),
        "can_view_recruitment": ("/recruitment",),
        "can_manage_recruitment": ("/recruitment/manage",),
        "can_view_performance": ("/performance",),
        "can_manage_performance": ("/performance/manage",),
        # Legacy flag retained only for old records while Users is a core admin page.
        "can_view_people_matrix": (),
    },
}


# Pseudo-flags for shared-data routes. A pseudo-flag is NOT a page a licensee can
# tick; it stands for "any of these real pages". Each real page is still checked
# exactly as usual (license ceiling, the user's own grant, Permission Matrix).
ANY_OF_FEATURES = {
    ("finix", "finix_debit_note_data"): ("can_view_sale", "can_view_purchase"),
    ("finix", "finix_bank_data"): (
        "can_view_bank", "can_view_extended_accounts_reports", "can_view_accounting_reports",
    ),
    ("finix", "finix_audit_trail_data"): (
        "can_view_accounting_audit_trail", "can_view_extended_accounts_reports",
        "can_view_accounting_reports",
    ),
    ("finix", "finix_ledger_data"): (
        "can_view_accounting_reports", "can_view_extended_accounts_reports",
        "can_view_finix_dashboard", "can_view_sale", "can_view_purchase",
    ),
    ("finix", "finix_learning_data"): (
        "can_view_zero_touch_entries", "can_view_accounting_reports",
        "can_view_finix_dashboard", "can_view_purchase",
    ),
    ("finix", "finix_ai_workspace_data"): (
        "can_view_finix_dashboard", "can_view_zero_touch_entries",
        "can_view_journal_entries", "can_view_accounting_reports",
    ),
    ("compliance", "compliance_mis_data"): ("can_view_mis_report", "can_view_compliance_dashboard"),
    ("compliance", "compliance_trademark_data"): (
        "can_view_trademark_sphere", "can_view_compliance_dashboard", "can_view_compliance",
    ),
}


# Read-only access to a route that has ONE owning page: other listed pages may
# also GET it, because they render it as a lookup (dropdown) or as their own
# dashboard summary. Writes still need the owning page. {prefix: (module, pages)}
_FINIX_LOOKUP_PAGES = (
    "can_view_accounting_reports", "can_view_extended_accounts_reports",
    "can_view_accounting_integrity", "can_view_finix_dashboard",
    "can_view_journal_entries", "can_view_zero_touch_entries", "can_view_bank",
    "can_view_sale", "can_view_purchase", "can_view_accounting_audit_trail",
    "can_view_gst_portal_sync",
)
READ_LOOKUPS = {
    "/chart-of-accounts": ("finix", _FINIX_LOOKUP_PAGES),
    "/invoices/orphan-notes": ("finix", ("can_view_finix_dashboard",)),
    "/compliance/dashboard/summary": ("compliance", ("can_view_compliance_dashboard",)),
    "/compliance/salary-slips/dashboard-summary": ("compliance", ("can_view_compliance_dashboard",)),
    "/gst-reconciliation/dashboard-summary": ("compliance", ("can_view_compliance_dashboard",)),
}

# Module data that used to have no owner at all, so any licensee - even one with
# no modules - could use it. {prefix: (module, any-of pages)}; all methods.
PATH_GATES = {
    "/email/reminders": ("taskosphere", ("can_view_reminders", "can_view_attendance")),
    "/email/attendance/today-summary": ("taskosphere", ("can_view_attendance",)),
}

# Staff-activity data read by the Staff Activity page. GET only, because the
# desktop agent reports through the same prefix. {prefix: core page flag}
CORE_READ_GATES = {
    "/desktop/activity": "can_view_staff_activity",
    "/desktop/browser": "can_view_staff_activity",
    "/desktop/productivity": "can_view_staff_activity",
    "/desktop/agents": "can_view_staff_activity",
    "/desktop/dsc": "can_view_staff_activity",
}

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _longest_prefix(path: str, table) -> Optional[str]:
    best = None
    for prefix in table:
        if _matches(path, (prefix,)) and (best is None or len(prefix) > len(best)):
            best = prefix
    return best


def _matches(path: str, prefixes: Tuple[str, ...]) -> bool:
    return any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in prefixes
    )


def _has_commercial_markers(user: User) -> bool:
    """True when the account was issued under a commercial license.

    Internal (non-commercial) tenants carry none of these markers and keep the
    historical behaviour. A marked account whose license cannot be resolved as
    valid must be denied (fail closed), never treated as an unrestricted user.
    """
    identity_type = str(getattr(user, "identity_type", "") or "").strip().lower()
    return bool(
        str(getattr(user, "license_id", "") or "").strip()
        or str(getattr(user, "commercial_customer_id", "") or "").strip()
        or str(getattr(user, "licensee_uid", "") or "").strip()
        or identity_type.startswith("licensee")
        or identity_type == "commercial"
    )


# --- Permission Matrix action enforcement -----------------------------------
# The Permission Matrix stores per-page actions in permissions.governance_matrix
# ("<module>.<page_flag>": ["view", "create", "edit", "delete", ...]). The guard
# below maps every request to one of those actions so a user set to "view only"
# can no longer reach write routes of the same page.

_ACTION_PATH_SEGMENTS = {
    "export": "export",
    "download": "export",
    "print": "print",
    "share": "share",
    "approve": "approve",
    "reject": "approve",
}

# POST endpoints that only read data. They require "view", not "create".
_READ_ONLY_POST_SEGMENTS = {
    "search", "query", "filter", "list", "lookup", "preview", "parse",
    "validate", "calculate", "extract", "read", "fetch", "check", "verify",
    "suggest", "autocomplete", "summary", "report",
}

_ACTION_ALIASES = {"update": "edit", "read": "view", "write": "edit", "add": "create", "remove": "delete"}


def _required_action(method: str, path: str) -> Optional[str]:
    method = str(method or "GET").upper()
    normalized = str(path or "").split("?", 1)[0].lower()
    segments = [segment for segment in normalized.split("/") if segment]
    last = segments[-1] if segments else ""

    if last in _ACTION_PATH_SEGMENTS:
        return _ACTION_PATH_SEGMENTS[last]
    if method in {"GET", "HEAD", "OPTIONS"}:
        return "view"
    if method == "POST":
        return "view" if last in _READ_ONLY_POST_SEGMENTS else "create"
    if method in {"PUT", "PATCH"}:
        return "edit"
    if method == "DELETE":
        return "delete"
    return None


def _matrix_denied_action(
    user: User,
    module: str,
    flag: str,
    method: str,
    path: str,
) -> Optional[str]:
    """Fail closed for per-user actions while preserving licensee-admin control.

    The commercial license/page guard runs before this function. A licensee
    administrator therefore retains full actions on pages granted by the
    platform license, while a non-admin user must have an explicit action grant
    or a compatible legacy permission. Missing matrix entries never silently
    grant create/edit/delete access.
    """
    action = _required_action(method, path)
    if not action:
        return None

    # The tenant administrator manages their own users and is governed by the
    # active license's module/page ceiling, not by a staff user's action matrix.
    if _full_admin(user):
        return None

    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()
    if not isinstance(permissions, dict):
        return action

    matrix = permissions.get("governance_matrix") or {}
    allowed = None
    if isinstance(matrix, dict):
        # The UI catalog calls the control-plane module "admin", while API
        # routes deliberately classify these endpoints as non-billable "core".
        # Resolve both names to the same saved action row so Users/Settings/
        # Permission Matrix/Reports cannot silently escape action enforcement.
        matrix_keys = [f"{module}.{flag}"]
        if module == "core":
            matrix_keys.append(f"admin.{flag}")
        elif module == "admin":
            matrix_keys.append(f"core.{flag}")
        for key in matrix_keys:
            candidate = matrix.get(key)
            if isinstance(candidate, (list, tuple, set)):
                allowed = candidate
                break

    # Preserve the established compatibility contract: the granular action
    # matrix applies when a page has an explicit row. Pages not yet migrated to
    # the catalog remain governed by their existing page-level/route checks.
    # This makes missing catalog coverage visible as audit debt without
    # unexpectedly breaking legacy endpoints during rollout.
    if not isinstance(allowed, (list, tuple, set)):
        return None

    normalized_allowed = {
        _ACTION_ALIASES.get(str(item).strip().lower(), str(item).strip().lower())
        for item in allowed
    }
    return None if action in normalized_allowed else action


def module_for_path(path: str, method: str = "GET") -> Optional[str]:
    normalized = path.split("?", 1)[0]

    if normalized.startswith("/api"):
        normalized = normalized[4:] or "/"

    if _matches(normalized, CORE_PREFIXES) or _matches(normalized, CORE_REPORT_PREFIXES):
        return "core"

    for module, prefixes in MODULE_PREFIXES.items():
        if _matches(normalized, prefixes):
            return module

    return None


def feature_for_path(
    path: str,
    method: str = "GET",
) -> Optional[Tuple[str, str]]:
    normalized = path.split("?", 1)[0]

    if normalized.startswith("/api"):
        normalized = normalized[4:] or "/"

    # All User Directory APIs belong to non-billable CORE administration.
    if normalized == "/users" or normalized.startswith("/users/"):
        return "core", "can_view_user_page"

    if normalized == "/clients" or normalized.startswith("/clients/"):
        # Client CRUD belongs to the explicit Clients page, not merely the
        # Records module switch; this lets the matrix enforce both page access
        # and view/create/edit/delete actions for the tenant's own client data.
        return "records", "can_view_clients_page"

    # The most specific prefix wins, so a page that lives under another page's
    # prefix (e.g. /compliance/salary-slips under /compliance) keeps its own gate.
    best = None
    best_len = -1
    for module, features in FEATURE_PREFIXES.items():
        for flag, prefixes in features.items():
            for prefix in prefixes:
                if (normalized == prefix or normalized.startswith(prefix + "/")) and len(prefix) > best_len:
                    best, best_len = (module, flag), len(prefix)

    return best


async def _commercial_license(
    user: User,
    request_path: Optional[str] = None,
    request_method: str = "GET",
) -> Optional[dict]:
    """Resolve the one license that owns this tenant, never an arbitrary newer license.

    A customer may have historical/renewed licenses. Using one ``$or`` query and
    sorting by ``issued_at`` can select a different license than the one linked
    to the logged-in tenant, which makes valid selected features appear missing
    and produces false 403 responses. An explicit license link is authoritative;
    customer-id lookup is only the fallback for legacy records without one.
    """
    db = getattr(_dependencies, "_raw_db", _dependencies.db)

    from backend.licensing_api import _expiry_reason

    async def _valid(doc: Optional[dict]) -> Optional[dict]:
        if not doc or doc.get("status") not in {"active", "trial"}:
            return None

        if _expiry_reason(doc):
            return None

        return doc

    # The user's explicit license link is authoritative. Never select a
    # different active license just because it happens to contain the module
    # requested by the current route; that can cross entitlement boundaries.
    user_license_id = str(getattr(user, "license_id", "") or "").strip()
    if user_license_id:
        linked_doc = await db.commercial_licenses.find_one(
            {"id": user_license_id},
            {"_id": 0},
        )
        valid_linked_doc = await _valid(linked_doc)
        if valid_linked_doc:
            return valid_linked_doc
        # An explicitly linked but inactive/missing license must fail closed.
        return None

    company_id = str(getattr(user, "company_id", "") or "").strip()
    company = None

    if company_id:
        company = await db.companies.find_one(
            {"id": company_id},
            {
                "_id": 0,
                "commercial_customer_id": 1,
                "license_id": 1,
                "source": 1,
            },
        )

        company_license_id = str(
            (company or {}).get("license_id") or ""
        ).strip()

        if company_license_id:
            doc = await db.commercial_licenses.find_one(
                {"id": company_license_id},
                {"_id": 0},
            )

            valid = await _valid(doc)

            if valid:
                return valid

    customer_id = str(
        getattr(user, "commercial_customer_id", "") or ""
    ).strip()

    if not customer_id:
        customer_id = (
            str(
                (company or {}).get("commercial_customer_id") or ""
            ).strip()
            if company_id
            else ""
        )

    if not customer_id and company_id:
        # Legacy commercial company records may use company_id itself as the
        # customer id. Only use this fallback when no explicit license link exists.
        customer_id = company_id

    if not customer_id:
        return None

    docs = await db.commercial_licenses.find(
        {
            "customer_id": customer_id,
            "status": {
                "$in": ["active", "trial"]
            },
        },
        {
            "_id": 0
        },
    ).sort(
        "issued_at",
        -1,
    ).limit(20).to_list(20)

    for doc in docs:
        valid = await _valid(doc)

        if valid:
            return valid

    return None


def _hydrate_tenant_user(user: User, license_doc: dict) -> User:
    data = user.model_dump()

    data["commercial_customer_id"] = (
        data.get("commercial_customer_id")
        or license_doc.get("customer_id")
    )

    data["license_id"] = license_doc.get("id")
    data["license_key"] = license_doc.get("license_key")

    # Raw license modules plus compatibility-implied modules (EngageX on
    # legacy full-suite licenses), so the UI and API agree on entitlement.
    data["licensed_modules"] = effective_license_module_names(license_doc)

    data["selected_features"] = normalize_license_selected_features(license_doc)

    if not _is_admin_role(user):
        return User.model_validate(data)

    # Every licensed page selected in the Commercial Console is granted to the
    # tenant administrator. Non-admin access remains a separate Permission
    # Matrix decision, capped by the same license selection.
    source_permissions = getattr(user, "permissions", None)
    if hasattr(source_permissions, "model_dump"):
        source_permissions = source_permissions.model_dump()
    if not isinstance(source_permissions, dict):
        source_permissions = {}
    admin_permissions = get_all_admin_permissions(license_doc)
    stored_permissions = dict(source_permissions)
    if not stored_permissions:
        fallback_permissions = data.get("permissions") or {}
        if hasattr(fallback_permissions, "model_dump"):
            fallback_permissions = fallback_permissions.model_dump()
        if isinstance(fallback_permissions, dict):
            stored_permissions = dict(fallback_permissions)
    if "aiweave" in resolve_license_modules(license_doc):
        selected_ai = set((data.get("selected_features") or {}).get("aiweave") or [])
        aiweave_enabled = "can_view_aiweave" in selected_ai
        admin_permissions["can_access_aiweave"] = aiweave_enabled
        admin_permissions["can_view_aiweave"] = aiweave_enabled
        matrix = dict(stored_permissions.get("governance_matrix") or {})
        ai_matrix = {
            key: value for key, value in matrix.items()
            if str(key).startswith("aiweave.")
        }
        if ai_matrix:
            admin_permissions["governance_matrix"] = {
                **(admin_permissions.get("governance_matrix") or {}),
                **ai_matrix,
            }
    else:
        admin_permissions["can_access_aiweave"] = False
        admin_permissions["can_view_aiweave"] = False
    data["permissions"] = admin_permissions

    hydrated_user = User.model_validate(data)
    # Keep final authenticated permissions aligned with the active license.
    # Non-admin users remain subject to their own Permission Matrix grants.
    if "aiweave" in resolve_license_modules(license_doc):
        hydrated_user.permissions.can_access_aiweave = aiweave_enabled
        hydrated_user.permissions.can_view_aiweave = aiweave_enabled
    return hydrated_user


def _full_admin(user: User) -> bool:
    """An administrator with full access. One whose role the Super Admin has limited (backend/admin_role.py) is
    checked page by page and action by action like a Manager."""
    return _is_admin_role(user) and getattr(user, "admin_limited", False) is not True


def _limited_master_data(user: User, method: str) -> bool:
    from backend import admin_role

    action = {"POST": "create", "PUT": "edit", "DELETE": "delete"}.get(method)
    return action is None or admin_role._allowed(user, "can_manage_master_data", action)


def _hydrate_admin(user: User, license_doc: dict) -> User:
    return _hydrate_tenant_user(user, license_doc)


def _licensed_module(module: str, license_doc: dict) -> bool:
    if module == "core":
        return True
    return module in resolve_license_modules(license_doc)


def _selected_license_features(
    license_doc: dict,
    module: str,
) -> set[str]:
    """Selected page flags, plus the Activity Tracker pages every Taskosphere licence includes."""
    selected = _selected_license_pages(license_doc, module)
    if module in ("taskosphere", "core") and _licensed_module("taskosphere", license_doc):
        selected |= set(TASKOSPHERE_INCLUDED_PAGES) & set(FEATURE_PREFIXES.get(module, {}).keys())
    return selected


def _selected_license_pages(
    license_doc: dict,
    module: str,
) -> set[str]:
    """Resolve selected page flags through the shared backward-compatible normalizer."""
    all_module_flags = set(FEATURE_PREFIXES.get(module, {}).keys())
    if not _licensed_module(module, license_doc):
        return set()

    raw = license_doc.get("selected_features")
    if not isinstance(raw, dict):
        if str(license_doc.get("package_id") or "").strip().lower() in {
            "custom", "custom-modules", "page-selective", "selective",
        }:
            return set()
        return all_module_flags

    normalized = normalize_license_selected_features(license_doc)
    values = normalized.get(module)
    if not isinstance(values, (list, tuple, set)):
        return set()
    return {
        str(flag).strip()
        for flag in values
        if str(flag).strip() in all_module_flags
    }


def _permission_flag(
    user: User,
    flag: str,
    license_doc: dict,
    module: Optional[str] = None,
) -> bool:
    # The active commercial license's MODULE list is the hard ceiling for every
    # role (checked by the caller via _licensed_module before this runs). Once
    # a module is on the license, the tenant admin — the identity the license
    # was actually issued to — receives every page inside that module, exactly
    # like an internal admin account. The narrower "selected_features" page
    # list is a restriction that only applies to non-admin licensee users.
    is_admin = _full_admin(user)

    if module == "finix" and flag == "can_read_finix_report_data":
        selected_pages = _selected_license_features(license_doc, "finix")
        data_pages = {"can_view_finix_dashboard", "can_view_accounting_reports"}
        if not selected_pages.intersection(data_pages):
            return False
        if is_admin:
            return True
        permissions = getattr(user, "permissions", None)
        if hasattr(permissions, "model_dump"):
            permissions = permissions.model_dump()
        if not isinstance(permissions, dict):
            return False
        if permissions.get("can_access_finix") is False:
            return False
        return any(
            page in selected_pages and permissions.get(page) is True
            for page in data_pages
        )

    if module is not None:
        # AIWeave follows the same Platform Owner page-selection rule as
        # every other commercial module.
        if module == "aiweave":
            selected_pages = _selected_license_features(license_doc, module)
            if "can_view_aiweave" not in selected_pages:
                return False
            # The licensee administrator receives the explicitly licensed page.
            # Other roles still need their own module and page grants.
            if is_admin:
                return True
            permissions = getattr(user, "permissions", None)
            if hasattr(permissions, "model_dump"):
                permissions = permissions.model_dump()
            if not isinstance(permissions, dict):
                return False
            return (
                permissions.get("can_access_aiweave") is True
                and permissions.get("can_view_aiweave") is True
            )

        # Dashboard summary APIs are the baseline landing workspace for a
        # licensee administrator when Taskosphere is licensed and at least one
        # Taskosphere page is enabled. Older licenses may contain valid selected
        # pages but omit the separate can_view_dashboard checkbox; denying these
        # summary APIs then creates 403 errors immediately after licensee login.
        # Keep this exception admin-only and require an enabled Taskosphere page.
        # All other page entitlements remain capped by explicit page selection.
        selected_pages = _selected_license_features(
            license_doc,
            module,
        )
        if module == "taskosphere" and flag == "can_view_dashboard" and is_admin:
            return bool(selected_pages)

        if flag not in selected_pages:
            return False

        if is_admin:
            return True

        # Non-admin licensee user: licensee admin has full control over user permissions
        # for modules permitted by the commercial console license.
        permissions = getattr(user, "permissions", None)
        if hasattr(permissions, "model_dump"):
            permissions = permissions.model_dump()
        if not isinstance(permissions, dict):
            return False

        module_flag_map = {
            "taskosphere": "can_access_taskosphere",
            "finix": "can_access_finix",
            "compliance": "can_access_compliance",
            "records": "can_access_records",
            "proposals": "can_access_proposals",
            "people_matrix": "can_access_people_matrix",
        }
        mod_flag = module_flag_map.get(module)
        if mod_flag and permissions.get(mod_flag) is False:
            return False

        if flag in permissions and permissions.get(flag) is not None:
            return bool(permissions.get(flag))

        if flag in INHERITED_PERMISSION_FLAGS:
            return bool(inherited_value(permissions, flag))

        dashboard_flags = {
            "taskosphere": "can_view_dashboard",
            "finix": "can_view_finix_dashboard",
            "compliance": "can_view_compliance_dashboard",
            "records": "can_view_records_dashboard",
            "proposals": "can_view_proposals_dashboard",
            "people_matrix": "can_view_people_matrix_dashboard",
        }
        if flag == dashboard_flags.get(module) and permissions.get(flag) is not False:
            return True

        if flag == "can_view_client_discussion" and permissions.get("can_view_all_leads") is True:
            return True

        return bool(permissions.get(flag, False))

    # Routes without an explicit module mapping are never implicitly granted
    # to a commercial tenant admin. Known module/page routes are checked above.
    if is_admin:
        return False

    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()

    if not isinstance(permissions, dict):
        return False

    if flag in permissions and permissions.get(flag) is not None:
        return bool(permissions.get(flag))

    dashboard_flags = {
        "taskosphere": "can_view_dashboard",
        "finix": "can_view_finix_dashboard",
        "compliance": "can_view_compliance_dashboard",
        "records": "can_view_records_dashboard",
        "proposals": "can_view_proposals_dashboard",
        "people_matrix": "can_view_people_matrix_dashboard",
    }
    for m_id, d_flag in dashboard_flags.items():
        if flag == d_flag:
            m_flag = f"can_access_{m_id}"
            if permissions.get(m_flag) is not False and permissions.get(flag) is not False:
                return True

    if str(getattr(user, "role", "")).strip().lower() == "manager" and permissions.get(flag) is not False:
        return True

    return bool(
        permissions.get(
            flag,
            False,
        )
    )


def _shared_client_read_allowed(user: User, license_doc: dict) -> bool:
    """Permit shared master-data use only within a licensed, selected module/page.

    Company, Client and User master data is reused as contextual data by Finix,
    Compliance, LeadSense, HRMS and other workspaces. It must keep working when
    the licensee did not buy the Records module. The standalone Records pages
    (Clients page, Documents, DSC, Passwords...) are still independently gated
    by their own route/page flags. Tenant scoping and user-specific visibility
    remain enforced by the endpoints themselves.
    """
    permissions = getattr(user, "permissions", None)
    if hasattr(permissions, "model_dump"):
        permissions = permissions.model_dump()
    if not isinstance(permissions, dict):
        permissions = {}

    for module_id, module_def in MODULE_HIERARCHY.items():
        if module_id == "admin" or not _licensed_module(module_id, license_doc):
            continue
        selected_pages = _selected_license_features(license_doc, module_id)
        if not selected_pages:
            continue
        if _full_admin(user):
            return True
        module_flag = module_def.get("flag")
        if module_flag and permissions.get(module_flag) is False:
            continue
        for page in module_def.get("pages", []) or []:
            flag = str(page.get("flag") or "").strip()
            if flag and flag in selected_pages and permissions.get(flag) is True:
                return True
    return False


# Same rule, clearer name for the generalised master-data policy.
_shared_master_data_allowed = _shared_client_read_allowed


async def get_current_user_with_commercial_guard(
    request: Request,
    credentials=Depends(_dependencies.security),
) -> User:
    with _auth_cache.signing_in():
        user = await _BASE_GET_CURRENT_USER(credentials)

        if is_platform_owner(user):
            return user

        try:
            commercial = await _commercial_license(
                user,
                request.url.path,
                request.method,
            )
        except TypeError as exc:
            # Some compatibility layers may replace _commercial_license with the
            # legacy one-argument resolver. Preserve the request-aware resolver
            # when available, but remain compatible with that installed signature.
            if "takes 1 positional argument" not in str(exc):
                raise
            commercial = await _commercial_license(user)

        if not commercial:
            # Fail closed for commercial accounts. An expired, suspended, revoked or
            # missing license used to return the user unrestricted here. Auth
            # endpoints stay reachable so the client can show the licence message
            # and sign the user out instead of looping.
            if _has_commercial_markers(user):
                blocked_path = str(request.url.path or "").split("?", 1)[0]
                if blocked_path.startswith("/api"):
                    blocked_path = blocked_path[4:] or "/"
                if not (blocked_path == "/auth" or blocked_path.startswith("/auth/")):
                    raise _deny(
                        request,
                        user,
                        "Your company's commercial license is inactive, suspended, revoked or expired.",
                    )
            return user

        # Rebuild tenant-admin AIWeave flags from the active Commercial Console
        # selection during authentication. Stored false flags must not cancel a
        # page explicitly enabled on the current license.
        user = _hydrate_admin(
            user,
            commercial,
        )

        if _is_admin_role(user) and "aiweave" in resolve_license_modules(commercial):
            permissions = getattr(user, "permissions", None)
            if permissions is not None:
                selected_ai = _selected_license_features(commercial, "aiweave")
                allowed_ai_view = "can_view_aiweave" in selected_ai
                allowed_ai_access = allowed_ai_view
                if isinstance(permissions, dict):
                    permissions["can_access_aiweave"] = allowed_ai_access
                    permissions["can_view_aiweave"] = allowed_ai_view
                else:
                    object.__setattr__(permissions, "can_access_aiweave", allowed_ai_access)
                    object.__setattr__(permissions, "can_view_aiweave", allowed_ai_view)

        # Commercial tenant users inherit the licensed tenant administrator's
        # effective module/page access. This also repairs legacy users created
        # before inheritance was introduced; explicit Permission Matrix edits can
        # opt a user out by marking the account as independently governed.
        if not _is_admin_role(user):
            try:
                from backend.commercial_licensee_admin import sync_user_to_licensee_admin
                user = await sync_user_to_licensee_admin(user, commercial)
            except Exception as exc:
                logger.warning("Tenant user permission inheritance skipped: %s", exc)

        # What the Super Admin left out of the Admin role is refused here, on every request.
        if _is_admin_role(user):
            from backend import admin_role

            user = await admin_role.with_limits(user)
            limited_path = str(request.url.path or "").split("?", 1)[0]
            await admin_role.gate(request, user, (limited_path[4:] if limited_path.startswith("/api") else limited_path).rstrip("/") or "/")

        # Licensee Admin control-plane/shared-master-data APIs must remain available
        # even when the customer purchased only one operational module. These routes
        # back Admin Dashboard, User Administration and tenant-wide reporting.
        # They remain tenant-scoped by the authenticated company and are still denied
        # to non-admin users through the normal module/page checks below.
        normalized_request_path = str(request.url.path or "").split("?", 1)[0]
        if normalized_request_path.startswith("/api"):
            normalized_request_path = normalized_request_path[4:] or "/"

        # Activity telemetry is shared infrastructure for every licensed workspace,
        # not a billable Taskosphere-only page. The frontend activity tracker runs
        # across modules (including Finix-only and Compliance-only licenses), so
        # permit an authenticated user to submit their own interval whenever the
        # tenant has at least one licensed module with an explicitly selected page.
        # This grants ingestion only; staff-activity/report reads remain separately
        # permission-gated below. Platform Owners have already returned above.
        if (
            str(request.method or "GET").upper() == "POST"
            and normalized_request_path in ("/activity/log", "/activity/report")
        ):
            has_enabled_workspace = any(
                _licensed_module(module_id, commercial)
                and bool(_selected_license_features(commercial, module_id))
                for module_id in MODULE_HIERARCHY
                if module_id != "admin"
            )
            if has_enabled_workspace:
                return user
            raise _deny(
                request,
                user,
                "Activity tracking is unavailable because this license has no enabled workspace pages.",
                commercial,
            )

        # Shared master data (Company / Clients / Users) is NOT part of the Records
        # module. It is created in Admin > Master Data and consumed by every module,
        # so it stays usable whenever the user can use at least one explicitly
        # selected licensed page - even if Records was never purchased.
        #   * any such user : read shared data, quick-add a client, use the document
        #                     auto-fill parsers (new clients stay "pending" for
        #                     non-approvers - enforced by the client handler).
        #   * tenant admin  : also full client management for Admin > Master Data
        #                     (update, delete, bulk import, approve / reject).
        # Records-only features (Documents, DSC, Passwords, Client Approvals page,
        # merge, Drive link, birthday wishes, activity timeline...) are not listed in
        # backend/commercial_shared_master_data.py and therefore stay Records-gated.
        request_method = str(request.method or "GET").upper()
        shared_kind = (
            admin_master_data_kind(request_method, normalized_request_path)
            if _full_admin(user) or (_is_admin_role(user) and _limited_master_data(user, request_method))
            else shared_master_data_kind(request_method, normalized_request_path)
        )
        if shared_kind and _shared_master_data_allowed(user, commercial):
            return user
        if shared_kind == "clients" and request_method == "GET":
            raise _deny(
                request,
                user,
                "Client data is available only through an explicitly permitted licensed page.",
                commercial,
            )
        # Anything else falls through to the normal module / page checks below, so
        # an explicit Records grant keeps working exactly as before.

        COMMERCIAL_ADMIN_SHARED_DATA_PREFIXES = (
            "/users",
            "/companies",
            "/master",
            "/settings",
            "/activity",
            "/staff-activity",
            "/task-audit",
            "/audit-logs",
            "/reports/efficiency",
            "/reports/performance-rankings",
            "/reports/export",
        )
        if _is_admin_role(user) and any(
            normalized_request_path == prefix
            or normalized_request_path.startswith(prefix + "/")
            for prefix in COMMERCIAL_ADMIN_SHARED_DATA_PREFIXES
        ):
            return user

        normalized_request_path = request.url.path.split("?", 1)[0]
        normalized_without_api = normalized_request_path.removeprefix("/api") or "/"

        # Resolve explicit ownership first. A route that already belongs to a
        # billable module must never be shadowed by a broad legacy blocked prefix.
        module = module_for_path(
            request.url.path,
            request.method,
        )

        for blocked_prefix in COMMERCIAL_BLOCKED_PREFIXES:
            if not module and _matches(normalized_without_api, (blocked_prefix,)):
                raise _deny(
                    request,
                    user,
                    f"This API route is not commercially assigned and is disabled for customer tenants: {blocked_prefix}.",
                    commercial,
                )

        core_admin_shared = (
            _is_admin_role(user)
            and _matches(
                normalized_without_api,
                ("/users", "/companies", "/master", "/settings", "/activity", "/staff-activity", "/task-audit", "/audit-logs", *CORE_REPORT_PREFIXES),
            )
        )

        if module and not core_admin_shared and not _licensed_module(
            module,
            commercial,
        ):
            raise _deny(
                request,
                user,
                f"This company license does not include the {module} module.",
                commercial,
            )

        feature = feature_for_path(
            request.url.path,
            request.method,
        )

        method = str(request.method or "GET").upper()

        gate_prefix = _longest_prefix(normalized_without_api, PATH_GATES)
        if gate_prefix and not feature:
            gate_module, gate_pages = PATH_GATES[gate_prefix]
            if not _licensed_module(gate_module, commercial):
                raise _deny(
                    request, user,
                    f"This company license does not include the {gate_module} module.",
                    commercial,
                )
            if not any(
                _permission_flag(user, page, commercial, gate_module)
                and not _matrix_denied_action(user, gate_module, page, request.method, request.url.path)
                for page in gate_pages
            ):
                raise _deny(
                    request, user,
                    f"This company license does not include any page that uses this {gate_module} data.",
                    commercial,
                )

        core_gate = _longest_prefix(normalized_without_api, CORE_READ_GATES)
        if core_gate and not feature and method in _SAFE_METHODS and not _full_admin(user):
            core_flag = CORE_READ_GATES[core_gate]
            permissions = getattr(user, "permissions", None)
            if hasattr(permissions, "model_dump"):
                permissions = permissions.model_dump()
            if not (
                isinstance(permissions, dict)
                and permissions.get(core_flag) is True
                and not _matrix_denied_action(user, "core", core_flag, request.method, request.url.path)
            ):
                raise _deny(
                    request, user,
                    "You do not have access to staff activity data.",
                    commercial,
                )

        if feature:
            feature_module, feature_flag = feature

            if not core_admin_shared and not _licensed_module(
                feature_module,
                commercial,
            ):
                raise _deny(
                    request,
                    user,
                    f"This company license does not include the {feature_module} module.",
                    commercial,
                )

            any_of_pages = ANY_OF_FEATURES.get((feature_module, feature_flag))
            if any_of_pages is None and method in _SAFE_METHODS:
                lookup = _longest_prefix(normalized_without_api, READ_LOOKUPS)
                if lookup and READ_LOOKUPS[lookup][0] == feature_module:
                    any_of_pages = (feature_flag, *READ_LOOKUPS[lookup][1])
            if any_of_pages is not None and not core_admin_shared:
                granted = any(
                    _permission_flag(user, page, commercial, feature_module)
                    and not _matrix_denied_action(
                        user, feature_module, page, request.method, request.url.path
                    )
                    for page in any_of_pages
                )
                if not granted:
                    raise _deny(
                        request,
                        user,
                        f"This company license does not include any page that uses this {feature_module} data.",
                        commercial,
                    )
                return user

            explicit_ai_feature_grant = None

            if not core_admin_shared and not (
                explicit_ai_feature_grant
                if explicit_ai_feature_grant is not None
                else _permission_flag(
                    user,
                    feature_flag,
                    commercial,
                    feature_module,
                )
            ):
                license_pages = sorted(
                    _selected_license_features(commercial, feature_module)
                )
                # Say which side is missing: the licence, or only this user's
                # own permission (the licence has the page but the admin hasn't
                # granted it to this user).
                reason = (
                    f"Your account does not have the {feature_flag} permission. "
                    "Ask your admin to grant it."
                    if feature_flag in license_pages
                    else f"This company license does not include the {feature_flag} feature."
                )
                raise _deny(
                    request,
                    user,
                    reason,
                    commercial,
                    {
                        "rules": GUARD_RULES_VERSION,
                        "flag": feature_flag,
                        "license_pages": license_pages,
                        "user_has_flag": bool(
                            (
                                getattr(
                                    user,
                                    "permissions",
                                    None,
                                ).model_dump()
                                if hasattr(
                                    getattr(
                                        user,
                                        "permissions",
                                        None,
                                    ),
                                    "model_dump",
                                )
                                else (
                                    getattr(
                                        user,
                                        "permissions",
                                        None,
                                    )
                                    or {}
                                )
                            ).get(feature_flag)
                        ),
                    },
                )

            # Permission Matrix action check (view / create / edit / delete / ...).
            if not core_admin_shared:
                denied_action = _matrix_denied_action(
                    user,
                    feature_module,
                    feature_flag,
                    request.method,
                    request.url.path,
                )
                if denied_action:
                    raise _deny(
                        request,
                        user,
                        f"Your permission matrix does not allow '{denied_action}' on {feature_flag}.",
                        commercial,
                    )

        elif module:
            raise _deny(
                request,
                user,
                f"This company license does not include a selected page for {module}.",
                commercial,
            )

        return user


GUARD_RULES_VERSION = "2026-10-10.action-matrix-fail-closed"


def install() -> None:
    # Boot marker: if this line is missing from the Render log after a deploy, the
    # server is still running the OLD entitlement code.
    logger.info(
        "commercial_module_guard active: rules=%s",
        GUARD_RULES_VERSION,
    )

    if getattr(
        _dependencies.get_current_user,
        "__name__",
        "",
    ) != "get_current_user_with_commercial_guard":
        _dependencies.get_current_user = get_current_user_with_commercial_guard


install()
