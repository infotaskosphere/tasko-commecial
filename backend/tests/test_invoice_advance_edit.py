"""An advance entered on an invoice by mistake can be corrected: the last value saved is the one that counts, also
after the invoice was created (setting it to 0 removes the advance payment)."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

INVOICE = {
    "invoice_type": "tax_invoice", "company_id": "co-adv", "client_name": "Canvas International",
    "invoice_no": "INV/26-27/098", "invoice_date": "2026-12-23", "due_date": "2027-01-22",
    "items": [{"description": "Consultancy", "quantity": 1, "unit_price": 9250, "gst_rate": 0}],
    "discount_amount": 250, "advance_received": 250, "status": "sent",
}


def test_advance_changed_after_the_invoice_was_made():
    with swapped_database("inv_adv") as (app, raw, dep):
        seed_company(raw, "co-adv", "MS Advisory Services LLP")
        client = TestClient(app)
        h = headers(dep, "co-adv-admin")
        inv = client.post("/api/invoices", json=INVOICE, headers=h).json()
        assert inv["grand_total"] == 9000 and inv["amount_paid"] == 250 and inv["amount_due"] == 8750
        # a separate receipt recorded later is never touched by the advance box
        client.post("/api/payments", headers=h, json={"invoice_id": inv["id"], "amount": 1000, "payment_date": "2026-12-24",
                                                      "payment_mode": "neft", "reference_no": "UTR1"})

        def save(adv):
            body = {**INVOICE, "advance_received": adv}
            r = client.put(f"/api/invoices/{inv['id']}", json=body, headers=h)
            assert r.status_code == 200, r.text
            return client.get(f"/api/invoices/{inv['id']}", headers=h).json()

        after = save(0)                                    # entered by mistake: removed
        assert after["amount_paid"] == 1000 and after["amount_due"] == 8000
        assert run(raw.payments.count_documents({"invoice_id": inv["id"], "payment_mode": "advance"})) == 0
        after = save(400)                                  # the last value saved counts
        assert after["amount_paid"] == 1400 and after["amount_due"] == 7600
        after = save(300)
        assert after["amount_paid"] == 1300
        assert run(raw.payments.count_documents({"invoice_id": inv["id"], "payment_mode": "advance"})) == 1
        # saving again without touching the advance changes nothing
        assert save(300)["amount_paid"] == 1300
