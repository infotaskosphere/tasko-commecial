"""GSTR-1 from the books: table placement, notes, HSN summary, checks and the tie-out to GSTR-3B."""
import asyncio
import sys
import types
import warnings

import pytest

from backend.gstr1_books import build_gstr1

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a")
OWN = "27AAAAA0000A1Z5"          # Maharashtra
BUYER = "29AABCU9603R1ZM"        # Karnataka


def item(taxable, rate, inter=False, hsn="998314", qty=1):
    tax = round(taxable * rate / 100, 2)
    return {"hsn_sac": hsn, "quantity": qty, "unit": "NOS", "taxable_value": taxable, "gst_rate": rate,
            "igst_amount": tax if inter else 0, "cgst_amount": 0 if inter else tax / 2,
            "sgst_amount": 0 if inter else tax / 2}


def doc(no, kind="tax_invoice", gstin="", state="27", inter=False, items=None, status="sent", date="2026-11-05", **kw):
    items = items or [item(10000, 18, inter)]
    taxable = sum(i["taxable_value"] for i in items)
    tax = sum(i["igst_amount"] + i["cgst_amount"] + i["sgst_amount"] for i in items)
    return {"id": no, "invoice_no": no, "invoice_type": kind, "status": status, "invoice_date": date,
            "client_name": "Buyer", "client_gstin": gstin, "client_state_code": state, "is_interstate": inter,
            "items": items, "total_taxable": taxable, "total_igst": sum(i["igst_amount"] for i in items),
            "total_cgst": sum(i["cgst_amount"] for i in items), "total_sgst": sum(i["sgst_amount"] for i in items),
            "total_gst": tax, "grand_total": taxable + tax, **kw}


def test_tables_and_netting():
    docs = [
        doc("INV1", gstin=BUYER, state="29", inter=True),                                   # B2B inter-state
        doc("INV2", items=[item(50000, 18), item(20000, 5, hsn="1001")]),                   # B2CS intra, two rates
        doc("INV3", state="29", inter=True, items=[item(150000, 18, True)]),                # B2CL (value > 1 lakh)
        doc("INV4", state="29", inter=True, items=[item(20000, 18, True)]),                 # B2CS inter
        doc("CN1", "credit_note", gstin=BUYER, state="29", inter=True, items=[item(1000, 18, True)]),   # CDNR
        doc("CN2", "credit_note", items=[item(2000, 18)]),                                  # nets off B2CS
        doc("INV5", items=[{"hsn_sac": "9954", "quantity": 1, "unit": "NOS", "taxable_value": 7000, "gst_rate": 0,
                            "igst_amount": 0, "cgst_amount": 0, "sgst_amount": 0}]),       # nil
        doc("INVX", status="cancelled"),
        {**doc("PRO1"), "invoice_type": "proforma"},
    ]
    r = build_gstr1(docs, OWN, "2026-11")
    t = r["tables"]
    assert [b["ctin"] for b in t["b2b"]] == [BUYER] and t["b2b"][0]["inv"][0]["pos"] == "29"
    assert t["b2b"][0]["inv"][0]["itms"][0]["igst"] == 1800
    assert len(t["b2cl"]) == 1 and t["b2cl"][0]["inum"] == "INV3"
    intra = {(x["rt"]): x for x in t["b2cs"] if x["sply_ty"] == "INTRA"}
    assert intra[18.0]["taxable"] == 48000 and intra[18.0]["cgst"] == 4320     # 50,000 less credit note 2,000
    assert intra[5.0]["taxable"] == 20000
    assert t["cdnr"][0]["nt"][0]["note_type"] == "C"
    assert t["nil"]["intra_unregistered"]["taxable"] == 7000
    docs_row = {d["type"]: d for d in t["docs"]}
    assert docs_row["tax_invoice"]["total"] == 6 and docs_row["tax_invoice"]["cancelled"] == 1
    assert r["counts"]["documents"] == 7                                        # cancelled and proforma left out
    # Outward = invoices − credit notes, nil invoices left out, same as GSTR-3B 3.1(a)
    assert r["totals"]["outward"]["taxable"] == 10000 + 70000 + 150000 + 20000 - 1000 - 2000
    hs = {(h["hsn_sc"], h["rate"]): h for h in t["hsn"]}
    assert hs[("998314", 18.0)]["taxable"] == 10000 + 50000 + 150000 + 20000 - 1000 - 2000


def test_checks_flag_what_a_layman_would_get_wrong():
    docs = [
        doc("A1", gstin="BADGSTIN"),                                            # bad GSTIN
        doc("A1", items=[item(1000, 18, hsn="")]),                              # duplicate number + no HSN
        doc("A3", state="29", inter=False),                                     # other state but CGST/SGST
        doc("A4", status="draft"),
        doc("A5", items=[{**item(1000, 18), "cgst_amount": 10, "sgst_amount": 10}]),   # tax does not match rate
    ]
    r = build_gstr1(docs, OWN, "2026-11", valid_rates={0, 5, 12, 18, 28})
    codes = {i["code"] for i in r["issues"]}
    assert {"bad_gstin", "duplicate_number", "hsn_missing", "pos_mismatch", "draft", "tax_mismatch"} <= codes
    assert r["ready_to_file"] is False
    clean = build_gstr1([doc("OK1", gstin=BUYER, state="29", inter=True)], OWN, "2026-11", valid_rates={18})
    assert clean["issues"] == [] and clean["ready_to_file"] is True


@pytest.fixture
def inv(monkeypatch):
    import backend.dependencies as dep
    import backend.invoicing as m
    new = AsyncMongoMockClient()["gstr1_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        if name.startswith("backend") and getattr(mod, "db", None) is old:
            monkeypatch.setattr(mod, "db", new)
    monkeypatch.setattr(dep, "db", new)
    return types.SimpleNamespace(m=m, db=new)


def test_gstr1_endpoint_ties_out_to_gstr3b(inv):
    async def go():
        await inv.db.companies.insert_one({"id": "C1", "name": "Alpha", "gstin": OWN})
        rows = [doc("INV1", gstin=BUYER, state="29", inter=True), doc("INV2"),
                doc("CN1", "credit_note", items=[item(1000, 18)]),
                doc("NIL1", items=[{"hsn_sac": "9954", "quantity": 1, "unit": "NOS", "taxable_value": 3000, "gst_rate": 0,
                                    "igst_amount": 0, "cgst_amount": 0, "sgst_amount": 0}]),
                doc("OTHER-MONTH", date="2026-10-30"), doc("X", status="cancelled")]
        for r in rows:
            await inv.db.invoices.insert_one({**r, "company_id": "C1"})
        g1 = await inv.m.gstr1_summary(company_id="C1", month="2026-11", current_user=USER)
        g3 = await inv.m.gstr3b_summary(company_id="C1", month="2026-11", current_user=USER)
        a = g3["t31"]["a_outward_taxable"]
        o = g1["totals"]["outward"]
        assert (o["taxable"], o["igst"], o["cgst"], o["sgst"]) == (a["taxable"], a["igst"], a["cgst"], a["sgst"])
        assert g1["totals"]["nil_exempt"]["taxable"] == g3["t31"]["c_nil_exempt"]["taxable"] == 3000
        assert g1["counts"]["documents"] == 4 and g1["ready_to_file"] is True
        with pytest.raises(Exception):
            await inv.m.gstr1_summary(company_id="all", month="2026-11", current_user=USER)
        with pytest.raises(Exception):
            await inv.m.gstr1_summary(company_id="C1", month="2026-13", current_user=USER)
    asyncio.run(go())
