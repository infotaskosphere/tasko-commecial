"""Central tenant-isolation helpers for the commercial SaaS backend."""

from __future__ import annotations

import logging
import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Mapping

from fastapi import HTTPException, status

from backend.platform_owner import is_platform_owner

logger = logging.getLogger(__name__)

COMPANY_FIELD = "company_id"
COMPANY_ID_FIELD = "id"

TENANT_COLLECTIONS = {
    # Identity / user master data
    "users",
    "backup_jobs",
    # Audit trail. Previously unscoped: a licensee admin calling /audit-logs
    # received every tenant's (and the Platform Owner's) audit rows, including
    # old_data/new_data permission payloads. Rows are now stamped with and
    # filtered by company_id like every other tenant collection.
    "audit_logs",
    # Additional tenant business / operational collections discovered by static audit
    "activity_logs", "document_log", "roc_drafts", "api_usage", "automation_settings", "bank_learned_mappings", "bank_party_rules", "bank_party_ai",
    "billing_history", "client", "client_email_templates", "client_portal_reset_tokens",
    "computer_activity", "copilot_actions", "copilot_sessions", "customer_usage",
    "dashboard_cache", "desktop_activity", "desktop_agents", "desktop_browser",
    "desktop_dsc", "desktop_health", "desktop_logs", "desktop_productivity",
    "desktop_updates", "desktop_usb", "desktop_policies", "desktop_commands", "desktop_consents", "desktop_screenshots", "embeddings", "gst_audit_logs", "journals",
    "performance_metrics", "plugin_events", "portal_folder_template", "portal_messages",
    "portal_settings", "products", "rule_improvements", "telegram_conversations",
    "unprepared_incomes", "vector_embeddings", "vendor_intelligence", "website_configs",
    "workflow_templates",
    # Tasks & Todos & Visits
    "tasks", "todos", "reminders", "visits", "due_dates",
    # Clients, Drive, & Discussions
    "clients", "client_activities", "client_drive_visibility", "client_discussions",
    "client_portal_users", "client_portal_activity",
    # Invoicing, Banking, & Accounting
    "invoices", "payments", "purchase_invoices", "purchase_payments", "purchase_returns", "purchases",
    "bank_accounts", "bank_transactions", "bank_rules", "bank_reconciliation",
    "bank_reconciliation_matches", "bank_reconciliation_audit", "bank_statistics",
    "bank_transaction_history", "bank_learning", "bank_statement_templates", "cashflow_history",
    "chart_of_accounts", "accounting_audit_trail", "bulk_import_jobs", "finix_ai_proposals", "finix_ai_documents", "finix_ai_learning", "finix_vendor_memory", "finix_learning_events", "journal_entries", "journal_lines",
    "accounting_audit", "accounting_audit_locks", "accounting_audit_sequences",
    "accounting_locks", "accounting_posting_failures", "accounting_rules", "accounting_sequences",
    "adjustment_note_overrides", "ledger_learning", "posting_history", "posting_audit", "journal_templates", "voucher_history",
    "party_ledgers", "opening_balances", "fixed_assets", "depreciation_runs",
    "tds_tcs_entries", "einvoice_history", "ewaybill_history", "standalone_govt_fees", "financial_validations", "reconciliation_events",
    # Leads & Quotations
    "leads", "quotations",
    # Records & Vaults
    "dsc_register", "passwords", "password_access_logs", "documents",
    # Compliance & Filings
    "compliances", "compliance_records", "compliance_masters", "compliance_assignments",
    "compliance_comments", "trademark_sphere", "trademark_sphere_reminders",
    "tm_agents", "tm_lookalikes", "tm_journal_hits", "tm_portfolio_settings", "tm_hearings", "tm_deadlines", "tm_client_settings", "tm_boards", "tm_cards", "tm_drafts", "tm_reminders", "tm_task_links", "tm_doc_settings", "roc_doc_settings",
    "trademark_qc_reports", "trademark_qc_branding", "trademark_report_branding", "roc_companies", "roc_documents",
    "databridge_documents", "databridge_files", "databridge_statements", "databridge_bank_lines", "databridge_batches",
    "databridge_rules", "databridge_settings", "databridge_ledgers", "databridge_clients",
    "depot_groups", "depot_hidden_groups", "depot_settings", "depot_requests", "depot_audit",
    "depot_local_computers", "depot_local_files", "depot_local_folders", "depot_local_fetches", "wa_media_requests", "desktop_power_events", "desktop_computer_activity", "wa_chat_archive", "wa_chat_requests", "wa_chat_forget", "desktop_backup_status",
    "chatpilot_settings", "chatpilot_chats", "chatpilot_events", "assistant_learning",
    "gst_reconciliation_history", "gst_reconciliation_sessions", "gst_returns", "gst_annual_returns", "gst_annual_docs", "gst_annual_records", "gst_annual_audit", "gst_vendor_contacts", "gst_vendor_followups", "gst_annual_batches", "gst_portal_inbox", "gst_gsp_sessions", "gst_gsp_jobs", "gst_einvoice_docs", "gst_einvoice_batches", "gst_einvoice_settings", "gst_gstin_monitor", "gst_einvoice_parties",
    "gst_compliances", "gst_compliance", "gst_audit", "gst_portal_snapshots", "gst_portal_registrations",
    "gst_trade_names", "gst_vendor_profiles", "gst_portal_audit_risk", "gst_learning", "gst_processing_history", "gst_validation", "itc_register",
    "vendor_profiles", "vendor_rule_overrides", "vendor_learning_history",
    # HR, Attendance & Payroll
    "attendance", "identix_attendance", "salary_slips", "salary_employees", "departments", "designations",
    "salary_manual_companies", "interview_candidates", "leaves", "holidays", "staff_activity", "performance_reviews",
    "payroll_people", "payroll_settings", "payroll_runs",
    # MIS & Analytics
    "mis_manual", "mis_transactions", "mis_uploads", "analytics_data", "kpi_history",
    # AI & Workflow
    "knowledge_base", "learning_events", "manual_corrections", "recommendation_history",
    "learning_audit", "template_usage_history", "ai_validation_results", "ai_confidence_history", "ai_anomaly_history",
    "ai_document_memory", "ai_document_workspace", "ai_workspace_knowledge", "document_classifications",
    "ocr_processing_history", "ocr_quality_reports",
    "workflow_definitions", "workflow_instances", "workflow_history", "aiweave_conversations", "ai_search_cards", "aiweave_executions", "aiweave_provider_accounts", "aiweave_provider_models", "aiweave_routing_rules",
    "approval_requests", "approval_history", "automation_rules", "business_events",
    "pending_client_messages", "service_expiries", "password_sheet_links", "reminder_dup_ignores",
    "notification_history", "workflow_audit", "notifications",
    "whatsapp_hub_contacts", "whatsapp_hub_groups", "whatsapp_hub_messages",
    "zte_processed_documents", "zte_category_rules", "template_library",
    # Core books: settings, voucher numbering, period-end adjustments, year-end closing
    "accounting_settings", "voucher_counters", "voucher_numbers", "period_end_adjustments", "fy_closings",
    # Inventory
    "stock_items", "stock_movements", "stock_valuations",
    # Accounting standards and disclosures
    "fx_revaluations", "provision_register", "contingent_liabilities", "related_parties", "related_party_transactions",
    "employee_benefit_provisions", "employee_benefit_roster", "fx_items", "receivable_provisions", "leases", "borrowing_costs", "accounting_policies", "share_capital_register"
}

