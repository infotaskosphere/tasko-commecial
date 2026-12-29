"""Ruled form tables: `<table data-form="1">`, drawn to the point in PDF and Word.

The ordinary tables of tm_doc_render share the page by percentage and are bordered all over or not at all. A government
form needs more: a box around one cell only, fixed row heights, cells joined across columns and rows, and a box of
long text that carries over to the next page. Such a table says so with `data-form`; all other tables are untouched.
"""
from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Tuple

logger = logging.getLogger(__name__)

SIDES = ("top", "right", "bottom", "left")
PAD = (2.0, 4.0, 2.0, 4.0)                  # top, right, bottom, left
PITCH = 1.2                                 # baseline to baseline, as a multiple of the size: the forms are 10 on 12
LINE = 0.5                                  # pt, as ruled on the MCA forms
FRAME = 18.0                                # the box round each page, this far in from the paper's edge


@dataclass
class FCell:
    blocks: List[Any] = field(default_factory=list)
    colspan: int = 1
    rowspan: int = 1
    sides: Tuple[str, ...] = ()             # which sides have a line
    valign: str = "top"
    pad: Tuple[float, float, float, float] = PAD
    heavy: Dict[str, float] = field(default_factory=dict)     # sides ruled heavier than usual, in pt


@dataclass
class FormTable:
    widths: List[float] = field(default_factory=list)          # share of the text width per column (sums to 1)
    rows: List[Tuple[float, List[FCell]]] = field(default_factory=list)   # (least height in pt, cells)
    after: float = 0.0
    head_rows: int = 0
    split: bool = False                     # a tall row may carry over to the next page
    keep_next: bool = False
    keep_tail: bool = False

    def grid(self) -> List[Tuple[int, int, FCell]]:
        """Where each cell starts, once the joined ones are allowed for: (row, column, cell)."""
        taken, out, columns = set(), [], len(self.widths)
        for r, (_height, cells) in enumerate(self.rows):
            c = 0
            for cell in cells:
                while (r, c) in taken:
                    c += 1
                if c >= columns:
                    break
                cell.colspan = max(1, min(cell.colspan, columns - c))
                cell.rowspan = max(1, min(cell.rowspan, len(self.rows) - r))
                out.append((r, c, cell))
                taken.update((r + i, c + j) for i in range(cell.rowspan) for j in range(cell.colspan))
                c += cell.colspan
        return out


def parse(tag: Any, parse_style: Callable, read_length: Callable, read_box: Callable, blocks_of: Callable) -> FormTable:
    """`blocks_of(td)` gives a cell's paragraphs; the style readers are tm_doc_render's."""
    def span(td: Any, name: str) -> int:
        value = str(td.get(name, "")).strip()
        return max(1, min(int(value), 200)) if value.isdigit() else 1

    rows: List[Tuple[float, List[FCell]]] = []
    head_rows = 0
    for tr in tag.find_all("tr"):
        if tr.find_parent("table") is not tag:
            continue
        cells = []
        for td in tr.find_all(["td", "th"], recursive=False):
            css = parse_style(td.get("style"))
            drawn = lambda key: css.get(key, "").strip().lower() not in ("", "none", "0")
            sides = SIDES if drawn("border") else tuple(s for s in SIDES if drawn(f"border-{s}"))
            heavy = {}
            for side in sides:
                weight = read_length((css.get(f"border-{side}") or "").split(" ")[0]) or 0.0
                if weight > 1.5:
                    heavy[side] = min(weight, 6.0)
            pad = read_box(css["padding"]) if css.get("padding") else PAD
            valign = {"middle": "middle", "bottom": "bottom"}.get(css.get("vertical-align", "").lower(), "top")
            cells.append(FCell(blocks=blocks_of(td), colspan=span(td, "colspan"), rowspan=span(td, "rowspan"), sides=sides,
                               valign=valign, pad=pad, heavy=heavy))
        rows.append((read_length(parse_style(tr.get("style")).get("height", "")) or 0.0, cells))
        if tr.parent.name == "thead":
            head_rows += 1
    cols = [c for c in tag.find_all("col") if c.find_parent("table") is tag]
    widths = []
    for col in cols:
        value = parse_style(col.get("style")).get("width", "").rstrip("% ")
        try:
            widths.append(max(0.0, float(value)))
        except ValueError:
            widths.append(0.0)
    if not widths:
        widths = [1.0] * max((sum(c.colspan for c in cells) for _h, cells in rows), default=1)
    total = sum(widths) or 1.0
    css = parse_style(tag.get("style"))
    after = read_box(css["margin"])[2] if css.get("margin") else (read_length(css.get("margin-bottom", "")) or 0.0)
    return FormTable(widths=[w / total for w in widths], rows=rows, after=after, head_rows=head_rows,
                     split=str(tag.get("data-split", "")) == "1",
                     keep_next="avoid" in (css.get("page-break-after", "").lower(), css.get("break-after", "").lower()))


