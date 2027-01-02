"""
invoice_layout.py - reads an invoice by WHERE things are printed, the way a person does.

The text of a page, taken line by line, mixes what stands in two columns ("Bill To  Ship To" on one line, both names on
the next) and loses which value belongs to which label. This module keeps the place of every word, so it can look to the
right of a label, or under it, and can follow the columns of the item table.

It only adds to what purchase_reader found in the text, and the item rows are kept only when they add up to the taxable
value. Nothing is sent anywhere: PDF words come from pdfplumber, photo words from the two local readers. No database and
no web server, so it can later run inside the desktop software.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

MAX_PAGES = 40
MAX_ITEMS = 300


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    style: str = ""                 # font, size and colour: tells an item's name from the grey note under it

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class Cell:
    """Words standing together on one line."""
    words: List[Word]
    page: int = 0
    line: int = 0

    text: str = field(init=False)
    x0: float = field(init=False)
    x1: float = field(init=False)
    top: float = field(init=False)
    bottom: float = field(init=False)
    size: float = field(init=False)
    style: str = field(init=False)

    def __post_init__(self) -> None:
        self.text = " ".join(w.text for w in self.words)
        self.x0, self.x1 = min(w.x0 for w in self.words), max(w.x1 for w in self.words)
        self.top, self.bottom = min(w.top for w in self.words), max(w.bottom for w in self.words)
        self.size = max(w.size for w in self.words)
        self.style = self.words[0].style

    def over(self, other: "Cell") -> float:
        return min(self.x1, other.x1) - max(self.x0, other.x0)


@dataclass
class Page:
    words: List[Word]
    width: float
    height: float
    edges: List[Tuple[float, float, float]] = field(default_factory=list)       # upright rules: (x, top, bottom)
    number: int = 0
    photo: bool = False
    lines: List[List[Cell]] = field(default_factory=list)

    def build(self) -> "Page":
        rows: List[List[Word]] = []
        for w in sorted(self.words, key=lambda w: (w.mid, w.x0)):
            for row in reversed(rows[-4:]):
                ref = row[0]
                if abs(ref.mid - w.mid) < 0.45 * min(max(ref.bottom - ref.top, 1), max(w.bottom - w.top, 1)) + 0.4:
                    row.append(w)
                    break
            else:
                rows.append([w])
        self.lines = []
        for n, row in enumerate(rows):
            row.sort(key=lambda w: w.x0)
            cells: List[Cell] = []
            run = [row[0]]
            for a, b in zip(row, row[1:]):
                gap = b.x0 - a.x1
                ruled = any(a.x1 - 1.5 <= x <= b.x0 + 1.5 and t <= a.mid <= e for x, t, e in self.edges)
                if gap > 0.95 * min(a.size, b.size) or ruled:
                    cells.append(Cell(run, self.number, n))
                    run = [b]
                else:
                    run.append(b)
            cells.append(Cell(run, self.number, n))
            self.lines.append(cells)
        return self

    @property
    def cells(self) -> List[Cell]:
        return [c for line in self.lines for c in line]

    def right_of(self, cell: Cell) -> Optional[Cell]:
        after = [c for c in self.lines[cell.line] if c.x0 >= cell.x1 - 1]
        return min(after, key=lambda c: c.x0) if after else None

    def below(self, cell: Cell, count: int = 3, reach: float = 3.2) -> List[Cell]:
        """What stands under this cell, nearest first."""
        out: List[Cell] = []
        bottom = cell.bottom
        for line in self.lines[cell.line + 1:]:
            under = [c for c in line if c.over(cell) > -0.6 * cell.size and c.top >= cell.top + 0.5 * cell.size
                     and (c.over(cell) > 0 or abs(c.x0 - cell.x0) < 1.5 * cell.size)]
            if not under:
                if line and line[0].top - bottom > reach * cell.size:
                    break
                continue
            best = min(under, key=lambda c: (abs(c.x0 - cell.x0) > 2 * cell.size, -c.over(cell)))
            if best.top - bottom > reach * max(cell.size, best.size * 0.8):
                break
            out.append(best)
            bottom = best.bottom
            if len(out) >= count:
                break
        return out


# ---------------------------------------------------------------------------- where the words come from


def _join_pieces(words: List[Word]) -> List[Word]:
    """"1 0 4 1 5 0 . 0 0": pieces with no blank between them on the page are one word."""
    out: List[Word] = []
    for w in sorted(words, key=lambda w: (round(w.mid / 2), w.x0)):
        p = out[-1] if out else None
        if p and abs(p.mid - w.mid) < 1.2 and abs(p.size - w.size) < 0.6 and -0.3 * w.size < w.x0 - p.x1 < 0.07 * w.size:
            p.text, p.x1, p.bottom = p.text + w.text, max(p.x1, w.x1), max(p.bottom, w.bottom)
        else:
            out.append(Word(w.text, w.x0, w.x1, w.top, w.bottom, w.size, w.style))
    return out


def pages_from_pdf(contents: bytes, pages: Optional[Iterable[int]] = None) -> List[Page]:
    try:
        import pdfplumber
    except ImportError:                                              # pragma: no cover
        return []
    out: List[Page] = []
    try:
        with pdfplumber.open(io.BytesIO(contents)) as pdf:
            picked = list(pages) if pages is not None else range(min(len(pdf.pages), MAX_PAGES))
            for i in picked:
                src = pdf.pages[i].dedupe_chars(tolerance=1)        # bold made by printing each letter twice
                words = []
                for w in src.extract_words(extra_attrs=["fontname", "size"], use_text_flow=False):
                    size = float(w["size"]) or float(w["bottom"] - w["top"])
                    text = _plain(w["text"])
                    if text:
                        words.append(Word(text, float(w["x0"]), float(w["x1"]), float(w["top"]), float(w["bottom"]), size,
                                          f"{w['fontname']}|{size:.0f}"))
                words = _join_pieces(words)
                colours = _colours(src)
                for w in words:
                    w.style += "|" + colours.get((round(w.x0), round(w.top)), "")
                edges = [(float(e["x0"]), float(e["top"]), float(e["bottom"])) for e in src.edges
                         if e.get("orientation") == "v" and float(e["bottom"]) - float(e["top"]) > 4][:4000]
                out.append(Page(words, float(src.width), float(src.height), edges, len(out)).build())
    except Exception as exc:                                         # noqa: BLE001  the text reading still stands
        logger.warning("invoice layout: the page could not be taken apart: %s", type(exc).__name__)
    return out


def _colours(page: Any) -> Dict[Tuple[int, int], str]:
    return {(round(c["x0"]), round(c["top"])): str(c.get("non_stroking_color")) for c in page.chars[:20000]}


def _plain(text: str) -> str:
    return re.sub(r"[\x00-\x1f\u200b\ufeff]", "", text or "").replace("\u2011", "-").replace("\u2013", "-").replace("\u2014", "-").strip()


def pages_from_tesseract(pictures: Sequence[bytes]) -> List[Page]:
    """The words of scanned pages with their places (Tesseract)."""
    out: List[Page] = []
    for picture in pictures:
        words: List[Word] = []
        width = height = 1000.0
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "page.jpg")
            with open(path, "wb") as fh:
                fh.write(picture)
            try:
                said = subprocess.run(["tesseract", path, "stdout", "--psm", "6", "-l", "eng", "tsv"],
                                      capture_output=True, text=True, timeout=45, check=False).stdout
            except (OSError, subprocess.SubprocessError):
                said = ""
        for row in csv.DictReader(io.StringIO(said), delimiter="\t", quoting=csv.QUOTE_NONE):
            try:
                x, y, w, h = (float(row[k]) for k in ("left", "top", "width", "height"))
                if row["level"] == "1":
                    width, height = w, h
                text = _plain(row.get("text") or "")
                if text and float(row["conf"]) > 20 and h > 4:
                    words.append(Word(text, x, x + w, y, y + h, h))
            except (KeyError, TypeError, ValueError):
                continue
        out.append(Page(_even(words), width, height, number=len(out)).build())
    return out


def pages_from_lines(found: Sequence[Sequence[Dict[str, Any]]]) -> List[Page]:
    """The words of photos with their places, from ocr_backup.read()."""
    out: List[Page] = []
    for lines in found:
        words = [Word(t, a, c, float(b), float(d), float(d - b) * 0.8)
                 for line in lines for whole, x0, b, x1, d in line.get("words") or [] if _plain(whole)
                 for t, a, c in _apart(_plain(whole), float(x0), float(x1))]
        _level(words)
        width = max([w.x1 for w in words] or [1000.0])
        out.append(Page(_even(words), width, max([w.bottom for w in words] or [1000.0]), number=len(out), photo=True).build())
    return out


def _apart(text: str, x0: float, x1: float) -> List[Tuple[str, float, float]]:
    """"67.122684.80" is two figures of two columns that stand close: 67.12 and 2684.80."""
    parts = re.findall(r"\d+\.\d\d(?=\d+\.\d)|.+", text) if re.fullmatch(r"\d+\.\d\d\d+\.\d{1,2}", text) else [text]
    out, at, each = [], x0, (x1 - x0) / max(1, len(text))
    for p in parts:
        out.append((p, at, at + each * len(p) - (each * 0.4 if p is not parts[-1] else 0)))
        at += each * len(p)
    return out


def _level(words: List[Word]) -> None:
    """A page photographed at a slant: find the slope that puts most words on common lines, and take it out."""
    if len(words) < 25:
        return
    size = sorted(w.bottom - w.top for w in words)[len(words) // 2] or 1.0
    best, slope = -1.0, 0.0
    for step in range(-60, 61, 2):
        bins: Dict[int, int] = {}
        for w in words:
            k = int((w.mid - step / 1000 * (w.x0 + w.x1) / 2) / (size * 0.3))
            bins[k] = bins.get(k, 0) + 1
        score = sum(v * v for v in bins.values()) - abs(step) * 0.05
        if score > best:
            best, slope = score, step / 1000
    for w in words:
        shift = slope * (w.x0 + w.x1) / 2
        w.top, w.bottom = w.top - shift, w.bottom - shift


def same_name(a: str, b: str) -> bool:
    """Also when a photo lost the blanks: "CITYMART LLP" is CITY MART LLP."""
    from backend import purchase_reader as pr
    squash = lambda t: re.sub(r"\W", "", pr.norm_name(re.sub(r"(?i)(llp|pvt|ltd|limited)\b", r" \1", t)))     # noqa: E731
    return bool(a and b) and (pr.name_similarity(a, b) >= 0.75 or (len(squash(a)) > 4 and squash(a) == squash(b)))


def _nearly(a: str, b: str) -> bool:
    """The same name with a letter or two different ("Advisor" and "Advisory")."""
    import difflib
    return same_name(a, b) or difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() > 0.8


def _even(words: List[Word]) -> List[Word]:
    """Letters in a photo are measured one word at a time: give each word the usual height of its page's small print,
    unless it really is bigger."""
    if not words:
        return words
    usual = sorted(w.size for w in words)[len(words) // 2]
    for w in words:
        w.size = usual if w.size < usual * 1.35 else w.size
    return words


def text_of(pages: Sequence[Page]) -> str:
    return "\n".join("  ".join(c.text for c in line) for p in pages for line in p.lines)


def repair_text(text: str, pages: Sequence[Page]) -> str:
    """Numbers set letter by letter ("1 0 9 3 57.50", "2 4ABC5113N1ZR") are whole words on the page: make them whole in
    the plain text too."""
    done = set()
    for page in pages:
        for w in page.words:
            t = w.text
            if len(t) < 4 or len(t) > 24 or t in done or not any(c.isdigit() for c in t) or t in text:
                continue
            done.add(t)
            text = re.sub(r"(?<!\S)" + "[ ]?".join(re.escape(c) for c in t) + r"(?!\S)", lambda _m: t, text)
    return text


# ---------------------------------------------------------------------------- the invoice number and the date

_NO = r"(?:no\b|number\b|num\b|nr\b|#|№)"
_NUMBER_LABEL = re.compile(rf"(?i)^(.{{0,24}}?)(?:(?:tax|sales|retail|gst)\s*)?\b(invoice|inv|bill|memo|voucher|document|doc)\b\.?\s*{_NO}\s*\.?\s*[:#\-=]*\s*(.*)$")
_NOT_THIS_NUMBER = re.compile(r"(?i)\b(?:e\s*-?\s*way|eway|ref|reference|order|challan|lr|gr|supplier|original|against|credit|debit|irn|ack|"
                              r"include|your|quote)\b")
_TITLE_NUMBER = re.compile(r"(?i)^(?:pro\s*-?\s*forma\s+)?(?:tax\s+)?(?:invoice|bill)\s*[:#\-]*\s+([A-Z0-9][\w\-/.]*\d[\w\-/.]*)$")
_BARE_NUMBER = re.compile(r"(?i)^(INV[-/]?[A-Z]{0,6}[-/]?\d[\w\-/]*)$")
_ORDER_NUMBER = re.compile(r"(?i)\border\s*(?:no\.?|number|#|id)?\s*[:#]*\s*([A-Z0-9][\w\-/]*\d[\w\-/]*)")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{0,28}")


def _number_in(text: str) -> str:
    from backend import purchase_reader as pr
    t = re.sub(r"^[\s:#.\-=|]+", "", text or "")
    t = re.sub(r"^([A-Za-z]{1,6})\s*([-/])\s*(\d)", r"\1\2\3", t)                # "B - 36"
    m = _TOKEN.match(t)
    if not m or not pr._valid_invno(m.group(0)) or pr.find_dates(t[:14]):
        return ""
    if re.match(r"(?i)^\d+(?:st|nd|rd|th)\b", t) or re.match(r"^\d{1,3}(?:,\d{2,3})+", t):
        return ""
    return m.group(0).strip(".-/_")


def invoice_number(pages: Sequence[Page]) -> Dict[str, str]:
    """{"value", "how"}: how = label | title | bare | order (an order number, when no invoice number is printed)."""
    weaker: Dict[str, str] = {}
    for page in pages:
        for cell in page.cells:
            if cell.text.strip() == "#":
                nxt = page.right_of(cell)
                if nxt and nxt.text.lstrip().startswith(":"):
                    v = _number_in(nxt.text)
                    if v:
                        return {"value": v, "how": "label"}
            m = _NUMBER_LABEL.match(cell.text)
            if m and not _NOT_THIS_NUMBER.search(m.group(1)):
                v = _number_in(m.group(3))
                if not v and not re.match(r"[A-Za-z]{4,}", m.group(3) or ""):
                    nxt = page.right_of(cell)
                    v = _number_in(nxt.text) if nxt and nxt.x0 - cell.x1 < page.width * 0.3 else ""
                    if not v:
                        for c in page.below(cell, 1):
                            v = _number_in(c.text)
                if v:
                    return {"value": v, "how": "label"}
            m = _TITLE_NUMBER.match(cell.text)
            if m and _number_in(m.group(1)):
                weaker.setdefault("title", _number_in(m.group(1)))
            m = _BARE_NUMBER.match(cell.text)
            if m and cell.top < page.height * 0.5:
                weaker.setdefault("bare", m.group(1))
            m = _ORDER_NUMBER.search(cell.text)
            if m and cell.top < page.height * 0.3 and not re.search(r"(?i)buyer|purchase|p\.?o\b", cell.text):
                weaker.setdefault("order", m.group(1))
    for how in ("title", "bare", "order"):
        if how in weaker:
            return {"value": weaker[how], "how": how}
    return {"value": "", "how": ""}


_DATE_LABEL = [(re.compile(r"(?i)^(?:tax\s*)?(?:invoice|inv\.?|bill)\s*(?:date|dt)\b|^date\s+of\s+(?:invoice|bill|issue)"), 3),
               (re.compile(r"(?i)^(?:dated?|dt)\b"), 2)]


def invoice_date(pages: Sequence[Page]) -> str:
    from backend import purchase_reader as pr
    best: Tuple[int, str] = (0, "")
    for page in pages[:2]:
        for cell in page.cells:
            for rx, worth in _DATE_LABEL:
                m = rx.match(cell.text)
                if not m or worth <= best[0]:
                    continue
                places = [cell.text[m.end():]]
                nxt = page.right_of(cell)
                if nxt and nxt.x0 - cell.x1 < page.width * 0.3:
                    places.append(nxt.text)
                places += [c.text for c in page.below(cell, 1)]
                for text in places:
                    hit = pr.find_dates(text[:30])
                    if hit:
                        best = (worth, hit[0][2].isoformat())
                        break
    return best[1]


# ---------------------------------------------------------------------------- the two parties

_BUYER_LABEL = re.compile(
    r"(?i)^(?:(?P<head>bill(?:ed|ing)?\s*to|billto|sold\s*to|invoice\s*to|buyer(?:\s*\(\s*bill\s*to\s*\))?|m\s*/\s*s\b\.?|cust?omer(?:['’]?s)?(?:\s*(?:name|details?))?|"
    r"(?:bill\s*to\s*)?party(?:['’]?s)?\s*(?:name|details?)|details?\s+of\s+(?:receiver|recipient|buyer)[^:]{0,24}|"
    r"to\s*,?\s*\(\s*customer[^)]*\)|client(?:\s*name)?)|to)\s*(?P<sep>[:,.\-]*)\s*(?P<rest>.*)$")
_LABELISH = re.compile(
    r"(?i)^(?:ship|shipping|deliver|consignee|transport|invoice|bill|billing|place\s+of|gst|pan\b|state|mobile|phone|contact|email|e-mail|"
    r"address|date|due|order|payment|terms|agent|dispa?tch|other|supplier|lr\b|vehicle|e-?way|sr\.?\b|#|hsn|qty|description|items?\b|"
    r"particulars|abn\b|cin\b|(?:cash|debit|credit)\b.{0,12}memo|sales\s+bill|original|duplicate|tax\b|amount|total)")
_TAIL = re.compile(r"(?i)^(?:private|pvt\.?|p\.?)?\s*(?:limited|ltd\.?|llp|inc\.?|company|corporation|enterprises?|industries|co\.?)\W*$|^private\W*$")
_COMPANY = re.compile(r"(?i)\b(?:pvt|private|ltd|limited|llp|inc|corp|company|co|enterprises?|traders?|industries|associates|agency|agencies|"
                      r"solutions?|services?|technolog\w+|engineering|textiles?|fashions?|creations?|studio|stores?|mart|group|consult\w+)\b")
_FOR = re.compile(r"(?i)^(?:(?:authori[sz]ed\s+signatory)\s+)?for\s*[,:]?\s+(.{2,80})$")


def _name_in(text: str) -> str:
    """A party's name out of a cell: no colon, no address after it."""
    from backend import purchase_reader as pr
    t = re.sub(r"^[\s:;,.\-|]+", "", text or "")
    t = re.sub(r"(?i)^(?:m\s*/\s*s\.?|name)\s*[:.,\-]*\s*", "", t)
    t = re.split(r"\s*:\s*|\s+(?=(?:GSTIN|GST\s*No|PAN|Phone|Mob)\b)", t)[0]
    t = re.sub(r"\s+", " ", t).strip(" :-.,;|*")[:90]
    letters = sum(ch.isalpha() for ch in t)
    if letters < 2 or letters < 0.5 * len(t.replace(" ", "")) or _LABELISH.match(t) or t.count(",") >= 2:
        return ""
    return "" if pr.GSTIN_RE.search(t.upper()) else t


