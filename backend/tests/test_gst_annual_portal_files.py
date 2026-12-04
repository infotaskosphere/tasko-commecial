"""GSTR-9 / 9C from portal PDFs, the portal GSTR-2B Excel and archives (ZIP / nested / TAR / RAR fallbacks).

Synthetic files from backend/tests/gst_portal_pdf_fixture.py: GSTR-1 and GSTR-3B PDFs in the portal's ruled layout
with the "FILED" watermark, the same returns as plain-text PDFs, and GSTR-2B as Excel and JSON."""
import io
import json
import tarfile
import zipfile

import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from backend.gst_annual import parsers as P  # noqa: E402
from backend.gst_annual import portal_files as PF  # noqa: E402
from backend.tests import gst_portal_pdf_fixture as fx  # noqa: E402

G = fx.GSTIN

APR_G1 = {"4A": [1000000.00, 0, 90000.00, 90000.00, 0], "7": [200000.00, 0, 18000.00, 18000.00, 0],
          "EXPWOP": [30000.00, 0, 0, 0, 0], "6A-total": [30000.00, 0, 0, 0, 0],
          "NIL": [-500.00, 0, 0, 0, 0], "9A-amended": [38395.30, 0, 2198.12, 2198.12, 0], "9A": [274.20, 0, 6.86, 6.86, 0],
          "9B": [-50000.00, 0, -4500.00, -4500.00, 0], "12": [1150274.20, 0, 103506.86, 103506.86, 0]}
MAY_G1 = {"4A": [800000.00, 0, 72000.00, 72000.00, 0], "7": [150000.00, 0, 13500.00, 13500.00, 0],
          "NIL": [2500.00, 0, 0, 0, 0], "9B": [10000.00, 0, 900.00, 900.00, 0]}


def _3b(liab, rcm_igst, itc_oth, cgst_pay, sgst_pay):
    return {"3.1a": liab, "3.1b": [30000.00, 0, None, None, 0], "3.1c": [2500.0, None, None, None, None],
            "3.1d": [10000.00, rcm_igst, 0, 0, 0], "3.1e": [0.0, None, None, None, None],
            "itc3": [rcm_igst, 0, 0, 0], "itc5": itc_oth, "rev1": [0, 0, 0, 0], "rev2": [0, 0, 0, 0],
            "pay_Integrated": [0.0, 0.0, 0.0, 0.0, None, 0.0, 0.0, None], "pay_Central": cgst_pay, "pay_State": sgst_pay,
            "pay_Cess": [0.0, None, None, None, 0.0, 0.0, 0.0, None], "rcm_Integrated": [rcm_igst], "rcm_Central": [0.0],
            "rcm_State": [0.0], "rcm_Cess": [0.0]}


APR_3B = _3b([1150274.20, 0, 103506.86, 103506.86, 0], 1800.0, [5000.0, 40000.0, 40000.0, 0],
             [103507.0, 5000.0, 40000.0, None, None, 58507.0, 0.0, 0.0], [103507.0, 0.0, None, 40000.0, None, 63507.0, 0.0, 0.0])
MAY_3B = _3b([960000.00, 0, 86400.00, 86400.00, 0], 900.0, [0.0, 30000.0, 30000.0, 0],
             [86400.0, 0.0, 30000.0, None, None, 56400.0, 120.0, 0.0], [86400.0, 0.0, None, 30000.0, None, 56400.0, 120.0, 0.0])

SUP = [("24AAACS1111A1Z5", "SUPPLIER ONE"), ("24AAACT2222B1Z3", "SUPPLIER TWO")]
APR_2B = [{"gstin": SUP[0][0], "name": SUP[0][1], "inv": "S1/001", "date": "05/04/2025", "txval": 100000.0, "iamt": 0.0, "camt": 9000.0, "samt": 9000.0},
          {"gstin": SUP[1][0], "name": SUP[1][1], "inv": "T-77", "date": "20/04/2025", "txval": 50000.0, "iamt": 9000.0, "camt": 0.0, "samt": 0.0}]
MAY_2B = [{"gstin": SUP[0][0], "name": SUP[0][1], "inv": "S1/014", "date": "12/05/2025", "txval": 40000.0, "iamt": 0.0, "camt": 3600.0, "samt": 3600.0}]
MAY_2BA = [{"gstin": SUP[1][0], "name": SUP[1][1], "inv": "T-77", "orig_inv": "T-77", "date": "20/04/2025", "txval": 52000.0, "iamt": 9360.0,
            "camt": 0.0, "samt": 0.0}]