# ── PDF ────────────────────────────────────────────────────────────────────────

_FONT_DIRS = ("/usr/share/fonts/truetype/crosextra", "/usr/share/fonts/truetype/dejavu")
_faces: Dict[str, bool] = {}


def _register(name: str, file: str) -> bool:
    if name not in _faces:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        path = next((p for p in (os.path.join(d, file) for d in _FONT_DIRS) if os.path.exists(p)), "")
        try:
            if path:
                pdfmetrics.registerFont(TTFont(name, path))
            _faces[name] = bool(path)
        except Exception:                   # a damaged font file: the plain one is used instead
            logger.warning("form table: the font %s could not be loaded", name, exc_info=True)
            _faces[name] = False
    return _faces[name]


def form_face(bold: bool, italic: bool) -> str:
    """Carlito (the same widths as Calibri, which the forms are set in) when the server has it, else Helvetica."""
    suffix = {(False, False): "Regular", (True, False): "Bold", (False, True): "Italic", (True, True): "BoldItalic"}[(bold, italic)]
    name = f"Carlito-{suffix}"
    if _register(name, f"{name}.ttf"):
        return name
    return {"Regular": "Helvetica", "Bold": "Helvetica-Bold", "Italic": "Helvetica-Oblique", "BoldItalic": "Helvetica-BoldOblique"}[suffix]


SYMBOLS = "◉○☐☑✓"
# what each sign is drawn as: an option button chosen or not, a heavy tick (the box round it is ruled), a ticked box, a box
RADIOS = {"◉": True, "○": False, "✓": None, "☑": "ticked", "☐": "box"}
RADIO_PT = 12.0                             # the option button of the MCA forms
# (left, top, diameter, grey as r,g,b) of the three rings inside the white disc, in points, as the forms draw them
_RINGS = ((0.75, 0.75, 10.5, (212, 208, 200)), (1.76, 1.76, 8.12, (128, 128, 128)), (0.9, 0.91, 8.97, (64, 64, 64)))
_radio_files: Dict[Tuple[Any, bool], str] = {}


