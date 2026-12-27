"""DocMatic: each tool on real files it makes itself (all data is made up)."""
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader

from backend.docmatic import worker
from backend.docmatic.common import Problem, parse_pages, stem
from backend.docmatic.from_pdf import as_cell
from backend.docmatic.render import draw, installed_languages, opened

needs_office = pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice is not installed")
needs_gs = pytest.mark.skipif(not shutil.which("gs"), reason="Ghostscript is not installed")
needs_ocr = pytest.mark.skipif("eng" not in installed_languages(), reason="Tesseract is not installed")


def make_pdf(path, pages=3, size=(595, 842), words="Sample page"):
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=size)
    for n in range(1, pages + 1):
        c.setFont("Helvetica-Bold", 20)
        c.drawString(72, size[1] - 80, f"{words} {n}")
        c.setFont("Helvetica", 11)
        c.drawString(72, size[1] - 120, "This is made up text for a test of the tools.")
        c.showPage()
    c.save()
    return path


def text_of(path, page=None):
    reader = PdfReader(str(path))
    pages = reader.pages if page is None else [reader.pages[page]]
    return "\n".join(p.extract_text() for p in pages)


def run(tmp_path, tool, files, options=None, download="each", extras=None):
    folder = tmp_path / f"job-{len(list(tmp_path.glob('job-*')))}"
    folder.mkdir()
    job = {"tool": tool, "options": options or {}, "extras": extras or {}, "download": download, "folder": str(folder),
           "inputs": [{"path": str(p), "name": n} for p, n in files]}
    return worker.run(job)


def names(result):
    return [f["name"] for f in result["files"]]


def first(result):
    return result["files"][0]["path"]


@pytest.fixture
def pdf(tmp_path):
    return make_pdf(tmp_path / "a.pdf"), "Board report FY 2025-26.pdf"


def test_page_ranges():
    assert parse_pages("2, 5-7", 9) == [1, 4, 5, 6]
    assert parse_pages("3-1", 3) == [2, 1, 0]
    assert parse_pages("2-", 4) == [1, 2, 3]
    assert parse_pages("", 2, empty_means_all=True) == [0, 1]
    for wrong in ("0", "4", "a", "", "1-9"):
        with pytest.raises(Problem):
            parse_pages(wrong, 3)


def test_names_keep_the_uploaded_name_in_any_language():
    assert stem("Board report FY 2025-26.pdf") == "Board report FY 2025-26"
    assert stem("../../etc/passwd.pdf") == "passwd"
    assert stem("अनुबंध.docx") == "अनुबंध"
    assert stem("Ltd. notes v2.1") == "Ltd. notes v2.1"


def test_merge_keeps_order_and_bookmarks(tmp_path, pdf):
    other = make_pdf(tmp_path / "b.pdf", 2, words="Annexure page")
    result = run(tmp_path, "merge", [pdf, (other, "Annexure.pdf")])
    assert names(result) == ["Board report FY 2025-26 (merged).pdf"]
    doc = PdfReader(first(result))
    assert len(doc.pages) == 5 and "Annexure page 1" in doc.pages[3].extract_text()
    assert [o.title for o in doc.outline] == ["Board report FY 2025-26", "Annexure"]


def test_split_every_way(tmp_path, pdf):
    ranges = run(tmp_path, "split", [pdf], {"mode": "ranges", "ranges": "1-2, 3"})
    assert names(ranges) == ["Board report FY 2025-26 pages 1-2.pdf", "Board report FY 2025-26 page 3.pdf"]
    assert [len(PdfReader(f["path"]).pages) for f in ranges["files"]] == [2, 1]
    assert len(run(tmp_path, "split", [pdf], {"mode": "every"})["files"]) == 3
    assert [len(PdfReader(f["path"]).pages) for f in run(tmp_path, "split", [pdf], {"mode": "count", "count": 2})["files"]] == [2, 1]


