"""GST Sphere → E-Invoice (free bulk-upload route): create → check → bulk JSON → portal results → IRN,
plus the 30-day tracker, GSTR-1 check, supplier QR verification, GSTIN monitor and status board."""
import base64
import io
import json
from datetime import date, timedelta

import httpx
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from backend.gst_annual import einvoice_core as C  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

SELLER = "27AAACT2882H1Z7"   # seed_company's GSTIN (Maharashtra)
BUYER_MH = "27AABCB1234C1Z5"
BUYER_GJ = "24AABCG5678D1Z2"
API = "/api/gst-annual/einvoice"


@pytest.fixture
def env():
    with swapped_database("gst_einvoice") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha Traders")
        run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {
            "modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        run(raw.companies.update_one({"id": "co-a"}, {"$set": {
            "address": "12 Market Road", "city": "Pune", "pincode": "411001", "state_code": "27"}}))
        run(raw.clients.insert_one({"id": "cl-b", "company_name": "Beta Pvt Ltd", "gstin": BUYER_MH,
                                    "gst_address": "5 Ring Road", "gst_city": "Mumbai", "gst_pin": "400001",
                                    "company_id": "co-a"}))
        run(raw.clients.insert_one({"id": "cl-g", "company_name": "Gamma LLP", "gstin": BUYER_GJ,
                                    "address": "9 CG Road", "city": "Ahmedabad", "pincode": "380009",
                                    "company_id": "co-a"}))
        yield TestClient(app), raw, headers(dep, "co-a-admin")


def _sheet(rows):
    wb = Workbook()
    ws = wb.active
    ws.append([c for c, _ in C.TEMPLATE_COLUMNS])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _row(no, gstin, desc, hsn, svc, qty, unit, price, rate, dt=None, typ="INV", total=""):
    dt = dt or date.today().strftime("%d-%m-%Y")
    return [typ, no, dt, "B2B", "N", gstin, "", "", "", "", "", desc, hsn, svc, qty, unit, price, 0, rate, 0, 0, total]


