"""A Word file shown as a page on screen: paragraphs and tables with their alignment, bold, underline and size.

For the meeting documents of ROC Sphere, so what is typed is seen on the page before it is downloaded. It reads the
very file that would be downloaded, so the words cannot differ; the line breaks of the screen may.
"""
from __future__ import annotations

import io
from html import escape

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

ALIGN = {1: "center", 2: "right", 3: "justify"}
PAGE_BREAK = '<hr data-pb="1">'      # the value is what the export reads to start a new page


def _runs(paragraph) -> str:
    out = []
    for run in paragraph.runs:
        if run._r.findall(qn("w:br")) and any(b.get(qn("w:type")) == "page" for b in run._r.findall(qn("w:br"))):
            out.append(PAGE_BREAK)
        text = escape(run.text).replace("\t", "&emsp;&emsp;").replace("\n", "<br>")
        if not out and text.startswith(" "):     # an indent typed with spaces: kept when the page is exported
            text = "&nbsp;" * (len(text) - len(text.lstrip(" "))) + text.lstrip(" ")
        if not text:
            continue
        if run.bold:
            text = f"<b>{text}</b>"
        if run.italic:
            text = f"<i>{text}</i>"
        if run.underline:
            text = f"<u>{text}</u>"
        if run.font.size:
            text = f'<span style="font-size:{run.font.size.pt:g}pt">{text}</span>'
        out.append(text)
    return "".join(out)


def _paragraph(paragraph, in_cell: bool = False) -> str:
    style = (paragraph.style.name or "") if paragraph.style is not None else ""
    css = ["margin:0", "white-space:pre-wrap"]
    align = ALIGN.get(int(paragraph.alignment)) if paragraph.alignment is not None else None
    if align:
        css.append(f"text-align:{align}")
    after = paragraph.paragraph_format.space_after
    css.append(f"margin-bottom:{after.pt:g}pt" if after is not None else f"margin-bottom:{0 if in_cell else 6}pt")
    before, indent = paragraph.paragraph_format.space_before, paragraph.paragraph_format.left_indent
    if before is not None:
        css.append(f"margin-top:{before.pt:g}pt")
    if indent is not None:
        css.append(f"padding-left:{indent.pt:g}pt")
    if paragraph.paragraph_format.keep_with_next:        # read back by the export of an edited page
        css.append("page-break-after:avoid")
    body = _runs(paragraph) or "&nbsp;"
    if body == PAGE_BREAK:                      # a new page on its own line
        return body
    if style.startswith("List"):
        css.append("padding-left:18pt;text-indent:-12pt")
        body = "• " + body
    if style.startswith(("Heading", "Title")):
        body = f"<b>{body}</b>"
        if paragraph.style.font.size:
            css.append(f"font-size:{paragraph.style.font.size.pt:g}pt")
    return f'<p style="{";".join(css)}">{body}</p>'


def _table(table) -> str:
    grid = [int(c.get(qn("w:w")) or 0) for c in table._tbl.tblGrid.findall(qn("w:gridCol"))]
    total = sum(grid) or 1
    cols = "".join(f'<col style="width:{100 * w / total:.1f}%">' for w in grid)
    ruled = "border:1px solid #000;" if table.style is not None and "Grid" in (table.style.name or "") else ""
    rows = []
    for row in table.rows:
        cells, seen = [], []
        for cell in row.cells:                    # a merged cell is listed once for every column it covers
            if seen and seen[-1][0] is cell._tc:
                seen[-1][1] += 1
            else:
                seen.append([cell._tc, 1, cell])
        at = 0
        for _, span, cell in seen:
            inner = "".join(_paragraph(p, in_cell=True) for p in cell.paragraphs)
            width = f"width:{100 * sum(grid[at:at + span]) / total:.1f}%;"       # the export reads widths from the cells
            at += span
            cells.append(f'<td colspan="{span}" style="{width}{ruled}padding:2pt 5pt">{inner}</td>')
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return f'<table style="width:100%;table-layout:fixed;margin:0 0 8pt"><colgroup>{cols}</colgroup>{"".join(rows)}</table>'


def to_html(content: bytes) -> str:
    document = Document(io.BytesIO(content))
    out = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            out.append(_paragraph(Paragraph(child, document)))
        elif child.tag == qn("w:tbl"):
            out.append(_table(Table(child, document)))
    return "".join(out)
