"""Databridge end to end, through the real HTTP routes of the real app (licence guard, tenancy and Finix posting included)."""
import io
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from backend import databridge_tally as dt  # noqa: E402
from backend.tests.e2e_env import FUTURE, headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "dbx", "dby"
FY = "2025-26"


def gstin(p14: str) -> str:
    import string
    from backend import purchase_reader as pr
    return next(p14 + c for c in string.digits + string.ascii_uppercase if pr.gstin_is_valid(p14 + c))


SUP, BUY = gstin("24AABCK1234F1Z"), gstin("24AABCA1234F1Z")


def invoice_pdf(no="INV-101", day="14/06/2025", taxable=10000.0, supplier="KRISHNA TRADERS PVT LTD"):
    from reportlab.pdfgen import canvas
    cg = round(taxable * 0.09, 2)
    total = round(taxable + 2 * cg, 2)
    lines = [supplier, "12 Market Road, Surat, Gujarat 395003", f"GSTIN: {SUP}", "TAX INVOICE", f"Invoice No: {no}", f"Invoice Date: {day}",
             "Buyer: Acme Traders", f"Buyer GSTIN: {BUY}", f"Taxable Value {taxable:,.2f}", f"CGST @ 9% {cg:,.2f}", f"SGST @ 9% {cg:,.2f}",
             f"Total {total:,.2f}"]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1)          # same text -> same bytes, like a real re-upload
    y = 800
    for l in lines:
        c.drawString(60, y, l)
        y -= 22
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="module")
def env():
    with swapped_database("databridge_e2e") as e:
        raw = e[1]
        for co, name in ((CO, "Databridge Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        run(raw.clients.insert_one({"id": "cl1", "company_id": CO, "company_name": "Acme Traders", "gstin": BUY, "state": "Gujarat"}))
        run(raw.clients.insert_one({"id": "cl2", "company_id": CO2, "company_name": "Other Client", "gstin": "", "state": "Delhi"}))
        # a staff user with no CompliGenie access at all
        run(raw.users.replace_one({"id": f"{CO}-nobody"}, {"id": f"{CO}-nobody", "email": "n@x.test", "full_name": "No Access", "role": "staff",
                                                         "identity_type": "licensee_user", "permissions": {"can_view_compliance": False, "can_view_compliance_dashboard": False},
                                                         "company_id": CO, "license_id": f"lic-{CO}", "commercial_customer_id": CO, "is_active": True,
                                                         "hashed_password": "x", "created_at": "2026-01-01"}, upsert=True))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def post_pdf(api, env, data, name="inv.pdf", **form):
    f = {"client_id": "cl1", "kind": "purchase", "fy": FY, "mode": "accounting", "use_ai": "false", **form}
    return api.post("/api/databridge/documents/upload", files={"file": (name, data, "application/pdf")}, data=f, headers=H(env))


# ------------------------------------------------------------------ access


def test_context_lists_clients_and_the_finix_company(api, env):
    r = api.get("/api/databridge/context", headers=H(env))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [c["id"] for c in j["clients"]] == ["cl1"]                      # only this firm's clients
    assert j["finix"]["can_post"] and any(c["id"] == CO for c in j["companies"])
    assert "TallyPrime 4.x or later" in j["tally_versions"] and j["limits"]["vouchers_per_file"] == 250


def test_user_without_compligenie_access_is_refused(api, env):
    assert api.get("/api/databridge/context", headers=H(env, "nobody")).status_code in (401, 403)


def test_another_firm_cannot_reach_this_clients_data(api, env):
    r = api.get("/api/databridge/documents?client_id=cl1&kind=purchase", headers=H(env, "admin", CO2))
    assert r.status_code == 404
    assert api.get("/api/databridge/settings?client_id=cl1", headers=H(env, "admin", CO2)).status_code == 404


# ------------------------------------------------------------------ invoices


def test_pdf_invoice_is_read_with_free_local_reading_only(api, env):
    r = post_pdf(api, env, invoice_pdf())
    assert r.status_code == 200, r.text
    d = r.json()["document"]
    assert d["party_name"] == "KRISHNA TRADERS PVT LTD" and d["invoice_no"] == "INV-101" and d["invoice_date"] == "2025-06-14"
    assert d["total"] == 11800.0 and d["taxable"] == 10000.0 and d["party_gstin"] == SUP
    assert d["method"] == "text" and d["errors"] == 0
    full = api.get(f"/api/databridge/documents/{d['id']}", headers=H(env)).json()
    assert full["ai_used"] is False and full["has_file"] and full["status"] in ("ready", "needs_review")
    assert api.get(f"/api/databridge/documents/{d['id']}/file", headers=H(env)).content.startswith(b"%PDF")


def test_same_file_twice_is_recognised(api, env):
    r = post_pdf(api, env, invoice_pdf())
    assert r.json()["duplicate"] is True and "already uploaded" in r.json()["message"]


def test_same_invoice_number_in_a_different_file_is_flagged_as_duplicate(api, env):
    r = post_pdf(api, env, invoice_pdf(taxable=10000.5), name="again.pdf")        # different bytes, same party + number
    d = r.json()["document"]
    assert d["status"] == "needs_review" and d["errors"] >= 1
    assert api.post("/api/databridge/documents/delete", json={"ids": [d["id"]]}, headers=H(env)).json()["deleted"] == 1


def test_sales_invoice_uploaded_as_purchase_is_warned(api, env):
    # the client (Acme) is the SUPPLIER on this one
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for l in ["ACME TRADERS", "5 Ring Road, Surat, Gujarat 395002", f"GSTIN: {BUY}", "TAX INVOICE", "Invoice No: S-9", "Invoice Date: 02/07/2025",
              "Buyer: Krishna Traders Pvt Ltd", f"Buyer GSTIN: {SUP}", "Taxable Value 1,000.00", "CGST @ 9% 90.00", "SGST @ 9% 90.00", "Total 1,180.00"]:
        c.drawString(60, y, l)
        y -= 22
    c.save()
    r = post_pdf(api, env, buf.getvalue(), name="sale.pdf")
    full = api.get(f"/api/databridge/documents/{r.json()['document']['id']}", headers=H(env)).json()
    assert any(w["code"] == "wrong_kind" for w in full["warnings"])


def test_spreadsheet_sent_to_the_invoice_reader_is_redirected(api, env):
    r = api.post("/api/databridge/documents/upload", files={"file": ("a.xlsx", b"x", "application/vnd.ms-excel")},
                 data={"client_id": "cl1", "kind": "purchase", "fy": FY}, headers=H(env))
    assert r.status_code == 415 and "Excel" in r.json()["detail"]


def test_review_edit_confirm_and_remember_party_ledgers(api, env):
    rows = api.get("/api/databridge/documents?client_id=cl1&kind=purchase&fy=" + FY, headers=H(env)).json()
    doc = next(d for d in rows["documents"] if d["file_name"] == "inv.pdf")
    r = api.patch(f"/api/databridge/documents/{doc['id']}", json={"ledgers": {"party": "Krishna Traders", "purchase": "Purchases - Steel"},
                                                                  "confirm": True, "remember": True}, headers=H(env))
    assert r.status_code == 200 and r.json()["status"] == "ready" and r.json()["saved_ok"]
    ledgers = {l["lines"] if False else l["ledger"] for l in r.json()["preview"]["lines"]}
    assert {"Krishna Traders", "Purchases - Steel", "Input CGST", "Input SGST"} <= ledgers
    # a change that breaks the totals stops it being Ready
    bad = api.patch(f"/api/databridge/documents/{doc['id']}", json={"total": 99999.0, "confirm": True}, headers=H(env)).json()
    assert bad["status"] == "needs_review" and any(c["code"] == "totals_mismatch" for c in bad["checks"])
    ok = api.patch(f"/api/databridge/documents/{doc['id']}", json={"total": 11800.0, "confirm": True}, headers=H(env)).json()
    assert ok["status"] == "ready"
    # the next invoice from the same party starts with those ledgers
    r2 = post_pdf(api, env, invoice_pdf(no="INV-102", day="20/06/2025", taxable=2000.0), name="inv2.pdf")
    full = api.get(f"/api/databridge/documents/{r2.json()['document']['id']}", headers=H(env)).json()
    assert full["ledgers"]["party"] == "Krishna Traders" and any(w["code"] == "rule_applied" for w in full["warnings"])


def test_item_mode_with_charges_and_tds_balances(api, env):
    r = post_pdf(api, env, invoice_pdf(no="INV-103", day="21/06/2025", taxable=1000.0), name="inv3.pdf", mode="item")
    did = r.json()["document"]["id"]
    full = api.get(f"/api/databridge/documents/{did}", headers=H(env)).json()
    assert any(w["code"] == "no_items_read" for w in full["warnings"])         # local reading does not invent items
    body = {"mode": "item", "items": [{"name": "Steel rod", "unit": "Kg", "qty": 100, "rate": 10, "amount": 1000.0, "hsn": "7214"}],
            "charges": [{"label": "Discount", "amount": -100.0}, {"label": "Freight", "amount": 50.0}],
            "cgst": 0, "sgst": 0, "igst": 162.0, "total": 1112.0, "tds": {"amount": 9.5}, "confirm": True}
    d = api.patch(f"/api/databridge/documents/{did}", json=body, headers=H(env)).json()
    assert d["status"] == "ready", d["checks"]
    lines = {l["ledger"]: l for l in d["preview"]["lines"]}
    assert lines["Discount Received"]["cr"] == 100.0 and lines["Freight Inward"]["dr"] == 50.0 and lines["TDS Payable"]["cr"] == 9.5
    assert round(sum(l["dr"] for l in lines.values()) - sum(l["cr"] for l in lines.values()), 2) == 0


# ------------------------------------------------------------------ Excel


def sheet(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_excel_columns_matched_checked_and_imported_then_remembered(api, env):
    data = sheet([["Bill No", "Bill Date", "Supplier", "GSTIN", "Taxable Value", "GST %", "Total"],
                  ["X-1", "01-07-2025", "Mehta Metals", gstin("24AABCM1234F1Z"), 5000, 18, 5900],
                  ["X-2", "05-07-2025", "Delhi Steels", gstin("07AABCD1234F1Z"), 8000, 18, 9440],
                  ["X-3", "not a date", "Bad Date Co", "", 100, 0, 100]])
    pv = api.post("/api/databridge/excel/preview", files={"file": ("reg.xlsx", data)}, data={"client_id": "cl1", "kind": "purchase"}, headers=H(env))
    assert pv.status_code == 200, pv.text
    j = pv.json()
    fm = {m["column"]: m["field"] for m in j["mapping"]}
    assert fm["Bill No"] == "invoice_no" and fm["Supplier"] == "party_name" and fm["GST %"] == "gst_rate" and fm["Total"] == "total"
    mapping = {f: c for c, f in fm.items() if f}
    body = {"upload_id": j["upload_id"], "client_id": "cl1", "kind": "purchase", "fy": FY, "mapping": mapping, "dry_run": True}
    dry = api.post("/api/databridge/excel/import", json=body, headers=H(env)).json()
    assert dry["summary"]["invoices"] == 3 and any("not understood" in p["message"] for p in dry["problems"])
    assert api.get("/api/databridge/documents?client_id=cl1&kind=purchase&q=Mehta", headers=H(env)).json()["total"] == 0     # dry run saved nothing
    real = api.post("/api/databridge/excel/import", json={**body, "dry_run": False}, headers=H(env)).json()
    assert real["summary"]["ready"] == 2 and real["summary"]["needs_review"] == 1
    got = api.get("/api/databridge/documents?client_id=cl1&kind=purchase&q=Mehta", headers=H(env)).json()["documents"][0]
    assert got["total"] == 5900.0 and got["gst"] == 900.0 and got["source"] == "excel"
    # same sheet again: nothing doubled
    pv2 = api.post("/api/databridge/excel/preview", files={"file": ("reg.xlsx", data)}, data={"client_id": "cl1", "kind": "purchase"}, headers=H(env)).json()
    assert pv2["used_saved"] is True
    again = api.post("/api/databridge/excel/import", json={**body, "upload_id": pv2["upload_id"], "dry_run": False}, headers=H(env)).json()
    assert again["summary"]["invoices"] == 0 and again["problem_count"] >= 2


# ------------------------------------------------------------------ masters


def test_bulk_ledgers_and_items_are_checked_then_created(api, env):
    from backend import databridge_excel as dx
    chk = api.post("/api/databridge/masters/check", files={"file": ("t.xlsx", dx.masters_template())}, data={"client_id": "cl1"}, headers=H(env)).json()
    assert chk["counts"]["new"] == 5 and chk["counts"]["fix"] == 0
    bad = sheet([["Ledger name", "Under group", "GSTIN (optional)"], ["Good Ledger", "Sundry Debtors", ""], ["Typo Ledger", "Creditor", ""]])
    cb = api.post("/api/databridge/masters/check", files={"file": ("l.xlsx", bad)}, data={"client_id": "cl1"}, headers=H(env)).json()
    assert [r["status"] for r in cb["ledgers"]] == ["new", "fix"] and cb["ledgers"][1]["suggestion"] == "Sundry Creditors"
    made = api.post("/api/databridge/masters/create", json={"client_id": "cl1", "ledgers": chk["ledgers"], "items": chk["items"]}, headers=H(env)).json()
    assert made["ledgers_created"] == 3 and made["items_created"] == 2
    again = api.post("/api/databridge/masters/check", files={"file": ("t.xlsx", dx.masters_template())}, data={"client_id": "cl1"}, headers=H(env)).json()
    assert again["counts"]["exists"] == 5
    names = [l["name"] for l in api.get("/api/databridge/ledgers?client_id=cl1", headers=H(env)).json()["ledgers"]]
    assert "Office Rent" in names and "Purchases" in names
    # the new masters go into a Tally masters file once, and are marked as exported
    r = api.post("/api/databridge/masters/tally-file", json={"client_id": "cl1", "tally_company": "Acme Traders"}, headers=H(env))
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml") and r.headers["x-masters-count"] == "7"   # 3 ledgers + 2 units + 2 items
    xml = r.content.decode()
    assert dt.verify_xml(xml) == [] and "Shree Traders" in xml and "Steel rod 12mm" in xml and "<ISBILLWISEON>Yes" in xml
    assert api.post("/api/databridge/masters/tally-file", json={"client_id": "cl1"}, headers=H(env)).status_code == 400   # nothing new left


# ------------------------------------------------------------------ export to Tally


def export_body(ids, **kw):
    return {"client_id": "cl1", "fy": FY, "source": "documents", "kind": "purchase", "ids": ids, "target": "tally", "fmt": "xml",
            "tally_company": "Acme Traders", "tally_version": "TallyPrime 4.x or later", **kw}


def ready_ids(api, env):
    return [d["id"] for d in api.get("/api/databridge/documents?client_id=cl1&kind=purchase&status=ready&page_size=200", headers=H(env)).json()["documents"]]


def test_tally_export_makes_separate_masters_and_vouchers_files_that_check_out(api, env):
    ids = ready_ids(api, env)
    assert len(ids) >= 4
    pv = api.post("/api/databridge/export/preview", json=export_body(ids), headers=H(env)).json()
    assert pv["count"] == len(ids) and pv["will_create"]["ledgers"] >= 4
    # a blank company means "whichever company is open in Tally": the file must not name one
    blank = api.post("/api/databridge/export/preview", json=export_body(ids, tally_company=""), headers=H(env)).json()
    assert blank["tally_company"] == ""
    assert [f["kind"] for f in pv["files"]] == ["masters", "vouchers"]
    run_ = api.post("/api/databridge/export/run", json=export_body(ids), headers=H(env))
    assert run_.status_code == 200, run_.text
    b = run_.json()["batch"]
    kinds = {f["kind"]: f["name"] for f in b["files"]}
    masters = api.get(f"/api/databridge/batches/{b['id']}/file", params={"name": kinds["masters"]}, headers=H(env)).content.decode()
    vouchers = api.get(f"/api/databridge/batches/{b['id']}/file", params={"name": kinds["vouchers"]}, headers=H(env)).content.decode()
    assert dt.verify_xml(masters) == [] and dt.verify_xml(vouchers, b["count"]) == []
    root = ET.fromstring(masters.encode())
    assert root.findtext("./BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "All Masters"
    assert root.findtext("./BODY/IMPORTDATA/REQUESTDESC/STATICVARIABLES/SVCURRENTCOMPANY") == "Acme Traders"
    assert any(l.get("NAME") == "Krishna Traders" for l in root.iter("LEDGER"))
    assert ET.fromstring(vouchers.encode()).findtext("./BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "Vouchers"
    # exported documents are locked until their batch is re-opened
    d = api.get(f"/api/databridge/documents/{ids[0]}", headers=H(env)).json()
    assert d["status"] == "exported"
    assert api.patch(f"/api/databridge/documents/{ids[0]}", json={"invoice_no": "ZZ"}, headers=H(env)).status_code == 409
    z = api.get(f"/api/databridge/batches/{b['id']}/zip", headers=H(env))
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == [f["name"] for f in b["files"]]
    # re-open gives them back for editing; the batch history records it
    assert api.post(f"/api/databridge/batches/{b['id']}/reopen", headers=H(env)).json()["reopened"]
    assert api.get(f"/api/databridge/documents/{ids[0]}", headers=H(env)).json()["status"] == "ready"
    hist = api.get("/api/databridge/batches?client_id=cl1", headers=H(env)).json()["batches"]
    assert hist[0]["status"] == "reopened"
    assert api.post(f"/api/databridge/batches/{b['id']}/undo", headers=H(env)).status_code == 400      # Tally batches are re-opened, not undone


def test_test_first_exports_three_and_marks_nothing(api, env):
    ids = ready_ids(api, env)
    r = api.post("/api/databridge/export/run", json=export_body(ids, test_first=True), headers=H(env)).json()["batch"]
    assert r["test"] is True and r["count"] == 3 and all(f["name"].startswith("Acme Traders 2025-26 TEST") for f in r["files"])
    assert len(ready_ids(api, env)) == len(ids)


def test_documents_still_in_review_are_left_out_with_the_reason(api, env):
    allrows = api.get("/api/databridge/documents?client_id=cl1&kind=purchase&page_size=200", headers=H(env)).json()["documents"]
    review = next(d for d in allrows if d["status"] == "needs_review")
    pv = api.post("/api/databridge/export/preview", json=export_body([review["id"]] + ready_ids(api, env)[:1]), headers=H(env)).json()
    assert pv["left_out_count"] == 1 and "review" in pv["left_out"][0]["reason"]


def test_sales_export_uses_output_ledgers_and_sales_voucher_type(api, env):
    sales_pdf = invoice_pdf(no="S-1")
    r = api.post("/api/databridge/documents/upload", files={"file": ("s.pdf", sales_pdf, "application/pdf")},
                 data={"client_id": "cl1", "kind": "sales", "fy": FY, "mode": "accounting"}, headers=H(env)).json()["document"]
    api.patch(f"/api/databridge/documents/{r['id']}", json={"party_name": "Krishna Traders", "confirm": True}, headers=H(env))
    b = api.post("/api/databridge/export/run", json=export_body([r["id"]], kind="sales"), headers=H(env)).json()["batch"]
    name = next(f["name"] for f in b["files"] if f["kind"] == "vouchers")
    x = api.get(f"/api/databridge/batches/{b['id']}/file", params={"name": name}, headers=H(env)).content.decode()
    v = ET.fromstring(x.encode()).find(".//VOUCHER")
    assert v.get("VCHTYPE") == "Sales"
    names = [e.findtext("LEDGERNAME") for e in v.findall("LEDGERENTRIES.LIST")]
    assert "Output CGST" in names and "Sales" in names


# ------------------------------------------------------------------ bank statements (700-800 lines)


def statement_csv(n=800):
    parties = ["UPI/DR/{ref}/SWIGGY/ICIC/swiggy@icici/food", "UPI/DR/{ref}/AMAZON PAY/YESB/amazonpay@yesb/order", "NEFT*HDFC*{ref}*RENT TO LANDLORD",
               "UPI/CR/{ref}/MEHTA STORES/HDFC/mehta@hdfc/inv", "NEFT*SBIN*{ref}*SHREE METALS", "UPI/DR/{ref}/AIRTEL/AXIS/airtel@axis/recharge",
               "UPI/CR/{ref}/PATEL AND SONS/ICIC/patel@icici/bill", "SMS CHARGES QTR", "ATM WDL SELF", "UPI/DR/{ref}/ZOMATO/HDFC/zomato@hdfc/food"]
    start = date(2025, 4, 1)
    bal = 500000.0
    rows = [["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    for i in range(n):
        d = start + timedelta(days=i * 350 // n)
        tmpl = parties[i % len(parties)]
        narr = tmpl.format(ref=100000000 + i)
        credit = "CR/" in narr
        amt = 1000 + (i * 37) % 4000
        bal = round(bal + (amt if credit else -amt), 2)
        rows.append([d.strftime("%d-%m-%Y"), narr, str(100000000 + i), "" if credit else f"{amt:.2f}", f"{amt:.2f}" if credit else "", f"{bal:.2f}"])
    buf = io.StringIO()
    import csv
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode()


def read_statement(api, env, data, name="stmt.csv", **kw):
    return api.post("/api/databridge/bank/read", files={"file": (name, data, "text/csv")},
                    data={"client_id": "cl1", "fy": FY, "bank_ledger": "HDFC Bank", **kw}, headers=H(env))


def test_800_line_statement_reads_groups_by_party_and_stays_quick(api, env):
    t0 = time.time()
    r = read_statement(api, env, statement_csv(800))
    assert r.status_code == 200, r.text
    j = r.json()
    sid = j["statement"]["id"]
    assert j["counts"]["total"] == 800 and j["statement"]["check"]["breaks"] == 0 and j["statement"]["check"]["ok"]
    parties = api.get(f"/api/databridge/bank/parties?statement_id={sid}&page_size=100", headers=H(env)).json()
    assert parties["lines"] == 800 and 8 <= parties["total"] <= 12                 # ~10 parties, not 800 rows to decide
    assert parties["parties"][0]["count"] >= 80
    atm = [p for p in parties["parties"] if "ATM" in p["party"].upper()]
    assert atm and atm[0]["vtype"] == "Contra"                                     # cash withdrawals are Contra, and the party row says so
    assert all(p["vtype"] == "" for p in parties["parties"] if "ATM" not in p["party"].upper())
    lines = api.get(f"/api/databridge/bank/lines?statement_id={sid}&page_size=50&page=3", headers=H(env)).json()
    assert lines["total"] == 800 and len(lines["lines"]) == 50
    assert time.time() - t0 < 25
    # same file again adds nothing
    again = read_statement(api, env, statement_csv(800), name="stmt-again.csv")
    assert again.status_code == 200 and again.json()["statement"]["count"] == 0 and again.json()["statement"]["skipped_duplicates"] == 800
    api.delete(f"/api/databridge/bank/statements/{again.json()['statement']['id']}", headers=H(env))
    pytest.sid = sid


def test_one_choice_settles_every_line_of_a_party_and_is_remembered(api, env):
    sid = pytest.sid
    parties = api.get(f"/api/databridge/bank/parties?statement_id={sid}&page_size=100", headers=H(env)).json()["parties"]
    swiggy = next(p for p in parties if "SWIGGY" in p["party"].upper())
    n = swiggy["count"]
    r = api.post("/api/databridge/bank/assign", json={"statement_id": sid, "party_keys": [swiggy["key"]], "ledger": "Staff Welfare", "group": "Indirect Expenses"}, headers=H(env)).json()
    assert r["updated"] == n and r["remembered"] == 1
    # the next statement starts with that choice already made
    nxt = read_statement(api, env, statement_csv(60).replace(b"2025", b"2025"), name="more.csv", bank_ledger="ICICI Bank").json()
    ps = api.get(f"/api/databridge/bank/parties?statement_id={nxt['statement']['id']}&page_size=100", headers=H(env)).json()["parties"]
    sw = next(p for p in ps if "SWIGGY" in p["party"].upper())
    assert sw["ledger"] == "Staff Welfare" and sw["how"] == "rule"
    api.delete(f"/api/databridge/bank/statements/{nxt['statement']['id']}", headers=H(env))


def test_bank_vouchers_for_all_lines_export_as_split_tally_files_that_balance(api, env):
    sid = pytest.sid
    # settle everything left in one go (the "everything shown" action), contra for cash
    api.post("/api/databridge/bank/assign", json={"statement_id": sid, "all_matching": True, "status": "needs", "ledger": "Suspense", "group": "Suspense A/c"}, headers=H(env))
    api.post("/api/databridge/bank/assign", json={"statement_id": sid, "all_matching": True, "status": "guessed", "ledger": "Misc Expenses", "group": "Indirect Expenses"}, headers=H(env))
    body = {"client_id": "cl1", "fy": FY, "source": "bank", "statement_id": sid, "target": "tally", "fmt": "xml", "tally_company": "Acme Traders"}
    pv = api.post("/api/databridge/export/preview", json=body, headers=H(env)).json()
    assert pv["count"] == 800 and pv["left_out_count"] == 0
    assert [f["kind"] for f in pv["files"]] == ["masters", "vouchers", "vouchers", "vouchers", "vouchers"]     # 800 lines -> 4 files of 250
    b = api.post("/api/databridge/export/run", json=body, headers=H(env)).json()["batch"]
    total = 0
    for f in b["files"]:
        xml = api.get(f"/api/databridge/batches/{b['id']}/file", params={"name": f["name"]}, headers=H(env)).content.decode()
        assert dt.verify_xml(xml) == []
        total += len(ET.fromstring(xml.encode()).findall(".//VOUCHER"))
    assert total == 800
    types = {v.findtext("VOUCHERTYPENAME") for f in b["files"] if f["kind"] == "vouchers"
             for v in ET.fromstring(api.get(f"/api/databridge/batches/{b['id']}/file", params={"name": f["name"]}, headers=H(env)).content).findall(".//VOUCHER")}
    assert types <= {"Payment", "Receipt", "Contra"} and {"Payment", "Receipt"} <= types
    assert api.post(f"/api/databridge/batches/{b['id']}/reopen", headers=H(env)).status_code == 200


# ------------------------------------------------------------------ Finix


def journal(env, source_prefix):
    return run(env[1].journal_entries.find({"source": {"$regex": f"^{source_prefix}"}}).to_list(5000))


def test_finix_needs_a_company_and_refuses_when_a_ledger_is_missing(api, env):
    steel = next(d for d in api.get("/api/databridge/documents?client_id=cl1&kind=purchase&status=ready&page_size=200", headers=H(env)).json()["documents"]
                 if d["file_name"] == "inv.pdf")
    body = export_body([steel["id"]], target="finix")
    assert api.post("/api/databridge/export/preview", json=body, headers=H(env)).status_code == 400            # no company chosen
    pv = api.post("/api/databridge/export/preview", json={**body, "finix_company_id": CO}, headers=H(env)).json()
    assert pv["finix"]["company"] == "Databridge Co" and "Purchases - Steel" in pv["finix"]["problems"][0]
    refused = api.post("/api/databridge/export/run", json={**body, "finix_company_id": CO}, headers=H(env))
    assert refused.status_code == 400 and not journal(env, "databridge")                                       # nothing posted
    ok = api.post("/api/databridge/export/preview", json={**body, "finix_company_id": CO, "create_missing": True}, headers=H(env)).json()
    assert "Purchases - Steel" in ok["finix"]["will_create_ledgers"] and ok["finix"]["problems"] == []
    assert api.get(f"/api/databridge/documents/{steel['id']}", headers=H(env)).json()["status"] == "ready"


def test_finix_posting_balances_is_numbered_and_can_be_undone(api, env):
    ids = ready_ids(api, env)[:3]
    body = export_body(ids, target="finix", finix_company_id=CO, create_missing=True)
    r = api.post("/api/databridge/export/run", json=body, headers=H(env))
    assert r.status_code == 200, r.text
    b = r.json()["batch"]
    assert b["target"] == "finix" and len(b["entry_ids"]) == 3 and b["finix_company_name"] == "Databridge Co"
    entries = journal(env, "databridge_purchase")
    assert len(entries) == 3 and all(e["company_id"] == CO and e["voucher_type"] == "purchase" and e["voucher_no"] for e in entries)
    for e in entries:
        lines = run(env[1].journal_lines.find({"entry_id": e["id"]}).to_list(50))
        assert round(sum(l["debit"] for l in lines) - sum(l["credit"] for l in lines), 2) == 0
    for i in ids:
        assert api.get(f"/api/databridge/documents/{i}", headers=H(env)).json()["status"] == "exported"
    # posting the same documents again is refused, not doubled
    again = api.post("/api/databridge/export/run", json=body, headers=H(env))
    assert again.status_code == 400
    # a locked period blocks the undo, with the reason
    run(env[1].accounting_locks.insert_one({"company_id": CO, "is_active": True, "locked_until_date": "2026-03-31", "id": "lk1"}))
    hist = api.get("/api/databridge/batches?client_id=cl1", headers=H(env)).json()["batches"]
    assert "locked" in (next(x for x in hist if x["id"] == b["id"])["undo_blocked"] or "").lower()
    assert api.post(f"/api/databridge/batches/{b['id']}/undo", headers=H(env)).status_code == 400
    assert len(journal(env, "databridge_purchase")) == 3
    run(env[1].accounting_locks.delete_many({"id": "lk1"}))
    done = api.post(f"/api/databridge/batches/{b['id']}/undo", headers=H(env))
    assert done.status_code == 200 and done.json()["entries_removed"] == 3
    assert journal(env, "databridge_purchase") == []
    assert run(env[1].journal_lines.count_documents({"source": "x"})) == 0
    for i in ids:
        assert api.get(f"/api/databridge/documents/{i}", headers=H(env)).json()["status"] == "ready"
    assert api.post(f"/api/databridge/batches/{b['id']}/undo", headers=H(env)).status_code == 409           # only once


def test_finix_posts_bank_lines_as_payments_and_receipts(api, env):
    sid = pytest.sid
    api.post("/api/databridge/bank/assign", json={"statement_id": sid, "all_matching": True, "status": "matched", "ledger": "Misc Expenses", "group": "Indirect Expenses"}, headers=H(env))
    body = {"client_id": "cl1", "fy": FY, "source": "bank", "statement_id": sid, "target": "finix", "fmt": "xml", "finix_company_id": CO, "create_missing": True}
    r = api.post("/api/databridge/export/run", json=body, headers=H(env))
    assert r.status_code == 200, r.text
    b = r.json()["batch"]
    assert b["count"] == 800
    ents = journal(env, "databridge_bank")
    assert len(ents) == 800
    by = {}
    for e in ents:
        by[e["voucher_type"]] = by.get(e["voucher_type"], 0) + 1
    assert set(by) <= {"payment", "receipt", "contra", "journal"} and by.get("payment", 0) > 0 and by.get("receipt", 0) > 0
    assert api.post(f"/api/databridge/batches/{b['id']}/undo", headers=H(env)).json()["entries_removed"] == 800
    assert journal(env, "databridge_bank") == []