def radio_image(on: Any, doubtful: bool = False) -> str:
    """A picture of one of the form's signs (see RADIOS): the shaded Windows option button, with a black dot when
    chosen, or a tick or tick box; "" when it cannot be drawn."""
    key = (on, doubtful)
    if key in _radio_files and os.path.exists(_radio_files[key]):
        return _radio_files[key]
    try:
        from PIL import Image, ImageDraw
        scale, smooth = 16, 4
        big = scale * smooth
        picture = Image.new("RGBA", (int(RADIO_PT * big),) * 2, (255, 255, 255, 0))
        draw = ImageDraw.Draw(picture)
        button = isinstance(on, bool)
        yellow = (255, 255, 0, 255)                               # an answer to check before filing
        if button:
            draw.ellipse((0, 0, RADIO_PT * big - 1, RADIO_PT * big - 1), fill=yellow if doubtful else (255, 255, 255, 255))
        else:
            if doubtful:
                draw.rectangle((0, 0, RADIO_PT * big - 1, RADIO_PT * big - 1), fill=yellow)
            colour = (0, 0, 0, 255)
            if on is not None:                                    # the box itself
                draw.rectangle((0.8 * big, 0.8 * big, 11.2 * big, 11.2 * big), outline=colour, width=int(0.9 * big))
            if on != "box":
                points = ((2.0, 6.0), (4.7, 8.9), (10.0, 2.3)) if on is None else ((2.9, 6.1), (5.0, 8.4), (9.1, 3.3))
                draw.line([(x * big, y * big) for x, y in points], fill=colour, width=int((2.0 if on is None else 1.6) * big),
                          joint="curve")
        for left, top, across, grey in _RINGS if button else ():
            half = 0.25                                       # half of the 0.5 pt line
            draw.ellipse(((left - half) * big, (top - half) * big, (left + across + half) * big, (top + across + half) * big),
                         outline=grey + (255,), width=int(0.5 * big))
        if on is True:
            draw.ellipse((3.6 * big, 3.6 * big, 8.4 * big, 8.4 * big), fill=(0, 0, 0, 255))
        picture = picture.resize((int(RADIO_PT * scale),) * 2, Image.LANCZOS)
        handle, path = tempfile.mkstemp(prefix="sign-", suffix=".png")
        os.close(handle)
        picture.save(path)
        _radio_files[key] = path
    except Exception:                       # no picture library: the text symbol is used instead
        logger.warning("form table: the option button could not be drawn", exc_info=True)
        return ""
    return path


def with_symbols(text: str, size: float = 10.0, doubtful: bool = False) -> str:
    """Option buttons are pictures of the form's own; tick boxes are not in Carlito or Helvetica: DejaVu Sans."""
    if not any(s in text for s in SYMBOLS):
        return text
    for symbol, on in RADIOS.items():
        path = radio_image(on, doubtful) if symbol in text else ""
        if path:
            across = round(size * RADIO_PT / 10, 2)              # 12 pt beside 10 pt words, as on AOC-2
            text = text.replace(symbol, f'<img src="{path}" width="{across}" height="{across}" valign="-{across * .225:.2f}"/>')
    have = _register("DejaVuSans", "DejaVuSans.ttf")
    for symbol in SYMBOLS:
        swap = f'<font name="DejaVuSans">{symbol}</font>' if have else {"◉": "(•)", "○": "( )", "☐": "[ ]", "☑": "[x]", "✓": "x"}[symbol]
        text = text.replace(symbol, swap)
    return text


def flowable(table: FormTable, width: float, flow: Callable) -> Any:
    """`flow(blocks, width)` turns a cell's paragraphs into reportlab flowables."""
    from reportlab.lib.colors import black
    from reportlab.platypus import Table as RLTable, TableStyle

    widths = [width * w for w in table.widths]
    data: List[List[Any]] = [["" for _ in widths] for _ in table.rows]
    cmds: List[Tuple] = [("FONTSIZE", (0, 0), (-1, -1), 1), ("LEADING", (0, 0), (-1, -1), 1)]
    for side in ("LEFT", "RIGHT", "TOP", "BOTTOM"):
        cmds.append((f"{side}PADDING", (0, 0), (-1, -1), 0))
    lines = {"top": "LINEABOVE", "bottom": "LINEBELOW", "left": "LINEBEFORE", "right": "LINEAFTER"}
    for r, c, cell in table.grid():
        end = (c + cell.colspan - 1, r + cell.rowspan - 1)
        inner = sum(widths[c:c + cell.colspan]) - cell.pad[1] - cell.pad[3]
        content = flow(cell.blocks, inner)
        if content:
            data[r][c] = content
        if cell.colspan > 1 or cell.rowspan > 1:
            cmds.append(("SPAN", (c, r), end))
        for side, value in zip(("TOP", "RIGHT", "BOTTOM", "LEFT"), cell.pad):
            cmds.append((f"{side}PADDING", (c, r), end, value))
        cmds.append(("VALIGN", (c, r), end, cell.valign.upper()))
        if len(cell.sides) == 4 and not cell.heavy:
            cmds.append(("BOX", (c, r), end, LINE, black))
        else:
            for side in cell.sides:
                at = {"top": ((c, r), (end[0], r)), "bottom": ((c, end[1]), end), "left": ((c, r), (c, end[1])),
                      "right": ((end[0], r), end)}[side]
                cmds.append((lines[side], at[0], at[1], cell.heavy.get(side, LINE), black))
    made = RLTable(data, colWidths=widths, minRowHeights=[h for h, _cells in table.rows],
                   repeatRows=table.head_rows if len(table.rows) > table.head_rows else 0,
                   splitByRow=1, splitInRow=1 if table.split else 0)
    made.setStyle(TableStyle(cmds))
    return made