def _with_tail(page: Page, cell: Cell, name: str) -> str:
    """"SAMPLE GLOBAL PRIVATE" + "LIMITED" printed on the next line."""
    for nxt in page.below(cell, 1, reach=1.4):
        t = nxt.text.strip()
        if _TAIL.match(t) and nxt.size >= cell.size * 0.85:
            return f"{name} {t.strip(' ,.')}"
    return name


def buyer_name(pages: Sequence[Page]) -> Tuple[str, Optional[Cell]]:
    for page in pages:
        found: List[Tuple[int, str, Cell]] = []
        for cell in page.cells:
            m = _BUYER_LABEL.match(cell.text)
            if not m:
                continue
            head, rest = m.group("head"), m.group("rest").strip()
            if not head and (rest or cell.top > page.height * 0.5):                     # a lone "TO" above the name
                continue
            if head and re.match(r"(?i)(?:cust|client|buyer)", head) and re.match(r"(?i)(?:copy|['’]s|order|sign|seal|care|support|gst|id|no\b|ref)", rest):
                continue
            worth = 3 if head and re.match(r"(?i)bill|sold|buyer|invoice|m\s*/|detail|to", head) else 2
            name = _name_in(rest)
            place = cell
            if not name:
                nxt = page.right_of(cell)
                if nxt and (nxt.text.lstrip().startswith(":") or (head and re.match(r"(?i)m\s*/\s*s|buyer|.*name", head)
                                                                 and nxt.x0 - cell.x1 < 4 * cell.size)):
                    name, place = _name_in(nxt.text), nxt
            if not name and page.photo and head:
                beside = [c for c in page.cells if c is not cell and c.x1 > cell.x1 and min(c.bottom, cell.bottom) - max(c.top, cell.top) > 0.3 * cell.size]
                for c in sorted(beside, key=lambda c: -(min(c.bottom, cell.bottom) - max(c.top, cell.top))):
                    name, place = _name_in(c.text), c
                    if name:
                        break
            if not name:
                for c in page.below(cell, 2):
                    name, place = _name_in(c.text), c
                    if name:
                        break
            if name:
                found.append((worth, _with_tail(page, place, name), place))
        if found:
            best = max(found, key=lambda f: (f[0], -f[2].top))
            return best[1], best[2]
    return "", None


