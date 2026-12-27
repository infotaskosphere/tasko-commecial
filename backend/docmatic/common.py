"""What every DocMatic tool shares: messages for the person, file names, page ranges, opening PDFs, fonts."""
from __future__ import annotations

import io
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

MAX_PAGES = 500          # of one PDF, for any tool
MAX_RENDER_PAGES = 200   # for tools that draw every page
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
WORD_TYPES = {".doc", ".docx"}


class Problem(Exception):
    """Something the person can put right. The text is shown to them as it is."""


def ext(name: str) -> str:
    return os.path.splitext(name or "")[1].lower()


def stem(name: str) -> str:
    """The uploaded file's name without its last extension, safe to use as a file name. Any language is kept."""
    base = os.path.basename(str(name or "").replace("\\", "/"))
    base = os.path.splitext(base)[0] if ext(base) in KNOWN_TYPES else base
    base = "".join(c for c in unicodedata.normalize("NFC", base) if unicodedata.category(c)[0] != "C")
    base = re.sub(r'[<>:"/\\|?*]+', " ", base)
    base = re.sub(r"\s+", " ", base).strip(" .")
    while len(base.encode("utf-8")) > 180:
        base = base[:-1]
    return base or "document"


KNOWN_TYPES = IMAGE_TYPES | WORD_TYPES | {".pdf", ".ppt", ".pptx", ".xls", ".xlsx", ".html", ".htm", ".md", ".zip", ".txt"}


