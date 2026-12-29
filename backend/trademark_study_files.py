"""Word and PDF of the trademark search report: the pages from the editor, with the firm's logo or letterhead on every
sheet and its services at the foot. Each document (the summary, then one per name) starts on a new sheet, and its
later sheets carry a line saying which name they belong to. Blocking: call report_file off the event loop."""
from __future__ import annotations

import base64
import binascii
import io
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from backend.page_export import clean_html
from backend.tm_doc_render import PageOptions, RunningHead, _pdf_text, make_docx, make_pdf, parse_pages
from backend.trademark_study_pages import theme_of

PICTURE_CHARS = 900_000          # the longest data address accepted for a logo or letterhead
PICTURE_SIDE = 5_000             # pixels
MAX_DOCUMENTS = 8
MARGIN_SIDE_CM = 1.91


@dataclass
class Picture:
    data: bytes
    width: int
    height: int


def read_picture(data_url: Any) -> Optional[Picture]:
    """A PNG or JPEG sent as a data address, written afresh so nothing else travels inside it; None when it is not one."""
    text = str(data_url or "")
    found = re.match(r"^data:image/(png|jpe?g|webp);base64,", text, re.I)
    if not found or len(text) > PICTURE_CHARS:
        return None
    try:
        from PIL import Image

        raw = base64.b64decode(text[found.end():], validate=True)
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format not in ("PNG", "JPEG", "WEBP") or max(picture.size) > PICTURE_SIDE or min(picture.size) < 2:
                return None
            picture.load()
            see_through = picture.mode in ("RGBA", "LA", "P")
            out = io.BytesIO()
            if see_through:
                picture.convert("RGBA").save(out, "PNG", optimize=True)
            else:
                picture.convert("RGB").save(out, "JPEG", quality=90)
            return Picture(out.getvalue(), *picture.size)
    except (binascii.Error, ValueError, OSError):
        return None


@dataclass
class Brand:
    header: str = "logo"            # "logo" (logo, name and address), "letterhead" (a picture across the top) or "none"
    logo: Optional[Picture] = None
    letterhead: Optional[Picture] = None
    firm: str = ""
    address: str = ""
    services: str = ""
    watermark: str = ""
    client: str = ""

    @classmethod
    def read(cls, raw: Optional[Dict[str, Any]]) -> "Brand":
        raw = raw or {}

        def words(key: str, most: int) -> str:
            return " ".join(str(raw.get(key) or "").split())[:most]

        header = raw.get("header") if raw.get("header") in ("logo", "letterhead", "none") else "logo"
        brand = cls(header=header, logo=read_picture(raw.get("logo")), letterhead=read_picture(raw.get("letterhead")),
                    firm=words("firm", 120), address=words("address", 220), services=words("services", 420),
                    watermark=words("watermark", 24).upper(), client=words("client", 120))
        if brand.header == "letterhead" and not brand.letterhead:
            brand.header = "logo"
        return brand

    def letterhead_size_cm(self, page_width: float):
        """The letterhead picture across the page, never taller than 5 cm."""
        assert self.letterhead is not None
        width, height = page_width, page_width * self.letterhead.height / self.letterhead.width
        if height > 5.0:
            width, height = width * 5.0 / height, 5.0
        return width, height

    def top_cm(self, page_width: float) -> float:
        if self.header == "letterhead":
            return self.letterhead_size_cm(page_width)[1] + 1.1
        if self.header == "logo" and (self.logo or self.firm):
            return 3.5
        return 2.1

    def bottom_cm(self) -> float:
        return 2.7 if self.services else 1.9


def _options(brand: Brand, theme: Dict[str, str], paper: str) -> PageOptions:
    opt = PageOptions.read({"paper": paper, "margins": "moderate", "base_font": theme["font"], "base_size": 10})
    opt.top_cm = brand.top_cm(opt.size_cm()[0])
    opt.bottom_cm = brand.bottom_cm()
    return opt


# ── PDF ────────────────────────────────────────────────────────────────────────

