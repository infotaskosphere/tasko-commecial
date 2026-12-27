"""From PDF: JPG, Word, PowerPoint, Excel, Markdown and PDF/A."""
from __future__ import annotations

import io
import os
import re
import subprocess
from pathlib import Path

from backend.docmatic.common import (MAX_RENDER_PAGES, Problem, check_pdf, choice, reader)
from backend.docmatic.layout import BULLET, read
from backend.docmatic.render import draw, opened, upright_copy

# ── Pictures ─────────────────────────────────────────────────────────────────


def jpg(inputs, options, extras, out):
    mode = choice(options.get("mode"), ("pages", "images"))
    dpi = 300 if options.get("quality") == "high" else 150
    for item in inputs:
        reader(item["path"], item["name"], limit=MAX_RENDER_PAGES)
        if mode == "images":
            _embedded(item, out)
            continue
        with opened(item["path"]) as doc:
            many = len(doc) > 1
            for i in range(len(doc)):
                draw(doc, i, dpi).save(out.path(item["name"], "jpg", f" page {i + 1}" if many else ""), "JPEG",
                                       quality=92, dpi=(dpi, dpi))


def _embedded(item, out) -> None:
    import pikepdf

    found = 0
    with pikepdf.open(item["path"]) as pdf:
        pictures = [o for o in pdf.objects
                    if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == pikepdf.Name.Image]
        masks = {o.SMask.objgen for o in pictures if "/SMask" in o}
        for image in pictures:
            if image.objgen in masks or image.get("/ImageMask"):
                continue
            try:
                picture = pikepdf.PdfImage(image).as_pil_image()
                if picture.width < 32 or picture.height < 32:
                    continue
                picture.convert("RGB").save(out.path(item["name"], "jpg", f" image {found + 1}"), "JPEG", quality=95)
                found += 1
            except Exception:
                out.files[-1:] = [f for f in out.files[-1:] if os.path.exists(f["path"])]
                out.note("One picture is of a kind that cannot be taken out.")
            if found >= 300:
                break
    if not found:
        raise Problem(f"{item['name']} has no pictures inside it. Choose “Each page as a JPG” instead.")


# ── Word ─────────────────────────────────────────────────────────────────────


def _style_run(run, piece, heading: bool = False) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    run.bold, run.italic = piece.bold or None, piece.italic or None
    run.font.size = Pt(piece.size)
    if piece.font:
        run.font.name = piece.font
        run._element.rPr.rFonts.set(qn("w:cs"), piece.font)
    if heading or (piece.colour and max(piece.colour) > 40 and min(piece.colour) < 235):
        run.font.color.rgb = RGBColor(*piece.colour)


