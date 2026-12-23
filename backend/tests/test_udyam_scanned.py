"""A Udyam certificate saved as pictures (the portal's "Print" often is) is read with OCR, and its OCR text — table
lines with "|" between columns — still fills every field. The text below is OCR output shaped like a real one, with
made-up details."""
from backend.server_modules.routes import client_import_parsing as c

OCR_PAGE = """12/16/26, 12:54 PM Print : Udyam Registration Certificate
Ministry of Micro, Small and Medium Enterprises
UDYAM REGISTRATION CERTIFICATE
UDYAM REGISTRATION NUMBER UDYAM-GJ-01-0123456
NAME OF ENTERPRISE MEHTA TRADERS
|SNo. Classification Year |Enterprise Type Classification Date
TYPE OF ENTERPRISE *
[1 | 2026-27 | Micro — || _—:01/04/2026
MAJOR ACTIVITY _ . TRADING .
[For availing benefits of Priority Sector Lending(PSL) ONLY]
SOCIAL CATEGORY OF
ENTREPRENEUR GENERAL
Flat/Door/Block A-12 Premises/ Shree Plaza
No. spas
OFFICALADDRESS OF ENTERPRISE — |Yi!a8e/Town___| Varachha_| Block 1
Road/Street/Lane |Ring Road | City Surat
State GUJARAT | District SURAT , Pin 395006
Mobile 9800000001 | Email: accounts@example.com
DATE OF INCORPORATION / 01/02/2026
REGISTRATION OF ENTERPRISE
"""


def test_a_udyam_certificate_read_by_ocr_fills_every_field():
    d = c._parse_udyam_pdf(b"", [OCR_PAGE])
    assert d["udyam_number"] == "UDYAM-GJ-01-0123456"
    assert d["enterprise_name"] == "MEHTA TRADERS"
    assert d["msme_type"] == "Micro"                      # not "Small" from "Micro, Small and Medium" in the heading
    assert d["major_activity"] == "Trading"
    assert d["social_category"] == "GENERAL"
    assert d["date_of_incorporation"] == "2026-02-01"
    assert d["state"] == "Gujarat" and d["city"] == "Surat" and d["pin"] == "395006"
    assert d["mobile"] == "9800000001" and d["email"] == "accounts@example.com"
    assert d["address"] == "A-12, Shree Plaza, Ring Road"


def test_a_pdf_with_text_is_not_sent_to_ocr(monkeypatch):
    import pdfplumber

    class _Page:
        def extract_text(self):
            return "UDYAM REGISTRATION NUMBER UDYAM-GJ-01-0123456 NAME OF ENTERPRISE MEHTA TRADERS"

    class _Pdf:
        pages = [_Page()]
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _Pdf())
    monkeypatch.setattr("subprocess.run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("OCR must not run")))
    assert "UDYAM-GJ-01-0123456" in c._pdf_page_texts(b"%PDF")[0]
