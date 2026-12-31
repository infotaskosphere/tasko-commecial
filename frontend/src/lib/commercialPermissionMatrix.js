/**
 * Commercial permission matrix — single frontend authority for module/page visibility.
 */

export const PLATFORM_OWNER_EMAIL = import.meta.env?.VITE_PLATFORM_OWNER_EMAIL || "info.taskosphere@gmail.com";

const getPlatformOwnerEmails = () => {
  const configured = [
    import.meta.env?.VITE_PLATFORM_OWNER_EMAIL,
    import.meta.env?.VITE_PLATFORM_OWNER_EMAILS,
  ].filter(Boolean).join(",");
  const base = new Set([
    PLATFORM_OWNER_EMAIL.toLowerCase(),
    "info.taskosphere@gmail.com",
    "infotaskosphere@gmail.com",
    "admin@taskosphere.com",
  ]);
  if (configured) {
    configured.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean).forEach((e) => base.add(e));
  }
  return base;
};

export const MODULES = Object.freeze({
  core: { flag: null, aliases: ["core", "admin"], landing: "/users" },
  taskosphere: { flag: "can_access_taskosphere", aliases: ["taskosphere", "tasks"], landing: "/dashboard" },
  finix: { flag: "can_access_finix", aliases: ["finix", "invoicing", "accounting"], landing: "/finix-dashboard" },
  compliance: { flag: "can_access_compliance", aliases: ["compliance"], landing: "/compliance-dashboard" },
  records: { flag: "can_access_records", aliases: ["records"], landing: "/records-dashboard" },
  proposals: { flag: "can_access_proposals", aliases: ["proposals", "client_proposals", "leadsense"], landing: "/client-proposals-dashboard" },
  people_matrix: { flag: "can_access_people_matrix", aliases: ["people_matrix", "hrms", "peoplematrix"], landing: "/people-matrix" },
  aiweave: { flag: "can_access_aiweave", aliases: ["aiweave", "ai-weave"], landing: "/aiweave" },
  engagex: { flag: "can_access_engagex", aliases: ["engagex", "engage_x", "engage-x"], landing: "/engagex" },
  meetrix: { flag: "can_access_meetrix", aliases: ["meetrix"], landing: "/meetrix" },
});