def _gstin_cells(pages: Sequence[Page]) -> List[Tuple[str, Page, Cell]]:
    from backend import purchase_reader as pr
    out = []
    for page in pages:
        for cell in page.cells:
            up = cell.text.upper()
            hits = pr.GSTIN_RE.findall(up)
            if not hits:
                for token in re.findall(r"(?<![A-Z0-9])\d[A-Z0-9]{14}(?![A-Z0-9])", up):
                    fixed = pr.repair_gstin(token)
                    hits += [fixed] if fixed else []
            out += [(g, page, cell) for g in hits]
    return out


def _table_top(page: Page) -> float:
    head = _header(page)
    return head["top"] if head else page.height * 2


def gstin_roles(pages: Sequence[Page], supplier: str) -> Dict[str, str]:
    """{"supplier", "buyer"} from where the numbers stand: under "Bill to" it is the buyer's, under the items table (by
    the bank details) or under the seller's own name it is the seller's. Empty when the page does not say."""
    from backend import purchase_reader as pr
    score: Dict[str, float] = {}
    for g, page, cell in _gstin_cells(pages[:3]):
        s = 0.0
        if cell.top > _table_top(page):
            s += 2.0
        else:
            above = sorted((c for c in page.cells if c.top < cell.top + 1 and c is not cell and
                            (c.over(cell) > 0 or abs(c.x0 - min(cell.x0, page.lines[cell.line][0].x0 if cell.x0 - page.lines[cell.line][0].x0 < 9 * cell.size else cell.x0)) < 2.5 * cell.size)),
                           key=lambda c: -c.top)
            for c in above[:12]:
                m = _BUYER_LABEL.match(c.text)
                if m and (m.group("head") or not m.group("rest")):
                    s -= 2.0
                    break
                if re.match(r"(?i)^from\W*$", c.text) or (supplier and pr.name_similarity(c.text, supplier) >= 0.75):
                    s += 2.0
                    break
        score[g] = s if g not in score else (s if abs(s) > abs(score[g]) else score[g])
    if not score:
        return {"supplier": "", "buyer": ""}
    if len(score) == 1:
        g, s = next(iter(score.items()))
        return {"supplier": g if s > 0 else "", "buyer": g if s < 0 else ""}
    top, low = max(score, key=score.get), min(score, key=score.get)
    if score[top] == score[low]:
        return {"supplier": "", "buyer": ""}
    return {"supplier": top if score[top] >= 0 else "", "buyer": low}