COMPANY_REGISTRY_COLLECTION = "companies"

# Master data shared by every legal company of one licensee (the Clients master
# and the user directory). Without an explicit company filter these default to
# all of the licensee's companies instead of only the login company.
SHARED_TENANT_MASTER_COLLECTIONS = frozenset({"clients", "users"})

# During a Bank Accounts request, the server resolves every company from the
# authenticated user's visible Master Data list. This lets bank accounts and
# their transactions be selected by bank-account ID across those legal
# companies without widening any non-banking endpoint's default company scope.
BANKING_MULTI_COMPANY_COLLECTIONS = frozenset({
    "bank_accounts", "bank_transactions", "bank_rules", "bank_reconciliation",
    "bank_reconciliation_matches", "bank_reconciliation_audit", "bank_statistics",
    "bank_transaction_history", "bank_learning", "bank_learned_mappings", "bank_party_rules", "bank_party_ai",
    "bank_statement_templates", "cashflow_history",
})
_bank_master_scope: ContextVar[bool] = ContextVar("taskosphere_bank_master_scope", default=False)


def set_bank_master_scope(value: bool = True):
    return _bank_master_scope.set(bool(value))


def reset_bank_master_scope(token) -> None:
    _bank_master_scope.reset(token)


def in_bank_master_scope() -> bool:
    return _bank_master_scope.get()


_current_company: ContextVar[str | None] = ContextVar("taskosphere_company_id", default=None)
_current_platform_owner: ContextVar[bool] = ContextVar("taskosphere_platform_owner", default=False)
# A Platform Owner may operate multiple companies created/owned in Master Data.
# This allow-list is filled from server-derived, owner-scoped company records
# during authentication; it never comes from a request parameter.
_current_platform_owner_company_ids: ContextVar[frozenset[str]] = ContextVar(
    "taskosphere_platform_owner_company_ids", default=frozenset()
)
# Verified aliases map a stale Platform Owner legacy ID to its canonical
# company. They are constructed from authenticated DB state, never request data.
_current_platform_owner_company_aliases: ContextVar[dict[str, str]] = ContextVar(
    "taskosphere_platform_owner_company_aliases", default={}
)
# A licensee may own several legal companies in Master Data (all registered
# under its own commercial customer/license). Like the Platform Owner list above,
# this allow-list is filled during authentication from the central registry and
# never from request data. Requests default to the authenticated company and
# may explicitly select another company only when it is in this list.
_current_tenant_company_ids: ContextVar[frozenset[str]] = ContextVar(
    "taskosphere_tenant_company_ids", default=frozenset()
)
_system_context: ContextVar[bool] = ContextVar("taskosphere_system_context", default=False)
# Set only after the authenticated customer has been resolved from the central registry.
_current_tenant_database: ContextVar[str | None] = ContextVar("taskosphere_tenant_database_name", default=None)

def set_authenticated_tenant_database(database_name: Any):
    value = str(database_name).strip() if database_name is not None else ""
    return _current_tenant_database.set(value or None)

def reset_authenticated_tenant_database(token) -> None:
    _current_tenant_database.reset(token)

def authenticated_tenant_database_name() -> str | None:
    return _current_tenant_database.get()


def set_authenticated_company(company_id: Any):
    value = str(company_id).strip() if company_id is not None else ""
    if not value:
        raise HTTPException(status_code=403, detail="Authenticated user is not associated with a company")
    return _current_company.set(value)


def reset_authenticated_company(token) -> None:
    _current_company.reset(token)


def authenticated_company_id() -> str | None:
    return _current_company.get()


def set_platform_owner(value: bool = True):
    return _current_platform_owner.set(bool(value))


def reset_platform_owner(token) -> None:
    _current_platform_owner.reset(token)


def set_platform_owner_company_ids(company_ids: Any):
    """Set server-resolved operational companies available to this owner request."""
    values = frozenset(
        str(value).strip()
        for value in (company_ids or [])
        if value is not None and str(value).strip()
    )
    return _current_platform_owner_company_ids.set(values)


def reset_platform_owner_company_ids(token) -> None:
    _current_platform_owner_company_ids.reset(token)


def platform_owner_company_ids() -> frozenset[str]:
    return _current_platform_owner_company_ids.get()


def set_tenant_company_ids(company_ids: Any):
    """Set the server-resolved legal companies of the authenticated licensee."""
    values = frozenset(
        str(value).strip()
        for value in (company_ids or [])
        if value is not None and str(value).strip()
    )
    return _current_tenant_company_ids.set(values)


def reset_tenant_company_ids(token) -> None:
    _current_tenant_company_ids.reset(token)


# The firm's work registers. A firm may keep several companies and put each staff member under one of them;
# who sees a record here is decided by the Permission Matrix, never by that company. Books, payroll and
# module settings are not listed: they stay with their own company.
OFFICE_COLLECTIONS = frozenset({
    "dsc_register", "documents", "passwords", "password_access_logs", "password_sheet_links",
    "tasks", "todos", "reminders", "visits", "due_dates", "leads", "service_expiries",
    "client_activities", "client_discussions", "client_drive_visibility",
    "compliances", "compliance_records", "compliance_masters", "compliance_assignments", "compliance_comments",
    "trademark_sphere", "trademark_sphere_reminders", "roc_companies", "roc_documents",
    # Client master and the firm's shared tools: all clients, referrers and Depot / ChatPilot records of the firm
    "clients", "referrers", "auditors", "business_partners",
    "depot_groups", "depot_hidden_groups", "depot_settings", "depot_requests", "depot_audit",
    "depot_local_computers", "depot_local_files", "depot_local_folders", "depot_local_fetches",
    "chatpilot_settings", "chatpilot_chats", "chatpilot_events", "assistant_learning",
    # Team Activity: staff computers are filed under whichever company of the firm they belong to
    "desktop_agents", "desktop_activity", "desktop_productivity", "desktop_dsc", "desktop_usb", "desktop_health",
    "desktop_browser", "desktop_screenshots", "desktop_commands", "desktop_consents", "desktop_computer_activity",
    "attendance", "identix_attendance", "leaves", "holidays", "notifications", "activity_logs", "staff_activity",
    "payroll_people", "payroll_settings", "payroll_runs",
})
_current_office_company_ids: ContextVar[frozenset[str]] = ContextVar(
    "taskosphere_office_company_ids", default=frozenset()
)