export const COMMERCIAL_ADMIN_GLOBAL_PATHS = Object.freeze([
  "/admin-dashboard","/settings/backup","/permission-matrix","/master-data","/roles","/admin/users","/contact-details","/departments","/settings","/settings/general","/settings/email","/settings/whatsapp",
]);
export const COMMERCIAL_ADMIN_LINKED_PAGES = Object.freeze({
  "/activity-tracker": { module: "taskosphere", flags: ["can_view_staff_activity", "can_view_reports"] },
  "/staff-activity": { module: "taskosphere", flag: "can_view_staff_activity" },
  "/reports": { module: "taskosphere", flag: "can_view_reports" },
  "/task-audit": { module: "taskosphere", flag: "can_view_audit_logs" },
  "/whatsapp-hub": { module: "records", flag: "can_access_whatsapp_hub" },
  "/automation/approvals": { module: "records", flag: "can_view_automation_approvals" },
});
export const PAGE_MATRIX = Object.freeze([
  ["core", "can_view_user_page", "/users"],
  ["core", "can_view_departments", "/departments"], ["core", "can_view_business_partners", "/admin/business-partners"], ["core", "can_view_contact_details", "/contact-details"],
  ["core", "can_manage_settings", "/settings"],
  ["core", "can_view_security_sessions", "/security/sessions"],
  ["taskosphere", "can_view_dashboard", "/dashboard"], ["taskosphere", "can_view_tasks", "/tasks"], ["taskosphere", "can_view_todo_dashboard", "/todos"], ["taskosphere", "can_view_attendance", "/attendance"], ["taskosphere", "can_view_reminders", "/reminders"], ["taskosphere", "can_view_action_center", "/action-center"], ["taskosphere", "can_view_client_visits", "/visits"], ["taskosphere", "can_view_client_portal", "/client-portal-manager"], ["taskosphere", "can_reset_client_passwords", "/client-portal-manager/password"], ["taskosphere", "can_reset_client_passwords", "/client-portal-manager/reset"],
  ["taskosphere", "can_view_staff_activity", "/staff-activity"], ["taskosphere", "can_view_staff_activity", "/activity-tracker"], ["taskosphere", "can_view_reports", "/activity-tracker"], ["taskosphere", "can_view_reports", "/reports"], ["taskosphere", "can_view_reports", "/reports/efficiency"], ["taskosphere", "can_view_reports", "/reports/performance-rankings"], ["taskosphere", "can_download_reports", "/reports/export"], ["taskosphere", "can_view_audit_logs", "/task-audit"], ["taskosphere", "can_view_audit_logs", "/audit-logs"],
  ["finix", "can_view_finix_dashboard", "/finix-dashboard"],
  ["finix", "can_view_extended_accounts_reports", "/reports/day-book"],
  ["finix", "can_view_accounting_reports", "/reports/journal-register"],
  ["finix", "can_view_extended_accounts_reports", "/reports/cash-bank-book"],
  ["finix", "can_view_extended_accounts_reports", "/reports/cash-flow"],
  ["finix", "can_view_extended_accounts_reports", "/reports/outstanding"],
  ["finix", "can_view_extended_accounts_reports", "/reports/financial-ratios"],
  ["finix", "can_view_extended_accounts_reports", "/reports/comparative"],
  ["finix", "can_view_extended_accounts_reports", "/reports/yearly"],
  ["finix", "can_view_accounting_reports", "/reports/trial-balance"],
  ["finix", "can_view_accounting_reports", "/reports/profit-loss"],
  ["finix", "can_view_accounting_reports", "/reports/balance-sheet"],
  ["finix", "can_view_accounting_reports", "/reports/mis-compliance"],
  ["finix", "can_view_accounting_reports", "/reports/parties"],
  ["finix", "can_view_accounting_reports", "/reports/party-ledger"],
  ["finix", "can_view_accounting_reports", "/reports/validation-engine"],
  ["finix", "can_view_accounting_reports", "/reports/ledger-by-code"],
  ["finix", "can_view_accounting_reports", "/reports/finix-dashboard"], ["finix", "can_view_accounting_reports", "/accounting-reports"], ["finix", "can_view_zero_touch_entries", "/zero-touch-entry"], ["finix", "can_view_gst_portal_sync", "/gst-portal-sync"], ["finix", "can_view_accounting_integrity", "/accounting-integrity"], ["finix", "can_view_tax_rules", "/tax-rules"], ["finix", "can_view_accounting_books", "/accounting-books"], ["finix", "can_view_extended_accounts_reports", "/day-book"], ["finix", "can_view_extended_accounts_reports", "/cash-bank-book"], ["finix", "can_view_extended_accounts_reports", "/cash-flow"], ["finix", "can_view_extended_accounts_reports", "/outstanding-report"],  ["finix", "can_view_extended_accounts_reports", "/depreciation"], ["finix", "can_view_extended_accounts_reports", "/tds-tcs"], ["finix", "can_view_extended_accounts_reports", "/financial-ratios"], ["finix", "can_view_extended_accounts_reports", "/comparative-report"], ["finix", "can_view_extended_accounts_reports", "/yearly-report"], ["finix", "can_view_extended_accounts_reports", "/opening-balances"], ["finix", "can_view_extended_accounts_reports", "/accounting-audit-trail"], ["finix", "can_view_sale", "/bulk-import"], ["finix", "can_view_extended_accounts_reports", "/due-dates"], ["finix", "can_view_sale", "/import-invoices"], ["finix", "can_view_sale", "/invoicing"], ["finix", "can_view_purchase", "/purchase"], ["finix", "can_view_bank", "/bank-accounts"], ["finix", "can_view_chart_of_accounts", "/chart-of-accounts"], ["finix", "can_manage_chart_of_accounts", "/chart-of-accounts/manage"], ["finix", "can_view_journal_entries", "/journal-entries"], ["finix", "can_post_journal_entries", "/journal-entries/post"], ["finix", "can_view_bank", "/bank-reconciliation"],
  ["compliance", "can_view_compliance_dashboard", "/compliance-dashboard"], ["compliance", "can_view_compliance", "/compliance"], ["compliance", "can_manage_compliance", "/compliance/manage"], ["compliance", "can_view_gst_reconciliation", "/gst-reconciliation"], ["compliance", "can_view_gst_reconciliation", "/gst-sphere"], ["compliance", "can_view_trademark_sphere", "/trademark-sphere"], ["compliance", "can_view_mis_report", "/mis-report"], ["compliance", "can_manage_mis_report", "/mis-report/manage"], ["compliance", "can_view_salary_slips", "/salary-slips"], ["compliance", "can_manage_salary_slips", "/salary-slips/manage"], ["compliance", "can_view_roc_sphere", "/roc-sphere"], ["compliance", "can_view_lexdraft", "/lexdraft"], ["compliance", "can_view_docmatic", "/docmatic"], ["compliance", "can_view_databridge", "/databridge"], ["compliance", "can_manage_roc_sphere", "/roc-sphere/manage"],
  ["records", "can_view_records_dashboard", "/records-dashboard"], ["records", "can_view_all_dsc", "/dsc"], ["records", "can_view_documents", "/documents"], ["records", "can_view_documents_depot", "/documents-depot"], ["records", "can_view_passwords", "/passwords"], ["records", "can_edit_passwords", "/passwords/manage"], ["records", "can_view_clients_page", "/clients"], ["records", "can_view_client_approvals", "/client-approvals"], ["records", "can_edit_clients", "/clients/manage"], ["records", "can_approve_clients", "/clients/approve"], ["records", "can_approve_whatsapp_wishes", "/automation/whatsapp"], ["records", "can_approve_email_wishes", "/automation/email"], ["records", "can_access_whatsapp_hub", "/whatsapp-hub"], ["records", "can_view_automation_approvals", "/automation/approvals"],
  ["proposals", "can_view_proposals_dashboard", "/client-proposals-dashboard"], ["proposals", "can_view_all_leads", "/leads"], ["proposals", "can_view_quotations", "/quotations"], ["proposals", "can_view_document_checklist", "/document-checklist"], ["proposals", "can_view_client_discussion", "/client-discussion"], ["proposals", "can_manage_client_discussion", "/client-discussion/manage"],
  ["aiweave", "can_view_aiweave", "/aiweave"],
  ["engagex", "can_view_engagex_dashboard", "/engagex"], ["engagex", "can_view_engagex_whatsapp", "/engagex/whatsapp"], ["engagex", "can_view_chatpilot", "/engagex/chatpilot"], ["engagex", "can_view_workbox", "/engagex/workbox"], ["engagex", "can_view_engagex_mailmaster", "/engagex/mailmaster"],
  ["meetrix", "can_view_meetrix", "/meetrix"], ["meetrix", "can_view_meetrix_studio", "/meetrix/studio"], ["meetrix", "can_view_meetrix_meetings", "/meetrix/meetings"], ["meetrix", "can_view_meetrix_history", "/meetrix/history"], ["meetrix", "can_view_meetrix_dictation", "/meetrix/dictation"], ["meetrix", "can_view_meetrix_ask", "/meetrix/ask"], ["meetrix", "can_view_meetrix_learning", "/meetrix/learning"], ["meetrix", "can_view_meetrix_settings", "/meetrix/settings"],
  ["people_matrix", "can_view_people_matrix_dashboard", "/people-matrix"], ["people_matrix", "can_view_leave", "/leave"], ["people_matrix", "can_manage_leave", "/leave/manage"], ["people_matrix", "can_view_payroll", "/payroll"], ["people_matrix", "can_manage_payroll", "/payroll/manage"], ["people_matrix", "can_view_hr", "/hr"], ["people_matrix", "can_manage_hr", "/hr/manage"], ["people_matrix", "can_view_recruitment", "/recruitment"], ["people_matrix", "can_manage_recruitment", "/recruitment/manage"], ["people_matrix", "can_view_performance", "/performance"], ["people_matrix", "can_manage_performance", "/performance/manage"],
]);

