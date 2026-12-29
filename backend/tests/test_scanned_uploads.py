"""PDFs that are only pictures: the readers that used to refuse them. All names here are made up."""
import io
import shutil

import pdfplumber
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend import ocr_backup, pdf_text, trademark_papers

needs_ocr = pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("pdftoppm")),
                               reason="needs Tesseract and Poppler")


def picture_pdf(*lines):
    """A PDF whose only page is a picture of these lines, as a scanner makes it."""
    page = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=36)
    for number, line in enumerate(lines):
        draw.text((90, 120 + 70 * number), line, font=font, fill=0)
    out = io.BytesIO()
    page.save(out, "PDF", resolution=150)
    return out.getvalue()


def text_of(raw):
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        return pdf_text.read(raw, pdf.pages)


@needs_ocr
def test_a_page_that_is_only_a_picture_is_read(monkeypatch):
    monkeypatch.setattr(ocr_backup, "read", lambda pictures: [[] for _ in pictures])
    raw = picture_pdf("Holiday List", "Republic Day 26-01-2027")
    assert text_of(raw) == [""]
    assert "Republic Day" in pdf_text.with_scans(raw, text_of(raw))[0]


def test_a_page_with_text_of_its_own_is_left_alone(monkeypatch):
    monkeypatch.setattr(pdf_text.subprocess, "run", lambda *a, **k: pytest.fail("nothing to read by OCR"))
    pages = ["A page that already says enough about itself to need no reading at all."]
    assert pdf_text.with_scans(b"%PDF", pages) == pages


def test_a_scan_that_cannot_be_drawn_stays_as_it_was():
    assert pdf_text.with_scans(b"not a pdf", [""]) == [""]


@pytest.mark.parametrize("second, kept", [
    ({"legal_name": "Asha Raman Example", "trade_name": "Kaveri"}, "Asha Raman Example"),
    ({}, "A5ha"),
])
def test_a_scanned_certificate_takes_the_reading_that_fills_more(monkeypatch, second, kept):
    monkeypatch.setattr(trademark_papers, "_second_reading", lambda name, raw: "second")
    first = {"legal_name": "A5ha"}
    assert trademark_papers.from_a_scan(b"", lambda text: second, first)["legal_name"] == kept


def test_a_scanned_gst_certificate_gives_the_client_its_boxes(monkeypatch):
    monkeypatch.setattr(trademark_papers, "_second_reading", lambda name, raw: "")
    found = trademark_papers.scanned_gst(b"", ["Registration Number: 27ABCPE1234F1Z5\nLegal Name ASHA RAMAN EXAMPLE\n"
                                              "Trade Name, if any KAVERI SAMPLE TRADERS\nConstitution of Business Proprietorship\n"
                                              "Address of Principal Place of Business 12, Sample Street, Pune 411001\n"
                                              "Date of Liability"])
    assert found["gstin"] == "27ABCPE1234F1Z5"
    assert found["constitution"] == "proprietor"
    assert found["legal_name"] == "ASHA RAMAN EXAMPLE"
    assert found["pin"] == "411001" and found["address"] == found["full_address"]