def signed_by(pages: Sequence[Page]) -> str:
    """The name in "For ABC LLP" or under "Authorised signatory for"."""
    from backend import purchase_reader as pr
    signed = ""
    for p in pages:
        for c in p.cells:
            m = _FOR.match(c.text)
            name = _name_in(m.group(1)) if m else ""
            if not name and re.match(r"(?i)^authori[sz]ed\s+signatory\s+for\W*$", c.text):
                under = p.below(c, 1)
                name = _name_in(under[0].text) if under else ""
            first = re.split(r"\W+", name.lower())[0] if name else ""
            if name and c.top > p.height * 0.3 and first not in pr._STOP_FOR and not re.search(r"(?i)\b(?:your|business|queries)\b", name):
                signed = _with_tail(p, c, name) if m else name
    return signed


def supplier_name(pages: Sequence[Page]) -> str:
    """The seller: the signature ("For ABC LLP"), a "From" heading, or the biggest name at the top of page 1."""
    from backend import purchase_reader as pr
    if not pages:
        return ""
    page = pages[0]
    top: List[Cell] = []
    for c in page.cells:
        t = c.text.strip()
        if c.top < page.height * 0.33 and _name_in(t) and not pr._LETTERHEAD_NOISE.search(t) and not _TITLE_NUMBER.match(t) \
                and not _BUYER_LABEL.match(t) and not re.match(r"(?i)^(?:from|to|sales\s+bill|cash|debit|credit|data\s+backup|backup|restore)\b", t):
            top.append(c)
    signed = signed_by(pages)
    if signed:
        return signed
    for c in page.cells:
        if re.match(r"(?i)^from\W*$", c.text):
            block = [n for n in (_name_in(b.text) for b in page.below(c, 3)) if n]
            company = [n for n in block if _COMPANY.search(n)]
            if block:
                return (company or block)[0]
    if top:
        big = max(c.size for c in top)
        best = min((c for c in top if c.size >= big * 0.97), key=lambda c: c.top)
        return _with_tail(page, best, _name_in(best.text))
    return ""


_STATES = ("Jammu and Kashmir", "Himachal Pradesh", "Punjab", "Chandigarh", "Uttarakhand", "Haryana", "Delhi", "Rajasthan", "Uttar Pradesh",
           "Bihar", "Sikkim", "Arunachal Pradesh", "Nagaland", "Manipur", "Mizoram", "Tripura", "Meghalaya", "Assam", "West Bengal",
           "Jharkhand", "Odisha", "Chhattisgarh", "Madhya Pradesh", "Gujarat", "Dadra and Nagar Haveli and Daman and Diu", "Maharashtra",
           "Karnataka", "Goa", "Lakshadweep", "Kerala", "Tamil Nadu", "Puducherry", "Andaman and Nicobar Islands", "Telangana",
           "Andhra Pradesh", "Ladakh")


def place_of_supply(pages: Sequence[Page]) -> str:
    for page in pages[:2]:
        for cell in page.cells:
            m = re.match(r"(?i)^place\s+of\s+supply\s*[:\-]*\s*(.*)$", cell.text)
            if not m:
                continue
            nxt = page.right_of(cell)
            near = [m.group(1), nxt.text if nxt else "", *(c.text for c in page.below(nxt or cell, 1)), *(c.text for c in page.below(cell, 1))]
            for text in near:
                low = re.sub(r"[^a-z]+", " ", text.lower())
                hit = next((s for s in _STATES if re.search(rf"\b{s.lower()}\b", low)), "")
                if hit:
                    return hit
    return ""


# ---------------------------------------------------------------------------- the items