def test_remove_extract_organise_rotate(tmp_path, pdf):
    removed = run(tmp_path, "remove", [pdf], {"pages": "2"})
    assert names(removed) == ["Board report FY 2025-26.pdf"]
    assert "Sample page 2" not in text_of(first(removed)) and len(PdfReader(first(removed)).pages) == 2
    with pytest.raises(Problem):
        run(tmp_path, "remove", [pdf], {"pages": "1-3"})
    taken = run(tmp_path, "extract", [pdf], {"pages": "3,1"})
    assert [p.extract_text().split("\n")[0] for p in PdfReader(first(taken)).pages] == ["Sample page 3", "Sample page 1"]
    arranged = run(tmp_path, "organise", [pdf], {"plan": [{"page": 2, "rotate": 90}, {"blank": True}, {"page": 1}, {"page": 1}]})
    doc = PdfReader(first(arranged))
    assert [p.rotation for p in doc.pages] == [90, 0, 0, 0] and len(doc.pages) == 4
    assert doc.pages[2].extract_text() == doc.pages[3].extract_text()
    turned = run(tmp_path, "rotate", [pdf], {"angle": 180, "pages": "1"})
    assert [p.rotation for p in PdfReader(first(turned)).pages] == [180, 0, 0]


def test_download_as_one_merged_pdf_or_word(tmp_path, pdf):
    other = make_pdf(tmp_path / "b.pdf", 1, words="Annexure page")
    merged = run(tmp_path, "rotate", [pdf, (other, "Annexure.pdf")], {"angle": 90}, download="pdf")
    assert names(merged) == ["Board report FY 2025-26 (merged).pdf"] and len(PdfReader(first(merged)).pages) == 4
    as_word = run(tmp_path, "merge", [pdf, (other, "Annexure.pdf")], download="word")
    from docx import Document

    said = "\n".join(p.text for p in Document(first(as_word)).paragraphs)
    assert names(as_word)[0].endswith(".docx") and "Sample page 1" in said and "Annexure page 1" in said


def dark_box(path, page=0, dpi=72):
    """Where the dark pixels of a page are, as fractions."""
    with opened(path) as doc:
        picture = draw(doc, page, dpi).convert("L").point(lambda v: 255 if v < 100 else 0)
    box = picture.getbbox()
    return None if not box else tuple(v / (picture.width if i % 2 == 0 else picture.height) for i, v in enumerate(box))


