"""Databridge reads the layouts real bills come in, never gets stuck on an error that was fixed, and gives a report with
the errors marked. The bills here are made up; each copies one way of printing that used to fail."""
import asyncio
import io

import pytest

pytest.importorskip("mongomock_motor")
pytest.importorskip("reportlab")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend import purchase_reader as pr  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402
from backend.tests.test_databridge_e2e import gstin  # noqa: E402

CO, FY = "dbl", "2026-27"
SELLER, BUYER, FAR = gstin("24AABCK1234F1Z"), gstin("24AABCA1234F1Z"), gstin("27AAACM4321K1Z")


def pdf(*pages):
    """pages: lists of (x, y from the top, text, size, bold)"""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842), invariant=1)
    for page in pages:
        for x, y, text, *rest in page:
            size, bold = (rest + [9, False])[:2] if rest else (9, False)
            c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            c.drawString(x, 842 - y, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def read(data, name="bill.pdf", own=None):
    return asyncio.run(pr.read_purchase_invoice(data, name, [], use_ai=False, own=own))


def zoho(no="INV-2627-901", buyer="LOTUS SAMPLE PRIVATE LIMITED"):
    return [(100, 40, "Sample Technology Private Limited", 12, True), (100, 55, "604, Business Center, Dumas Rd"), (100, 67, "Surat Gujarat 395007"),
            (100, 79, f"GSTIN {SELLER}"), (400, 79, "TAX INVOICE", 20), (40, 110, "#"), (170, 110, f": {no}", 9, True),
            (40, 123, "Invoice Date"), (170, 123, ": 15/12/2026", 9, True), (40, 136, "Due Date"), (170, 136, ": 15/12/2026", 9, True),
            (300, 110, "Place Of Supply"), (420, 110, ": Gujarat (24)", 9, True), (40, 160, "Bill To", 9, True), (300, 160, "Ship To", 9, True),
            (40, 175, buyer, 9, True), (300, 175, "Godown 4, Ring Road"), (40, 187, "G-3, CITY COMPLEX"), (40, 199, "Surat"), (40, 211, f"GSTIN {BUYER}"),
            (44, 240, "#", 8, True), (66, 240, "Item & Description", 8, True), (300, 240, "HSN/SAC", 8, True), (380, 240, "Qty", 8, True), (440, 240, "Rate", 8, True),
            (520, 240, "Amount", 8, True), (44, 255, "1", 8), (66, 255, "Custom Development", 8), (300, 255, "998313", 8), (375, 255, "100.00", 8),
            (430, 255, "1,000.00", 8), (510, 255, "1,00,000.00", 8), (44, 270, "2", 8), (66, 270, "Support", 8), (300, 270, "998316", 8), (380, 270, "5.00", 8),
            (430, 270, "5,000.00", 8), (515, 270, "25,000.00", 8), (420, 300, "Sub Total"), (510, 300, "1,25,000.00"), (420, 314, "CGST9 (9%)"),
            (515, 314, "11,250.00"), (420, 328, "SGST9 (9%)"), (515, 328, "11,250.00"), (420, 342, "Total", 9, True), (510, 342, "1,47,500.00", 9, True),
            (40, 342, "Indian Rupee One Lakh Forty-Seven Thousand Five Hundred Only")]


def test_number_beside_a_hash_sign_and_two_names_on_one_line():
    r = read(pdf(zoho()))
    assert (r["invoice_no"], r["invoice_date"], r["buyer_name"]) == ("INV-2627-901", "2026-12-15", "LOTUS SAMPLE PRIVATE LIMITED")
    assert (r["supplier_gstin"], r["buyer_gstin"], r["place_of_supply"]) == (SELLER, BUYER, "Gujarat")
    assert [(i["description"], i["hsn_sac"], i["quantity"], i["taxable_amount"]) for i in r["line_items"]] == [
        ("Custom Development", "998313", 100.0, 100000.0), ("Support", "998316", 5.0, 25000.0)]
    assert not [w for w in r["warnings"] if w["severity"] == "error"]


def test_value_printed_under_its_label_and_seller_gstin_at_the_foot():
    r = read(pdf([(250, 40, "CITY MART", 16, True), (40, 80, "ORCHID TRENDS LLP: 2nd Floor, Plot 118, Udhna"), (40, 92, f"GSTIN No: {BUYER}"),
                  (400, 80, "Invoice No."), (400, 92, "B - 36"), (480, 80, "Dated"), (480, 92, "31/10/2026"),
                  (40, 130, "Sr No"), (90, 130, "Product Name"), (300, 130, "HSN/SAC"), (360, 130, "Qty"), (400, 130, "Rate"), (450, 130, "GST %"), (510, 130, "Amount"),
                  (45, 145, "1"), (90, 145, "Red Floral Lehenga"), (300, 145, "9988"), (365, 145, "5"), (400, 145, "1250.00"), (455, 145, "5"), (515, 145, "6250"),
                  (40, 200, f"GSTIN No.: {SELLER}"), (430, 200, "Sub Total"), (510, 200, "6250.00"), (430, 215, "Central"), (475, 215, "2.50%"), (510, 215, "156.25"),
                  (430, 227, "Tax"), (430, 240, "State/UT"), (475, 240, "2.50%"), (510, 240, "156.25"), (430, 252, "Tax"), (430, 270, "Grand Total"), (510, 270, "6562.50"),
                  (40, 300, "For, CITY MART")]))
    assert (r["invoice_no"], r["invoice_date"]) == ("B-36", "2026-10-31")
    assert (r["supplier_name"], r["buyer_name"]) == ("CITY MART", "ORCHID TRENDS LLP")
    assert (r["supplier_gstin"], r["buyer_gstin"]) == (SELLER, BUYER)
    assert (r["taxable_amount"], r["cgst_amount"], r["grand_total"], len(r["line_items"])) == (6250.0, 156.25, 6562.5, 1)


def odoo(no, day, amount):
    half = round(amount * 0.09, 2)
    twice = lambda x, y, t, s=9: [(x, y, t, s), (x + 0.2, y, t, s)]                  # noqa: E731  bold made by printing twice
    money = lambda v: f"{v:,.2f}"                                                   # noqa: E731
    return [(320, 40, "Sample Community Private", 18), (450, 60, "Limited", 18), (430, 80, f"GSTIN: {SELLER}"), (330, 110, f"Tax Invoice {no}", 20),
            (40, 150, "ATELIER SAMPLE"), (40, 162, "17-A, AROGYA NAGAR"), (40, 174, "Surat 395001"), (40, 186, f"GSTIN: {BUYER}"),
            *twice(40, 215, "Invoice Date"), (40, 228, day), (45, 260, "Description"), (250, 260, "HSN/SAC"), (330, 260, "Quantity"), (400, 260, "Unit Price"), (520, 260, "Amount"),
            (45, 275, "Training"), (250, 275, "999293"), (340, 275, "1.00"), (400, 275, money(amount)), (515, 275, money(amount)),
            (380, 320, "Untaxed Amount"), (515, 320, money(amount)), (380, 334, "SGST/UTGST"), (515, 334, money(half)), (380, 348, "CGST"), (515, 348, money(half)),
            *twice(380, 362, "Total"), *twice(510, 362, money(round(amount + 2 * half, 2)))]


def test_bold_printed_twice_and_number_in_the_title():
    r = read(pdf(odoo("INV/26-27/0004", "14/10/2026", 140000.0)))
    assert (r["invoice_no"], r["invoice_date"], r["supplier_name"], r["buyer_name"]) == (
        "INV/26-27/0004", "2026-10-14", "Sample Community Private Limited", "ATELIER SAMPLE")
    assert (r["taxable_amount"], r["cgst_amount"], r["grand_total"], r["reconciled"]) == (140000.0, 12600.0, 165200.0, True)


def test_shipping_after_the_tax_and_an_order_number_for_want_of_an_invoice_number():
    r = read(pdf([(40, 40, "Invoice", 16), (450, 40, "Order #KITCHEN-1032"), (450, 52, "October 4, 2026"), (40, 60, "From"), (40, 72, "Sample Pantry"), (40, 84, "Ghod Dod Road"),
                  (220, 72, "Bill to"), (220, 84, "Zeba Khan"), (400, 72, "Ship to"), (400, 84, "Zeba Khan"), (40, 150, "Qty"), (100, 150, "Item"), (500, 150, "Price"),
                  (40, 165, "1"), (100, 165, "Sabji Masala - 100g"), (490, 165, "Rs. 300.00"), (40, 180, "1"), (100, 180, "Chilli Powder - 100g"), (490, 180, "Rs. 200.00"),
                  (400, 200, "Subtotal"), (490, 200, "Rs. 500.00"), (400, 215, "Tax"), (490, 215, "Rs. 25.00"), (400, 230, "Shipping"), (490, 230, "Rs. 99.00"),
                  (400, 245, "Total"), (490, 245, "Rs. 624.00")]))
    assert (r["invoice_no"], r["supplier_name"], r["buyer_name"]) == ("KITCHEN-1032", "Sample Pantry", "Zeba Khan")
    assert r["charges"] == [{"label": "Shipping", "amount": 99.0}] and r["taxable_amount"] == 599.0 and r["grand_total"] == 624.0
    assert sum(i["taxable_amount"] for i in r["line_items"]) == 500.0
    assert any(w["code"] == "order_number_used" for w in r["warnings"])


def test_item_rows_that_do_not_add_up_are_left_out():
    page = [row if row[2] != "25,000.00" else (515, 270, "26,000.00", 8) for row in zoho()]
    page = [row if row[2] != "5,000.00" else (430, 270, "5,200.00", 8) for row in page]
    assert not read(pdf(page)).get("line_items")


def test_total_in_words_with_a_slip_does_not_block_a_bill_that_adds_up():
    page = [row if "Forty-Seven" not in row[2] else (40, 342, "Rupees One Lakh Forty-Two Thousand Five Hundred Only") for row in zoho()]
    hit = [w for w in read(pdf(page))["warnings"] if w["code"] == "words_mismatch"]
    assert [w["severity"] for w in hit] == ["warn"]


# ------------------------------------------------------------------ through the real routes


@pytest.fixture(scope="module")
def env():
    with swapped_database("databridge_layouts") as e:
        raw = e[1]
        seed_company(raw, CO, "Layouts Co")
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        run(raw.clients.insert_one({"id": "s1", "company_id": CO, "company_name": "Sample Technology Private Limited", "gstin": SELLER, "state": "Gujarat"}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env):
    return headers(env[2], f"{CO}-admin")


def up(api, env, data, name="a.pdf", mime="application/pdf", **form):
    f = {"client_id": "s1", "kind": "sales", "fy": FY, "mode": "item", "use_ai": "false", **form}
    r = api.post("/api/databridge/documents/upload", files={"file": (name, data, mime)}, data=f, headers=H(env))
    assert r.status_code == 200, r.text
    return r.json()


def test_a_well_read_sales_bill_is_ready_at_once_with_its_items(api, env):
    d = up(api, env, pdf(zoho()))["document"]
    assert (d["status"], d["mode"], d["invoice_no"], d["party_name"]) == ("ready", "item", "INV-2627-901", "LOTUS SAMPLE PRIVATE LIMITED")


def test_typing_the_missing_number_clears_its_error(api, env):
    page = [row for row in zoho(no="X", buyer="MAPLE SAMPLE") if row[2] not in ("#", ": X")]
    d = up(api, env, pdf(page), name="nonumber.pdf")["document"]
    assert d["status"] == "needs_review" and any(i["code"] == "missing_invoice_no" for i in d["issues"])
    url = f"/api/databridge/documents/{d['id']}"
    assert api.post("/api/databridge/documents/confirm", json={"ids": [d["id"]]}, headers=H(env)).json()["confirmed"] == 0       # still missing
    saved = api.patch(url, json={"invoice_no": "INV-9"}, headers=H(env)).json()
    assert saved["saved_ok"] and not [w for w in saved["warnings"] if w["severity"] == "error"] and saved["hand_fields"] == ["invoice_no"]
    assert api.patch(url, json={"confirm": True}, headers=H(env)).json()["status"] == "ready"


def test_an_invoice_stuck_since_before_can_be_marked_checked_or_read_again(api, env):
    d = up(api, env, pdf(zoho(no="INV-77", buyer="CEDAR SAMPLE PVT LTD")), name="stuck.pdf")["document"]
    stuck = {"code": "missing_invoice_no", "field": "invoice_no", "severity": "error", "message": "Invoice number could not be read"}
    # as the old reader left it: the number typed in by a person, the error still there
    run(env[1].databridge_documents.update_one({"id": d["id"]}, {"$set": {"status": "needs_review", "invoice_no": "HAND-1", "warnings": [stuck]}}))
    assert api.post("/api/databridge/documents/confirm", json={"ids": [d["id"]]}, headers=H(env)).json()["confirmed"] == 1
    run(env[1].databridge_documents.update_one({"id": d["id"]}, {"$set": {"status": "needs_review", "invoice_no": "HAND-1", "party_name": "", "warnings": [stuck]}}))
    again = api.post(f"/api/databridge/documents/{d['id']}/reread", headers=H(env)).json()["document"]
    assert (again["invoice_no"], again["party_name"], again["status"]) == ("HAND-1", "CEDAR SAMPLE PVT LTD", "ready")          # typed in: kept


def test_two_invoices_in_one_pdf_become_two(api, env):
    data = pdf(odoo("INV/26-27/0004", "14/10/2026", 1000.0), odoo("INV/26-27/0005", "21/10/2026", 2000.0))
    r = up(api, env, data, name="october.pdf")
    assert r["count"] == 2 and [d["invoice_no"] for d in r["documents"]] == ["INV/26-27/0004", "INV/26-27/0005"]
    assert [d["total"] for d in r["documents"]] == [1180.0, 2360.0]
    from pypdf import PdfReader
    one = api.get(f"/api/databridge/documents/{r['documents'][1]['id']}/file", headers=H(env))
    assert len(PdfReader(io.BytesIO(one.content)).pages) == 1
    assert up(api, env, data, name="october.pdf")["duplicate"] is True


def test_original_and_duplicate_copies_are_one_invoice(api, env):
    r = up(api, env, pdf(zoho(no="INV-500"), zoho(no="INV-500")), name="copies.pdf")
    assert r["count"] == 1 and r["document"]["taxable"] == 125000.0


def test_word_invoice_is_read_and_shown_as_pdf(api, env):
    import shutil
    if not shutil.which("soffice"):
        pytest.skip("LibreOffice is not installed here")
    from docx import Document
    d = Document()
    d.add_paragraph("Sample Technology Private Limited")
    d.add_paragraph(f"GSTIN: {SELLER}")
    d.add_paragraph("TAX INVOICE")
    d.add_paragraph("Invoice No: OW/2026-27/23")
    d.add_paragraph("Date: 01-11-2026")
    d.add_paragraph("To, (Customer Details)")
    d.add_paragraph("COATS SAMPLE PVT LTD")
    d.add_paragraph(f"GSTIN : {FAR}")
    for a, b in (("Gross Amount", "75000.00"), ("IGST (18%)", "13500.00"), ("TOTAL", "88500.00")):
        d.add_paragraph(f"{a}    {b}")
    buf = io.BytesIO()
    d.save(buf)
    r = up(api, env, buf.getvalue(), name="bill.docx", mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")["document"]
    assert (r["invoice_no"], r["party_name"], r["party_gstin"], r["total"], r["gst"]) == ("OW/2026-27/23", "COATS SAMPLE PVT LTD", FAR, 88500.0, 13500.0)
    assert api.get(f"/api/databridge/documents/{r['id']}/file", headers=H(env)).content.startswith(b"%PDF")


def test_a_damaged_word_file_is_kept_to_be_filled_by_hand(api, env):
    d = up(api, env, b"not a word file", name="broken.docx", mime="application/msword")["document"]
    full = api.get(f"/api/databridge/documents/{d['id']}", headers=H(env)).json()
    assert d["status"] == "needs_review" and any(w["code"] == "read_failed" for w in full["warnings"])


def test_report_has_every_invoice_and_marks_the_errors_yellow(api, env):
    body = {"client_id": "s1", "kind": "sales", "fy": FY}
    r = api.post("/api/databridge/documents/report", json=body, headers=H(env))
    assert r.status_code == 200 and "report.xlsx" in r.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(r.content))["Invoices"]
    head = [c.value for c in ws[5]]
    col = {h: i for i, h in enumerate(head)}
    rows = {row[col["File"]].value: row for row in ws.iter_rows(min_row=6) if row[col["File"]].value}
    yellow = lambda cell: cell.fill.fill_type == "solid" and str(cell.fill.fgColor.rgb).endswith("FFFF00")            # noqa: E731
    broken, good = rows["broken.docx"], rows["a.pdf"]
    assert all(yellow(broken[col[h]]) for h in ("Customer", "Invoice no.", "Invoice date", "Invoice total", "File", "What to check"))
    assert "could not be" in broken[col["What to check"]].value and "API_KEY" not in broken[col["What to check"]].value
    assert not any(yellow(c) for c in good) and good[col["Invoice total"]].value == 147500.0
    total = api.get(f"/api/databridge/documents?client_id=s1&kind=sales&fy={FY}", headers=H(env)).json()["counts"]["total"]
    assert len(rows) == total                                                        # ready or not, all of them
    one = [d["id"] for d in api.get(f"/api/databridge/documents?client_id=s1&kind=sales&q=INV-500", headers=H(env)).json()["documents"]]
    small = load_workbook(io.BytesIO(api.post("/api/databridge/documents/report", json={**body, "ids": one}, headers=H(env)).content))
    assert small["Invoices"]["A7"].value is None and small["Items"]["D2"].value == "Custom Development"
    assert api.post("/api/databridge/documents/report", json={**body, "kind": "purchase"}, headers=H(env)).status_code == 400


def test_whole_rupee_amounts_and_a_pin_code_is_never_the_total():
    def bill(total):
        return pdf([(40, 40, "Sample Consulting Group", 14, True), (40, 55, f"GSTIN: {SELLER}"), (40, 90, "To, (Customer Details)", 9, True), (40, 102, "COATS SAMPLE PVT LTD", 9, True),
                    (40, 114, "VILL. MOLVAN, SURAT, GUJARAT-"), (40, 128, "394110", 14), (350, 90, "Invoice No."), (450, 90, "OW/2026-27/23"), (350, 104, "Date:-"), (450, 104, "01-11-2026"),
                    (40, 200, "Sr. No."), (120, 200, "Description of Service"), (450, 200, "Total"), (45, 215, "1"), (120, 215, "Being amount raised towards consulting"),
                    (350, 235, "Gross Amount"), (450, 235, "75000"), (350, 250, "SGST (9%)"), (455, 250, "6750"), (350, 265, "CGST (9%)"), (455, 265, "6750"), *total,
                    (350, 330, "For Sample Consulting Group")])
    r = read(bill([(350, 285, "TOTAL"), (450, 285, "88500")]))
    assert (r["taxable_amount"], r["cgst_amount"], r["sgst_amount"], r["grand_total"], r["reconciled"]) == (75000.0, 6750.0, 6750.0, 88500.0, True)
    assert [i["description"] for i in r["line_items"]] == ["Being amount raised towards consulting"]
    assert read(bill([]))["grand_total"] != 394110.0


def test_a_total_without_a_taxable_value_stays_an_error(api, env):
    page = [(40, 40, "Sample Technology Private Limited", 12, True), (40, 60, f"GSTIN {SELLER}"), (40, 80, "TAX INVOICE"), (40, 100, "Invoice No: Z-1"), (40, 115, "Invoice Date: 15/12/2026"),
            (40, 130, "Bill To", 9, True), (40, 142, "LONELY TOTAL LLP"), (40, 200, "CGST 90.00"), (40, 212, "SGST 90.00"), (40, 230, "Grand Total 5,000.00")]
    d = up(api, env, pdf(page), name="nosum.pdf")["document"]
    assert d["status"] == "needs_review" and any(i["code"] == "totals_mismatch" and i["severity"] == "error" for i in d["issues"])
    url = f"/api/databridge/documents/{d['id']}"
    assert api.patch(url, json={"confirm": True}, headers=H(env)).json()["saved_ok"] is False
    assert api.patch(url, json={"taxable": 4820.0, "confirm": True}, headers=H(env)).json()["saved_ok"] is True


# ------------------------------------------------------------------ place of supply, and missing numbers


def test_state_is_told_from_any_way_of_writing_it():
    from backend.databridge_checks import state_code
    assert [state_code(t) for t in ("Gujarat", "24-Gujarat", "Gujarat (24)", "24", "3 - Punjab", "SERILINGAMPALLY-(TELANGANA)", "Jammu and Kashmir", SELLER, "", "Dubai")] == [
        "24", "24", "24", "24", "03", "36", "01", "24", "", ""]


def test_gst_type_is_judged_by_the_place_of_supply():
    from backend.databridge_checks import gst_type_problem
    sale = {"kind": "sales", "own_state": "24", "place_of_supply": "Gujarat"}
    assert "CGST + SGST is expected" in gst_type_problem({**sale, "igst": 90})["message"]
    assert gst_type_problem({**sale, "cgst": 45, "sgst": 45}) is None
    far = {**sale, "place_of_supply": "Karnataka"}
    assert "IGST is expected" in gst_type_problem({**far, "cgst": 45, "sgst": 45})["message"] and gst_type_problem({**far, "igst": 90}) is None
    assert gst_type_problem(far) is None and gst_type_problem({**sale, "place_of_supply": "", "igst": 90}) is None
    buy = {"kind": "purchase", "party_gstin": FAR, "own_state": "24", "place_of_supply": "Gujarat"}        # from Maharashtra to Gujarat
    assert gst_type_problem({**buy, "igst": 90}) is None and gst_type_problem({**buy, "cgst": 45, "sgst": 45})


def test_missing_numbers_in_a_series():
    from backend.databridge_checks import missing_numbers
    found = missing_numbers(["INV-2627-031", "INV-2627-033", "inv-2627-036", "INV-2627-036", "12/26-27", "14/26-27", "7", "", None, "CN-1", "CN-900"], "2026-27")
    assert [(g["series"], [(m["from"], m["to"], m["count"]) for m in g["missing"]]) for g in found] == [
        ("…/26-27", [("13/26-27", "13/26-27", 1)]), ("INV-2627-…", [("INV-2627-032", "INV-2627-032", 1), ("INV-2627-034", "INV-2627-035", 2)])]
    assert missing_numbers(["HH/INV/26-27/009", "HH/INV/26-27/010", "HH/INV/26-27/011"], "2026-27") == []


def test_mismatch_waits_for_a_look_and_goes_when_corrected(api, env):
    page = [(x, y, t.replace("Gujarat (24)", "Karnataka (29)"), *r) for x, y, t, *r in zoho(no="POS-031", buyer="PLACE SAMPLE LLP")]
    d = up(api, env, pdf(page), name="pos.pdf")["document"]
    url = f"/api/databridge/documents/{d['id']}"
    codes = lambda j: [w["code"] for w in j["warnings"] if w["severity"] == "warn"]                                   # noqa: E731
    assert d["status"] == "needs_review" and codes(api.get(url, headers=H(env)).json()) == ["pos_gst_mismatch"]
    ws = load_workbook(io.BytesIO(api.post("/api/databridge/documents/report", json={"client_id": "s1", "kind": "sales", "fy": FY, "ids": [d["id"]]}, headers=H(env)).content))["Invoices"]
    row = {h.value: c for h, c in zip(ws[5], ws[6])}
    marked = [h for h, c in row.items() if c.fill.fill_type == "solid"]
    assert marked == ["Status", "Place of supply", "CGST", "SGST", "What to check"]
    assert codes(api.patch(url, json={"place_of_supply": "Kerala"}, headers=H(env)).json()) == ["pos_gst_mismatch"]
    assert codes(api.patch(url, json={"place_of_supply": "Gujarat"}, headers=H(env)).json()) == []


def test_gaps_are_shown_for_sales_and_written_in_the_report(api, env):
    up(api, env, pdf(zoho(no="POS-033", buyer="SERIES SAMPLE LLP")), name="series.pdf")
    listed = api.get(f"/api/databridge/documents?client_id=s1&kind=sales&fy={FY}&q=zzz", headers=H(env)).json()               # whatever is searched for
    gap = next(g for g in listed["gaps"] if g["series"] == "POS-…")
    assert gap["missing"] == [{"from": "POS-032", "to": "POS-032", "count": 1}]
    assert api.get(f"/api/databridge/documents?client_id=s1&kind=purchase&fy={FY}", headers=H(env)).json()["gaps"] == []
    wb = load_workbook(io.BytesIO(api.post("/api/databridge/documents/report", json={"client_id": "s1", "kind": "sales", "fy": FY}, headers=H(env)).content))
    rows = [[c.value for c in r] for r in wb["Missing numbers"].iter_rows(min_row=2)]
    assert ["POS-…", "POS-032", "POS-032", 1] in [r[:4] for r in rows] and "missing" in wb["Invoices"]["A2"].value
