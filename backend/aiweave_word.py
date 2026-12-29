"""An AIWeave answer as a Word file, so a drafted deed or letter can be edited, printed and signed.

The answer's own words and numbering are kept: a clause numbered 7 stays 7 whatever stands above it, which Word's
automatic numbering would not promise. Nothing is stored. Self-contained, so it can later run inside the desktop
software.
"""
from __future__ import annotations

import io
import re
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.dependencies import get_current_user

router = APIRouter(prefix="/aiweave", tags=["AIWeave"])

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)(\d{1,3}[.)]|\([a-zA-Z0-9]{1,4}\)|[a-z][.)])\s+(.*)$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_DIVIDER = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_BOLD_ITALIC = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|__(?=\S).+?(?<=\S)__|(?<![\w*])\*(?=\S).+?(?<=\S)\*(?![\w*])|`[^`]+`)")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _write(paragraph, text: str, bold: bool = False) -> None:
    """The line's words, with **bold** and *italic* made real. A blank of underscores stays a blank."""
    for piece in _BOLD_ITALIC.split(_LINK.sub(r"\1 (\2)", text)):
        if not piece:
            continue
        strong = italic = False
        if _BOLD_ITALIC.fullmatch(piece) and piece.strip("_"):
            mark = len(piece) - len(piece.lstrip(piece[0]))
            strong = mark >= 2 and piece[0] in "*_"
            italic = mark in (1, 3) and piece[0] == "*"
            piece = piece[mark:-mark]
        run = paragraph.add_run(piece)
        run.bold, run.italic = bold or strong, italic


def _cells(line: str) -> List[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def make_docx(text: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    from backend.docx_layout import a4

    doc = Document()
    a4(doc.sections[0])
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    normal.paragraph_format.space_after = Pt(6)
    for level, size in ((1, 15), (2, 13), (3, 12), (4, 12)):
        style = doc.styles[f"Heading {level}"]
        style.font.name, style.font.size, style.font.color.rgb = "Times New Roman", Pt(size), RGBColor(0, 0, 0)
        for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):   # the theme's font would win
            fonts = style.element.rPr.rFonts
            fonts.attrib.pop("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" + key, None)

    lines = _NOT_XML.sub("", text.replace("\r\n", "\n")).split("\n")
    i, fenced = 0, False
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            doc.add_paragraph(line)
            continue
        if not line.strip() or _RULE.match(line):
            continue
        heading = _HEADING.match(line)
        if heading:
            level = min(len(heading.group(1)), 4)
            p = doc.add_heading(level=level)
            _write(p, heading.group(2).replace("**", ""))
            if level == 1:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue
        if "|" in line and i < len(lines) and _DIVIDER.match(lines[i]) and "|" in lines[i]:
            rows = [_cells(line)]
            i += 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            table = doc.add_table(rows=len(rows), cols=len(rows[0]), style="Table Grid")
            for r, row in enumerate(rows):
                for c, value in enumerate(row[: len(rows[0])]):
                    _write(table.cell(r, c).paragraphs[0], value, bold=r == 0)
            continue
        bullet, numbered = _BULLET.match(line), _NUMBER.match(line)
        if bullet:
            _write(doc.add_paragraph(style="List Bullet 2" if len(bullet.group(1)) >= 2 else "List Bullet"), bullet.group(2))
        elif numbered:
            indent = 0.75 + (0.75 if len(numbered.group(1)) >= 2 else 0)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(indent), Cm(-0.75)
            p.paragraph_format.tab_stops.add_tab_stop(Cm(indent))
            _write(p, f"{numbered.group(2)}\t{numbered.group(3)}")
        else:
            _write(doc.add_paragraph(), line.strip())

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def title_of(text: str) -> str:
    """The first heading, as a file name."""
    for line in text.split("\n"):
        heading = _HEADING.match(line) or re.match(r"^\s*(\*\*)(.{3,80}?)\*\*\s*$", line)
        if heading:
            name = re.sub(r"[^\w\s-]", "", heading.group(2), flags=re.UNICODE).strip()[:60]
            if name:
                return re.sub(r"\s+", " ", name)
    return "AIWeave draft"


class WordIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)


@router.post("/word")
def word_file(body: WordIn, user=Depends(get_current_user)):
    name = title_of(body.text) + ".docx"
    plain = name.encode("ascii", "ignore").decode().strip() or "AIWeave draft.docx"
    return Response(make_docx(body.text), media_type=MIME, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}",
        "Access-Control-Expose-Headers": "Content-Disposition"})