@pytest.mark.parametrize("turn,crop", [(0, False), (90, False), (180, False), (270, False), (0, True), (90, True)])
def test_things_land_where_they_were_put_even_on_turned_and_cropped_pages(tmp_path, turn, crop):
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject

    writer = PdfWriter()
    page = writer.add_blank_page(400, 600)
    if crop:
        page.cropbox = RectangleObject((50, 80, 350, 520))
    if turn:
        page.rotate(turn)
    source = tmp_path / "t.pdf"
    with open(source, "wb") as f:
        writer.write(f)
    result = run(tmp_path, "edit", [(source, "t.pdf")],
                 {"items": [{"type": "rect", "page": 1, "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.1, "fill": "#000000"}]})
    x0, y0, x1, y1 = dark_box(first(result))
    assert abs(x0 - 0.1) < 0.02 and abs(y0 - 0.2) < 0.02 and abs(x1 - 0.4) < 0.02 and abs(y1 - 0.3) < 0.02


def test_page_numbers_and_watermark(tmp_path, pdf):
    numbered = run(tmp_path, "numbers", [pdf], {"style": "page-n-of-N", "start": 5, "pages": "2-3"})
    assert "Page 5 of 6" in text_of(first(numbered), 1) and "Page" not in text_of(first(numbered), 0)
    marked = run(tmp_path, "watermark", [pdf], {"text": "DRAFT ONLY", "place": "tile"})
    assert text_of(first(marked), 0).count("DRAFT ONLY") == 12
    import pikepdf

    from backend.docmatic.common import font_file

    if not font_file("NotoSansDevanagari-Regular.ttf"):
        return                                        # this machine has no Hindi font (the server image installs one)
    hindi = run(tmp_path, "watermark", [pdf], {"text": "गोपनीय DRAFT"})
    with pikepdf.open(first(hindi)) as doc:          # the Hindi font must be in the file, not blank boxes
        fonts = " ".join(str(o.get("/BaseFont", "")) for o in doc.objects if isinstance(o, pikepdf.Dictionary))
    assert "Devanagari" in fonts


def test_crop(tmp_path, pdf):
    result = run(tmp_path, "crop", [pdf], {"box": {"x": 0.1, "y": 0.0, "w": 0.8, "h": 0.5}})
    box = PdfReader(first(result)).pages[0].cropbox
    assert abs(float(box.width) - 476) < 1 and abs(float(box.height) - 421) < 1 and abs(float(box.bottom) - 421) < 1


def test_protect_then_unlock(tmp_path, pdf):
    locked = run(tmp_path, "protect", [pdf], {"password": "Sample-pass-1"})
    assert PdfReader(first(locked)).is_encrypted
    with pytest.raises(Problem, match="password protected"):
        run(tmp_path, "rotate", [(first(locked), "x.pdf")])
    with pytest.raises(Problem, match="does not open"):
        run(tmp_path, "unlock", [(first(locked), "x.pdf")], {"password": "wrong"})
    opened_again = run(tmp_path, "unlock", [(first(locked), "x.pdf")], {"password": "Sample-pass-1"})
    assert not PdfReader(first(opened_again)).is_encrypted and "Sample page 2" in text_of(first(opened_again))


def everything_in(path):
    """Every byte of every stream and string, unpacked."""
    import pikepdf

    parts = []
    with pikepdf.open(path) as doc:
        for obj in doc.objects:
            if isinstance(obj, pikepdf.Stream):
                try:
                    parts.append(obj.read_bytes())
                except pikepdf.PdfError:
                    parts.append(obj.read_raw_bytes())
            else:
                parts.append(repr(obj).encode("utf-8", "replace"))
    return b"".join(parts)


def test_redacted_words_are_gone_from_the_file(tmp_path):
    from reportlab.pdfgen import canvas

    source = tmp_path / "s.pdf"
    c = canvas.Canvas(str(source))
    c.setTitle("Zebrasecret title")
    c.drawString(72, 700, "Account holder Zebrasecret is listed here")
    c.bookmarkPage("p1")
    c.addOutlineEntry("Zebrasecret bookmark", "p1")
    c.textAnnotation("Zebrasecret note", Rect=(72, 640, 90, 660))
    c.showPage()
    c.drawString(72, 700, "Second page stays as it is")
    c.showPage()
    c.save()
    result = run(tmp_path, "redact", [(source, "s.pdf")], {"words": ["zebrasecret"]})
    assert b"Zebrasecret" not in everything_in(first(result))
    assert "Second page stays" in text_of(first(result), 1) and not text_of(first(result), 0).strip()
    assert dark_box(first(result))[1] < 0.2
    with pytest.raises(Problem, match="Not found"):
        run(tmp_path, "redact", [(source, "s.pdf")], {"words": ["nowhere-word"]})


def test_redacting_a_picture_page_leaves_no_copy_of_the_picture(tmp_path):
    """Two pages that share one list of resources: the untouched page must not drag the hidden picture along."""
    import pikepdf

    doc = pikepdf.Pdf.new()
    secret = doc.make_stream(b"\xAB\xCD\xEF" * 100)
    secret.update({"/Type": pikepdf.Name.XObject, "/Subtype": pikepdf.Name.Image, "/Width": 10, "/Height": 10,
                   "/ColorSpace": pikepdf.Name.DeviceRGB, "/BitsPerComponent": 8})
    shared = doc.make_indirect(pikepdf.Dictionary(XObject=pikepdf.Dictionary(Secret=secret)))
    for draws in (b"q 200 0 0 200 100 400 cm /Secret Do Q", b""):
        page = doc.add_blank_page(page_size=(400, 600))
        page.obj["/Resources"] = shared
        page.obj["/Contents"] = doc.make_stream(draws)
    source = tmp_path / "shared.pdf"
    doc.save(source)
    result = run(tmp_path, "redact", [(source, "shared.pdf")], {"areas": [{"page": 1, "x": 0, "y": 0, "w": 1, "h": 1}]})
    assert b"\xAB\xCD\xEF" * 100 not in everything_in(first(result))


def test_forms_make_fill_and_flatten(tmp_path, pdf):
    made = run(tmp_path, "forms", [pdf], {"new": [
        {"page": 1, "type": "text", "name": "Applicant", "x": 0.1, "y": 0.3, "w": 0.5, "h": 0.03},
        {"page": 1, "type": "checkbox", "name": "Agreed", "x": 0.1, "y": 0.4, "w": 0.025, "h": 0.018},
        {"page": 1, "type": "dropdown", "name": "City", "x": 0.1, "y": 0.5, "w": 0.3, "h": 0.03, "options": ["Surat", "Pune"]}]})
    from backend.docmatic.forms import list_fields

    fields = {f["name"]: f for f in list_fields(first(made), "made.pdf")}
    assert set(fields) == {"Applicant", "Agreed", "City"} and fields["City"]["options"] == ["Surat", "Pune"]
    filled = run(tmp_path, "forms", [(first(made), "made.pdf")], {"values": {"Applicant": "Asha Sample", "Agreed": True, "City": "Pune"}})
    kept = PdfReader(first(filled)).get_fields()
    assert kept["Applicant"]["/V"] == "Asha Sample" and kept["Agreed"]["/V"] == "/Yes" and kept["City"]["/V"] == "Pune"
    flat = run(tmp_path, "forms", [(first(filled), "made.pdf")], {"flatten": True})
    assert not PdfReader(first(flat)).get_fields()
    assert "Asha Sample" in text_of(first(flat), 0) and "Pune" in text_of(first(flat), 0)


def test_compare_names_what_changed(tmp_path):
    old = make_pdf(tmp_path / "old.pdf", 2, words="Rent is 10000 page")
    new = make_pdf(tmp_path / "new.pdf", 2, words="Rent is 12000 page")
    result = run(tmp_path, "compare", [(old, "Lease.pdf"), (new, "Lease v2.pdf")])
    assert names(result) == ["Lease v2 (compared).pdf"]
    assert "“10000” became “12000”" in result["text"] and "2 changes" in result["text"]
    assert len(PdfReader(first(result)).pages) == 3
    same = run(tmp_path, "compare", [(old, "a.pdf"), (old, "b.pdf")])
    assert "No difference was found" in same["text"]


def test_compress_makes_a_scan_smaller_and_keeps_it_readable(tmp_path):
    noisy = Image.effect_noise((2400, 3200), 40).convert("RGB")
    source = tmp_path / "big.pdf"
    noisy.save(source, "PDF", resolution=290, quality=98)
    result = run(tmp_path, "compress", [(source, "big.pdf")], {"level": "recommended"})
    assert Path(first(result)).stat().st_size < source.stat().st_size * 0.7
    with opened(first(result)) as doc:
        assert draw(doc, 0, 40).getbbox()


def test_repair_a_file_with_a_broken_index(tmp_path, pdf):
    broken = tmp_path / "broken.pdf"
    data = Path(pdf[0]).read_bytes()
    broken.write_bytes(data[:data.rfind(b"xref")])
    result = run(tmp_path, "repair", [(broken, "broken.pdf")])
    assert len(PdfReader(first(result)).pages) == 3


def test_jpg_to_pdf_and_back(tmp_path):
    photo = tmp_path / "p.jpg"
    Image.new("RGB", (800, 400), (200, 30, 30)).save(photo)
    made = run(tmp_path, "jpg", [(photo, "Receipt.jpg")], {"size": "a4", "orientation": "auto", "margin": "small"})
    box = PdfReader(first(made)).pages[0].mediabox
    assert names(made) == ["Receipt.pdf"] and float(box.width) > float(box.height)
    assert photo.read_bytes() in Path(first(made)).read_bytes()        # the JPEG went in untouched
    back = run(tmp_path, "pdfjpg", [(first(made), "Receipt.pdf")])
    assert names(back) == ["Receipt.jpg"] and Image.open(first(back)).width > 1500
    inside = run(tmp_path, "pdfjpg", [(first(made), "Receipt.pdf")], {"mode": "images"})
    assert Image.open(first(inside)).size == (800, 400)


def test_scan_finds_the_sheet_on_a_desk(tmp_path):
    photo = Image.new("RGB", (1200, 1600), (60, 40, 30))
    pen = ImageDraw.Draw(photo)
    pen.polygon([(150, 160), (1050, 220), (1010, 1450), (110, 1390)], fill=(225, 222, 215))
    for y in range(350, 1200, 90):
        pen.rectangle((250, y, 900, y + 14), fill=(30, 30, 30))
    path = tmp_path / "desk.jpg"
    photo.save(path)
    result = run(tmp_path, "scan", [(path, "Desk photo.jpg")], {"mode": "grey"})
    assert not result["notes"]
    with opened(first(result)) as doc:
        page = draw(doc, 0, 40).convert("L")
    assert page.getpixel((20, 20)) > 230 and page.getpixel((page.width - 20, page.height - 20)) > 230


def statement(path):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    styles = getSampleStyleSheet()
    table = Table([["Particulars", "Current year", "Previous year"], ["Share capital", "1,00,000", "1,00,000"],
                   ["Reserves", "(25,430.50)", "12,000"], ["Account no.", "000123456", "-"]],
                  colWidths=[220, 110, 110])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black)]))
    SimpleDocTemplate(str(path)).build([
        Paragraph("Balance Sheet", styles["Heading1"]),
        Paragraph("The statement below is made up. It runs over two lines so that the reader has to join them "
                  "back into one paragraph without losing any word of it at all.", styles["BodyText"]), table])
    return path