def to_docx(pages, target) -> None:
    from docx import Document
    from docx.enum.section import WD_ORIENT, WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].paragraph_format.space_after = Pt(0)
    align = {"center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT,
             "justify": WD_ALIGN_PARAGRAPH.JUSTIFY, "left": WD_ALIGN_PARAGRAPH.LEFT}
    previous = None
    for number, page in enumerate(pages):
        size = (round(page.width), round(page.height))
        blocks = page.blocks
        left = max(18, min((b.x0 for b in blocks), default=72))
        right = max(18, page.width - max((b.x1 for b in blocks), default=page.width - 72))
        left, right = min(left, 90), min(right, 90)
        new_section = previous is not None and previous != size
        section = doc.add_section(WD_SECTION.NEW_PAGE) if new_section else doc.sections[-1]
        if previous is None or new_section:
            section.page_width, section.page_height = Pt(page.width), Pt(page.height)
            section.orientation = WD_ORIENT.LANDSCAPE if page.width > page.height else WD_ORIENT.PORTRAIT
            section.left_margin, section.right_margin = Pt(left), Pt(right)
            section.top_margin = Pt(max(18, min(72, min((b.top for b in blocks), default=72))))
            section.bottom_margin = Pt(36)
        left_margin = section.left_margin.pt
        usable = section.page_width.pt - section.left_margin.pt - section.right_margin.pt
        break_needed = number > 0 and not new_section
        bottom = None
        for block in blocks:
            gap = 0 if bottom is None else max(0, block.top - bottom)
            bottom = block.bottom
            if block.kind == "table":
                if break_needed:
                    doc.add_paragraph().paragraph_format.page_break_before = True
                    break_needed = False
                table = doc.add_table(rows=len(block.rows), cols=len(block.rows[0]), style="Table Grid")
                table.autofit = False
                scale = min(1.0, usable / max(1.0, sum(block.widths)))
                for r, row in enumerate(block.rows):
                    for c, value in enumerate(row):
                        cell = table.cell(r, c)
                        cell.text = value
                        cell.width = Pt(block.widths[c] * scale)
                        for p in cell.paragraphs:
                            for run in p.runs:
                                run.font.size = Pt(10)
                continue
            paragraph = doc.add_paragraph()
            form = paragraph.paragraph_format
            form.page_break_before = break_needed or None
            break_needed = False
            form.space_before = Pt(min(36, max(0, gap - 3)))
            form.alignment = align[block.align]
            if block.kind == "picture":
                paragraph.add_run().add_picture(io.BytesIO(block.image), width=Pt(min(usable, block.x1 - block.x0)))
                continue
            if block.heading:
                paragraph.style = doc.styles[f"Heading {block.heading}"]
                form.alignment = align[block.align]
            if block.align in ("left", "justify") and block.x0 - left_margin > 8:
                form.left_indent = Pt(block.x0 - left_margin)
            if len(block.lines) > 1:
                pitch = (block.lines[-1].top - block.lines[0].top) / (len(block.lines) - 1)
                if block.lines[0].size * 0.9 <= pitch <= block.lines[0].size * 2.4:
                    form.line_spacing = Pt(round(pitch, 1))
            for l, line in enumerate(block.lines):
                for s, segment in enumerate(line.segments):
                    if s:                              # keep what sat apart on the line apart, with a tab stop
                        form.tab_stops.add_tab_stop(Pt(max(0, segment.x0 - left_margin)))
                        paragraph.add_run("\t")
                    for piece in segment.runs:
                        text = piece.text
                        if l and s == 0 and piece is segment.runs[0]:
                            text = " " + text
                        _style_run(paragraph.add_run(text), piece, bool(block.heading))
        if not blocks and break_needed:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        previous = size
    doc.save(str(target))


def pdf_to_docx(path: str, name: str, target, folder: str, ocr="eng") -> bool:
    """Returns True when some pages were scans, read with OCR."""
    pages = read(path, name, folder, ocr=ocr)
    if not any(p.blocks for p in pages):
        raise Problem(f"Nothing could be read in {name}. If it is a scan, run OCR PDF first.")
    to_docx(pages, target)
    return any(p.scanned for p in pages)


def word(inputs, options, extras, out):
    from backend.docmatic.render import ocr_languages

    ocr = lambda: ocr_languages(options.get("language"))      # needed for scanned pages only
    for item in inputs:
        if pdf_to_docx(item["path"], item["name"], out.path(item["name"], "docx"), str(out.folder), ocr):
            out.note(f"{item['name']} had scanned pages. Their words were read by OCR: please proofread them.")


# ── PowerPoint ───────────────────────────────────────────────────────────────


def without_text(path: str, target: str) -> None:
    """The same pages with every text-drawing instruction taken out: what is left is the backdrop."""
    import pikepdf

    show = {"Tj", "TJ", "'", '"'}
    done: set = set()

    def cleaned(source):
        return pikepdf.unparse_content_stream(
            [i for i in pikepdf.parse_content_stream(source) if str(i.operator) not in show])

    def forms(resources):
        for thing in (resources.get("/XObject", {}) if resources is not None else {}).values():
            if thing.get("/Subtype") == pikepdf.Name.Form and thing.objgen not in done:
                done.add(thing.objgen)
                thing.write(cleaned(thing))
                forms(thing.get("/Resources"))

    with pikepdf.open(path) as pdf:
        for page in pdf.pages:
            page.contents_coalesce()
            if "/Contents" in page.obj:
                page.obj.Contents = pdf.make_stream(cleaned(page))
            forms(page.obj.get("/Resources"))
            if "/Annots" in page.obj:
                del page.obj["/Annots"]
        pdf.save(target)


