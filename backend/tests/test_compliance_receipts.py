"""MCA receipts: read, matched to the company, and saved once. Every company, CIN and SRN here is made up."""
import asyncio
import io

import pytest
from fastapi import HTTPException, UploadFile
from mongomock_motor import AsyncMongoMockClient

from backend import compliance as core, compliance_receipts as cr
from backend.models import User

CIN = "U12345GJ2020PTC123456"


def run(coro):
    return asyncio.run(coro)


def receipt(srn="AC1234567", day="23/01/2026", cin=CIN, name="SAMPLE FOODS PRIVATE LIMITED", form="AOC-4", normal="300",
            additional="0", total="300", words="Three Hundred"):
    return f"""MINISTRY OF CORPORATE AFFAIRS
RECEIPT
G.A.R.7
SRN: {srn}/ BharatKoshOrderId :1-24106190000
SRN Date: {day} 16:08:23
Service Request Date:
27/01/2026
RECEIVED FROM:
Name: A PERSON
Address: SOMEWHERE, Surat, Gujarat, 395001
ENTITY ON WHOSE BEHALF MONEY IS PAID
LLPIN/CIN/DIN: {cin}
Name: {name}
Address: ELSEWHERE, Gujarat, 364002
FULL PARTICULARS OF REMITTANCE
Service Type: eFiling
Service Description Type of Fee Amount (Rs.)
Fee for {form} Normal {normal}
Additional {additional}
Total {total}
Mode of Payment: Online
Received Payment Rupees: {words}  Rupees Only.
Note: please refer Rule 10 of the Companies (Registration offices and Fees) Rules, 2014"""


def pdf(*texts):
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    page = canvas.Canvas(out)
    for text in texts:
        for i, line in enumerate(text.splitlines()):
            page.drawString(40, 800 - 16 * i, line)
        page.showPage()
    page.save()
    return out.getvalue()


def files(*items):
    return [UploadFile(file=io.BytesIO(raw), filename=name) for name, raw in items]


ADMIN = User.model_construct(id="u1", role="admin", full_name="Asha", email="a@x.in", departments=[], permissions={})


@pytest.fixture
def db(monkeypatch):
    store = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(cr, "db", store)
    monkeypatch.setattr(core, "db", store)

    async def seed():
        await store.clients.insert_many([
            {"id": "c1", "company_name": "Sample Foods Pvt. Ltd.", "cin": CIN},
            {"id": "c2", "company_name": "Demo Lifecare Private Limited"},
            {"id": "c3", "company_name": "Example Traders LLP", "llpin": "AAB-1234"}])
        await store.compliance_masters.insert_many([
            {"id": "m1", "name": "AOC-4 Filing", "category": "ROC", "fy_year": "2024-25"},
            {"id": "m2", "name": "AOC-4 Filing", "category": "ROC", "fy_year": "2025-26", "govt_fees": True},
            {"id": "m3", "name": "MGT 7", "category": "ROC", "fy_year": "2024-25"},
            {"id": "m4", "name": "GSTR-9", "category": "GST", "fy_year": "2024-25"}])
        await store.compliance_assignments.insert_many([
            {"id": f"a{i}", "compliance_id": f"m{i}", "client_id": "c1", "client_name": "Sample Foods", "status": "not_started"}
            for i in (1, 2, 3, 4)])

    run(seed())
    return store


def read(*items, **kw):
    return run(cr.read_receipts(files(*items), kw.get("compliance_id"), kw.get("client_id"), ADMIN))["items"]


def save(*rows):
    return run(cr.save_receipts(cr.ReceiptsIn(rows=[{k: v for k, v in r.items() if k in cr.ReceiptRow.model_fields} for r in rows]), ADMIN))


def test_the_facts_on_a_receipt():
    r = cr.parse_receipt(receipt(normal="1,000", additional="200", total="1200", words="One Thousand Two Hundred"))
    assert (r["srn"], r["cin"], r["company"], r["form"]) == ("AC1234567", CIN, "SAMPLE FOODS PRIVATE LIMITED", "AOC-4")
    assert (r["normal"], r["additional"], r["amount"], r["payment_date"]) == (1000, 200, 1200, "2026-01-23")
    assert r["fy_year"] == "2024-25" and r["notes"] == []          # a yearly return is for the year before
    assert cr.parse_receipt(receipt(form="DIR-12"))["fy_year"] == "2025-26"
    assert cr.parse_receipt("Tax invoice 123") is None


def test_figures_that_do_not_agree_are_questioned():
    assert cr.parse_receipt(receipt(words="Three Thousand"))["notes"]
    assert cr.parse_receipt(receipt(additional="100"))["notes"]
    assert cr.words_to_number("One Lakh Twenty Three Thousand Four Hundred Five") == 123405


def test_a_poor_scan_still_gives_the_amount_in_words():
    r = cr.parse_receipt(receipt().replace("Fee for AOC-4 Normal 300\nAdditional 0\nTotal 300", "ee rr"))
    assert (r["amount"], r["form"], r["srn"]) == (300, "", "AC1234567") and len(r["notes"]) == 2