def test_pdf_to_word_keeps_words_tables_and_headings(tmp_path):
    from docx import Document

    source = statement(tmp_path / "s.pdf")
    result = run(tmp_path, "pdfword", [(source, "Sample statement.pdf")])
    assert names(result) == ["Sample statement.docx"]
    doc = Document(first(result))
    text = [p.text for p in doc.paragraphs if p.text.strip()]
    assert text[0] == "Balance Sheet" and doc.paragraphs[0].style.name.startswith("Heading")
    assert text[1] == ("The statement below is made up. It runs over two lines so that the reader has to join them "
                       "back into one paragraph without losing any word of it at all.")
    assert [c.text for c in doc.tables[0].rows[2].cells] == ["Reserves", "(25,430.50)", "12,000"]


def test_pdf_to_word_asks_for_scan_reading_only_for_a_scan(tmp_path, monkeypatch):
    for module in ("layout", "render"):
        monkeypatch.setattr(f"backend.docmatic.{module}.installed_languages", lambda: frozenset())
    typed = run(tmp_path, "pdfword", [(statement(tmp_path / "s.pdf"), "Sample statement.pdf")])
    assert names(typed) == ["Sample statement.docx"] and not typed["notes"]
    Image.new("RGB", (800, 1000), "white").save(tmp_path / "scan.pdf", "PDF")
    with pytest.raises(Problem, match="cannot read English scans"):
        run(tmp_path, "pdfword", [(tmp_path / "scan.pdf", "scan.pdf")])