const normalize = (value) => String(value || "").trim().toLowerCase().replace(/-/g, "_").replace(/\s+/g, "_");

export function isPlatformOwner(user) {
  if (!user) return false;

  // Explicit Platform Owner identity is authoritative. The email-link
  // boundary prevents that email from being attached to a commercial L-* identity.
  const identityType = String(user.identity_type || "").trim().toLowerCase();

  if (
    user.is_platform_owner === true ||
    user.isPlatformOwner === true ||
    identityType.startsWith("platform_owner")
  ) return true;
  const role = String(user.role?.value || user.role || "").trim().toLowerCase();
  if (role === "platform_owner" || role === "superadmin" || role === "saas_admin") return true;

  const platformOwnerUid = String(user.platform_owner_uid || "").trim().toUpperCase();
  const userUid = String(user.user_uid || "").trim().toUpperCase();
  if (platformOwnerUid.startsWith("PO-") || userUid.startsWith("PO-")) return true;

  const email = String(user.email || "").trim().toLowerCase();
  const ownerEmails = getPlatformOwnerEmails();
  if (email && ownerEmails.has(email)) return true;

  if (
    identityType.startsWith("licensee") ||
    identityType === "commercial" ||
    user.licensee_uid ||
    user.commercial_customer_id ||
    user.license_id
  ) return false;

  const id = String(user.id || "").trim();
  const companyId = String(user.company_id || user.company?.id || "").trim().toLowerCase();
  return ownerEmails.has(email) || id === "usr-admin-01" || id === "saas-bootstrap-admin" || companyId === "platform-owner-48fe785fdd75127f" || companyId.startsWith("platform-owner-");
}

export function normalizeModules(user) {
  const sources = [user?.licensed_modules, user?.modules, user?.company?.licensed_modules, user?.company?.modules, user?.license?.modules, user?.subscription?.modules];
  const raw = sources.find((value) => Array.isArray(value) && value.length > 0) || []; const result = new Set();
  for (const value of raw) { const key = normalize(value); for (const [moduleId, def] of Object.entries(MODULES)) if (def.aliases.includes(key) || key === moduleId) result.add(moduleId); }
  return result;
}

export const INHERITED_PERMISSION_FLAGS = Object.freeze({ can_view_documents_depot: "can_view_documents", can_view_document_checklist: "can_view_quotations", can_view_roc_pvt: "can_view_roc_sphere", can_view_roc_s8: "can_view_roc_sphere", can_view_roc_llp: "can_view_roc_sphere", can_view_lexdraft: "can_view_roc_sphere", can_view_docmatic: "can_view_roc_sphere", can_view_databridge: "can_view_compliance", can_view_chatpilot: "can_view_engagex_whatsapp", can_view_workbox: "can_view_chatpilot", can_view_tax_rules: "can_view_accounting_reports", can_view_accounting_books: "can_view_extended_accounts_reports", can_view_meetrix_studio: "can_view_meetrix", can_view_meetrix_meetings: "can_view_meetrix", can_view_meetrix_history: "can_view_meetrix", can_view_meetrix_dictation: "can_view_meetrix", can_view_meetrix_ask: "can_view_meetrix", can_view_meetrix_learning: "can_view_meetrix", can_view_meetrix_settings: "can_view_meetrix" });
/** What a flag is worth: its own value, or that of the page it follows (WorkBox → ChatPilot → WhatsApp Hub). */
export function inheritedValue(permissions, flag) {
  let at = flag;
  while ((permissions?.[at] === undefined || permissions?.[at] === null) && INHERITED_PERMISSION_FLAGS[at]) at = INHERITED_PERMISSION_FLAGS[at];
  return permissions?.[at];
}