def set_office_company_ids(company_ids: Any):
    """Every company of the signed-in licensee, resolved by the server at sign-in."""
    values = frozenset(str(v).strip() for v in (company_ids or []) if str(v or "").strip())
    return _current_office_company_ids.set(values)


def reset_office_company_ids(token) -> None:
    _current_office_company_ids.reset(token)


def _office_ids(collection_name: str | None) -> frozenset[str]:
    ids = _current_office_company_ids.get()
    if collection_name not in OFFICE_COLLECTIONS or not ids:
        return frozenset()
    return ids | _tenant_allowed_ids()


# Numbers another company of the firm connected that are listed on the login company's profile: {session_id: owner}
_current_shared_whatsapp: ContextVar[dict] = ContextVar("taskosphere_shared_whatsapp", default={})
WHATSAPP_CHAT_COLLECTIONS = frozenset({"whatsapp_hub_contacts", "whatsapp_hub_groups", "whatsapp_hub_messages"})


def set_shared_whatsapp(sessions: Any):
    return _current_shared_whatsapp.set(dict(sessions or {}))


def reset_shared_whatsapp(token) -> None:
    _current_shared_whatsapp.reset(token)


def shared_whatsapp() -> dict:
    return _current_shared_whatsapp.get()


def office_company_ids() -> frozenset[str]:
    return _current_office_company_ids.get()


def firm_company_filter(company_id: str):
    """For an explicit company filter on firm-wide records: every company of the signed-in licensee."""
    ids = _current_office_company_ids.get()
    return {"$in": sorted(ids)} if len(ids) > 1 and company_id in ids else company_id


def tenant_company_ids() -> frozenset[str]:
    return _current_tenant_company_ids.get()


def _tenant_allowed_ids() -> frozenset[str]:
    current = str(authenticated_company_id() or "").strip()
    allowed = set(_current_tenant_company_ids.get())
    if current:
        allowed.add(current)
    return frozenset(allowed)


def _tenant_filter_allowed(value: Any) -> bool:
    """A licensee company filter: one allowed id, or ``{"$in": [allowed ids]}``."""
    allowed = _tenant_allowed_ids()
    if isinstance(value, dict):
        if set(value) != {"$in"} or not isinstance(value.get("$in"), (list, tuple, set)):
            return False
        members = [str(v).strip() for v in value["$in"]]
        return bool(members) and all(m in allowed for m in members)
    return str(value).strip() in allowed


def _within(value: Any, ids: frozenset[str]) -> bool:
    members = value.get("$in") if isinstance(value, dict) and set(value) == {"$in"} else [value]
    return bool(ids) and bool(members) and all(str(m).strip() in ids for m in members)


def set_platform_owner_company_aliases(aliases: Any):
    """Set verified aliases for stale IDs from this authenticated owner identity."""
    allowed = platform_owner_company_ids()
    resolved = {}
    if isinstance(aliases, Mapping):
        for alias, canonical in aliases.items():
            old_id = str(alias or "").strip()
            new_id = str(canonical or "").strip()
            if old_id and new_id and old_id != new_id and new_id in allowed:
                resolved[old_id] = new_id
    return _current_platform_owner_company_aliases.set(resolved)


def reset_platform_owner_company_aliases(token) -> None:
    _current_platform_owner_company_aliases.reset(token)


def platform_owner_company_aliases() -> dict[str, str]:
    # Aliases must come from authentication's async database verification.
    # Do not activate a deployment-configured legacy ID directly here: this
    # synchronous database guard cannot verify whether an ID has since become
    # a registered licensee company.
    return dict(_current_platform_owner_company_aliases.get())


def _owner_default_company_id() -> str | None:
    """Choose a default owner company from resolved scope or deployment config."""
    current = str(authenticated_company_id() or "").strip()
    allowed = platform_owner_company_ids()
    if current and allowed and current in allowed:
        return current
    canonical = str(os.getenv("PLATFORM_OWNER_WORKSPACE_ID") or "").strip()
    if in_platform_owner_context() and canonical and (not allowed or canonical in allowed):
        return canonical
    if current and not allowed:
        return current
    return current or None


def _normalize_owner_company_filter(value: Any) -> Any:
    aliases = platform_owner_company_aliases()
    if isinstance(value, dict):
        if set(value) == {"$eq"}:
            raw = value["$eq"]
            return {"$eq": aliases.get(str(raw).strip(), raw)}
        if set(value) == {"$in"} and isinstance(value["$in"], (list, tuple, set)):
            return {"$in": [aliases.get(str(item).strip(), item) for item in value["$in"]]}
        return value
    if value is None:
        return value
    return aliases.get(str(value).strip(), value)


def _owner_company_value_allowed(value: Any) -> bool:
    """Validate an owner-selected company against its server-side allow-list."""
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return False
    candidate = str(value).strip()
    if not candidate:
        return False
    allowed = platform_owner_company_ids()
    aliases = platform_owner_company_aliases()
    if candidate in aliases:
        target = aliases[candidate]
        if allowed:
            return target in allowed
        return bool(
            in_platform_owner_context()
            and target == str(os.getenv("PLATFORM_OWNER_WORKSPACE_ID") or "").strip()
        )
    # Backward-compatible strict fallback when authentication could not
    # resolve the owner's company registry; never widen to arbitrary IDs.
    if not allowed:
        return candidate == str(authenticated_company_id() or "").strip()
    return candidate in allowed


def _owner_company_filter_allowed(value: Any) -> bool:
    if isinstance(value, dict):
        if set(value) == {"$eq"}:
            return _owner_company_value_allowed(value["$eq"])
        if set(value) == {"$in"} and isinstance(value["$in"], (list, tuple, set)):
            candidates = list(value["$in"])
            return bool(candidates) and all(_owner_company_value_allowed(item) for item in candidates)
        return False
    return _owner_company_value_allowed(value)


