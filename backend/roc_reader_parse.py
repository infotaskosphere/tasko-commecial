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
import subprocess
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_PAGES = 60
DPI = 200
SURE = 80                      # a word Tesseract scores below this is put to the person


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

def render_page(raw: bytes, number: int, turned: int = 0):
    """One page as a greyscale picture, turned the same way it was read."""
    from pdf2image import convert_from_bytes
    image = convert_from_bytes(raw, dpi=DPI, first_page=number, last_page=number, grayscale=True, thread_count=1)[0]
    return image.rotate(-turned, expand=True) if turned else image


def _orientation(image) -> int:
    """Degrees to turn the picture clockwise so that the text stands upright."""
    try:
        import pytesseract
        info = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT, timeout=60)
        return int(info.get("rotate") or 0) if float(info.get("orientation_conf") or 0) >= 2 else 0
    except Exception:
        return 0                 # a page with too little text has no orientation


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


def _ocr_lines(image, number: int) -> List[Line]:
    import pytesseract
    data = pytesseract.image_to_data(_without_rules(image), config="--psm 6", output_type=pytesseract.Output.DICT, timeout=120)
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


def _text_lines(pdf_page, number: int) -> List[Line]:
    scale = DPI / 72
    rows: List[List[dict]] = []
    for w in sorted(pdf_page.extract_words(keep_blank_chars=False), key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0]["top"] - w["top"]) <= 3:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [Line(number, [Word(w["text"], 100.0, (int(w["x0"] * scale), int(w["top"] * scale),
                                                 int(w["x1"] * scale), int(w["bottom"] * scale)))
                          for w in sorted(row, key=lambda w: w["x0"])]) for row in rows]


def read_pdf(raw: bytes, progress: Optional[Callable[[int, int], None]] = None) -> List[Page]:
    import pdfplumber
    pages: List[Page] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        total = min(len(pdf.pages), MAX_PAGES)
        for index in range(total):
            number = index + 1
            sheet = pdf.pages[index]
            if len(re.sub(r"\s+", "", sheet.extract_text() or "")) >= 80:
                pages.append(Page(number, _text_lines(sheet, number), scanned=False))
            else:
                try:
                    image = render_page(raw, number)
                    turned = _orientation(image)
                    if turned:
                        image = image.rotate(-turned, expand=True)
                    pages.append(Page(number, _ocr_lines(image, number), scanned=True, turned=turned))
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    logger.warning("roc reader: page %s could not be read: %s", number, exc)
                    pages.append(Page(number, [], scanned=True))
            sheet.close()                # or every page's content stays in memory until the end
            if progress:
                progress(number, total)
    return pages


# ── small parsers ──────────────────────────────────────────────────────────────

CIN_RE = re.compile(r"\b[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
TAN_RE = re.compile(r"\b[A-Z]{4}\d{5}[A-Z]\b")
UDIN_RE = re.compile(r"UDIN\s*(?:No\.?)?\s*[:\-]?\s*((?:\d ?){7}\d(?: ?[A-Z0-9]){10})(?![A-Z0-9])", re.I)   # a scan may space it out
FRN_RE = re.compile(r"(?:FRN|F\.R\.N\.?|Firm(?:'s)?\s*Reg(?:istration|n)?\.?\s*(?:No\.?|Number))\s*[:\-.]?\s*(\d{6,7}\s?[A-Z])\b", re.I)
MEM_RE = re.compile(r"(?:MRN|M\.?\s?No\.?|Mem(?:bership)?\.?\s*(?:No\.?|Number))\s*[:\-.]?\s*(\d{6})\b", re.I)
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
                  lambda m: m[1] + m[2] + m[3] if len(m[2] + m[3]) == 6 else m[0], text)


def _most_common(found: List[Found]) -> Optional[Found]:
    """The reading seen most often; among equals, the surest."""
    if not found:
        return None
    values = [f.value for f in found]
    best = max(found, key=lambda f: (values.count(f.value), f.conf))
    others = sorted({str(v) for v in values if v != best.value})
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


# ── auditor's report ──────────────────────────────────────────────────────────