const DASHBOARD_FLAG_BY_MODULE = Object.freeze({ core: "can_access_admin", taskosphere: "can_view_dashboard", finix: "can_view_finix_dashboard", compliance: "can_view_compliance_dashboard", records: "can_view_records_dashboard", proposals: "can_view_proposals_dashboard", people_matrix: "can_view_people_matrix_dashboard", engagex: "can_view_engagex_dashboard", meetrix: "can_view_meetrix" });
const ALL_PAGE_FLAGS_BY_MODULE = Object.freeze({
  core: ["can_view_user_page", "can_view_departments", "can_view_business_partners", "can_view_contact_details", "can_manage_settings", "can_view_security_sessions", "can_view_master_data", "can_view_roles", "can_manage_permissions", "can_manage_master_data", "can_manage_roles"],
  taskosphere: ["can_view_dashboard","can_view_tasks","can_view_todo_dashboard","can_view_attendance","can_view_reminders","can_view_action_center","can_view_client_visits","can_view_client_portal"],
  finix: ["can_view_finix_dashboard","can_view_sale","can_view_purchase","can_view_bank","can_view_journal_entries","can_view_zero_touch_entries","can_view_accounting_reports","can_view_tax_rules","can_view_extended_accounts_reports","can_view_accounting_books","can_view_gst_portal_sync","can_view_accounting_integrity","can_view_chart_of_accounts"],
  compliance: ["can_view_compliance_dashboard","can_view_compliance","can_view_databridge","can_view_gst_reconciliation","can_view_trademark_sphere","can_view_roc_sphere","can_view_lexdraft","can_view_docmatic","can_view_mis_report","can_view_salary_slips"],
  records: ["can_view_records_dashboard","can_view_all_dsc","can_view_documents","can_view_documents_depot","can_view_clients_page","can_view_passwords","can_view_client_approvals"],
  proposals: ["can_view_proposals_dashboard","can_view_all_leads","can_view_quotations","can_view_document_checklist","can_view_client_discussion"],
  people_matrix: ["can_view_people_matrix_dashboard","can_view_leave","can_view_payroll","can_view_hr","can_view_recruitment"],
  aiweave: ["can_view_aiweave"],
  engagex: ["can_view_engagex_dashboard", "can_view_engagex_whatsapp", "can_view_chatpilot", "can_view_workbox", "can_view_engagex_mailmaster"],
  meetrix: ["can_view_meetrix", "can_view_meetrix_studio", "can_view_meetrix_meetings", "can_view_meetrix_history", "can_view_meetrix_dictation", "can_view_meetrix_ask", "can_view_meetrix_learning", "can_view_meetrix_settings"],
});

const LEGACY_PAGE_SELECTION_ALIASES = Object.freeze({
  taskosphere: { can_reset_client_passwords: ["can_view_client_portal"] },
  finix: {
    can_view_accounting_reports: ["can_view_finix_dashboard"],
    can_view_depreciation: ["can_view_extended_accounts_reports"],
    can_view_tds_tcs: ["can_view_extended_accounts_reports"],
    can_view_financial_ratios: ["can_view_extended_accounts_reports"],
    can_view_comparative_report: ["can_view_extended_accounts_reports"],
    can_view_yearly_report: ["can_view_extended_accounts_reports"],
    can_view_opening_balances: ["can_view_extended_accounts_reports"],
    can_view_accounting_audit_trail: ["can_view_extended_accounts_reports"],
    can_view_bulk_import: ["can_view_extended_accounts_reports"],
    can_view_due_dates: ["can_view_extended_accounts_reports"],
    can_view_import_invoices: ["can_view_sale"],
    can_manage_chart_of_accounts: ["can_view_chart_of_accounts"],
    can_post_journal_entries: ["can_view_journal_entries"],
    can_match_bank: ["can_view_bank"],
    can_view_finix_ai: ["can_view_finix_dashboard"],
  },
  compliance: { can_view_compliance: ["can_view_compliance_dashboard"], can_manage_compliance: ["can_view_compliance"], can_manage_mis_report: ["can_view_mis_report"], can_manage_salary_slips: ["can_view_salary_slips"], can_manage_roc_sphere: ["can_view_roc_sphere"] },
  records: { can_view_documents: ["can_view_records_dashboard"], can_view_clients: ["can_view_all_clients"], can_approve_clients: ["can_view_client_approvals"], can_edit_clients: ["can_view_all_clients"], can_edit_passwords: ["can_view_passwords"], can_access_whatsapp_hub: ["can_view_records_dashboard"], can_view_automation_approvals: ["can_view_records_dashboard"], can_approve_whatsapp_wishes: ["can_view_records_dashboard"], can_approve_email_wishes: ["can_view_records_dashboard"] },
  proposals: { can_view_all_leads: ["can_view_proposals_dashboard"], can_create_quotations: ["can_view_quotations"], can_manage_client_discussion: ["can_view_client_discussion"] },
  people_matrix: { can_view_people_matrix: ["can_view_people_matrix_dashboard"], can_manage_leave: ["can_view_leave"], can_manage_payroll: ["can_view_payroll"], can_manage_hr: ["can_view_hr"], can_manage_recruitment: ["can_view_recruitment"], can_view_performance: ["can_view_people_matrix_dashboard"], can_manage_performance: ["can_view_people_matrix_dashboard"] },
});