def test_excel_to_irn_full_cycle(env):
    client, raw, h = env
    xlsx = _sheet([
        _row("INV/101", BUYER_MH, "Audit fee", "998221", "Y", 1, "", 10000, 18),          # intra-state, services
        _row("INV/102", BUYER_GJ, "Cartons", "48191010", "N", 10, "pcs", 105.5, 12),       # inter-state, goods
        _row("INV/102", BUYER_GJ, "Tape", "39191000", "N", 5, "nos", 40, 18),              # 2nd item, same invoice
        _row("0BAD", BUYER_MH, "x", "998221", "Y", 1, "", 100, 18),                         # bad document number
    ])
    r = client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                    files={"file": ("sales.xlsx", xlsx)})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3

    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h).json()["docs"]}
    a, b, bad = docs["INV/101"], docs["INV/102"], docs["0BAD"]
    # buyer details came from the Clients master
    assert a["buyer"]["lgl_nm"] == "Beta Pvt Ltd" and a["buyer"]["pin"] == "400001" and a["buyer"]["pos"] == "27"
    assert a["status"] == "ready" and a["totals"]["cgst"] == 900 and a["totals"]["sgst"] == 900 and a["totals"]["igst"] == 0
    assert b["status"] == "ready" and len(b["items"]) == 2 and b["items"][0]["unit"] == "PCS"
    assert b["totals"]["igst"] == round(1055 * 0.12 + 200 * 0.18, 2) and b["totals"]["cgst"] == 0
    assert bad["status"] == "invalid" and any("cannot start with 0" in e for e in bad["errors"])

    # bulk JSON for the portal: only ready ones, INV-01 v1.1 shape
    r = client.post(f"{API}/export", headers=h, json={"doc_ids": [a["id"], b["id"], bad["id"]]})
    assert r.status_code == 200, r.text
    assert r.headers["X-Exported-Count"] == "2" and r.headers["X-Skipped-Count"] == "1"
    payload = json.loads(r.content)
    assert [p["DocDtls"]["No"] for p in payload] == ["INV/101", "INV/102"]
    p0 = payload[0]
    assert p0["Version"] == "1.1" and p0["SellerDtls"]["Gstin"] == SELLER and p0["SellerDtls"]["Pin"] == 411001
    assert p0["BuyerDtls"]["Pos"] == "27" and p0["ValDtls"]["TotInvVal"] == 11800
    assert p0["ItemList"][0]["IsServc"] == "Y" and "Unit" not in p0["ItemList"][0]
    assert payload[1]["ItemList"][0]["Unit"] == "PCS"

    # the portal's result Excel after Bulk Upload: one IRN, one error
    irn = "a" * 64
    wb = Workbook()
    ws = wb.active
    ws.append(["Sl No", "Document Type", "Document No", "Document Date", "IRN", "Ack No", "Ack Date", "Status", "Error Details"])
    ws.append([1, "INV", "INV/101", date.today().strftime("%d/%m/%Y"), irn, 112010000000001,
               date.today().strftime("%Y-%m-%d") + " 10:00:00", "Success", ""])
    ws.append([2, "INV", "INV/102", date.today().strftime("%d/%m/%Y"), "", "", "", "Error", "2150: Duplicate IRN"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(f"{API}/import-results", headers=h, data={"seller_gstin": SELLER},
                    files=[("files", ("result.xlsx", buf.getvalue()))])
    assert r.status_code == 200, r.text
    assert r.json()["registered"] == 1 and r.json()["failed"] == 1
    a2 = client.get(f"{API}/docs/{a['id']}", headers=h).json()
    assert a2["status"] == "registered" and a2["irn"] == irn and a2["ack_no"] == "112010000000001"
    b2 = client.get(f"{API}/docs/{b['id']}", headers=h).json()
    assert b2["status"] == "failed" and "Duplicate" in b2["portal_error"]

    # registered documents are locked; re-importing the same sheet skips them
    assert client.put(f"{API}/docs/{a['id']}", headers=h, json={"doc_no": "X1"}).status_code == 409
    r = client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                    files={"file": ("sales.xlsx", xlsx)})
    assert any(s["doc_no"] == "INV/101" for s in r.json()["skipped"])

    # cancel (within 24h) is recorded
    r = client.post(f"{API}/docs/{a['id']}/cancel", headers=h, json={"reason": "2", "remark": "typo"})
    assert r.status_code == 200 and r.json()["doc"]["status"] == "cancelled" and r.json()["warning"] is None


def test_finix_invoices_and_signed_json_write_back(env):
    client, raw, h = env
    today = date.today().isoformat()
    run(raw.invoices.insert_one({
        "id": "inv-1", "company_id": "co-a", "invoice_type": "tax_invoice", "invoice_no": "FX-7", "invoice_date": today,
        "status": "sent", "client_name": "Gamma LLP", "client_gstin": BUYER_GJ, "client_pincode": "380009",
        "client_state_code": "24", "client_address": "9 CG Road", "grand_total": 1180,
        "items": [{"description": "Consulting", "hsn_sac": "998311", "quantity": 1, "unit": "service", "unit_price": 1000,
                   "taxable_value": 1000, "gst_rate": 18, "igst_amount": 180, "cgst_amount": 0, "sgst_amount": 0}]}))
    run(raw.invoices.insert_one({"id": "inv-b2c", "company_id": "co-a", "invoice_type": "tax_invoice", "invoice_no": "FX-8",
                                 "invoice_date": today, "status": "sent", "client_name": "Walk-in", "client_gstin": "",
                                 "grand_total": 500, "items": []}))
    # tracker shows the Finix invoice as not created yet (band 10plus -> 30-day state)
    client.put(f"{API}/settings/band", headers=h, json={"seller_gstin": SELLER, "aato_band": "10plus"})
    t = client.get(f"{API}/tracker", headers=h).json()
    assert any(r["doc_no"] == "FX-7" and r["status"] == "not_created" and r["state"] == "ok" for r in t["rows"])

    r = client.post(f"{API}/from-finix", headers=h, json={"company_id": "co-a"})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1 and r.json()["b2c_skipped"] == 1
    d = client.get(f"{API}/docs", headers=h).json()["docs"][0]
    assert d["status"] == "ready", d["errors"]
    assert d["totals"]["igst"] == 180 and d["totals"]["tot_inv_val"] == 1180 and d["buyer"]["loc"] == "Ahmedabad"

    # signed e-invoice JSON as downloaded from the portal (SignedInvoice JWT payload carries the document)
    irn = "b" * 64
    inner = {"Irn": irn, "AckNo": 162010000000777, "AckDt": f"{today} 11:00:00",
             "DocDtls": {"Typ": "INV", "No": "FX-7", "Dt": date.today().strftime("%d/%m/%Y")},
             "SellerDtls": {"Gstin": SELLER}}
    import base64

    def b64(o):
        return base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")

    signed = f"{b64({'alg': 'RS256'})}.{b64({'data': json.dumps(inner), 'iss': 'NIC'})}.sig"
    body = json.dumps([{"SignedInvoice": signed, "SignedQRCode": "qr.token.here", "Status": "ACT"}]).encode()
    r = client.post(f"{API}/import-results", headers=h, files=[("files", ("signed.json", body))])
    assert r.json()["registered"] == 1, r.text
    inv = run(raw.invoices.find_one({"id": "inv-1"}))
    assert inv["einvoice"]["irn"] == irn and inv["einvoice"]["status"] == "registered"
    # once it has an IRN it leaves the tracker
    assert not any(r["doc_no"] == "FX-7" for r in client.get(f"{API}/tracker", headers=h).json()["rows"])


def test_thirty_day_rule_and_band(env):
    client, raw, h = env
    old = (date.today() - timedelta(days=40)).strftime("%d-%m-%Y")
    xlsx = _sheet([_row("OLD/1", BUYER_MH, "Fee", "998221", "Y", 1, "", 1000, 18, dt=old)])
    client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                files={"file": ("s.xlsx", xlsx)})
    d = client.get(f"{API}/docs", headers=h).json()["docs"][0]
    assert d["status"] == "ready"  # turnover band unknown -> no 30-day block yet
    client.put(f"{API}/settings/band", headers=h, json={"seller_gstin": SELLER, "aato_band": "10plus"})
    d = client.get(f"{API}/docs", headers=h).json()["docs"][0]
    assert d["status"] == "invalid" and any("30 days" in e for e in d["errors"])
    t = client.get(f"{API}/tracker", headers=h).json()
    assert t["summary"]["overdue"] == 1


