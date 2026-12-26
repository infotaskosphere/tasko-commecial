"""Runtime commercial-license entitlement cap for authenticated users.

The commercial license is the hard ceiling for a tenant's module/page access.
This hook runs inside the existing synchronous permission normalization path so
/auth/me produces the same entitlement set after login and after a hard refresh.
It deliberately uses only entitlement data already persisted on the user record;
no database I/O or new authentication path is introduced here.
"""

from typing import Any, Dict, Iterable

from backend import dependencies as _dependencies


_MODULE_ALIASES = {
    "taskosphere": "taskosphere",
    "tasks": "taskosphere",
    "finix": "finix",
    "invoicing": "finix",
    "accounting": "finix",
    "compliance": "compliance",
    "records": "records",
    "proposals": "proposals",
    "client_proposals": "proposals",
    "client-proposals": "proposals",
    "people_matrix": "people_matrix",
    "people-matrix": "people_matrix",
    "hrms": "people_matrix",
    "peoplematrix": "people_matrix",
    "aiweave": "aiweave",
    "ai-weave": "aiweave",
}

# The page flags mirror backend.models.MODULE_HIERARCHY. Keeping this small
# explicit map here avoids importing commercial_onboarding_extensions from the
# authentication dependency path and creating a circular import.
_MODULE_PAGES = {
    "taskosphere": (
        "can_view_dashboard",
        "can_view_tasks",
        "can_view_todo_dashboard",
        "can_view_attendance",
        "can_view_reminders",
        "can_view_action_center",
        "can_view_client_visits",
        "can_view_ai_document_reader",
        "can_view_client_portal",
        "can_reset_client_passwords",
    ),
    "finix": (
        "can_view_accounting_reports",
        "can_view_sale",
        "can_view_purchase",
        "can_view_bank",
        "can_view_chart_of_accounts",
        "can_manage_chart_of_accounts",
        "can_view_journal_entries",
        "can_post_journal_entries",
        "can_match_bank",
    ),
    "compliance": (
        "can_view_compliance",
        "can_manage_compliance",
        "can_view_gst_reconciliation",
        "can_view_trademark_sphere",
        "can_view_mis_report",
        "can_manage_mis_report",
        "can_view_salary_slips",
        "can_manage_salary_slips",
        "can_view_roc_sphere",
        "can_manage_roc_sphere",
    ),
    "records": (
        "can_view_all_dsc",
        "can_view_documents",
        "can_view_documents_depot",
        "can_view_passwords",
        "can_edit_passwords",
        "can_view_all_clients",
        "can_edit_clients",
        "can_approve_clients",
        "can_approve_whatsapp_wishes",
        "can_approve_email_wishes",
    ),
    "proposals": (
        "can_view_all_leads",
        "can_create_quotations",
        "can_view_document_checklist",
        "can_view_client_discussion",
        "can_manage_client_discussion",
    ),
    "people_matrix": (
        "can_view_user_page",
        "can_view_leave",
        "can_manage_leave",
        "can_view_payroll",
        "can_manage_payroll",
        "can_view_hr",
        "can_manage_hr",
        "can_view_recruitment",
        "can_manage_recruitment",
        "can_view_performance",
        "can_manage_performance",
    ),
    "aiweave": (
        "can_view_aiweave",
    ),
}

_MODULE_FLAGS = {
    "taskosphere": "can_access_taskosphere",
    "finix": "can_access_finix",
    "compliance": "can_access_compliance",
    "records": "can_access_records",
    "proposals": "can_access_proposals",
    "people_matrix": "can_access_people_matrix",
    "aiweave": "can_access_aiweave",
}


# Flags that belong to tenant administration, not to a purchasable module page.
# The Users page is core/non-billable (see the catalog's "admin" module), so the
# license cap must never switch it off for a tenant that did not buy HRMS.
_CORE_FLAGS = {"can_view_user_page"}