def in_platform_owner_context() -> bool:
    return _current_platform_owner.get()


def in_system_context() -> bool:
    return _system_context.get()


@contextmanager
def system_context():
    """Explicitly mark trusted internal jobs as system-scoped.

    This is intentionally opt-in. It is not exposed to request handlers and
    must only be used by trusted server-side maintenance/scheduler code.
    """
    token = _system_context.set(True)
    try:
        yield
    finally:
        _system_context.reset(token)


def get_company_id(current_user: Any) -> str:
    company_id = getattr(current_user, COMPANY_FIELD, None)
    if company_id is None or not str(company_id).strip():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Authenticated user is not associated with a company")
    return str(company_id).strip()


def company_filter(current_user: Any, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    query = {COMPANY_FIELD: get_company_id(current_user)}
    if extra:
        query.update(dict(extra))
    return query


def enforce_company_value(current_user: Any, value: Any) -> str:
    # Platform owners are intentionally allowed to operate across customer
    # companies. Normal tenant users remain strictly company-scoped.
    if in_platform_owner_context():
        if value is not None and str(value).strip():
            return str(value).strip()
        company_id = getattr(current_user, COMPANY_FIELD, None)
        if company_id is not None and str(company_id).strip():
            return str(company_id).strip()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Company context is required for this operation")
    authenticated = get_company_id(current_user)
    if value is not None and str(value).strip() != authenticated:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
    return authenticated


def force_company_id(current_user: Any, record: dict[str, Any]) -> dict[str, Any]:
    result = dict(record)
    result[COMPANY_FIELD] = enforce_company_value(current_user, result.get(COMPANY_FIELD))
    return result


def assert_record_company(current_user: Any, record: Mapping[str, Any] | None) -> None:
    if record is None:
        return
    if in_platform_owner_context():
        return
    authenticated = get_company_id(current_user)
    if record.get(COMPANY_FIELD) is None or str(record.get(COMPANY_FIELD)) != authenticated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")


# Modules that only WRAP TenantAwareCollection methods. Their frames sit on the
# call stack of every tenant query, so they must never count as "the caller is
# the commercial control plane". Before this list existed,
# backend.commercial_tenant_scope.find (a wrapper whose module name starts with
# "backend.commercial_") made every Platform Owner query look like a control-
# plane call, so the owner's operational reads (tasks, invoices, clients, ...)
# were returned unscoped across ALL licensees.
ISOLATION_PLUMBING_MODULES = frozenset({
    "backend.tenant_runtime",
    "backend.commercial_tenant_scope",
    "backend.commercial_user_company_scope",
    "backend.commercial_license_user_limit",
    "backend.commercial_company_registry_visibility",
})


def caller_frames():
    """(module name, function name) of every function on the call stack, nearest first.

    inspect.stack() gives the same, but it also looks up the source file of every frame. That cost more than the
    database call being guarded, and these checks run on most requests.
    """
    frame = sys._getframe(1)
    while frame is not None:
        yield str(frame.f_globals.get("__name__") or ""), frame.f_code.co_name
        frame = frame.f_back


def _is_commercial_control_context() -> bool:
    """Return True for commercial control-plane, licensing, and system setup operations."""
    if in_system_context():
        return True
    for module_name, _function in caller_frames():
        if module_name in ISOLATION_PLUMBING_MODULES:
            continue
        if (
            module_name.startswith("backend.commercial_")
            or module_name.startswith("backend.licensing_")
            or module_name.startswith("backend.platform_owner")
            or module_name == "backend.backup_restore"
        ):
            return True
    return False


def _blank_company_filter(value: Any) -> bool:
    """True for an absent/blank company filter such as ``company_id=""``.

    Pages call endpoints like ``/chart-of-accounts?company_id=`` before a firm is
    picked. A blank filter means "my own company", never "another company", so it
    is replaced by the authenticated company instead of raising 403.
    """
    return value is None or (isinstance(value, str) and not value.strip())


# Keys that are company/tenant markers, not record references.
_NON_RECORD_ID_KEYS = frozenset({
    COMPANY_FIELD, "tenant_id", "customer_id", "commercial_customer_id", "license_id",
    "workspace_id", "org_id", "organization_id",
})


def _targets_specific_records(query: dict) -> bool:
    """True when a query names records by id (``id``, ``_id`` or a ``*_id`` reference).

    Such a lookup is unambiguous, so for a login that owns several legal
    companies it may cover all of them: opening, editing or paying a Prodigist
    invoice while the login's main company is another one must find it. Broad
    queries (no id) keep the login company as before, so settings, counters and
    summaries are never mixed between companies.
    """
    for key, value in (query or {}).items():
        if not isinstance(key, str) or key.startswith("$"):
            continue
        if key in ("id", "_id") or (key.endswith("_id") and key not in _NON_RECORD_ID_KEYS):
            if isinstance(value, str) and value.strip():
                return True
            if isinstance(value, dict) and value and set(value) <= {"$in", "$eq"}:
                return True
    return False


def own_companies_filter() -> Any:
    """company_id filter covering every company this request may operate, or None.

    Server-resolved only (owner company list or licensee Master Data list), so
    it never reaches another customer. Use it for "All companies" views.
    """
    if in_platform_owner_context():
        ids = sorted(
            v for v in platform_owner_company_ids()
            if v and _owner_company_value_allowed(v)
        )
    else:
        ids = sorted(_tenant_allowed_ids()) if authenticated_company_id() else []
    return {"$in": ids} if len(ids) > 1 else None


def _scope_query(query: Any, collection_name: str | None = None, reading: bool = False) -> dict[str, Any]:
    company_id = authenticated_company_id()
    base = dict(query or {}) if isinstance(query, dict) else {}
    if in_platform_owner_context():
        if _is_commercial_control_context():
            return base
        if COMPANY_FIELD in base and _blank_company_filter(base.get(COMPANY_FIELD)):
            base.pop(COMPANY_FIELD, None)
        # Operational modules (Sales, Purchases, Banking, Accounting, Clients,
        # etc.) must always stay in the Platform Owner's own workspace.
        # Never let a caller-supplied company_id switch the owner into a
        # licensee's tenant. Cross-tenant management belongs only to the
        # explicitly trusted commercial control-plane paths above.
        requested = base.get(COMPANY_FIELD)
        if requested is not None and not _owner_company_filter_allowed(requested):
            logger.warning(
                "Platform Owner tenant scope denied requested=%r authenticated_company_id=%r owner_company_ids=%s",
                requested, company_id, sorted(platform_owner_company_ids()),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        if requested is not None:
            base[COMPANY_FIELD] = _normalize_owner_company_filter(requested)
        if requested is None and _targets_specific_records(base):
            owner_scope = own_companies_filter()
            if owner_scope:
                base[COMPANY_FIELD] = owner_scope
                return base
        if requested is None:
            if _bank_master_scope.get() and collection_name in BANKING_MULTI_COMPANY_COLLECTIONS:
                bank_company_ids = platform_owner_company_ids()
                if bank_company_ids:
                    base[COMPANY_FIELD] = {"$in": sorted(bank_company_ids)}
                    return base
            owner_default = _owner_default_company_id()
            if owner_default and _owner_company_value_allowed(owner_default):
                base[COMPANY_FIELD] = owner_default
            elif platform_owner_company_ids():
                # Do not silently widen an owner request if its current identity
                # is stale and no explicit, allowed company was supplied.
                base[COMPANY_FIELD] = "__no_platform_owner_company_scope__"
            elif owner_default:
                base[COMPANY_FIELD] = owner_default
        return base
    if not company_id:
        return base
    if COMPANY_FIELD in base and _blank_company_filter(base.get(COMPANY_FIELD)):
        base.pop(COMPANY_FIELD, None)
    requested = base.get(COMPANY_FIELD)
    office = _office_ids(collection_name)
    if requested is not None:
        # A licensee may select any of its own legal companies (Master Data);
        # anything else is another tenant.
        if not _tenant_filter_allowed(requested) and not _within(requested, office):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
        if isinstance(requested, str):
            base[COMPANY_FIELD] = requested.strip()
        return base
    shared = _current_shared_whatsapp.get()
    if shared and collection_name in WHATSAPP_CHAT_COLLECTIONS:
        # The login company's own chats, plus only the chats of the numbers listed on it.
        theirs = {"session_id": {"$in": sorted(shared)}, COMPANY_FIELD: {"$in": sorted(set(shared.values()))}}
        base["$and"] = [*(base.get("$and") or []), {"$or": [{COMPANY_FIELD: company_id}, theirs]}]
        return base
    allowed = _tenant_allowed_ids()
    # Reads, and writes that name their records, cover the whole firm; a broad delete or update stays
    # inside the login company.
    if len(office) > 1 and (reading or "_id" in base or _targets_specific_records(base)):
        base[COMPANY_FIELD] = {"$in": sorted(office)}
        return base
    if (
        _bank_master_scope.get()
        and collection_name in BANKING_MULTI_COMPANY_COLLECTIONS
        and len(allowed) > 1
    ):
        base[COMPANY_FIELD] = {"$in": sorted(allowed)}
    elif collection_name in SHARED_TENANT_MASTER_COLLECTIONS and len(allowed) > 1:
        base[COMPANY_FIELD] = {"$in": sorted(allowed)}
    elif len(allowed) > 1 and _targets_specific_records(base):
        # A record named by id may sit under any of this licensee's companies.
        base[COMPANY_FIELD] = {"$in": sorted(allowed)}
    else:
        base[COMPANY_FIELD] = company_id
    return base


def _scope_company_registry_query(query: Any) -> dict[str, Any]:
    if in_platform_owner_context():
        base = dict(query or {}) if isinstance(query, dict) else {}
        if _is_commercial_control_context():
            return base
        allowed = platform_owner_company_ids()
        if not allowed and authenticated_company_id():
            allowed = frozenset({str(authenticated_company_id())})
        requested = base.get(COMPANY_ID_FIELD)
        if requested is not None and not _owner_company_filter_allowed(requested):
            logger.warning(
                "Platform Owner registry scope denied requested=%r owner_company_ids=%s",
                requested, sorted(allowed),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        if requested is not None:
            base[COMPANY_ID_FIELD] = _normalize_owner_company_filter(requested)
        if requested is None:
            base[COMPANY_ID_FIELD] = {"$in": sorted(allowed)} if allowed else "__no_platform_owner_company_scope__"
        return base
    company_id = authenticated_company_id()
    if not company_id:
        return query if isinstance(query, dict) else {}
    base = dict(query or {})
    requested = base.get(COMPANY_ID_FIELD)
    if requested is not None:
        if not _tenant_filter_allowed(requested):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
        return base
    allowed = _tenant_allowed_ids()
    base[COMPANY_ID_FIELD] = company_id if len(allowed) <= 1 else {"$in": sorted(allowed)}
    return base


def _scope_company_registry_insert(document: Any) -> Any:
    if in_platform_owner_context() or not authenticated_company_id() or not isinstance(document, dict):
        return document
    result = dict(document)
    requested = result.get(COMPANY_ID_FIELD)
    company_id = authenticated_company_id()
    if requested is not None and str(requested) != company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company company creation is not permitted")
    result[COMPANY_ID_FIELD] = company_id
    return result


def _scope_company_registry_update(update: Any) -> Any:
    if in_platform_owner_context() or not authenticated_company_id():
        return update
    if not isinstance(update, dict):
        return update
    result = dict(update)
    set_values = dict(result.get("$set") or {})
    if COMPANY_ID_FIELD in set_values and str(set_values[COMPANY_ID_FIELD]) != authenticated_company_id():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Company ID cannot be changed")
    set_values.pop(COMPANY_ID_FIELD, None)
    if set_values:
        result["$set"] = set_values
    elif "$set" in result:
        result.pop("$set", None)
    return result


def _scope_update(update: Any, query: Any = None) -> Any:
    company_id = authenticated_company_id()
    if not isinstance(update, dict):
        return update
    result = dict(update)
    set_values = dict(result.get("$set") or {})
    set_on_insert_values = dict(result.get("$setOnInsert") or {})
    if in_platform_owner_context():
        has_company_update = (
            COMPANY_FIELD in set_values
            or COMPANY_FIELD in result
            or COMPANY_FIELD in set_on_insert_values
        )
        if _is_commercial_control_context() and has_company_update:
            return update
        query_company_value = query.get(COMPANY_FIELD) if isinstance(query, dict) else None
        if (
            isinstance(query_company_value, str)
            and query_company_value.strip()
            and not has_company_update
            and _is_commercial_control_context()
        ):
            # Trusted commercial code (e.g. the licence invoice's ledger sync) updating rows of
            # one named company without moving them: the query already pins the company.
            return update
        requested_update_company = set_values.get(COMPANY_FIELD)
        if requested_update_company is None:
            requested_update_company = result.get(COMPANY_FIELD)
        if requested_update_company is None:
            requested_update_company = set_on_insert_values.get(COMPANY_FIELD)
        if requested_update_company is not None and not _owner_company_value_allowed(requested_update_company):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        query_company = query.get(COMPANY_FIELD) if isinstance(query, dict) else None
        if query_company is not None and not _owner_company_filter_allowed(query_company):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        if (
            requested_update_company is not None
            and isinstance(query_company, str)
            and str(requested_update_company).strip() != query_company
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="An operational record cannot be moved between companies by changing company_id",
            )
        # The query is already company-scoped. Do not overwrite its selected
        # owner company with the login's default company during an update.
        if not has_company_update and isinstance(query_company, dict) and company_id \
                and _owner_company_value_allowed(company_id):
            # Multi-company lookup: existing records keep their company; an upsert lands in the login company.
            set_on_insert_values[COMPANY_FIELD] = company_id
            result["$setOnInsert"] = set_on_insert_values
            return result
        if not has_company_update and query_company is None and company_id:
            if _owner_company_value_allowed(company_id):
                set_values[COMPANY_FIELD] = company_id
                result["$set"] = set_values
            elif platform_owner_company_ids():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Platform Owner has no valid operational company context",
                )
        return result
    if not company_id:
        return update
    if isinstance(update, list):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tenant update pipelines are not permitted")
    unset_values = dict(result.get("$unset") or {})
    if COMPANY_FIELD in unset_values:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="company_id cannot be removed")
    # The query is already scoped to the authenticated company or to another of
    # this licensee's own companies. Records stay in that company.
    query_company = query.get(COMPANY_FIELD) if isinstance(query, dict) else None
    target_company = query_company.strip() if isinstance(query_company, str) and query_company.strip() else company_id
    for values in (set_values, set_on_insert_values):
        if COMPANY_FIELD in values:
            requested_value = str(values[COMPANY_FIELD]).strip()
            if not _tenant_filter_allowed(requested_value):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
            if isinstance(query_company, str) and requested_value != target_company:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="An operational record cannot be moved between companies by changing company_id",
                )

    # MongoDB rejects the same update path appearing under both $set and
    # $setOnInsert. If the caller already stamps company_id on insert, preserve
    # that operator instead of injecting company_id into $set as well. The
    # query is tenant-scoped above, so existing records remain company-bound.
    if COMPANY_FIELD in set_values and COMPANY_FIELD in set_on_insert_values:
        set_on_insert_values.pop(COMPANY_FIELD, None)

    if (
        COMPANY_FIELD not in set_on_insert_values
        and COMPANY_FIELD not in set_values
        and not isinstance(query_company, dict)
    ):
        # Multi-company ({"$in": ...}) updates keep each record's own company.
        set_values[COMPANY_FIELD] = target_company
    elif (
        isinstance(query_company, dict)
        and COMPANY_FIELD not in set_on_insert_values
        and COMPANY_FIELD not in set_values
    ):
        # ...and if the update upserts a new record, it belongs to the login company.
        set_on_insert_values[COMPANY_FIELD] = company_id

    if set_values:
        result["$set"] = set_values
    else:
        result.pop("$set", None)
    if set_on_insert_values:
        result["$setOnInsert"] = set_on_insert_values
    else:
        result.pop("$setOnInsert", None)
    return result