class Outputs:
    """The files a tool makes, each named like its upload; two with the same name get (2), (3)."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.files: List[Dict[str, str]] = []
        self.notes: List[str] = []
        self.text = ""
        self._taken: set = set()

    def path(self, name: str, extension: str, suffix: str = "") -> Path:
        base = stem(name) + suffix
        shown, n = f"{base}.{extension}", 1
        while shown.lower() in self._taken:
            n += 1
            shown = f"{base} ({n}).{extension}"
        self._taken.add(shown.lower())
        target = self.folder / f"{len(self.files):04d}.{extension}"
        self.files.append({"path": str(target), "name": shown})
        return target

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)


def parse_pages(text: str, total: int, *, empty_means_all: bool = False) -> List[int]:
    """"2, 5-7" → [1, 4, 5, 6] (from 0), in the order written. "7-5" counts downwards, "5-" runs to the end."""
    text = str(text or "").strip().lower()
    if not text or text == "all":
        if empty_means_all or text == "all":
            return list(range(total))
        raise Problem("Type the page numbers, for example 2, 5-7.")
    out: List[int] = []
    for part in re.split(r"[,;]", text):
        part = part.strip()
        if not part:
            continue
        found = re.fullmatch(r"(\d+)\s*(?:(-|–|to)\s*(\d+|end)?)?", part)
        if not found:
            raise Problem(f"“{part}” is not a page number. Write pages like 2, 5-7.")
        first = int(found.group(1))
        last = first if not found.group(2) else total if found.group(3) in (None, "end") else int(found.group(3))
        for number in (first, last):
            if not 1 <= number <= total:
                raise Problem(f"Page {number} is not there: the document has {total} page{'s' if total != 1 else ''}.")
        step = 1 if last >= first else -1
        out.extend(range(first - 1, last - 1 + step, step))
    if not out:
        raise Problem("Type the page numbers, for example 2, 5-7.")
    return out


def check_pdf(path: str, name: str) -> None:
    with open(path, "rb") as f:
        head = f.read(1024)
    if b"%PDF-" not in head:
        raise Problem(f"{name} is not a PDF file.")


def reader(path: str, name: str, password: str = "", limit: int = MAX_PAGES):
    """A pypdf reader that has opened the file, or a plain message saying why it could not."""
    from pypdf import PdfReader

    check_pdf(path, name)
    try:
        doc = PdfReader(path)
        if doc.is_encrypted and not doc.decrypt(password or ""):
            raise Problem(f"{name} is password protected. Open it with Unlock PDF first.")
        total = len(doc.pages)
    except Problem:
        raise
    except Exception as e:
        raise Problem(f"{name} could not be read. It may be damaged: try Repair PDF first.") from e
    if not total:
        raise Problem(f"{name} has no pages.")
    if total > limit:
        raise Problem(f"{name} has {total} pages. This tool takes at most {limit} at a time: split it first.")
    return doc


def writer_from(path: str, name: str, limit: int = MAX_PAGES):
    """A pypdf writer holding a whole copy of the file (bookmarks, links and form fields included)."""
    from pypdf import PdfWriter

    return PdfWriter(clone_from=reader(path, name, limit=limit))


def write(writer, target) -> None:
    with open(target, "wb") as f:
        writer.write(f)


def upright(page):
    """Bake a page's turn into its content, so that "left" and "top" mean what the person sees.
    Returns (left, bottom, width, height) of the visible part, in points."""
    if page.rotation % 360:
        page.transfer_rotation_to_content()
    box = page.cropbox
    return float(box.left), float(box.bottom), float(box.width), float(box.height)


def stamp(page, overlay_bytes: bytes, *, under: bool = False) -> None:
    """Lay a one page PDF, the size of the visible part, over (or under) the page."""
    from pypdf import PdfReader, Transformation

    left, bottom, _, _ = upright(page)
    layer = PdfReader(io.BytesIO(overlay_bytes)).pages[0]
    page.merge_transformed_page(layer, Transformation().translate(left, bottom), over=not under)


# ── Fonts ────────────────────────────────────────────────────────────────────

_FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts")


@lru_cache(maxsize=None)
def font_file(*names: str) -> Optional[str]:
    for name in names:
        for folder in _FONT_DIRS:
            for found in Path(folder).rglob(name):
                return str(found)
    return None


def pdf_canvas(width: float, height: float):
    """A blank page of this size (points, measured from the top left) that writes any of the Indian languages."""
    from fpdf import FPDF

    pdf = FPDF(unit="pt", format=(width, height))
    pdf.set_auto_page_break(False)
    pdf.set_margins(0, 0, 0)
    pdf.c_margin = 0
    regular = font_file("NotoSans-Regular.ttf", "DejaVuSans.ttf")
    if not regular:
        raise Problem("The server has no fonts to write with.")
    bold = font_file("NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf") or regular
    pdf.add_font("body", "", regular)
    pdf.add_font("body", "B", bold)
    others = []
    for family, script in (("deva", "Devanagari"), ("gujr", "Gujarati"), ("beng", "Bengali"), ("taml", "Tamil"),
                           ("telu", "Telugu"), ("knda", "Kannada"), ("mlym", "Malayalam"), ("guru", "Gurmukhi")):
        normal = font_file(f"NotoSans{script}-Regular.ttf")
        if normal:
            pdf.add_font(family, "", normal)
            pdf.add_font(family, "B", font_file(f"NotoSans{script}-Bold.ttf") or normal)
            others.append(family)
    symbols = font_file("DejaVuSans.ttf")
    if symbols:
        pdf.add_font("sym", "", symbols)
        pdf.add_font("sym", "B", font_file("DejaVuSans-Bold.ttf") or symbols)
        others.append("sym")
    if others:
        pdf.set_fallback_fonts(others, exact_match=False)
    pdf.set_text_shaping(True)
    pdf.set_font("body", "", 12)
    pdf.add_page()
    return pdf


_SCRIPTS = ((0x0900, 0x097F, "deva"), (0x0980, 0x09FF, "beng"), (0x0A00, 0x0A7F, "guru"), (0x0A80, 0x0AFF, "gujr"),
            (0x0B80, 0x0BFF, "taml"), (0x0C00, 0x0C7F, "telu"), (0x0C80, 0x0CFF, "knda"), (0x0D00, 0x0D7F, "mlym"),
            (0x2190, 0x2BFF, "sym"))


def script_runs(pdf, text: str) -> list:
    """The text cut where the script changes: [(font family, piece)]. Each piece is written with a font that has it."""
    runs: list = []
    for char in text:
        code = ord(char)
        family = next((name for low, high, name in _SCRIPTS if low <= code <= high), "body")
        if code in (0x200C, 0x200D) and runs:
            family = runs[-1][0]
        if family != "body" and family not in pdf.fonts:
            family = "body"
        if runs and runs[-1][0] == family:
            runs[-1][1] += char
        else:
            runs.append([family, char])
    return [(f, piece) for f, piece in runs]


def text_width(pdf, text: str) -> float:
    family, style, size = pdf.font_family, pdf.font_style, pdf.font_size_pt
    width = 0.0
    for name, piece in script_runs(pdf, text):
        pdf.set_font(name, style, size)
        width += pdf.get_string_width(piece)
    pdf.set_font(family, style, size)
    return width


def put_text(pdf, x: float, baseline: float, text: str) -> None:
    """Write one line starting at x. (fpdf's own fallback fonts do not apply to `text`, so scripts are set here.)"""
    family, style, size = pdf.font_family, pdf.font_style, pdf.font_size_pt
    for name, piece in script_runs(pdf, text):
        pdf.set_font(name, style, size)
        pdf.text(x, baseline, piece)
        x += pdf.get_string_width(piece)
    pdf.set_font(family, style, size)


def colour(value: str, fallback=(0, 0, 0)):
    found = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(value or "").strip())
    return tuple(int(found.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if found else fallback


def number(value, fallback: float, low: float, high: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return fallback
    return min(high, max(low, n)) if n == n else fallback


def choice(value, allowed: Sequence[str], fallback: Optional[str] = None) -> str:
    value = str(value or "")
    return value if value in allowed else (fallback if fallback is not None else allowed[0])


def clean_xml(text: str) -> str:
    """Word and Excel refuse control characters, which scanned or odd PDFs sometimes carry."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text or "")


def total_size(paths: Iterable[str]) -> int:
    return sum(os.path.getsize(p) for p in paths)
