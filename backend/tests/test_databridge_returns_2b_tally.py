"""Databridge: credit and debit notes, GSTR-2B to purchase entries, split and matched bank lines, the client's ledger names
from Tally, and a batch sent straight to Tally. Made-up names and numbers, through the real routes of the real app."""
import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from backend import databridge_tally as dt  # noqa: E402
from backend.databridge_2b import read_2b  # noqa: E402
from backend.databridge_bills import number_in_text, same_party  # noqa: E402
from backend.databridge_notes import note_details  # noqa: E402
from backend.databridge_tally_names import read_names, usual_ledgers  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402
from backend.tests.test_databridge_e2e import gstin  # noqa: E402

CO, FY = "dbr", "2026-27"
OWN, SUP, FAR, CUS = gstin("24AABCA1234F1Z"), gstin("24AABCK1234F1Z"), gstin("27AAACM4321K1Z"), gstin("24AACCL7788R1Z")


@pytest.fixture(scope="module")
def env():
    with swapped_database("databridge_returns") as e:
        raw = e[1]
        seed_company(raw, CO, "Returns Co")
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": ["finix", "compliance"], "licensed_modules": ["finix", "compliance"]}}))
        for i in ("a", "b", "c", "d", "e", "f"):
            run(raw.clients.insert_one({"id": f"cl-{i}", "company_id": CO, "company_name": f"Sample Client {i.upper()}", "gstin": OWN, "state": "Gujarat"}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    c = TestClient(env[0], raise_server_exceptions=False)
    h = headers(env[2], f"{CO}-admin")

    def call(method, url, **kw):
        r = getattr(c, method)(f"/api/databridge{url}", headers=h, **kw)
        return r
    return call


def ok(r):
    assert r.status_code == 200, (r.status_code, r.text[:600])
    return r.json()


def sheet(rows, title="Sheet1"):
    wb = Workbook()
    wb.active.title = title
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def add_invoices(api, client, kind, rows, returns=False):
    """rows: (no, date, party, gstin, taxable, gst rate, original no)"""
    data = sheet([["Invoice No", "Invoice Date", "Party Name", "GSTIN", "Taxable Value", "GST Rate", "Original Invoice No"], *rows])
    pre = ok(api("post", "/excel/preview", files={"file": ("list.xlsx", data)}, data={"client_id": client, "kind": kind}))
    mapping = {m["field"]: m["column"] for m in pre["mapping"] if m["field"]}
    return ok(api("post", "/excel/import", json={"upload_id": pre["upload_id"], "client_id": client, "kind": kind, "fy": FY, "mapping": mapping,
                                                 "dry_run": False, "is_return": returns}))


def docs(api, client, kind="sales", returns=False, **q):
    return ok(api("get", "/documents", params={"client_id": client, "kind": kind, "fy": FY, "returns": returns, **q}))


# ------------------------------------------------------------------ returns


def _doc(**kw):
    return {"id": "d1", "kind": "sales", "mode": "accounting", "party_name": "Lotus Sample LLP", "party_gstin": CUS, "invoice_no": "CN-7", "invoice_date": "2026-11-20",
            "place_of_supply": "Gujarat", "taxable": 1000, "cgst": 90, "sgst": 90, "igst": 0, "cess": 0, "total": 1180, "items": [], "charges": [],
            "is_return": True, "original_no": "INV-31", "original_date": "2026-11-02", **kw}


def _voucher_xml(v):
    out = dt.build_vouchers_xml([v])
    assert dt.verify_xml(out["xml"], 1) == []
    return ET.fromstring(out["xml"]).find(".//VOUCHER")


def _sides(el):
    return {x.findtext("LEDGERNAME"): float(x.findtext("AMOUNT")) for x in el.findall("LEDGERENTRIES.LIST")}


def test_sales_return_is_a_credit_note_against_its_invoice():
    v = dt.invoice_voucher(_doc())
    assert dt.check_voucher(v, FY) == []
    el = _voucher_xml(v)
    assert el.findtext("VOUCHERTYPENAME") == "Credit Note" and el.findtext("VOUCHERNUMBER") == "CN-7"
    assert (el.findtext("REFERENCE"), el.findtext("REFERENCEDATE")) == ("INV-31", "20261102")
    assert _sides(el) == {"Lotus Sample LLP": 1180.0, "Sales": -1000.0, "Output CGST": -90.0, "Output SGST": -90.0}       # minus = debit
    bill = el.find(".//BILLALLOCATIONS.LIST")
    assert (bill.findtext("NAME"), bill.findtext("BILLTYPE"), bill.findtext("AMOUNT")) == ("INV-31", "Agst Ref", "1180.00")
    assert "INV-31" in el.findtext("NARRATION")


def test_purchase_return_with_items_is_a_debit_note():
    v = dt.invoice_voucher(_doc(kind="purchase", mode="item", original_no="", items=[{"name": "Cotton Roll", "qty": 4, "unit": "Nos", "rate": 250, "amount": 1000, "gst_rate": 18}]))
    assert dt.check_voucher(v, FY) == []
    el = _voucher_xml(v)
    assert el.findtext("VOUCHERTYPENAME") == "Debit Note"
    assert _sides(el) == {"Lotus Sample LLP": -1180.0, "Input CGST": 90.0, "Input SGST": 90.0}
    item = el.find("ALLINVENTORYENTRIES.LIST")
    assert (item.findtext("AMOUNT"), item.findtext("ISDEEMEDPOSITIVE")) == ("1000.00", "No")                                # goods go out
    assert el.find(".//BILLALLOCATIONS.LIST").findtext("BILLTYPE") == "New Ref"                                             # no bill to set it against
    assert {x["ledger"]: x["amount"] for x in dt.flat_lines(v)}["Purchases"] == 1000.0


def test_an_ordinary_invoice_is_written_as_before():
    el = _voucher_xml(dt.invoice_voucher(_doc(is_return=False, invoice_no="INV-31", original_no="X")))
    assert el.findtext("VOUCHERTYPENAME") == "Sales" and _sides(el)["Lotus Sample LLP"] == -1180.0
    assert [(b.findtext("NAME"), b.findtext("BILLTYPE")) for b in el.iter("BILLALLOCATIONS.LIST")] == [("INV-31", "New Ref")]


@pytest.mark.parametrize("text,want", [
    ("CREDIT NOTE\nCredit Note No. : CN/26-27/004\nCredit Note Date : 14/11/2026\nOriginal Invoice No. : INV-101\nOriginal Invoice Date : 05/11/2026", ("CN/26-27/004", "2026-11-14", "INV-101", "2026-11-05")),
    ("Credit Note No. Dated\nCN-12 14-Nov-2026\nOriginal Invoice No. & Date.\nINV-88 dt. 5-Nov-2026", ("CN-12", "2026-11-14", "INV-88", "2026-11-05")),
    ("DEBIT NOTE\nDebit Note # DN-3\nDate: 01-12-2026\nAgainst Bill No: 455", ("DN-3", "2026-12-01", "455", "")),
    ("Credit Note\nNumber CN 9", ("", "", "", "")),
])
def test_what_is_printed_on_a_note(text, want):
    got = note_details(text)
    assert (got["note_no"], got["note_date"], got["original_no"], got["original_date"]) == want


def test_notes_live_beside_the_invoices_and_never_mix(api):
    add_invoices(api, "cl-a", "sales", [["S-1", "05/11/2026", "Lotus Sample LLP", CUS, 1000, 18, ""], ["S-2", "06/11/2026", "Lotus Sample LLP", CUS, 2000, 18, ""]])
    out = add_invoices(api, "cl-a", "sales", [["S-1", "20/11/2026", "Lotus Sample LLP", CUS, -500, 18, "S-2"]], returns=True)
    assert out["summary"]["invoices"] == 1                                       # the same number as an invoice is no duplicate
    inv, notes = docs(api, "cl-a"), docs(api, "cl-a", returns=True)
    assert (inv["counts"]["total"], inv["other_total"], notes["counts"]["total"]) == (2, 1, 1)
    n = notes["documents"][0]
    assert (n["total"], n["original_no"], n["is_return"]) == (590.0, "S-2", True)
    full = ok(api("patch", f"/documents/{n['id']}", json={"original_no": "S-1", "original_date": "2026-11-05", "confirm": True}))
    assert full["status"] == "ready" and full["preview"]["lines"][0] == {"ledger": "Lotus Sample LLP", "dr": 0.0, "cr": 590.0}
    run_ = ok(api("post", "/export/run", json={"client_id": "cl-a", "fy": FY, "kind": "sales", "ids": [n["id"]], "target": "tally"}))
    f = next(x for x in run_["batch"]["files"] if x["kind"] == "vouchers")
    xml = api("get", f"/batches/{run_['batch']['id']}/file", params={"name": f["name"]}).content
    assert ET.fromstring(xml).findtext(".//VOUCHERTYPENAME") == "Credit Note"
    rep = api("post", "/documents/report", json={"client_id": "cl-a", "kind": "sales", "fy": FY, "returns": True})
    ws = load_workbook(io.BytesIO(rep.content)).active
    assert ws.title == "Returns" and "credit note" in ws["A1"].value and ws["G5"].value == "Against invoice"


def test_a_credit_note_dropped_with_the_invoices_goes_to_returns(api):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1)
    for i, t in enumerate(["SAMPLE SUPPLIER PVT LTD", f"GSTIN: {SUP}", "CREDIT NOTE", "Credit Note No: CN-55", "Credit Note Date: 14/11/2026", "Original Invoice No: P-90",
                           "Original Invoice Date: 02/11/2026", "Buyer: Sample Client A", f"Buyer GSTIN: {OWN}", "Taxable Value 1,000.00", "CGST @ 9% 90.00", "SGST @ 9% 90.00", "Total 1,180.00"]):
        c.drawString(60, 800 - 22 * i, t)
    c.save()
    d = ok(api("post", "/documents/upload", files={"file": ("cn.pdf", buf.getvalue(), "application/pdf")}, data={"client_id": "cl-a", "kind": "purchase", "fy": FY}))["document"]
    assert (d["is_return"], d["invoice_no"], d["invoice_date"], d["original_no"], d["total"]) == (True, "CN-55", "2026-11-14", "P-90", 1180.0)
    assert docs(api, "cl-a", "purchase", returns=True)["counts"]["total"] == 1


def test_returns_in_finix_take_the_note_numbers():
    from backend.databridge_finix import _source, journal_lines
    from backend.voucher_numbering import voucher_kind
    v = dt.invoice_voucher(_doc())
    assert voucher_kind(_source(v), []) == "credit_note"
    lines = journal_lines(v, {k: {"account_id": k, "account_name": k} for k in ("lotussamplellp", "sales", "outputcgst", "outputsgst")})
    assert sum(x["debit"] for x in lines) == sum(x["credit"] for x in lines) == 1180.0
    assert next(x for x in lines if x["account_id"] == "lotussamplellp")["credit"] == 1180.0


# ------------------------------------------------------------------ GSTR-2B


def portal_2b(own=OWN):
    """The Excel of the GST portal: a Read me sheet, two heading rows, and the amounts under them."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Financial Year", "2026-27"], ["Tax Period", "November"], ["GSTIN", own]):
        ws.append(r)
    b = wb.create_sheet("B2B")
    head1 = ["GSTIN of supplier", "Trade/Legal name", "Invoice Details", None, None, None, "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)",
             "Tax Amount", None, None, None, "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason"]
    head2 = [None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None, "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"]
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Taxable inward supplies received from registered persons"], head1, head2,
              [SUP, "SAMPLE SUPPLIER PVT LTD", "P-101", "Regular", "05/11/2026", 11800, "Gujarat", "No", 10000, 0, 900, 900, 0, "Nov'26", "11/12/2026", "Yes", ""],
              [SUP, "SAMPLE SUPPLIER PVT LTD", "P-102", "Regular", "12/11/2026", 5900.4, "Gujarat", "No", 5000.35, 0, 450.03, 450.03, 0, "Nov'26", "11/12/2026", "Yes", ""],
              [FAR, "MUMBAI SAMPLE HOTELS", "H/77", "Regular", "18/11/2026", 1180, "Maharashtra", "No", 1000, 180, 0, 0, 0, "Nov'26", "11/12/2026", "No", "POS and supplier state are same"],
              [FAR, "SAMPLE ROADLINES", "GR-9", "Regular", "21/11/2026", 2000, "Gujarat", "Yes", 2000, 100, 0, 0, 0, "Nov'26", "11/12/2026", "Yes", ""],
              [SUP, "SAMPLE SUPPLIER PVT LTD", "P-90", "Regular", "28/03/2026", 1180, "Gujarat", "No", 1000, 0, 90, 90, 0, "Nov'26", "11/12/2026", "Yes", ""]):
        b.append(r)
    n = wb.create_sheet("B2B-CDNR")
    head1n = ["GSTIN of supplier", "Trade/Legal name", "Credit note/Debit note details", None, None, None, None, "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)",
              "Tax Amount", None, None, None, "Period", "Filing Date", "ITC Availability", "Reason"]
    head2n = [None, None, "Note number", "Note type", "Note Supply type", "Note date", "Note Value (₹)", None, None, None, "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"]
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Debit/Credit notes"], head1n, head2n,
              [SUP, "SAMPLE SUPPLIER PVT LTD", "CN-4", "Credit Note", "Regular", "25/11/2026", 590, "Gujarat", "No", 500, 0, 45, 45, 0, "Nov'26", "11/12/2026", "Yes", ""]):
        n.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_2b_file_from_the_portal_excel_json_and_zip():
    got = read_2b(portal_2b(), "112026_2B.xlsx")
    rows = {r["no"]: r for r in got["rows"]}
    assert got["gstin"] == OWN and got["periods"] == ["112026"] and set(rows) == {"P-101", "P-102", "H/77", "GR-9", "P-90", "CN-4"}
    assert (rows["P-101"]["total"], rows["P-102"]["total"], rows["H/77"]["itc"], rows["GR-9"]["rcm"], rows["CN-4"]["doc"]) == (11800.0, 5900.4, False, True, "CN")
    obj = {"data": {"gstin": OWN, "rtnprd": "112026", "docdata": {
        "b2b": [{"ctin": SUP, "trdnm": "SAMPLE SUPPLIER", "inv": [{"inum": "P-101", "dt": "05-11-2026", "val": 11800, "pos": "24", "rev": "N", "itcavl": "Y", "txval": 10000, "cgst": 900, "sgst": 900, "igst": 0, "cess": 0}]}],
        "cdnr": [{"ctin": SUP, "trdnm": "SAMPLE SUPPLIER", "nt": [{"ntnum": "CN-4", "typ": "C", "dt": "25-11-2026", "val": 590, "pos": "24", "rev": "N", "itcavl": "Y", "txval": 500, "cgst": 45, "sgst": 45}]}],
        "impg": [{"refdt": "01-11-2026", "portcd": "INMUN1", "boenum": 123, "boedt": "01-11-2026", "txval": 100, "igst": 18, "cess": 0}]}}}
    js = json.dumps(obj).encode()
    got = read_2b(js, "returns_2b.json")
    assert [(r["no"], r["total"], r["pos"]) for r in got["rows"]] == [("P-101", 11800.0, "Gujarat"), ("CN-4", 590.0, "")] and got["left"]["import"] == 1 and got["gstin"] == OWN
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("a/returns_2b.json", js)
    assert len(read_2b(z.getvalue(), "2b.zip")["rows"]) == 2
    for bad, name in ((sheet([["a", "b"], [1, 2]]), "x.xlsx"), (b"{}", "x.json"), (b"not a file", "x.xlsx")):
        with pytest.raises(ValueError):
            read_2b(bad, name)


def test_2b_makes_only_the_missing_purchase_entries(api):
    add_invoices(api, "cl-b", "purchase", [["p 101", "05/11/2026", "Sample Supplier Pvt Ltd", SUP, 10000, 18, ""], ["P-102", "12/11/2026", "Sample Supplier Pvt Ltd", SUP, 4000, 18, ""]])
    got = ok(api("post", "/gstr2b/read", files={"file": ("2b.xlsx", portal_2b())}, data={"client_id": "cl-b"}))
    st = {r["no"]: r["status"] for r in got["rows"]}
    assert st == {"P-101": "have", "P-102": "differs", "H/77": "new", "GR-9": "new", "P-90": "new", "CN-4": "new"}
    assert (got["summary"]["new"], got["summary"]["no_itc"], got["summary"]["rcm"], got["summary"]["notes"], got["other_gstin"]) == (4, 1, 1, 1, False)
    made = ok(api("post", "/gstr2b/create", json={"client_id": "cl-b", "upload_id": got["upload_id"], "fy": FY, "keys": [r["key"] for r in got["rows"]]}))
    assert (made["created"], made["returns"], made["skipped"], made["years"]) == (4, 1, 2, {"2026-27": 3, "2025-26": 1})
    by = {d["invoice_no"]: d for d in docs(api, "cl-b", "purchase")["documents"]}
    assert (by["H/77"]["taxable"], by["H/77"]["gst"], by["H/77"]["status"]) == (1180.0, 0, "ready")                  # no ITC: the GST is a cost
    assert (by["GR-9"]["total"], by["GR-9"]["gst"], by["GR-9"]["status"]) == (2000.0, 0, "needs_review")              # reverse charge: a person looks
    assert docs(api, "cl-b", "purchase", returns=True)["documents"][0]["invoice_no"] == "CN-4"
    again = ok(api("post", "/gstr2b/read", files={"file": ("2b.xlsx", portal_2b(FAR))}, data={"client_id": "cl-b"}))
    assert again["summary"]["new"] == 0 and again["other_gstin"] is True                                               # the same file twice enters nothing


# ------------------------------------------------------------------ bank: bills and splits


def statement(api, client, lines):
    """lines: (date, narration, withdrawal, deposit)"""
    bal, rows = 100000.0, [["Date", "Narration", "Withdrawal", "Deposit", "Balance"]]
    for d, n, w, c in lines:
        bal += (c or 0) - (w or 0)
        rows.append([d, n, w, c, round(bal, 2)])
    s = ok(api("post", "/bank/read", files={"file": ("st.xlsx", sheet(rows))}, data={"client_id": client, "fy": FY, "bank_ledger": "Sample Bank A/c"}))["statement"]
    return s["id"], ok(api("get", "/bank/lines", params={"statement_id": s["id"]}))["lines"]


def bank_xml(api, client, sid):
    b = ok(api("post", "/export/run", json={"client_id": client, "fy": FY, "source": "bank", "statement_id": sid, "target": "tally"}))["batch"]
    name = next(f["name"] for f in b["files"] if f["kind"] == "vouchers")
    raw = api("get", f"/batches/{b['id']}/file", params={"name": name}).content.decode()
    assert dt.verify_xml(raw) == []
    return ET.fromstring(raw).findall(".//VOUCHER")


def test_names_in_a_narration():
    assert same_party("KRISHNA TRADER", "Krishna Traders Pvt Ltd") and same_party("LOTUS SAMPLE", "M/s Lotus Sample LLP")
    assert not same_party("KRISHNA STEEL", "Krishna Traders Pvt Ltd") and not same_party("RAM", "Ram Traders") and not same_party("", "X")
    assert number_in_text("INV-101", "NEFT LOTUS inv 101 paid") and not number_in_text("101", "REF 1018") and not number_in_text("36", "UTR 36")


def test_receipts_are_matched_to_invoices(api):
    add_invoices(api, "cl-c", "sales", [["INV-201", "01/11/2026", "Lotus Sample LLP", CUS, 1000, 18, ""], ["INV-202", "02/11/2026", "Lotus Sample LLP", CUS, 2000, 18, ""],
                                        ["INV-203", "03/11/2026", "Marigold Traders", "", 5000, 18, ""], ["INV-204", "04/11/2026", "Marigold Traders", "", 5000, 18, ""]])
    add_invoices(api, "cl-c", "sales", [["CN-1", "10/11/2026", "Lotus Sample LLP", CUS, 500, 18, "INV-202"]], returns=True)
    sid, lines = statement(api, "cl-c", [("05/11/2026", "NEFT CR-HDFC0001-LOTUS SAMPLE LLP-UTR1", None, 1180), ("06/11/2026", "NEFT CR-HDFC0001-LOTUS SAMPLE LLP-UTR2", None, 1770),
                                         ("07/11/2026", "NEFT CR-ICIC0001-MARIGOLD TRADERS-UTR3", None, 5900), ("08/11/2026", "NEFT CR-ICIC0001-MARIGOLD TRADERS-INV204 PART-UTR4", None, 900)])
    out = ok(api("post", "/bank/match", json={"statement_id": sid}))
    assert out["matched"] == 3
    now = ok(api("get", "/bank/lines", params={"statement_id": sid}))["lines"]
    assert [[(b["ref"], b["amount"]) for b in l.get("bills") or []] for l in now] == [
        [("INV-201", 1180.0)], [("INV-202", 1770.0)], [], [("INV-204", 900.0)]]                     # 202 is 2,360 less the 590 credit note; 5,900 fits two bills
    assert (now[0]["ledger"], now[0]["group"], now[0]["status"]) == ("Lotus Sample LLP", "Sundry Debtors", "matched")
    box = ok(api("get", f"/bank/lines/{now[2]['id']}/bills"))
    assert [(b["ref"], b["open"], b["mine"]) for b in box["bills"]] == [("INV-203", 5900.0, True), ("INV-204", 5000.0, True)] and box["side"] == "sales"
    first = box["bills"][0]
    url = f"/bank/lines/{now[2]['id']}/bills"
    assert api("put", url, json={"bills": [{"doc_id": first["doc_id"], "ref": first["ref"], "amount": 6000}]}).status_code == 400
    ok(api("put", url, json={"bills": [{"doc_id": first["doc_id"], "ref": first["ref"], "amount": 5000}]}))
    vs = bank_xml(api, "cl-c", sid)
    part = vs[2].findall("LEDGERENTRIES.LIST")[1]
    assert part.findtext("LEDGERNAME") == "Marigold Traders" and [(b.findtext("NAME"), b.findtext("BILLTYPE"), b.findtext("AMOUNT")) for b in part.findall("BILLALLOCATIONS.LIST")] == [
        ("INV-203", "Agst Ref", "5000.00"), (None, "On Account", "900.00")]
    assert api("put", url, json={"bills": []}).status_code == 409                                     # exported: re-open first


def test_one_payment_split_over_ledgers(api):
    add_invoices(api, "cl-d", "purchase", [["R-5", "01/11/2026", "Sample Landlord", "", 10000, 18, ""]])
    sid, lines = statement(api, "cl-d", [("05/11/2026", "NEFT DR-SAMPLE LANDLORD-NOV RENT", 11800, None), ("06/11/2026", "NEFT CR-LOTUS SAMPLE-LESS TDS", None, 900)])
    url = f"/bank/lines/{lines[0]['id']}/splits"
    rent = {"ledger": "Rent", "group": "Indirect Expenses", "amount": 10000}
    for bad in ([rent], [rent, {"ledger": "Input CGST", "group": "Duties & Taxes", "amount": 900}], [rent, {"ledger": "", "amount": 1800}], [rent, {"ledger": "Cash", "group": "Cash-in-hand", "amount": 1800}]):
        assert api("put", url, json={"splits": bad}).status_code == 400
    ok(api("put", url, json={"splits": [rent, {"ledger": "Input CGST", "group": "Duties & Taxes", "amount": 900}, {"ledger": "Input SGST", "group": "Duties & Taxes", "amount": 900}]}))
    two = f"/bank/lines/{lines[1]['id']}/splits"                                                     # the customer kept 100 as TDS
    ok(api("put", two, json={"splits": [{"ledger": "Lotus Sample LLP", "group": "Sundry Debtors", "amount": 1000}, {"ledger": "TDS Receivable", "group": "Loans & Advances (Asset)", "amount": -100}]}))
    ok(api("put", f"/bank/lines/{lines[1]['id']}/bills", json={"bills": [{"ref": "OLD-9", "amount": 1000}]}))
    g = ok(api("get", "/bank/parties", params={"statement_id": sid}))["parties"]
    assert sorted((x["split"], x["billed"]) for x in g) == [(1, 0), (1, 1)]
    vs = bank_xml(api, "cl-d", sid)
    assert _sides(vs[0]) == {"Rent": -10000.0, "Input CGST": -900.0, "Input SGST": -900.0, "Sample Bank A/c": 11800.0}
    assert _sides(vs[1]) == {"Sample Bank A/c": -900.0, "Lotus Sample LLP": 1000.0, "TDS Receivable": -100.0}
    assert vs[1].find(".//BILLALLOCATIONS.LIST").findtext("NAME") == "OLD-9"


# ------------------------------------------------------------------ names from Tally


TALLY_MASTERS = f"""<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>All Masters</REPORTNAME></REQUESTDESC><REQUESTDATA>
<TALLYMESSAGE xmlns:UDF="TallyUDF"><GROUP NAME="Debtors Surat" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT></GROUP></TALLYMESSAGE>
<TALLYMESSAGE xmlns:UDF="TallyUDF"><LEDGER NAME="LOTUS SAMPLE (SURAT)" RESERVEDNAME=""><PARENT>Debtors Surat</PARENT><PARTYGSTIN>{CUS}</PARTYGSTIN><UDF:X DESC="a">1</UDF:X></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Marigold Traders"><PARENT>Debtors Surat</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="OUTPUT CGST A/C"><PARENT>Duties &amp; Taxes</PARENT><GSTDUTYHEAD>Central Tax</GSTDUTYHEAD></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="OUTPUT SGST A/C"><PARENT>Duties &amp; Taxes</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="INPUT CGST 9%"><PARENT>Duties &amp; Taxes</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="INPUT CGST 2.5%"><PARENT>Duties &amp; Taxes</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Sales A/c"><PARENT>Sales Accounts</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Profit &amp; Loss A/c"><PARENT>&#4; Primary</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Cotton Roll"><BASEUNITS>Nos</BASEUNITS></STOCKITEM></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"""


def test_reading_tallys_own_list():
    for data in (TALLY_MASTERS.encode(), TALLY_MASTERS.encode("utf-16"), b"\xef\xbb\xbf<?xml version=\"1.0\"?>" + TALLY_MASTERS.encode()):
        got = read_names(data, "Master.xml")
        assert len(got["ledgers"]) == 8 and [i["name"] for i in got["items"]] == ["Cotton Roll"]
        first = got["ledgers"][0]
        assert (first["name"], first["group"], first["own_group"], first["gstin"]) == ("LOTUS SAMPLE (SURAT)", "Sundry Debtors", "Debtors Surat", CUS)
    assert usual_ledgers(got["ledgers"], dt.DEFAULT_OPTIONS) == {"cgst_out": "OUTPUT CGST A/C", "sgst_out": "OUTPUT SGST A/C", "sales_ledger": "Sales A/c"}       # two input ledgers: not guessed
    got = read_names(sheet([["List of Ledgers"], [], ["Name of Ledger", "Under", "GSTIN/UIN"], ["Rent", "Indirect Expenses", ""], ["rent ", "Indirect Expenses", ""], ["Total", "", ""]]), "l.xlsx")
    assert [(x["name"], x["group"]) for x in got["ledgers"]] == [("Rent", "Indirect Expenses")]
    for bad, name in ((b"<A><B/></A>", "x.xml"), (b"<A><B>", "x.xml"), (sheet([["q"], [1]]), "x.xlsx"), (b"zz", "x.xlsx")):
        with pytest.raises(ValueError):
            read_names(bad, name)


def test_tally_names_are_used_and_never_made_again(api):
    add_invoices(api, "cl-e", "sales", [["T-1", "01/11/2026", "Lotus Sample LLP", CUS, 1000, 18, ""], ["T-2", "02/11/2026", "New Party Traders", "", 1000, 18, ""]])
    got = ok(api("post", "/tally-names", files={"file": ("Master.xml", TALLY_MASTERS.encode("utf-16"))}, data={"client_id": "cl-e", "company": "Sample Books 26-27"}))
    assert (got["ledgers"], got["items"], got["invoices_matched"], got["parties_not_in_tally"]) == (8, 1, 1, ["New Party Traders"])
    assert {u["field"]: u["now"] for u in got["usual"]}["cgst_out"] == "OUTPUT CGST A/C"
    st = ok(api("get", "/settings", params={"client_id": "cl-e"}))
    assert st["tally_company"] == "Sample Books 26-27" and st["tally_names"]["ledgers"] == 8 and st["options"]["sales_ledger"] == "Sales A/c"
    add_invoices(api, "cl-e", "sales", [["T-3", "03/11/2026", "Lotus Sample LLP", CUS, 1000, 18, ""]])
    d = {x["invoice_no"]: x["id"] for x in docs(api, "cl-e")["documents"]}
    one = ok(api("get", f"/documents/{d['T-3']}"))
    assert [x["ledger"] for x in one["preview"]["lines"]] == ["LOTUS SAMPLE (SURAT)", "Sales A/c", "OUTPUT CGST A/C", "OUTPUT SGST A/C"]
    pre = ok(api("post", "/export/preview", json={"client_id": "cl-e", "fy": FY, "kind": "sales", "ids": list(d.values()), "target": "tally"}))
    assert pre["will_create"]["names"] == ["New Party Traders"] and pre["already_in_tally"] == 4 and pre["count"] == 3
    b = ok(api("post", "/export/run", json={"client_id": "cl-e", "fy": FY, "kind": "sales", "ids": [d["T-1"]], "target": "tally", "direct": True, "tally_company": "Sample Books 26-27"}))["batch"]
    sent = {m["name"] for m in ok(api("get", f"/tally-send/{b['id']}"))["masters"]}                  # sent straight: Tally is asked then, so all names go along
    assert sent == {"LOTUS SAMPLE (SURAT)", "Sales A/c", "OUTPUT CGST A/C", "OUTPUT SGST A/C"}
    again = ok(api("post", "/tally-names", files={"file": ("Master.xml", TALLY_MASTERS.encode())}, data={"client_id": "cl-e"}))
    assert (again["new"], again["known"]) == (0, 9) and ok(api("get", "/masters", params={"client_id": "cl-e", "count_only": True}))["count"] == 9
    assert ok(api("delete", "/tally-names", params={"client_id": "cl-e"}))["removed"] == 9


# ------------------------------------------------------------------ straight to Tally


def test_a_batch_sent_straight_to_tally(api):
    add_invoices(api, "cl-f", "sales", [[f"F-{n}", "01/11/2026", "Lotus Sample LLP", CUS, 1000 * n, 18, ""] for n in range(1, 5)])
    ids = [x["id"] for x in docs(api, "cl-f")["documents"]]
    req = {"client_id": "cl-f", "fy": FY, "kind": "sales", "ids": ids, "target": "tally", "direct": True}
    assert api("post", "/export/run", json=req).status_code == 400                                   # which company?
    assert api("post", "/export/run", json={**req, "tally_company": "Books", "test_first": True}).status_code == 400
    b = ok(api("post", "/export/run", json={**req, "tally_company": "Books"}))["batch"]
    url = f"/tally-send/{b['id']}"
    p = ok(api("get", url))
    assert len(p["vouchers"]) == 4 and {m["kind"] for m in p["masters"]} == {"ledger"} and p["vouchers"][0]["xml"].startswith("<VOUCHER") and "TALLYMESSAGE" not in p["vouchers"][0]["xml"]
    label = {v["label"].split()[1]: v["id"] for v in p["vouchers"]}
    for v in p["vouchers"]:                                                                          # each piece is the voucher of its own invoice
        assert next(x for x in docs(api, "cl-f")["documents"] if x["id"] == v["id"])["invoice_no"] in v["label"]
    st = ok(api("post", url + "/answers", json={"company": "Books", "answers": [{"id": label["F-1"], "ok": True}, {"id": label["F-2"], "ok": False, "label": "Sales F-2", "message": "No such ledger"},
                                                                               {"id": label["F-3"], "ok": None, "label": "Sales F-3"}, {"id": "someone-else", "ok": True}],
                                                "masters": {"made": 2, "there": 3, "names": ["x"]}}))
    assert (st["done"], len(st["failed"]), len(st["unsure"]), st["left"], st["masters"]["made"]) == (1, 1, 1, 1, 2)
    assert [v["id"] for v in ok(api("get", url))["vouchers"]] == [label["F-4"]]                      # goes on from where it stopped; the unsure one is not repeated
    assert ok(api("post", url + "/found", json={"ids": [label["F-3"]]}))["done"] == 2
    ok(api("post", url + "/answers", json={"answers": [{"id": label["F-4"], "ok": True}]}))
    assert [v["id"] for v in ok(api("post", url + "/again", json={"ids": [label["F-2"]]})) and ok(api("get", url))["vouchers"]] == [label["F-2"]]
    ok(api("post", url + "/answers", json={"answers": [{"id": label["F-2"], "ok": False, "message": "still no"}]}))
    assert ok(api("post", url + "/give-back"))["given_back"] == 1
    status = {x["invoice_no"]: x["status"] for x in docs(api, "cl-f")["documents"]}
    assert status == {"F-1": "exported", "F-2": "ready", "F-3": "exported", "F-4": "exported"}
    row = ok(api("get", "/batches", params={"client_id": "cl-f"}))["batches"][0]
    assert row["tally"]["done"] == 3 and row["count"] == 3 and "sent_order" not in row
    plain = ok(api("post", "/export/run", json={"client_id": "cl-f", "fy": FY, "kind": "sales", "ids": [label["F-2"]], "target": "tally"}))["batch"]
    assert api("get", f"/tally-send/{plain['id']}").status_code == 400                                # made as files: never sent as well


# ------------------------------------------------------------------ only an Excel file


def test_excel_only_has_the_entries_and_marks_nothing(api):
    ids = {x["invoice_no"]: x["id"] for x in docs(api, "cl-c")["documents"]}
    before = {x["invoice_no"]: x["status"] for x in docs(api, "cl-c")["documents"]}
    batches = ok(api("get", "/batches", params={"client_id": "cl-c"}))["total"]
    wb = load_workbook(io.BytesIO(api("post", "/documents/report", json={"client_id": "cl-c", "kind": "sales", "fy": FY, "ids": [ids["INV-201"], ids["INV-202"]]}).content))
    rows = [r for r in wb["Ledger entries"].iter_rows(min_row=2, values_only=True) if r[3]]
    assert [(r[2], r[3], r[5], r[6]) for r in rows][:4] == [("INV-201", "Lotus Sample LLP", 1180, None), ("INV-201", "Sales", None, 1000), ("INV-201", "Output CGST", None, 90), ("INV-201", "Output SGST", None, 90)]
    assert sum(r[5] or 0 for r in rows) == sum(r[6] or 0 for r in rows) == 3540
    assert {x["invoice_no"]: x["status"] for x in docs(api, "cl-c")["documents"]} == before and ok(api("get", "/batches", params={"client_id": "cl-c"}))["total"] == batches

    sid, _lines = statement(api, "cl-c", [("05/12/2026", "NEFT DR-SAMPLE PROPERTIES-DEC RENT", 11800, None), ("06/12/2026", "NEFT CR-XQZ UNKNOWN WORKS-UTR77", None, 50), ("07/12/2026", "SMS CHG DEC", 17.7, None)])
    r = api("get", f"/bank/statements/{sid}/excel")
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["Bank lines"]
    assert [ws.cell(5, c).value for c in (2, 4, 7)] == ["NEFT DR-SAMPLE PROPERTIES-DEC RENT", 11800, "Payment"]
    from backend.databridge_report import build_bank_excel
    raw = build_bank_excel([{"date": "2026-12-07", "narration": "=1+1", "debit": 5, "credit": 0, "ledger": "Bank Charges", "how": "rule"}], {"bank_ledger": "B"}, "C", [])
    cell = load_workbook(io.BytesIO(raw))["Bank lines"]["B5"]
    assert cell.value == "=1+1" and cell.data_type != "f"                                            # text that looks like a formula stays text
    lacking = [n for n in range(5, 8) if not ws.cell(n, 8).value]
    assert lacking and all(ws.cell(n, 8).fill.fgColor.rgb.endswith("FFFF00") for n in lacking)
    assert str(wb["Ledger entries"]["A1"].value).startswith(f"{len(lacking)} entr")
    assert not any(x.get("exported") for x in ok(api("get", "/bank/lines", params={"statement_id": sid}))["lines"])
