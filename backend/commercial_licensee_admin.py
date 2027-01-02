"""Commercial Licensee Admin Management.

The email recorded on a commercial license is the default administrator for
that license. It receives normal admin rights inside the licensed tenant, but
those rights are hard-capped by the modules/features actually present on the
active license.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from passlib.context import CryptContext
from fastapi import HTTPException

from backend import dependencies as _dependencies
from backend.platform_owner import is_platform_owner
from backend.identity_hierarchy import ensure_licensee_uid, ensure_license_uid, ensure_user_uid, ensure_identity_email_link
from backend.models import DEFAULT_ROLE_PERMISSIONS, User
from backend.data_scope import clean_data_scope
from backend.modules.people_matrix.permissions.catalog import (
    INCLUDED_PAGE_FLAGS,
    INCLUDED_PAGE_PARENTS,
    INHERITED_PERMISSION_FLAGS,
    inherited_value,
    LEGACY_HIDDEN_LICENSE_FLAGS,
    LEGACY_PAGE_SELECTION_ALIASES,
    SPLIT_OUT_LICENSE_PAGES,
    SPLIT_PAGE_MARKER,
    SPLIT_PAGE_MARKERS,
    MODULE_HIERARCHY,
)

logger = logging.getLogger("commercial_licensee_admin")
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

LICENSE_MODULE_ALIASES = {
    "tasks": "taskosphere",
    "taskosphere": "taskosphere",
    "invoicing": "finix",
    "accounting": "finix",
    "finix": "finix",
    "hrms": "people_matrix",
    "people_matrix": "people_matrix",
    "people-matrix": "people_matrix",
    "compliance": "compliance",
    "records": "records",
    "proposals": "proposals",
    "client_proposals": "proposals",
    "client-proposals": "proposals",
    "leadsense": "proposals",
    "aiweave": "aiweave",
    "ai-weave": "aiweave",
    "engagex": "engagex",
    "engage_x": "engagex",
    "engage-x": "engagex",
    "meetrix": "meetrix",
}

# Licenses that carry every operational module issued before EngageX existed
# are "full suite" licenses. They receive EngageX (all three pages) as an
# implied module so existing all-access customers are not downgraded by a
# newly introduced module. The stored license document is never mutated, and
# an explicit EngageX entry/selection on a license always takes precedence.
FULL_SUITE_MODULES = frozenset({
    "taskosphere", "finix", "aiweave", "compliance", "records", "proposals", "people_matrix",
})
IMPLIED_FULL_SUITE_MODULES = ("engagex",)


def _explicit_license_modules(license_doc: Dict[str, Any]) -> set[str]:
    resolved: set[str] = set()
    for raw in license_doc.get("modules") or license_doc.get("licensed_modules") or []:
        mapped = LICENSE_MODULE_ALIASES.get(str(raw).strip().lower())
        if mapped:
            resolved.add(mapped)
    return resolved


def implied_license_modules(license_doc: Optional[Dict[str, Any]]) -> set[str]:
    """Modules granted by compatibility rather than listed on the license."""
    if not isinstance(license_doc, dict):
        return set()
    # Once the platform owner has saved or issued a licence with the current module list,
    # that list is final: an unticked module (e.g. EngageX) stays off instead of being
    # re-added by the old full-suite compatibility rule.
    if license_doc.get("implied_modules_resolved"):
        return set()
    explicit = _explicit_license_modules(license_doc)
    if not FULL_SUITE_MODULES.issubset(explicit):
        return set()
    return {module for module in IMPLIED_FULL_SUITE_MODULES if module not in explicit}


def effective_license_module_names(license_doc: Optional[Dict[str, Any]]) -> list[str]:
    """Raw license module names plus implied modules, for user payloads."""
    if not isinstance(license_doc, dict):
        return []
    names = list(license_doc.get("modules") or license_doc.get("licensed_modules") or [])
    names.extend(sorted(implied_license_modules(license_doc)))
    return names

# These legacy permissions are still consumed by older pages/components. They
# must be reset together with the centralized page flags, otherwise an admin
# permission such as can_manage_invoices can accidentally keep an unselected
# commercial page visible. The commercial license is the cap; role=admin must
# never restore one of these flags after the cap is applied.
# Taskosphere → Activity Tracker (Team Activity + Reports, with report downloads) comes with every Taskosphere
# licence: the licensee admin always has it, and can grant it to users in the Permission Matrix. It is not a
# page the Platform Owner ticks.
TASKOSPHERE_INCLUDED_PAGES = ("can_view_staff_activity", "can_view_reports", "can_download_reports")

# Per-user lists the licensee admin sets in the Permission Matrix; kept as-is when the licence ceiling is applied.
ADMIN_SET_LISTS = (
    "view_other_tasks", "view_other_todos", "view_other_attendance", "view_other_visits", "view_other_reports",
    "view_other_activity", "assigned_clients", "view_password_departments",
    "view_compliance_departments",
)

COMMERCIAL_LEGACY_PAGE_FLAGS = {
    "can_manage_invoices",
    "can_create_quotations",
    "can_view_clients",
    "can_view_all_clients",
    "can_edit_clients",
    "can_approve_clients",
    "can_view_all_leads",
    "can_view_passwords",
    "can_edit_passwords",
    "can_approve_whatsapp_wishes",
    "can_approve_email_wishes",
    "can_reset_client_passwords",
    "can_view_staff_activity",
    "can_view_reports",
    "can_download_reports",
    "can_view_audit_logs",
    "can_manage_chart_of_accounts",
    "can_post_journal_entries",
    "can_match_bank",
    "can_view_depreciation",
    "can_view_tds_tcs",
    "can_view_financial_ratios",
    "can_view_comparative_report",
    "can_view_yearly_report",
    "can_view_opening_balances",
    "can_view_accounting_audit_trail",
    "can_view_bulk_import",
    "can_view_due_dates",
    "can_view_import_invoices",
    "can_view_finix_ai",
    "can_manage_compliance",
    "can_manage_mis_report",
    "can_manage_salary_slips",
    "can_manage_roc_sphere",
    "can_view_automation_approvals",
    "can_manage_client_discussion",
    "can_manage_leave",
    "can_manage_payroll",
    "can_manage_hr",
    "can_manage_recruitment",
    "can_view_performance",
    "can_manage_performance",
}


def _raw_db():
    return getattr(_dependencies, "_raw_db", _dependencies.db)


def resolve_license_modules(license_doc: Dict[str, Any]) -> set[str]:
    return _explicit_license_modules(license_doc) | implied_license_modules(license_doc)


def add_split_out_pages(license_doc: Optional[Dict[str, Any]], selected_features: Any) -> Any:
    """Add pages that were split out of another page (Documents Depot out of Document Register).

    Licences saved before the split keep the new page when they had the old one; a licence saved after it carries
    SPLIT_PAGE_MARKER and chooses the page itself. Works on the raw per-module page lists that licences store."""
    if not isinstance(selected_features, dict):
        return selected_features
    out = {key: list(value) if isinstance(value, (list, tuple, set)) else value for key, value in selected_features.items()}
    for module_id, pages in SPLIT_OUT_LICENSE_PAGES.items():
        values = out.get(module_id)
        if not isinstance(values, list):
            continue
        for new_flag, old_flag in pages.items():
            if (license_doc or {}).get(SPLIT_PAGE_MARKERS.get(new_flag, SPLIT_PAGE_MARKER)):
                continue
            if old_flag in values and new_flag not in values:
                values.append(new_flag)
    return out


def normalize_license_selected_features(
    license_doc: Optional[Dict[str, Any]],
) -> Dict[str, list[str]]:
    """Normalize commercial feature selections, including legacy numeric counts.

    Older license documents stored the number of selected pages per module
    instead of the actual page-flag list. Those counts in the current data are
    full-module counts (for example 9/9, 10/10, 4/4). Rehydrate such records
    to the canonical page-flag representation so authentication, API guards
    and the frontend all evaluate the same entitlement.
    """
    if not isinstance(license_doc, dict):
        return {}

    licensed_modules = resolve_license_modules(license_doc)
    raw = license_doc.get("selected_features")
    if not isinstance(raw, dict):
        raw = {}

    aliases = {
        "taskosphere": {"taskosphere", "tasks"},
        "finix": {"finix", "invoicing", "accounting"},
        "compliance": {"compliance"},
        "records": {"records"},
        "proposals": {"proposals", "client_proposals", "client-proposals", "leadsense"},
        "people_matrix": {"people_matrix", "people-matrix", "hrms", "peoplematrix"},
        "aiweave": {"aiweave", "ai-weave"},
        "engagex": {"engagex", "engage_x", "engage-x"},
        "meetrix": {"meetrix"},
    }

    normalized: Dict[str, list[str]] = {}
    implied_modules = implied_license_modules(license_doc)

    for module_id in licensed_modules:
        module_def = MODULE_HIERARCHY.get(module_id, {})
        all_flags = [
            str(page.get("flag")).strip()
            for page in module_def.get("pages", []) or []
            if page.get("flag")
        ]
        if module_id in implied_modules and not any(
            str(key).strip().lower().replace("-", "_") in {"engagex", "engage_x"} for key in raw
        ):
            # Implied full-suite module without an explicit page selection:
            # the license predates the module, so every page is included.
            normalized[module_id] = list(all_flags)
            continue
        hidden_legacy_flags = LEGACY_HIDDEN_LICENSE_FLAGS.get(module_id, set())
        accepted_flags = set(all_flags) | set(hidden_legacy_flags)
        try:
            catalog_version = int(license_doc.get("page_catalog_version") or 1)
        except (TypeError, ValueError):
            catalog_version = 1
        # Only old licenses need combined-page aliases. Current catalog v2
        # selections must stay independent even where an old flag used to
        # represent a dashboard and an operational page together.
        aliases_for_module = (
            LEGACY_PAGE_SELECTION_ALIASES.get(module_id, {})
            if catalog_version < 2
            else {}
        )

        values = raw.get(module_id)
        if values is None:
            accepted = {
                str(alias).strip().lower().replace("-", "_")
                for alias in aliases.get(module_id, {module_id})
            }
            for raw_key, candidate in raw.items():
                if str(raw_key).strip().lower().replace("-", "_") in accepted:
                    values = candidate
                    break

        # Legacy module-only licenses (before catalog version 2) had no
        # independent page model. If they lack a concrete module page list,
        # retain their historical whole-module access rather than silently
        # breaking customers. New catalog v2 licenses and custom/selective
        # packages always fail closed when a module's page list is missing or
        # empty.
        package_id = str(license_doc.get("package_id") or "").strip().lower()
        page_selective = catalog_version >= 2 or package_id in {
            "custom", "custom-modules", "page-selective", "selective",
        }
        if values is None or (
            isinstance(values, (list, tuple, set)) and len(values) == 0
        ):
            normalized[module_id] = [] if page_selective else list(all_flags)
            continue

        # Some older licenses retained only the selected-page count. Prefer the
        # immutable feature-price snapshot when it contains concrete flag names;
        # never infer a partial selection from a count alone.
        if (isinstance(values, (int, float)) and not isinstance(values, bool)) or (
            isinstance(values, str) and values.strip().isdigit()
        ):
            count = int(values)
            feature_prices = license_doc.get("feature_prices") or {}
            snapshot = feature_prices.get(module_id, {}) if isinstance(feature_prices, dict) else {}
            snapshot_flags = [str(flag).strip() for flag in snapshot.keys()] if isinstance(snapshot, dict) else []
            valid_snapshot_flags = [
                flag for flag in snapshot_flags
                if flag in accepted_flags or flag in aliases_for_module
            ]
            if valid_snapshot_flags and len(valid_snapshot_flags) >= count:
                values = valid_snapshot_flags
            else:
                # Historical whole-module numeric counts are known for the old
                # catalog versions. Do not treat a smaller arbitrary count (e.g.
                # Finix 3) as all pages; that would bypass page-selective access.
                legacy_full_counts = {
                    "taskosphere": {9},
                    "finix": {9},
                    "compliance": {10},
                    "records": {9},
                    "proposals": {4},
                    "people_matrix": {11},
                    "aiweave": {1},
                    "engagex": {3},
                    "meetrix": {1},
                }
                normalized[module_id] = list(all_flags) if count in legacy_full_counts.get(module_id, set()) else []
                continue

        if not isinstance(values, (list, tuple, set)):
            normalized[module_id] = []
            continue

        selected = []
        for raw_flag in values:
            flag = str(raw_flag).strip()
            if flag in accepted_flags and flag not in selected:
                selected.append(flag)
            for canonical_flag in aliases_for_module.get(flag, []):
                if canonical_flag in all_flags and canonical_flag not in selected:
                    selected.append(canonical_flag)

        # A page that was split out of another page (Documents Depot out of Document Register) stays on for
        # licences saved before it existed; licences saved after it carry the marker and choose it themselves.
        for new_flag, old_flag in SPLIT_OUT_LICENSE_PAGES.get(module_id, {}).items():
            if license_doc.get(SPLIT_PAGE_MARKERS.get(new_flag, SPLIT_PAGE_MARKER)):
                continue
            if old_flag in selected and new_flag in all_flags and new_flag not in selected:
                selected.append(new_flag)

        normalized[module_id] = selected

    # Pages that come with the module (Activity Tracker for Taskosphere) are never ticked on a licence.
    for module_id, flags in normalized.items():
        if flags:
            normalized[module_id] = list(flags) + [f for f in INCLUDED_PAGE_FLAGS.get(module_id, ())
                                                   if f not in flags and INCLUDED_PAGE_PARENTS.get(f, flags[0]) in flags]
    return normalized


def license_capped_admin_permissions(license_doc: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return tenant-admin permissions capped by the active license's module/page selections.

    Both module and page access come from the Platform Owner's explicit
    `modules` and `selected_features` selections. A purchased module alone
    never grants every page in that module. The same ceiling is applied to
    Manager/Staff accounts.

    The reset of legacy aliases below is intentional. Several existing UI/API
    paths predate MODULE_HIERARCHY and still inspect flags such as
    can_manage_invoices. Leaving the admin defaults intact would silently
    re-open pages that belong to a module not on the license at all.
    """
    if license_doc is None:
        admin_perms = dict(DEFAULT_ROLE_PERMISSIONS.get("admin", {}))
        admin_perms["can_access_whatsapp_hub"] = True
        return admin_perms

    permissions = dict(DEFAULT_ROLE_PERMISSIONS.get("admin", {}))
    licensed_modules = resolve_license_modules(license_doc)
    selected_features = normalize_license_selected_features(
        license_doc
    )

    # Start from the internal admin template, then hard-cap every commercial
    # operational page. This preserves tenant-admin control-plane privileges
    # while making the six licensed modules fail closed by default.
    for flag in COMMERCIAL_LEGACY_PAGE_FLAGS:
        permissions[flag] = False
    for module_id, module_def in MODULE_HIERARCHY.items():
        if module_id == "admin":
            continue
        module_flag = module_def.get("flag")
        if module_flag:
            permissions[module_flag] = False
        for page in module_def.get("pages", []) or []:
            flag = page.get("flag")
            if flag:
                permissions[flag] = False

    for module_id, module_def in MODULE_HIERARCHY.items():
        if module_id == "admin":
            continue
        module_allowed = module_id in licensed_modules
        module_flag = module_def.get("flag")
        if module_flag:
            permissions[module_flag] = module_allowed

        # The licensee admin is also capped by the Platform Owner page
        # selections. Manager/Staff permissions can only further reduce access.
        if module_allowed:
            # A purchased module is only the ceiling. The Platform Owner's
            # selected_features is the source of truth for which pages the
            # licensee administrator may see and access.
            selected = set(selected_features.get(module_id) or [])
        else:
            selected = set()
        if module_id == "aiweave":
            # The license's explicit AIWeave page grants access to the
            # licensee administrator. Staff/managers are capped by this
            # administrator grant and still need their own matrix permission.
            aiweave_enabled = bool(
                module_allowed and "can_view_aiweave" in selected
            )
            if module_flag:
                permissions[module_flag] = aiweave_enabled
            permissions["can_view_aiweave"] = aiweave_enabled
            continue

        for page in module_def.get("pages", []) or []:
            flag = page.get("flag")
            if flag:
                permissions[flag] = bool(module_allowed and flag in selected)

        # Legacy/action flags are derived from their visible parent page. They
        # are not separately selectable license pages, but existing API handlers
        # still consume them and user-level permissions may further restrict them.
        if module_id == "taskosphere":
            permissions["can_reset_client_passwords"] = bool(module_allowed and "can_view_client_portal" in selected)
            for flag in TASKOSPHERE_INCLUDED_PAGES:
                permissions[flag] = bool(module_allowed)
            permissions["can_view_audit_logs"] = bool(module_allowed and "can_view_audit_logs" in selected)
        elif module_id == "finix":
            permissions["can_manage_invoices"] = bool(module_allowed and "can_view_sale" in selected)
            permissions["can_manage_chart_of_accounts"] = bool(module_allowed and "can_view_chart_of_accounts" in selected)
            permissions["can_post_journal_entries"] = bool(module_allowed and ("can_view_journal_entries" in selected or "can_view_zero_touch_entries" in selected))
            permissions["can_match_bank"] = bool(module_allowed and "can_view_bank" in selected)
            for flag in ("can_view_depreciation", "can_view_tds_tcs", "can_view_financial_ratios", "can_view_comparative_report", "can_view_yearly_report", "can_view_opening_balances", "can_view_accounting_audit_trail", "can_view_bulk_import", "can_view_due_dates"):
                permissions[flag] = bool(module_allowed and "can_view_extended_accounts_reports" in selected)
            permissions["can_view_import_invoices"] = bool(module_allowed and "can_view_sale" in selected)
            permissions["can_view_finix_ai"] = bool(module_allowed and ("can_view_finix_dashboard" in selected or "can_view_extended_accounts_reports" in selected))
        elif module_id == "compliance":
            permissions["can_manage_compliance"] = bool(module_allowed and "can_view_compliance" in selected)
            permissions["can_manage_mis_report"] = bool(module_allowed and "can_view_mis_report" in selected)
            permissions["can_manage_salary_slips"] = bool(module_allowed and "can_view_salary_slips" in selected)
            permissions["can_manage_roc_sphere"] = bool(module_allowed and "can_view_roc_sphere" in selected)
        elif module_id == "records":
            # The license controls whether the Clients page is available. The
            # user's can_view_all_clients permission remains a separate data
            # visibility scope (all tenant clients vs assigned/created clients).
            clients_page_selected = bool(module_allowed and "can_view_clients_page" in selected)
            permissions["can_view_clients"] = clients_page_selected
            permissions["can_view_all_clients"] = clients_page_selected
            permissions["can_edit_clients"] = clients_page_selected
            permissions["can_approve_clients"] = bool(module_allowed and "can_view_client_approvals" in selected)
            permissions["can_edit_passwords"] = bool(module_allowed and "can_view_passwords" in selected)
            permissions["can_approve_whatsapp_wishes"] = bool(module_allowed and "can_view_records_dashboard" in selected and "can_approve_whatsapp_wishes" in selected)
            permissions["can_approve_email_wishes"] = bool(module_allowed and "can_view_records_dashboard" in selected and "can_approve_email_wishes" in selected)
            permissions["can_access_whatsapp_hub"] = bool(module_allowed and "can_view_records_dashboard" in selected and "can_access_whatsapp_hub" in selected)
            permissions["can_view_automation_approvals"] = bool(module_allowed and "can_view_records_dashboard" in selected and "can_view_automation_approvals" in selected)
        elif module_id == "proposals":
            permissions["can_create_quotations"] = bool(module_allowed and "can_view_quotations" in selected)
            permissions["can_manage_client_discussion"] = bool(module_allowed and "can_view_client_discussion" in selected)
        elif module_id == "people_matrix":
            permissions["can_view_people_matrix"] = bool(module_allowed and "can_view_people_matrix_dashboard" in selected)
            permissions["can_manage_leave"] = bool(module_allowed and "can_view_leave" in selected)
            permissions["can_manage_payroll"] = bool(module_allowed and "can_view_payroll" in selected)
            permissions["can_manage_hr"] = bool(module_allowed and "can_view_hr" in selected)
            permissions["can_manage_recruitment"] = bool(module_allowed and "can_view_recruitment" in selected)
            permissions["can_view_performance"] = bool(module_allowed and "can_view_performance" in selected)
            permissions["can_manage_performance"] = bool(module_allowed and "can_view_performance" in selected)

    return permissions


