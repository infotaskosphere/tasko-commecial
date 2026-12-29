"""Reads the year's papers for ROC annual filing: certificate of incorporation, audit report, financial statements.

Pages with a text layer are read directly. Scanned pages go through Tesseract on this server (no outside service),
which also says how sure it is of every word. Every value found carries that score, its page and its place on the
page, so that anything doubtful can be shown to a person instead of being filled in quietly.
No web or database code here: the same functions can run inside the desktop software.
"""
from __future__ import annotations

import difflib
import io
import logging
import re
from collections import Counter
import subprocess
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend import ocr_backup
from backend import pdf_text
from backend.roc_reader_learn import label_key

logger = logging.getLogger(__name__)

MAX_PAGES = 60
DPI = 200
BIG_PAGE = 1300                # points: longer than A3 paper, so the page size says nothing about the print
A4_PIXELS = 2339               # the long side of an A4 sheet at DPI
SURE = 80                      # a word Tesseract scores below this is put to the person
CROOKED = 0.75                 # degrees: from here a row's figure drifts a whole line from its name


@dataclass
class Word:
    text: str
    conf: float
    box: Tuple[int, int, int, int]          # left, top, right, bottom in the page picture (points x DPI / 72)


@dataclass
class Line:
    page: int
    words: List[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    def conf_of(self, fragment: str) -> float:
        """How sure the reader is of the words that make up `fragment`."""
        flat, spans = "", []
        for w in self.words:
            start = len(flat)
            flat += re.sub(r"\s", "", w.text)
            spans.append((start, len(flat), w.conf))
        want = re.sub(r"\s", "", fragment)
        at = flat.find(want)
        if at < 0:
            return min((w.conf for w in self.words), default=0)
        return min((c for s, e, c in spans if s < at + len(want) and e > at), default=0)

    @property
    def box(self) -> Tuple[int, int, int, int]:
        return (min(w.box[0] for w in self.words), min(w.box[1] for w in self.words),
                max(w.box[2] for w in self.words), max(w.box[3] for w in self.words))


@dataclass
class Page:
    number: int
    lines: List[Line]
    scanned: bool
    turned: int = 0              # degrees the page was turned to read it
    size: int = 0                # long side of the page picture in pixels, where it is not rendered at DPI
    alts: List[List[Line]] = field(default_factory=list)       # other readings of a statement page

    @property
    def text(self) -> str:
        return "\n".join(x.text for x in self.lines)


@dataclass
class Found:
    value: Any
    conf: float = 100.0
    page: int = 0
    box: Optional[Tuple[int, int, int, int]] = None
    note: str = ""

    @classmethod
    def at(cls, value: Any, line: Line, fragment: str = "", note: str = "") -> "Found":
        return cls(value, line.conf_of(fragment or str(value)), line.page, line.box, note)


# ── pages ──────────────────────────────────────────────────────────────────────

def picture_size(sheet) -> int:
    """The long side in pixels to draw a page at, or 0 for plain DPI. Many phone scanners and PDF compressors make
    pages metres wide (one point for every pixel of the scan). Drawn at DPI those come out about three times too big:
    the letters are then so large that taking away the table lines takes the letters with them."""
    return A4_PIXELS if max(sheet.width, sheet.height) > BIG_PAGE else 0


def render_page(raw: bytes, number: int, turned: int = 0, size: int = 0):
    """One page as a greyscale picture, turned the same way it was read."""
    from pdf2image import convert_from_bytes
    image = convert_from_bytes(raw, dpi=DPI, size=size or None, first_page=number, last_page=number, grayscale=True,
                               thread_count=1)[0]
    return image.rotate(-turned, expand=True) if turned else image


def _orientation(image) -> int:
    """Degrees to turn the picture clockwise so that the text stands upright."""
    try:
        import pytesseract
        info = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT, timeout=60)
        return int(info.get("rotate") or 0) if float(info.get("orientation_conf") or 0) >= 2 else 0
    except Exception:
        return 0                 # a page with too little text has no orientation