def parse_audit_report(pages: List[Page]) -> Dict[str, Any]:
    whole = re.sub(r"\s+", " ", " ".join(p.text for p in pages))
    out: Dict[str, Any] = {"has_report": bool(re.search(r"independent\s+auditor[’'`]?s[’'`]?\s+report", whole, re.I))}
    squash = lambda s: re.sub(r"\s", "", s).upper()
    for key, pattern, clean, prepare in (
        ("cin", CIN_RE, squash, _squash_cin), ("udin", UDIN_RE, squash, lambda s: s),
        ("frn", FRN_RE, squash, lambda s: s), ("membership_no", MEM_RE, squash, lambda s: s),
    ):
        best = _most_common(_scan(pages, pattern, clean, prepare))
        if best:
            out[key] = best

    m = re.search(r"to\s+the\s+members\s+of\s+([A-Z0-9&.,'() \-]{3,90}?\b(?:PRIVATE\s+LIMITED|LIMITED|LTD\.?))",
                  whole, re.I)
    if m:
        line = next((x for x in _all_lines(pages) if m[1].split()[0] in x.text), None)
        if line:
            out["company_name"] = Found.at(m[1].strip().upper(), line, m[1].split()[0])
    lines = _all_lines(pages)
    pieces = [_columns(line) for line in lines]
    for parts in pieces:
        for part in parts:
            m = re.search(r"\b[Ff][Oo][Rr],?\s+(?:M/[Ss]\.?\s*)?"
                          r"([A-Z][A-Za-z&. ]*?(?:(?:&|\b(?:and|AND))\s*(?:Co|CO)\b\.?|ASSOCIATES|Associates|\bLLP))",
                          part.text)
            if m and "firm_name" not in out:
                name = re.split(r"\b[Ff][Oo][Rr]\s+", m[1])[-1]
                out["firm_name"] = Found.at(name.strip().upper(), part, name)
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
                addresses.append(Found.at(re.sub(r"^.*?Registered Office\s*:\s*", "", text, flags=re.I), near, text))
                break
    if addresses:
        out["registered_office_address"] = max(addresses, key=lambda a: a.conf)

    signed, places = [], []
    for line in lines:
        m = re.search(r"\bDate\s*[:\-]\s*(.+)", line.text)
        if m and slash_date(m[1]):
            signed.append(Found.at(slash_date(m[1]), line, DATE_RE.search(m[1])[0]))
        m = re.search(r"\bPlace\s*[:\-]\s*([A-Za-z]+)", line.text)
        if m:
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
        out["emphasis_of_matter"] = Found(bool(re.search(r"emphasis of matter", low)))
        m = re.search(r"Auditor'?s?.{0,3}\s*Report\)? Order,?\s*(20\d\d)", whole, re.I)
        if m:
            out["caro_year"] = Found(m[1])
        out["caro_applies"] = Found(not re.search(r"(?:order|caro)[^.]{0,200}?(?:is\s+)?not\s+applicable", low))

    directors: Dict[str, Dict[str, Any]] = {}
    for found in _scan(pages, DIN_RE):
        directors.setdefault(found.value, {"din": found})
    out["directors"] = list(directors.values())
    return out


# ── financial statements ──────────────────────────────────────────────────────

AMOUNT_RE = re.compile(r"^[\[\(|]?-?(?:\d{1,3}(?:,\d{2,3})*|\d+)(?:\.\d{1,2})?[\)\]|}]?\.?$")
DASH_RE = re.compile(r"^[-–—_]+$")