_KINDS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("skip", re.compile(r"(?i)\b(?:mrp|batch|expi?r?y?|mfg|pack\w*|rack|challan|type|po\b|free|disc(?:ount)?\s*(?:amt|amount)|cess)")),
    ("unit", re.compile(r"(?i)^rate\s*on$")),
    ("disc", re.compile(r"(?i)^(?:disc?\b|dis(?:count)?\b)")),
    ("cgst", re.compile(r"(?i)\b(?:cgst|cgts|central\s*tax)")),
    ("sgst", re.compile(r"(?i)\b(?:sgst|utgst|state\s*tax)")),
    ("igst", re.compile(r"(?i)\b(?:igst|integrated\s*tax)")),
    ("hsn", re.compile(r"(?i)\b(?:hsn|sac)\b|^hsncode")),
    ("taxable", re.compile(r"(?i)taxable|assessable")),
    ("gst", re.compile(r"(?i)\b(?:gst|tax(?:es)?|vat)\b|^(?:gst|tax)(?:amt|%)")),
    ("qty", re.compile(r"(?i)\b(?:qty|quantity|hours?|hrs)\b")),
    ("unit", re.compile(r"(?i)^(?:units?|uom|per)\b(?!\s*price)")),
    ("rate", re.compile(r"(?i)\b(?:rate|price|unit\s*cost)\b")),
    ("amount", re.compile(r"(?i)amount|\bamt\b|total|\bvalue\b")),
    ("sr", re.compile(r"(?i)^(?:#|no\.?|s\.?\s*no\.?|sr\.?(?:\s*no\.?)?|sl\.?(?:\s*no\.?)?|s\.?n\.?|sk)$")),
    ("desc", re.compile(r"(?i)descript|particular|product|\bitems?\b|goods|service|\bname\b|design")),
]
_TABLE_END = re.compile(
    r"(?i)^(?:sub\s*-?\s*total|(?:grand\s+|page\s+|invoice\s+)?total\b|taxable\s+(?:amount|amt|value)|untaxed|gross\s+amount|net\s+amount|"
    r"amount\s+(?:chargeable|in\s+words)|total\s+in\s+words|bank\b|terms\b|less\b|add\s*:|[cis]gst\b|round|rounding|igst|hsn\s*(?:/\s*sac)?\s*(?:summary|code|taxable)|"
    r"tax\s*\(|tax\s*type|note\b|thanks?\b|received|discount\b|shipping\b|freight\b|transaction|gstin|rupees|in\s+words)")
_MONEY = re.compile(r"(?<![\w.,/])-?\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?(?![\w,])|(?<![\w.,/])-?\d+(?:\.\d{1,3})?(?![\w,])")


def _kind_of(text: str) -> str:
    return next((k for k, rx in _KINDS if rx.search(text.strip())), "")


def _header(page: Page) -> Optional[Dict[str, Any]]:
    """The heading row of the items table: its columns with what each holds."""
    best: Optional[Dict[str, Any]] = None
    for n, line in enumerate(page.lines):
        words = [w for c in line for w in c.words]
        if sum(any(ch.isdigit() for ch in w.text) for w in words) > 3:
            continue
        cols = _columns(page, n)
        kinds = [c["kind"] for c in cols]
        money = {"amount", "taxable", "rate"} & set(kinds)
        if "desc" not in kinds or not money:
            continue
        worth = len({k for k in kinds if k})
        if worth >= 2 and (best is None or worth > best["worth"]):
            bottom = max(c["bottom"] for c in cols)
            best = {"worth": worth, "line": n, "cols": cols, "top": line[0].top, "bottom": bottom}
    return best


def _columns(page: Page, n: int) -> List[Dict[str, Any]]:
    """Columns under heading line n. Headings in two rows ("HSN" over "/SAC", "CGST" over "%" and "Amt") are put together."""
    line = page.lines[n]
    size = max(c.size for c in line)
    cols: List[Dict[str, Any]] = []
    for cell in line:
        run: List[Word] = []
        for w in cell.words:                                # "Rate Amount Disc%" read as one run: a new column at each known heading
            if run and _kind_of(w.text) and _kind_of(" ".join(x.text for x in run)) and w.x0 - run[-1].x1 > 0.3 * size \
                    and _kind_of(" ".join(x.text for x in [*run, w])) != _kind_of(w.text) and len(line) < 5:
                cols.append({"x0": run[0].x0, "x1": run[-1].x1, "text": " ".join(x.text for x in run), "bottom": cell.bottom})
                run = []
            run.append(w)
        if run:
            cols.append({"x0": run[0].x0, "x1": run[-1].x1, "text": " ".join(x.text for x in run), "bottom": cell.bottom})
    for step in (-1, 1):
        k = n + step
        if not 0 <= k < len(page.lines):
            continue
        other = page.lines[k]
        near = (line[0].top - other[0].bottom) if step < 0 else (other[0].top - max(c.bottom for c in line))
        if near > 0.9 * size or any(ch.isdigit() for c in other for ch in c.text):
            continue
        for c in other:
            hit = [col for col in cols if min(c.x1, col["x1"]) - max(c.x0, col["x0"]) > 0]
            if not hit and step < 0:                       # a group heading ("CGST") standing between the two it covers
                hit = [col for col in cols if col["text"].strip() in ("%", "Amt", "Amt.", "Amount", "Rate") and
                       min(abs(col["x0"] - c.x1), abs(c.x0 - col["x1"])) < 3 * size]
            for col in hit:
                col["text"] = f"{c.text} {col['text']}" if step < 0 else f"{col['text']} {c.text}"
                if step > 0:
                    col["bottom"] = max(col["bottom"], c.bottom)
            if not hit and _kind_of(c.text):
                cols.append({"x0": c.x0, "x1": c.x1, "text": c.text, "bottom": c.bottom})
    cols.sort(key=lambda c: c["x0"])
    for c in cols:
        c["kind"] = _kind_of(c["text"])
        c["percent"] = "%" in c["text"] and not re.search(r"(?i)am(?:oun)?t", c["text"]) and not re.search(r"\(\s*\d+(?:\.\d+)?\s*%\s*\)", c["text"])
    # only one column can be the name; "Total" last with "Taxable" before it is the total with tax
    named = [c for c in cols if c["kind"] == "desc"]
    for c in named[1:]:
        c["kind"] = ""
    return cols


def _nums(text: str) -> List[float]:
    from backend import purchase_reader as pr
    t = re.sub(r"(?i)\brs\.?|₹|inr|`", " ", text)
    t = re.sub(r"(\d) ?\. ?(\d\d)(?!\d)", r"\1.\2", t)
    t = re.sub(r"\(?\s*\d+(?:\.\d+)?\s*%\s*\)?", " ", t)
    return [pr.to_num(m.group(0)) if "," in m.group(0) else float(m.group(0)) for m in _MONEY.finditer(t)]