# Permissions that belong to the tenant's own Admin control plane (users,
# roles, settings, reports...). The commercial license caps operational
# modules/pages, never these. Formerly applied by admin_control_plane_compat,
# which swapped this module's function at runtime.
CONTROL_PLANE_FLAGS = frozenset({
    "can_access_admin",
    "can_view_user_page",
    "can_manage_users",
    "can_manage_permissions",
    "can_manage_settings",
    "can_view_master_data",
    "can_manage_master_data",
    "can_view_roles",
    "can_manage_roles",
    "can_view_backup_restore",
    "can_view_security_sessions",
    "can_view_staff_activity",
    "can_view_reports",
    "can_download_reports",
    "can_view_audit_logs",
    "can_view_selected_users_reports",
    "can_view_staff_rankings",
})


def get_all_admin_permissions(license_doc: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Tenant-admin permissions: the license-capped set, with the Admin control
    plane flags always restored to the admin role defaults."""
    result = dict(license_capped_admin_permissions(license_doc) or {})
    defaults = dict(DEFAULT_ROLE_PERMISSIONS.get("admin", {}) or {})
    for flag in CONTROL_PLANE_FLAGS:
        result[flag] = bool(defaults.get(flag, True))
    return result


def get_tenant_user_permissions(
    admin_user: Optional[User],
    license_doc: Dict[str, Any],
    role: str,
    existing_permissions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a tenant user's permissions from the licensee admin's effective access.

    Commercial tenant users may never exceed the tenant administrator. A newly
    created user inherits the admin's effective licensed module/page access;
    an existing user keeps their explicit grants but is capped to whatever the
    admin currently has. Admin/control-plane permissions are NOT copied.
    """
    base = dict(DEFAULT_ROLE_PERMISSIONS.get(str(role or "staff").lower(), DEFAULT_ROLE_PERMISSIONS["staff"]))
    current = dict(existing_permissions or {})
    if admin_user is not None:
        raw = getattr(admin_user, "permissions", {}) or {}
        admin_perms = raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
    else:
        # During authentication, derive the tenant-admin ceiling from the
        # active license's explicit module/page selections.
        admin_perms = get_all_admin_permissions(license_doc)
    # an administrator saved before a part of a page existed has it as the page itself
    for part, page_flag in INCLUDED_PAGE_PARENTS.items():
        if admin_perms.get(part) is None:
            admin_perms[part] = admin_perms.get(page_flag)

    licensed = resolve_license_modules(license_doc)
    has_existing = existing_permissions is not None
    matrix = dict(current.get("governance_matrix") or {}) if has_existing else {}
    admin_matrix = dict(admin_perms.get("governance_matrix") or {})

    for module_id, module_def in MODULE_HIERARCHY.items():
        if module_id == "admin":
            continue
        module_flag = module_def.get("flag")
        module_allowed = module_id in licensed
        if module_id == "aiweave":
            module_allowed = module_allowed and bool(admin_perms.get("can_access_aiweave", False))
        admin_module_on = bool(admin_perms.get(module_flag, False)) if module_flag else False
        user_module_on = bool(current.get(module_flag, False)) if has_existing and module_flag else admin_module_on
        effective_module_on = bool(module_allowed and admin_module_on and (user_module_on if has_existing else True))
        if module_flag:
            base[module_flag] = effective_module_on

        for page in module_def.get("pages", []) or []:
            flag = page.get("flag")
            if not flag:
                continue
            admin_page_on = bool(admin_perms.get(flag, False))
            # A new user starts without "default_off" pages (Activity Tracker, TM agent codes) until ticked.
            user_value = current.get(flag)
            if user_value is None and flag in INHERITED_PERMISSION_FLAGS:
                user_value = inherited_value(current, flag)  # never set: follows the page it was split from
            user_page_on = bool(user_value) if has_existing else (admin_page_on and not page.get("default_off"))
            base[flag] = bool(effective_module_on and admin_page_on and (user_page_on if has_existing else True))

            key = f"{module_id}.{flag}"
            if not base[flag]:
                matrix.pop(key, None)
            elif has_existing:
                existing_actions = current.get("governance_matrix", {}).get(key)
                admin_actions = admin_matrix.get(key)
                if isinstance(existing_actions, list) and isinstance(admin_actions, list):
                    matrix[key] = [a for a in existing_actions if a in admin_actions]
                elif isinstance(existing_actions, list):
                    matrix[key] = list(existing_actions)
                elif isinstance(admin_actions, list):
                    matrix[key] = list(admin_actions)
            elif isinstance(admin_matrix.get(key), list):
                matrix[key] = list(admin_matrix[key])

    # Legacy commercial flags are still consumed by older endpoints. They are
    # capped to the admin in exactly the same way as the canonical page flags.
    for flag in COMMERCIAL_LEGACY_PAGE_FLAGS:
        admin_on = bool(admin_perms.get(flag, False))
        user_on = bool(current.get(flag, False)) if has_existing else admin_on
        base[flag] = bool(admin_on and (user_on if has_existing else True))

    # Everything else the admin ticked (Universal Task Access, edit / delete / assign switches and so on) is not
    # a licence page: keep the stored choice. The licence is still checked where each page is opened.
    if has_existing:
        capped = {m.get("flag") for m in MODULE_HIERARCHY.values() if m is not MODULE_HIERARCHY.get("admin")}
        capped.update(p.get("flag") for key, m in MODULE_HIERARCHY.items() if key != "admin" for p in m.get("pages", []) or [])
        capped.update(COMMERCIAL_LEGACY_PAGE_FLAGS)
        for key, value in current.items():
            if key not in capped and key != "governance_matrix" and isinstance(value, (bool, list)):
                base[key] = value

    base["governance_matrix"] = matrix
    # People / scope lists are the licensee admin's own choices for this user (Cross Visibility, assigned clients,
    # password-vault departments), not licence pages: keep them instead of resetting them to the role default.
    if has_existing:
        for key in ADMIN_SET_LISTS:
            if isinstance(current.get(key), list):
                base[key] = [str(x) for x in current[key] if x]
        # "Whose data can they see and change?" (None / Self / Team / Full office) is a mapping, kept as chosen.
        scope = clean_data_scope(current.get("data_scope"))
        if scope:
            base["data_scope"] = scope
    return base



async def sync_user_to_licensee_admin(
    user: User,
    license_doc: Dict[str, Any],
) -> User:
    """Apply the current commercial license ceiling without overwriting
    explicit Licensee Admin Permission Matrix decisions."""
    if str(getattr(user, "role", "") or "").strip().lower() == "admin":
        return user

    raw_db = _raw_db()
    stored = await raw_db.users.find_one(
        {"id": str(user.id)},
        {
            "_id": 0,
            "permissions": 1,
            "permissions_inherited_from_licensee_admin": 1,
        },
    )

    stored_permissions = (stored or {}).get("permissions")
    if hasattr(stored_permissions, "model_dump"):
        stored_permissions = stored_permissions.model_dump()
    if not isinstance(stored_permissions, dict):
        stored_permissions = {}

    marker = (stored or {}).get("permissions_inherited_from_licensee_admin")
    has_explicit_matrix = bool(stored_permissions)

    # Once the licensee admin has explicitly written a Permission Matrix
    # payload, that payload is authoritative for Manager/Staff. Never replace it
    # with role defaults or license-wide grants on login.
    if has_explicit_matrix:
        effective = get_tenant_user_permissions(
            None,
            license_doc,
            str(getattr(user, "role", "staff") or "staff"),
            stored_permissions,
        )
        data = user.model_dump()
        data["permissions"] = effective
        data["permissions_inherited_from_licensee_admin"] = False
        data["licensed_modules"] = list(
            license_doc.get("modules") or license_doc.get("licensed_modules") or []
        )
        data["selected_features"] = normalize_license_selected_features(license_doc)
        return User.model_validate(data)

    # True legacy records with no stored permission map are initialized once
    # from the licensee administrator's effective licensed access.
    permissions = get_tenant_user_permissions(
        None,
        license_doc,
        str(getattr(user, "role", "staff") or "staff"),
        None,
    )
    data = user.model_dump()
    data["permissions"] = permissions
    data["permissions_inherited_from_licensee_admin"] = True
    data["licensed_modules"] = list(
        license_doc.get("modules") or license_doc.get("licensed_modules") or []
    )
    data["selected_features"] = normalize_license_selected_features(license_doc)
    await raw_db.users.update_one(
        {"id": str(user.id)},
        {"$set": {
            "permissions": permissions,
            "permissions_inherited_from_licensee_admin": True,
            "licensed_modules": data["licensed_modules"],
            "selected_features": data["selected_features"],
        }},
    )
    return User.model_validate(data)


async def ensure_licensee_admin(
    customer: Dict[str, Any],
    license_doc: Dict[str, Any],
    company: Dict[str, Any],
    password: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    raw_db = _raw_db()
    email = str(customer.get("email") or "").strip().lower()
    if not email:
        return None

    company_id = str(company.get("id") or customer.get("id") or "").strip()
    company_name = str(company.get("name") or customer.get("company_name") or "Licensed Company").strip()
    customer_id = str(customer.get("id") or license_doc.get("customer_id") or "").strip()
    license_id = str(license_doc.get("id") or "").strip()
    license_key = str(license_doc.get("license_key") or "").strip()
    licensee_uid = str(customer.get("licensee_uid") or license_doc.get("licensee_uid") or company.get("licensee_uid") or "").strip()
    if not licensee_uid:
        licensee_uid = await ensure_licensee_uid(raw_db, customer_id, customer)
    await ensure_identity_email_link(
        raw_db,
        email,
        licensee_uid,
        identity_type="licensee",
    )
    await raw_db.commercial_license_customers.update_one(
        {"id": customer_id},
        {"$set": {"licensee_uid": licensee_uid, "identity_type": "licensee"}},
    )
    license_uid = await ensure_license_uid(raw_db, licensee_uid, license_doc)
    licensed_modules = list(license_doc.get("modules") or license_doc.get("licensed_modules") or [])
    selected_features = normalize_license_selected_features(
        license_doc
    )
    admin_permissions = get_all_admin_permissions(license_doc)
    now_iso = datetime.now(timezone.utc).isoformat()

    existing_user = await raw_db.users.find_one(
        {
            "$or": [
                {"identity_org_uid": licensee_uid, "email_normalized": email},
                {"identity_org_uid": licensee_uid, "email": email},
                {"licensee_uid": licensee_uid, "email_normalized": email},
                {"licensee_uid": licensee_uid, "email": email},
                {"commercial_customer_id": customer_id, "email_normalized": email},
                {"commercial_customer_id": customer_id, "email": email},
            ],
            "status": {"$ne": "deleted"},
        }
    )

    # Never re-purpose an existing account merely because a commercial license
    # carries the same email address. This was a serious tenant-isolation edge
    # case: if a Platform Owner or another company's user used that email, the
    # old code silently moved that account into the new licensee tenant. It also
    # made the two identities share the same single-session key, so logging into
    # one could legitimately replace the other session.
    if existing_user:
        existing_company = str(existing_user.get("company_id") or "").strip()
        existing_customer = str(existing_user.get("commercial_customer_id") or "").strip()
        existing_is_owner = False
        try:
            existing_is_owner = is_platform_owner(existing_user)
        except Exception:
            existing_is_owner = False
        same_tenant = (
            not existing_is_owner
            and (
                (existing_company and existing_company == company_id)
                or (existing_customer and existing_customer == customer_id)
            )
        )
        if not same_tenant:
            raise HTTPException(
                status_code=409,
                detail=(
                    "The license administrator email already belongs to another account. "
                    "Use a unique administrator email for this licensed company."
                ),
            )

    existing_user_uid = await ensure_user_uid(
        raw_db,
        existing_user,
        organization_uid=licensee_uid,
        identity_type="licensee_admin",
    ) if existing_user else None

    update_fields = {
        "role": "admin",
        "company_id": company_id,
        "company_name": company_name,
        "commercial_customer_id": customer_id,
        "license_id": license_id,
        "license_key": license_key,
        "licensee_uid": licensee_uid,
        "identity_org_uid": licensee_uid,
        "identity_type": "licensee_admin",
        "email_normalized": email,
        "user_uid": existing_user_uid or None,
        "license_uid": license_uid,
        "licensed_modules": licensed_modules,
        "selected_features": selected_features,
        "permissions": admin_permissions,
    }

    if existing_user:
        # Preserve an already-established administrator login. If the existing
        # record is only the license-issued placeholder, keep it pending until
        # the licensee explicitly chooses credentials.
        if password and len(password) >= 6:
            update_fields["password"] = pwd_context.hash(password)
            update_fields["status"] = "active"
            update_fields["is_active"] = True
            update_fields["admin_credentials_pending"] = False
            update_fields["approved_by"] = "commercial-license"
            update_fields["approved_at"] = now_iso
        elif not existing_user.get("password"):
            update_fields["status"] = "pending_admin_setup"
            update_fields["is_active"] = False
            update_fields["admin_credentials_pending"] = True
        await raw_db.users.update_one({"_id": existing_user.get("_id")}, {"$set": update_fields})
        updated = await raw_db.users.find_one({"_id": existing_user.get("_id")}, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0})
        logger.info("Updated licensee admin %s for customer %s/license %s", email, customer_id, license_id)
        return updated

    # License issuance creates the tenant administrator identity, but it must
    # not silently create a usable login or assign a shared/default password.
    # The licensee will complete the credentials from the public license setup
    # screen through /create-admin.
    credentials_pending = not (password and len(password) >= 6)
    user_uid = await ensure_user_uid(
        raw_db,
        {"id": str(uuid.uuid4()), "email": email},
        organization_uid=licensee_uid,
        identity_type="licensee_admin",
    )
    user_doc = {
        "id": str(uuid.uuid4()),
        "user_uid": user_uid,
        "email": email,
        "full_name": customer.get("contact_name") or f"{company_name} Admin",
        "role": "admin",
        "password": pwd_context.hash(password) if password and len(password) >= 6 else None,
        "permissions": admin_permissions,
        "departments": [],
        "phone": customer.get("phone"),
        "is_active": not credentials_pending,
        "status": "pending_admin_setup" if credentials_pending else "active",
        "admin_credentials_pending": credentials_pending,
        "approved_by": "commercial-license" if not credentials_pending else None,
        "approved_at": now_iso if not credentials_pending else None,
        "created_at": now_iso,
        "company_id": company_id,
        "company_name": company_name,
        "commercial_customer_id": customer_id,
        "license_id": license_id,
        "license_key": license_key,
        "licensee_uid": licensee_uid,
        "identity_org_uid": licensee_uid,
        "identity_type": "licensee_admin",
        "email_normalized": email,
        "license_uid": license_uid,
        "licensed_modules": licensed_modules,
        "selected_features": selected_features,
        "permissions_inherited_from_licensee_admin": True,
    }
    try:
        await raw_db.users.insert_one(user_doc)
        logger.info("Created licensee admin %s for customer %s/license %s", email, customer_id, license_id)
        return {k: v for k, v in user_doc.items() if k not in {"password", "_id"}}
    except Exception as exc:
        logger.warning("Failed to insert licensee admin %s: %s", email, exc)
        return None


async def sync_all_licensee_admins() -> int:
    """Repair/synchronize every commercial license contact to its active license."""
    raw_db = _raw_db()
    count = 0
    try:
        customers = await raw_db.commercial_license_customers.find({}, {"_id": 0}).to_list(500)
        for customer in customers:
            customer_id = str(customer.get("id") or "").strip()
            email = str(customer.get("email") or "").strip()
            if not customer_id or not email:
                continue
            license_doc = await raw_db.commercial_licenses.find_one(
                {"customer_id": customer_id, "status": "active"},
                {"_id": 0},
                sort=[("issued_at", -1)],
            )
            if not license_doc:
                continue
            expires_at = license_doc.get("expires_at")
            if expires_at:
                try:
                    expiry = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
                    if expiry.tzinfo is None:
                        expiry = expiry.replace(tzinfo=timezone.utc)
                    if expiry <= datetime.now(timezone.utc):
                        continue
                except Exception:
                    continue

            company = await raw_db.companies.find_one(
                {"$or": [{"commercial_customer_id": customer_id}, {"id": customer_id}]},
                {"_id": 0},
            )
            if not company:
                company = {"id": customer_id, "name": customer.get("company_name") or "Licensed Company", "commercial_customer_id": customer_id, "source": "commercial-license"}

            if await ensure_licensee_admin(customer, license_doc, company):
                count += 1
    except Exception as exc:
        logger.warning("sync_all_licensee_admins encountered an issue: %s", exc)
    return count