def _scope_replacement(replacement: Any, query: Any = None) -> Any:
    company_id = authenticated_company_id()
    if not isinstance(replacement, dict):
        return replacement
    result = dict(replacement)
    if in_platform_owner_context():
        if _is_commercial_control_context():
            if result.get(COMPANY_FIELD):
                return result
        elif COMPANY_FIELD in result and _blank_company_filter(result.get(COMPANY_FIELD)):
            result.pop(COMPANY_FIELD, None)
        requested = result.get(COMPANY_FIELD)
        query_company = query.get(COMPANY_FIELD) if isinstance(query, dict) else None
        if requested is not None and not _owner_company_value_allowed(requested):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        if query_company is not None and not _owner_company_filter_allowed(query_company):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform Owner operational data is restricted to its own companies",
            )
        if (
            requested is not None
            and isinstance(query_company, str)
            and str(requested).strip() != query_company
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="An operational record cannot be moved between companies by changing company_id",
            )
        selected = requested or query_company or _owner_default_company_id()
        if selected is not None:
            if not _owner_company_filter_allowed(selected):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Platform Owner has no valid operational company context",
                )
            result[COMPANY_FIELD] = selected
        return result
    if not company_id:
        return result
    if COMPANY_FIELD in result and _blank_company_filter(result.get(COMPANY_FIELD)):
        result.pop(COMPANY_FIELD, None)
    requested = result.get(COMPANY_FIELD)
    query_company = query.get(COMPANY_FIELD) if isinstance(query, dict) else None
    if requested is not None:
        if not _tenant_filter_allowed(requested):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
        if isinstance(query_company, str) and str(requested).strip() != query_company.strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="An operational record cannot be moved between companies by changing company_id",
            )
        result[COMPANY_FIELD] = str(requested).strip()
        return result
    result[COMPANY_FIELD] = query_company.strip() if isinstance(query_company, str) and query_company.strip() else company_id
    return result