# key: (statement, label pattern). The first matching line of the right statement wins.
ROWS: Dict[str, Tuple[str, str]] = {
    "share_capital": ("bs", r"^share\s*capital"),
    "reserves": ("bs", r"^(?:reserves\s*(?:and|&)\s*surplus|surplus\b|other\s*equity)"),
    "long_term_borrowings": ("bs", r"^long[\s-]*term\s*borrowings"),
    "deferred_tax_liability": ("bs", r"^deferred\s*tax\s*liabilit"),
    "other_long_term_liabilities": ("bs", r"^other\s*long[\s-]*term\s*liabilities"),
    "long_term_provisions": ("bs", r"^long[\s-]*term\s*provisions"),
    "short_term_borrowings": ("bs", r"^short[\s-]*term\s*borrowings"),
    "payables_msme": ("bs", r"(?:total\s*)?ou[t]?standing\s*dues\s*of\s*micro"),
    "payables_other": ("bs", r"ou[t]?standing\s*dues\s*of\s*creditors\s*other"),
    "other_current_liabilities": ("bs", r"^other\s*current\s*liabilities"),
    "short_term_provisions": ("bs", r"^short[\s-]*term\s*provisions"),
    "ppe": ("bs", r"^(?:property,?\s*plant\s*(?:and|&)\s*equipment(?!\s*and\s*intangible)|tangible\s*assets)"),
    "intangibles": ("bs", r"^intangible\s*assets(?!\s*under)"),
    "cwip": ("bs", r"^capital\s*work"),
    "non_current_investments": ("bs", r"^non[\s-]*current\s*investments"),
    "deferred_tax_asset": ("bs", r"^deferred\s*tax\s*assets"),
    "long_term_loans": ("bs", r"^long[\s-]*term\s*loans"),
    "other_non_current_assets": ("bs", r"^other\s*non[\s-]*current\s*assets"),
    "current_investments": ("bs", r"^current\s*investments"),
    "inventories": ("bs", r"^inventories"),
    "trade_receivables": ("bs", r"^trade\s*receivables"),
    "cash": ("bs", r"^cash\s*(?:and|&)\s*(?:cash\s*equivalents|bank)"),
    "short_term_loans": ("bs", r"^short[\s-]*term\s*loans"),
    "other_current_assets": ("bs", r"^other\s*current\s*assets"),
    "revenue": ("pl", r"^(?:[ivx]+\.?\s*)?revenue\s*from\s*operations"),
    "other_income": ("pl", r"^(?:[ivx]+\.?\s*)?other\s*income"),
    "total_income": ("pl", r"^total\s*(?:income|revenue)"),
    "total_expenses": ("pl", r"^total\s*expenses"),
    "exceptional": ("pl", r"^exceptional\s*items"),
    "prior_period": ("pl", r"^prior[\s-]*period"),
    "profit_before_tax": ("pl", r"^(?:[ivx]+\.?\s*)?profit\s*(?:/\s*\(?loss\)?\s*)?before\s*tax"),
    "current_tax": ("pl", r"^(?:\(?\w{1,3}\)?\s+)?current\s*tax"),
    "deferred_tax": ("pl", r"^(?:\(?\w{1,3}\)?\s+)?deferred\s*tax"),
    "earlier_tax": ("pl", r"(?:short|excess).{0,30}provision.{0,50}(?:prior|earlier|previous)\s*(?:years?|periods?)"
                          r"|\btax(?:es|ation)?\b.{0,30}(?:prior|earlier)\s*years?"),
    "profit_after_tax": ("pl", r"^(?:[ivx]+\.?\s*)?profit\s*(?:/\s*\(?loss\)?\s*)?(?:for\s*the\s*(?:period|year)(?!\s*from)|after\s*tax)"),
}
LIABILITIES = ["share_capital", "reserves", "long_term_borrowings", "deferred_tax_liability",
               "other_long_term_liabilities", "long_term_provisions", "short_term_borrowings", "payables_msme",
               "payables_other", "other_current_liabilities", "short_term_provisions"]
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


