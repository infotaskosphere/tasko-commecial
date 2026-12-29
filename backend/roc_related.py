"""The related party note of a set of accounts, for Form AOC-2 and the AS-18 figure of AOC-4.

A ruled table is read cell by cell: the grid is found on the page, every cell is read on its own (amounts twice), and
the headings say which column is which. Read line by line, such a table loses names that wrap and digits that sit
against a rule. Where a page has no ruled table, the line reader (roc_reader_parse.parse_related_parties) still tries.

Each transaction also says whether section 188 covers it: a loan, shares or a director's pay are related party
dealings under AS-18 but are not contracts to be shown in AOC-2.
No web or database code here: the same functions can run inside the desktop software.
"""
from __future__ import annotations

import difflib
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from backend import roc_reader_parse as parse
from backend import ocr_backup

logger = logging.getLogger(__name__)

MAX_TABLE_PAGES = 6          # pages looked at from where the note begins
_NOTE = re.compile(r"related\s+part(?:y|ies)", re.I)
_NOTE_HEADING = re.compile(r"related\s+part(?:y|ies)\W{0,3}(?:transactions?|disclosures?)|list\s+of\s+related\s+part", re.I)
_OWN_HEADS = re.compile(r"name|part(?:y|ies)\b|relation|nature\s+of", re.I)
_MONEY = re.compile(r"^\(?-?\d[\d,]*(?:\.\d+)?\)?$")
_NOTHING = re.compile(r"^(?:nil|n\.?\s?a\.?|none|[-–—]+|0)$", re.I)


# ── which dealings section 188 covers ─────────────────────────────────────────

_GOODS_OR_ASSET = re.compile(r"capital\s+(?:asset|good|item|work)|fixed\s+asset|machinery|for\s+(?:goods|material|purchase)", re.I)
_OUTSIDE = (
    (r"\bloans?\b|borrow|deposit|unsecured|\bod\b|overdraft", "a loan or deposit"),
    (r"\binterest\b", "interest"),
    (r"\bshares?\b|equity|\ballot|application\s+money|share\s+capital|capital\s+(?:introduced|contribution|infusion)", "shares or capital"),
    (r"dividend", "a dividend"),
    (r"reimburs", "a reimbursement"),
    (r"guarantee|securit(?:y|ies)\s+(?:given|taken|provided)|collateral", "a guarantee or security"),
    (r"donation|written\s+off|write\s*off", "not a contract"),
    (r"sitting\s+fee|managerial\s+remuneration|director\W{0,3}s?\W{0,3}(?:remuneration|salary)|(?:remuneration|salary)\s+to\s+(?:the\s+)?director",
     "a director’s pay (section 197)"),
)


def outside_188(nature: str, relation: str = "") -> str:
    """Why section 188(1) does not cover this dealing; "" when it may, and so is asked about."""
    text = str(nature or "")
    if _GOODS_OR_ASSET.search(text):
        return ""
    for pattern, what in _OUTSIDE:
        if re.search(pattern, text, re.I):
            return what
    # a director's own salary is not an "office or place of profit"; a relative's can be
    if re.search(r"salary|remuneration", text, re.I) and re.fullmatch(r"(?i)\s*(?:whole[\s-]*time\s+|managing\s+)?(?:director|kmp|key\s+manag\w+\s+personnel)\s*", relation or ""):
        return "a director’s pay (section 197)"
    return ""


def relation_of(text: str) -> str:
    flat = re.sub(r"\s+", " ", str(text or "")).strip(" .:-|")
    # "Firm / Company": a scan reads the stroke as "ji", "hj" or "|"
    flat = re.sub(r"(?i)\b(firm|company)\s*(?:\s(?:h?j[il]?)\s|[|!\\])\s*(?=company\b|firm\b)", r"\1 / ", flat)
    low = flat.lower()
    if re.search(r"director\W{0,2}s?\W{0,2}concern|concern.*director|director.*interested", low):
        return "Concern in which director is interested"
    if low.startswith("relative"):
        return "Relative of director"
    if re.fullmatch(r"directors?", low):
        return "Director"
    return flat


