"""Reads what a PDF page says and where: lines, paragraphs, tables and pictures, in reading order.

Used by PDF to Word, PowerPoint, Excel and Markdown, and by AI summary and translate. Scanned pages are read with OCR.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional

from backend.docmatic.common import MAX_RENDER_PAGES, clean_xml, reader
from backend.docmatic.render import draw, installed_languages, ocr_words, opened

BULLET = re.compile(r"^\s*(?:[•●◦▪■–-]\s+|\(?(?:\d{1,3}|[a-zA-Z]|[ivxIVX]{1,5})[.)]\s+)")


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    size: float = 11
    font: str = ""
    colour: tuple = (0, 0, 0)


@dataclass
class Segment:                      # words that sit together on one line
    runs: List[Run]
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    @property
    def size(self) -> float:
        weights = Counter()
        for r in self.runs:
            weights[r.size] += len(r.text)
        return weights.most_common(1)[0][0]


@dataclass
class Line:
    segments: List[Segment]

    x0 = property(lambda s: s.segments[0].x0)
    x1 = property(lambda s: s.segments[-1].x1)
    top = property(lambda s: min(g.top for g in s.segments))
    bottom = property(lambda s: max(g.bottom for g in s.segments))
    size = property(lambda s: max(g.size for g in s.segments))
    text = property(lambda s: "\t".join(g.text for g in s.segments))


@dataclass
class Block:
    kind: str                       # "text", "table" or "picture"
    x0: float
    top: float
    x1: float
    bottom: float
    lines: List[Line] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)
    widths: List[float] = field(default_factory=list)
    image: bytes = b""
    align: str = "left"
    heading: int = 0

    @property
    def text(self) -> str:
        if self.kind == "table":
            return "\n".join("\t".join(r) for r in self.rows)
        return " ".join(line.text for line in self.lines)


@dataclass
class Page:
    width: float
    height: float
    blocks: List[Block]
    lines: List[Line]               # every line outside tables, in reading order
    scanned: bool = False


def plain_copy(path: str, name: str, folder: str) -> str:
    """A copy with upright pages whose visible corner is at 0,0, so that positions match what is seen."""
    from pypdf import PdfWriter, Transformation
    from pypdf.generic import RectangleObject

    writer = PdfWriter(clone_from=reader(path, name, limit=MAX_RENDER_PAGES))
    for page in writer.pages:
        if page.rotation % 360:
            page.transfer_rotation_to_content()
        box = page.cropbox
        left, bottom, width, height = float(box.left), float(box.bottom), float(box.width), float(box.height)
        if left or bottom:
            page.add_transformation(Transformation().translate(-left, -bottom))
        area = RectangleObject((0, 0, width, height))
        page.mediabox = area
        page.cropbox = area
        for key in ("/TrimBox", "/BleedBox", "/ArtBox"):
            if key in page:
                del page[key]
    handle, target = tempfile.mkstemp(suffix=".pdf", dir=folder)
    os.close(handle)
    with open(target, "wb") as f:
        writer.write(f)
    return target


def family(fontname: str) -> str:
    base = re.sub(r"^[A-Z]{6}\+", "", fontname or "")
    base = re.split(r"[,-]", base)[0]
    base = re.sub(r"(PSMT|PS|MT)$", "", base)
    base = re.sub(r"(Bold|Italic|Oblique|Regular)+$", "", base)
    known = {"timesnewroman": "Times New Roman", "times": "Times New Roman", "arial": "Arial", "helvetica": "Arial",
             "couriernew": "Courier New", "courier": "Courier New", "bookmanoldstyle": "Bookman Old Style",
             "trebuchet": "Trebuchet MS"}
    return known.get(base.lower(), re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base))


def _rgb(value) -> tuple:
    try:
        parts = [float(v) for v in (value if isinstance(value, (list, tuple)) else [value])]
    except (TypeError, ValueError):
        return (0, 0, 0)
    if len(parts) == 1:
        return (round(parts[0] * 255),) * 3
    if len(parts) == 3:
        return tuple(round(v * 255) for v in parts)
    if len(parts) == 4:
        c, m, y, k = parts
        return tuple(round(255 * (1 - v) * (1 - k)) for v in (c, m, y))
    return (0, 0, 0)


def lines_of(words: list) -> List[Line]:
    """Words (with x0, x1, top, bottom, run style) grouped into lines, and each line into segments."""
    rows: list = []
    for word in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        height = word["bottom"] - word["top"]
        if rows and abs(rows[-1]["bottom"] - word["bottom"]) <= 0.35 * max(height, 4):
            rows[-1]["words"].append(word)
        else:
            rows.append({"bottom": word["bottom"], "words": [word]})
    lines = []
    for row in rows:
        row["words"].sort(key=lambda w: w["x0"])
        segments: List[Segment] = []
        for w in row["words"]:
            size = w.get("size") or (w["bottom"] - w["top"])
            run = Run(clean_xml(w["text"]), w.get("bold", False), w.get("italic", False), round(size * 2) / 2,
                      w.get("font", ""), w.get("colour", (0, 0, 0)))
            last = segments[-1] if segments else None
            gap = w["x0"] - last.x1 if last else 0
            if last and gap <= max(size * 1.6, 9):
                if gap > size * 0.15:
                    run.text = " " + run.text
                last.runs.append(run)
                last.x1, last.top, last.bottom = max(last.x1, w["x1"]), min(last.top, w["top"]), max(last.bottom, w["bottom"])
            else:
                segments.append(Segment([run], w["x0"], w["x1"], w["top"], w["bottom"]))
        lines.append(Line(segments))
    return lines


def _columns(lines: List[Line], width: float) -> List[Line]:
    """A two column page is read down the left column, then down the right one."""
    segments = [g for line in lines for g in line.segments]
    if len(segments) < 16:
        return lines
    best = None
    for step in range(38, 63, 2):
        x = width * step / 100
        crossing = sum(1 for g in segments if g.x0 < x < g.x1)
        left = [g for g in segments if g.x1 <= x]
        right = [g for g in segments if g.x0 >= x]
        if (crossing <= len(segments) * 0.15 and len(left) >= 8 and len(right) >= 8
                and sum(g.x1 - g.x0 for g in left) / len(left) > width * 0.27
                and sum(g.x1 - g.x0 for g in right) / len(right) > width * 0.27):
            if best is None or crossing < best[0]:
                best = (crossing, x)
    if not best:
        return lines
    x, out, left, right = best[1], [], [], []
    for line in lines:
        if any(g.x0 < x < g.x1 for g in line.segments):
            out += left + right + [line]
            left, right = [], []
            continue
        a = [g for g in line.segments if g.x1 <= x]
        b = [g for g in line.segments if g.x0 >= x]
        if a:
            left.append(Line(a))
        if b:
            right.append(Line(b))
    return out + left + right


def _paragraphs(lines: List[Line], width: float, body: float) -> List[Block]:
    if not lines:
        return []
    left = min(l.x0 for l in lines)
    right = max(l.x1 for l in lines)
    blocks: List[Block] = []
    for line in lines:
        size = line.size
        block = blocks[-1] if blocks else None
        if block and len(line.segments) == 1 and len(block.lines[-1].segments) == 1:
            last = block.lines[-1]
            gap = line.top - last.bottom
            wrapped = last.x1 >= right - max(3.5 * size, 0.08 * (right - left))
            aligned = abs(line.x0 - last.x0) <= 3 or (len(block.lines) == 1 and -40 <= line.x0 - last.x0 <= 1)
            bold = lambda l: all(r.bold for r in l.segments[0].runs)
            if (abs(last.size - size) <= 0.6 and -size <= gap <= size * 0.9 and wrapped and aligned
                    and bold(last) == bold(line) and not BULLET.match(line.text)):
                block.lines.append(line)
                block.x0, block.x1 = min(block.x0, line.x0), max(block.x1, line.x1)
                block.bottom = max(block.bottom, line.bottom)
                continue
        blocks.append(Block("text", line.x0, line.top, line.x1, line.bottom, [line]))
    for b in blocks:
        many = len(b.lines) > 1
        if len(b.lines[0].segments) == 1:
            if abs((b.x0 + b.x1) / 2 - width / 2) < 8 and b.x0 - left > 18:
                b.align = "center"
            elif right - b.x1 < 5 and b.x0 - left > (right - left) * 0.4:
                b.align = "right"
            elif many and all(right - l.x1 < 3 for l in b.lines[:-1]):
                b.align = "justify"
        size = b.lines[0].size
        if len(b.lines) <= 2 and len(b.text) < 160 and size >= body * 1.18:
            b.heading = 1 if size >= body * 1.6 else 2 if size >= body * 1.35 else 3
    return blocks


def _text_words(page) -> list:
    words = page.extract_words(extra_attrs=["fontname", "size", "non_stroking_color"], x_tolerance=1.5,
                               keep_blank_chars=False)
    for w in words:
        name = w.get("fontname", "")
        w["bold"] = bool(re.search(r"bold|black|heavy|semib|demi", name, re.I))
        w["italic"] = bool(re.search(r"italic|oblique", name, re.I))
        w["font"] = family(name)
        w["colour"] = _rgb(w.get("non_stroking_color"))
    return words


def read(path: str, name: str, folder: str, *, pictures: bool = True, ocr="eng") -> List[Page]:
    """`path` may be turned or cropped; positions in the answer are those the person sees, from the top left.
    `ocr` is the languages to read scans in, or a function giving them, asked only when a page really is a scan."""
    import pdfplumber

    flat = plain_copy(path, name, folder)
    pages: List[Page] = []
    sizes: Counter = Counter()
    raw = []
    with pdfplumber.open(flat) as pdf, opened(flat) as drawn:
        for index, page in enumerate(pdf.pages):
            tables = []
            try:
                for table in page.find_tables():
                    cells = table.extract()
                    if len(cells) >= 1 and max((len(r) for r in cells), default=0) >= 2 and sum(bool(c) for r in cells for c in r) >= 2:
                        tables.append((table, [[clean_xml((c or "").strip()) for c in r] for r in cells]))
            except Exception:
                tables = []
            inside = lambda w: any(t.bbox[0] - 1 <= (w["x0"] + w["x1"]) / 2 <= t.bbox[2] + 1
                                   and t.bbox[1] - 1 <= (w["top"] + w["bottom"]) / 2 <= t.bbox[3] + 1 for t, _ in tables)
            words = _text_words(page)
            scanned = len("".join(w["text"] for w in words)) < 8
            if scanned and callable(ocr):
                ocr = ocr()
            if scanned and ocr and "eng" in installed_languages():
                picture = draw(drawn, index, 250, longest=4200)
                dpi = picture.width * 72 / page.width
                words = ocr_words(picture, ocr, round(dpi), folder)
                for w in words:
                    w["size"] = round(min(36, max(6, (w["bottom"] - w["top"]) * 1.05)))
                    w["bottom"] = w["bottom"]
                tables = []
            lines = lines_of([w for w in words if not inside(w)])
            for w in words:
                sizes[round((w.get("size") or 10) * 2) / 2] += len(w["text"])
            shots = []
            if pictures:
                for image in page.images:
                    box = (max(0, image["x0"]), max(0, image["top"]), min(page.width, image["x1"]), min(page.height, image["bottom"]))
                    bw, bh = box[2] - box[0], box[3] - box[1]
                    if bw < 16 or bh < 16 or bw * bh > 0.8 * page.width * page.height or scanned:
                        continue
                    shot = draw(drawn, index, 160)
                    k = shot.width / page.width
                    buffer = io.BytesIO()
                    shot.crop(tuple(round(v * k) for v in box)).save(buffer, "PNG")
                    shots.append(Block("picture", box[0], box[1], box[2], box[3], image=buffer.getvalue()))
            raw.append((page.width, page.height, lines, tables, shots, scanned))
    body = sizes.most_common(1)[0][0] if sizes else 11
    for width, height, lines, tables, shots, scanned in raw:
        ordered = _columns(lines, width)
        others = list(shots)
        for table, cells in tables:
            columns = max(len(r) for r in cells)
            first = next((r for r in table.rows if len(r.cells) == columns and all(r.cells)), None)
            widths = [c[2] - c[0] for c in first.cells] if first else [(table.bbox[2] - table.bbox[0]) / columns] * columns
            others.append(Block("table", *table.bbox, rows=[r + [""] * (columns - len(r)) for r in cells], widths=widths))
        others.sort(key=lambda b: b.top)
        blocks: List[Block] = []
        pending: List[Line] = []
        queue = list(others)
        for line in ordered:
            while queue and queue[0].top <= line.top:
                blocks += _paragraphs(pending, width, body)
                pending = []
                blocks.append(queue.pop(0))
            pending.append(line)
        blocks += _paragraphs(pending, width, body) + queue
        pages.append(Page(width, height, blocks, ordered, scanned))
    os.unlink(flat)
    return pages