def item_rows(page: Page) -> List[Dict[str, Any]]:
    head = _header(page)
    if not head:
        return []
    cols = head["cols"]
    desc = next(i for i, c in enumerate(cols) if c["kind"] == "desc")
    rules = sorted({round(x, 1) for x, t, b in page.edges if t <= head["bottom"] + 2 and b >= head["bottom"] + 2})
    left = max([c["x1"] for c in cols[:desc]] or [-1.0])
    right = cols[desc + 1]["x0"] if desc + 1 < len(cols) else page.width

    def column(w: Word) -> int:
        mid = (w.x0 + w.x1) / 2
        if len(rules) >= 3:
            lo = max([x for x in rules if x <= mid] or [-1.0])
            hi = min([x for x in rules if x > mid] or [page.width + 1])
            inside = [i for i, c in enumerate(cols) if lo - 1 <= (c["x0"] + c["x1"]) / 2 <= hi + 1]
            if len(inside) == 1:
                return inside[0]
        over = [(min(w.x1, c["x1"]) - max(w.x0, c["x0"]), i) for i, c in enumerate(cols)]
        best = max(over)
        wordy = any(ch.isalpha() for ch in w.text) and not re.match(r"(?i)^(?:rs\.?|inr)$", w.text)
        if left < mid < right and (wordy or best[0] <= 0):
            if not (best[0] > 0 and best[1] != desc):
                near = cols[desc + 1]["x0"] - w.x1 if desc + 1 < len(cols) else 99
                if wordy or near > 2.2 * w.size or best[0] > 0:
                    return desc
        if best[0] > 0:
            return best[1]
        return min(range(len(cols)), key=lambda i: min(abs(w.x0 - cols[i]["x1"]), abs(w.x1 - cols[i]["x0"]), abs(mid - (cols[i]["x0"] + cols[i]["x1"]) / 2)))

    rows: List[Dict[str, Any]] = []
    waiting: List[Tuple[str, str]] = []                       # name lines printed above the line with the figures
    for line in page.lines[head["line"] + 1:]:
        if line[0].top < head["bottom"] - 1:
            continue
        whole = " ".join(c.text for c in line)
        if _TABLE_END.match(whole.strip()) or any(re.match(r"(?i)^(?:total|sub\s*-?\s*total|gross\s+amount|page\s+total)\b", c.text) for c in line):
            break
        by: Dict[int, List[Word]] = {}
        for c in line:
            for w in c.words:
                by.setdefault(column(w), []).append(w)
        text = {cols[i]["kind"] + str(i): " ".join(w.text for w in ws) for i, ws in by.items()}
        name_words = by.get(desc, [])
        name = " ".join(w.text for w in name_words)
        name = re.sub(r"^\d{1,3}\s+(?=\D)", "", name) if desc and cols[0]["kind"] != "sr" else name
        name = re.sub(r"^(?:[•·\-*]\s*)+", "", name).strip()
        style = name_words[0].style if name_words else ""
        got = {k: [n for i, c in enumerate(cols) if c["kind"] == k and not c["percent"] for n in _nums(" ".join(w.text for w in by.get(i, [])))]
               for k in ("qty", "rate", "amount", "taxable", "gst", "cgst", "sgst", "igst")}
        money = bool(got["amount"] or got["taxable"] or (got["rate"] and got["qty"]))
        code = re.search(r"(?<!\d)(\d{4,8})(?!\d)", " ".join(v for k, v in text.items() if k.startswith("hsn")))
        in_name = re.search(r"(?i)\b(?:hsn|sac)\b[^\d]{0,6}(\d{4,8})", name)
        if in_name:
            name = name[:in_name.start()].strip(" :-")
        if not money:
            if rows and not waiting:
                row = rows[-1]
                tail = re.sub(r"\D", "", " ".join(v for k, v in text.items() if k.startswith("hsn")))
                if in_name and not row["hsn"]:
                    row["hsn"] = in_name.group(1)
                elif tail and row["hsn"] and len(row["hsn"]) + len(tail) <= 8:
                    row["hsn"] += tail                                     # "8531109" and "0" on the next line
                unit = " ".join(v for k, v in text.items() if k.startswith("qty")).strip()
                if unit and re.fullmatch(r"[A-Za-z.]{1,12}", unit) and not row["unit"]:
                    row["unit"] = unit
                if name and style and style == row["style"] and len(row["name"]) < 90:
                    row["name"] += " " + name
                    continue
                if name and line[0].top - row["bottom"] > 2.5 * line[0].size:
                    waiting.append((name, style))
            elif name:
                waiting.append((name, style))
            continue
        if not name and waiting:
            name = " ".join(t for t, s in waiting if s == waiting[0][1]) if waiting[0][1] else waiting[0][0]
        elif name and waiting and not rows and not any(k.startswith("sr") for k in text):
            name = waiting[0][0]                                            # the figure stands beside a later line of the list
        waiting = []
        if not name or not any(ch.isalpha() for ch in name):
            continue
        qty_text = " ".join(w.text for i, c in enumerate(cols) if c["kind"] == "qty" for w in by.get(i, []))
        unit = " ".join(v for k, v in text.items() if k.startswith("unit")) or (re.sub(r"[^A-Za-z]", "", qty_text) if qty_text else "")
        percent = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", " ".join(
            " ".join(w.text for w in by.get(i, [])) for i, c in enumerate(cols) if c["kind"] in ("gst", "cgst", "sgst", "igst")))]
        rate_of_tax = [n for i, c in enumerate(cols) if c["kind"] == "gst" and c["percent"] for n in _nums(" ".join(w.text for w in by.get(i, [])))]
        dis = [n for i, c in enumerate(cols) if c["kind"] == "disc" for n in _nums(" ".join(w.text for w in by.get(i, [])).replace("%", ""))]
        split = sum((got[k][-1] for k in ("cgst", "sgst", "igst") if got[k]), 0.0)
        rows.append({
            "name": re.sub(r"\s+", " ", name).strip(" -:|")[:120], "hsn": (code.group(1) if code else "") or (in_name.group(1) if in_name else ""),
            "qty": got["qty"][0] if got["qty"] else 0.0, "unit": re.sub(r"[^A-Za-z]", "", unit)[:12],
            "rate": got["rate"][0] if got["rate"] else 0.0, "amount": got["amount"][-1] if got["amount"] else 0.0,
            "taxable": got["taxable"][0] if got["taxable"] else 0.0, "tax": split or (got["gst"][-1] if got["gst"] else 0.0),
            "gst_rate": rate_of_tax[0] if rate_of_tax else (percent[0] * (2 if len(percent) == 2 and percent[0] == percent[1] else 1) if percent else 0.0),
            "disc": dis[0] if dis else 0.0, "style": style, "bottom": line[-1].bottom,
        })
        if len(rows) >= MAX_ITEMS:
            break
    if not rows and waiting:                                                # one service described in words, its figure lower down
        rows.append({"name": waiting[0][0][:120], "hsn": "", "qty": 1.0, "unit": "", "rate": 0.0, "amount": 0.0, "taxable": 0.0, "tax": 0.0,
                     "gst_rate": 0.0, "disc": 0.0, "style": "", "bottom": 0.0})
    return rows