export function normalizedSelectedFeatures(user) {
  // MODULE ISOLATION RULE (identical for every module):
  //  * a module that is not on the license grants nothing, even if a stale entry
  //    for it is still present in selected_features;
  //  * when explicit selected_features are present, the listed pages are the
  //    complete source of truth for that module. Missing module entries grant
  //    nothing, not full-module access;
  //  * when selected_features is completely absent, retain legacy module-only
  //    compatibility and allow all pages of each licensed module.
  const licensed = normalizeModules(user);
  const raw = user?.selected_features || user?.company?.selected_features || user?.license?.selected_features;
  const source = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  const hasExplicitSelections = Object.keys(source).length > 0;
  const result = {};

  for (const [moduleKey, flags] of Object.entries(source)) {
    const normalizedModule = normalize(moduleKey);
    const moduleId = Object.entries(MODULES).find(([id, def]) => id === normalizedModule || def.aliases.includes(normalizedModule))?.[0] || normalizedModule;
    if (licensed.size > 0 && !licensed.has(moduleId)) continue;

    const list = Array.isArray(flags) ? flags.map((flag) => normalize(flag)) : [];
    const hasAll = list.some((flag) => ["all", "*", "all_features", "full", "complete"].includes(flag));
    // The backend normalizes historical selected_features according to the
    // saved page_catalog_version. Do not re-expand legacy aliases here: doing
    // so would make a new, independently selected page implicitly grant its
    // dashboard or another page sharing the old flag.
    const effectiveFlags = new Set(
      hasAll
        ? (ALL_PAGE_FLAGS_BY_MODULE[moduleId] || [])
        : list.map((flag) => String(flag).trim())
    );
    // Do NOT derive a dashboard/report entitlement from another selected page.
    // The Platform Owner must explicitly select the dashboard/report page too.
    result[moduleId] = effectiveFlags;
  }

  // Licensed modules without an explicit Platform Owner page selection
  // receive NO page access. A module purchase or legacy missing field can never
  // silently reopen the complete module.
  for (const moduleId of licensed) {
    if (result[moduleId]) continue;
    result[moduleId] = new Set();
  }

  return result;
}

export function isCommercialTenant(user) { return Boolean(user) && !isPlatformOwner(user) && Boolean(user.company_id || user.license_id || user.commercial_customer_id || (Array.isArray(user.licensed_modules) && user.licensed_modules.length > 0) || user.company?.commercial_customer_id || user.company?.license_id); }

// The Admin menu, page by page. Used only for an Admin whose role the Super Admin has limited.
const LIMITED_ADMIN_PATHS = Object.freeze({
  "/admin-dashboard": "can_view_admin_dashboard", "/permission-matrix": "can_manage_permissions", "/roles": "can_manage_permissions",
  "/master-data": "can_view_master_data", "/admin/users": "can_view_user_page",
});

/** An Admin whose role the Super Admin has limited (the server says so on every request, backend/admin_role.py). */
export const isLimitedAdmin = (user) => user?.admin_limited === true;

function isAdminRole(user) {
  // a limited Admin is checked page by page, exactly like a Manager
  if (isLimitedAdmin(user)) return false;
  const rawRole = user?.role?.value ?? user?.role?.name ?? user?.role;
  const role = String(rawRole || "").trim().toLowerCase().replaceAll("-", "_").replaceAll(" ", "_");
  return ["admin", "licensee_admin", "tenant_admin"].includes(role) ||
    role.endsWith(".admin") ||
    String(user?.identity_type || "").trim().toLowerCase() === "licensee_admin";
}

export function moduleForPath(pathname) { const path = String(pathname || "").split("?", 1)[0]; const match = PAGE_MATRIX.filter(([, , prefix]) => path === prefix || path.startsWith(`${prefix}/`)).sort((a, b) => b[2].length - a[2].length)[0]; return match?.[0] || null; }
export function pageFlagForPath(pathname) { const path = String(pathname || "").split("?", 1)[0]; const match = PAGE_MATRIX.filter(([, , prefix]) => path === prefix || path.startsWith(`${prefix}/`)).sort((a, b) => b[2].length - a[2].length)[0]; return match?.[1] || null; }