def _evened(image):
    """The page with its lighting evened out, so that paper is white everywhere. A phone photo has shadows and grey
    corners; taken as they are, a shaded stretch of paper looks like one large ink mark, the table-line remover wipes
    it out with the figures on it, and the whole statement reads blank."""
    import numpy as np
    from PIL import Image, ImageFilter

    width, height = image.size
    # the paper's own brightness: the lightest thing near every spot, so letters and thin rules drop out of it
    small = image.resize((max(1, width // 8), max(1, height // 8)), Image.BILINEAR)
    small = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(4))
    paper = np.asarray(small.resize((width, height), Image.BILINEAR), dtype=np.float32)
    page = np.asarray(image, dtype=np.float32)
    return Image.fromarray(np.clip(page * 255.0 / np.maximum(paper, 64.0), 0, 255).astype(np.uint8))


def _without_rules(image):
    """The page without its table lines, which otherwise swallow the figures beside them."""
    import numpy as np
    from PIL import Image

    dark = np.asarray(image) < 170

    def long_runs(mask, length):
        """True where a pixel is part of an unbroken horizontal run of at least `length`."""
        total = np.zeros((mask.shape[0], mask.shape[1] + 1), dtype=np.int16)
        np.cumsum(mask, axis=1, dtype=np.int16, out=total[:, 1:])
        starts = (total[:, length:] - total[:, :-length]) == length
        marks = np.zeros((mask.shape[0], mask.shape[1] + 1), dtype=np.int16)
        marks[:, :starts.shape[1]] += starts
        marks[:, length:length + starts.shape[1]] -= starts
        return np.cumsum(marks, axis=1, dtype=np.int16)[:, :mask.shape[1]] > 0

    rules = long_runs(dark, DPI // 4) | long_runs(dark.T, DPI // 8 * 2).T
    grown = rules.copy()                       # one pixel more on every side, to take the soft edge too
    grown[1:] |= rules[:-1]
    grown[:-1] |= rules[1:]
    grown[:, 1:] |= rules[:, :-1]
    grown[:, :-1] |= rules[:, 1:]
    page = np.array(image)
    page[grown] = 255
    return Image.fromarray(page)


def _ocr_lines(image, number: int, evened: bool = True) -> List[Line]:
    import pytesseract
    data = pytesseract.image_to_data(_without_rules(_evened(image) if evened else image), config="--psm 6", output_type=pytesseract.Output.DICT, timeout=120)
    lines: Dict[tuple, List[Word]] = {}
    for i, raw_text in enumerate(data["text"]):
        text = (raw_text or "").strip()
        if not text:
            continue
        left, top = data["left"][i], data["top"][i]
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(
            Word(text, float(data["conf"][i]), (left, top, left + data["width"][i], top + data["height"][i])))
    return [Line(number, words) for words in lines.values()]


def _backed_up(image, number: int, lines: List[Line]) -> List[Line]:
    """A page Tesseract made little or nothing of, read by the backup reader when that makes out more."""
    ours = " ".join(x.text for x in lines)
    if not ocr_backup.weak(ours):
        return lines
    spare = ocr_backup.read([image])[0]
    if ocr_backup.words_in(ocr_backup.as_text(spare)) <= ocr_backup.words_in(ours):
        return lines
    return [Line(number, [Word(w[0], 80.0, tuple(w[1:])) for w in line["words"]]) for line in spare if line["words"]]


def _text_lines(pdf_page, number: int, size: int = 0, words: Optional[List[dict]] = None) -> List[Line]:
    scale = size / max(pdf_page.width, pdf_page.height) if size else DPI / 72
    rows: List[List[dict]] = []
    for w in sorted(words or pdf_page.extract_words(keep_blank_chars=False), key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0]["top"] - w["top"]) <= 3:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [Line(number, [Word(w["text"], 100.0, (int(w["x0"] * scale), int(w["top"] * scale),
                                                 int(w["x1"] * scale), int(w["bottom"] * scale)))
                          for w in sorted(row, key=lambda w: w["x0"])]) for row in rows]


def _skew(image) -> float:
    """Degrees to turn a slightly crooked page so that its lines lie level."""
    import numpy as np
    from PIL import Image

    small = _evened(image).resize((max(1, image.width // 3), max(1, image.height // 3)))
    ink = Image.fromarray(((np.asarray(small) < 150) * 255).astype(np.uint8))
    sharpness = lambda angle: float(np.square(np.asarray(ink.rotate(angle, resample=Image.NEAREST), dtype=np.float64).sum(axis=1)).sum())
    return max((float(a) for a in np.arange(-5, 5.01, 0.25)), key=sharpness)


def _closer_reading(raw: bytes, page: Page) -> List[Line]:
    """The page drawn half as large again, with its boxes brought back to the usual scale."""
    from pdf2image import convert_from_bytes
    size = int(page.size * 1.5) if page.size else None
    image = convert_from_bytes(raw, dpi=DPI * 3 // 2, size=size, first_page=page.number, last_page=page.number,
                               grayscale=True, thread_count=1)[0]
    if page.turned:
        image = image.rotate(-page.turned, expand=True)
    return [Line(x.page, [Word(w.text, w.conf, tuple(int(v / 1.5) for v in w.box)) for w in x.words])
            for x in _ocr_lines(image, page.number)]


def _straight(raw: bytes, page: Page) -> tuple:
    """(the page as drawn, the same turned about its middle until its lines lie level, degrees it was turned). The
    page does not grow, so the boxes stay where they were."""
    from PIL import Image
    image = render_page(raw, page.number, page.turned, page.size)
    angle = _skew(image)
    return image, image.rotate(angle, resample=Image.BICUBIC, fillcolor=255) if angle else image, angle


def _spare_readings(pages: List[Page], images: list) -> List[List[Line]]:
    """These pages as the backup reader sees them, in one run of it; an empty list for one it cannot read."""
    if not pages:
        return []
    return [[Line(p.number, [Word(w[0], 75.0, tuple(w[1:])) for w in line["words"]])
             for line in _level_with(got) if line["words"]] for p, got in zip(pages, ocr_backup.read(images))]


def _level_with(lines: List[dict]) -> List[dict]:
    """The backup reader gives a table cell by cell: cells level with each other are one line, left to right."""
    rows: List[list] = []
    for line in sorted(lines, key=lambda x: x["box"][1] + x["box"][3]):
        _, top, _, bottom = line["box"]
        middle = (top + bottom) / 2
        if rows and abs(rows[-1][0] - middle) < (bottom - top) * 0.5:
            rows[-1][1].extend(line["words"])
        else:
            rows.append([middle, list(line["words"]), line["box"]])
    return [{"box": box, "words": sorted(words, key=lambda w: w[1])} for _, words, box in rows]


def _other_readings(raw: bytes, page: Page, image, straight, angle: float) -> List[List[Line]]:
    """The same page read in other ways: each slips in different places, and the statement's arithmetic then chooses."""
    found = [_closer_reading(raw, page)]
    if angle:
        found.append(_ocr_lines(straight, page.number))
    found.append(_ocr_lines(image, page.number, evened=False))
    return found


def _read_statements_again(raw: bytes, pages: List[Page], say: Callable[[int], None], expected: bool) -> None:
    """A balance sheet or profit and loss account read from a scan is read more than once. When one of them cannot
    even be found in the file that should hold it, every scanned page gets a closer look first."""
    where = statement_pages(pages)
    if expected and not (where["bs"] and where["pl"]):
        for page in pages:
            if page.scanned and page.lines:
                say(page.number)
                closer = _closer_reading(raw, page)
                trial = statement_pages([Page(page.number, closer, True)])
                if trial["bs"] or trial["pl"]:
                    page.lines, page.alts = closer, [page.lines]
        where = statement_pages(pages)
    if expected and not (where["bs"] and where["pl"]):          # still not found: ask the backup reader, a few at a time
        likely = [p for p in pages if p.scanned and re.search(r"balance|profit|loss|expense|revenue|particulars", p.text, re.I)]
        for start in range(0, min(len(likely), 12), 4):
            some = likely[start:start + 4]
            for page, lines in zip(some, _spare_readings(some, [_straight(raw, p)[1] for p in some])):
                say(page.number)
                trial = statement_pages([Page(page.number, lines, True)])
                if (trial["bs"] and not where["bs"]) or (trial["pl"] and not where["pl"]):
                    page.lines, page.alts = lines, [page.lines] + page.alts
            where = statement_pages(pages)
            if where["bs"] and where["pl"]:
                break
    found = [p for p in where["bs"] + where["pl"] if p.scanned]
    drawn = [_straight(raw, p) for p in found]
    for page, picture, spare in zip(found, drawn, _spare_readings(found, [x[1] for x in drawn])):
        say(page.number)
        others = _other_readings(raw, page, *picture)
        if spare and spare != page.lines:
            others.append(spare)
        if abs(picture[2]) >= CROOKED:          # rows run into each other on a crooked page: lead with the level one
            page.lines, page.alts = others[1], [page.lines] + page.alts + others[:1] + others[2:]
        else:
            page.alts = page.alts + others


def read_pdf(raw: bytes, progress: Optional[Callable[[int, int], None]] = None,
             again: Optional[Callable[[int], None]] = None, statements: bool = False) -> List[Page]:
    """`statements`: this file should hold the balance sheet and profit and loss account, so look harder for them."""
    import pdfplumber
    pages: List[Page] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        total = min(len(pdf.pages), MAX_PAGES)
        for index in range(total):
            number = index + 1
            sheet = pdf.pages[index]
            size = picture_size(sheet)
            text = sheet.extract_text() or ""
            if len(re.sub(r"\s+", "", text)) >= 80:
                # a text layer with its words cut apart is taken from the second reading instead
                again_read = pdf_text.repaired(raw, [text], numbers=[number])[0] != text
                words = pdf_text.word_boxes(raw, number) if again_read else None
                pages.append(Page(number, _text_lines(sheet, number, size, words), scanned=False, size=size))
            else:
                try:
                    image = render_page(raw, number, size=size)
                    turned = _orientation(image)
                    if turned:
                        image = image.rotate(-turned, expand=True)
                    pages.append(Page(number, _backed_up(image, number, _ocr_lines(image, number)), scanned=True,
                                      turned=turned, size=size))
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    logger.warning("roc reader: page %s could not be read: %s", number, exc)
                    pages.append(Page(number, [], scanned=True))
            sheet.close()                # or every page's content stays in memory until the end
            if progress:
                progress(number, total)
    try:
        _read_statements_again(raw, pages, again or (lambda number: None), statements)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:      # the first reading still stands
        logger.warning("roc reader: the statements could not be read again: %s", exc)
    return pages


# ── small parsers ──────────────────────────────────────────────────────────────

CIN_RE = re.compile(r"\b[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
TAN_RE = re.compile(r"\b[A-Z]{4}\d{5}[A-Z]\b")
UDIN_RE = re.compile(r"UDIN\s*(?:No\.?)?\s*[:\-]?\s*((?:\d ?){7}\d(?: ?[A-Z0-9]){10})(?![A-Z0-9])", re.I)   # a scan may space it out
FRN_RE = re.compile(r"(?:FRN|F\.R\.N\.?|Firm(?:'s)?\s*Reg(?:istration|n)?\.?\s*(?:No\.?|Number))\s*[:\-.]?\s*(\d{6,7}\s?[A-Z])\b", re.I)
MEM_RE = re.compile(r"(?:MRN|M\.\s?N\.|M\.?\s?No\.?|Mem(?:bership)?\.?\s*(?:No\.?|Number))\s*[:\-.]?\s*(\d{6})\b", re.I)
DIN_RE = re.compile(r"\bD(?:IN|in)\s*(?:No\.?)?\s*[:\-.]?\s*(\d{8})\b")
DATE_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")

_ORDINALS = {w: i for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
    "fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1)}
_ORDINALS.update({f"twenty {w}": 20 + i for w, i in list(_ORDINALS.items())[:9]})
_ORDINALS.update({"thirtieth": 30, "thirty first": 31})
_MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
_NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_NUMBERS.update({w: 20 + 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})


def words_date(day: str, month: str, year: str) -> Optional[str]:
    """('SEVENTH', 'APRIL', 'TWO THOUSAND TWENTY THREE') -> '07/04/2023'"""
    d = _ORDINALS.get(re.sub(r"[\s\-]+", " ", day.lower()).strip())
    m = _MONTHS.get(month.lower())
    total, chunk = 0, 0
    for word in re.findall(r"[a-z]+", year.lower()):
        if word == "thousand":
            total, chunk = total + (chunk or 1) * 1000, 0
        elif word == "hundred":
            chunk = (chunk or 1) * 100
        elif word != "and":
            if word not in _NUMBERS:
                return None
            chunk += _NUMBERS[word]
    try:
        return date(total + chunk, m, d).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return None


_MONTH_WORD = "|".join(_MONTHS)
# a scan makes "nd" of "02nd" into all sorts of marks (02°¢, 02"4)
_PLACE_AND_DATE = re.compile(r"\b([A-Z][A-Za-z]{2,})\s*[,:]\s*(\d{1,2})(?:st|nd|rd|th|[\"'”’°º*¢]\S{0,2})?[\s,.-]*"
                             r"(" + _MONTH_WORD + r")[\s,.-]*(20\d\d)\b", re.I)


_ORDINAL_MARK = r"(?:st|nd|rd|th|[\"'”’°º*¢]\S{0,2})?"
# a signature's "Date" opens its line or has a colon; "Notification … dated June 13, 2017" in the text is neither
_DATED = re.compile(r"(?:^\W{0,4}(?-i:Dated?|DATED?)\b\s*[:\-]?|\bDated?\s*:)\s*(?:(\d{1,2})" + _ORDINAL_MARK + r"[\s,.-]*(" + _MONTH_WORD + r")|("
                    + _MONTH_WORD + r")[\s,.-]*(\d{1,2})" + _ORDINAL_MARK + r")[\s,.-]*(20\d\d)\b", re.I)
_NOT_A_PLACE = {"date", "dated", "day", "the", "ended", "from", "since", "until", "till", "before", "after", "for", "was", "and"}


def words_day(day: str, month: str, year: str) -> Optional[str]:
    """("02", "September", "2026") -> "02/09/2026"."""
    try:
        return date(int(year), _MONTHS[month.lower()], int(day)).strftime("%d/%m/%Y")
    except (KeyError, ValueError):
        return None


def slash_date(text: str) -> Optional[str]:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1])).strftime("%d/%m/%Y")
    except ValueError:
        return None


def _columns(line: Line) -> List[Line]:
    """A line split where there is a wide gap, so that side-by-side blocks are read apart."""
    parts: List[List[Word]] = []
    for w in line.words:
        if parts and w.box[0] - parts[-1][-1].box[2] <= DPI // 4:
            parts[-1].append(w)
        else:
            parts.append([w])
    return [Line(line.page, words) for words in parts]


def _all_lines(pages: List[Page]) -> List[Line]:
    return [line for page in pages for line in page.lines]


def _squash_cin(text: str) -> str:
    """OCR often leaves a gap inside a long code: 'U43900GJ2023PTC1 43287'."""
    return re.sub(r"\b([UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3})\s*(\d{0,6})\s+(\d{1,6})\b",
                  lambda m: m[1] + m[2] + m[3] if len(m[2] + m[3]) == 6 else m[0],
                  # a table rule beside the state code read as a letter: "GIJ2022" is "GJ2022"
                  re.sub(r"\b([UL]\d{5})([A-Z])[I1|l]([A-Z])(?=\d{4}[A-Z]{3}\d{6}\b)", r"\1\2\3", text))


def _most_common(found: List[Found], code: bool = False, same: Callable[[Any], Any] = str) -> Optional[Found]:
    """The reading seen most often; among equals, the surest. A `code` (CIN, FRN ...) read the same way twice is
    taken as certain, and a faint, different reading of it (a rubber stamp over the print) is then not reported."""
    if not found:
        return None
    keys = [same(f.value) for f in found]
    best = max(found, key=lambda f: (keys.count(same(f.value)), f.conf, len(str(f.value))))
    twice = code and keys.count(same(best.value)) > 1
    if twice:
        best.conf = max(best.conf, SURE)
    def stray(f: Found) -> bool:          # one letter off a code that is printed far more often: a stamp misread
        a, b = str(same(f.value)), str(same(best.value))
        return (code and len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1
                and keys.count(same(best.value)) >= 3 * keys.count(same(f.value)))

    others = sorted({str(f.value) for f in found
                     if same(f.value) != same(best.value) and (not twice or f.conf >= SURE) and not stray(f)})
    if others:
        best.note = f"Also printed as {', '.join(others[:3])}"
    return best


def _scan(pages: List[Page], pattern: re.Pattern, clean: Callable[[str], str] = lambda s: s,
          prepare: Callable[[str], str] = lambda s: s) -> List[Found]:
    out = []
    for line in _all_lines(pages):
        for m in pattern.finditer(prepare(line.text)):
            value = m[1] if m.groups() else m[0]
            out.append(Found.at(clean(value), line, value))
    return out


# ── certificate of incorporation ──────────────────────────────────────────────

def parse_certificate(pages: List[Page]) -> Dict[str, Found]:
    out: Dict[str, Found] = {}
    lines = _all_lines(pages)
    whole = re.sub(r"\s+", " ", " ".join(x.text for x in lines))

    def line_with(fragment: str) -> Optional[Line]:
        first = fragment.split()[0] if fragment.split() else ""
        return next((x for x in lines if first and first in x.text), None)

    def put(key: str, value: str, fragment: str = ""):
        line = line_with(fragment or value)
        out[key] = Found.at(value, line, fragment or value) if line else Found(value, 0)

    m = re.search(r"certify that\s+(.+?)\s+(?:is|was)\s+(?:this day\s+)?incorporated", whole, re.I)
    if m:
        put("company_name", m[1].strip(" ,.").upper(), m[1])
    m = re.search(r"incorporated on this\s+([A-Za-z\- ]+?)\s+day of\s+([A-Za-z]+),?\s+([A-Za-z\- ]+?)\s+under", whole, re.I)
    value = words_date(m[1], m[2], m[3]) if m else None
    if value:
        put("date_of_incorporation", value, m[1])
    for key, pattern, label in (("cin", CIN_RE, ""), ("pan", PAN_RE, "Permanent Account"),
                                ("tan", TAN_RE, "Tax Deduction")):
        hay = whole[whole.find(label):] if label and label in whole else whole
        m = pattern.search(_squash_cin(hay))
        if m:
            put(key, m[0])
    m = re.search(r"Mailing Address as per record.*?office\s*:\s*(.+?)(?:\*\s*as issued|$)", whole, re.I)
    if m:
        address = m[1]
        name = out.get("company_name")
        if name:
            address = re.sub(re.escape(name.value), "", address, flags=re.I)
        put("registered_office_address", re.sub(r"\s*,[\s,]*", ", ", address).strip(" ,"), address)
    return out


# ── who signed ────────────────────────────────────────────────────────────────

_NOT_A_NAME = re.compile(r"^(?:cin|no|board|directors|behalf|director|managing|whole|time|proprietor|partner|chartered|accountants?|for|place|date|udin|din|dun|"
                         r"mno|frn|foundation|private|limited|ltd|company|secretary|sd|and|the)$", re.I)


def _usual_spelling(name: str, whole: str) -> str:
    """"ACME BIO SCIENCE" on one page and "ACME BIOSCIENCE" on the others: the way the report mostly writes it."""
    name = re.sub(r"\s+", " ", name).strip().upper()
    letters = re.sub(r"[^A-Z0-9]", "", name)
    pattern = r"(?<![A-Z0-9])" + r"[ \t]*".join(re.escape(c) for c in letters) + r"(?![A-Z0-9])"
    written = [re.sub(r"\s+", " ", m).strip() for m in re.findall(pattern, whole.upper())]
    if not written:
        return name
    best = max(sorted(set(written)), key=written.count)
    return best if written.count(best) > written.count(name) else name


def _company_name(pages: List[Page]) -> Optional[Found]:
    """The name printed over the balance sheet and profit and loss, or before '("the Company")' in the notes."""
    seen: List[Found] = []
    for page in pages:
        top = page.lines[:8]
        at = next((i for i, x in enumerate(top) if re.search(
            r"balance\s*sheet|statement\s*of\s*profit|profit\s*(?:and|&)\s*loss", x.text, re.I)), None)
        if at is None:
            continue
        for line in top[:at]:
            text = re.sub(r"^[^A-Za-z]+|[^A-Za-z.)]+$", "", line.text)
            if (len(text.split()) >= 2 and text == text.upper() and not re.search(r"\d|:", text)
                    and not re.search(r"\b(?:CIN|NOTES?|SCHEDULE|REPORT|OFFICE|STATEMENT)\b", text)):
                seen.append(Found.at(text, line, text.split()[0]))
                break
    for line in _all_lines(pages):
        m = re.search(r"^\W*(?:\d+\s*)?([A-Z][A-Za-z0-9&.' \-]{2,80}?)\s*\(\s*[^)A-Za-z]{0,3}\s*the\s+company\s*[^)A-Za-z]{0,3}\)",
                      line.text, re.I)
        if m:
            seen.append(Found.at(m[1].strip().upper(), line, m[1].split()[0]))
    best = _most_common(seen, code=True, same=lambda v: re.sub(r"[^A-Z0-9]", "", v.upper()))
    if best:
        best.note = ""                      # one of them misread is no reason to ask
    return best


def _signature_names(pages: List[Page]) -> Dict[str, str]:
    """DIN -> the name printed over "(Director)" in the same column of a signature block."""
    found: Dict[str, List[str]] = {}
    centre = lambda w: (w.box[0] + w.box[2]) / 2
    for page in pages:
        lines = sorted(page.lines, key=lambda x: x.box[1])
        for i, line in enumerate(lines):
            dins = [(m[0], centre(w)) for w in line.words for m in [re.search(r"(?<!\d)\d{8}(?!\d)", w.text)] if m]
            if not dins or not re.search(r"\bD\W?[IU]\W?N\b", line.text, re.I):
                continue
            spread = [abs(a - b) for _, a in dins for _, b in dins if a != b]
            half = min(spread) / 2 if spread else DPI
            for din, x in dins:
                column = lambda row: [w for w in row.words if abs(centre(w) - x) <= half]
                above = [row for row in lines[:i] if line.box[1] - row.box[1] <= DPI * 2]
                titled = [k for k, row in enumerate(above) if any(re.search(r"director", w.text, re.I) for w in column(row))]
                if titled:
                    above = above[:titled[-1]]
                parts: List[List[str]] = []
                for row in reversed(above):
                    words = column(row)
                    if any(re.fullmatch(r"(?i)for|foundation|limited|accountants", w.text.strip(".,")) for w in words):
                        break
                    if any(w.text.strip(".,") in ("the", "on", "of", "and", "in", "by", "as", "to") for w in words):
                        break                # a sentence printed above the signature, not part of the name
                    good = [w.text.strip(".,|") for w in words if w.conf >= 30 and re.fullmatch(r"[A-Z][A-Za-z]+\.?", w.text.strip(",|"))]
                    good = [t for t in good if len(t) > 1 and not _NOT_A_NAME.match(t)]
                    if any(t.isupper() and len(t) > 2 for t in good):
                        good = [t for t in good if t.isupper()]
                    if good:
                        parts.insert(0, good)
                    if len(parts) == 2 or sum(map(len, parts)) >= 3:
                        break
                name = " ".join(t for part in parts for t in part)
                if 2 <= len(name.split()) <= 5:
                    found.setdefault(din, []).append(name.upper())
    return {din: max(names, key=lambda n: (names.count(n), len(n.split()))) for din, names in found.items()}


def _director_table(pages: List[Page]) -> Dict[str, Tuple[str, Found]]:
    """"List of directors": DIN -> (name, where the number was read), from rows giving both."""
    out: Dict[str, Tuple[str, Found]] = {}
    for page in pages:
        inside = 0
        for line in page.lines:
            if re.search(r"\bD[I1l]N\b.*\bname\b|\bname\b.*\bD[I1l]N\b|list\s+of\s+(?:the\s+)?directors", line.text, re.I):
                inside = 12
                continue
            if not inside:
                continue
            inside -= 1
            text = re.sub(r"[|\[\]_]", " ", line.text)
            m = (re.match(r"^\W*(?:\d{1,2}[\s.)]+)?(?P<din>\d{8})\s+(?:(?:Mr|Mrs|Ms|Shri|Smt)\.?\s+)?(?P<name>[A-Za-z][A-Za-z. ]{4,60}?)"
                          r"(?=\s+\d|\s*$|\s+(?:managing|whole|independent|additional|director)\b)", text, re.I)
                 or re.match(r"^\W*(?:\d{1,2}[\s.)]+)?(?:(?:Mr|Mrs|Ms|Shri|Smt)\.?\s+)?(?P<name>[A-Za-z][A-Za-z. ]{4,60}?)\s+"
                             r"(?P<din>\d{8})(?!\d)", text, re.I))
            if m and 2 <= len(m["name"].split()) <= 5:
                name = re.sub(r"\s+", " ", m["name"]).strip(" .").upper()
                out.setdefault(m["din"], (name, Found.at(m["din"], line, m["din"])))
    return out


# ── UDIN, read with every care ────────────────────────────────────────────────

UDIN_LABEL = re.compile(r"\bU\s?[DO0]\s?[I1l|]\s?[NM]\b", re.I)
_AS_DIGIT = str.maketrans("OQDILZSBG", "000112586")


def _udin_after_label(text: str) -> str:
    """The 18 characters written after "UDIN", or "" when they cannot be made out. The first eight are digits (the year
    and the membership number), so a letter there that only looks like one is read as the digit."""
    m = UDIN_LABEL.search(text)
    if not m:
        return ""
    tail = re.sub(r"^[\s:.\-=]*(?:no\b\.?|number)?[\s:.\-=]*", "", text[m.end():], flags=re.I)
    got = ""
    for token in tail.split():
        got += re.sub(r"[^A-Z0-9]", "", token.upper())
        if len(got) >= 18:
            break
    if len(got) != 18:
        return ""
    head = got[:8].translate(_AS_DIGIT)
    return head + got[8:] if head.isdigit() else ""


def _udin_readings(raw: bytes, page: Page, box: Tuple[int, int, int, int]) -> List[str]:
    """One place where the UDIN is written, drawn twice as large and read in several ways: each way slips on
    different letters."""
    import cv2
    import numpy as np
    import pytesseract
    from pdf2image import convert_from_bytes
    from PIL import Image
    sheet = convert_from_bytes(raw, dpi=DPI * 2, size=page.size * 2 if page.size else None, first_page=page.number,
                               last_page=page.number, grayscale=True, thread_count=1)[0]
    if page.turned:
        sheet = sheet.rotate(-page.turned, expand=True)
    left, top, right, bottom = (v * 2 for v in box)
    high = max(bottom - top, 24)
    right = max(right, min(sheet.width, left + sheet.width // 2))          # the number may run past what was seen
    found = []
    only = " -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:."
    for below, ways in ((high // 2, ("--psm 7", "--psm 7" + only)), (high * 3, ("--psm 6",))):      # or on the next line
        piece = sheet.crop((max(0, left - high), max(0, top - high // 2),
                            min(sheet.width, right + high), min(sheet.height, bottom + below)))
        piece = piece.resize((piece.width * 2, piece.height * 2), Image.LANCZOS)
        flat = np.asarray(_evened(piece))
        _, black = cv2.threshold(flat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        dot = np.ones((3, 3), np.uint8)
        for picture in (piece, Image.fromarray(black), Image.fromarray(cv2.erode(black, dot)),
                        Image.fromarray(cv2.dilate(black, dot))):                  # as is, sharp, thicker, thinner
            for config in ways:
                text = pytesseract.image_to_string(picture, config=config, timeout=60)
                found.append(_udin_after_label(" ".join(text.split())))
    return [x for x in found if x]


def read_udin_closely(raw: bytes, pages: List[Page], first: Optional[Found] = None) -> Optional[Found]:
    """The UDIN of a scanned report, read again from every place it is written. None: no scanned page writes one, so
    the first reading stands. An empty value: it is written there but cannot be read. A note starting "Also read as":
    the readings differ, so the person is asked."""
    places = [x for page in pages if page.scanned for x in page.lines if UDIN_LABEL.search(x.text)][:4]
    if not places:
        return None
    by_number = {p.number: p for p in pages}
    seen: List[Tuple[str, Line]] = []
    for line in places:
        try:
            seen += [(r, line) for r in _udin_readings(raw, by_number[line.page], line.box)]
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
            logger.warning("roc reader: the UDIN on page %s could not be read again: %s", line.page, exc)
    if first and len(str(first.value)) == 18:
        seen.append((str(first.value), places[0]))
    if not seen:
        return Found("", 0.0, places[0].page, places[0].box)
    main = Counter(r for r, _ in seen).most_common(1)[0][0]
    # another report in the same file has its own UDIN: only readings of this one vote
    same = [(r, x) for r, x in seen if sum(a != b for a, b in zip(r, main)) <= 5]
    votes = [Counter(r[i] for r, _ in same).most_common(1)[0] for i in range(18)]
    value = "".join(c for c, _ in votes)
    members = {f.value for f in _scan(pages, MEM_RE, lambda s: re.sub(r"\s", "", s))}
    if members and value[2:8] not in members:          # a reading the membership number bears out
        borne = Counter(r[:8] for r, _ in same if r[2:8] in members)
        if borne:
            value = borne.most_common(1)[0][0] + value[8:]
    weak = [i for i, (_, n) in enumerate(votes) if n < 0.75 * len(same) and not (value[2:8] in members and 2 <= i < 8)]
    line = same[0][1]
    if not weak and len(same) >= 4:
        return Found(value, 100.0, line.page, line.box)
    others = [r for r, _ in Counter(r for r, _ in same).most_common() if r != value][:3]
    return Found(value, SURE - 30.0, line.page, line.box, "Also read as " + ", ".join(others))


# ── auditor's report ──────────────────────────────────────────────────────────

def short_udin(pages: List[Page]) -> str:
    """A UDIN typed into the report with characters missing or to spare (it has 18). Printed text only: a scan's
    misreading is a different matter."""
    for page in pages:
        if page.scanned:
            continue
        m = re.search(r"UDIN\s*(?:No\.?)?\s*[:\-]?\s*(\d{8}[A-Z0-9]{5,14})\b", page.text)
        if m and len(m[1]) != 18:
            return m[1]
    return ""


def parse_audit_report(pages: List[Page]) -> Dict[str, Any]:
    whole = re.sub(r"\s+", " ", " ".join(p.text for p in pages))
    out: Dict[str, Any] = {"has_report": bool(re.search(r"independent\s+auditor[’'`]?s[’'`]?\s+report", whole, re.I))}
    squash = lambda s: re.sub(r"\s", "", s).upper()
    for key, pattern, clean, prepare in (
        ("cin", CIN_RE, squash, _squash_cin), ("udin", UDIN_RE, squash, lambda s: s),
        ("frn", FRN_RE, squash, lambda s: s), ("membership_no", MEM_RE, squash, lambda s: s),
    ):
        seen = _scan(pages, pattern, clean, prepare)
        if key == "membership_no" and "udin" in out:       # digits 3 to 8 of a UDIN are the signer's number
            proven = [f for f in seen if f.value == out["udin"].value[2:8]]
            if proven:
                seen = [Found(f.value, max(f.conf, SURE), f.page, f.box) for f in proven]
        best = _most_common(seen, code=True, same=(lambda v: v.lstrip("0")) if key == "frn" else str)
        if best:
            out[key] = best

    if "membership_no" not in out and "udin" in out:        # an ICAI UDIN is year, member number, then letters
        number = out["udin"].value[2:8]
        if number.isdigit():
            out["membership_no"] = Found(number, 60.0, out["udin"].page, out["udin"].box, "From the UDIN")

    m = re.search(r"to\s+the\s+members\s+of\s+(?:M\s*/\s*s\.?\s*)?([A-Z0-9&.,'() \-]{3,90}?\b(?:PRIVATE\s+LIMITED|LIMITED|LTD\.?))",
                  whole, re.I)
    if m:
        line = next((x for x in _all_lines(pages) if m[1].split()[0] in x.text), None)
        if line:
            out["company_name"] = Found.at(_usual_spelling(m[1], whole), line, m[1].split()[0])
    lines = _all_lines(pages)
    if "company_name" not in out:           # no auditor's report in the file: the statements name the company
        name = _company_name(pages)
        if name:
            out["company_name"] = name
    for line in lines:
        m = re.search(r"\bincorporated\s+(?:on|w\.?e\.?f\.?)\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", line.text, re.I)
        if m and slash_date(m[1]):
            out["date_of_incorporation"] = Found.at(slash_date(m[1]), line, m[1])
            break
    pieces = [_columns(line) for line in lines]
    for parts in pieces:
        for part in parts:
            m = re.search(r"\b[Ff][Oo][Rr],?\s+(?:M/[Ss]\.?\s*)?"
                          r"([A-Z][A-Za-z&. ]*?(?:(?:&|\b(?:and|AND))\s*(?:Co|CO)\b\.?|ASSOCIATES|Associates|\bLLP))",
                          part.text)
            if m and "firm_name" not in out:
                name = re.split(r"\b[Ff][Oo][Rr]\s+", m[1])[-1]
                out["firm_name"] = Found.at(name.strip().upper(), part, name)
    if "firm_name" not in out:          # "For Rao & Mehta" over "Chartered Accountants": no "& Co" to know it by
        for i, parts in enumerate(pieces):
            for part in parts:
                m = re.match(r"^\W*[Ff][Oo][Rr],?\s+(?:M/[Ss]\.?\s*)?([A-Z][A-Za-z.' ]*(?:&|\b[Aa][Nn][Dd]\b)\s*[A-Z][A-Za-z.' ]*?)"
                             r"(?=\s+[Ff][Oo][Rr]\b|[^A-Za-z.']*$)", part.text)
                below = " ".join(other.text for row in pieces[i + 1:i + 3] for other in row)
                if m and "firm_name" not in out and re.search(r"chartered\s*accountants", part.text + " " + below, re.I):
                    out["firm_name"] = Found.at(m[1].strip().upper(), part, m[1].split()[0])
    for i, parts in enumerate(pieces):
        for part in parts:
            if not re.search(r"\((?:Partner|Proprietor|Prop\.?)\)|^(?:Partner|Proprietor)\b", part.text, re.I):
                continue
            left, right = part.box[0] - 60, part.box[2] + 60
            above = [other for row in pieces[max(0, i - 4):i + 1] for other in row
                     if other.page == part.page and other.box[0] < right and other.box[2] > left]
            for before in reversed(above):
                m = re.search(r"(?:CA\.?\s+)?([A-Z][a-zA-Z.]+(?:\s+[A-Z][a-zA-Z.]*){1,3})\s*(?:\(|,|$)", before.text)
                if m and not re.search(r"account|associates|chartered|director|place|date|limited|& co", m[1], re.I) \
                        and len(set(m[1].lower().split())) == len(m[1].split()):
                    seen = Found.at(m[1].strip().upper(), before, m[1])
                    if "auditor_name" not in out or seen.conf > out["auditor_name"].conf:
                        out["auditor_name"] = seen
                        out["auditor_role"] = Found("Proprietor" if "prop" in part.text.lower() else "Partner",
                                                    page=part.page)
                    break

    # the registered office printed under (or over) the CIN at the head of the statements
    addresses = []
    for i, line in enumerate(lines):
        if not re.search(r"\bCIN\b", line.text):
            continue
        for near in lines[max(0, i - 2):i] + lines[i + 1:i + 3]:
            text = near.text.strip(" |-;:")
            if near.page == line.page and re.search(r"\b\d{6}\b", text) and len(text) > 30 and not CIN_RE.search(text):
                full, at = text, lines.index(near)
                for above in reversed(lines[max(0, at - 3):at]):      # a long address starts on the lines above
                    more = above.text.strip(" |-;:")
                    if above.page != near.page or not above.text.rstrip(" |").endswith(",") or CIN_RE.search(more) \
                            or re.search(r"\b(?:limited|ltd)\b", more, re.I):
                        break
                    full = f"{more} {full}"
                addresses.append(Found.at(re.sub(r"^.*?Registered Office\s*:\s*", "", full, flags=re.I), near, text))
                break
    if addresses:
        out["registered_office_address"] = max(addresses, key=lambda a: a.conf)

    if "date_of_incorporation" not in out:
        flat = " ".join(x.text for x in lines)
        born = []
        for m in re.finditer(r"incorporated\s+on\s+(?:(" + _MONTH_WORD + r")\s+(\d{1,2})|(\d{1,2})(?:st|nd|rd|th|[\"'”’°º*¢]\S{0,2})?\s+("
                             + _MONTH_WORD + r"))\s*,?\s*(20\d\d|19\d\d)", flat, re.I):
            day = words_day(m[2] or m[3], m[1] or m[4], m[5])
            if day:
                born.append(day)
        if born:
            most = max(born, key=born.count)
            out["date_of_incorporation"] = Found(most, 95.0 if born.count(most) > 1 else 70.0)

    signed, places = [], []
    for line in lines:
        m = re.search(r"\bDate\s*[:\-]\s*(.+)", line.text)
        if m and slash_date(m[1]):
            signed.append(Found.at(slash_date(m[1]), line, DATE_RE.search(m[1])[0]))
        m = re.search(r"\bPlace\s*[:\-]\s*([A-Za-z]+)", line.text)
        if m:
            places.append(Found.at(m[1].upper(), line, m[1]))
        m = _DATED.search(line.text)
        if m:
            day = words_day(m[1] or m[4], m[2] or m[3], m[5])
            if day:
                signed.append(Found.at(day, line, m[1] or m[4]))
        for m in _PLACE_AND_DATE.finditer(line.text):
            day = words_day(m[2], m[3], m[4])
            if day and m[1].lower() not in _NOT_A_PLACE:
                signed.append(Found.at(day, line, m[2]))
                places.append(Found.at(m[1].upper(), line, m[1]))
    if signed:
        out["signed_on"] = _most_common(signed)
    if places:
        out["place"] = _most_common(places)

    if out["has_report"]:
        low = whole.lower()
        kind = ("Disclaimer of opinion" if "disclaimer of opinion" in low and "basis for disclaimer" in low else
                "Adverse opinion" if "basis for adverse opinion" in low else
                "Qualified opinion" if "basis for qualified opinion" in low else "Unqualified (clean)")
        out["opinion"] = Found(kind)
        # "Emphasis of Matter: NIL" says there is none
        out["emphasis_of_matter"] = Found(any(not re.match(r"\W{0,4}(?:nil\b|n\.?a\b|none\b|not applicable)", low[m.end():])
                                              for m in re.finditer(r"emphasis of matters?(?: paragraph)?", low)))
        m = re.search(r"Auditor'?s?.{0,3}\s*Report\)? Order,?\s*(20\d\d)", whole, re.I)
        if m:
            out["caro_year"] = Found(m[1])
        out["caro_applies"] = Found(not re.search(r"(?:order|caro)[^.]{0,200}?(?:is\s+)?not\s+applicable", low))

    directors: Dict[str, Dict[str, Any]] = {}
    for found in _scan(pages, DIN_RE):
        directors.setdefault(found.value, {"din": found, "name": ""})
    names = _signature_names(pages)
    listed = _director_table(pages)
    for din, found in listed.items():
        directors.setdefault(din, {"din": found[1], "name": ""})
    for din, entry in directors.items():
        entry["name"] = listed[din][0] if din in listed else names.get(din, "")
    # two numbers with one name: a signature covered the other name, so it is asked for rather than guessed
    seen = [e["name"] for e in directors.values() if e["name"]]
    for din, entry in directors.items():
        if din not in listed and seen.count(entry["name"]) > 1:
            entry["name"] = ""
    out["directors"] = list(directors.values())
    return out


# ── financial statements ──────────────────────────────────────────────────────

AMOUNT_RE = re.compile(r"^[\[\(|]?-?(?:\d{1,3}(?:,\d{2,3})*|\d+)(?:\.\d{1,3})?[\)\]|}]?\.?$")
_THREE_DECIMALS = re.compile(r"\d\.\d{3}\D{0,2}$")
DASH_RE = re.compile(r"^(?:[-–—_=~]+|nil)$", re.I)

# key: (statement, label pattern). The first matching line of the right statement wins.
ROWS: Dict[str, Tuple[str, str]] = {
    "share_capital": ("bs", r"^share\s*capital"),
    "reserves": ("bs", r"^(?:reserves?\s*(?:and|&)\s*surplus|surplus\b|other\s*equity)"),
    "long_term_borrowings": ("bs", r"^long[\s-]*term\s*borrowings|^unsecured\s*loans?\W*$"),
    "minority_interest": ("bs", r"^(?:minority|non[\s-]*controlling)\s*interest"),     # consolidated accounts only
    "deferred_tax_liability": ("bs", r"^deferred\s*tax\s*liabilit"),
    "other_long_term_liabilities": ("bs", r"^other\s*long[\s-]*term\s*liabilities"),
    "long_term_provisions": ("bs", r"^long[\s-]*term\s*provisions"),
    "short_term_borrowings": ("bs", r"^short[\s-]*term\s*borrowings"),
    # "Total outstanding dues of micro …", also abbreviated: "Total O/s dues of ME and SE", "… dues of MSME"
    "payables_msme": ("bs", r"(?:total\s*)?(?:ou[t]?standing|o\s*/\s*s\b\.?)\s*dues\s*(?:of|to)\s*"
                            r"(?:micro|m\.?s\.?m\.?e|me\b\s*(?:and|&)\s*se\b)"),
    "payables_other": ("bs", r"(?:ou[t]?standing|o\s*/\s*s\b\.?)\s*dues\s*(?:of|to)\s*creditors(?:\s*other|\W*$)"),
    "trade_payables": ("bs", r"^trade\s*payables(?!\s*ageing)"),                # one line on the face, split in the note
    "other_current_liabilities": ("bs", r"^other\s*cu\S{2,9}\s*(?:li)?a[bh]ilit"),
    "short_term_provisions": ("bs", r"^short[\s-]*term\s*provisions"),
    "ppe": ("bs", r"^(?:property,?\s*plant\s*(?:and|&)\s*equipment(?!\s*and\s*intangible)|tangible\s*assets)"),
    "intangibles": ("bs", r"^intangible\s*assets(?!\s*under)"),
    "cwip": ("bs", r"^capital\s*work"),
    "non_current_investments": ("bs", r"^non[\s-]*current\s*investments"),
    "deferred_tax_asset": ("bs", r"^deferred\s*tax\s*assets?\b"),
    "long_term_loans": ("bs", r"^long[\s-]*term\s*loans"),
    "other_non_current_assets": ("bs", r"^other\s*non[\s-]*current\s*assets"),
    "current_investments": ("bs", r"^current\s*investments"),
    "inventories": ("bs", r"^(?:inventories|unbilled\s*revenue)"),
    "trade_receivables": ("bs", r"^trade\s*receivables"),
    "cash": ("bs", r"^cash\s*(?:and|&)\s*(?:cash\s*equivalents|bank)"),
    "short_term_loans": ("bs", r"^short[\s-]*term\s*loans"),
    "other_current_assets": ("bs", r"^other\s*current\s*assets"),
    "revenue": ("pl", r"^(?:[ivx]+\.?\s*)?revenue\s*from\s*operations"),
    "other_income": ("pl", r"^(?:[ivx]+\.?\s*)?other\s*income"),
    "total_income": ("pl", r"^total\s*(?:income|revenue)"),
    "total_expenses": ("pl", r"^total\s*expenses"),
    "exceptional": ("pl", r"^exceptional(?:\s*(?:and|&)\s*extra[\s-]*ordinary)?\s*items"),
    "prior_period": ("pl", r"^prior[\s-]*period"),
    "profit_before_tax": ("pl", r"^(?:[ivxl]+\.?\s*)?prof[il]t\s*(?:/\s*\(?loss\)?\s*)?"
                                r"(?:after\s*exceptional[\w\s,&]*?(?:and|&)\s*)?before\s*tax"),
    "profit_before_exceptional": ("pl", r"^(?:[ivxl]+\.?\s*)?prof[il]t\s*(?:/\s*\(?loss\)?\s*)?before\s*exceptional"),
    "current_tax": ("pl", r"^(?:\(?\w{1,3}\)?\s+)?current\s*(?:year\s*)?tax"),
    "deferred_tax": ("pl", r"^(?:\(?\w{1,3}\)?\s+)?deferred\s*tax"),
    "earlier_tax": ("pl", r"(?:short|excess).{0,30}provision.{0,50}(?:prior|earlier|previous)\s*(?:years?|periods?)"
                          r"|\btax(?:es|ation)?\b.{0,30}(?:prior|earlier)\s*years?"),
    "profit_after_tax": ("pl", r"^(?:[ivxl]+\.?\s*)?prof[il]t\s*(?:/\s*\(?loss\)?\s*)?(?:for\s*the\s*(?:period|year)(?!\s*from)|after\s*tax)"),
}
LIABILITIES = ["share_capital", "reserves", "minority_interest", "long_term_borrowings", "deferred_tax_liability",
               "other_long_term_liabilities", "long_term_provisions", "short_term_borrowings", "payables_msme",
               "payables_other", "trade_payables", "other_current_liabilities", "short_term_provisions"]
ASSETS = ["ppe", "intangibles", "cwip", "non_current_investments", "deferred_tax_asset", "long_term_loans",
          "other_non_current_assets", "current_investments", "inventories", "trade_receivables", "cash",
          "short_term_loans", "other_current_assets"]
UNITS = {"hundred": 100, "thousand": 1_000, "lakh": 100_000, "lac": 100_000, "crore": 10_000_000, "million": 1_000_000}


def amount(token: str) -> Optional[float]:
    if DASH_RE.match(token):
        return 0.0
    if not AMOUNT_RE.match(token):
        return None
    negative = token.lstrip("|")[:1] in "([" or "-" in token[:2]
    try:
        value = float(re.sub(r"[^\d.]", "", token.rstrip(".")))
    except ValueError:
        return None
    return -value if negative else value


_COMMA_POINT = re.compile(r"(\(?\d+(?:,\d{2,3})*),(\d{2}\)?)")     # "12345,67": an amount never ends in two digits after a comma
_BARE = re.compile(r"\d{1,2}(?:\.\d)?")


def split_row(line: Line, columns: int, paise: int = 0) -> Tuple[str, List[Tuple[float, float]]]:
    """A statement line as its label and its (amount, confidence) columns, current year first. `paise`: the number of
    decimals the accounts are printed to (0, 2 or 3). With decimals, a bare one- or two-digit number is a note number
    or a misread dash; three decimals are a figure only in accounts printed that way ("1.234" elsewhere is a comma
    read as a point, and is left unread)."""
    cells: List[Word] = []
    for w in line.words:
        if w.text in ("|", "]", "[") or re.fullmatch(r"[.,;:’‘'\"`°]+", w.text):   # specks of a scan
            continue
        if re.fullmatch(r"\d+:\d{2}", w.text):               # a decimal point read as a colon
            w = Word(w.text.replace(":", "."), min(w.conf, 50), w.box)
        point = _COMMA_POINT.fullmatch(w.text)
        if paise == 3 and not point:
            point = re.fullmatch(r"(-?\d{4,}),(\d{3})", w.text)     # "4321,500": no grouping puts four digits before a comma
        if point:
            w = Word(f"{point[1]}.{point[2]}", min(w.conf, 60), w.box)
        if w.text.startswith(",") and cells and re.fullmatch(r"-?\d{1,3}", cells[-1].text):
            first = cells.pop()
            w = Word(first.text + w.text, min(first.conf, w.conf), (first.box[0], w.box[1], w.box[2], w.box[3]))
        cells.append(w)
    tail: List[Word] = []
    while cells and amount(cells[-1].text) is not None and (paise == 3 or not _THREE_DECIMALS.search(cells[-1].text)):
        tail.insert(0, cells.pop())
    # "86.79 - 70.24" in two columns: a minus sign standing just before its figure. A nil column's dash is a column away
    for i in range(len(tail) - 1, 0, -1):
        sign, figure = tail[i - 1], tail[i]
        text = figure.text.strip("|")
        if (len(tail) > columns and sign.text.strip("|") == "-" and 0 <= figure.box[0] - sign.box[2] <= 30
                and not text.startswith(("-", "(")) and re.search(r"\d\.\d\d|\d,\d{3}", text) and amount(text)):
            tail[i - 1:i + 1] = [Word("-" + text, min(sign.conf, figure.conf), (sign.box[0], figure.box[1], figure.box[2], figure.box[3]))]
    while len(tail) > columns and any(w.text in ("_", "__") for w in tail):   # a smudge between two columns
        tail.remove(next(w for w in tail if w.text in ("_", "__")))
    # a small whole number in front of the amounts is the note number
    if paise and tail:
        if _BARE.fullmatch(tail[0].text) and (len(tail) == 1 or any(not _BARE.fullmatch(w.text) for w in tail[1:])):
            tail = tail[1:]
        tail = [Word("-", min(w.conf, 40), w.box) if _BARE.fullmatch(w.text) and w.text != "0" else w for w in tail]
    elif tail and _BARE.fullmatch(tail[0].text) and (len(tail) > columns or not cells == []):
        tail = tail[1:]
    label = re.sub(r"^[^A-Za-z(]+", "", " ".join(w.text for w in cells)).strip(" |:-")
    label = re.sub(r"^(?:\(\s*(?![Nn]et\b)[^\s()]{0,3}\s*[)）]|[IVX]+\.)\s*", "", label)          # "(a) Share capital", "(©) Other …", "I. Revenue …"
    label = label.lstrip(" .,:;_")
    label = re.sub(r"^(?:[IVXl]{1,4}|V_|Vill|Vil)[._]?\s+(?=[A-Z(])", "", label)          # "IV Total Expenses"
    return label, [(amount(w.text), w.conf) for w in tail[-columns:]]


_GROUP_ACCOUNTS = re.compile(r"consolidated\s+(?:balance\s*sheet|statement\s+of\s+profit|profit\s*(?:and|&)\s*loss)"
                             r"|(?:minority|non[\s-]*controlling)\s*interest", re.I)


def consolidated(page: Page) -> bool:
    """A statement of the group (with its subsidiaries), not of the company alone."""
    return bool(_GROUP_ACCOUNTS.search(page.text))


def statement_pages(pages: List[Page]) -> Dict[str, List[Page]]:
    found: Dict[str, List[Page]] = {"bs": [], "pl": []}
    for p in pages:
        low = p.text.lower()
        head = low[:600]
        if re.search(r"balance\s*sheet\s*as\s*(?:at|on)", head) and re.search(r"share\s*capital", low):
            found["bs"].append(p)
        elif (re.search(r"(?:statement\s*of\s*)?profit\s*(?:and|&)\s*loss", head)
              and re.search(r"total\s*expenses", low) and re.search(r"profit\b.{0,30}before|total\s*income", low)):
            found["pl"].append(p)
    if not found["bs"]:          # some prints put the heading under the table
        found["bs"] = [p for p in pages if re.search(r"equity\s*and\s*liabilities", p.text, re.I)][:2]
    if not found["pl"]:
        found["pl"] = [p for p in pages if re.search(r"revenue\s*from\s*operations", p.text, re.I)
                       and re.search(r"total\s*expenses", p.text, re.I)][:1]
    for kind, got in found.items():      # AOC-4 takes the company's own figures: never mix in the group's
        found[kind] = [p for p in got if not consolidated(p)] or got
    return found


def _unit_word(text: str) -> str:
    """"hundred", "thousand", "lakh" ... where the text says its figures are in those; "" for plain rupees."""
    m = (re.search(r"\b(?:in|amounts?\s*in)\b[^\n]{0,20}?\b(hundred|thousand|lakh|lac|crore|million)s?\b", text, re.I)
         or re.search(r"\b(hundred|thousand|lakh|lac|crore|million)s?\b", text, re.I))
    word = m[1].lower() if m else ""
    if not word:       # written as figures instead: (₹ in '000), Rs. in 00
        zeros = re.search(r"(?:₹|\brs\b\.?|\binr\b|\brupees\b|\bamounts?\b)\s*(?:in\s*)?['’‘`]?\s*(000|00)(?:['’]?s\b|(?![\d,.]))", text, re.I)
        word = {"000": "thousand", "00": "hundred"}[zeros[1]] if zeros else ""
    return "lakh" if word == "lac" else word


def unit_said(text: str) -> int:
    """Rupees in one unit of a note's own figures, 0 when it does not say. A unit must be said as one: "(Rs. in
    lakhs)", "Amt (Rs. '000)"; a sum written out in words ("one lakh shares") is not a unit."""
    m = re.search(r"(?:₹|\brs\b\.?|\binr\b|\brupees\b|\bamounts?\b|\bamt\b\.?|\bfigures\b)[^\n\d]{0,24}?"
                  r"(?:\b(hundred|thousand|lakh|lac|crore|million)s?\b|['’‘`]?\s*\b(000|00)(?:['’]?s\b|(?![\d,.])))", text, re.I)
    if not m:
        return 0
    word = (m[1] or {"000": "thousand", "00": "hundred"}[m[2]]).lower()
    return UNITS["lakh" if word == "lac" else word]


def within_columns(lines: List[Line]) -> List[Line]:
    """Without the dashes printed to the right of the last figure column (a ruled or hidden column of a spreadsheet).
    Read as a column, one pushes this year's figure into last year's place."""
    edges = sorted(w.box[2] for line in lines for w in line.words
                   if re.fullmatch(r"\(?-?\d[\d,]*\.\d{1,3}\)?|\(?-?\d{1,3}(?:,\d{2,3})+\)?", w.text.strip("|")))
    columns: List[List[int]] = []
    for x in edges:
        if columns and x - columns[-1][-1] <= 25:
            columns[-1].append(x)
        else:
            columns.append([x])
    columns = [c for c in columns if len(c) >= 4]
    if not columns:
        return lines
    last = columns[-1][-1] + 20
    out = []
    for line in lines:
        kept = [w for w in line.words if not (w.box[0] > last and DASH_RE.match(w.text))]
        out.append(line if len(kept) == len(line.words) else Line(line.page, kept))
    return out


def parse_financials(pages: List[Page], labels: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """`labels`: line names learnt from earlier corrections, label -> row (see roc_reader_learn)."""
    pages = [replace(p, lines=within_columns(p.lines), alts=[within_columns(a) for a in p.alts]) for p in pages]
    where = statement_pages(pages)
    whole = " ".join(p.text for p in where["bs"] + where["pl"]) or " ".join(p.text for p in pages[:30])
    word = _unit_word(whole)
    out: Dict[str, Any] = {"unit": UNITS[word] if word else 1, "unit_name": (word.title() + "s") if word else "Rupees",
                           "rows": {}, "lines": [], "has_statements": bool(where["bs"] or where["pl"])}
    # two year columns? read it from the headings, and failing that from how most rows are laid out
    years = re.findall(r"31\W{0,3}(?:s?t\b)?[\s./-]{0,3}(?:03|march)\b[\s.,/-]*(20\d\d)", whole, re.I)
    widths = [len(v) for v in (split_row(line, 2)[1] for page in where["bs"] + where["pl"] for line in page.lines) if v]
    columns = 2 if len(set(years)) > 1 or (widths and sum(n == 2 for n in widths) * 2 > len(widths)) else 1
    out["columns"] = columns
    out["consolidated"] = any(consolidated(p) for p in where["bs"] + where["pl"])

    # accounts printed to two or three decimals: a bare "325" among them is 3.25 with its point lost
    printed = [w.text for page in where["bs"] + where["pl"] for line in page.lines for w in line.words if amount(w.text) is not None]
    numbers = sum(bool(re.search(r"\d{2}", t)) and not re.fullmatch(r"\(?20\d\d\)?", t) for t in printed)
    paise = 0
    for places in (2, 3):
        pointed = sum(bool(re.search(r"\d\.\d{%d}\)?$" % places, t)) for t in printed)
        if pointed >= 6 and pointed * 2 > numbers:
            paise = places
    out["paise"] = paise

    _choose_figures(pages, where, columns, paise, labels or {}, out)
    out["authorised"] = _authorised(pages, columns, paise)
    out["borrowings"] = borrowings(pages, where, columns, paise, out["rows"])
    return out


def _authorised(pages: List[Page], columns: int, paise: int) -> Optional[Found]:
    """"Authorised Share Capital (... shares of Rs. 10 each ...)   5000.000" of the note, in the accounts' unit."""
    for page in pages:
        for line in page.lines:
            if re.search(r"author(?:is|iz)ed\s*(?:share\s*)?capital", line.text, re.I):
                _, values = split_row(line, columns, paise)
                if values and values[0][0]:
                    return Found(values[0][0], values[0][1], page.number, line.box)
    return None


# "2a —_ " as a scan reads it, "Note : 4:"
_NOTE_NUMBER = r"^[\W_]*(?:note\b\s*(?:no\b\.?)?[\W_]*)?(?:\d{1,2}\s?[a-z]?\b[\W_]*)?(?:\([a-z]\)[\W_]*)?"
_ITEM = re.compile(r"^\(\s*(?:[a-z]|[ivx]{1,4}|\d{1,2})\s*\)\s*", re.I)     # "(B) Unsecured Loans"
_BORROWINGS = re.compile(_NOTE_NUMBER + r"(long|short)[\s-]*term\s*borrowings\b", re.I)
_OTHER_NOTE = re.compile(_NOTE_NUMBER + r"(?:trade\s*payables|other\s*current\s*liabilities|"
                         r"other\s*long|current\s*liabilities|non[\s-]*current\s*liabilities|(?:long|short)[\s-]*term\s*provisions|deferred\s*tax)", re.I)


def _lender(text: str) -> str:
    if re.search(r"director|related|shareholder|member|relative", text, re.I):
        return "related parties"
    if re.search(r"\bbank", text, re.I):
        return "banks"
    if re.search(r"deposit", text, re.I):
        return "deposits"
    return ""


def borrowings(pages: List[Page], where: Dict[str, List[Page]], columns: int, paise: int,
               rows: Dict[str, Any]) -> Dict[str, Dict[Tuple[str, str], Found]]:
    """{"long_term_borrowings": {("secured"|"unsecured", lender): figure}} from the notes. A split is kept only when
    its lines add up to the balance sheet's own figure; otherwise nothing is said about that line."""
    out: Dict[str, Dict[Tuple[str, str], Found]] = {}
    statements = {p.number for kind in where for p in where[kind]}
    for term, key in (("long", "long_term_borrowings"), ("short", "short_term_borrowings")):
        face = rows.get(key)
        if not face or not face["current"].value:
            continue
        inside, state, heading = False, "", ""
        parts: Dict[Tuple[str, str], Found] = {}
        total = 0.0
        for page in pages:
            if page.number in statements:
                continue
            for line in page.lines:
                text = line.text.strip(" |[]_")
                label, values = split_row(line, columns, paise)
                # anything else without a point is a pin code or a flat number
                if paise and values and not any(re.search(r"\d\.\d", w.text) for w in line.words):
                    if not any(re.fullmatch(r"-?\d{4,},\d{3}", w.text) for w in line.words):
                        values = []
                start = _BORROWINGS.match(text)
                if start and not values:
                    inside, state, heading, parts, total = start[1].lower() == term, "", "", {}, 0.0
                    continue
                if not inside:
                    continue
                if _OTHER_NOTE.match(text):
                    inside = False
                    continue
                text = _ITEM.sub("", text)
                if re.match(r"(?i)\W*particulars\b", text):          # the column headings: their dates are no figures
                    continue
                if text.startswith("(") or re.match(r"(?i)total\b", label):
                    continue
                if re.match(r"(?i)\W*unsecured", text):
                    state, heading = "unsecured", ""
                elif re.match(r"(?i)\W*(?:secured|current\s+maturit\w+\s+of\s+secured)", text):
                    state, heading = "secured", ""
                if not values:
                    heading = _lender(text) or heading
                    continue
                value = values[0][0]
                if not value or not label:
                    continue
                if not state:
                    inside = False                           # the note does not say secured or not: say nothing
                    continue
                kind = (state, _lender(label) or heading or "other")
                before = parts.get(kind)
                parts[kind] = Found(round(value + (before.value if before else 0.0), 3), values[0][1], page.number, line.box)
                total = round(total + value, 3)
                if abs(total - face["current"].value) <= rounding(paise):
                    out[key] = parts
                    inside = False
            if key in out:
                break
    return out


def _as_read(lines: List[Line], columns: int, paise: int):
    """(label, {"current": (amount, confidence), "previous": ...}, line) for every line of one reading that has figures."""
    before = ""
    for line in lines:
        label, values = split_row(line, columns, paise)
        if columns == 2 and len(values) == 1 and values[0][0] == 0:        # one dash read of the two
            values = values * 2
        if paise and values:
            lost = [w.text for w in line.words if re.fullmatch(r"\(?\d{%d,}\)?" % (paise + 1), w.text)]
            values = [(v / 10 ** paise, min(c, 40)) if any(amount(t) == v for t in lost) else (v, c) for v, c in values]
        # "… creditors other than micro enterprises and small" / "enterprises 12.00": one label on two lines
        if values and before and re.fullmatch(r"(?:small\s*)?enterprises", label, re.I):
            label = f"{before} {label}"
        before = "" if values else label
        if values:
            yield label, {"current": values[0], "previous": values[1] if len(values) > 1 else None}, line


def _choose_figures(pages: List[Page], where: Dict[str, List[Page]], columns: int, paise: bool,
                    learned: Dict[str, str], out: Dict[str, Any]) -> None:
    """Every reading of the statement pages offers its figures; the arithmetic of the statements picks among them."""
    from backend import roc_reader_solve as solve
    from backend import roc_reader_table as table

    seen_on: Dict[float, set] = {}              # every amount printed anywhere in the file, and on which pages
    for page in pages:
        for lines in [page.lines] + page.alts:
            for line in lines:
                for w in line.words:
                    number = amount(w.text.strip("|"))
                    if number:
                        seen_on.setdefault(abs(round(number, 3)), set()).add(page.number)

    cands: Dict[Tuple[str, str], List[tuple]] = {}
    totals: Dict[str, List[tuple]] = {"current": [], "previous": []}
    labelled: set = set()                       # rows whose line is there, read or not
    places: Dict[str, Found] = {}
    for kind in ("bs", "pl"):
        for page in where[kind]:
            for index, lines in enumerate([page.lines] + page.alts):
                readings = [list(_as_read(lines, columns, paise))]
                if page.scanned and not paise:
                    readings += table.statement_readings(lines, columns)
                for how, reading in enumerate(readings):
                    source = (page.number, index)       # support is counted by reading of the page, not by way of parsing
                    got: set = set()
                    sums = []
                    for label, values, line in reading:
                        if index == 0 and values["current"]:
                            entry = {"statement": kind, "label": label, "current": values["current"][0]}
                            if how == 0 or entry not in out["lines"]:
                                out["lines"].append(entry)
                        if kind == "bs" and re.match(r"^total\b", label or line.text, re.I) and not re.search(r"ou[t]?standing", label, re.I):
                            sums.append((line, values))
                        for key, (statement, pattern) in ROWS.items():
                            if statement != kind or key in got or not (learned.get(label_key(label)) == key or re.search(pattern, label, re.I)):
                                continue
                            got.add(key)
                            labelled.add(key)
                            places.setdefault(key, Found(0.0, 40.0, page.number, line.box))
                            for year in ("current", "previous"):
                                if values[year]:
                                    cands.setdefault((key, year), []).append(
                                        (Found(values[year][0], values[year][1], page.number, line.box), source))
                    for line, values in sums[:1] + sums[1:][-1:]:           # the two sides of the balance sheet
                        for year in ("current", "previous"):
                            if values[year] and values[year][0]:
                                totals[year].append((Found(values[year][0], values[year][1], page.number, line.box), source))

    for year in ("current", "previous"):       # "Profit before exceptional items and tax" serves when no other line does
        spare = cands.pop(("profit_before_exceptional", year), None)
        if spare and ("profit_before_tax", year) not in cands:
            cands[("profit_before_tax", year)] = spare
            labelled.add("profit_before_tax")
            places.setdefault("profit_before_tax", spare[0][0])
    printed_here = sorted(abs(f.value) for rows in cands.values() for f, _ in rows if f.value)
    scanned = any(p.scanned for p in where["bs"] + where["pl"])       # a printed PDF is read exactly: nothing to doubt
    # in whole figures a tiny "amount" is a dash or a note number; with decimals printed, 0.135 is a real figure
    typical = printed_here[len(printed_here) // 2] if printed_here and scanned and not paise else 0.0
    tolerance = rounding(paise)
    chosen: Dict[str, Dict[str, Found]] = {}
    total_of: Dict[str, Found] = {}
    for year in ("current", "previous"):
        options = {key: solve.choices(rows, seen_on, typical, key) for (key, when), rows in cands.items() if when == year}
        sheet = {k: v for k, v in options.items() if ROWS[k][0] == "bs"}
        sum_options = solve.choices(totals[year], seen_on, typical, "total") if totals[year] else []
        if "payables_msme" in sheet or "payables_other" in sheet:       # the split is on the face: the heading is not a line
            sheet.pop("trade_payables", None)
        printed = {p.number for p in pages if not p.scanned}
        exact = {k for k, rows in options.items() if rows and rows[0].found.page in printed}
        picked, total, sides = solve.balance(sheet, sum_options, [LIABILITIES, ASSETS], seen_on, labelled, places, tolerance, exact)
        account = {k: v for k, v in options.items() if ROWS[k][0] == "pl"}
        profit_picked, agreed = solve.profit(account, seen_on, labelled, places, tolerance, exact)
        agreed |= {key for side in sides for key in side}
        if year == "previous":          # a line with a figure this year and only a dash last year, in a sum that holds
            for key in agreed - set(picked) - set(profit_picked):
                if key in solve.MAY_BE_NIL and "current" in chosen.get(key, {}):
                    at = chosen[key]["current"]
                    chosen[key][year] = Found(0.0, solve.CONFIRMED, at.page, at.box)
        for key, option in {**picked, **profit_picked}.items():
            sure = max(option.found.conf, solve.CONFIRMED) if key in agreed else option.found.conf
            chosen.setdefault(key, {})[year] = Found(option.value, sure, option.found.page, option.found.box,
                                                     "worked out from the totals" if option.derived else "")
        if total is not None:
            total_of[year] = Found(total.value, max(total.found.conf, solve.CONFIRMED) if sides else total.found.conf,
                                   total.found.page, total.found.box)

    for key in ROWS:                                   # in the usual order of a statement
        years = chosen.get(key) if key != "profit_before_exceptional" else None
        if not years:
            continue
        current = years.get("current")
        if current is None:
            if key not in solve.MAY_BE_NIL:
                continue
            current = Found(0.0, 40.0, years["previous"].page, years["previous"].box)
        out["rows"][key] = {"current": current, "previous": years.get("previous")}
    out["totals"] = [total_of] if "current" in total_of else []
    if out["totals"]:
        out["totals"][0].setdefault("previous", None)
    _split_payables(pages, columns, paise, out)


def rounding(paise: int) -> float:
    """What the printed figures can be out by when added: a couple of units in whole figures, else a few of the last
    decimal. In thousands, "2" would wave through a mistake of two thousand rupees."""
    return 6 * 10.0 ** -paise if paise else 2.0


def _split_payables(pages: List[Page], columns: int, paise: int, out: Dict[str, Any]) -> None:
    """Trade payables shown as one line on the balance sheet, split into MSME and others from its note, when the two
    lines of the note add up to it."""
    total = out["rows"].get("trade_payables")
    if not total:
        return
    parts: Dict[str, List[Tuple[float, Found]]] = {"payables_msme": [], "payables_other": []}
    for page in pages:
        for label, values, line in _as_read(page.lines, columns, paise):
            for key, found in parts.items():
                if re.search(ROWS[key][1], label, re.I):
                    value, conf = values["current"]
                    found.append((value, Found(value, max(conf, 92.0), page.number, line.box)))      # agrees with the face
    for msme, first in parts["payables_msme"]:
        for other, second in parts["payables_other"]:
            if abs(msme + other - total["current"].value) <= rounding(paise):
                out["rows"]["payables_msme"] = {"current": first, "previous": None}
                out["rows"]["payables_other"] = {"current": second, "previous": None}
                if total["previous"] is not None and not total["previous"].value:
                    out["rows"]["payables_msme"]["previous"] = out["rows"]["payables_other"]["previous"] = total["previous"]
                del out["rows"]["trade_payables"]
                return


def check_financials(fin: Dict[str, Any], year: str = "current") -> List[Dict[str, Any]]:
    """Re-adds the statements of one year (`current` or `previous`). A misread figure shows up here even when the
    reader felt sure of it."""
    rows = fin.get("rows") or {}
    problems: List[Dict[str, Any]] = []
    within = rounding(fin.get("paise", 0))
    value = lambda k: rows[k][year].value if rows.get(k, {}).get(year) else 0.0
    has = lambda *keys: all(rows.get(k, {}).get(year) for k in keys)

    def compare(key: str, label: str, printed: Found, added: float):
        if abs(printed.value - added) > within:
            problems.append({"key": key, "label": label, "printed": printed, "added": round(added, 3)})

    totals = fin.get("totals") or []
    if totals and totals[0].get(year) and totals[-1].get(year):
        for side, keys, printed in (("liabilities", LIABILITIES, totals[0][year]),
                                    ("assets", ASSETS, totals[-1][year])):
            compare(f"total_{side}", f"Balance sheet total ({side})", printed, sum(value(k) for k in keys))
    if has("total_income", "other_income", "revenue"):
        compare("total_income", "Total income", rows["total_income"][year], value("revenue") + value("other_income"))
    if has("profit_before_tax", "total_expenses"):
        income = value("total_income") or value("revenue") + value("other_income")
        compare("profit_before_tax", "Profit before tax", rows["profit_before_tax"][year],
                income - value("total_expenses") - value("exceptional") - value("prior_period"))
    if has("profit_after_tax", "profit_before_tax"):
        compare("profit_after_tax", "Profit after tax", rows["profit_after_tax"][year],
                value("profit_before_tax") - value("current_tax") - value("deferred_tax") - value("earlier_tax"))
    return problems


def parse_holdings(pages: List[Page]) -> List[Dict[str, Any]]:
    """The "more than 5%" and promoter tables in the notes."""
    holders: Dict[str, Dict[str, Any]] = {}
    inside = 0
    for line in _all_lines(pages):
        text = line.text
        if re.search(r"more\s*than\s*5\s*%|held\s*by\s*promoter|promoter'?s?\s*name", text, re.I):
            inside = 14
            continue
        if not inside:
            continue
        inside -= 1
        m = re.match(r"^\W*(?:\d{1,2}[\s|.)]+)?([A-Za-z][A-Za-z .]{4,}?)[\s|]+([\d,]{3,})\b", text)
        if m and not re.search(r"number|shares|total|particular|amount|year|capital|profit|loss|dividend|opening|closing|balance|reserve|surplus|\bas\s+a[ts]\b|\b(?:march|april)\b", m[1], re.I):
            name = m[1].strip().upper()
            holders.setdefault(name, {"name": name, "shares": Found.at(int(m[2].replace(",", "")), line, m[2])})
    return list(holders.values())


_MEMBERS_HEAD = re.compile(r"share\s*holders?[’']?s?\s*list|list\s+of\s+(?:the\s+)?(?:share\s*holders|members)\b", re.I)


def parse_member_list(pages: List[Page]) -> List[Dict[str, Any]]:
    """A "List of shareholders" annexed to the report: every member with the number of shares. A long name runs on to
    the lines below its row."""
    rows: List[Dict[str, Any]] = []
    inside = False
    for line in _all_lines(pages):
        text = re.sub(r"[|\[\]_]", " ", line.text).strip()
        if _MEMBERS_HEAD.search(text):
            inside = not rows
            continue
        if not inside:
            continue
        if re.search(r"list\s+of\s+(?:the\s+)?directors|^\W*(?:grand\s+)?total\b|\bD[I1l]N\b|^date\b|^place\b|by\s+order|^for\b", text, re.I):
            inside = not rows
            continue
        m = re.match(r"^\W*(\d{1,3})[\s.)]+([A-Za-z][A-Za-z. ]*?)\s+(\d[\d,]*)(?![\d./-])(.*)$", text)
        if m:
            percent = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", m[4])
            rows.append({"name": m[2].strip(), "shares": Found.at(int(m[3].replace(",", "")), line, m[3]),
                         "percent": float(percent[1]) if percent else None})
        elif rows and re.fullmatch(r"[A-Za-z][A-Za-z. ]{1,40}", text) and len(rows[-1]["name"].split()) < 4:
            rows[-1]["name"] += " " + text
    for row in rows:
        row["name"] = re.sub(r"\s+", " ", row["name"]).strip(" .").upper()
    return [r for r in rows if len(r["name"]) >= 4 and r["shares"].value]


_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_DAY = r"\d{1,2}\s?[./-]\s?\d{1,2}\s?[./-]\s?20\d\d"


def _meetings_said(whole: str) -> int:
    """"The Board met five times", "duly met 05 (Five) times": how many meetings the report says, or 0."""
    m = re.search(r"\bboard\b[^.]{0,60}?\bmet\s+([^.]{0,24}?)\s*times\b", whole, re.I)
    if not m:
        return 0
    word = re.search(r"\b(" + "|".join(_COUNTS) + r")\b", m[1], re.I)
    digits = re.search(r"\d{1,2}", m[1])
    return _COUNTS.index(word[1].lower()) + 1 if word else int(digits[0]) if digits else 0


def parse_board_meetings(pages: List[Page], reread: Optional[Callable[[Page], List[str]]] = None) -> Dict[str, Any]:
    """{"dates": [ISO], "said": count} from the directors' report's table of board meetings, of the year the report is
    for. `reread`: the page read again by another reader, when the table gives fewer dates than the report counts."""
    whole = re.sub(r"\s+", " ", " ".join(p.text for p in pages))
    said = _meetings_said(whole)
    ends = [int(y) for y in re.findall(r"(?:ended|ending)\s+(?:on\s+)?(?:31(?:st)?[\s./-]*(?:march|03),?|march\s+31(?:st)?,?)[\s./-]*(20\d\d)", whole, re.I)]
    if not ends:
        return {"dates": [], "said": said}
    year = max(set(ends), key=ends.count)

    def day_of(text: str) -> str:
        day = slash_date(re.sub(r"\s", "", text))
        iso = "-".join(reversed(day.split("/"))) if day else ""
        return iso if f"{year - 1}-04-01" <= iso <= f"{year}-03-31" else ""

    heading = re.compile(r"(?:number|details|dates?)\W+(?:\w{1,3}\W+)?(?:the\s+)?(?:board\s+)?meetings?|board\s+meetings?\s+(?:conducted|held)", re.I)
    found, at = set(), None
    for page in pages:
        inside = 0
        for line in page.lines:
            if heading.search(line.text) and not re.search(r"committee|general\s+meeting", line.text, re.I):
                inside, at = 24, at or page
                continue
            if not inside:
                continue
            inside -= 1
            # a row: little but a serial number before the date ("(5" for 15 is a one-digit day after a bracket)
            m = re.match(rf"^\D{{0,8}}?(?:\d{{1,2}}\D{{1,6}}?)?(?<![\d(\[{{])({_DAY})(?!\d)", line.text)
            # "[' 9/12/2025" is a covered "15": one digit after a stray mark is left for the second reading
            if m and re.match(r"\d(?!\d)", m[1]) and re.search(r"[\[\](){}'‘’\"!|]", line.text[:m.start(1)]):
                continue
            if m and day_of(m[1]):
                found.add(day_of(m[1]))
        if found:
            break
    if at is not None and reread is not None and len(found) < said:
        boxes = reread(at)
        start = next((i for i, t in enumerate(boxes) if heading.search(t)), None)
        more = {day_of(t.strip(" |.,")) for t in boxes[start:] if re.fullmatch(rf"\W{{0,3}}{_DAY}\W{{0,3}}", t)} \
            if start is not None else set()
        if len(found | (more - {""})) <= said:
            found |= more - {""}
    return {"dates": sorted(found), "said": said}


# ── related parties (the note to the accounts) → Form AOC-2 ─────────────────────

_RELATION = re.compile(r"\s+((?:relative\s+of\s+(?:a\s+|the\s+)?(?:director|kmp)|(?:whole[\s-]*time\s+|managing\s+)?director|"
                       r"key\s+manag\w+\s+personnel|kmp|(?:associate|subsidiary|holding|sister|group)\s*(?:enterprise|company|concern|entity)?|"
                       r"enterprise\s+(?:over|in)\s+which.*|member|shareholder))\b", re.I)


# "ii) Key Management Personnel :" over a list of names
_GROUP = re.compile(r"^\W*(?:(?:[ivx]+|[a-h]|\d{1,2})\s*[).]\s*)?(key\s+mana\w*\s+personnel(?:\s*\(\s*kmp\s*\))?|directors?|"
                    r"relatives?\s+of\s+(?:the\s+)?(?:key\s+mana\w*\s+personnel|directors?|kmp)(?:\s*\(\s*\w+\s*\))?|"
                    r"associate(?:\s+(?:compan\w+|concern\w*|enterprise\w*))?s?|subsidiar\w+(?:\s+compan\w+)?|holding\s+compan\w+)"
                    r"\s*:?[\s|}\]]*$", re.I)
# "Loan taken | KMP | <name> | 100.00 | NIL": the type of dealing, the relationship, the name and both years
_DEAL = re.compile(r"^\W*(?P<nature>[A-Za-z][A-Za-z &/',()]{2,60}?)[\s=_\-|:]+(?P<relation>RKMP|KMP|Director|"
                   r"Relative(?:\s+of\s+(?:a\s+|the\s+)?(?:Director|KMP))?|Subsidiary|Associate|Holding\s+Company|Member|"
                   r"Shareholder)[\s=_\-|:]+(?P<name>[A-Za-z][A-Za-z.&' ]{2,60}?)[\s=_\-|:]+"
                   r"(?P<rest>(?:\(?\d[\d,]*[.,]\d{2}\)?|\(?\d{3,}[\d,]*\)?|nil\b|-).*)$", re.I)


def _listed_name(text: str) -> str:
    """A name from a bulleted list, without its bullet and the specks around it."""
    name = re.sub(r"^(?:\s*(?:[•●▪■◦·*@©®°»>+\-–|_]+|[eo0¢«]\s+(?=[A-Z])|\d{1,2}\s*[.)]|\([a-z]\)))+\s*", "", text)
    name = re.sub(r"(?:\s+[a-z|\]\[}{;:.,_\-]{1,2})+\s*$|[\s|;:,\]}\[{]+$", "", name).strip()
    words = name.split()
    good = (2 <= len(words) <= 6 and all(re.fullmatch(r"[A-Z][A-Za-z.&'()]*|and|of|&", w) for w in words)
            and not re.search(r"\b(?:nil|note|particulars|transactions?|balances?|disclosure|hundreds|thousands|lakhs)\b", name, re.I))
    return name if good else ""


def _relation(group: str) -> str:
    low = group.lower()
    return ("Relative of director / KMP" if low.startswith("relative") else "Key Managerial Personnel" if low.startswith("key")
            else "Director" if low.startswith("director") else group.strip().capitalize())


def parse_related_parties(pages: List[Page]) -> List[Dict[str, Any]]:
    """This year's transactions with each related party, as the note lists them: nature, then a line for each name."""
    parties: Dict[str, str] = {}
    found: Dict[Tuple[str, str], Dict[str, Any]] = {}
    mode, nature, columns = "", "", 2
    simple = lambda s: re.sub(r"[^a-z]", "", s.lower())
    known = lambda key: next((n for n in parties if simple(n) == key or simple(n) in key or
                              difflib.SequenceMatcher(None, simple(n), key).ratio() >= 0.85), None)
    in_note, group = False, ""
    for line in _all_lines(pages):
        text = re.sub(r"\s+", " ", line.text).strip()
        in_note = in_note or bool(re.search(r"related\s+part(?:y|ies)", text, re.I))
        heading = _GROUP.match(text) if in_note else None
        if heading:
            group = _relation(heading[1])
            continue
        if group:
            name = _listed_name(text)
            if name:
                parties.setdefault(name, group)
                continue
            if not re.fullmatch(r"(?i)\W*(?:[eo]\s+)?(?:nil|none|n\.?a\.?)?\W*", text):
                group = ""
        deal = _DEAL.match(text) if in_note else None
        if deal:
            token = deal["rest"].split()[0].strip("|_")
            point = _COMMA_POINT.fullmatch(token)
            value = amount(f"{point[1]}.{point[2]}" if point else token)
            party = known(simple(deal["name"])) or deal["name"].strip()
            if value:
                relation = parties.get(party) or deal["relation"]
                nature = re.sub(r"\s+", " ", deal["nature"]).strip()
                row = found.setdefault((party, nature), {"party": party, "relation": relation, "nature": nature,
                                                         "amount": 0.0, "conf": 100.0, "page": line.page})
                row["amount"] = round(row["amount"] + abs(value), 3)
                row["conf"] = min(row["conf"], line.conf_of(token))
            continue
        if re.search(r"name\s+of\s+(?:the\s+)?related\s+part|relationship\s*$", text, re.I):
            mode = "names"
        elif re.search(r"transactions?\s+(?:during|for)\s+the\s+(?:year|period)|nature\s+of\s+transaction", text, re.I):
            mode, nature = "deals", ""
        elif mode and re.search(r"outstanding\s+balance|balances?\s+(?:as\s+)?(?:at|outstanding)|previous\s+year\s+(?:comparative|figure)", text, re.I):
            mode = ""
        elif mode == "names":
            clean = re.sub(r"[|:;“”\"‘’]+|\s-\s", " ", text)
            m = _RELATION.search(clean)
            if m:
                name = re.sub(r"^[^A-Za-z]+", "", clean[:m.start()])
                name = re.sub(r"(?:\s+\S{1,2})+$", "", name).strip() if len(name.split()) > 2 else name.strip()
                if len(simple(name)) >= 4:
                    parties[name] = m[1].strip().capitalize()
        elif mode == "deals":
            label, values = split_row(line, columns)
            if not values:
                if re.match(r"^[A-Z][A-Za-z' /()-]{3,60}$", label) and not re.search(r"currency|continued|limited|financial", label, re.I):
                    nature = label
                continue
            if not nature or not label:
                continue
            key = simple(label)
            party = known(key)
            current = values[0] if len(values) == columns else None
            if party is None or current is None or not current[0]:
                continue
            row = found.setdefault((party, nature), {"party": party, "relation": parties[party], "nature": nature,
                                                     "amount": 0.0, "conf": 100.0, "page": line.page})
            row["amount"] = round(row["amount"] + abs(current[0]), 3)
            row["conf"] = min(row["conf"], current[1])
    return list(found.values())