def test_verify_supplier_qr_with_irp_key(env):
    client, raw, h = env
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    data = {"SellerGstin": BUYER_GJ, "BuyerGstin": SELLER, "DocNo": "S-55", "DocTyp": "INV", "DocDt": "01/12/2026",
            "TotInvVal": 5900, "ItemCnt": 1, "MainHsnCode": "998311", "Irn": "c" * 64, "IrnDt": "2026-12-01 10:00:00"}
    token = jwt.encode({"data": json.dumps(data), "iss": "NIC"}, key, algorithm="RS256")
    run(raw.purchase_invoices.insert_one({"id": "pi-1", "supplier_gstin": BUYER_GJ, "invoice_no": "s-55", "grand_total": 5900, "company_id": "co-a"}))

    r = client.post(f"{API}/verify-qr", headers=h, json={"qr": token}).json()
    assert r["verified"] is None and r["details"]["doc_no"] == "S-55" and r["purchase_match"]["same_total"] is True

    assert client.post(f"{API}/irp-keys", headers=h, files={"file": ("irp.pem", pem)}).status_code == 200
    r = client.post(f"{API}/verify-qr", headers=h, json={"qr": token}).json()
    assert r["verified"] is True and "Genuine" in r["verdict"]

    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({"data": json.dumps(data), "iss": "NIC"}, other, algorithm="RS256")
    assert client.post(f"{API}/verify-qr", headers=h, json={"qr": forged}).json()["verified"] is False
    assert client.post(f"{API}/verify-qr", headers=h, json={"qr": "not-a-qr"}).status_code == 400


def test_gstin_monitor_and_status_board(env, monkeypatch):
    client, raw, h = env
    calls = {"n": 0}

    async def fake_lookup(g, force_refresh=False):
        calls["n"] += 1
        return {"gstin": g, "status_confirmed": True, "legal_name": "X", "status": "Cancelled" if g == BUYER_GJ else "Active"}

    import backend.free_gst_api as F
    monkeypatch.setattr(F, "lookup_gstin_details", fake_lookup)
    r = client.post(f"{API}/gstin-monitor/run", headers=h, json={"limit": 10}).json()
    assert r["checked"] == 2 and r["confirmed"] == 2
    m = client.get(f"{API}/gstin-monitor", headers=h).json()
    assert m["summary"]["not_active"] == 1 and m["rows"][0]["gstin"] == BUYER_GJ  # problems first

    board = client.get(f"{API}/status-board", headers=h).json()
    names = {r["gstin"]: r for r in board["rows"]}
    assert BUYER_MH in names and SELLER in names and names[BUYER_GJ]["gstin_status"] == "Cancelled"


def test_gstr1_check_without_and_with_gstr1(env):
    client, raw, h = env
    period = date.today().strftime("%Y-%m")
    r = client.get(f"{API}/gstr1-check", headers=h, params={"seller_gstin": SELLER, "period": period}).json()
    assert r["gstr1_available"] is False and r["hint"]
    # a registered e-invoice + GSTR-1 data from a GSTR-9 workspace with one invoice missing an IRN
    run(raw.gst_einvoice_docs.insert_one({"id": "e1", "company_id": "co-a", "seller": {"gstin": SELLER}, "doc_type": "INV", "doc_no": "INV/5",
                                          "doc_date": f"{period}-03", "status": "registered", "irn": "d" * 64,
                                          "buyer": {"lgl_nm": "Beta"}, "totals": {"ass_val": 1000, "igst": 0, "cgst": 90,
                                                                                    "sgst": 90}}))
    run(raw.gst_annual_returns.insert_one({"id": "ret-1", "company_id": "co-a", "gstin": SELLER, "fy": "2026-27"}))
    from backend.gst_annual import parsers as P
    recs = [P._rec("gstr1", period=period.replace("-", "")[4:] + period[:4], cat="B2B", gstin=BUYER_MH, inv_no="INV/5",
                   date=f"{period}-03", txval=1000, camt=90, samt=90),
            P._rec("gstr1", cat="B2B", gstin=BUYER_GJ, inv_no="INV/6", date=f"{period}-04", txval=500, iamt=90)]
    run(raw.gst_annual_records.insert_one({"id": "ret-1:0", "company_id": "co-a", "return_id": "ret-1", "doc_id": "x", "seq": 0, "records": recs}))
    r = client.get(f"{API}/gstr1-check", headers=h, params={"seller_gstin": SELLER, "period": period}).json()
    assert r["gstr1_available"] and r["matched"] == 1
    assert [x["doc_no"] for x in r["in_gstr1_without_irn"]] == ["INV/6"]
    assert client.get(f"{API}/gstr1-check", headers=h, params={"seller_gstin": SELLER, "period": "bad"}).status_code == 400


def test_template_downloads_and_round_trips(env):
    client, raw, h = env
    r = client.get(f"{API}/template", headers=h)
    assert r.status_code == 200
    docs, problems = C.parse_excel("t.xlsx", r.content)
    assert len(docs) == 1 and not problems