def _ways(r: Dict[str, Any]) -> Dict[str, float]:
    """What the row's value before tax may be, in the order they are trusted."""
    q, rate, amount = r["qty"], r["rate"], r["amount"]
    gross = (q or 1.0) * rate
    return {
        "taxable": r["taxable"], "amount": amount, "net": round(gross * (1 - r["disc"] / 100), 2), "gross": round(gross, 2), "rate": rate,
        "less_tax": round(amount - r["tax"], 2) if r["tax"] else 0.0,
        "inclusive": round(amount / (1 + r["gst_rate"] / 100), 2) if r["gst_rate"] else 0.0,
    }


def items_for(pages: Sequence[Page], taxable: float, gst: float, charges: float = 0.0) -> List[Dict[str, Any]]:
    """The item rows, only when they add up to the taxable value. Copies of the same bill (Original, Duplicate) are not
    counted twice."""
    goal = round(taxable - charges, 2)
    if goal <= 0:
        return []
    per_page = [item_rows(p) for p in pages]
    takes: List[List[Dict[str, Any]]] = [[r for rows in per_page for r in rows], *[rows for rows in per_page if rows]]
    overall = round(gst / (taxable if charges <= 0 else goal) * 100, 2)
    usual = next((s for s in (0.0, 0.1, 0.25, 1.5, 3.0, 5.0, 12.0, 18.0, 28.0, 40.0) if abs(overall - s) < 0.3), 0.0)

    def made(rows: List[Dict[str, Any]], values: List[float]) -> List[Dict[str, Any]]:
        out = []
        for r, v in zip(rows, values):
            q = r["qty"] or 1.0
            out.append({"description": r["name"], "hsn_sac": r["hsn"], "quantity": q, "unit": r["unit"] or "Nos",
                        "rate": r["rate"] if r["rate"] and abs(r["rate"] * q - v) <= max(1.0, v * 0.002) else round(v / q, 4),
                        "taxable_amount": round(v, 2), "gst_rate": r["gst_rate"] if r["gst_rate"] in (0.1, 0.25, 1.5, 3, 5, 12, 18, 28, 40) else usual})
        return out

    for rows in takes:
        rows = [r for r in rows if r["name"]]
        if not rows:
            continue
        for way in ("taxable", "amount", "net", "gross", "rate", "less_tax", "inclusive"):
            values = [_ways(r)[way] for r in rows]
            if all(v >= 0 for v in values) and abs(sum(values) - goal) <= max(0.06, 0.02 * len(values)) + (0.5 if way in ("net", "gross", "inclusive") else 0.0):
                kept = [(r, v) for r, v in zip(rows, values) if v > 0]
                if not kept:
                    continue
                values = [v for _, v in kept]
                values[-1] = round(values[-1] + goal - sum(values), 2)
                return made([r for r, _ in kept], values)
        if len(rows) == 1 and rows is not takes[0] or len(takes[0]) == 1:
            return made(rows[:1], [goal])
    return []


# ---------------------------------------------------------------------------- figures printed under a heading


def figures_under_headings(pages: Sequence[Page]) -> Dict[str, List[float]]:
    """{"cgst": [..], "sgst": [..], "igst": [..], "taxable": [..]}: the last figure under such a heading outside the items,
    for bills that print the tax as a small table."""
    out: Dict[str, List[float]] = {}
    for page in pages:
        for cell in page.cells:
            kind = _kind_of(cell.text)
            if kind not in ("cgst", "sgst", "igst", "taxable") or any(ch.isdigit() for ch in cell.text) or "%" in cell.text or len(cell.words) > 3:
                continue
            for c in page.below(cell, 1, reach=1.6):
                under = [w.text for w in c.words if min(w.x1, cell.x1) - max(w.x0, cell.x0) > -0.5 * cell.size] if len(c.words) > 1 else [c.text]
                found = [n for n in _nums(" ".join(under)) if n > 0]
                if len(found) == 1:
                    out.setdefault(kind, []).append(found[0])
    return out


_BESIDE = [("cgst", re.compile(r"(?i)^(?:c\W?gst|central\s*tax)\b")), ("sgst", re.compile(r"(?i)^(?:s\W?gst|utgst|state\s*(?:/\s*ut)?\s*tax)\b")),
           ("igst", re.compile(r"(?i)^(?:i\W?gst|integrated\s*tax)\b")),
           ("taxable", re.compile(r"(?i)^(?:gross\s+(?:amount|amt)|(?:total\s+)?taxable\s*(?:amount|amt|value)?|untaxed\s+amount|sub\s*-?\s*total|basic\s+amount)\W*$")),
           ("total", re.compile(r"(?i)^(?:(?:grand|invoice|bill)\s+total|total(?:\s+(?:amount|amt|payable))?|net\s+(?:amount|payable))\W*$"))]


def figures_beside_labels(pages: Sequence[Page]) -> Dict[str, List[float]]:
    """Whole-rupee amounts ("SGST (9%)    6750"): a bare figure standing in its own place to the right of its label. In running
    text such a figure could as well be a rate, a quantity or a PIN code, so the plain reading leaves it alone."""
    out: Dict[str, List[float]] = {}
    for page in pages:
        for line in page.lines:
            for i, cell in enumerate(line[:-1]):
                kind = next((k for k, rx in _BESIDE if rx.match(cell.text)), "")
                after = [c for c in line[i + 1:] if re.fullmatch(r"(?i)[\s:]*(?:rs\.?|inr|₹)?\s*\d[\d,]*(?:\.\d{1,2})?\s*(?:/-)?", c.text)]
                if kind and after and len(after) == len(line[i + 1:]):
                    value = _nums((after[-1] if kind == "total" else after[0]).text)
                    if value and value[0] >= 1:
                        out.setdefault(kind, []).append(value[0])
    return out


