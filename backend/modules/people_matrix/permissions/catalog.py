"""Canonical permission module hierarchy shared by governance and licensing.

The pages array intentionally mirrors operational pages visible in the module
sidebars. Feature/action compatibility flags remain separate mappings and are
not presented as extra purchasable pages.
"""

MODULE_HIERARCHY = {
    "taskosphere": {
        "flag": "can_access_taskosphere",
        "label": "Taskosphere",
        "description": "Tasks, To-Do, Attendance, Reminders, Action Center, Client Visits and Client Portal.",
        "pages": [
            {"flag": "can_view_dashboard", "label": "Dashboard", "actions": ["view"]},
            {"flag": "can_view_tasks", "label": "Tasks", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_todo_dashboard", "label": "To Do", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_attendance", "label": "Attendance", "actions": ["view", "create", "edit"]},
            {"flag": "can_view_reminders", "label": "Reminders", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_action_center", "label": "Action Center", "actions": ["view"]},
            {"flag": "can_view_client_visits", "label": "Client Visits", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_client_portal", "label": "Client Portal", "actions": ["view", "create", "edit", "delete", "export", "print", "share"]},
            # Activity Tracker — comes with every Taskosphere licence (never a licence page to sell: "included") and
            # stays off for a user until their admin ticks it ("default_off": switching the module on does not grant
            # it). Whose activity a user sees is set with view_other_activity (themselves / picked people / "*").
            {"flag": "can_view_staff_activity", "label": "Activity Tracker — Team Activity", "actions": ["view"],
             "included": True, "default_off": True},
            {"flag": "can_view_reports", "label": "Activity Tracker — Reports", "actions": ["view", "export"],
             "included": True, "default_off": True},
            {"flag": "can_download_reports", "label": "Activity Tracker — Report downloads", "actions": ["export"],
             "included": True, "default_off": True},
        ],
    },
    "finix": {
        "flag": "can_access_finix",
        "label": "Finix",
        "description": "Finix Dashboard, Sales, Purchase, Bank Accounts, Journal Entries, Zero Touch Entries, Accounting Reports, Extended Accounts Reports, Live GST Portal Sync, Accounting Integrity and Charts of Accounts.",
        "pages": [
            {"flag": "can_view_finix_dashboard", "label": "Finix Dashboard", "actions": ["view"]},
            {"flag": "can_view_sale", "label": "Sales", "actions": ["view", "create", "edit", "delete", "export", "print", "share"]},
            {"flag": "can_view_purchase", "label": "Purchase", "actions": ["view", "create", "edit", "delete", "export", "print"]},
            {"flag": "can_view_bank", "label": "Bank Accounts", "actions": ["view", "create", "edit", "delete", "export"]},
            {"flag": "can_view_journal_entries", "label": "Journal Entries", "actions": ["view", "create", "edit", "delete", "export", "print"]},
            {"flag": "can_view_zero_touch_entries", "label": "Zero Touch Entries", "actions": ["view", "create", "edit", "delete", "approve"], "off_actions": ["approve"]},
            {"flag": "can_view_accounting_reports", "label": "Accounting Reports", "actions": ["view", "edit", "export", "print"]},
            # Comes with Accounting Reports and follows it until unticked.
            {"flag": "can_view_tax_rules", "label": "Tax Rules & Law Updates", "actions": ["view"],
             "included": True, "parent": "can_view_accounting_reports"},
            {"flag": "can_view_extended_accounts_reports", "label": "Extended Accounts Reports", "actions": ["view", "create", "edit", "delete", "export", "print"], "off_actions": ["delete"]},
            # Comes with Extended Accounts Reports and follows it until unticked.
            {"flag": "can_view_accounting_books", "label": "Books & Vouchers", "actions": ["view"],
             "included": True, "parent": "can_view_extended_accounts_reports"},
            {"flag": "can_view_gst_portal_sync", "label": "Live GST Portal Sync", "actions": ["view", "create", "edit", "delete", "export"]},
            {"flag": "can_view_accounting_integrity", "label": "Accounting Integrity", "actions": ["view", "create", "edit", "approve"]},
            {"flag": "can_view_chart_of_accounts", "label": "Charts of Accounts", "actions": ["view", "create", "edit", "delete", "export"]},
        ],
    },
    "aiweave": {
        "flag": "can_access_aiweave",
        "label": "AIWeave",
        "description": "AI document intelligence and analysis workspace.",
        "pages": [{"flag": "can_view_aiweave", "label": "AIWeave", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"]}],
    },
    "compliance": {
        "flag": "can_access_compliance",
        "label": "CompliGenie",
        "description": "Compliance Dashboard, Compliance Tracker, GST Sphere, Trademark Sphere, Trademark Document, ROC Sphere, MIS Report and Salary Slip Generator.",
        "pages": [
            {"flag": "can_view_compliance_dashboard", "label": "Compliance Dashboard", "actions": ["view"]},
            {"flag": "can_view_compliance", "label": "Compliance Tracker", "actions": ["view", "create", "edit", "delete", "approve", "export", "print"]},
            # Invoices and bank statements into Tally or Finix. Comes with the Compliance Tracker and follows it
            # until an admin unticks it.
            {"flag": "can_view_databridge", "label": "Databridge", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"],
             "included": True, "parent": "can_view_compliance"},
            {"flag": "can_view_gst_reconciliation", "label": "GST Sphere", "actions": ["view", "create", "edit", "delete", "export"], "off_actions": ["delete"]},
            {"flag": "can_view_trademark_sphere", "label": "Trademark Sphere", "actions": ["view", "create", "edit", "delete", "export", "approve", "print"], "off_actions": ["delete", "approve"]},
            # Affidavit and Power of Attorney documents (the "Trademark Document" tab). Comes with the Trademark Sphere
            # licence and stays off for a user until their admin ticks it. Actions: view = open and preview,
            # edit = save the firm's agent details, export = download Word / PDF, print = print.
            {"flag": "can_view_trademark_document", "label": "Trademark Document", "actions": ["view", "edit", "export", "print"],
             "included": True, "default_off": True},
            # Comes with the licence; off for each user until ticked. Lets them add the firm's TM agent codes,
            # sync portfolios, upload application lists and run look-alike / journal checks.
            {"flag": "can_manage_tm_agents", "label": "Trademark Sphere — Agent codes and syncs",
             "actions": ["create", "edit", "delete"], "included": True, "default_off": True},
            {"flag": "can_view_roc_sphere", "label": "ROC Sphere", "actions": ["view", "create", "edit", "delete", "export", "approve", "print"], "off_actions": ["approve"]},
            # ROC Sphere's three annual compliance parts. They come with ROC Sphere ("parent") and follow it for a
            # user until an admin unticks one.
            *({"flag": flag, "label": f"ROC Sphere — {label}", "actions": ["view", "edit", "export", "print"],
               "included": True, "parent": "can_view_roc_sphere"} for flag, label in (
                ("can_view_roc_pvt", "Pvt | Public Ltd Annual Compliance"),
                ("can_view_roc_s8", "Section 8 Annual Compliance"), ("can_view_roc_llp", "LLP Compliance"))),
            # LexDraft (agreements and deeds) and DocMatic (PDF and Office tools) are pages of their own: switching ROC
            # Sphere on or off never touches them. "comes_with" is only about the licence, plus the starting value
            # for a person or role saved before the page existed.
            {"flag": "can_view_lexdraft", "label": "LexDraft", "actions": ["view", "create", "export"],
             "included": True, "comes_with": "can_view_roc_sphere"},
            {"flag": "can_view_docmatic", "label": "DocMatic", "actions": ["view", "create", "export"],
             "included": True, "comes_with": "can_view_roc_sphere"},
            {"flag": "can_view_mis_report", "label": "MIS Report", "actions": ["view", "create", "edit", "delete", "export", "print"]},
            {"flag": "can_view_salary_slips", "label": "Salary Slip Generator", "actions": ["view", "create", "edit", "delete", "export", "print"]},
        ],
    },
    "records": {
        "flag": "can_access_records",
        "label": "ClientSync",
        "description": "ClientSync Dashboard, DSC Register, Document Register, Clients, Password Vault, Client Approvals, WhatsApp Hub and Automation Approvals.",
        "pages": [
            {"flag": "can_view_records_dashboard", "label": "ClientSync Dashboard", "actions": ["view"]},
            {"flag": "can_view_all_dsc", "label": "DSC Register", "actions": ["view", "create", "edit", "delete", "export"], "off_actions": ["delete"]},
            {"flag": "can_view_documents", "label": "Document Register", "actions": ["view", "create", "edit", "delete", "export"], "off_actions": ["delete"]},
            {"flag": "can_view_documents_depot", "label": "Documents Depot", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"]},
            {"flag": "can_view_clients_page", "label": "Clients", "actions": ["view", "create", "edit", "delete", "export", "approve"], "off_actions": ["approve"]},
            {"flag": "can_view_passwords", "label": "Password Vault", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_client_approvals", "label": "Client Approvals", "actions": ["view", "approve", "reject"]},
            {"flag": "can_access_whatsapp_hub", "label": "WhatsApp Hub", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_automation_approvals", "label": "Automation Approvals", "actions": ["view", "approve", "reject"]},
        ],
    },
    "proposals": {
        "flag": "can_access_proposals",
        "label": "LeadSense",
        "description": "Client Proposals Dashboard, Lead Management, Quotations and Client Discussion.",
        "pages": [
            {"flag": "can_view_proposals_dashboard", "label": "Client Proposals Dashboard", "actions": ["view"]},
            {"flag": "can_view_all_leads", "label": "Lead Management", "actions": ["view", "create", "edit", "delete", "export"]},
            {"flag": "can_view_quotations", "label": "Quotations", "actions": ["view", "create", "edit", "delete", "export", "print", "share", "approve"]},
            {"flag": "can_view_document_checklist", "label": "Document Checklist", "actions": ["view", "edit", "delete", "print", "share"]},
            {"flag": "can_view_client_discussion", "label": "Client Discussion", "actions": ["view", "create", "edit", "delete"]},
        ],
    },
    "people_matrix": {
        "flag": "can_access_people_matrix",
        "label": "People Matrix",
        "description": "People Matrix Dashboard, Leave, Payroll, HR and Recruitment. Users remains a tenant-administration control-plane page.",
        "pages": [
            {"flag": "can_view_people_matrix_dashboard", "label": "People Matrix Dashboard", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"]},
            {"flag": "can_view_leave", "label": "Leave", "actions": ["view", "create", "edit", "delete", "approve"]},
            {"flag": "can_view_payroll", "label": "Payroll", "actions": ["view", "create", "edit", "delete", "export"], "off_actions": ["delete"]},
            {"flag": "can_view_hr", "label": "HR", "actions": ["view", "create", "edit", "delete"]},
            {"flag": "can_view_recruitment", "label": "Recruitment", "actions": ["view", "create", "edit", "delete", "export"]},
            {"flag": "can_view_performance", "label": "Performance", "actions": ["view", "create", "edit", "delete", "export"], "off_actions": ["delete"]},
        ],
    },
    "engagex": {
        "flag": "can_access_engagex",
        "label": "EngageX",
        "description": "EngageX Dashboard, WhatsApp Hub and MailMaster for tenant-scoped marketing communications.",
        "pages": [
            {"flag": "can_view_engagex_dashboard", "label": "EngageX Dashboard", "actions": ["view", "create", "export"]},
            {"flag": "can_view_engagex_whatsapp", "label": "WhatsApp Hub", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"]},
            # Comes with the WhatsApp Hub and follows it until an admin unticks it.
            {"flag": "can_view_chatpilot", "label": "ChatPilot", "actions": ["view"],
             "included": True, "parent": "can_view_engagex_whatsapp"},
            # Was a part of ChatPilot: follows ChatPilot until an admin ticks or unticks it.
            {"flag": "can_view_workbox", "label": "WorkBox", "actions": ["view"],
             "included": True, "parent": "can_view_engagex_whatsapp"},
            {"flag": "can_view_engagex_mailmaster", "label": "MailMaster", "actions": ["view", "create", "edit", "delete"], "off_actions": ["delete"]},
        ],
    },
    "meetrix": {
        "flag": "can_access_meetrix",
        "label": "Meetrix",
        "description": "Voice dictation, meeting minutes, tasks and leads from speech, Ask Meetrix and self-learning vocabulary.",
        "pages": [
            {"flag": "can_view_meetrix", "label": "Meetrix Dashboard (and Meetrix itself)",
             "actions": ["view", "create", "edit", "delete"]},
            # Meetrix's other pages. They come with Meetrix and follow it until an admin unticks one.
            *[{"flag": flag, "label": label, "actions": ["view"], "included": True, "parent": "can_view_meetrix"}
              for flag, label in (
                  ("can_view_meetrix_studio", "Live Studio"), ("can_view_meetrix_meetings", "Meetings & Minutes"),
                  ("can_view_meetrix_history", "History"), ("can_view_meetrix_dictation", "Voice Notes & Dictation"),
                  ("can_view_meetrix_ask", "Ask Meetrix"), ("can_view_meetrix_learning", "Learning & Vocabulary"),
                  ("can_view_meetrix_settings", "Meetrix Settings"))],
        ],
    },
    "admin": {
        "flag": "can_access_admin",
        "label": "Admin",
        "description": "Tenant administration — Users, Permission Matrix, Settings, Master Data and Roles.",
        "pages": [
            {"flag": "can_view_user_page", "label": "Users", "actions": ["view", "create", "edit", "delete"]},
            # Admin-menu pages a staff member can be given. Off until ticked for that person.
            {"flag": "can_view_departments", "label": "Departments", "actions": ["view", "create", "edit", "delete"],
             "default_off": True},
            {"flag": "can_view_business_partners", "label": "Business Partners", "actions": ["view", "create", "edit"],
             "default_off": True},
            {"flag": "can_view_contact_details", "label": "Contact Details", "actions": ["view", "edit"],
             "default_off": True},
            {"flag": "can_view_admin_dashboard", "label": "Admin Dashboard", "actions": ["view"], "admin_only": True},
            {"flag": "can_view_backup_restore", "label": "Backup & Restore (Super Admin only)", "actions": ["view"],
             "admin_only": True},
            {"flag": "can_view_audit_logs", "label": "Audit Logs", "actions": ["view"], "admin_only": True},
            {"flag": "can_manage_permissions", "label": "Permission Matrix", "actions": ["view", "edit", "approve"], "admin_only": True},
            {"flag": "can_manage_settings", "label": "Settings", "actions": ["view", "edit"], "admin_only": True},
            {"flag": "can_view_master_data", "label": "Master Data (view)", "actions": ["view"], "admin_only": True},
            {"flag": "can_manage_master_data", "label": "Master Data (manage)", "actions": ["create", "edit", "delete"], "admin_only": True},
            {"flag": "can_view_roles", "label": "Roles (view)", "actions": ["view"], "admin_only": True},
            {"flag": "can_manage_roles", "label": "Roles (manage)", "actions": ["create", "edit", "delete"], "admin_only": True},
        ],
    },
}

# Existing licenses store some old combined dashboard/page flags and
# non-sidebar feature flags. Convert selections forward without revoking access.
LEGACY_PAGE_SELECTION_ALIASES = {
    "taskosphere": {"can_reset_client_passwords": ["can_view_client_portal"]},
    "finix": {"can_view_accounting_reports": ["can_view_finix_dashboard"], "can_view_depreciation": ["can_view_extended_accounts_reports"], "can_view_tds_tcs": ["can_view_extended_accounts_reports"], "can_view_financial_ratios": ["can_view_extended_accounts_reports"], "can_view_comparative_report": ["can_view_extended_accounts_reports"], "can_view_yearly_report": ["can_view_extended_accounts_reports"], "can_view_opening_balances": ["can_view_extended_accounts_reports"], "can_view_accounting_audit_trail": ["can_view_extended_accounts_reports"], "can_view_bulk_import": ["can_view_extended_accounts_reports"], "can_view_due_dates": ["can_view_extended_accounts_reports"], "can_view_import_invoices": ["can_view_sale"], "can_manage_chart_of_accounts": ["can_view_chart_of_accounts"], "can_post_journal_entries": ["can_view_journal_entries"], "can_match_bank": ["can_view_bank"], "can_view_finix_ai": ["can_view_finix_dashboard"]},
    "compliance": {"can_view_compliance": ["can_view_compliance_dashboard"], "can_manage_compliance": ["can_view_compliance"], "can_manage_mis_report": ["can_view_mis_report"], "can_manage_salary_slips": ["can_view_salary_slips"], "can_manage_roc_sphere": ["can_view_roc_sphere"]},
    "records": {"can_view_documents": ["can_view_records_dashboard"], "can_view_all_clients": ["can_view_clients_page"], "can_view_clients": ["can_view_clients_page"], "can_approve_clients": ["can_view_client_approvals"], "can_edit_clients": ["can_view_all_clients"], "can_edit_passwords": ["can_view_passwords"], "can_access_whatsapp_hub": ["can_view_records_dashboard"], "can_view_automation_approvals": ["can_view_records_dashboard"], "can_approve_whatsapp_wishes": ["can_view_records_dashboard"], "can_approve_email_wishes": ["can_view_records_dashboard"]},
    "proposals": {"can_view_all_leads": ["can_view_proposals_dashboard"], "can_create_quotations": ["can_view_quotations"], "can_manage_client_discussion": ["can_view_client_discussion"]},
    "people_matrix": {"can_view_people_matrix": ["can_view_people_matrix_dashboard"], "can_view_user_page": ["can_view_people_matrix_dashboard"], "can_manage_leave": ["can_view_leave"], "can_manage_payroll": ["can_view_payroll"], "can_manage_hr": ["can_view_hr"], "can_manage_recruitment": ["can_view_recruitment"], "can_view_performance": ["can_view_people_matrix_dashboard"], "can_manage_performance": ["can_view_people_matrix_dashboard"]},
}

# Pages that used to share another page's permission and are now listed on their own.
# Until an admin saves the Permission Matrix for a user, the new flag follows the old one (value never set = inherit).
INHERITED_PERMISSION_FLAGS = {"can_view_documents_depot": "can_view_documents", "can_view_document_checklist": "can_view_quotations",
                              "can_view_roc_pvt": "can_view_roc_sphere", "can_view_roc_s8": "can_view_roc_sphere",
                              "can_view_roc_llp": "can_view_roc_sphere",
                              "can_view_lexdraft": "can_view_roc_sphere", "can_view_docmatic": "can_view_roc_sphere",
                              "can_view_databridge": "can_view_compliance", "can_view_chatpilot": "can_view_engagex_whatsapp",
                              "can_view_workbox": "can_view_chatpilot",
                              "can_view_tax_rules": "can_view_accounting_reports",
                              "can_view_accounting_books": "can_view_extended_accounts_reports",
                              "can_view_meetrix_studio": "can_view_meetrix",
                              "can_view_meetrix_meetings": "can_view_meetrix",
                              "can_view_meetrix_history": "can_view_meetrix",
                              "can_view_meetrix_dictation": "can_view_meetrix",
                              "can_view_meetrix_ask": "can_view_meetrix",
                              "can_view_meetrix_learning": "can_view_meetrix",
                              "can_view_meetrix_settings": "can_view_meetrix"}
# Licences saved before such a page existed keep it when they had the page it came from.
# A licence saved after (marked with SPLIT_PAGE_MARKER) chooses the page explicitly.
SPLIT_OUT_LICENSE_PAGES = {"records": {"can_view_documents_depot": "can_view_documents"}, "proposals": {"can_view_document_checklist": "can_view_quotations"}}
SPLIT_PAGE_MARKER = "documents_depot_explicit"
# Each split-out page has its own marker, so adding a page never changes how an older split page behaves.
SPLIT_PAGE_MARKERS = {"can_view_documents_depot": SPLIT_PAGE_MARKER, "can_view_document_checklist": "document_checklist_explicit"}

# Pages that come with a licensed module instead of being picked on the licence (e.g. Taskosphere's Activity Tracker).
# Any module that has at least one licensed page also gets these; each user still needs their admin to tick them.
INCLUDED_PAGE_FLAGS = {
    module_id: tuple(page["flag"] for page in module.get("pages", []) if page.get("included"))
    for module_id, module in MODULE_HIERARCHY.items()
}
# An included page that belongs to one licensed page comes only with that page. "parent" also ties their switches
# together on the permission screens; "comes_with" does not.
INCLUDED_PAGE_PARENTS = {page["flag"]: page.get("parent") or page["comes_with"] for module in MODULE_HIERARCHY.values()
                         for page in module.get("pages", []) if page.get("parent") or page.get("comes_with")}


def inherited_value(permissions, flag):
    """What `flag` is worth: its own value, or the value of the page it follows (WorkBox -> ChatPilot -> WhatsApp Hub)."""
    value = permissions.get(flag)
    while value is None and flag in INHERITED_PERMISSION_FLAGS:
        flag = INHERITED_PERMISSION_FLAGS[flag]
        value = permissions.get(flag)
    return value


def follow_parents(permissions) -> dict:
    """A copy in which a part nobody has ticked or unticked has the value of the page it follows."""
    out = dict(permissions or {})
    for part in INCLUDED_PAGE_PARENTS:
        value = inherited_value(out, part)
        if out.get(part) is None and value is not None:
            out[part] = value
    return out

LEGACY_HIDDEN_LICENSE_FLAGS = {
    "taskosphere": {"can_reset_client_passwords", "can_view_staff_activity", "can_view_reports", "can_download_reports", "can_view_audit_logs"},
    "finix": {"can_manage_chart_of_accounts", "can_post_journal_entries", "can_match_bank", "can_view_depreciation", "can_view_tds_tcs", "can_view_financial_ratios", "can_view_comparative_report", "can_view_yearly_report", "can_view_opening_balances", "can_view_accounting_audit_trail", "can_view_bulk_import", "can_view_due_dates", "can_view_import_invoices", "can_view_finix_ai"},
    "compliance": {"can_manage_compliance", "can_manage_mis_report", "can_manage_salary_slips", "can_manage_roc_sphere"},
    "records": {"can_view_clients", "can_edit_clients", "can_approve_clients", "can_edit_passwords", "can_access_whatsapp_hub", "can_view_automation_approvals", "can_approve_whatsapp_wishes", "can_approve_email_wishes"},
    "proposals": {"can_create_quotations", "can_manage_client_discussion"},
    "people_matrix": {"can_view_people_matrix", "can_manage_leave", "can_manage_payroll", "can_manage_hr", "can_manage_recruitment", "can_view_performance", "can_manage_performance"},
}