def test_pdf_to_excel_turns_figures_into_numbers_without_losing_any(tmp_path):
    from openpyxl import load_workbook

    result = run(tmp_path, "pdfexcel", [(statement(tmp_path / "s.pdf"), "Sample statement.pdf")])
    sheet = load_workbook(first(result)).active
    rows = {r[0]: r[1:3] for r in sheet.iter_rows(values_only=True) if r[0]}
    assert rows["Share capital"] == (100000, 100000)
    assert rows["Reserves"] == (-25430.5, 12000)
    assert rows["Account no."] == ("000123456", "-")
    assert as_cell("=1+1") == ("=1+1", None) and as_cell("12.50%")[0] == 0.125 and as_cell("1234567890123456789")[1] is None


def test_pdf_to_powerpoint_and_markdown(tmp_path):
    from pptx import Presentation

    source = statement(tmp_path / "s.pdf")
    deck = Presentation(first(run(tmp_path, "pdfppt", [(source, "s.pdf")])))
    said = " ".join(s.text_frame.text for slide in deck.slides for s in slide.shapes if s.has_text_frame)
    assert "Balance Sheet" in said and "Share capital" in said and "(25,430.50)" in said
    marked = run(tmp_path, "markdown", [(source, "s.pdf")])
    assert marked["text"].startswith("# Balance Sheet") and "| Reserves | (25,430.50) | 12,000 |" in marked["text"]