def _sync_pages_with_catalog() -> None:
    """Extend the page lists with the canonical catalog.

    The hard-coded lists above omitted ~12 catalog pages (for example
    can_view_finix_dashboard, can_view_records_dashboard, can_view_quotations),
    so those pages were never capped by the license in /auth/me. The catalog is
    a pure-data module, so importing it here cannot create an import cycle.
    """
    from backend.modules.people_matrix.permissions.catalog import (
        LEGACY_HIDDEN_LICENSE_FLAGS,
        MODULE_HIERARCHY,
    )

    for module_id, definition in MODULE_HIERARCHY.items():
        if module_id == "admin":
            continue
        merged = list(_MODULE_PAGES.get(module_id, ()))
        for page in definition.get("pages", []) or []:
            flag = page.get("flag")
            if flag and flag not in merged:
                merged.append(flag)
        for flag in sorted(LEGACY_HIDDEN_LICENSE_FLAGS.get(module_id, ())):
            if flag not in merged:
                merged.append(flag)
        _MODULE_PAGES[module_id] = tuple(merged)


_sync_pages_with_catalog()


def _normalized_modules(values: Iterable[Any]) -> set[str]:
    result: set[str] = set()
    for value in values or []:
        key = str(value or "").strip().lower().replace(" ", "_")
        if key in _MODULE_ALIASES:
            result.add(_MODULE_ALIASES[key])
    return result


def apply_license_cap(d: Dict[str, Any]) -> Dict[str, Any]:
    """Apply the Platform Owner's commercial module/page selection as a hard cap.

    This function runs while building the authenticated user for /auth/me.
    Commercial licensing is fail-closed: a module is visible only when it is
    licensed AND has at least one explicitly selected page in selected_features.
    A missing/empty selected_features entry never expands a module to full access.
    """
    normalized = _dependencies._normalize_permissions_original(d)

    modules = _normalized_modules(
        normalized.get("licensed_modules")
        or normalized.get("modules")
        or (normalized.get("company") or {}).get("licensed_modules")
    )
    if not modules:
        return normalized

    raw_selected = normalized.get("selected_features")
    if not isinstance(raw_selected, dict):
        raw_selected = (normalized.get("company") or {}).get("selected_features")
    if not isinstance(raw_selected, dict):
        raw_selected = {}

    alias_lookup = {
        "taskosphere": {"taskosphere", "tasks"},
        "finix": {"finix", "invoicing", "accounting"},
        "compliance": {"compliance"},
        "records": {"records"},
        "proposals": {"proposals", "client_proposals", "client-proposals", "leadsense"},
        "people_matrix": {"people_matrix", "people-matrix", "hrms", "peoplematrix"},
        "aiweave": {"aiweave", "ai-weave"},
    }

    def selected_for(module_id: str) -> set[str]:
        values = raw_selected.get(module_id)
        if values is None:
            accepted = {str(x).strip().lower().replace("-", "_") for x in alias_lookup.get(module_id, {module_id})}
            for raw_key, candidate in raw_selected.items():
                if str(raw_key).strip().lower().replace("-", "_") in accepted:
                    values = candidate
                    break
        if not isinstance(values, (list, tuple, set)):
            return set()
        allowed = set(_MODULE_PAGES.get(module_id, ()))
        chosen = {str(flag).strip() for flag in values if str(flag).strip() in allowed}
        if chosen:  # pages that come with the module (Taskosphere → Activity Tracker) are never on the licence
            from backend.modules.people_matrix.permissions.catalog import INCLUDED_PAGE_FLAGS, INCLUDED_PAGE_PARENTS
            chosen |= {f for f in INCLUDED_PAGE_FLAGS.get(module_id, ())
                       if INCLUDED_PAGE_PARENTS.get(f) is None or INCLUDED_PAGE_PARENTS[f] in chosen}
        return chosen

    permissions = dict(normalized.get("permissions") or {})
    existing = dict(permissions)

    role_value = normalized.get("role")
    role_value = getattr(role_value, "value", role_value)
    is_admin = str(role_value or "").strip().lower() == "admin"

    # A page split out of another page follows the old page until an admin saves the Permission Matrix.
    from backend.modules.people_matrix.permissions.catalog import INHERITED_PERMISSION_FLAGS
    for new_flag, old_flag in INHERITED_PERMISSION_FLAGS.items():
        if existing.get(new_flag) is None:
            existing[new_flag] = bool(existing.get(old_flag))

    def cap(flag: str, licensed: bool, strict: bool = False) -> None:
        """License = ceiling, never a grant.

        The licensee admin gets what the license selected. Every other user
        (and non-admin AIWeave users, whose page access must be granted explicitly) keeps
        only what was explicitly granted to them AND the license still allows.
        Previously the license selection overwrote the user's own flags, so the
        Permission Matrix UI showed every licensed page as enabled for everyone.
        """
        if is_admin and not strict:
            permissions[flag] = bool(licensed)
        else:
            permissions[flag] = bool(licensed and existing.get(flag, False))

    for module_id, module_flag in _MODULE_FLAGS.items():
        # A selected AIWeave page grants the tenant admin; every other role
        # still needs its own explicit permission-matrix grant.
        strict = module_id == "aiweave" and not is_admin
        if module_id not in modules:
            permissions[module_flag] = False
            for page_flag in _MODULE_PAGES[module_id]:
                if page_flag in _CORE_FLAGS:
                    continue
                permissions[page_flag] = False
            continue

        selected = selected_for(module_id)

        # Module visibility exists only when at least one page was explicitly
        # granted by the Platform Owner.
        cap(module_flag, bool(selected), strict)

        # No dashboard/report is derived from another selection. Every page is
        # individually controlled by selected_features.
        for page_flag in _MODULE_PAGES[module_id]:
            if page_flag in _CORE_FLAGS:
                continue
            cap(page_flag, page_flag in selected, strict)

    # Keep legacy aliases synchronized with the same selected-page ceiling.
    finix = selected_for("finix")
    records = selected_for("records")
    proposals = selected_for("proposals")
    clients_page = bool({"can_view_clients_page", "can_view_all_clients"} & records)
    cap("can_manage_invoices", "can_view_sale" in finix)
    cap("can_view_clients", clients_page)
    cap("can_view_all_clients", clients_page)
    cap("can_edit_clients", clients_page or "can_edit_clients" in records)
    cap("can_approve_clients", bool({"can_view_client_approvals", "can_approve_clients"} & records))
    cap("can_view_passwords", "can_view_passwords" in records)
    cap("can_edit_passwords", bool({"can_view_passwords", "can_edit_passwords"} & records))
    cap("can_approve_whatsapp_wishes", "can_approve_whatsapp_wishes" in records)
    cap("can_approve_email_wishes", "can_approve_email_wishes" in records)
    cap("can_view_all_leads", "can_view_all_leads" in proposals)
    cap("can_create_quotations", bool({"can_view_quotations", "can_create_quotations"} & proposals))

    normalized["permissions"] = permissions
    normalized["licensed_modules"] = sorted(modules)
    normalized["selected_features"] = {
        module_id: sorted(selected_for(module_id))
        for module_id in modules
    }
    return normalized