export function hasModuleAccess(user, moduleId) {
  if (!user) return false;
  if (isPlatformOwner(user)) return true;
  if (moduleId === "core") return isCommercialTenant(user);
  if (moduleId === "aiweave") {
    const modules = normalizeModules(user);
    if (modules.size > 0 && !modules.has("aiweave")) return false;
    const selected = normalizedSelectedFeatures(user).aiweave || new Set();
    if (!selected.has("can_view_aiweave")) return false;
    return isAdminRole(user) || user.permissions?.can_access_aiweave === true;
  }
  if (!MODULES[moduleId]) return false;
  const modules = normalizeModules(user);
  // Commercial license is the hard ceiling: unlicensed modules cannot be accessed by anyone in the company
  if (modules.size > 0 && !modules.has(moduleId)) return false;
  // Licensee administrator module visibility is also controlled by the
  // Platform Owner's explicit page selection.
  if (isAdminRole(user)) {
    return (normalizedSelectedFeatures(user)[moduleId] || new Set()).size > 0;
  };

  // Non-admin licensee users (manager/staff) are governed by the
  // licensee-admin Permission Matrix. The commercial license is only the
  // maximum ceiling; it must never become an implicit grant.
  const def = MODULES[moduleId];
  if (def?.flag) {
    // Access is fail-closed when the module flag is absent. This is important
    // after a Permission Matrix change: an unselected module must disappear
    // immediately rather than falling back to the company's licensed modules.
    return user.permissions?.[def.flag] === true;
  }

  // Fallback only for legacy module definitions without a canonical module
  // access flag: an explicitly granted page is enough to expose the module.
  const allFlags = ALL_PAGE_FLAGS_BY_MODULE[moduleId] || [];
  return allFlags.some((flag) => user.permissions?.[flag] === true);
}

// Taskosphere → Activity Tracker (Team Activity + Reports, with report downloads) comes with every Taskosphere
// licence — not a page the Platform Owner ticks (mirrors backend TASKOSPHERE_INCLUDED_PAGES).
export const TASKOSPHERE_INCLUDED_PAGES = Object.freeze(["can_view_staff_activity", "can_view_reports", "can_download_reports"]);
// Pages opened by any one of several permissions.
const ANY_OF_PATH_FLAGS = Object.freeze({ "/activity-tracker": ["can_view_staff_activity", "can_view_reports"] });

export function hasPageLicense(user, pageFlag, moduleId = null) {
  if (!user || !pageFlag) return false;
  if (isPlatformOwner(user)) return true;
  // A page that comes with another page is licensed with it (Meetrix's pages, Tax Rules, Books & Vouchers).
  if (pageFlag.startsWith("can_view_meetrix_")) return hasPageLicense(user, "can_view_meetrix", "meetrix");
  if (pageFlag === "can_view_tax_rules") return hasPageLicense(user, "can_view_accounting_reports", "finix");
  if (pageFlag === "can_view_accounting_books") return hasPageLicense(user, "can_view_extended_accounts_reports", "finix");
  // LexDraft and DocMatic come with ROC Sphere: they are never chosen on a licence by themselves.
  if (pageFlag === "can_view_lexdraft" || pageFlag === "can_view_docmatic") return hasPageLicense(user, "can_view_roc_sphere", "compliance");
  // Likewise Databridge with the Compliance Tracker, and ChatPilot and WorkBox with the WhatsApp Hub.
  if (pageFlag === "can_view_databridge") return hasPageLicense(user, "can_view_compliance", "compliance");
  if (pageFlag === "can_view_chatpilot" || pageFlag === "can_view_workbox") return hasPageLicense(user, "can_view_engagex_whatsapp", "engagex");
  if (pageFlag === "can_access_aiweave") {
    return hasModuleAccess(user, "aiweave");
  }
  if (pageFlag === "can_view_aiweave") {
    const modules = normalizeModules(user);
    if (modules.size > 0 && !modules.has("aiweave")) return false;
    const selected = normalizedSelectedFeatures(user).aiweave || new Set();
    if (!selected.has("can_view_aiweave")) return false;
    return isAdminRole(user) || (
      user.permissions?.can_access_aiweave === true &&
      user.permissions?.can_view_aiweave === true
    );
  }
  const module = moduleId || Object.entries(MODULES).find(([id, def]) => {
    return ALL_PAGE_FLAGS_BY_MODULE[id]?.includes(pageFlag);
  })?.[0] || Object.entries(MODULES).find(([id]) => normalizedSelectedFeatures(user)[id]?.has(pageFlag))?.[0];

  if (!module) return false;

  // Core is non-billable and available to every authenticated commercial tenant.
  if (module === "core") {
    return true;
  }

  // Hard ceiling: company must have the module on the commercial license
  const modules = normalizeModules(user);
  if (modules.size > 0 && !modules.has(module)) return false;

  if (module === "taskosphere" && TASKOSPHERE_INCLUDED_PAGES.includes(pageFlag)) {
    return modules.size > 0 ? modules.has("taskosphere") : (normalizedSelectedFeatures(user).taskosphere?.size || 0) > 0;
  }

  // Page access is still governed by the Platform Owner's explicit
  // selected_features grant. A licensed module alone is never sufficient.
  const selected = normalizedSelectedFeatures(user)[module] || new Set();
  return selected.has(pageFlag);
}

