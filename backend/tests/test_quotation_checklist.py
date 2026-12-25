"""The document list on a quotation can be edited per quotation.

An edited quotation prints exactly the list it was saved with (shorter, longer or empty); every older
quotation still prints the service's standard list plus its extra items. Both PDFs must follow the same rule.
"""
import io

import pytest

from backend import quotations as q_mod

COMPANY = {"id": "c1", "name": "Sunrise Advisors LLP", "address": "Surat", "gstin": "24ABCDE1234F1Z5"}


def _quotation(**over):
    base = {
        "id": "q1", "quotation_no": "QTN/26-27/001", "company_id": "c1", "date": "2026-12-25",
        "client_name": "Sunrise Foods", "client_address": "Surat", "client_email": "a@b.in", "client_phone": "",
        "service": "GST Registration", "subject": "GST", "scope_of_work": ["Filing"], "gst_rate": 18.0,
        "items": [{"description": "GST registration", "quantity": 1, "unit": "service", "unit_price": 5000, "amount": 5000}],
        "subtotal": 5000, "gst_amount": 900, "total": 5900, "validity_days": 30, "payment_terms": "", "timeline": "",
        "extra_terms": [], "notes": "", "attach_checklist": True, "extra_checklist_items": [], "status": "draft",
    }
    base.update(over)
    return base


def _text(buf) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(buf.getvalue()))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_a_quotation_without_the_new_fields_prints_the_standard_list_plus_extras():
    standard = q_mod.SERVICE_CHECKLISTS["GST Registration"]
    docs = q_mod._quotation_documents(_quotation(extra_checklist_items=["Latest bank statement", "  "]))
    assert docs == standard + ["Latest bank statement"]


def test_an_unknown_service_falls_back_to_the_custom_service_list():
    docs = q_mod._quotation_documents(_quotation(service="Something Nobody Listed"))
    assert docs == q_mod.SERVICE_CHECKLISTS["Other / Custom Service"]


def test_an_edited_list_is_used_exactly_as_saved_even_when_empty():
    mine = ["Passport copy", "Visa copy"]
    assert q_mod._quotation_documents(_quotation(checklist_customised=True, checklist_items=mine)) == mine
    # unticking every document must not bring the standard list back
    assert q_mod._quotation_documents(_quotation(checklist_customised=True, checklist_items=[])) == []
    # the old extras are ignored once the list has been edited (they are already part of the saved list)
    assert q_mod._quotation_documents(
        _quotation(checklist_customised=True, checklist_items=mine, extra_checklist_items=["Old extra"])
    ) == mine


def test_both_pdfs_print_the_edited_list_and_not_the_standard_one():
    standard_only = "Digital Signature Certificate"
    assert standard_only in q_mod.SERVICE_CHECKLISTS["GST Registration"][6]
    edited = _quotation(checklist_customised=True, checklist_items=["Rental agreement with NOC", "Latest bank statement"])

    quotation_text = _text(q_mod._build_quotation_pdf(edited, COMPANY))
    checklist_text = _text(q_mod._build_checklist_pdf(edited, COMPANY))
    for text in (quotation_text, checklist_text):
        assert "Rental agreement with NOC" in text
        assert "Latest bank statement" in text
        assert standard_only not in text


def test_both_pdfs_still_print_the_standard_list_for_an_unedited_quotation():
    plain = _quotation()
    for text in (_text(q_mod._build_quotation_pdf(plain, COMPANY)), _text(q_mod._build_checklist_pdf(plain, COMPANY))):
        assert "Digital Signature Certificate" in text