def test_other_licence_cannot_see_or_use_documents():
    with swapped_database("gst_einvoice_tenant") as (app, raw, dep):
        seed_company(raw, "co-a", "A")
        seed_company(raw, "co-b", "B", gstin="24AAACB9999K1Z3")
        for co in ("co-a", "co-b"):
            run(raw.commercial_licenses.update_one({"id": f"lic-{co}"}, {"$set": {
                "modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        run(raw.companies.update_one({"id": "co-a"}, {"$set": {"address": "x", "city": "Pune", "pincode": "411001"}}))
        client = TestClient(app)
        ha, hb = headers(dep, "co-a-admin"), headers(dep, "co-b-admin")
        xlsx = _sheet([_row("T/1", BUYER_MH, "Fee", "998221", "Y", 1, "", 1000, 18)])
        r = client.post(f"{API}/import-excel", headers=ha, data={"seller_kind": "company", "seller_id": "co-a"},
                        files={"file": ("s.xlsx", xlsx)})
        assert r.status_code == 200, r.text
        assert run(raw.gst_einvoice_docs.find_one({}))["company_id"] == "co-a"
        assert client.get(f"{API}/docs", headers=hb).json()["docs"] == []
        r = client.post(f"{API}/import-excel", headers=hb, data={"seller_kind": "company", "seller_id": "co-a"},
                        files={"file": ("s.xlsx", xlsx)})
        assert r.status_code == 404


# ── billing software "GSTR1 details" report (one row per invoice, then one row per HSN) ──────────

BUYER_NEW = "27AAGCN1234M1Z3"   # not in Clients — details come from the party master
BUYER_KA = "29AAACK7777P1Z4"    # inter-state (Central)


def _g1_report(seller=SELLER):
    d = date.today() - timedelta(days=3)
    ds = d.strftime("%d/%m/%Y")
    wb = Workbook()
    ws = wb.active
    blank = [""] * 21
    ws.append(["", "ALPHA TRADERS"] + [""] * 19)
    ws.append(["", "12 MARKET ROAD"] + [""] * 19)
    ws.append(["", f"GSTIN : {seller}"] + [""] * 19)
    ws.append(blank)
    ws.append(["", "GSTR1 DETAILS FOR THE PERIOD"] + [""] * 19)
    ws.append(["", "S.No", "Desc", "GSTIN", "Invoice Date", "Invoice No.", "Invoice Value", "Local/\nCentral",
               "Invoice Type", "HSN Code", "Quantity", "Amount", "Taxable Amount", "SGST", "", "CGST", "", "IGST",
               "", "Cess", "Total GST"])
    ws.append(["", "", "", "", "", "", "", "", "", "", "", "", "", "%age", "Amount", "%age", "Amount", "%age",
               "Amount", "", ""])
    ws.append(["", "", " B2B"] + [""] * 18)
    # two HSN lines, 5%; tax as printed; invoice value includes a 0.02 round-off
    ws.append(["", "    1.", "BETA PVT LTD", BUYER_MH, ds, "A004059", "     12800.02", "Local", "Inventory",
               "30041090", 170.0, 12800.02, 2514.0, 2.5, 62.85, 2.5, 62.85, 0, 0, 0, 609.52])
    ws.append(["", "", "", "", "", "", "", "", "", "30049099", 225.0, 0, 9676.5, 2.5, 241.91, 2.5, 241.91, 0, 0, 0, 0])
    ws.append(["", "    2.", "NOVA MEDICALS", BUYER_NEW, ds, "A004060", "      1050.00", "Local", "Inventory",
               "30049099", 10.0, 1050.0, 1000.0, 2.5, 25.0, 2.5, 25.0, 0, 0, 0, 50.0])
    ws.append(["", "    3.", "KARNATAKA PHARMA", BUYER_KA, ds, "A004061", "      1050.00", "Central", "Inventory",
               "30049099", 4.0, 1050.0, 1000.0, 0, 0, 0, 0, 5.0, 50.0, 0, 50.0])
    ws.append(["", "", " B2C (Small) Invoice"] + [""] * 18)
    ws.append(["", "    1.", "CASH", "", ds, "A004062", "       525.00", "Local", "Inventory",
               "30049099", 1.0, 525.0, 500.0, 2.5, 12.5, 2.5, 12.5, 0, 0, 0, 25.0])
    ws.append(["", "", " Gross Total"] + [""] * 18)
    ws.append(["", "", "  Less: Credit/Debit Note"] + [""] * 18)
    ws.append(["", "    1.", "BETA PVT LTD", BUYER_MH, ds, "CN00098", "      2016.00", "Local", "",
               "3004", 32.0, 2016.0, 1920.0, 2.5, 48.0, 2.5, 48.0, 0, 0, 0, 96.0])
    ws.append(["", "", "Net Total"] + [""] * 18)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_gstr1_detail_report_parses_like_the_file():
    docs, problems = C.parse_excel("gstr1_detl.xlsx", _g1_report())
    by = {d["doc_no"]: d for d in docs}
    assert set(by) == {"A004059", "A004060", "A004061", "CN00098"}
    assert by["CN00098"]["doc_type"] == "CRN" and by["A004059"]["doc_type"] == "INV"
    assert by["A004059"]["file_seller_gstin"] == SELLER and len(by["A004059"]["items"]) == 2
    assert any("B2C" in p and "1 document" in p for p in problems)
    assert any("no unit column" in p for p in problems)
    d = by["A004059"]
    d["seller"] = {"gstin": SELLER, "lgl_nm": "Alpha", "addr1": "12 Market Road", "loc": "Pune", "pin": "411001", "stcd": "27"}
    d["buyer"].update(addr1="5 Ring Road", loc="Mumbai", pin="400001")
    C.prepare(d, today=date.today(), aato_band="5to10")
    assert not d["errors"], d["errors"]
    t = d["totals"]
    assert t["ass_val"] == 12190.5 and t["cgst"] == 304.76 and t["sgst"] == 304.76  # tax kept as printed
    assert t["tot_inv_val"] == 12800.02 and abs(t["rnd_off"]) < 0.05
    assert d["items"][0]["unit"] == "NOS" and d["items"][0]["qty"] == 170
    j = C.to_irp_json(d)
    assert "PrdDesc" not in j["ItemList"][0] and j["ItemList"][0]["Unit"] == "NOS"
    assert j["ValDtls"]["TotInvVal"] == 12800.02 and j["SellerDtls"]["Gstin"] == SELLER


def test_gstr1_detail_import_party_master_fills_every_invoice(env):
    client, raw, h = env
    # a report of another business is refused for this supplier
    r = client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                    files={"file": ("g1.xlsx", _g1_report(seller="24ABICS8968B1Z1"))})
    assert r.status_code == 400 and "24ABICS8968B1Z1" in r.json()["detail"]

    r = client.post(f"{API}/import-excel", headers=h,
                    data={"seller_kind": "company", "seller_id": "co-a", "default_unit": "box"},
                    files={"file": ("g1.xlsx", _g1_report())})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["created"] == 4 and res["parties_missing"] == 2 and res["b2c_skipped"] == 1
    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h).json()["docs"]}
    assert docs["A004059"]["status"] == "ready" and docs["CN00098"]["status"] == "ready"   # Clients master
    assert docs["A004059"]["items"][0]["unit"] == "BOX"
    assert docs["A004060"]["status"] == "invalid"
    assert docs["A004061"]["totals"]["igst"] == 50 and docs["A004061"]["totals"]["cgst"] == 0

    need = client.get(f"{API}/parties", headers=h).json()["needs_details"]
    assert {n["gstin"] for n in need} == {BUYER_NEW, BUYER_KA}

    # fill one party by hand → its invoice is re-checked
    r = client.put(f"{API}/parties/{BUYER_NEW}", headers=h,
                   json={"lgl_nm": "Nova Medicals", "addr1": "4 Station Road", "loc": "Nagpur", "pin": "440001"})
    assert r.status_code == 200 and r.json()["invoices_updated"] == 1
    # the other from a party Excel (e.g. exported from the billing software)
    wb = Workbook()
    ws = wb.active
    ws.append(["Party Name", "GSTIN", "Address", "City", "Pin Code"])
    ws.append(["Karnataka Pharma", BUYER_KA, "22 MG Road", "Bengaluru", 560001])
    ws.append(["No Pin Co", "27AAACZ9999Q1Z1", "x road", "Pune", ""])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(f"{API}/parties/import", headers=h, files={"file": ("parties.xlsx", buf.getvalue())})
    assert r.status_code == 200, r.text
    assert r.json()["saved"] == 1 and r.json()["incomplete_count"] == 1 and r.json()["invoices_updated"] == 1

    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h).json()["docs"]}
    assert all(d["status"] == "ready" for d in docs.values()), {k: d["errors"] for k, d in docs.items()}
    assert docs["A004061"]["buyer"]["pin"] == "560001"
    assert client.get(f"{API}/parties", headers=h).json()["needs_details"] == []

    # next month: the saved party fills itself
    run(raw.gst_einvoice_docs.delete_many({}))
    r = client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                    files={"file": ("g1.xlsx", _g1_report())})
    assert r.json()["parties_missing"] == 0