# ── Word ───────────────────────────────────────────────────────────────────────

def _twips(pt: float) -> str:
    return str(int(round(pt * 20)))


def _thin(paragraph: Any) -> None:
    """Makes an empty Word paragraph take (next to) no room."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    props = paragraph.find(qn("w:pPr"))
    if props is None:
        props = OxmlElement("w:pPr")
        paragraph.insert(0, props)
    for name in ("w:spacing", "w:rPr"):
        old = props.find(qn(name))
        if old is not None:
            props.remove(old)
    spacing = OxmlElement("w:spacing")
    for key, value in (("before", "0"), ("after", "0"), ("line", "20"), ("lineRule", "exact")):
        spacing.set(qn(f"w:{key}"), value)
    mark = OxmlElement("w:rPr")
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "2")
    mark.append(size)
    props.append(spacing)
    props.append(mark)


def write_docx(container: Any, table: FormTable, width_cm: float, write_flow: Callable, page_break: bool) -> None:
    """Adds the table to a Word document or cell; `write_flow(cell, blocks, width_cm)` writes a cell's paragraphs."""
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph

    from backend.docx_layout import set_widths

    def gap(height: float, broken: bool = False):
        par = container.add_paragraph()
        fmt = par.paragraph_format
        fmt.space_before = fmt.space_after = Pt(0)
        fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        fmt.line_spacing = Pt(max(1.0, height))
        if broken:
            fmt.page_break_before = True
        return par

    if page_break:
        # The paragraph Word keeps after a table can itself begin the new page. A second one would leave it alone on a
        # blank page when the table above reaches the foot.
        body = getattr(container, "_body", None)
        last = body._element[-2] if body is not None and len(body._element) > 2 else None
        if (last is not None and last.tag == qn("w:p") and body._element[-3].tag == qn("w:tbl")
                and not last.findall(qn("w:r"))):
            fmt = Paragraph(last, body).paragraph_format
            fmt.page_break_before = True
            fmt.line_spacing = Pt(1)
        else:
            gap(1, broken=True)
    if not table.rows or not table.widths:
        return
    if len(table.rows) == 1 and len(table.rows[0][1]) == 1:
        only = table.rows[0][1][0]
        if table.rows[0][0] and not only.sides and not any(getattr(block, "runs", None) for block in only.blocks):
            height = table.rows[0][0] + table.after
            before = container._body if hasattr(container, "_body") else None
            follows_table = before is not None and len(before._element) > 2 and before._element[-3].tag == qn("w:tbl")
            gap(height - 1 if follows_table else height)          # the table above left a 1 pt paragraph behind it
            return
    built = container.add_table(rows=len(table.rows), cols=len(table.widths))
    built.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_widths(built, [width_cm * w for w in table.widths], borderless=True)

    def element(parent: Any, tag: str) -> Any:
        found = parent.find(qn(tag))
        if found is None:
            found = OxmlElement(tag)
            parent.append(found)
        return found

    def dress(tc: Any, sides: Tuple[str, ...], pad: Tuple[float, float, float, float], valign: str, heavy: Dict[str, float]) -> None:
        props = tc.get_or_add_tcPr()
        # Word reads a cell's settings only in this order: width and span, borders, shading, margins, alignment
        for name in ("w:tcBorders", "w:tcMar", "w:vAlign"):
            old = props.find(qn(name))
            if old is not None:
                props.remove(old)
        borders = OxmlElement("w:tcBorders")
        for side in ("top", "left", "bottom", "right"):
            line = OxmlElement(f"w:{side}")
            drawn = side in sides
            eighths = str(int(round(heavy.get(side, LINE) * 8)))
            for key, value in (("val", "single" if drawn else "nil"),) + ((("sz", eighths), ("space", "0"), ("color", "000000")) if drawn else ()):
                line.set(qn(f"w:{key}"), value)
            borders.append(line)
        props.append(borders)
        margins = OxmlElement("w:tcMar")
        for side, value in zip(("top", "left", "bottom", "right"), (pad[0], pad[3], pad[2], pad[1])):
            edge = OxmlElement(f"w:{side}")
            edge.set(qn("w:w"), _twips(value))
            edge.set(qn("w:type"), "dxa")
            margins.append(edge)
        props.append(margins)
        align = OxmlElement("w:vAlign")
        align.set(qn("w:val"), {"middle": "center"}.get(valign, valign))
        props.append(align)

    for r, c, cell in table.grid():
        first = built.cell(r, c)
        last = built.cell(r + cell.rowspan - 1, c + cell.colspan - 1)
        joined = first.merge(last) if (cell.colspan > 1 or cell.rowspan > 1) else first
        for paragraph in list(joined.paragraphs):
            paragraph._p.getparent().remove(paragraph._p)
        inside = width_cm * sum(table.widths[c:c + cell.colspan]) - (cell.pad[1] + cell.pad[3]) * 2.54 / 72     # a table within stays inside
        write_flow(joined, cell.blocks, max(0.3, inside))
        if not joined.paragraphs or joined._tc[-1].tag != qn("w:p"):
            tail = joined.add_paragraph()
            tail.paragraph_format.space_after = Pt(0)
            tail.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            tail.paragraph_format.line_spacing = Pt(1)
        pad = cell.pad
        first_block = next((el for el in joined._tc if el.tag in (qn("w:p"), qn("w:tbl"))), None)
        if pad[0] > 0 and first_block is not None and first_block.tag == qn("w:p"):
            # Word gives one cell's top margin to its whole row, which pushes the row's words down: space above the words instead
            lead = joined.paragraphs[0].paragraph_format
            lead.space_before = Pt(pad[0] + (lead.space_before.pt if lead.space_before else 0))
            pad = (0.0, pad[1], pad[2], pad[3])
        # every Word cell under a joined one needs the same dress
        for row in range(r, r + cell.rowspan):
            tr = built.rows[row]._tr
            at = 0
            for tc in tr.tc_lst:
                if at == c:
                    dress(tc, cell.sides, pad, cell.valign, cell.heavy)
                    break
                at += tc.grid_span

    for row in built.rows:                  # the blank line Word keeps in the lower part of a joined box must not stretch its row
        for tc in row._tr.tc_lst:
            merged = tc.tcPr.find(qn("w:vMerge")) if tc.tcPr is not None else None
            if merged is None or merged.get(qn("w:val")) == "restart":
                continue
            for blank in tc.findall(qn("w:p")):
                _thin(blank)

    for r, (height, cells) in enumerate(table.rows):
        props = built.rows[r]._tr.get_or_add_trPr()
        if not table.split:
            element(props, "w:cantSplit")
        if height:
            size = element(props, "w:trHeight")
            # Word adds a ruled line's own thickness to the row, which the printed form counts inside it
            ruled = height > 8 and any("bottom" in cell.sides for cell in cells)
            size.set(qn("w:val"), _twips(height - (LINE if ruled else 0)))
            size.set(qn("w:hRule"), "atLeast")
        if r < table.head_rows:
            element(props, "w:tblHeader")
    after = gap(table.after)
    if table.keep_next or table.keep_tail:
        after.paragraph_format.keep_with_next = True
        for row in built.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
