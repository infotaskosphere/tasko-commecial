"""Full invoice Excel export → import is lossless: company, dates, client details, every
line item (HSN, qty, unit, price, discount, GST split), charges, totals, payments,
status and the invoice design come back the same."""
from io import BytesIO

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

INVOICE = {
    "invoice_type": "tax_invoice", "company_id": "co-x",
    "client_name": "Acme Traders LLP", "client_address": "12, MG Road, Pune", "client_email": "accounts@acme.in",
    "client_phone": "9876543210", "client_gstin": "27AABCA1234F1Z5", "client_state": "Maharashtra",
    "client_state_code": "27", "client_pincode": "411001",
    "invoice_no": "INV/25-26/007", "invoice_date": "2026-11-05", "due_date": "2026-12-05",
    "supply_state": "Gujarat", "supply_state_code": "24", "supply_pincode": "380001", "is_interstate": True,
    "items": [
        {"description": "GST Return Filing", "item_details": "Monthly GSTR-1 & 3B", "hsn_sac": "998231",
         "quantity": 3, "unit": "month", "unit_price": 2500, "discount_pct": 10, "gst_rate": 18},
        {"description": "Trademark Search", "hsn_sac": "998213", "quantity": 1, "unit": "service",
         "unit_price": 4999.5, "discount_pct": 0, "gst_rate": 12},
    ],
    "discount_amount": 100, "shipping_charges": 50, "other_charges": 25,
    "payment_terms": "Net 30", "notes": "Thank you", "terms_conditions": "Subject to Ahmedabad jurisdiction",
    "reference_no": "PO-889", "invoice_template": "minimal", "invoice_theme": "forest_green",
    "invoice_custom_color": "#2E7D32", "status": "sent",
}
COMPARE = ["invoice_no", "invoice_type", "invoice_date", "due_date", "client_name", "client_address",
           "client_email", "client_phone", "client_gstin", "client_state", "client_state_code", "client_pincode",
           "supply_state", "supply_state_code", "supply_pincode", "is_interstate", "discount_amount",
           "shipping_charges", "other_charges", "payment_terms", "notes", "terms_conditions", "reference_no",
           "invoice_template", "invoice_theme", "invoice_custom_color", "subtotal", "total_taxable", "total_cgst",
           "total_sgst", "total_igst", "total_gst", "grand_total", "amount_paid", "amount_due", "status"]
ITEM_KEYS = ["description", "item_details", "hsn_sac", "quantity", "unit", "unit_price", "discount_pct",
             "taxable_value", "gst_rate", "cgst_rate", "sgst_rate", "igst_rate", "cgst_amount", "sgst_amount",
             "igst_amount", "total_amount"]