def test_export_is_one_file_and_refuses_over_the_portal_limit(env, monkeypatch):
    client, raw, h = env
    from backend.gst_annual import einvoice as E

    client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                files={"file": ("g1.xlsx", _g1_report())})
    ids = [d["id"] for d in client.get(f"{API}/docs", headers=h).json()["docs"] if d["status"] == "ready"]
    assert len(ids) == 2
    monkeypatch.setattr(E, "PORTAL_MAX_BYTES", 1500)   # pretend the batch is too big
    r = client.post(f"{API}/export", headers=h, json={"doc_ids": ids})
    assert r.status_code == 400 and "2 MB" in r.json()["detail"]
    assert {d["status"] for d in client.get(f"{API}/docs", headers=h).json()["docs"] if d["id"] in ids} == {"ready"}
    monkeypatch.setattr(E, "PORTAL_MAX_BYTES", 2 * 1024 * 1024)
    r = client.post(f"{API}/export", headers=h, json={"doc_ids": ids})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert len(json.loads(r.content)) == 2 and b"\n" not in r.content



REGISTRY_SAMPLE = {"flag": True, "data": {
    "lgnm": "NOVA MEDICALS PRIVATE LIMITED", "tradeNam": "NOVA MEDICALS", "sts": "Active",
    "pradr": {"addr": {"bno": "4", "flno": "Ground Floor", "bnm": "Station Plaza", "st": "Station Road",
                       "loc": "Nagpur", "dst": "Nagpur", "pncd": "440001", "stcd": "Maharashtra"}}}}


def test_supplier_one_line_address_gives_city_and_recheck_refreshes(env):
    client, raw, h = env
    run(raw.clients.insert_one({"id": "cl-s", "company_name": "Surat Pharma Pvt Ltd", "gstin": "24ABICS8968B1Z1",
                                "address": "1 B, CITY SQUARE COMPLEX, NR. NAROTTAMNAGAR, ADAJAN, Surat, SURAT, "
                                           "Gujarat, India, 395009, Gujarat, India", "pincode": "395009",
                                "company_id": "co-a"}))
    r = client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "client", "seller_id": "cl-s"},
                    files={"file": ("g1.xlsx", _g1_report(seller="24ABICS8968B1Z1"))})
    assert r.status_code == 200, r.text
    assert r.json()["lookup_available"] is False and r.json()["lookups_deferred"] == 0
    d = client.get(f"{API}/docs", headers=h).json()["docs"][0]
    assert d["seller"]["loc"] == "Surat" and d["seller"]["pin"] == "395009"
    assert d["seller"]["addr1"] == "1 B, CITY SQUARE COMPLEX, NR. NAROTTAMNAGAR, ADAJAN"
    assert not any("Supplier" in e for e in d["errors"])
    # the client is corrected later → re-check refreshes the supplier on open invoices
    run(raw.clients.update_one({"id": "cl-s"}, {"$set": {"gst_city": "Surat City", "gst_address": "Plot 9, Ring Road",
                                                         "gst_pin": "395002"}}))
    r = client.post(f"{API}/recheck", headers=h, json={"seller_gstin": "24ABICS8968B1Z1"})
    assert r.status_code == 200 and r.json()["rechecked"] == 4
    d = client.get(f"{API}/docs", headers=h).json()["docs"][0]
    assert d["seller"]["loc"] == "Surat City" and d["seller"]["pin"] == "395002"