def biggest_figure(pages: Sequence[Page]) -> float:
    """The one amount printed clearly bigger than everything around it: on most bills that is the total."""
    found: List[Tuple[float, float]] = []
    usual = sorted(w.size for p in pages for w in p.words) or [1.0]
    middle = usual[len(usual) // 2]
    for page in pages:
        for cell in page.cells:
            sure = re.search(r"[.,₹]|(?i:rs|inr)|/-", cell.text) or (page.photo and cell.top > page.height * 0.5)       # not a PIN code or a year
            if sure and cell.size >= middle * 1.25 and re.fullmatch(r"(?i)[\s:]*(?:(?:rs\.?|inr|₹)\s*)?\d[\d, ]*(?:\.\s?\d{2})?\s*(?:/-)?", cell.text):
                found += [(cell.size, n) for n in _nums(cell.text) if n >= 10]
    if not found:
        return 0.0
    top = max(s for s, _ in found)
    values = {n for s, n in found if s >= top * 0.95}
    return values.pop() if len(values) == 1 else 0.0


# ---------------------------------------------------------------------------- several invoices in one file


def invoice_groups(pages: Sequence[Page]) -> List[List[int]]:
    """Which pages belong together: a page that shows another invoice number starts another invoice. A page with no
    number, or the same one (Duplicate, Triplicate), stays with the one before."""
    groups: List[List[int]] = []
    last = ""
    for i, page in enumerate(pages):
        found = invoice_number([page])
        number = found["value"] if found["how"] in ("label", "title", "bare") else ""
        if groups and (not number or number == last):
            groups[-1].append(i)
        else:
            groups.append([i])
            last = number or last
    return groups


# ---------------------------------------------------------------------------- putting it into the reading


def improve(parsed: Dict[str, Any], pages: Sequence[Page], own: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Fill and correct a reading of purchase_reader.parse_invoice_text with what the page shows.

    own: {"name", "gstin"} of the company whose books these are, when known.
    """
    from backend import purchase_reader as pr
    if not pages or not any(p.words for p in pages):
        return parsed
    r = dict(parsed)
    notes: List[Dict[str, str]] = list(r.get("layout_notes") or [])
    sure = dict(r.get("field_confidence") or {})

    no = invoice_number(pages)
    old = str(r.get("invoice_no") or "")
    if no["value"] and (not old or (no["how"] == "label" and not old.startswith(no["value"]))):
        r["invoice_no"] = no["value"]
        sure["invoice_no"] = 0.95 if no["how"] in ("label", "title") else 0.7
        if no["how"] == "order":
            notes.append(pr._w("invoice_no", "order_number_used", "warn", "No invoice number is printed on this bill. Its order number was used: check it."))
    day = invoice_date(pages)
    if day and (not r.get("invoice_date") or sure.get("invoice_date", 0) < 0.9 or day != r["invoice_date"]):
        r["invoice_date"] = day
        sure["invoice_date"] = 0.95

    seller = supplier_name(pages)
    had = str(r.get("supplier_name") or "")
    if seller and (not had or pr.name_similarity(had, seller) < 0.75 or len(seller) > len(had) or had.lower().endswith(" " + seller.lower())):
        r["supplier_name"] = seller
        r["supplier_name_source"] = "layout"
    mine = str((own or {}).get("name") or "")
    swapped = ""
    if mine and (own or {}).get("side") == "supplier" and not _nearly(r.get("supplier_name") or "", mine):
        squash = lambda t: re.sub(r"\W", "", t).lower()                            # noqa: E731
        if squash(mine)[:12] in squash(text_of(pages[:1])):                       # the books' own name is on the page: it is the seller
            swapped, r["supplier_name"] = str(r.get("supplier_name") or ""), mine
    roles = gstin_roles(pages, str(r.get("supplier_name") or ""))
    if roles["supplier"] and roles["buyer"] and roles["supplier"] != roles["buyer"]:
        r["supplier_gstin"], r["buyer_gstin"] = roles["supplier"], roles["buyer"]
    elif roles["buyer"] and not roles["supplier"]:
        if r.get("supplier_gstin") == roles["buyer"]:
            r["supplier_gstin"] = next((g for g in r.get("all_gstins") or [] if g != roles["buyer"]), "")
        r["buyer_gstin"] = roles["buyer"]
    elif roles["supplier"] and r.get("buyer_gstin") == roles["supplier"]:
        r["supplier_gstin"], r["buyer_gstin"] = roles["supplier"], next((g for g in r.get("all_gstins") or [] if g != roles["supplier"]), "")

    # the only GSTIN that could be read stands under another name than the seller's: it is the buyer's
    if r.get("supplier_gstin") and not r.get("buyer_gstin") and not roles["supplier"]:
        head = _heads_block(pages, r["supplier_gstin"])
        if head and r.get("supplier_name") and not same_name(head, r["supplier_name"]):
            r["buyer_gstin"], r["supplier_gstin"] = r["supplier_gstin"], ""

    buyer, _cell = buyer_name(pages)
    if not buyer and swapped and not pr._LETTERHEAD_NOISE.search(swapped):
        buyer = swapped
    if not buyer and r.get("buyer_gstin"):
        buyer = _top_of_block(pages, r["buyer_gstin"], str(r.get("supplier_name") or ""))
    if buyer and _cell and not signed_by(pages) and same_name(buyer, str(r.get("supplier_name") or "")):
        r["supplier_name"] = ""                                                    # the name beside "M/s" is the buyer, whoever the seller is
    if buyer and not same_name(buyer, str(r.get("supplier_name") or "")):
        r["buyer_name"] = buyer
    elif r.get("buyer_name") and not _name_in(r["buyer_name"]):
        r["buyer_name"] = ""

    place = place_of_supply(pages)
    if place and not r.get("place_of_supply"):
        r["place_of_supply"] = place

    if not r.get("line_items"):
        charges = round(sum(float(c.get("amount") or 0) for c in r.get("charges") or []), 2)
        taxable, gst = float(r.get("taxable_amount") or 0), float(r.get("total_gst") or 0)
        items = items_for(pages, taxable, gst, charges)
        less = float(r.get("discount_printed") or 0)
        if not items and less and not charges:                     # "Sub total 1,000  Discount 100  Taxable 900": the rows add up to 1,000
            items = items_for(pages, taxable, gst, -less)
            if items and len(items) > 1:
                r["charges"] = [{"label": "Discount", "amount": -less}]
            else:
                items = []
        if not items and r.get("taxable_worked_out"):                # the rows say what the unreadable taxable value was
            rows = [x for p in pages for x in item_rows(p)]
            added = round(sum(x["taxable"] or x["amount"] for x in rows), 2)
            if abs(added - taxable) <= 1.0 and (items := items_for(pages, added, gst)):
                r["taxable_amount"], r["round_off"] = added, round(float(r["grand_total"]) - added - gst, 2)
                r["taxable_worked_out"] = False
        if items:
            r["line_items"] = items
            r["items_from"] = "layout"
    r["field_confidence"] = sure
    r["layout_notes"] = notes
    return r


def _heads_block(pages: Sequence[Page], gstin: str) -> str:
    """The name right at the top of the address this GSTIN belongs to, "" when the address is laid out another way."""
    from backend import purchase_reader as pr
    name = _top_of_block(pages, gstin, "")
    return name if name and not pr._ADDRESS_WORDS.search(re.sub(r"[\[(].*?[\])]", " ", name)) and not pr._LETTERHEAD_NOISE.search(name) else ""


def _top_of_block(pages: Sequence[Page], gstin: str, not_name: str) -> str:
    """The first line of the address that ends with this GSTIN: the party's name, when no "Bill to" is printed."""
    from backend import purchase_reader as pr
    for g, page, cell in _gstin_cells(pages):
        if g != gstin:
            continue
        top, here = cell, cell
        for line in reversed(page.lines[:cell.line]):
            near = [c for c in line if abs(c.x0 - here.x0) < 1.2 * cell.size]
            if not near:
                if here.top - line[0].bottom > 1.6 * cell.size:
                    break
                continue
            if here.top - near[0].bottom > 1.6 * max(cell.size, near[0].size * 0.7):
                break
            top = here = near[0]
            if near[0].size > cell.size * 1.12:                       # the name in bigger print, or another heading: no further
                break
        for c in [top, *page.below(top, 2)]:
            name = _name_in(c.text)
            if name and not (not_name and same_name(name, not_name)):
                return _with_tail(page, c, name)
    return ""