def test_form_names():
    assert cr.form_codes("MGT-7 / MGT-7A Filing") == {"MGT7", "MGT7A"}
    assert cr.form_codes("AOC 4 FY 2025-26") == {"AOC4"}
    assert cr.form_codes("RUN") == {"RUN"}


def test_company_by_cin_then_exact_name_and_never_by_a_lookalike(db):
    clients = run(db.clients.find({}, {"_id": 0}).to_list(9))
    who = lambda **k: cr.find_company(cr.parse_receipt(receipt(**k)), clients)
    assert who(name="OLD NAME PRIVATE LIMITED")["client_id"] == "c1"
    assert who(cin="AAB-1234", name="X")["client_id"] == "c3"
    assert who(cin="U99999GJ2023PTC999999", name="DEMO LIFECARE PRIVATE LIMITED")["client_id"] == "c2"
    near = who(cin="U99999GJ2023PTC999999", name="DEMO LIFESCIENCE PRIVATE LIMITED")
    assert near["client_id"] is None and near["candidates"][0]["id"] == "c2"
    clash = who(cin="U99999GJ2023PTC999999", name="SAMPLE FOODS PRIVATE LIMITED")
    assert clash["client_id"] is None and "CIN" in clash["note"]


def test_receipts_go_to_the_right_year_and_are_saved_once(db):
    rows = read(("a.pdf", pdf(receipt(), receipt(srn="AC7654321", form="MGT-7A"))), ("b.pdf", pdf(receipt(srn="AB1111111", form="DIR-12"))),
                ("again.pdf", pdf(receipt())), ("note.txt", b"hello"))
    assert [(r["status"], r["place"]) for r in rows] == [("ready", "a1"), ("ready", "a3"), ("ready", "direct"),
                                                        ("duplicate", "direct"), ("unreadable", "direct")]
    assert run(db.standalone_govt_fees.count_documents({})) == 0           # reading saves nothing
    out = save(*rows[:3])
    assert (out["saved"], out["failed"]) == (3, 0)
    a = run(db.compliance_assignments.find_one({"id": "a1"}))
    assert (a["govt_fees_amount"], a["govt_fees_srn"], a["status"], a["payment_date"]) == (300, "AC1234567", "filed", "2026-01-23")
    assert run(db.compliance_masters.find_one({"id": "m1"}))["govt_fees"] is True     # so it reaches the client's bill
    fee = run(db.standalone_govt_fees.find_one({"srn": "AB1111111"}))
    assert (fee["client_id"], fee["title"], fee["status"], fee["amount"]) == ("c1", "DIR-12", "paid", 300)
    assert save(*rows[:3])["saved"] == 0
    assert {r["status"] for r in read(("a.pdf", pdf(receipt())), ("b.pdf", pdf(receipt(srn="AB1111111"))))} == {"duplicate"}


def test_a_receipt_uploaded_from_a_row(db):
    other = read(("d.pdf", pdf(receipt(form="DIR-12"))), compliance_id="m1", client_id="c1")[0]
    assert (other["status"], other["place"]) == ("check", "direct")
    early = read(("a.pdf", pdf(receipt())), compliance_id="m2", client_id="c1")[0]      # paid before FY 2025-26 was over
    assert (early["place"], early["status"]) == ("a1", "check")
    late = read(("a.pdf", pdf(receipt(day="28/12/2026"))), compliance_id="m1", client_id="c1")[0]
    assert (late["place"], late["status"]) == ("a1", "ready")                            # a late filing of an older year
    wrong = read(("a.pdf", pdf(receipt())), compliance_id="m1", client_id="c2")[0]
    assert wrong["client_id"] == "c1" and wrong["status"] == "check"


def test_two_receipts_for_one_row_keep_both_payments(db):
    rows = read(("a.pdf", pdf(receipt())), ("b.pdf", pdf(receipt(srn="AC2222222"))), compliance_id="m1")
    assert [(r["place"], r["status"]) for r in rows] == [("a1", "ready"), ("direct", "check")]
    assert save(*rows)["saved"] == 2


def test_staff_see_only_their_department(db):
    gst = User.model_construct(id="u2", role="staff", full_name="G", email="g@x.in", departments=["gst"], permissions={})
    assert [r["category"] for r in run(cr._places(["c1"], gst))["c1"]] == ["GST"]
    bad = {**read(("a.pdf", pdf(receipt())))[0]}
    out = run(cr.save_receipts(cr.ReceiptsIn(rows=[{k: v for k, v in bad.items() if k in cr.ReceiptRow.model_fields}]), gst))
    assert out["saved"] == 0


def test_limits(db):
    with pytest.raises(HTTPException):
        read(*[(f"{i}.pdf", b"%PDF") for i in range(cr.MAX_FILES + 1)])
    row = read(("a.pdf", pdf(receipt())))[0]
    assert save({**row, "amount": 0})["saved"] == 0 and save({**row, "payment_date": "x"})["saved"] == 0
