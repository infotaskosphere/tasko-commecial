"""The draft MCA forms are laid out as the forms themselves: Letter sheets, a frame, ruled answer boxes and the same
page breaks. Every name and number here is made up."""
import io
import re

import pytest
from pypdf import PdfReader

from backend import eform_sheet, form_table
from backend import roc_compliance as rc
from backend.tests.test_roc_aoc4 import _body

SHEETS = {"aoc4_form": 22, "aoc2_form": 3, "board_extract": 10, "mgt7_form": 18, "mgt7a_form": 14}   # as the forms have


def _built(key):
    return next(d for d in rc.build_documents(_body(documents=[key])) if d["key"] == key)


@pytest.mark.parametrize("key", sorted(SHEETS))
def test_the_pdf_has_the_forms_sheets(key):
    if form_table.form_face(False, False) != "Carlito-Regular":
        pytest.skip("page breaks are measured in Carlito, which is not installed here")
    doc = _built(key)
    pdf = PdfReader(io.BytesIO(rc.make_pdf(rc.parse_pages([doc["html"]]), rc.PageOptions.read(doc["options"]), "x")))
    assert len(pdf.pages) == SHEETS[key]
    assert (round(float(pdf.pages[0].mediabox.width)), round(float(pdf.pages[0].mediabox.height))) == (612, 792)
    last = pdf.pages[-1].extract_text()
    assert f"Page {SHEETS[key]} of {SHEETS[key]}" in last and "DRAFT (not filed)" in last


def test_word_keeps_the_ruled_tables_and_the_sheet_size():
    from docx import Document
    doc = _built("aoc4_form")
    word = Document(io.BytesIO(rc.make_docx(rc.parse_pages([doc["html"]]), rc.PageOptions.read(doc["options"]))))
    section = word.sections[0]
    assert (round(section.page_width.inches, 1), round(section.page_height.inches, 1)) == (8.5, 11.0)
    assert len(word.tables) > 100


def test_one_download_keeps_each_documents_own_sheet():
    built = {d["key"]: d for d in rc.build_documents(_body(documents=["aoc4_form", "aoc2_form", "aoc2"]))}
    docs = [built["aoc4_form"], built["aoc2_form"], built["aoc2"]]
    assert "options" in docs[0] and "options" in docs[1] and "options" not in docs[2]
    assert docs[0]["options"]["margins"] != docs[1]["options"]["margins"]
    page = lambda d: rc.PageIn(key=d["key"], title=d["title"], html=d["html"], options=d.get("options"))
    assert page(docs[0]).options["paper"] == "Letter"


def _sheets():
    from backend.roc_eform_mgt7 import sheet
    return [("mgt7", sheet("mgt7")), ("mgt7a", sheet("mgt7a"))]


@pytest.mark.parametrize("name,sheet", _sheets())
def test_a_measured_sheet_places_every_printed_word(name, sheet):
    values = {r["slot"]: "X" for p in sheet["pages"] for r in p["runs"] + p["marks"] if r.get("slot")}
    values.update({slot: "✓" for slot in values if slot.endswith("_nil")})
    for number, drawn in enumerate(sheet["pages"], 1):
        placed = eform_sheet.render({"pages": [drawn]}, values)
        missing = [r["t"] for r in drawn["runs"] if not r.get("slot") and r["t"] not in placed]
        assert not missing, f"{name} page {number}: {missing}"


@pytest.mark.parametrize("name,sheet", _sheets())
def test_a_measured_sheet_holds_no_companys_particulars(name, sheet):
    particular = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]|[UL][0-9]{5}[A-Z]{2}[0-9]{4}|[0-9]{5,}|[0-9]{2}/[0-9]{2}/[0-9]{4}|\S@\S|\*{3}")
    found = [r["t"] for p in sheet["pages"] for r in p["runs"] + p["marks"] if r.get("t") and particular.search(r["t"])]
    assert not found, f"{name}: {found}"