def test_export_then_import_recreates_the_same_invoice():
    with swapped_database("inv_rt") as (app, raw, dep):
        seed_company(raw, "co-x", "Xenon Advisors LLP", gstin="24AAACX1234B1Z2")
        client = TestClient(app)
        h = headers(dep, "co-x-admin")

        made = client.post("/api/invoices", json=INVOICE, headers=h)
        assert made.status_code in (200, 201), made.text
        original = made.json()
        pay = client.post("/api/payments", headers=h, json={
            "invoice_id": original["id"], "amount": 5000, "payment_date": "2026-11-10",
            "payment_mode": "neft", "reference_no": "UTR123", "notes": "part payment"})
        assert pay.status_code in (200, 201), pay.text
        original = client.get(f"/api/invoices/{original['id']}", headers=h).json()

        exp = client.post("/api/invoices/export-full", json={"invoice_ids": [original["id"]]}, headers=h)
        assert exp.status_code == 200, exp.text
        wb = load_workbook(BytesIO(exp.content))
        assert {"Invoices", "Items", "Payments", "Info"} <= set(wb.sheetnames)
        inv_hdr = [c.value for c in wb["Invoices"][1]]
        row = dict(zip(inv_hdr, [c.value for c in wb["Invoices"][2]]))
        assert row["Company Name"] == "Xenon Advisors LLP" and row["Company GSTIN"] == "24AAACX1234B1Z2"
        assert row["Client GSTIN"] == "27AABCA1234F1Z5" and row["Invoice Date"] == "2026-11-05"
        items_hdr = [c.value for c in wb["Items"][1]]
        first_item = dict(zip(items_hdr, [c.value for c in wb["Items"][2]]))
        assert first_item["HSN/SAC"] == "998231" and first_item["Unit"] == "month"
        assert wb["Payments"].max_row == 2

        # Remove the original (and its payment), then import the file back.
        run(raw.payments.delete_many({}))
        run(raw.invoices.delete_many({}))
        prev = client.post("/api/invoices/import-full/preview", headers=h,
                           files={"file": ("export.xlsx", exp.content,
                                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        assert prev.status_code == 200, prev.text
        parsed = prev.json()
        assert parsed["stats"] == {"firms": 1, "clients": 1, "items": 2, "invoices": 1, "payments": 1}

        res = client.post("/api/invoices/import-full", headers=h, json={"invoices": parsed["invoices"]})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["invoices_imported"] == 1 and body["payments_imported"] == 1 and not body["errors"], body

        back = client.get("/api/invoices", headers=h, params={"page_size": 50}).json()
        rows = back.get("invoices") or back.get("items") or back
        assert len(rows) == 1
        again = client.get(f"/api/invoices/{rows[0]['id']}", headers=h).json()
        for k in COMPARE:
            assert again.get(k) == original.get(k), (k, original.get(k), again.get(k))
        assert again["company_id"] == "co-x"
        assert len(again["items"]) == 2
        for a, b in zip(original["items"], again["items"]):
            for k in ITEM_KEYS:
                assert (b.get(k) or None) == (a.get(k) or None), (k, a.get(k), b.get(k))

        # Importing the same file again does not create a duplicate.
        dup = client.post("/api/invoices/import-full", headers=h, json={"invoices": parsed["invoices"]}).json()
        assert dup["invoices_imported"] == 0 and dup["invoices_skipped"] == 1


def test_file_from_another_company_name_can_be_mapped():
    with swapped_database("inv_map") as (app, raw, dep):
        seed_company(raw, "co-y", "Yellow Ventures Pvt Ltd")
        client = TestClient(app)
        h = headers(dep, "co-y-admin")
        inv = {"ref": 1, "company_name": "Old Name Of Yellow", "invoice_no": "A-1", "invoice_type": "tax_invoice",
               "invoice_date": "2026-10-01", "client_name": "Zed", "status": "draft",
               "items": [{"description": "Audit", "hsn_sac": "998221", "quantity": 1, "unit_price": 1000, "gst_rate": 18}],
               "payments": []}
        unmapped = client.post("/api/invoices/import-full", headers=h, json={"invoices": [inv]}).json()
        assert unmapped["invoices_imported"] == 0 and "not found" in unmapped["errors"][0]
        mapped = client.post("/api/invoices/import-full", headers=h,
                             json={"invoices": [inv], "company_map": {"Old Name Of Yellow": "co-y"}}).json()
        assert mapped["invoices_imported"] == 1, mapped


def test_workbook_exported_by_final_taskosphere3_imports_faithfully():
    """fixtures/final_taskosphere3_full_export.xlsx was produced by Final-Taskosphere-3's own
    export code (one invoice, two items, one payment, its own design)."""
    from pathlib import Path
    content = (Path(__file__).parent / "fixtures" / "final_taskosphere3_full_export.xlsx").read_bytes()
    with swapped_database("inv_ft3") as (app, raw, dep):
        seed_company(raw, "co-p", "Prodigist Ventures LLP", gstin="24AAQFP1234K1ZX")
        client = TestClient(app)
        h = headers(dep, "co-p-admin")
        prev = client.post("/api/invoices/import-full/preview", headers=h,
                           files={"file": ("ft3.xlsx", content, "application/octet-stream")}).json()
        assert prev["stats"]["invoices"] == 1 and prev["stats"]["items"] == 2 and prev["stats"]["payments"] == 1
        # The other system's licence / ledger ids are not carried over.
        assert "license_id" not in (prev["invoices"][0].get("extra") or {})
        resp = client.post("/api/invoices/import-full", headers=h, json={"invoices": prev["invoices"]})
        assert resp.status_code == 200, resp.text
        res = resp.json()
        assert res["invoices_imported"] == 1 and res["payments_imported"] == 1 and not res["errors"], res
        inv = run(raw.invoices.find_one({"invoice_no": "FT3/26-27/045"}, {"_id": 0}))
        assert inv["company_id"] == "co-p"  # matched by company GSTIN
        assert (inv["client_gstin"], inv["client_pincode"], inv["invoice_date"]) == ("24AAKFS1234M1Z9", "395002", "2026-10-15")
        assert [i["hsn_sac"] for i in inv["items"]] == ["998231", "998232"]
        assert [i["unit"] for i in inv["items"]] == ["nos", "service"]
        assert (inv["total_cgst"], inv["total_sgst"], inv["grand_total"]) == (675, 675, 8850)
        assert (inv["amount_paid"], inv["amount_due"], inv["status"]) == (4000, 4850, "partially_paid")
        assert (inv["invoice_template"], inv["invoice_theme"], inv["invoice_custom_color"]) == ("prestige", "royal_purple", "#5B2C83")
        assert "license_id" not in inv and inv.get("journal_entry_id") != "je-1"
        pay = run(raw.payments.find_one({"invoice_id": inv["id"]}, {"_id": 0}))
        assert (pay["amount"], pay["payment_mode"], pay["reference_no"]) == (4000, "upi", "UPI99")