def ppt(inputs, options, extras, out):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Emu, Pt

    for item in inputs:
        folder = str(out.folder)
        flat = upright_copy(item["path"], item["name"], folder, MAX_RENDER_PAGES)
        pages = read(flat, item["name"], folder, pictures=False, ocr="eng")
        bare = flat[:-4] + "-bare.pdf"
        without_text(flat, bare)
        show = Presentation()
        first = pages[0]
        fit = min(1.0, 56 * 72 / max(first.width, first.height)) * max(1.0, 72 / min(first.width, first.height))
        show.slide_width, show.slide_height = Emu(int(first.width * fit * 12700)), Emu(int(first.height * fit * 12700))
        scans = False
        with opened(bare) as backdrop, opened(flat) as whole:
            for index, page in enumerate(pages):
                slide = show.slides.add_slide(show.slide_layouts[6])
                k = min(show.slide_width / 12700 / page.width, show.slide_height / 12700 / page.height)
                dx = (show.slide_width / 12700 - page.width * k) / 2
                dy = (show.slide_height / 12700 - page.height * k) / 2
                picture = draw(whole if page.scanned else backdrop, index, 144, longest=3000)
                if page.scanned or picture.convert("L").getextrema()[0] < 250:
                    buffer = io.BytesIO()
                    picture.save(buffer, "JPEG", quality=90)
                    buffer.seek(0)
                    slide.shapes.add_picture(buffer, Pt(dx), Pt(dy), Pt(page.width * k), Pt(page.height * k))
                if page.scanned:                       # the picture already shows the words: keep them as notes
                    scans = True
                    slide.notes_slide.notes_text_frame.text = "\n".join(l.text for l in page.lines)
                    continue
                for block in page.blocks:
                    if block.kind != "text":
                        continue                       # table rules are in the backdrop; words are placed below
                    _text_box(slide, block.lines, k, dx, dy, block.align)
                for block in page.blocks:
                    if block.kind == "table":
                        _table_words(slide, block, k, dx, dy, flat, index)
        show.save(str(out.path(item["name"], "pptx")))
        os.unlink(bare)
        os.unlink(flat)
        if scans:
            out.note(f"{item['name']}: scanned pages are kept as pictures, with the words read from them in the slide notes.")


