"""Scanner apps make pages metres wide: they are drawn like an A4 sheet, and never two at a time."""
import io
import threading
from concurrent.futures import ThreadPoolExecutor

import pdfplumber
import pytest
from PIL import Image
from pypdf import PdfWriter

from backend import page_draw


def pdf(*sizes, password=None):
    writer = PdfWriter()
    for width, height in sizes:
        writer.add_blank_page(width, height)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_only_pages_beyond_a3_are_drawn_smaller():
    assert page_draw.dpi_for(pdf((595, 842)), 200) == 200
    assert page_draw.dpi_for(pdf((842, 1191)), 300) == 300                          # A3
    assert page_draw.dpi_for(pdf((3000, 4000)), 200) == pytest.approx(42.1)         # one point for each pixel of a photo
    both = pdf((595, 842), (3000, 4000))
    assert page_draw.dpi_for(both, 200, 1) == 200 and page_draw.dpi_for(both, 200, 1, 9) == pytest.approx(42.1)


def test_a_file_that_cannot_be_opened_is_left_to_the_reader():
    assert page_draw.dpi_for(b"not a pdf", 200) == 200
    locked = pdf((3000, 4000), password="x")
    assert page_draw.dpi_for(locked, 200) == 200 and page_draw.dpi_for(locked, 200, password="x") < 50


def test_pdfplumber_draws_a_huge_page_small_and_a_normal_one_as_asked():
    with pdfplumber.open(io.BytesIO(pdf((3000, 4000), (595, 842)))) as opened:
        assert max(opened.pages[0].to_image(resolution=300).original.size) < 3600
        assert max(opened.pages[1].to_image(resolution=150).original.size) == pytest.approx(1754, abs=3)


def test_pages_are_drawn_one_at_a_time(monkeypatch):
    raw, inside, most = pdf((595, 842)), [], []

    def draw(_):
        with pdfplumber.open(io.BytesIO(raw)) as opened:
            return opened.pages[0].to_image(resolution=60).original.size
    import pypdfium2
    real = pypdfium2.PdfDocument

    def watched(*args, **kwargs):
        inside.append(threading.get_ident())
        most.append(len(set(inside)))
        try:
            return real(*args, **kwargs)
        finally:
            inside.pop()
    monkeypatch.setattr(pypdfium2, "PdfDocument", watched)
    with ThreadPoolExecutor(8) as many:
        assert len(set(many.map(draw, range(40)))) == 1
    assert max(most) == 1


def test_a_photo_is_upright_and_no_larger_than_needed():
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (6000, 4000), "white").save(out, "JPEG", exif=exif)
    assert page_draw.photo(out.getvalue(), 2400).size == (1600, 2400)
    out = io.BytesIO()
    Image.new("L", (300, 200)).save(out, "PNG")
    assert page_draw.photo(out.getvalue()).size == (300, 200)
