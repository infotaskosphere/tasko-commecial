"""Word layout that python-docx does not set by itself, so a downloaded file needs no adjusting by hand.

Used by the editor's export (tm_doc_render.py) and by ROC Sphere's resolutions, notices and registers.
"""
from __future__ import annotations

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm

TWIPS_PER_CM = 567


def _child(parent, tag):
    el = parent.find(qn(tag))
    if el is None:
        el = OxmlElement(tag)
        parent.append(el)
    return el


def a4(section, margin_cm: float = 2.54, landscape: bool = False) -> float:
    """Set the section to A4 and return the width there is for text, in cm."""
    width, height = (29.7, 21.0) if landscape else (21.0, 29.7)
    section.page_width, section.page_height = Cm(width), Cm(height)
    section.orientation = 1 if landscape else 0
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Cm(margin_cm)
    return width - 2 * margin_cm


def set_widths(table, widths_cm, borderless: bool = False) -> None:
    """Real column widths: in the table's grid (LibreOffice, phones, Google) as well as in each cell (Word)."""
    for col, w in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), widths_cm):
        col.set(qn("w:w"), str(int(round(w * TWIPS_PER_CM))))
    for row in table.rows:
        for cell, w in zip(row.cells, widths_cm):
            cell.width = Cm(w)
    table.autofit = False
    pr = table._tbl.tblPr
    total = _child(pr, "w:tblW")
    total.set(qn("w:type"), "dxa")
    total.set(qn("w:w"), str(int(round(sum(widths_cm) * TWIPS_PER_CM))))
    if borderless:          # no cell padding, so the text lines up with the paragraphs above and below
        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:w"), "0")
            el.set(qn("w:type"), "dxa")
            margins.append(el)
        look = pr.find(qn("w:tblLook"))
        if look is not None:
            look.addprevious(margins)
        else:
            pr.append(margins)


def rows_whole(table, header_rows: int = 0) -> None:
    """A row never splits over two pages; the heading rows are printed again on the next page."""
    for i, row in enumerate(table.rows):
        pr = row._tr.get_or_add_trPr()
        _child(pr, "w:cantSplit")
        if i < header_rows:
            _child(pr, "w:tblHeader")


def keep_rows_with_next(table, rows: int = 0) -> None:
    """Keep the table (or its last `rows` rows) on the same page as what follows it."""
    for row in list(table.rows)[-rows if rows else 0:]:
        for cell in row.cells:
            for par in cell.paragraphs:
                par.paragraph_format.keep_with_next = True


def centre(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