def test_pull_chain_cashfree_then_gstincheck_then_portal(env, monkeypatch):
    client, raw, h = env
    from backend.gst_annual import gstin_sources as S

    client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                files={"file": ("g1.xlsx", _g1_report())})
    # nothing set up → every GSTIN goes to the GST portal captcha queue, nothing breaks
    r = client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_NEW, BUYER_KA]})
    assert r.status_code == 200 and r.json()["portal_queue"] == [BUYER_NEW, BUYER_KA] and r.json()["saved"] == 0

    calls = []

    async def cashfree(g, cfg):
        calls.append(("cashfree", g))
        return {"ok": False, "reason": "refused", "message": "Cashfree refused the request (IP not whitelisted)."}

    async def gstincheck(g, key):
        calls.append(("gstincheck", g))
        if g == BUYER_NEW:
            return {"ok": True, "party": S.party_from_registry(REGISTRY_SAMPLE["data"]), "status": "Active",
                    "source": "gstincheck"}
        return {"ok": False, "reason": "not_found", "message": "GSTINCheck: GSTIN not found."}

    monkeypatch.setattr(S, "cashfree_lookup", cashfree)
    monkeypatch.setattr(S, "gstincheck_lookup", gstincheck)
    # only sources that are set up are offered / tried
    st = client.get(f"{API}/lookup-settings", headers=h).json()["sources"]
    assert [n for n, v in st.items() if v["working"]] == ["gst_portal"]
    r = client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_NEW], "source": "cashfree"})
    assert r.status_code == 400 and "not set up" in r.json()["detail"]
    client.put(f"{API}/lookup-settings", headers=h, json={"cashfree_client_id": "CF1", "cashfree_client_secret": "s",
                                                         "gstincheck_key": "k"})
    r = client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_NEW, BUYER_KA, "bad"]})
    assert r.status_code == 200, r.text
    res = r.json()
    # Cashfree refused once → not asked again in this batch; GSTINCheck answered the first, not the second
    assert calls == [("cashfree", BUYER_NEW), ("gstincheck", BUYER_NEW), ("gstincheck", BUYER_KA)]
    assert res["saved"] == 1 and res["invoices_updated"] == 1 and res["portal_queue"] == [BUYER_KA]
    assert res["sources_used_up"] == ["cashfree"]
    st = client.get(f"{API}/lookup-settings", headers=h).json()["sources"]
    assert st["cashfree"]["working"] is False and "whitelisted" in st["cashfree"]["last_message"]
    assert st["gstincheck"]["working"] is True and st["gstincheck"]["last_ok"] is True
    # a failing source drops out of Auto until it is fixed: the next pull goes straight to GSTINCheck
    calls.clear()
    client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_KA]})
    assert calls == [("gstincheck", BUYER_KA)]
    # choosing one source uses only that one; misses are reported, not sent to the portal
    calls.clear()
    r = client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_KA], "source": "gstincheck"}).json()
    assert calls == [("gstincheck", BUYER_KA)] and r["portal_queue"] == [] and r["results"][0]["ok"] is False
    # choosing the GST portal queues everything for the captcha search
    calls.clear()
    r = client.post(f"{API}/parties/pull", headers=h, json={"gstins": [BUYER_KA], "source": "gst_portal"}).json()
    assert calls == [] and r["portal_queue"] == [BUYER_KA]
    # saving new Cashfree keys clears the failure
    st = client.put(f"{API}/lookup-settings", headers=h, json={"cashfree_client_secret": "new"}).json()["sources"]
    assert st["cashfree"]["working"] is True and st["cashfree"]["last_ok"] is None
    p = next(x for x in res["results"] if x["gstin"] == BUYER_NEW)["party"]
    assert p["lgl_nm"] == "NOVA MEDICALS PRIVATE LIMITED" and p["pin"] == "440001" and p["loc"] == "Nagpur"
    assert p["addr1"] == "4, Ground Floor, Station Plaza" and p["addr2"] == "Station Road"

    # last step: GST portal search, captcha typed by the person (simulated portal)
    attempts = []

    def portal(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/searchtp"):
            return httpx.Response(200, text="<html>search</html>", headers={"set-cookie": "CaptchaCookie=abc; Path=/"})
        if "taxpayerDetails" in request.url.path:  # like the live portal: one cookie name on two paths
            assert "CaptchaCookie=abc" in request.headers.get("cookie", "")
            extra = [("set-cookie", "TS01=a; Path=/"), ("set-cookie", "TS01=b; Path=/services")]
        else:
            extra = []
        if request.url.path.endswith("/captcha"):
            return httpx.Response(200, content=b"\x89PNG fake", headers={"content-type": "image/png"})
        body = json.loads(request.content)
        attempts.append(body["captcha"])
        if body["captcha"] != "7Kq2p":
            return httpx.Response(200, json={"errorCode": "SWEB_9000", "message": "Invalid Captcha"}, headers=extra)
        return httpx.Response(200, headers=extra, json={"lgnm": "KARNATAKA PHARMA LLP", "tradeNam": "KARNATAKA PHARMA", "sts": "Active",
                                         "pradr": {"addr": {"bno": "22", "bnm": "MG Towers", "st": "MG Road",
                                                            "loc": "Bengaluru", "dst": "Bengaluru Urban",
                                                            "pncd": "560001"}}})

    transport = httpx.MockTransport(portal)
    monkeypatch.setattr(S, "_client", lambda **kw: httpx.AsyncClient(transport=transport, follow_redirects=True,
                                                                      headers=kw.get("headers"), cookies=kw.get("cookies")))
    cap = client.post(f"{API}/lookup/portal/captcha", headers=h, json={"gstin": BUYER_KA}).json()
    assert cap["ok"] and cap["image"].startswith("data:image/png;base64,") and cap["sid"]
    wrong = client.post(f"{API}/lookup/portal/search", headers=h,
                        json={"sid": cap["sid"], "gstin": BUYER_KA, "captcha": "xxxx"}).json()
    assert wrong["ok"] is False and wrong["reason"] == "captcha" and wrong["image"] and wrong["sid"] == cap["sid"]
    right = client.post(f"{API}/lookup/portal/search", headers=h,
                        json={"sid": cap["sid"], "gstin": BUYER_KA, "captcha": " 7Kq2p "}).json()
    assert right["ok"] and right["saved"] and right["invoices_updated"] == 1, right
    assert right["party"]["pin"] == "560001" and right["party"]["addr1"] == "22, MG Towers"
    assert attempts == ["xxxx", "7Kq2p"]
    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h).json()["docs"]}
    assert all(d["status"] == "ready" for d in docs.values()), {k: d["errors"] for k, d in docs.items()}

    # a server the portal refuses gets a clear message
    monkeypatch.setattr(S, "_client", lambda **kw: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(403, text="Access Denied")), headers=kw.get("headers")))
    blocked = client.post(f"{API}/lookup/portal/captcha", headers=h, json={"gstin": BUYER_KA}).json()
    assert blocked["ok"] is False and blocked["reason"] == "refused" and "India" in blocked["message"]
    st = client.get(f"{API}/lookup-settings", headers=h).json()["sources"]
    assert st["gst_portal"]["working"] is False


