"""Realistic Final-Taskosphere-3 records across every main module.

Shared by the backup producer (FT3 process) and the checker (commercial process).
Secrets are listed in PLAINTEXT_SECRETS so the checker can verify they still
decrypt after the restore.
"""
from datetime import datetime, timezone

ADMIN = "u-admin-ft3"
STAFF = "u-staff-ft3"
CO_A = "co-alpha"
CO_B = "co-beta"
TS = datetime(2026, 11, 2, 10, 30, tzinfo=timezone.utc)

PLAINTEXT_SECRETS = {
    ("passwords", "pw-1", "password_encrypted"): "GstPortal@2026!",
    ("email_connections", "ec-1", "app_password_enc"): "abcd efgh ijkl mnop",
}


def docs():
    d = {}
    d["companies"] = [
        {"id": CO_A, "name": "Alpha & Co", "gstin": "24AAACX1234B1Z2", "pan": "AAACX1234B",
         "address": "12 Ring Road", "city": "Surat", "state": "Gujarat", "state_code": "24",
         "pincode": "395002", "bank_name": "HDFC Bank", "bank_account_no": "50100012345678",
         "bank_ifsc": "HDFC0000123", "upi_id": "alpha@hdfcbank", "invoice_prefix": "ALP",
         "logo_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==",
         "signature_base64": "data:image/png;base64,AAAA", "smtp_password": "smtp-secret-1",
         "invoice_template": "prestige", "invoice_theme": "classic_blue", "created_by": ADMIN,
         "created_at": "2025-04-01T00:00:00+00:00"},
        {"id": CO_B, "name": "Beta Legal LLP", "gstin": "27AABFB9876C1Z5", "pan": "AABFB9876C",
         "address": "4 Marine Drive", "city": "Mumbai", "state": "Maharashtra", "state_code": "27",
         "invoice_prefix": "BLL", "bank_name": "ICICI Bank", "bank_account_no": "000401234567",
         "bank_ifsc": "ICIC0000004", "created_by": ADMIN, "created_at": "2025-05-01T00:00:00+00:00"},
    ]
    d["users"] = [
        {"id": ADMIN, "email": "owner@ft3.example", "full_name": "Firm Owner", "role": "admin",
         "password": "$2b$12$ownerhashownerhashownerhashownerhashownerhashowner", "company_id": CO_A,
         "permissions": {"can_view_all_tasks": True}, "departments": ["GST", "ROC"], "is_active": True,
         "created_at": "2025-04-01T00:00:00+00:00"},
        {"id": STAFF, "email": "staff@ft3.example", "full_name": "Riya Staff", "role": "staff",
         "password": "$2b$12$staffhashstaffhashstaffhashstaffhashstaffhashstaff", "company_id": CO_A,
         "permissions": {"can_view_all_clients": False, "assigned_clients": ["cl-1"]},
         "departments": ["GST"], "phone": "9876500002", "is_active": True, "punch_in_time": "10:00",
         "created_at": "2025-06-01T00:00:00+00:00"},
    ]
    d["clients"] = [
        {"id": "cl-1", "company_name": "Mehta Textiles Pvt Ltd", "client_type": "pvt_ltd", "email": "accounts@mehta.example",
         "phone": "9825012345", "gstin": "24AABCM1111K1Z9", "pan": "AABCM1111K", "address": "Udhna", "city": "Surat",
         "state": "Gujarat", "services": ["GST", "ROC"], "status": "active", "birthday": "2012-08-15",
         "contact_persons": [{"name": "Raj Mehta", "designation": "Director", "email": "raj@mehta.example",
                              "phone": "9825000001", "birthday": "1975-02-11", "din": "01234567"}],
         "dsc_details": [{"holder_name": "Raj Mehta", "expiry_date": "2027-03-31", "class": "Class 3"}],
         "assignments": [{"user_id": STAFF, "services": ["GST"]}], "assigned_to": STAFF,
         "company_id": CO_A, "created_by": ADMIN, "created_at": "2025-07-01T00:00:00+00:00",
         "notes": "Quarterly GSTR-1", "custom_fields": {"tally_code": "MT-01"}},
        {"id": "cl-2", "company_name": "Shah Exports LLP", "client_type": "llp", "gstin": "27AAKFS2222L1Z1",
         "city": "Mumbai", "state": "Maharashtra", "services": ["Trademark"], "status": "active",
         "contact_persons": [], "company_id": CO_B, "created_by": ADMIN, "created_at": "2025-08-01T00:00:00+00:00"},
    ]
    d["products"] = [
        {"id": "pr-1", "name": "GST Return Filing", "hsn_sac": "998231", "unit": "month", "unit_price": 2500.0,
         "gst_rate": 18.0, "is_service": True, "category": "GST", "company_id": CO_A, "created_by": ADMIN},
    ]
    d["invoices"] = [
        {"id": "inv-1", "invoice_no": "ALP/26-27/001", "invoice_number": "ALP/26-27/001", "invoice_type": "tax_invoice",
         "company_id": CO_A, "client_id": "cl-1", "client_name": "Mehta Textiles Pvt Ltd", "client_gstin": "24AABCM1111K1Z9",
         "invoice_date": "2026-10-05", "due_date": "2026-10-20", "supply_state": "Gujarat", "is_interstate": False,
         "items": [{"description": "GST Return Filing", "hsn_sac": "998231", "quantity": 3.0, "unit": "month",
                    "unit_price": 2500.0, "discount_pct": 0.0, "gst_rate": 18.0, "taxable_value": 7500.0,
                    "cgst_amount": 675.0, "sgst_amount": 675.0, "igst_amount": 0.0, "total_amount": 8850.0}],
         "subtotal": 7500.0, "total_taxable": 7500.0, "total_cgst": 675.0, "total_sgst": 675.0, "total_igst": 0.0,
         "total_gst": 1350.0, "grand_total": 8850.0, "amount_paid": 5000.0, "amount_due": 3850.0, "status": "partially_paid",
         "invoice_template": "prestige", "invoice_theme": "classic_blue", "invoice_custom_color": "#0D3B66",
         "notes": "Thank you", "terms": "Payment within 15 days", "created_by": STAFF, "created_at": TS},
        {"id": "inv-2", "invoice_no": "BLL/26-27/001", "invoice_number": "BLL/26-27/001", "invoice_type": "tax_invoice",
         "company_id": CO_B, "client_id": "cl-2", "client_name": "Shah Exports LLP", "client_gstin": "27AAKFS2222L1Z1",
         "invoice_date": "2026-10-09", "supply_state": "Maharashtra", "is_interstate": False,
         "items": [{"description": "Trademark Search", "hsn_sac": "998213", "quantity": 1.0, "unit": "service",
                    "unit_price": 4000.0, "gst_rate": 18.0, "taxable_value": 4000.0, "cgst_amount": 360.0,
                    "sgst_amount": 360.0, "igst_amount": 0.0, "total_amount": 4720.0}],
         "grand_total": 4720.0, "total_taxable": 4000.0, "amount_paid": 0.0, "amount_due": 4720.0, "status": "sent",
         "invoice_template": "minimal", "created_by": ADMIN, "created_at": "2026-10-09T09:00:00+00:00"},
    ]
    d["payments"] = [
        {"id": "pay-1", "invoice_id": "inv-1", "amount": 5000.0, "payment_date": "2026-10-12", "payment_mode": "upi",
         "reference_no": "UTR123456", "company_id": CO_A, "created_by": STAFF},
    ]
    d["tasks"] = [
        {"id": "t-1", "title": "File GSTR-3B Oct", "description": "Mehta Textiles", "client_id": "cl-1",
         "assigned_to": STAFF, "sub_assignees": [ADMIN], "created_by": ADMIN, "status": "in_progress",
         "priority": "high", "due_date": "2026-11-20", "category": "GST", "is_recurring": True,
         "recurrence_pattern": "monthly", "comments": [{"user_id": STAFF, "text": "Data received", "at": "2026-11-05"}],
         "company_id": CO_A, "created_at": "2026-11-01T00:00:00+00:00"},
    ]
    d["todos"] = [{"id": "td-1", "user_id": STAFF, "title": "Call Raj", "is_completed": False, "company_id": CO_A}]
    d["leads"] = [{"id": "ld-1", "company_name": "Patel Foods", "contact_name": "Amit Patel", "phone": "9900990099",
                   "status": "contacted", "source": "referral", "assigned_to": STAFF, "services": ["GST"],
                   "estimated_value": 60000.0, "company_id": CO_A, "created_by": ADMIN}]
    d["quotations"] = [{"id": "q-1", "quotation_no": "QT-001", "company_id": CO_A, "client_name": "Patel Foods",
                        "items": [{"description": "Annual compliance", "quantity": 1, "unit_price": 60000, "gst_rate": 18}],
                        "total": 70800.0, "status": "sent", "created_by": ADMIN}]
    d["passwords"] = [{"id": "pw-1", "portal_name": "GST Portal", "portal_type": "GST", "username": "MEHTA24",
                       "password_encrypted": None, "client_id": "cl-1", "client_name": "Mehta Textiles Pvt Ltd",
                       "company_id": CO_A, "created_by": ADMIN, "department": "GST"}]
    d["email_connections"] = [{"id": "ec-1", "user_id": ADMIN, "email_address": "owner@ft3.example",
                               "app_password_enc": None, "imap_host": "imap.gmail.com", "imap_port": 993,
                               "provider": "gmail", "is_active": True}]
    d["compliance_masters"] = [{"id": "cm-1", "name": "GSTR-1 Monthly", "category": "GST", "frequency": "monthly",
                        "due_day": 11, "company_id": CO_A, "created_by": ADMIN}]
    d["compliance_assignments"] = [{"id": "ca-1", "compliance_id": "cm-1", "client_id": "cl-1", "assigned_to": STAFF,
                                    "status": "pending", "period": "2026-10", "company_id": CO_A}]
    d["due_dates"] = [{"id": "dd-1", "title": "TDS Return Q2", "due_date": "2026-10-31", "category": "TDS",
                       "client_id": "cl-1", "status": "pending", "department": "TDS", "created_by": ADMIN, "company_id": CO_A}]
    d["attendance"] = [{"id": "at-1", "user_id": STAFF, "date": "2026-11-02", "punch_in": TS,
                        "punch_out": "2026-11-02T18:05:00+00:00", "duration_minutes": 455, "status": "present",
                        "location": {"lat": 21.17, "lng": 72.83}}]
    d["holidays"] = [{"id": "lv-1", "user_id": STAFF, "date": "2026-11-10", "name": "Bhai Dooj",
                            "reason": "Family function", "status": "approved", "approved_by": ADMIN}]
    d["salary_employees"] = [{"id": "se-1", "user_id": STAFF, "name": "Riya Staff", "basic": 18000.0, "hra": 7200.0,
                              "pf_applicable": True, "esic_applicable": False, "bank_account_no": "1234567890",
                              "bank_ifsc": "SBIN0000001", "company_id": CO_A}]
    d["chart_of_accounts"] = [{"id": "acc-1", "name": "Professional Fees", "code": "4001", "type": "income", "company_id": CO_A}]
    d["journal_entries"] = [{"id": "je-1", "date": "2026-10-05", "narration": "Invoice ALP/26-27/001",
                             "lines": [{"account_id": "acc-1", "debit": 0.0, "credit": 7500.0}],
                             "source": "invoice", "source_id": "inv-1", "company_id": CO_A, "created_by": STAFF}]
    d["purchase_invoices"] = [{"id": "pi-1", "vendor_name": "Office Supplies Co", "vendor_gstin": "24AAFCO3333M1Z2",
                               "invoice_no": "OS/889", "invoice_date": "2026-10-03", "taxable_value": 1000.0,
                               "cgst": 90.0, "sgst": 90.0, "total": 1180.0, "itc_eligible": True, "company_id": CO_A}]
    d["bank_accounts"] = [{"id": "ba-1", "bank_name": "HDFC Bank", "account_no": "50100012345678", "ifsc": "HDFC0000123",
                           "opening_balance": 150000.0, "company_id": CO_A}]
    d["visits"] = [{"id": "vs-1", "client_id": "cl-1", "user_id": STAFF, "visit_date": "2026-11-04",
                    "purpose": "Document collection", "status": "completed", "company_id": CO_A}]
    d["dsc_register"] = [{"id": "dsc-1", "holder_name": "Raj Mehta", "client_id": "cl-1", "expiry_date": "2027-03-31", "issue_date": "2025-04-01",
                          "status": "in", "created_by": ADMIN, "company_id": CO_A}]
    d["trademark_sphere"] = [{"id": "tm-1", "application_no": "5123456", "mark": "MEHTA SILK", "class": 24,
                        "status": "Registered", "client_id": "cl-1", "company_id": CO_A}]
    d["email_sender_settings"] = [{"id": "es-1", "user_id": ADMIN, "from_name": "Alpha & Co", "reply_to": "owner@ft3.example", "company_id": CO_A}]
    d["notifications"] = [{"id": "nt-1", "user_id": STAFF, "title": "Task assigned", "read": False}]
    return d