def split_row(line: Line, columns: int) -> Tuple[str, List[Tuple[float, float]]]:
    """A statement line as its label and its (amount, confidence) columns, current year first."""
    cells: List[Word] = []
    for w in line.words:
        if w.text in ("|", "]", "[") or re.fullmatch(r"[.,;:’‘'\"`°]+", w.text):   # specks of a scan
            continue
        if re.fullmatch(r"\d+:\d{2}", w.text):               # a decimal point read as a colon
            w = Word(w.text.replace(":", "."), min(w.conf, 50), w.box)
        if w.text.startswith(",") and cells and re.fullmatch(r"-?\d{1,3}", cells[-1].text):
            first = cells.pop()
            w = Word(first.text + w.text, min(first.conf, w.conf), (first.box[0], w.box[1], w.box[2], w.box[3]))
        cells.append(w)
    tail: List[Word] = []
    while cells and amount(cells[-1].text) is not None:
        tail.insert(0, cells.pop())
    while len(tail) > columns and any(w.text in ("_", "__") for w in tail):   # a smudge between two columns
        tail.remove(next(w for w in tail if w.text in ("_", "__")))
    # a small whole number in front of the amounts is the note number
    if tail and re.fullmatch(r"\d{1,2}(?:\.\d)?", tail[0].text) and (len(tail) > columns or not cells == []):
        if len(tail) > 1:
            tail = tail[1:]
        else:
            tail = []
    label = re.sub(r"^[^A-Za-z(]+", "", " ".join(w.text for w in cells)).strip(" |:-")
    label = re.sub(r"^(?:\(\w{1,3}\)|[IVX]+\.)\s*", "", label)          # "(a) Share capital", "I. Revenue …"
    return label, [(amount(w.text), w.conf) for w in tail[-columns:]]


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
    return found


def parse_financials(pages: List[Page]) -> Dict[str, Any]:
    where = statement_pages(pages)
    whole = " ".join(p.text for p in where["bs"] + where["pl"]) or " ".join(p.text for p in pages[:30])
    m = (re.search(r"\b(?:in|amounts?\s*in)\b[^\n]{0,20}?\b(hundred|thousand|lakh|lac|crore|million)s?\b", whole, re.I)
         or re.search(r"\b(hundred|thousand|lakh|lac|crore|million)s?\b", whole, re.I))
    word = m[1].lower() if m else ""
    if not word:       # written as figures instead: (₹ in '000), Rs. in 00
        zeros = re.search(r"(?:₹|\brs\b\.?|\binr\b|\brupees\b|\bamounts?\b)\s*(?:in\s*)?['’‘`]?\s*(000|00)(?:['’]?s\b|(?![\d,.]))", whole, re.I)
        word = {"000": "thousand", "00": "hundred"}[zeros[1]] if zeros else ""
    word = "lakh" if word == "lac" else word
    out: Dict[str, Any] = {"unit": UNITS[word] if word else 1, "unit_name": (word.title() + "s") if word else "Rupees",
                           "rows": {}, "has_statements": bool(where["bs"] or where["pl"])}
    # two year columns? read it from the headings, and failing that from how most rows are laid out
    years = re.findall(r"31\W{0,3}(?:s?t\b)?[\s./-]{0,3}(?:03|march)\b[\s.,/-]*(20\d\d)", whole, re.I)
    widths = [len(v) for v in (split_row(line, 2)[1] for page in where["bs"] + where["pl"] for line in page.lines) if v]
    columns = 2 if len(set(years)) > 1 or (widths and sum(n == 2 for n in widths) * 2 > len(widths)) else 1
    out["columns"] = columns

    # accounts printed to two decimals: a bare "325" among them is 3.25 with its point lost
    printed = [w.text for page in where["bs"] + where["pl"] for line in page.lines for w in line.words if amount(w.text) is not None]
    decimals = sum(bool(re.search(r"\d\.\d{2}\)?$", t)) for t in printed)
    paise = decimals >= 6 and decimals * 2 > sum(bool(re.search(r"\d{2}", t)) and not re.fullmatch(r"\(?20\d\d\)?", t) for t in printed)

    totals: List[Dict[str, Any]] = []
    for kind in ("bs", "pl"):
        for page in where[kind]:
            before = ""
            for line in page.lines:
                label, values = split_row(line, columns)
                if paise and values:
                    lost = [w.text for w in line.words if re.fullmatch(r"\(?\d{3,}\)?", w.text)]
                    values = [(v / 100, min(c, 40)) if any(amount(t) == v for t in lost) else (v, c) for v, c in values]
                # "… creditors other than micro enterprises and small" / "enterprises 12.00": one label on two lines
                if values and before and re.fullmatch(r"(?:small\s*)?enterprises", label, re.I):
                    label = f"{before} {label}"
                before = "" if values else label
                if kind == "bs" and re.match(r"^total\b", label or line.text, re.I) and values and not re.search(r"ou[t]?standing", label, re.I):
                    totals.append({"line": line, "values": values})
                if not values:
                    continue
                for key, (statement, pattern) in ROWS.items():
                    if statement == kind and key not in out["rows"] and re.search(pattern, label, re.I):
                        out["rows"][key] = {"current": Found(values[0][0], values[0][1], page.number, line.box),
                                            "previous": Found(values[1][0], values[1][1], page.number, line.box)
                                            if len(values) > 1 else None}
    out["totals"] = [{"current": Found(t["values"][0][0], t["values"][0][1], t["line"].page, t["line"].box)} for t in totals]
    return out