from backend import report_cache as _report_cache  # noqa: E402


# ── Platform Owner identity write guard ─────────────────────────────────────
# is_platform_owner() recognises the owner from fields stored on the user
# record (reserved email, owner role strings, owner identity markers). If a
# licensee admin, a staff member or an anonymous sign-up could WRITE those
# values, they would become the Platform Owner. Every write to the users
# collection that goes through this facade is therefore checked: outside the
# Platform Owner's own session (or an explicit system_context()), owner
# identity values may only be written onto a record that is already the owner.
OWNER_ROLE_VALUES = frozenset({"platform_owner", "superadmin", "saas_admin"})
_OWNER_UID_FIELDS = ("platform_owner_uid", "identity_org_uid", "user_uid")


def _owner_email_set() -> frozenset[str]:
    from backend.platform_owner import platform_owner_emails
    return frozenset(str(e).strip().lower() for e in platform_owner_emails() if str(e).strip())


def _owner_identity_values(values: Mapping[str, Any] | None) -> list[str]:
    """Return the owner-identity fields present in ``values`` (a document or $set)."""
    if not isinstance(values, Mapping):
        return []
    found: list[str] = []
    owner_emails = _owner_email_set()
    for key in ("email", "email_normalized"):
        value = values.get(key)
        if isinstance(value, str) and value.strip().lower() in owner_emails:
            found.append(key)
    role = values.get("role")
    role_text = str(getattr(role, "value", role) or "").strip().lower().rsplit(".", 1)[-1]
    if role_text in OWNER_ROLE_VALUES:
        found.append("role")
    if values.get("is_platform_owner") or values.get("isPlatformOwner"):
        found.append("is_platform_owner")
    if str(values.get("identity_type") or "").strip().lower().startswith("platform_owner"):
        found.append("identity_type")
    for key in _OWNER_UID_FIELDS:
        if str(values.get(key) or "").strip().upper().startswith("PO-"):
            found.append(key)
    if str(values.get(COMPANY_FIELD) or "").strip().lower().startswith("platform-owner-"):
        found.append(COMPANY_FIELD)
    return found