export function hasEffectivePermission(user, permission) {
  // Licensee Admin owns the tenant control plane. Admin/Settings navigation and
  // control-plane permissions stay available even when the customer purchased
  // only one operational module. Purchased operational modules remain the hard
  // ceiling for business-module routes and APIs.
  if (user && !isPlatformOwner(user) && isAdminRole(user) && user.company_id) {
    const adminControlPlanePermissions = new Set([
      "can_access_admin",
      "can_view_user_page",
      "can_manage_permissions",
      "can_manage_settings",
      "can_view_master_data",
      "can_manage_master_data",
      "can_view_roles",
      "can_manage_roles",
      "can_view_backup_restore",
    ]);
    if (adminControlPlanePermissions.has(permission)) return true;
  }
  if (!user || !permission) return false;
  if (isPlatformOwner(user)) return true;
  if (permission === "can_access_aiweave") {
    return hasModuleAccess(user, "aiweave");
  }
  if (permission === "can_view_aiweave") {
    return hasPageLicense(user, "can_view_aiweave", "aiweave");
  }
  if (!isCommercialTenant(user)) {
    if (typeof user.permissions?.[permission] === "boolean") return user.permissions[permission];
    const followed = inheritedValue(user.permissions, permission);
    if (typeof followed === "boolean") return followed;
    return isAdminRole(user);
  }
  const moduleEntry = Object.entries(MODULES).find(([, def]) => def.flag === permission);
  if (moduleEntry) return hasModuleAccess(user, moduleEntry[0]);
  const pageEntry = PAGE_MATRIX.find(([, flag]) => flag === permission);
  if (pageEntry) {
    const [moduleId] = pageEntry;
    if (moduleId === "core") {
      if (permission === "can_view_security_sessions") return isCommercialTenant(user);
      if (isAdminRole(user)) return true;
      return Boolean(user.permissions?.[permission]);
    }
    if (!hasPageLicense(user, permission, moduleId)) return false;
    // Commercial licensee admins are governed by the active commercial
    // module + selected-page ceiling. Platform Owner is handled above.
    if (isAdminRole(user)) {
      // Tenant-admin access is also capped by the Platform Owner's explicit
      // selected page entitlements. Never trust stale stored permissions to
      // reopen a page that is not present in the active license selection.
      return hasPageLicense(user, permission, moduleId);
    }
    // For non-admin (manager, staff): verify parent module is accessible
    const modDef = MODULES[moduleId];
    if (modDef?.flag && user.permissions?.[modDef.flag] === false) return false;
    if (!hasModuleAccess(user, moduleId)) return false;

    // A page split out of another page (Documents Depot out of Document Register) follows the old page until an admin saves it.
    if (INHERITED_PERMISSION_FLAGS[permission] && (user.permissions?.[permission] === undefined || user.permissions?.[permission] === null)) {
      return inheritedValue(user.permissions, permission) === true;
    }

    // Explicit setting by licensee admin takes precedence
    if (user.permissions?.[permission] !== undefined) {
      return Boolean(user.permissions[permission]);
    }

    // Module dashboard landing flag is derived from module access:
    // When module is permitted by licensee admin, its dashboard landing is accessible
    const dashboardFlag = DASHBOARD_FLAG_BY_MODULE[moduleId];
    if (dashboardFlag === permission) return true;

    return user.permissions?.[permission] === true || (permission === "can_view_client_discussion" && user.permissions?.can_view_all_leads === true);
  }
  const legacyToPage = { can_manage_invoices: "can_view_sale", can_create_quotations: "can_view_quotations", can_view_clients: "can_view_all_clients" };
  const page = legacyToPage[permission];
  if (page) return hasEffectivePermission(user, page) && user.permissions?.[permission] !== false;
  return user.permissions?.[permission] === true;
}