MAY_CN = [{"gstin": SUP[0][0], "name": SUP[0][1], "inv": "CN-3", "date": "25/05/2025", "txval": 5000.0, "iamt": 0.0, "camt": 450.0, "samt": 450.0}]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("portal")
    out = {}
    fx.make_gstr1_pdf(str(d / f"GSTR1_{G}_042025.pdf"), 4, 2025, APR_G1, "ruled")
    fx.make_gstr1_pdf(str(d / f"GSTR1_{G}_052025.pdf"), 5, 2025, MAY_G1, "text")
    fx.make_gstr3b_pdf(str(d / f"GSTR3B_{G}_042025.pdf"), 4, 2025, APR_3B, "ruled", "new")
    fx.make_gstr3b_pdf(str(d / f"GSTR3B_{G}_052025.pdf"), 5, 2025, MAY_3B, "text", "old")
    fx.make_gstr2b_excel(str(d / f"042025_{G}_GSTR2B.xlsx"), 4, 2025, APR_2B)
    fx.make_gstr2b_excel(str(d / f"052025_{G}_GSTR2B.xlsx"), 5, 2025, MAY_2B, MAY_2BA, MAY_CN)
    (d / f"returns_R2B_{G}_042025.json").write_bytes(fx.gstr2b_json(4, 2025, APR_2B))
    (d / f"returns_R2B_{G}_052025.json").write_bytes(fx.gstr2b_json(5, 2025, MAY_2B, MAY_2BA, MAY_CN))
    for f in d.iterdir():
        out[f.name] = f.read_bytes()
    return out


def _one(name, content):
    docs = P.parse_file(name, content)
    assert len(docs) == 1
    return docs[0]


def _cat(doc, cat, kind):
    return [r for r in doc["records"] if r["cat"] == cat and r["doc"] == kind]


@pytest.mark.parametrize("month", ["042025", "052025"])
def test_gstr1_pdf_both_layouts(files, month):
    doc = _one(f"GSTR1_{G}_{month}.pdf", files[f"GSTR1_{G}_{month}.pdf"])
    assert doc["doc_type"] == "GSTR1_JSON" and doc["label"] == "GSTR-1 (portal PDF)"
    assert not doc["warnings"], doc["warnings"]      # the tables add up to the PDF's own Total Liability
    m = doc["meta"]
    assert m["gstin"] == G and m["periods"] == [month] and m["source"] == "pdf"
    src = APR_G1 if month == "042025" else MAY_G1
    b2b = _cat(doc, "B2B", "INV")[0]
    assert (b2b["txval"], b2b["camt"], b2b["samt"]) == (src["4A"][0], src["4A"][2], src["4A"][3])
    assert _cat(doc, "B2CS", "INV")[0]["txval"] == src["7"][0]
    assert m["nil"]["nil"] == src["NIL"][0]
    if month == "042025":
        cn = _cat(doc, "B2B", "CN")[0]                # 9B net is negative -> a credit note
        assert (cn["txval"], cn["camt"]) == (50000.0, 4500.0)
        assert _cat(doc, "EXPWOP", "INV")[0]["txval"] == 30000.0
        assert m["amendments"] == [{"period": "042025", "table": "9A", "cat": "B2B", "txval": 274.2, "iamt": 0.0,
                                    "camt": 6.86, "samt": 6.86, "csamt": 0.0}]
    else:
        dn = _cat(doc, "B2B", "DN")[0]
        assert dn["txval"] == 10000.0