@needs_gs
def test_pdf_a(tmp_path, pdf):
    result = run(tmp_path, "pdfa", [pdf])
    data = Path(first(result)).read_bytes()
    assert b"pdfaid" in data and b"/OutputIntents" in data


@needs_ocr
def test_ocr_makes_a_scan_searchable_and_scans_go_to_word(tmp_path):
    from PIL import ImageFont

    from backend.docmatic.common import font_file

    page = Image.new("RGB", (1650, 2200), "white")
    ImageDraw.Draw(page).text((150, 200), "Invoice number 4821 of Sample Traders", fill="black",
                              font=ImageFont.truetype(font_file("DejaVuSans.ttf"), 56))
    source = tmp_path / "scan.pdf"
    page.save(source, "PDF", resolution=200)
    assert not text_of(source).strip()
    result = run(tmp_path, "ocr", [(source, "scan.pdf")])
    assert "4821" in text_of(first(result)) and "Sample Traders" in text_of(first(result))
    from docx import Document

    word = run(tmp_path, "pdfword", [(source, "scan.pdf")])
    assert "4821" in "\n".join(p.text for p in Document(first(word)).paragraphs) and word["notes"]


def make_docx(path, title):
    from docx import Document

    doc = Document()
    doc.add_heading(title, 1)
    doc.add_paragraph(f"Body of {title} with a figure 12,500 and a date 31-03-2026.")
    doc.save(path)
    return path


@needs_office
def test_office_files_to_pdf_with_their_own_names_and_merged_word(tmp_path):
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation

    one, two = make_docx(tmp_path / "1.docx", "Board resolution"), make_docx(tmp_path / "2.docx", "Notice of meeting")
    result = run(tmp_path, "word", [(one, "Board resolution.docx"), (two, "Notice.docx")])
    assert names(result) == ["Board resolution.pdf", "Notice.pdf"] and "12,500" in text_of(first(result))
    merged = run(tmp_path, "word", [(one, "Board resolution.docx"), (two, "Notice.docx")], download="word")
    assert names(merged) == ["Board resolution (merged).docx"]
    said = "\n".join(p.text for p in Document(first(merged)).paragraphs)
    assert said.index("Board resolution") < said.index("Notice of meeting")
    book = Workbook()
    book.active.append(["Item", "Amount"])
    book.active.append(["Paper", 450])
    book.save(tmp_path / "x.xlsx")
    assert "Paper" in text_of(first(run(tmp_path, "excel", [(tmp_path / "x.xlsx", "Costs.xlsx")])))
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Annual review"
    deck.save(tmp_path / "d.pptx")
    assert "Annual review" in text_of(first(run(tmp_path, "ppt", [(tmp_path / "d.pptx", "Review.pptx")])))
    with pytest.raises(Problem, match="password protected, or not really"):
        run(tmp_path, "word", [(tmp_path / "s.html", "fake.docx")] if (tmp_path / "s.html").write_text("<p>x</p>") else [])