def _text_box(slide, lines, k, dx, dy, align) -> None:
    """A paragraph as one box, its lines kept; a line with parts set apart gives each part its own box."""
    from backend.docmatic.layout import Line

    if any(len(line.segments) > 1 for line in lines):
        for line in lines:
            for segment in line.segments:
                _text_box(slide, [Line([segment])], k, dx, dy, "left")
        return
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Pt

    x0, x1 = min(l.x0 for l in lines), max(l.x1 for l in lines)
    top, bottom = lines[0].top, max(l.bottom for l in lines)
    size = lines[0].size
    spare = size * 1.5 if align == "left" else size * 0.75
    left = x0 if align == "left" else x0 - spare if align == "right" else x0 - spare / 2
    wide = x1 - x0 + (size * 1.5 if align == "left" else spare if align == "right" else size * 0.75)
    box = slide.shapes.add_textbox(Pt(dx + left * k), Pt(dy + (top - size * 0.2) * k),
                                   Pt(wide * k), Pt((bottom - top + size * 0.4) * k))
    frame = box.text_frame
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap, frame.auto_size = False, MSO_AUTO_SIZE.NONE
    pitch = (lines[-1].top - lines[0].top) / (len(lines) - 1) if len(lines) > 1 else 0
    for n, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if not n else frame.add_paragraph()
        paragraph.alignment = {"center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.LEFT)
        paragraph.line_spacing = Pt((pitch or size * 1.15) * k)
        for piece in line.segments[0].runs:
            run = paragraph.add_run()
            run.text = piece.text
            run.font.size, run.font.bold, run.font.italic = Pt(round(piece.size * k, 1)), piece.bold, piece.italic
            if piece.font:
                run.font.name = piece.font
            run.font.color.rgb = RGBColor(*piece.colour)


def _table_words(slide, block, k, dx, dy, flat, index) -> None:
    """The words inside a ruled table, each line where it was (the rules themselves stay in the backdrop)."""
    import pdfplumber

    from backend.docmatic.layout import _text_words, lines_of

    with pdfplumber.open(flat) as pdf:
        region = pdf.pages[index].within_bbox((max(0, block.x0 - 1), max(0, block.top - 1),
                                               min(pdf.pages[index].width, block.x1 + 1),
                                               min(pdf.pages[index].height, block.bottom + 1)))
        for line in lines_of(_text_words(region)):
            for segment in line.segments:
                _text_box(slide, [type(line)([segment])], k, dx, dy, "left")


# ── Excel ────────────────────────────────────────────────────────────────────

_WESTERN = r"\d{1,3}(?:,\d{3})+"
_INDIAN = r"\d{1,2}(?:,\d{2})*,\d{3}"
_AMOUNT = re.compile(rf"^(?:(?P<indian>{_INDIAN})|(?P<western>{_WESTERN})|(?P<plain>\d+))(?P<cents>\.\d+)?$")


def as_cell(text: str):
    """(value, number format) for a cell. A figure becomes a number only when nothing about it can be lost."""
    s = str(text or "").strip()
    body = re.sub(r"^(₹|Rs\.?|INR|\$)\s*", "", s)
    percent = body.endswith("%")
    if percent:
        body = body[:-1].strip()
    negative = False
    if body.startswith("(") and body.endswith(")"):
        negative, body = True, body[1:-1].strip()
    elif body.startswith("-"):
        negative, body = True, body[1:].strip()
    found = _AMOUNT.match(body)
    if not found:
        return s, None
    digits = body.replace(",", "")
    whole = digits.split(".")[0]
    if (len(whole) > 1 and whole[0] == "0") or len(digits.replace(".", "")) > 15:
        return s, None                                     # an account or phone number, not an amount
    decimals = len(found.group("cents") or ".") - 1
    value = float(digits) if decimals else int(digits)
    value = -value if negative else value
    tail = "." + "0" * decimals if decimals else ""
    if percent:
        return value / 100, "0" + tail + "%"
    if found.group("indian") and len(whole) > 5:
        return value, f"[>=10000000]##\\,##\\,##\\,##0{tail};[>=100000]##\\,##\\,##0{tail};##,##0{tail}"
    if found.group("indian") or found.group("western"):
        return value, "#,##0" + tail + (";(#,##0" + tail + ")" if s.startswith("(") else "")
    return value, ("0" + tail) if decimals else None


def grid_of(page) -> list:
    """The page as rows of cells: ruled tables as they are, other lines split into columns by where words sit."""
    lines = [l for b in page.blocks if b.kind == "text" for l in b.lines]
    spans: list = []
    for line in sorted(lines, key=lambda l: l.top):
        if len(line.segments) < 2:
            continue
        for g in line.segments:
            spans.append([g.x0, g.x1])
    columns: list = []
    for x0, x1 in sorted(spans):
        if columns and x0 <= columns[-1][1] + 2:
            columns[-1][1] = max(columns[-1][1], x1)
        else:
            columns.append([x0, x1])

    def column_of(segment) -> int:
        if not columns:
            return 0
        overlap = [min(segment.x1, c[1]) - max(segment.x0, c[0]) for c in columns]
        if max(overlap) > 0:
            return overlap.index(max(overlap))
        centre = (segment.x0 + segment.x1) / 2
        return min(range(len(columns)), key=lambda i: abs(centre - sum(columns[i]) / 2))

    rows: list = []
    for block in page.blocks:
        if block.kind == "table":
            rows.extend((True, list(r)) for r in block.rows)
        elif block.kind == "text":
            for line in block.lines:
                row = [""] * max(1, len(columns))
                for g in line.segments:
                    i = column_of(g) if len(line.segments) > 1 or g.x0 > (columns[0][1] if columns else 0) else 0
                    row[i] = f"{row[i]} {g.text}".strip()
                rows.append((False, row))
    return rows


def excel(inputs, options, extras, out):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Side

    one = options.get("layout") == "one-sheet"
    thin = Side(style="thin", color="B0B0B0")
    for item in inputs:
        pages = read(item["path"], item["name"], str(out.folder), pictures=False, ocr="eng")
        book = Workbook()
        book.remove(book.active)
        sheet, widths, at = None, {}, 0
        for number, page in enumerate(pages, 1):
            rows = grid_of(page)
            if not rows:
                continue
            if sheet is None or not one:
                sheet, widths, at = book.create_sheet("Sheet" if one else f"Page {number}"), {}, 0
            elif at:
                at += 1
            for ruled, row in rows:
                at += 1
                for c, text in enumerate(row, 1):
                    if not text:
                        if ruled:
                            sheet.cell(at, c).border = Border(left=thin, right=thin, top=thin, bottom=thin)
                        continue
                    value, shape = as_cell(text)
                    cell = sheet.cell(at, c, value)
                    if isinstance(value, str):
                        cell.data_type = "s"               # text starting with "=" must never become a formula
                        if "\n" in value:
                            cell.alignment = Alignment(wrap_text=True, vertical="top")
                    elif shape:
                        cell.number_format = shape
                    if ruled:
                        cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                    widths[c] = max(widths.get(c, 8), min(60, max(len(part) for part in text.split("\n")) + 2))
            for c, w in widths.items():
                sheet.column_dimensions[sheet.cell(1, c).column_letter].width = w
        if not book.sheetnames:
            raise Problem(f"Nothing could be read in {item['name']}. If it is a scan, run OCR PDF first.")
        book.save(str(out.path(item["name"], "xlsx")))
        if any(p.scanned for p in pages):
            out.note(f"{item['name']} had scanned pages. Check the figures read by OCR against the PDF.")


# ── Markdown ─────────────────────────────────────────────────────────────────


def markdown_of(pages) -> str:
    parts: list = []
    for page in pages:
        for block in page.blocks:
            if block.kind == "table" and block.rows:
                cells = [[c.replace("|", "\\|").replace("\n", "<br>") for c in r] for r in block.rows]
                table = ["| " + " | ".join(cells[0]) + " |", "|" + " --- |" * len(cells[0])]
                table += ["| " + " | ".join(r) + " |" for r in cells[1:]]
                parts.append("\n".join(table))
            elif block.kind == "text":
                pieces = []
                for line in block.lines:
                    words = []
                    for segment in line.segments:
                        text = ""
                        for run in segment.runs:
                            lead = " " if run.text.startswith(" ") else ""
                            core = run.text.strip()
                            if run.bold and core and not block.heading:
                                core = f"**{core}**"
                            elif run.italic and core and not block.heading:
                                core = f"*{core}*"
                            text += lead + core
                        words.append(text)
                    pieces.append("  ".join(words))
                text = " ".join(pieces).replace("** **", " ")
                if block.heading:
                    parts.append("#" * block.heading + " " + text)
                elif BULLET.match(text):
                    text = re.sub(r"^\s*[•●◦▪■–]\s+", "- ", text)
                    if parts and re.match(r"^(- |\d+[.)] )", parts[-1].split("\n")[-1]):
                        parts[-1] += "\n" + text
                    else:
                        parts.append(text)
                else:
                    parts.append(re.sub(r"^#", r"\\#", text))
    return "\n\n".join(parts) + "\n"


def markdown(inputs, options, extras, out):
    for item in inputs:
        pages = read(item["path"], item["name"], str(out.folder), pictures=False, ocr="eng")
        text = markdown_of(pages)
        if not text.strip():
            raise Problem(f"Nothing could be read in {item['name']}. If it is a scan, run OCR PDF first.")
        Path(out.path(item["name"], "md")).write_text(text, encoding="utf-8")
        out.text = out.text or text[:100_000]


# ── PDF/A ────────────────────────────────────────────────────────────────────

_PDFA_DEF = """%!
/ICCProfile ({icc}) def
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} <</N 3>> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} <</Type /OutputIntent /S /GTS_PDFA1 /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB)>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [ {{OutputIntent_PDFA}} ]>> /PUT pdfmark
"""


def srgb_profile() -> str:
    for place in ("/usr/share/color/icc/ghostscript/srgb.icc", "/usr/share/ghostscript"):
        found = [Path(place)] if place.endswith(".icc") else list(Path(place).rglob("srgb.icc"))
        for path in found:
            if path.is_file():
                return str(path)
    raise Problem("The server cannot make PDF/A just now.")


def pdfa(inputs, options, extras, out):
    part = choice(str(options.get("level") or "2"), ("2", "1", "3"))
    icc = srgb_profile()
    for item in inputs:
        reader(item["path"], item["name"])
        target = out.path(item["name"], "pdf")
        definition = Path(out.folder) / "pdfa_def.ps"
        definition.write_text(_PDFA_DEF.format(icc=icc), encoding="ascii")
        command = ["gs", f"-dPDFA={part}", "-dSAFER", f"--permit-file-read={icc}", "-dBATCH", "-dNOPAUSE",
                   "-dNOOUTERSAVE", "-dQUIET", "-sColorConversionStrategy=RGB", "-sProcessColorModel=DeviceRGB",
                   "-sDEVICE=pdfwrite", "-dPDFACompatibilityPolicy=1", f"-sOutputFile={target}", str(definition),
                   item["path"]]
        try:
            done = subprocess.run(command, capture_output=True, timeout=300, text=True, errors="replace")
        except FileNotFoundError as e:
            raise Problem("The server cannot make PDF/A just now.") from e
        except subprocess.TimeoutExpired as e:
            raise Problem(f"{item['name']} takes too long to convert. Split it first.") from e
        said = done.stdout + done.stderr
        if done.returncode or not target.is_file():
            raise Problem(f"{item['name']} could not be made into PDF/A.")
        if "reverting to normal" in said.lower() or "aborting PDF/A" in said or "not be PDF/A" in said:
            raise Problem(f"{item['name']} holds something PDF/A does not allow, so it was not converted.")
    out.note("The files are written to the PDF/A standard. If an authority's portal has its own checker, run it once.")