def test_gstr3b_pdf_both_layouts(files):
    apr = _one(f"GSTR3B_{G}_042025.pdf", files[f"GSTR3B_{G}_042025.pdf"])
    may = _one(f"GSTR3B_{G}_052025.pdf", files[f"GSTR3B_{G}_052025.pdf"])
    for doc in (apr, may):
        assert doc["doc_type"] == "GSTR3B_JSON" and doc["label"] == "GSTR-3B (portal PDF)"
        assert not doc["warnings"], doc["warnings"]
        assert doc["meta"]["gstin"] == G
    a = apr["meta"]["periods"][0]
    assert a["period"] == "042025"
    assert a["osup_det"] == {"txval": 1150274.2, "iamt": 0.0, "camt": 103506.86, "samt": 103506.86, "csamt": 0.0}
    assert a["osup_zero"]["txval"] == 30000.0 and a["isup_rev"]["iamt"] == 1800.0
    assert a["itc_avl"]["ISRC"]["iamt"] == 1800.0 and a["itc_avl"]["OTH"]["camt"] == 40000.0
    assert a["itc_net"]["iamt"] == 6800.0
    assert a["paid"]["itc_detail"]["c_pdi"] == 5000.0 and a["paid"]["itc_detail"]["c_pdc"] == 40000.0
    assert a["paid"]["itc_detail"]["s_pds"] == 40000.0
    assert a["paid"]["cash"] == {"txval": 0.0, "iamt": 1800.0, "camt": 58507.0, "samt": 63507.0, "csamt": 0.0}
    m = may["meta"]["periods"][0]                     # text layout, old 8-column payment table
    assert m["period"] == "052025" and m["osup_det"]["camt"] == 86400.0
    assert m["paid"]["cash"]["camt"] == 56400.0 and m["paid"]["interest"] == 240.0
    assert m["paid"]["itc_detail"]["c_pdc"] == 30000.0


def test_gstr2b_excel_equals_json(files):
    for month in ("042025", "052025"):
        x = _one(f"{month}_{G}_GSTR2B.xlsx", files[f"{month}_{G}_GSTR2B.xlsx"])
        j = _one(f"returns_R2B_{G}_{month}.json", files[f"returns_R2B_{G}_{month}.json"])
        assert x["doc_type"] == "GSTR2B_EXCEL" and j["doc_type"] == "GSTR2B_JSON"
        assert x["meta"]["gstin"] == G and x["meta"]["periods"] == [month]
        key = lambda r: (r["gstin"], r["inv_key"], r["doc"], r["amended"], r["txval"], r["iamt"], r["camt"], r["samt"], r["date"])  # noqa: E731
        assert sorted(map(key, x["records"])) == sorted(map(key, j["records"]))
    may = _one(f"052025_{G}_GSTR2B.xlsx", files[f"052025_{G}_GSTR2B.xlsx"])
    amended = [r for r in may["records"] if r["amended"]][0]
    assert amended["orig_inv"] == "T-77" and amended["txval"] == 52000.0
    cn = [r for r in may["records"] if r["doc"] == "CN"][0]
    assert cn["camt"] == 450.0               # tax amount, not the "ITC to be reduced" columns next to it


def test_archives_nested_and_tar(files):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("3B/" + f"GSTR3B_{G}_042025.pdf", files[f"GSTR3B_{G}_042025.pdf"])
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("CLIENT/GSTR-1/" + f"GSTR1_{G}_042025.pdf", files[f"GSTR1_{G}_042025.pdf"])
        z.writestr("CLIENT/inner.zip", inner.getvalue())
        z.writestr("__MACOSX/._junk", b"x")
        z.writestr("CLIENT/.DS_Store", b"x")
    docs = P.parse_file("year.zip", outer.getvalue())
    assert sorted(d["label"] for d in docs) == ["GSTR-1 (portal PDF)", "GSTR-3B (portal PDF)"]
    tbuf = io.BytesIO()
    with tarfile.open(fileobj=tbuf, mode="w:gz") as t:
        data = files[f"returns_R2B_{G}_042025.json"]
        info = tarfile.TarInfo("x/returns.json")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    assert [d["doc_type"] for d in P.parse_file("y.tar.gz", tbuf.getvalue())] == ["GSTR2B_JSON"]
    bad = P.parse_file("broken.zip", b"PK\x03\x04 not really a zip")
    assert bad[0]["doc_type"] == "UNKNOWN" and "damaged" in bad[0]["warnings"][0]


def test_rar_readers_fall_back_in_order(monkeypatch):
    """RAR goes to the bundled UnRAR library first, then libarchive, then a 7-Zip binary; if none can read it the
    user is told what to do instead of seeing a crash."""
    calls = []

    def fail(name):
        def _f(*_a, **_k):
            calls.append(name)
            raise RuntimeError(f"{name} unavailable")
        return _f

    monkeypatch.setattr(PF, "_rar_unrar_cffi", fail("unrar"))
    monkeypatch.setattr(PF, "_libarchive", lambda content: calls.append("libarchive") or [("a/GSTR3B.json", b"{}")])
    out = PF.extract_archive("x.rar", b"Rar!\x1a\x07\x01\x00....")
    assert calls == ["unrar", "libarchive"] and out == [("a/GSTR3B.json", b"{}")]
    calls.clear()
    monkeypatch.setattr(PF, "_libarchive", fail("libarchive"))
    monkeypatch.setattr(PF, "_seven_zip_binary", fail("7z"))
    monkeypatch.setattr(PF, "_rarfile", fail("rarfile"))
    docs = P.parse_file("x.rar", b"Rar!\x1a\x07\x01\x00....")
    assert calls == ["unrar", "libarchive", "7z", "rarfile"]
    assert docs[0]["doc_type"] == "UNKNOWN" and "Re-save it as a ZIP" in docs[0]["warnings"][0]