def apply_sales_invoicing_gate(normalized):
    """Map the licensed Sales page to the legacy invoicing API gate.

    The governance UI stores the licensed Sales feature as ``can_view_sale``,
    while the invoicing router checks ``can_manage_invoices`` on every
    endpoint. Only the admin role is granted it (managers/staff keep their
    role-level setting); without Finix, or with Finix but no Sales page, it
    is removed. Formerly installed by commercial_invoicing_permission_compat.
    """
    if not isinstance(normalized, dict):
        return normalized

    permissions = dict(normalized.get("permissions") or {})
    role = str(normalized.get("role") or "").strip().lower()
    modules = normalized.get("licensed_modules") or normalized.get("modules") or []
    modules = {str(v).strip().lower().replace("-", "_") for v in modules if v}

    selected_features = normalized.get("selected_features")
    if not isinstance(selected_features, dict):
        selected_features = (normalized.get("company") or {}).get("selected_features")
    if not isinstance(selected_features, dict):
        selected_features = {}

    finix_selected = "finix" in modules
    selected_finix = selected_features.get("finix")
    if selected_finix is None:
        selected_finix = selected_features.get("accounting")
    sales_feature_selected = isinstance(selected_finix, list) and "can_view_sale" in selected_finix

    if role == "admin" and finix_selected and sales_feature_selected:
        permissions["can_manage_invoices"] = True
    elif not finix_selected or (isinstance(selected_finix, list) and not sales_feature_selected):
        permissions["can_manage_invoices"] = False

    normalized["permissions"] = permissions
    return normalized


def normalize_permissions_for_request(d):
    """What ``dependencies._normalize_permissions`` resolves to at runtime:
    the base normalisation, the license cap, then the Sales/invoicing gate."""
    return apply_sales_invoicing_gate(apply_license_cap(d))


if not hasattr(_dependencies, "_normalize_permissions_original"):
    _dependencies._normalize_permissions_original = _dependencies._normalize_permissions
    _dependencies._normalize_permissions = normalize_permissions_for_request