def test_cashfree_signature_and_mapping():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from backend.gst_annual import gstin_sources as S

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                        serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    sig = S.cashfree_signature("CF123", pem, now=1700000000)
    plain = key.decrypt(base64.b64decode(sig), padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA1()),
                                                            algorithm=hashes.SHA1(), label=None))
    assert plain == b"CF123.1700000000"
    p = S.party_from_cashfree({
        "legal_name_of_business": "NOVA MEDICALS PRIVATE LIMITED", "trade_name_of_business": "NOVA",
        "gst_in_status": "Active", "valid": True,
        "principal_place_address": "4, Station Plaza, Station Road, Nagpur, Maharashtra, 440001",
        "principal_place_split_address": {"building_number": "4", "building_name": "Station Plaza",
                                          "street": "Station Road", "city": "", "district": "Nagpur",
                                          "pincode": "440001"}})
    assert p == {"lgl_nm": "NOVA MEDICALS PRIVATE LIMITED", "trd_nm": "NOVA", "addr1": "4, Station Plaza",
                 "addr2": "Station Road", "loc": "Nagpur", "pin": "440001", "ph": "", "em": ""}


def test_lookup_settings_are_masked_and_admin_only(env):
    client, raw, h = env
    r = client.put(f"{API}/lookup-settings", headers=h,
                   json={"cashfree_client_id": "CF1848C4NLRC16", "cashfree_client_secret": "secret-value-9876",
                         "gstincheck_key": "gk-abcdef123456"})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["cashfree"]["configured"] and st["gstincheck"]["configured"]
    assert st["cashfree"]["client_id"].endswith("RC16") and "CF1848" not in st["cashfree"]["client_id"]
    assert "9876" not in json.dumps(st) and "abcdef" not in json.dumps(st)
    r = client.put(f"{API}/lookup-settings", headers=h, json={"cashfree_public_key": "not a key"})
    assert r.status_code == 400
    r = client.put(f"{API}/lookup-settings", headers=h, json={"clear": ["gstincheck_key"]})
    assert r.json()["gstincheck"]["configured"] is False and r.json()["cashfree"]["configured"] is True


def _g1_upload(client, h, content):
    return client.post(f"{API}/import-excel", headers=h, data={"seller_kind": "company", "seller_id": "co-a"},
                       files={"file": ("gstr1_detl.xlsx", content)})


def test_reupload_keeps_unchanged_invoices_flags_changed_ones_and_lists_missing(env):
    client, raw, h = env
    first = _g1_upload(client, h, _g1_report()).json()
    assert first["created"] == 4 and first["unchanged"] == 0
    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]}
    # credit notes are their own type, counted apart from invoices
    listing = client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()
    assert listing["type_counts"] == {"INV": 3, "CRN": 1}
    # pretend two were downloaded as JSON already
    run(raw.gst_einvoice_docs.update_many({"doc_no": {"$in": ["A004059", "A004060"]}}, {"$set": {"status": "exported"}}))

    # same register again: nothing moves
    again = _g1_upload(client, h, _g1_report()).json()
    assert again["created"] == 0 and again["updated"] == 0 and again["unchanged"] == 4 and not again["not_in_file"]
    after = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]}
    assert after["A004059"]["status"] == "exported" and after["A004060"]["status"] == "exported"

    # edited register: A004060's quantity/value changed, A004061 removed
    wb_bytes = _g1_report()
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(wb_bytes))
    ws = wb.active
    for row in ws.iter_rows():
        if row[5].value == "A004060":
            row[12].value, row[14].value, row[16].value, row[6].value = 2000.0, 50.0, 50.0, "2100.00"
    for r in range(ws.max_row, 0, -1):
        if ws.cell(r, 6).value == "A004061":
            ws.delete_rows(r)
    buf = io.BytesIO()
    wb.save(buf)
    edited = _g1_upload(client, h, buf.getvalue()).json()
    assert edited["unchanged"] == 2 and edited["updated"] == 1
    assert [c["doc_no"] for c in edited["changed_after_export"]] == ["A004060"]
    assert [m["doc_no"] for m in edited["not_in_file"]] == ["A004061"]
    now = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]}
    assert now["A004059"]["status"] == "exported"                      # untouched
    assert now["A004060"]["status"] in ("ready", "invalid") and now["A004060"]["changed_after_export"]
    assert now["A004060"]["totals"]["ass_val"] == 2000.0