# ── amounts ───────────────────────────────────────────────────────────────────

def money(text: str) -> Optional[float]:
    """A figure of one cell; 0.0 for nil or a dash; None when the cell holds no figure."""
    token = re.sub(r"\s+", "", str(text or "")).strip("|_[]{}'\"‘’“”:;*=~")
    if not token:
        return None
    if _NOTHING.match(token):
        return 0.0
    token = token.replace(",.", ".").replace(".,", ".")
    if re.fullmatch(r"\d{4,},\d{2,3}", token):          # "10126,001": no grouping leaves four digits before a comma
        token = token.replace(",", ".")
    if not _MONEY.match(token):
        return None
    try:
        value = float(re.sub(r"[^\d.]", "", token))
    except ValueError:
        return None
    return -value if token.startswith(("(", "-")) else value


# ── the grid of a scanned page ────────────────────────────────────────────────

def _level(raw: bytes, page: parse.Page):
    from PIL import Image
    image = parse.render_page(raw, page.number, page.turned, page.size)
    angle = parse._skew(image)
    return image.rotate(angle, resample=Image.BICUBIC, fillcolor=255) if angle else image


def _boxes(image) -> List[Tuple[Tuple[int, int, int, int], List[Tuple[int, int, int, int]]]]:
    """[(table box, its cells)] as (left, top, right, bottom), from the ruled lines of the page."""
    import cv2
    import numpy as np

    page = np.asarray(image)
    height, width = page.shape
    dark = cv2.adaptiveThreshold(page, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    across = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, width // 30), 1)))
    down = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(25, height // 60))))
    grid = cv2.dilate(across | down, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=2)
    count, _, stats, _ = cv2.connectedComponentsWithStats(grid, 8)
    tables = []
    for i in range(1, count):
        x, y, w, h = (int(v) for v in stats[i][:4])
        if w < width * 0.4 or h < 80:
            continue
        holes = 255 - grid[y:y + h, x:x + w]
        number, _, inner, _ = cv2.connectedComponentsWithStats(holes, 4)
        cells = []
        for j in range(1, number):
            cx, cy, cw, ch = (int(v) for v in inner[j][:4])
            if cw > 25 and ch > 18 and cx > 0 and cy > 0 and cx + cw < w and cy + ch < h:
                cells.append((x + cx, y + cy, x + cx + cw, y + cy + ch))
        if len(cells) >= 6:
            tables.append(((x, y, x + w, y + h), cells))
    return sorted(tables, key=lambda t: t[0][1])


def _cluster(values: List[int], near: int = 18) -> List[Tuple[int, int]]:
    """[(position, how many)] of values that lie close together."""
    groups: List[List[int]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= near:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [(int(sum(g) / len(g)), len(g)) for g in groups]


def _picture(image, box: Tuple[int, int, int, int], scale: int = 3):
    from PIL import Image
    crop = image.crop((box[0] + 2, box[1] + 1, max(box[0] + 3, box[2] - 2), max(box[1] + 2, box[3] - 1)))
    crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    padded = Image.new("L", (crop.width + 60, crop.height + 60), 255)
    padded.paste(crop, (30, 30))
    return padded


def _words(image, box) -> List[Tuple[float, float, str, float]]:
    """(y on the page, x, word, confidence) of one cell."""
    import pytesseract
    data = pytesseract.image_to_data(_picture(image, box), config="--psm 6", output_type=pytesseract.Output.DICT, timeout=60)
    found = []
    for i, text in enumerate(data["text"]):
        text = (text or "").strip()
        if text and re.search(r"[A-Za-z0-9\-–]", text):
            found.append((box[1] + (data["top"][i] + data["height"][i] / 2 - 30) / 3, data["left"][i] / 3, text, float(data["conf"][i])))
    return found


def _figure(image, box, first: str) -> Tuple[str, bool]:
    """A figure cell read again, digits only. When the two readings differ, a third settles it, and it is marked."""
    import pytesseract
    digits = "--psm {} -c tessedit_char_whitelist=0123456789.,()-"
    again = pytesseract.image_to_string(_picture(image, box, 4), config=digits.format(7), timeout=60).strip()
    one, two = money(first), money(again)
    if one is not None and (one == two or (two is None and _NOTHING.match(re.sub(r"\s", "", first)))):
        return first, True
    third = pytesseract.image_to_string(_picture(image, box, 5), config=digits.format(6), timeout=60).strip()
    three = money(third)
    if three is not None and three in (one, two):
        return (first if three == one else again), False
    return (first if one is not None else again if two is not None else first), False


def _reading_order(words: list) -> list:
    """Line by line, then left to right: the words of one line need not sit at quite the same height."""
    lines: List[list] = []
    for word in sorted(words, key=lambda w: w[0]):
        if lines and word[0] - lines[-1][-1][0] <= 14:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [word for line in lines for word in sorted(line, key=lambda w: w[1])]


def _scanned_grid(image, cells: List[Tuple[int, int, int, int]]) -> Optional[Dict[str, Any]]:
    """The cells as rows and columns: {"columns": [(left, right)], "rows": [[text]], "sure": [[bool]]}."""
    lefts = [edge for edge, n in _cluster([c[0] for c in cells]) if n >= 2]
    if len(lefts) < 3:
        return None
    right = max(c[2] for c in cells)
    columns = list(zip(lefts, lefts[1:] + [right]))
    column_of = lambda x: next((i for i, (a, b) in enumerate(columns) if a - 12 <= x < b - 12), len(columns) - 1)
    tops = [edge for edge, n in _cluster([c[1] for c in cells if column_of(c[0]) >= 1]) if n >= 2]
    if len(tops) < 2:
        return None
    bands = list(zip(tops, tops[1:] + [max(c[3] for c in cells) + 1]))
    words: Dict[Tuple[int, int], List[Tuple[float, float, str, float]]] = {}
    boxes: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
    for cell in cells:
        spans = [i for i, (a, b) in enumerate(bands) if cell[1] - 10 <= (a + b) / 2 <= cell[3] + 10]
        covers = [i for i, (a, b) in enumerate(columns) if cell[0] - 10 <= (a + b) / 2 <= cell[2] + 10]
        if not spans or not covers:
            continue
        found = _words(image, cell)
        parts: Dict[int, list] = {}
        for word in found:
            band = min(spans, key=lambda i: abs(word[0] - min(max(word[0], bands[i][0]), bands[i][1])))
            parts.setdefault(band, []).append(word)
        if len(spans) > 1 and len(parts) == 1:          # one entry standing for several rows
            parts = {i: next(iter(parts.values())) for i in spans}
        for band in spans:
            for column in covers:                      # a heading over several columns belongs to each
                words.setdefault((band, column), []).extend(parts.get(band, []))
                boxes.setdefault((band, column), (columns[column][0], max(cell[1], bands[band][0]), min(cell[2], columns[column][1]),
                                                  min(cell[3], bands[band][1])))
    rows, sure = [], []
    for band in range(len(bands)):
        row, certain = [], []
        for column in range(len(columns)):
            inside = _reading_order(words.get((band, column), []))
            row.append(" ".join(w[2] for w in inside))
            certain.append(min((w[3] for w in inside), default=100) >= 60)
        rows.append(row)
        sure.append(certain)
    return {"columns": columns, "rows": rows, "sure": sure, "boxes": boxes}


def _digital_grids(raw: bytes, number: int) -> List[Dict[str, Any]]:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        tables = pdf.pages[number - 1].extract_tables()
    out = []
    for table in tables:
        rows = [[re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row] for row in table]
        if rows and len(rows[0]) >= 3:
            out.append({"columns": [None] * len(rows[0]), "rows": rows, "sure": [[True] * len(row) for row in rows], "boxes": {}})
    return out


# ── what the columns are ──────────────────────────────────────────────────────

def _figure_cell(text: str) -> bool:
    flat = re.sub(r"\s", "", text)
    return money(flat) is not None and (bool(re.search(r"\d{3}|\.\d", flat)) or bool(re.fullmatch(r"(?i)nil|n\.?a\.?", flat)))


def _roles(rows: List[List[str]], start: int) -> Dict[str, int]:
    """{"name", "nature", "relation", "amount", "closing", "previous", "serial"} -> column number."""
    count = len(rows[0])
    heads = [" ".join(row[i] for row in rows[:start]).lower() for i in range(count)]
    body = [[row[i] for row in rows[start:]] for i in range(count)]
    share = lambda i, test: (sum(1 for x in body[i] if x and test(x)) / max(1, sum(1 for x in body[i] if x)))
    figures = lambda i: share(i, lambda x: money(x) is not None)
    # a column headed as an amount stays one though the scan garbled some of its cells
    numbers = [i for i in range(count) if any(body[i]) and (figures(i) >= 0.6 or (figures(i) and re.search(r"amount|outstanding|balance", heads[i], re.I)))]
    serial = next((i for i in numbers if i == 0 and share(i, lambda x: bool(re.fullmatch(r"\W*\d{1,3}\W*", x))) >= 0.6), None)
    numbers = [i for i in numbers if i != serial]
    words = [i for i in range(count) if i not in numbers and i != serial and any(body[i])]
    roles: Dict[str, int] = {} if serial is None else {"serial": serial}

    def pick(role: str, pattern: str, among: List[int]) -> None:
        for i in among:
            if i not in roles.values() and role not in roles and re.search(pattern, heads[i], re.I):
                roles[role] = i

    pick("relation", r"relation", words)
    pick("nature", r"nature|transaction|particular|description", words)
    pick("name", r"name|party|parties", words)
    # headings unreadable or missing: what the cells say
    if "relation" not in roles:
        for i in words:
            if i not in roles.values() and share(i, lambda x: bool(re.search(r"director|relative|concern|kmp|personnel|associate|subsidiar|member|holding", x, re.I))) >= 0.5:
                roles["relation"] = i
                break
    if "nature" not in roles:
        for i in words:
            if i not in roles.values() and share(i, lambda x: bool(re.search(r"loan|purchase|sale|rent|salary|share|advance|interest|remuneration|service|fee|job", x, re.I))) >= 0.5:
                roles["nature"] = i
                break
    if "name" not in roles:
        left = [i for i in words if i not in roles.values()]
        if left:
            roles["name"] = left[0]
    # the figures: by heading where it says, else in the usual order
    years = {i: max(int(y) for y in re.findall(r"20\d\d", heads[i])) for i in numbers if re.search(r"20\d\d", heads[i])}
    newest = max(years.values(), default=0)
    for i in numbers:
        head = heads[i]
        old = re.search(r"previous|prior", head) or (i in years and years[i] < newest)
        balance = re.search(r"closing|balance|outstanding", head)
        if old:
            if not balance:
                roles.setdefault("previous", i)
        elif balance:
            roles.setdefault("closing", i)
        elif re.search(r"amount|value|current|during|transaction|20\d\d", head):
            roles.setdefault("amount", i)
    if "amount" not in roles and numbers:
        roles["amount"] = numbers[0]
    rest = [i for i in numbers if i not in roles.values()]
    for role in (("closing", "previous") if len(numbers) >= 3 else ("previous",)):
        if rest and role not in roles and rest[0] > roles.get("amount", -1):
            roles[role] = rest.pop(0)
    return roles


def rows_of(grid: Dict[str, Any], image=None, carried: Optional[Dict[str, int]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int], int]:
    """(transactions, the columns found, the highest serial number printed)."""
    rows = grid["rows"]
    start = next((n for n, row in enumerate(rows) if any(_figure_cell(x) for x in row[1:])), None)
    if start is None:
        return [], {}, 0
    # a table of this note says so over its columns; "Note No. | Particulars | Amount" is some other note
    if not (carried is not None and start == 0) and not _OWN_HEADS.search(" ".join(x for row in rows[:start] for x in row)):
        return [], {}, 0
    roles = carried if carried is not None and start == 0 else _roles(rows, start)
    if "amount" not in roles or "name" not in roles or ("nature" not in roles and "relation" not in roles):
        return [], {}, 0
    out: List[Dict[str, Any]] = []
    serials = 0
    group = last_name = ""
    for n in range(start, len(rows)):
        row = rows[n]
        cell = lambda role: row[roles[role]].strip(" |_[]{}:;'\"‘’“”") if role in roles and roles[role] < len(row) else ""
        name, nature, relation = cell("name"), cell("nature"), cell("relation")
        figures: Dict[str, Optional[float]] = {}
        sure = True
        for role in ("amount", "closing", "previous"):
            text = cell(role)
            certain = True
            if text and image is not None and (n, roles[role]) in grid["boxes"] and not re.fullmatch(r"(?i)\W*(?:nil|n\.?\s?a\.?)\W*", text):
                text, certain = _figure(image, grid["boxes"][(n, roles[role])], text)
            figures[role] = money(text)
            if role == "amount":
                sure = certain and figures[role] is not None or not cell(role)
        serial = re.sub(r"\D", "", cell("serial"))
        # counted only in step ("8" misread as "9" with no 8 before it would say a row is missing)
        if serial and len(serial) < 3 and serials < int(serial) <= serials + 2 - (serials == 0):
            serials = int(serial)
        if re.match(r"(?i)\W*(?:grand\s+)?total\b", name or nature):
            continue
        if figures["amount"] is None and not any(v for v in figures.values()):
            # a figure the scan could not make out is kept and asked for, not dropped with its row
            if not (name and nature and re.search(r"\d", cell("amount"))):
                if name and not nature:              # a heading inside the table: "Loans taken"
                    group = name
                continue
        nature = nature or group
        name = name or (last_name if nature else "")
        name = re.sub(r"^(?:M/s\.?|Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?)\s+", "", name, flags=re.I).strip(" .,-")
        letters = len(re.sub(r"[^A-Za-z]", "", name))
        if letters < 3 or letters <= len(re.sub(r"\D", "", name)) or not nature:
            continue
        last_name = name
        if not figures["amount"] and sure:          # only a balance brought forward: no transaction this year
            continue
        out.append({"party": name, "relation": relation_of(relation), "nature": re.sub(r"\s+", " ", nature).strip(),
                    "amount": abs(figures["amount"] or 0.0), "closing": figures["closing"], "sure": bool(sure)})
    return out, roles, serials


# ── the note ──────────────────────────────────────────────────────────────────

_LIST_HEADING = re.compile(r"^\W*(?:(?:[ivx]+|[a-h]|\d{1,2})\s*[).]\s*)?(?:(?P<director>management\s*/?\s*directors?|board\s+of\s+directors)|"
                           r"(?P<concern>(?:concerns?|entities|enterprises?|companies|firms?)\s+(?:in|over)\s+which.*))\s*:?\s*$", re.I)
_LISTED = re.compile(r"^\W{0,3}\(?[a-z0-9]{1,2}\s*[).}\]]\s*(.+)$", re.I)


def listed_parties(pages: List[parse.Page]) -> Dict[str, str]:
    """"i) List of related parties": the names under each heading, with the relationship the heading gives."""
    out: Dict[str, str] = {}
    relation = ""
    for line in parse._all_lines(pages):
        text = re.sub(r"\s+", " ", line.text).strip()
        heading = _LIST_HEADING.match(text)
        if heading:
            relation = "Director" if heading["director"] else "Concern in which director is interested"
            continue
        if relation:
            item = _LISTED.match(text)
            name = re.sub(r"^(?:M/s\.?|Mr\.?|Mrs[.,]?|Ms\.?|Shri|Smt\.?)\s+", "", item[1], flags=re.I).strip(" .,;:") if item else ""
            if name and len(name) <= 90 and not re.search(r"\d{3}|related\s+part", name, re.I):
                out.setdefault(name, relation)
            elif text and not item:
                relation = ""
    return out


def alike(a: str, b: str) -> float:
    bare = lambda s: re.sub(r"[^a-z0-9]", "", s.lower().replace("private", "pvt").replace("limited", "ltd"))
    return difflib.SequenceMatcher(None, bare(a), bare(b)).ratio()


def _known(name: str, names: List[str]) -> str:
    """The same party as written elsewhere in the note, or as it stands."""
    best = max(names, key=lambda other: alike(name, other), default="")
    return best if best and alike(name, best) >= 0.85 else name


def _one_spelling(rows: List[Dict[str, Any]], said: str = "") -> None:
    """One party printed on several rows is written one way: as most of its rows were read, then as the rest of the
    report writes it."""
    said = re.sub(r"\s+", " ", said).lower()
    names = [r["party"] for r in rows]
    for row in rows:
        same = [n for n in names if alike(n, row["party"]) >= 0.92]
        row["party"] = max(same, key=lambda n: (same.count(n), said.count(n.lower())))


def _from_line(page: parse.Page, row: Dict[str, Any]) -> Optional[float]:
    """The figure at the end of the one line of the page that names this party and dealing."""
    bare = lambda t: re.sub(r"[^a-z]", "", t.lower())
    hits = [x.text.rstrip(" |]") for x in page.lines
            if bare(row["party"]) in bare(x.text) and bare(row["nature"]) in bare(x.text)]
    m = re.search(r"\s(\d[\d,]*(?:\.\d+)?)$", hits[0]) if len(hits) == 1 else None
    return money(m[1]) if m else None


_LOOSE_PAGE = re.compile(r"nature\s*of\s*trans|related\s+p[a-z]{2,4}(?:ies|es|y)\b", re.I)


def _loose_grid(lines: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A table whose ruled lines could not be made out (a faint scan), laid out from where the backup reader saw each
    entry: the headings give the columns, entries level with each other are one row."""
    anchor = next((x for x in lines if len(x["text"]) < 30 and re.search(r"relation", x["text"], re.I)), None)
    if anchor is None:
        return None
    middle = lambda x: (x["box"][1] + x["box"][3]) / 2
    tall = anchor["box"][3] - anchor["box"][1]
    heading = [x for x in lines if -1.2 * tall <= middle(x) - middle(anchor) <= 0.8 * tall
               and not re.search(r"(?i)\bnote\b|\brs\b|hundred|thousand|lakh", x["text"])]
    columns: List[List[int]] = []
    for x in sorted(heading, key=lambda x: x["box"][0]):
        left, right = x["box"][0], x["box"][2]
        if columns and left < columns[-1][1] - 5:                   # a heading on two lines
            columns[-1][1] = max(columns[-1][1], right)
        else:
            columns.append([left, right])
    if len(columns) < 3:
        return None
    # figures sit against the right of their column, often well past a short heading
    figure = [any(re.search(r"amount|value|balance|outstanding", h["text"], re.I) and h["box"][0] < c[1] and h["box"][2] > c[0]
                  for h in heading) for c in columns]
    edges = [b[0] - 4 if figure[i] else (a[1] + b[0]) / 2 for i, (a, b) in enumerate(zip(columns, columns[1:]))]
    column_of = lambda px: sum(px > e for e in edges)
    in_column = lambda x: column_of((x["box"][0] + x["box"][2]) / 2)
    rows = [[" ".join(x["text"] for x in sorted(heading, key=middle) if in_column(x) == i) for i in range(len(columns))]]
    boxes: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
    level = None
    for x in sorted((x for x in lines if middle(x) > max(h["box"][3] for h in heading)), key=middle):
        left, top, right, bottom = x["box"]
        # the table ends at the next note, a total, or writing that runs across the columns
        if re.match(r"(?i)\W*(?:note|total)", x["text"]) or column_of(right - 10) - column_of(left + 10) > 1:
            break
        if level is not None and middle(x) - level > 3 * (bottom - top):
            break
        if level is None or middle(x) - level > 0.5 * (bottom - top):
            rows.append([""] * len(columns))
            level = middle(x)
        column = in_column(x)
        rows[-1][column] = f"{rows[-1][column]} {x['text']}".strip()
        boxes[(len(rows) - 1, column)] = (left - 4, top - 2, right + 4, bottom + 2)
    if len(rows) < 2:
        return None
    return {"columns": [tuple(c) for c in columns], "rows": rows, "boxes": boxes}


def read(raw: Optional[bytes], pages: List[parse.Page]) -> Dict[str, Any]:
    """{"rows": [...], "unit": rupees in one unit of the figures or 0, "printed": rows the table numbers}."""
    at = [i for i, p in enumerate(pages) if _NOTE.search(p.text)]
    listed = listed_parties(pages)
    rows: List[Dict[str, Any]] = []
    unit, printed, seen = 0, 0, set()
    if raw and at:
        # the note itself first: "related party" is also said by the audit report, the policies and the borrowings note
        near = [i for i in range(len(pages)) if any(0 <= i - n <= 1 for n in at)]
        headed = [i for i in near if _NOTE_HEADING.search(pages[i].text)]
        wanted = sorted(dict.fromkeys(headed + [i + 1 for i in headed if i + 1 < len(pages)] + near),
                        key=lambda i: (not any(0 <= i - n <= 1 for n in headed), i))[:MAX_TABLE_PAGES]
        wanted.sort()
        carried: Optional[Dict[str, int]] = None
        for i in wanted:
            page = pages[i]
            try:
                image = None
                if page.scanned:
                    image = _level(raw, page)
                    grids = [g for g in (_scanned_grid(image, cells) for _, cells in _boxes(image)) if g]
                else:
                    grids = _digital_grids(raw, page.number)
                for grid in grids:
                    found, roles, serials = rows_of(grid, image, carried if carried and len(grid["columns"]) > max(carried.values()) else None)
                    # a table counts when it is about the related parties: its page says so, or it carries a known name
                    if not found or not (i in at or carried):
                        continue
                    if listed and i not in at and not any(_known(r["party"], list(listed)) in listed for r in found):
                        continue
                    carried, printed = roles, max(printed, serials)
                    for row in found:
                        row["page"] = page.number
                        if not row["amount"] and not row["sure"] and page.scanned:
                            row["amount"] = _from_line(page, row) or 0.0       # still to be checked by a person
                        rows.append(row)
                    if i not in seen:
                        seen.add(i)
                        unit = unit or parse.unit_said(page.text)
            except Exception as exc:                # the line reader still has its turn
                logger.warning("roc related: page %s: table not read: %s", page.number, exc)
    if raw and not rows:            # nothing from the ruled tables: look again where a scan shows such a table
        for page in [p for p in pages if p.scanned and _LOOSE_PAGE.search(p.text)][:3]:
            try:
                lines = ocr_backup.read([_level(raw, page)])[0]
                grid = _loose_grid(lines)
                if not grid:
                    continue
                found, _, serials = rows_of(grid)
                for row in found:
                    row["page"], row["sure"] = page.number, False      # a faint scan: each is checked against the page
                    rows.append(row)
                if found:
                    printed = max(printed, serials)
                    unit = unit or parse.unit_said(" ".join(x["text"] for x in lines))
            except Exception as exc:
                logger.warning("roc related: page %s: table not laid out: %s", page.number, exc)
    _one_spelling(rows, " ".join(p.text for p in pages))
    for row in rows:                  # the list of parties gives a relationship the table leaves out
        row["relation"] = row["relation"] or listed.get(_known(row["party"], list(listed)), "")
    return {"rows": rows, "unit": unit, "printed": printed, "listed": listed}