export function canAccessPath(user, pathname) {
  if (!user) return false;
  if (isPlatformOwner(user)) return true;

  // Licensee Admin control-plane/shared-master-data pages are tenant-wide
  // administration surfaces linked to the entire app, not separately purchased operational modules.
  // Keep them reachable even when the tenant buys only one module.
  const normalizedPath = String(pathname || "").split("?", 1)[0];
  // Every signed-in user installs/connects the Desktop Agent on their own PC
  // (DSC reading, activity); it is not an admin setting or a licensed module.
  if (normalizedPath === "/settings/desktop-agent") return true;
  // Organisation-wide Drive / sending mailbox (admin controls inside) plus
  // each user's personal Drives and mailboxes.
  if (normalizedPath === "/settings/google-drive" || normalizedPath === "/settings/organisation-email") return true;
  // Tenant-wide administration pages are not purchased operational modules.
  // Use the shared allowlist here so Settings child pages, including Message
  // Automation, retain consistent access for authenticated licensee admins.
  if (
    isAdminRole(user) &&
    user.company_id &&
    COMMERCIAL_ADMIN_GLOBAL_PATHS.some(
      (prefix) => normalizedPath === prefix || normalizedPath.startsWith(prefix + "/")
    )
  ) {
    return true;
  }

  if (isAdminRole(user) && user.company_id) {
    const linked = Object.entries(COMMERCIAL_ADMIN_LINKED_PAGES).find(([prefix]) =>
      normalizedPath === prefix || normalizedPath.startsWith(prefix + "/")
    )?.[1];
    if (linked) {
      return hasModuleAccess(user, linked.module) &&
        (linked.flags || [linked.flag]).some((flag) => hasEffectivePermission(user, flag));
    }
  }

  if (isLimitedAdmin(user)) {
    const page = Object.entries(LIMITED_ADMIN_PATHS).find(([prefix]) => normalizedPath === prefix || normalizedPath.startsWith(prefix + "/"))?.[1];
    if (page) return user.permissions?.[page] === true;
  }

  const moduleId = moduleForPath(normalizedPath);
  if (!moduleId) return true;
  const anyOf = ANY_OF_PATH_FLAGS[normalizedPath];
  if (anyOf) return anyOf.some((f) => hasEffectivePermission(user, f));
  const flag = pageFlagForPath(normalizedPath);
  if (!flag) return false;
  return hasEffectivePermission(user, flag);
}
export function firstAccessiblePath(user, preferredModule = null) { if (!user) return "/login"; if (isPlatformOwner(user)) return "/dashboard"; const rest = [...Object.keys(MODULES).filter((id) => id !== "core" && id !== preferredModule), "core"]; const ordered = preferredModule ? [preferredModule, ...rest] : rest; for (const moduleId of ordered) { if (!hasModuleAccess(user, moduleId)) continue; const page = PAGE_MATRIX.find(([id, flag, path]) => id === moduleId && hasEffectivePermission(user, flag)); if (page) return page[2]; } return "/login"; }


/**
 * True only for the software owner's administrator. `isPlatformOwner` is also
 * true for the owner organization's managers/staff, who must NOT inherit
 * owner-level edit/delete rights (mirrors backend is_platform_owner_admin).
 */
export function isPlatformOwnerAdmin(user) {
  if (!user || !isPlatformOwner(user)) return false;
  const role = String(user.role?.value ?? user.role?.name ?? user.role ?? "").trim().toLowerCase().split(".").pop();
  if (["admin", "platform_owner", "superadmin", "saas_admin"].includes(role)) return true;
  const email = String(user.email || "").trim().toLowerCase();
  if (email && getPlatformOwnerEmails().has(email)) return true;
  const id = String(user.id || "").trim();
  return id === "usr-admin-01" || id === "saas-bootstrap-admin";
}

function matrixGrants(user, key, action) {
  const matrix = user?.permissions?.governance_matrix;
  if (!matrix || typeof matrix !== "object" || Array.isArray(matrix)) return false;
  const grants = matrix[key];
  if (!Array.isArray(grants)) return false;
  return grants.some((grant) => String(grant || "").trim().toLowerCase() === action);
}

/**
 * Finix edit/delete policy shared by every Finix page (mirrors
 * backend/finix_action_permissions.py):
 *  - Platform Owner admin: always.
 *  - Licensee admin: inside the Finix pages licensed by the Platform Owner.
 *  - Everyone else, including Platform Owner staff: only when Permission
 *    Matrix grants that exact action on that page.
 */
export function canPerformFinixAction(user, pageFlag, action) {
  const normalizedAction = String(action || "").trim().toLowerCase();
  if (!user || !pageFlag || !["edit", "delete"].includes(normalizedAction)) return false;
  if (isPlatformOwner(user)) {
    if (isPlatformOwnerAdmin(user)) return true;
    const perms = user.permissions || {};
    if (perms.can_access_finix !== true || perms[pageFlag] !== true) return false;
    return matrixGrants(user, `finix.${pageFlag}`, normalizedAction);
  }
  if (isAdminRole(user)) {
    // A licensee admin remains capped by the Platform Owner's selected pages.
    return !isCommercialTenant(user) || hasPageLicense(user, pageFlag, "finix");
  }
  if (!hasEffectivePermission(user, pageFlag)) return false;
  return matrixGrants(user, `finix.${pageFlag}`, normalizedAction);
}

/**
 * Platform Owner console (licensees, licenses/installations, licensee users,
 * packages, console settings): owner admin always; owner staff only with a
 * Permission Matrix grant under "Platform Owner Console"; nobody else.
 */
export function canPerformPlatformOwnerAction(user, pageFlag, action) {
  const normalizedAction = String(action || "").trim().toLowerCase();
  if (!user || !pageFlag || !["edit", "delete"].includes(normalizedAction)) return false;
  if (!isPlatformOwner(user)) return false;
  if (isPlatformOwnerAdmin(user)) return true;
  return matrixGrants(user, `platform_console.${pageFlag}`, normalizedAction);
}