def check_financials(fin: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Re-adds the statements. A misread figure shows up here even when the reader felt sure of it."""
    rows = fin.get("rows") or {}
    problems: List[Dict[str, Any]] = []
    value = lambda k: rows[k]["current"].value if k in rows else 0.0

    def compare(key: str, label: str, printed: Found, added: float, tolerance: float = 2.0):
        if abs(printed.value - added) > tolerance:
            problems.append({"key": key, "label": label, "printed": printed, "added": round(added, 2)})

    totals = fin.get("totals") or []
    if totals:
        for side, keys, printed in (("liabilities", LIABILITIES, totals[0]["current"]),
                                    ("assets", ASSETS, totals[-1]["current"])):
            compare(f"total_{side}", f"Balance sheet total ({side})", printed, sum(value(k) for k in keys))
    if "total_income" in rows and "other_income" in rows and "revenue" in rows:
        compare("total_income", "Total income", rows["total_income"]["current"], value("revenue") + value("other_income"))
    if "profit_before_tax" in rows and "total_expenses" in rows:
        income = value("total_income") or value("revenue") + value("other_income")
        compare("profit_before_tax", "Profit before tax", rows["profit_before_tax"]["current"],
                income - value("total_expenses") - value("exceptional") - value("prior_period"))
    if "profit_after_tax" in rows and "profit_before_tax" in rows:
        compare("profit_after_tax", "Profit after tax", rows["profit_after_tax"]["current"],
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
        if m and not re.search(r"number|shares|total|particular|amount|year|capital|profit|loss|dividend|opening|closing|balance|reserve|surplus", m[1], re.I):
            name = m[1].strip().upper()
            holders.setdefault(name, {"name": name, "shares": Found.at(int(m[2].replace(",", "")), line, m[2])})
    return list(holders.values())


# ── related parties (the note to the accounts) → Form AOC-2 ─────────────────────

_RELATION = re.compile(r"\s+((?:relative\s+of\s+(?:a\s+|the\s+)?(?:director|kmp)|(?:whole[\s-]*time\s+|managing\s+)?director|"
                       r"key\s+manag\w+\s+personnel|kmp|(?:associate|subsidiary|holding|sister|group)\s*(?:enterprise|company|concern|entity)?|"
                       r"enterprise\s+(?:over|in)\s+which.*|member|shareholder))\b", re.I)


def parse_related_parties(pages: List[Page]) -> List[Dict[str, Any]]:
    """This year's transactions with each related party, as the note lists them: nature, then a line for each name."""
    parties: Dict[str, str] = {}
    found: Dict[Tuple[str, str], Dict[str, Any]] = {}
    mode, nature, columns = "", "", 2
    simple = lambda s: re.sub(r"[^a-z]", "", s.lower())
    for line in _all_lines(pages):
        text = re.sub(r"\s+", " ", line.text).strip()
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
            party = next((n for n in parties if simple(n) == key or simple(n) in key or
                          difflib.SequenceMatcher(None, simple(n), key).ratio() >= 0.85), None)
            current = values[0] if len(values) == columns else None
            if party is None or current is None or not current[0]:
                continue
            row = found.setdefault((party, nature), {"party": party, "relation": parties[party], "nature": nature,
                                                     "amount": 0.0, "conf": 100.0, "page": line.page})
            row["amount"] = round(row["amount"] + abs(current[0]), 2)
            row["conf"] = min(row["conf"], current[1])
    return list(found.values())