def _is_established_owner_record(doc: Mapping[str, Any] | None) -> bool:
    """True for a user record that already IS the Platform Owner.

    Mirrors is_platform_owner()'s own signals as they are stored today. Legacy
    owner records may carry stale customer fields (older login code copied
    company_id into commercial_customer_id), so those must not disqualify the
    owner. This stays safe because the guard below stops anyone from writing
    an owner email, flag, role or UID onto a record that does not already
    have one.
    """
    if not isinstance(doc, Mapping):
        return False
    if doc.get("is_platform_owner") is True:
        return True
    email = str(doc.get("email") or "").strip().lower()
    if email and email in _owner_email_set():
        return True
    if str(doc.get("identity_type") or "").strip().lower().startswith("platform_owner"):
        return True
    return any(str(doc.get(key) or "").strip().upper().startswith("PO-") for key in _OWNER_UID_FIELDS)


def _owner_write_denied(fields: list[str]) -> HTTPException:
    logger.warning("Blocked write of Platform Owner identity fields %s outside the owner context", fields)
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="This email address or role is reserved and cannot be assigned to this account.",
    )


def _owner_guard_active() -> bool:
    return not in_platform_owner_context() and not in_system_context()


def _guard_owner_identity_insert(documents: list[Any]) -> None:
    if not _owner_guard_active():
        return
    for document in documents:
        fields = _owner_identity_values(document)
        if fields:
            raise _owner_write_denied(fields)


async def _guard_owner_identity_update(raw_collection: Any, query: Any, update: Any, *, replacement: bool = False) -> None:
    if not _owner_guard_active():
        return
    if replacement:
        fields = _owner_identity_values(update)
    elif isinstance(update, Mapping):
        fields = _owner_identity_values(update.get("$set")) + _owner_identity_values(update.get("$setOnInsert"))
    else:
        # Aggregation-pipeline updates cannot be inspected safely.
        fields = ["pipeline-update"] if isinstance(update, list) else []
    if not fields:
        return
    targets = await raw_collection.find(query or {}, {"_id": 0}).limit(5).to_list(5)
    if not targets or not all(_is_established_owner_record(doc) for doc in targets):
        raise _owner_write_denied(fields)