def test_bulk_delete_reset_and_excel_download_keep_irn_documents(env):
    client, raw, h = env
    _g1_upload(client, h, _g1_report())
    docs = {d["doc_no"]: d for d in client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]}
    run(raw.gst_einvoice_docs.update_one({"doc_no": "A004059"}, {"$set": {"status": "registered", "irn": "x" * 64}}))

    # Excel: one row per item line, problems included; downloading changes nothing
    r = client.post(f"{API}/export-excel", headers=h, json={"doc_ids": [d["id"] for d in docs.values()]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][:3] == ("Status", "Doc type", "Doc no") and len(rows) == 1 + 5  # A004059 has 2 lines
    assert {row[1] for row in rows[1:]} == {"INV", "CRN"}

    # problem kinds come with each document
    listing = client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]
    assert all("problem_kinds" in d for d in listing)

    # bulk delete never removes an IRN document
    r = client.post(f"{API}/docs/bulk-delete", headers=h, json={"doc_ids": [docs["A004059"]["id"], docs["A004060"]["id"]]})
    assert r.json() == {"deleted": 1, "kept": 1}

    # reset needs the count the person saw, and keeps IRN documents
    assert client.post(f"{API}/docs/reset", headers=h, json={"seller_gstin": SELLER, "expected_count": 99}).status_code == 409
    r = client.post(f"{API}/docs/reset", headers=h, json={"seller_gstin": SELLER, "expected_count": 2})
    assert r.json() == {"deleted": 2, "kept_with_irn": 1}
    left = client.get(f"{API}/docs", headers=h, params={"seller_gstin": SELLER}).json()["docs"]
    assert [d["doc_no"] for d in left] == ["A004059"]


def test_problem_kinds_group_errors_for_the_filter():
    assert C.problem_kinds({"errors": ["Item 1: HSN/SAC must be 4, 6 or 8 digits."]}) == ["hsn"]
    assert C.problem_kinds({"warnings": ["Item 2: 6-digit HSN is required once turnover exceeds ₹5 crore."]}) == ["hsn"]
    assert C.problem_kinds({"errors": ["Buyer pincode must be 6 digits.", "Buyer address is missing."]}) == ["buyer_address"]
    assert C.problem_kinds({"errors": [], "portal_error": "2150: Duplicate IRN"}) == ["portal"]
    assert C.problem_kinds({"errors": ["Something new"]}) == ["other"]
    assert C.problem_kinds({}) == []


def test_party_text_follows_irp_lengths_so_the_portal_never_rejects_the_json():
    """IRP: "The field Trade Name must be a string with a minimum length of 3 and a maximum length of 100"."""
    docs, _ = C.parse_excel("gstr1_detl.xlsx", _g1_report())
    d = {x["doc_no"]: x for x in docs}["A004059"]
    d["seller"] = {"gstin": SELLER, "lgl_nm": "Alpha Traders", "trd_nm": "AT", "addr1": "12 Market Road", "addr2": "B",
                   "loc": "Pune", "pin": "411001", "stcd": "27", "ph": "12345", "em": "a@b"}
    d["buyer"].update(trd_nm="NA", addr1="5 Ring Road", addr2="  ", loc="Mumbai", pin="400001",
                      ph="+91 98250 12345", em="accounts@buyer.in")
    C.prepare(d, today=date.today(), aato_band="5to10")
    assert not d["errors"], d["errors"]
    assert any("trade name 'NA'" in w and "left out" in w for w in d["warnings"])
    j = C.to_irp_json(d)
    b, s = j["BuyerDtls"], j["SellerDtls"]
    assert "TrdNm" not in b and "TrdNm" not in s and "Addr2" not in b and "Addr2" not in s
    assert b["Ph"] == "919825012345" and b["Em"] == "accounts@buyer.in"
    assert "Ph" not in s and "Em" not in s                      # too short / not an email: left out
    # every text field that is sent is inside its INV-01 range
    for party, block in (("seller", s), ("buyer", b)):
        for key, field in (("lgl_nm", "LglNm"), ("trd_nm", "TrdNm"), ("addr1", "Addr1"), ("addr2", "Addr2"),
                           ("loc", "Loc"), ("ph", "Ph"), ("em", "Em")):
            if field in block:
                lo, hi = C.PARTY_LIMITS[party][key]
                assert lo <= len(str(block[field])) <= hi, (party, field, block[field])

    long_name = "X" * 140
    d["buyer"]["trd_nm"] = long_name
    assert len(C.to_irp_json(d)["BuyerDtls"]["TrdNm"]) == 100


def test_required_party_text_too_short_needs_fixing():
    docs, _ = C.parse_excel("gstr1_detl.xlsx", _g1_report())
    d = {x["doc_no"]: x for x in docs}["A004059"]
    d["seller"] = {"gstin": SELLER, "lgl_nm": "Alpha", "addr1": "12 Market Road", "loc": "Pune", "pin": "411001", "stcd": "27"}
    d["buyer"].update(lgl_nm="AB", addr1="5 Ring Road", loc="Mu", pin="400001")
    C.prepare(d, today=date.today(), aato_band="5to10")
    assert any("Buyer legal name 'AB' is too short" in e for e in d["errors"])
    assert any("Buyer city/location 'Mu' is too short" in e for e in d["errors"])
    assert "buyer_address" in C.problem_kinds(d)