def _stamp_pdf(documents: List[bytes], running: List[str], brand: Brand, theme: Dict[str, str], opt: PageOptions, title: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import HexColor
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfgen.canvas import Canvas

    width, height = (v * cm for v in opt.size_cm())
    left, right = MARGIN_SIDE_CM * cm, width - MARGIN_SIDE_CM * cm
    top = opt.top_cm * cm
    readers = [PdfReader(io.BytesIO(d)) for d in documents]
    total = sum(len(r.pages) for r in readers)
    logo = ImageReader(io.BytesIO(brand.logo.data)) if brand.logo else None
    letterhead = ImageReader(io.BytesIO(brand.letterhead.data)) if brand.letterhead else None

    sheets = io.BytesIO()
    canvas = Canvas(sheets, pagesize=(width, height))
    number = 0
    for reader, line in zip(readers, running):
        for at in range(len(reader.pages)):
            number += 1
            if brand.header == "letterhead" and letterhead is not None:
                w_cm, h_cm = brand.letterhead_size_cm(opt.size_cm()[0])
                canvas.drawImage(letterhead, (width - w_cm * cm) / 2, height - 0.2 * cm - h_cm * cm, w_cm * cm, h_cm * cm, mask="auto")
            elif brand.header == "logo":
                base = height - 0.9 * cm
                if logo is not None:
                    w = 1.7 * cm * brand.logo.width / brand.logo.height
                    h = 1.7 * cm
                    if w > 6.5 * cm:
                        w, h = 6.5 * cm, 6.5 * cm * brand.logo.height / brand.logo.width
                    canvas.drawImage(logo, left, base - h, w, h, mask="auto")
                canvas.setFillColor(HexColor(theme["main"]))
                canvas.setFont("Helvetica-Bold", 13)
                canvas.drawRightString(right, base - 0.55 * cm, _pdf_text(brand.firm))
                canvas.setFillColor(HexColor("#4B5563"))
                canvas.setFont("Helvetica", 8)
                for i, part in enumerate(simpleSplit(_pdf_text(brand.address), "Helvetica", 8, 9.5 * cm)[:3]):
                    canvas.drawRightString(right, base - (1.0 + 0.36 * i) * cm, part)
                if brand.logo or brand.firm:
                    canvas.setStrokeColor(HexColor(theme["accent"]))
                    canvas.setLineWidth(1.4)
                    canvas.line(left, base - 2.05 * cm, right, base - 2.05 * cm)
            if at and line:
                canvas.setFillColor(HexColor(theme["main"]))
                canvas.setFont("Helvetica-Bold", 8.5)
                canvas.drawString(left, height - top + 0.22 * cm, _pdf_text(line))

            floor = opt.bottom_cm * cm
            canvas.setStrokeColor(HexColor(theme["accent"]))
            canvas.setLineWidth(0.8)
            canvas.line(left, floor - 0.35 * cm, right, floor - 0.35 * cm)
            y = floor - 0.72 * cm
            if brand.services:
                canvas.setFillColor(HexColor(theme["main"]))
                canvas.setFont("Helvetica-Bold", 7.5)
                canvas.drawString(left, y, "OUR SERVICES")
                canvas.setFillColor(HexColor("#374151"))
                canvas.setFont("Helvetica", 7.5)
                for part in simpleSplit(_pdf_text(brand.services), "Helvetica", 7.5, right - left - 2.4 * cm)[:3]:
                    canvas.drawString(left + 2.3 * cm, y, part)
                    y -= 0.32 * cm
                y -= 0.1 * cm
            canvas.setFillColor(HexColor("#6B7280"))
            canvas.setFont("Helvetica", 7.5)
            if brand.client:
                canvas.drawString(left, y, _pdf_text(f"Confidential. Prepared for {brand.client}."))
            canvas.drawRightString(right, y, f"Page {number} of {total}")
            if brand.watermark:
                canvas.saveState()
                canvas.setFillColor(HexColor("#6B7280"))
                canvas.setFillAlpha(0.13)
                canvas.translate(width / 2, height / 2)
                canvas.rotate(45)
                size = min(80.0, 900.0 / max(len(brand.watermark), 1))
                canvas.setFont("Helvetica-Bold", size)
                canvas.drawCentredString(0, -size / 3, _pdf_text(brand.watermark))
                canvas.restoreState()
            canvas.showPage()
    canvas.save()

    stamps = PdfReader(io.BytesIO(sheets.getvalue())).pages
    writer = PdfWriter()
    number = 0
    for reader in readers:
        for page in reader.pages:
            added = writer.add_page(page)
            added.merge_page(stamps[number])
            number += 1
    writer.add_metadata({"/Title": title})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# ── Word ───────────────────────────────────────────────────────────────────────

def _stamp_docx(content: bytes, running: List[str], brand: Brand, theme: Dict[str, str], opt: PageOptions) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import qn
    from docx.shared import Cm, Inches, Pt, RGBColor

    doc = Document(io.BytesIO(content))
    page_width = opt.size_cm()[0]
    text_width = page_width - 2 * MARGIN_SIDE_CM
    main, accent = theme["main"].lstrip("#"), theme["accent"].lstrip("#")

    def words(par, text: str, size: float, bold: bool = False, color: str = "374151"):
        run = par.add_run(text)
        run.font.size, run.bold = Pt(size), bold
        run.font.color.rgb = RGBColor.from_string(color.upper())
        return run

    def edge(par, side: str, color: str, size: str) -> None:
        box = OxmlElement("w:pBdr")
        line = OxmlElement(f"w:{side}")
        for key, value in (("val", "single"), ("sz", size), ("space", "4"), ("color", color)):
            line.set(qn(f"w:{key}"), value)
        box.append(line)
        par._p.get_or_add_pPr().insert_element_before(box, "w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr", "w:sectPr")

    def tight(par) -> None:
        par.paragraph_format.space_after = Pt(0)
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.line_spacing = 1.0

    def watermark(par) -> None:
        if not brand.watermark:
            return
        text = brand.watermark.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
        shape = parse_xml(
            '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml" '
            'xmlns:o="urn:schemas-microsoft-com:office:office"><w:pict>'
            '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800" path="m@7,l@8,m@5,21600l@6,21600e">'
            '<v:path textpathok="t"/><v:textpath on="t" fitshape="t"/></v:shapetype>'
            '<v:shape id="PowerPlusWaterMark" type="#_x0000_t136" style="position:absolute;margin-left:0;margin-top:0;width:440pt;'
            'height:110pt;rotation:315;z-index:-251654144;mso-position-horizontal:center;mso-position-horizontal-relative:margin;'
            'mso-position-vertical:center;mso-position-vertical-relative:margin" fillcolor="silver" stroked="f">'
            f'<v:fill opacity=".35"/><v:textpath style="font-family:&quot;Calibri&quot;;font-size:1pt" string="{text}"/>'
            '</v:shape></w:pict></w:r>')
        par._p.append(shape)

    def fill_header(header, line: str) -> None:
        header.is_linked_to_previous = False
        first = header.paragraphs[0]
        tight(first)
        watermark(first)
        if brand.header == "letterhead" and brand.letterhead:
            w_cm, h_cm = brand.letterhead_size_cm(page_width)
            first.paragraph_format.left_indent = Cm((page_width - w_cm) / 2 - MARGIN_SIDE_CM)
            first.paragraph_format.right_indent = Cm(-MARGIN_SIDE_CM)
            first.add_run().add_picture(io.BytesIO(brand.letterhead.data), width=Cm(w_cm))
        elif brand.header == "logo" and (brand.logo or brand.firm):
            table = header.add_table(1, 2, Cm(text_width))
            left, right = table.rows[0].cells
            left.width, right.width = Cm(7.0), Cm(text_width - 7.0)
            par = left.paragraphs[0]
            tight(par)
            if brand.logo:
                high = min(1.7, 6.5 * brand.logo.height / brand.logo.width)
                par.add_run().add_picture(io.BytesIO(brand.logo.data), height=Cm(high))
            par = right.paragraphs[0]
            tight(par)
            par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            words(par, brand.firm, 13, True, main)
            if brand.address:
                par = right.add_paragraph()
                tight(par)
                par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                words(par, brand.address, 8, color="4B5563")
            rule = header.add_paragraph()
            tight(rule)
            rule.paragraph_format.line_spacing = Pt(3)
            edge(rule, "bottom", accent, "12")
        if line:
            par = header.add_paragraph()
            tight(par)
            par.paragraph_format.space_before = Pt(4)
            words(par, line, 8.5, True, main)

    def field(par, name: str) -> None:
        run = par.add_run()
        run.font.size = Pt(7.5)
        for kind, text in (("begin", None), (None, f" {name} "), ("separate", None), (None, None), ("end", None)):
            if kind:
                part = OxmlElement("w:fldChar")
                part.set(qn("w:fldCharType"), kind)
            elif text:
                part = OxmlElement("w:instrText")
                part.set(qn("xml:space"), "preserve")
                part.text = text
            else:
                part = OxmlElement("w:t")
                part.text = "1"
            run._r.append(part)

    def fill_footer(footer) -> None:
        footer.is_linked_to_previous = False
        first = footer.paragraphs[0]
        tight(first)
        edge(first, "top", accent, "6")
        if brand.services:
            words(first, "OUR SERVICES   ", 7.5, True, main)
            words(first, brand.services, 7.5)
            last = footer.add_paragraph()
            tight(last)
            last.paragraph_format.space_before = Pt(2)
        else:
            last = first
        stops = last.paragraph_format.tab_stops
        for inches in (3.25, 6.5):                                                  # Word's own footer stops
            stops.add_tab_stop(Inches(inches), alignment=WD_TAB_ALIGNMENT.CLEAR)
        stops.add_tab_stop(Cm(text_width), alignment=WD_TAB_ALIGNMENT.RIGHT)
        words(last, (f"Confidential. Prepared for {brand.client}." if brand.client else "") + "\t", 7.5, color="6B7280")
        words(last, "Page ", 7.5, color="6B7280")
        field(last, "PAGE")
        words(last, " of ", 7.5, color="6B7280")
        field(last, "NUMPAGES")

    # the page number fields take the footer style's size in some readers, not their run's
    foot_style = doc.sections[0].footer.paragraphs[0].style
    foot_style.font.size, foot_style.font.color.rgb = Pt(7.5), RGBColor.from_string("6B7280")
    for i, section in enumerate(doc.sections):
        section.different_first_page_header_footer = True
        section.header_distance = Cm(0.2 if brand.header == "letterhead" else 0.9)
        section.footer_distance = Cm(0.7)
        fill_header(section.first_page_header, "")
        fill_header(section.header, running[i] if i < len(running) else "")
        fill_footer(section.first_page_footer)
        fill_footer(section.footer)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ── both ───────────────────────────────────────────────────────────────────────

def report_file(pages: List[Dict[str, Any]], brand: Brand, theme_name: str, fmt: str, title: str, paper: str = "A4") -> bytes:
    """pages: [{"html", "running"}] in order. Raises ValueError when there is nothing to write."""
    if not pages or len(pages) > MAX_DOCUMENTS:
        raise ValueError("Make the report again: there are no pages, or too many of them.")
    theme = theme_of(theme_name)
    opt = _options(brand, theme, paper)
    flows = [parse_pages([clean_html(str(p.get("html") or ""))]) for p in pages]
    running = [" ".join(str(p.get("running") or "").split())[:120] for p in pages]
    if fmt == "pdf":
        documents = [make_pdf(flow, opt, title) for flow in flows]
        return _stamp_pdf(documents, running, brand, theme, opt, title)
    joined: List[Any] = []
    for flow in flows:
        joined.append(RunningHead())              # an empty one: each document is a section of its own
        joined.extend(x for x in flow if not isinstance(x, RunningHead))
    return _stamp_docx(make_docx(joined, opt), running, brand, theme, opt)