@needs_office
def test_workflow_runs_its_steps_in_order(tmp_path):
    one = make_docx(tmp_path / "1.docx", "Board resolution")
    result = run(tmp_path, "workflow", [(one, "Board resolution.docx")], {"steps": [
        {"tool": "numbers", "options": {"style": "page-n"}}, {"tool": "watermark", "options": {"text": "COPY"}},
        {"tool": "protect", "options": {"password": "Sample-pass-1"}}]})
    assert names(result) == ["Board resolution.pdf"]
    doc = PdfReader(first(result))
    assert doc.is_encrypted and doc.decrypt("Sample-pass-1")
    assert "COPY" in doc.pages[0].extract_text() and "Page 1" in doc.pages[0].extract_text()
    with pytest.raises(Problem, match="last"):
        run(tmp_path, "workflow", [(one, "a.docx")], {"steps": [{"tool": "protect", "options": {}}, {"tool": "rotate"}]})


def fake_ai(system, content):
    if "translator" in system:
        return {k: "अनुवाद " + v for k, v in json.loads(content).items()}
    return {"title": "Sample", "overview": "A made up overview.", "points": ["One point"], "dates_and_amounts": ["31-03-2026"]}


def test_translate_keeps_figures_and_formatting(tmp_path, monkeypatch):
    from docx import Document

    from backend.docmatic import ai

    monkeypatch.setattr(ai, "ask", fake_ai)
    source = make_docx(tmp_path / "1.docx", "Board resolution")
    result = run(tmp_path, "translate", [(source, "Board resolution.docx")], {"language": "hi"})
    assert names(result) == ["Board resolution (Hindi).docx"]
    doc = Document(first(result))
    assert doc.paragraphs[0].text == "अनुवाद Board resolution" and doc.paragraphs[0].style.name.startswith("Heading")
    pdf_result = run(tmp_path, "translate", [(statement(tmp_path / "s.pdf"), "s.pdf")], {"language": "hi"})
    assert names(pdf_result) == ["s (Hindi).pdf"] and Path(first(pdf_result)).stat().st_size > 2000


def test_translate_says_when_figures_changed_and_refuses_gaps(monkeypatch):
    from backend.docmatic import ai

    monkeypatch.setattr(ai, "ask", lambda s, c: {k: "राशि 1,300" for k in json.loads(c)})
    done, doubtful = ai.translate_all(["Amount 1,200", "12345"], "Hindi")
    assert doubtful == 1 and done[1] == "12345"
    monkeypatch.setattr(ai, "ask", lambda s, c: {})
    with pytest.raises(Problem, match="untranslated"):
        ai.translate_all(["Amount due"], "Hindi")


def test_summary(tmp_path, monkeypatch, pdf):
    from backend.docmatic import ai

    monkeypatch.setattr(ai, "ask", fake_ai)
    result = run(tmp_path, "summary", [pdf])
    assert names(result) == ["Board report FY 2025-26 (summary).docx"] and "• One point" in result["text"]


def test_the_job_process_starts_without_the_server(tmp_path, pdf):
    job = {"tool": "rotate", "options": {"angle": 90}, "inputs": [{"path": str(pdf[0]), "name": pdf[1]}],
           "folder": str(tmp_path), "download": "each"}
    (tmp_path / "job.json").write_text(json.dumps(job))
    script = Path(worker.__file__)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, "-I", str(script), str(tmp_path / "job.json")], env=env, capture_output=True, timeout=120)
    result = json.loads((tmp_path / "result.json").read_text())
    assert not done.returncode and result["files"][0]["name"] == pdf[1]


def test_web_pages_never_reach_private_addresses():
    from backend.docmatic.to_pdf import fetch

    for url in ("http://127.0.0.1/x", "http://localhost/", "http://169.254.169.254/latest/meta-data",
                "http://10.0.0.5/", "http://[::1]/", "file:///etc/passwd", "http://user:pw@example.com/"):
        with pytest.raises(Problem):
            fetch(url, {})