def test_bad_and_other_pdfs():
    assert "damaged" in _one("x.pdf", b"%PDF-1.4 garbage")["warnings"][0]
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 800, "Quotation for office chairs")
    c.save()
    doc = _one("quote.pdf", buf.getvalue())
    assert doc["doc_type"] == "UNKNOWN" and "not a GSTR-1" in doc["warnings"][0]


# ── through the app ──────────────────────────────────────────────────────────

pytest.importorskip("mongomock_motor")


@pytest.fixture
def env():
    from fastapi.testclient import TestClient

    from backend.tests.e2e_env import headers, run, seed_company, swapped_database

    with swapped_database("gst_annual_pdf") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha Traders")
        run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {"modules": ["finix", "compliance"],
                                                                           "licensed_modules": ["finix", "compliance"]}}))
        yield TestClient(app), headers(dep, "co-a-admin")


def _row(form, rid):
    return next(r for r in form if r["id"] == rid)


def test_gstr9_from_pdfs_excel_and_json(env, files):
    client, h = env
    rid = client.post("/api/gst-annual/returns", json={"gstin": G, "fy": "2025-26", "legal_name": fx.NAME}, headers=h).json()["id"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(f"ALPHA/{name}", data)
    up = client.post(f"/api/gst-annual/returns/{rid}/upload", files=[("files", ("alpha.zip", buf.getvalue(), "application/zip"))], headers=h)
    assert up.status_code == 200, up.text
    docs = up.json()["documents"]
    assert len(docs) == 8 and not any(d.get("rejected") for d in docs)

    c = client.get(f"/api/gst-annual/returns/{rid}/compute", headers=h).json()
    g9 = c["gstr9"]
    assert c["sources"]["gstr1_from_pdf"] == ["042025", "052025"] and c["sources"]["gstr3b_from_pdf"] == ["042025", "052025"]
    assert _row(g9, "4B")["final"]["txval"] == 1800000.0                       # B2B, both months
    assert _row(g9, "4A")["final"]["txval"] == 350000.0                        # B2C (Table 7)
    assert _row(g9, "4I")["final"]["camt"] == 4500.0 and _row(g9, "4J")["final"]["camt"] == 900.0
    assert _row(g9, "4K")["final"]["camt"] == 6.86                             # 9A net differential
    assert _row(g9, "5A")["final"]["txval"] == 30000.0
    assert _row(g9, "5E")["final"]["txval"] == 2000.0                          # Table 8 is net: April -500, May 2,500
    assert _row(g9, "4G")["final"]["iamt"] == 2700.0
    assert _row(g9, "6D-ip")["final"]["iamt"] == 2700.0                        # RCM credit without books -> registered (6D)
    assert all(abs(v) < 0.01 for v in _row(g9, "6J")["final"].values())
    pay = _row(g9, "9-camt")["final"]
    assert pay["cash"] == 114907.0 and pay["itc_igst"] == 5000.0 and pay["itc_cgst"] == 70000.0
    # GSTR-1 = GSTR-3B every month, and 3B ITC (excluding reverse charge) = 2B
    assert all(abs(m["g1_vs_3b_tax"]) < 0.01 for m in c["outward"]["months"] if m["has_3b"])
    # 2B Excel and JSON of the same month are not counted twice, and the B2BA amendment replaces the April invoice
    assert c["sources"]["gstr2b_records"] == 4
    a8 = _row(g9, "8A")["final"]
    assert a8["iamt"] == 9360.0 and a8["camt"] == 9000.0 + 3600.0 - 450.0

    errs = [e for e in c["validation"]["errors"]]
    assert not errs, errs
    warns = {w["where"] for w in c["validation"]["warnings"]}
    assert "GSTR-9 Table 17" in warns and "Outward recon" in warns

    j9 = client.get(f"/api/gst-annual/returns/{rid}/export/gstr9.json", params={"force": True}, headers=h)
    assert j9.status_code == 200
    body = json.loads(j9.content)
    assert body["table4"]["b2b"]["txval"] == 1800000.0 and body["table4"]["amd_pos"]["camt"] == 6.86
    allowed_negative = {"sub_totalIL", "sub_totalHK", "tover_tax_np", "total_tover", "difference", "differenceABC", "differenceGH"}  # portal allows these

    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from walk(v, k if not path else f"{path}.{k}")
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            yield path, o

    bad = [(p, v) for p, v in walk(body) if v < 0 and not any(seg in allowed_negative for seg in p.split("."))]
    assert not bad, bad
    wp = client.get(f"/api/gst-annual/returns/{rid}/export/working-papers.xlsx", headers=h)
    assert wp.status_code == 200
    from openpyxl import load_workbook

    assert "GSTR-9" in load_workbook(io.BytesIO(wp.content)).sheetnames


def test_json_month_wins_over_pdf_month(env, files):
    """The same month as JSON and PDF is taken from the JSON only."""
    client, h = env
    rid = client.post("/api/gst-annual/returns", json={"gstin": G, "fy": "2025-26"}, headers=h).json()["id"]
    g1_json = json.dumps({"gstin": G, "fp": "042025", "b2b": [{"ctin": "24AAACS1111A1Z5", "inv": [
        {"inum": "A1", "idt": "02-04-2025", "val": 1180000, "pos": "24", "rchrg": "N", "inv_typ": "R",
         "itms": [{"num": 1, "itm_det": {"txval": 1000000.0, "rt": 18, "iamt": 0, "camt": 90000.0, "samt": 90000.0, "csamt": 0}}]}]}]}).encode()
    up = client.post(f"/api/gst-annual/returns/{rid}/upload", headers=h, files=[
        ("files", (f"GSTR1_{G}_042025.pdf", files[f"GSTR1_{G}_042025.pdf"], "application/pdf")),
        ("files", ("GSTR1_042025.json", g1_json, "application/json"))])
    assert up.status_code == 200
    c = client.get(f"/api/gst-annual/returns/{rid}/compute", headers=h).json()
    assert _row(c["gstr9"], "4B")["final"]["txval"] == 1000000.0               # not 2,000,000
    assert _row(c["gstr9"], "4A")["final"].get("txval", 0) == 0                 # PDF's B2C for April ignored
    assert c["sources"]["gstr1_from_pdf"] == []


def test_form_detected_from_title_not_body():
    assert PF._kind_of("FORM GSTR-9\nAnnual Return\n... as declared in Form GSTR-3B and GSTR-1 ...") == "GSTR9"
    assert PF._kind_of("Form GSTR-3B\n[See rule 61(5)]") == "GSTR3B"
    assert PF._kind_of("FORM GSTR-1A\nAmendment of outward supplies") == "GSTR1A"
    assert PF._kind_of("Balance Sheet as at 31 March 2026") == ""


def test_gstr2b_excel_isd_uses_isd_document_not_original_invoice(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    rm = wb.active
    rm.title = "Read me"
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Financial Year", "2025-26"], ["Tax Period", "June"], ["GSTIN", G]):
        rm.append(r)
    wb.create_sheet("B2B").append(["Goods and Services Tax  - GSTR-2B"])
    ws = wb.create_sheet("ISD")
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["ISD Credits"],
              ["GSTIN of ISD", "Trade/Legal name", "ISD Document type", "ISD Document number", "ISD Document date",
               "Original Invoice Number", "Original invoice date", "Input tax distribution by ISD", None, None, None,
               "ISD GSTR-6 Period", "ISD GSTR-6 Filing Date", "Eligibility of ITC"],
              [None] * 7 + ["Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"],
              ["24AAACI9999Q1Z1", "HEAD OFFICE", "Invoice", "ISD/12", "15/06/2025", "ORIG-55", "01/06/2025", 1200, 0, 0, 0,
               "Jun'25", "11/07/2025", "Yes"]):
        ws.append(r)
    path = tmp_path / "062025_2b.xlsx"
    wb.save(path)
    doc = _one(path.name, path.read_bytes())
    assert doc["doc_type"] == "GSTR2B_EXCEL" and doc["meta"]["periods"] == ["062025"]
    r = doc["records"][0]
    assert (r["cat"], r["inv_no"], r["date"], r["iamt"], r["txval"]) == ("ISD", "ISD/12", "2025-06-15", 1200.0, 0.0)