class TenantAwareCollection:
    def __init__(self, collection: Any, name: str):
        self._collection = collection
        self._name = name

    @property
    def _owner_guarded(self) -> bool:
        return self._name == "users"

    def _enabled(self) -> bool:
        return self._name in TENANT_COLLECTIONS and authenticated_company_id() is not None and not in_system_context()

    def _stamp_shared_number(self, document):
        """A chat row of a shared number stays with the company that connected it, whoever wrote it."""
        if self._name in WHATSAPP_CHAT_COLLECTIONS and isinstance(document, dict):
            owner = _current_shared_whatsapp.get().get(document.get("session_id"))
            if owner:
                document = {**document, COMPANY_FIELD: owner}
        return document

    def _company_registry_enabled(self) -> bool:
        return self._name == COMPANY_REGISTRY_COLLECTION and authenticated_company_id() is not None and not in_system_context()

    def find(self, query=None, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name, reading=True)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        return self._collection.find(query, *args, **kwargs)

    async def find_one(self, query=None, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name, reading=True)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        return await self._collection.find_one(query, *args, **kwargs)

    async def count_documents(self, query=None, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name, reading=True)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        return await self._collection.count_documents(query, *args, **kwargs)

    async def distinct(self, key, query=None, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name, reading=True)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        return await self._collection.distinct(key, query, *args, **kwargs)

    async def insert_one(self, document, *args, **kwargs):
        if self._enabled(): document = self._stamp_shared_number(_scope_replacement(document))
        elif self._company_registry_enabled(): document = _scope_company_registry_insert(document)
        if self._owner_guarded: _guard_owner_identity_insert([document])
        result = await self._collection.insert_one(document, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def insert_many(self, documents, *args, **kwargs):
        if self._enabled(): documents = [self._stamp_shared_number(_scope_replacement(document)) for document in documents]
        elif self._company_registry_enabled(): documents = [_scope_company_registry_insert(document) for document in documents]
        if self._owner_guarded: _guard_owner_identity_insert(list(documents))
        result = await self._collection.insert_many(documents, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def update_one(self, query, update, *args, **kwargs):
        enabled = self._enabled(); registry = self._company_registry_enabled()
        if enabled:
            query = _scope_query(query, self._name)
            update = _scope_update(update, query)
        elif registry: query, update = _scope_company_registry_query(query), _scope_company_registry_update(update)
        if self._owner_guarded: await _guard_owner_identity_update(self._collection, query, update)
        result = await self._collection.update_one(query, update, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def update_many(self, query, update, *args, **kwargs):
        enabled = self._enabled(); registry = self._company_registry_enabled()
        if enabled:
            query = _scope_query(query, self._name)
            update = _scope_update(update, query)
        elif registry: query, update = _scope_company_registry_query(query), _scope_company_registry_update(update)
        if self._owner_guarded: await _guard_owner_identity_update(self._collection, query, update)
        result = await self._collection.update_many(query, update, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def replace_one(self, query, replacement, *args, **kwargs):
        enabled = self._enabled(); registry = self._company_registry_enabled()
        if enabled:
            query = _scope_query(query, self._name)
            replacement = await self._keep_record_company(query, replacement)
            replacement = _scope_replacement(replacement, query)
        elif registry:
            query = _scope_company_registry_query(query)
            replacement = _scope_company_registry_insert(replacement)
        if self._owner_guarded: await _guard_owner_identity_update(self._collection, query, replacement, replacement=True)
        result = await self._collection.replace_one(query, replacement, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def find_one_and_update(self, query, update, *args, **kwargs):
        enabled = self._enabled(); registry = self._company_registry_enabled()
        if enabled:
            query = _scope_query(query, self._name)
            update = _scope_update(update, query)
        elif registry: query, update = _scope_company_registry_query(query), _scope_company_registry_update(update)
        if self._owner_guarded: await _guard_owner_identity_update(self._collection, query, update)
        result = await self._collection.find_one_and_update(query, update, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def find_one_and_replace(self, query, replacement, *args, **kwargs):
        enabled = self._enabled(); registry = self._company_registry_enabled()
        if enabled:
            query = _scope_query(query, self._name)
            replacement = await self._keep_record_company(query, replacement)
            replacement = _scope_replacement(replacement, query)
        elif registry:
            query = _scope_company_registry_query(query)
            replacement = _scope_company_registry_insert(replacement)
        if self._owner_guarded: await _guard_owner_identity_update(self._collection, query, replacement, replacement=True)
        result = await self._collection.find_one_and_replace(query, replacement, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def find_one_and_delete(self, query, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        result = await self._collection.find_one_and_delete(query, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def delete_one(self, query, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        result = await self._collection.delete_one(query, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def delete_many(self, query, *args, **kwargs):
        if self._enabled(): query = _scope_query(query, self._name)
        elif self._company_registry_enabled(): query = _scope_company_registry_query(query)
        result = await self._collection.delete_many(query, *args, **kwargs)
        _report_cache.bump(self._name)
        return result

    async def _keep_record_company(self, query, replacement):
        """A replacement found through a multi-company lookup keeps the record's own company."""
        if (
            isinstance(replacement, dict)
            and not replacement.get(COMPANY_FIELD)
            and isinstance(query, dict)
            and isinstance(query.get(COMPANY_FIELD), dict)
        ):
            existing = await self._collection.find_one(query, {COMPANY_FIELD: 1})
            company = (existing or {}).get(COMPANY_FIELD) or authenticated_company_id()
            if company:
                replacement = {**replacement, COMPANY_FIELD: company}
        return replacement

    def aggregate(self, pipeline, *args, **kwargs):
        if self._enabled():
            pipeline = list(pipeline or [])
            if in_platform_owner_context():
                if _is_commercial_control_context():
                    return self._collection.aggregate(pipeline, *args, **kwargs)
                allowed = platform_owner_company_ids()
                if allowed:
                    pipeline.insert(0, {"$match": {COMPANY_FIELD: {"$in": sorted(allowed)}}})
                else:
                    owner_default = _owner_default_company_id()
                    if owner_default:
                        pipeline.insert(0, {"$match": {COMPANY_FIELD: owner_default}})
                return self._collection.aggregate(pipeline, *args, **kwargs)
            # Follow the company the pipeline asks for when it is one of this
            # licensee's companies; otherwise the login company (or, for shared
            # master data, all of the licensee's companies).
            first = pipeline[0] if pipeline and isinstance(pipeline[0], dict) else {}
            first_match = first.get("$match") if isinstance(first.get("$match"), dict) else {}
            requested = first_match.get(COMPANY_FIELD)
            if requested is not None and not _blank_company_filter(requested):
                if not _tenant_filter_allowed(requested) and not _within(requested, _office_ids(self._name)):
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-company access is not permitted")
                pipeline.insert(0, {"$match": {COMPANY_FIELD: requested}})
            else:
                default_scope = _scope_query({}, self._name, reading=True).get(COMPANY_FIELD, authenticated_company_id())
                pipeline.insert(0, {"$match": {COMPANY_FIELD: default_scope}})
        elif self._company_registry_enabled():
            pipeline = list(pipeline or [])
            if not in_platform_owner_context():
                allowed = _tenant_allowed_ids()
                pipeline.insert(0, {"$match": {COMPANY_ID_FIELD: authenticated_company_id() if len(allowed) <= 1 else {"$in": sorted(allowed)}}})
        return self._collection.aggregate(pipeline, *args, **kwargs)

    async def bulk_write(self, requests, *args, **kwargs):
        if self._owner_guarded and _owner_guard_active():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bulk writes are not permitted on the users collection")
        if not self._enabled(): return await self._collection.bulk_write(requests, *args, **kwargs)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bulk writes are not permitted on tenant collections")

    def __getattr__(self, name):
        return getattr(self._collection, name)


class TenantAwareDatabase:
    """Database facade with server-derived per-licensee routing.

    Control-plane and identity collections deliberately remain in the central
    database. Business collections listed in TENANT_COLLECTIONS are routed to a
    tenant database only after the authenticated request has resolved a ready
    tenant mapping. Legacy customers without a migrated mapping continue to use
    the existing company-scoped shared database until their migration is run.
    """
    _CENTRAL_COLLECTIONS = {
        "users", "companies", "commercial_licenses", "commercial_license_customers",
        "commercial_license_packages", "commercial_customers", "identity_email_links",
        "identity_migrations", "identity_sequences", "licenses", "license_activations",
        "subscriptions", "tenants", "organizations", "platform_settings", "system_settings",
    }

    def __init__(self, database: Any, mongo_client: Any = None):
        self._database = database
        self._mongo_client = mongo_client or getattr(database, "client", None)

    def __getitem__(self, name):
        target = self._database
        tenant_database = authenticated_tenant_database_name()
        if (
            tenant_database
            and name in TENANT_COLLECTIONS
            and name not in self._CENTRAL_COLLECTIONS
            and not in_platform_owner_context()
        ):
            if self._mongo_client is None:
                # Never silently fall back to shared data when isolation was selected.
                raise HTTPException(status_code=503, detail="Tenant database routing is unavailable")
            target = self._mongo_client[tenant_database]
        return TenantAwareCollection(target[name], name)

    def __getattr__(self, name):
        return self[name]


def records_key(name: str, query: dict) -> str:
    """What a read of `name` with `query` would really look at for this request: the database and the full filter."""
    database = authenticated_tenant_database_name() if not in_platform_owner_context() else None
    if name in TENANT_COLLECTIONS and authenticated_company_id() is not None and not in_system_context():
        query = _scope_query(dict(query or {}), name, reading=True)
    return f"{database or ''}|{query!r}"


def company_in_request_scope(user: Any, company_id: Any) -> bool:
    """Whether ``company_id`` is one of the companies this request may operate.

    True for the user's own company, any legal company of the authenticated
    licensee (Master Data), or any Platform Owner operational company.
    """
    value = str(company_id or "").strip()
    if not value:
        return False
    if value == str(getattr(user, COMPANY_FIELD, "") or "").strip():
        return True
    if value in _tenant_allowed_ids():
        return True
    return in_platform_owner_context() and value in platform_owner_company_ids()
