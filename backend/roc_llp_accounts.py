"""The LLP's balance sheet and profit and loss account, read into the lines of Form 8.

Takes Word (old .doc too), Excel or PDF. Both layouts are read: two sides next to each other (liabilities | assets,
expenditure | income) and one below the other. A line that no rule places goes to "other" on its side, and is named
in a note, so nothing is lost silently; the side's total is compared with the one the sheet prints.
Runs inside the reading process (roc_reader_worker), so it loads nothing of the server.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
from typing import Any, Dict, List, Optional, Tuple

Cell = Tuple[float, str]                    # where it starts (column or points across the page), what it says

_NUMBER = re.compile(r"^(?:(?:rs\.?|₹|inr)\s*)?(\()?\s*(-)?\s*(\d[\d,]*(?:\.\d+)?|\.\d+)\s*(\))?\s*(?:/-)?\s*(dr\.?|cr\.?)?$", re.I)
_UNITS = {"hundred": 100, "thousand": 1_000, "lakh": 100_000, "lac": 100_000, "crore": 10_000_000, "million": 1_000_000}


def _amount(text: str) -> Optional[float]:
    s = text.strip()
    if s in ("-", "–", "—", "nil", "Nil", "NIL"):
        return 0.0
    m = _NUMBER.match(s)
    if not m:
        return None
    value = float(m[3].replace(",", ""))
    return -value if m[2] or (m[1] and m[4]) else value


# ── the file as rows of cells ──────────────────────────────────────────────────

def _docx_rows(raw: bytes) -> List[List[Cell]]:
    from docx import Document
    from docx.oxml.ns import qn
    body = Document(io.BytesIO(raw)).element.body
    words = lambda p: "".join((x.text or "") if x.tag == qn("w:t") else " " for x in p.iter(qn("w:t"), qn("w:tab"), qn("w:br"))).strip()
    rows: List[List[Cell]] = []
    for element in body.iterchildren():
        if element.tag == qn("w:p"):
            if words(element):
                rows.append([(0, words(element))])
        elif element.tag == qn("w:tbl"):
            for tr in element.iter(qn("w:tr")):
                cells, column = [], 0
                for tc in tr.findall(qn("w:tc")):
                    span = tc.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")
                    cells.append((column, [words(p) for p in tc.findall(qn("w:p"))]))
                    column += int(span.get(qn("w:val"))) if span is not None else 1
                # a cell that holds several lines stands for several rows of the sheet
                for i in range(max((len(lines) for _, lines in cells), default=0)):
                    row = [(c, lines[i]) for c, lines in cells if i < len(lines) and lines[i]]
                    if row:
                        rows.append(row)
    return rows


def _xlsx_rows(raw: bytes) -> List[List[Cell]]:
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    rows: List[List[Cell]] = []
    for sheet in book.worksheets[:6]:
        for row in sheet.iter_rows(max_row=400, max_col=20, values_only=True):
            cells = []
            for column, value in enumerate(row):
                if value is None or str(value).strip() == "":
                    continue
                if isinstance(value, (int, float)):
                    value = str(int(value)) if float(value).is_integer() else f"{value:.2f}"
                cells.append((column, str(value).strip()))
            if cells:
                rows.append(cells)
    return rows


def _pdf_rows(raw: bytes, progress) -> List[List[Cell]]:
    from backend import roc_reader_parse as parse
    rows: List[List[Cell]] = []
    for page in parse.read_pdf(raw, progress)[:12]:
        for line in page.lines:
            cells: List[Cell] = []
            last = None                                   # right edge of the word before
            for word in line.words:
                text = word.text.strip("|[]")
                if not text:
                    continue
                left, right = word.box[0], word.box[2]
                height = max(word.box[3] - word.box[1], 6)
                joins = (cells and last is not None and left - last < height * 1.2
                         and _amount(text) is None and _amount(cells[-1][1]) is None)
                if joins:
                    cells[-1] = (cells[-1][0], f"{cells[-1][1]} {text}")
                else:
                    cells.append((left, text))
                last = right
            if cells:
                rows.append(cells)
    return rows


def rows_of(name: str, raw: bytes, progress=None) -> List[List[Cell]]:
    kind = os.path.splitext(name.lower())[1]
    if kind == ".docx":
        return _docx_rows(raw)
    if kind in (".xlsx", ".xlsm"):
        return _xlsx_rows(raw)
    if kind == ".doc":
        from backend.docmatic import to_pdf
        with tempfile.TemporaryDirectory(prefix="llp-doc-") as folder:
            path = os.path.join(folder, "accounts.doc")
            with open(path, "wb") as fh:
                fh.write(raw)
            to_pdf.check_office(path, name)
            with open(to_pdf.soffice(path, ".doc", "docx", folder), "rb") as fh:
                return _docx_rows(fh.read())
    return _pdf_rows(raw, progress)


# ── which line of Form 8 ───────────────────────────────────────────────────────

LIABILITY = [("unsecured_loans", r"unsecured"), ("secured_loans", r"secured|term loan|bank loan|vehicle loan|car loan"),
             ("short_borrowings", r"over\s*draft|cash credit|short[ -]?term borrow"),
             ("creditors", r"creditor|trade payable|advances? (?:received )?from customer|customer'?s? advance"),
             ("prov_tax", r"provision.*tax|tax.*provision"), ("prov_contingencies", r"provision.*contingen"),
             ("prov_insurance", r"provision.*insurance"), ("prov_other", r"provision|gratuity|leave encashment|superannuation"),
             ("reserves", r"reserve|surplus|profit (?:and|&) loss|retained"),
             ("contribution", r"capital|contribution|partners?'?.{0,14}(?:fund|current account)|members?'?.{0,14}fund"),
             ("other_liabilities", r"outstanding|payable|duties|statutory|liabilit|expenses")]
ASSET = [("depreciation", r"depreciation|amorti[sz]ation"),
         ("gross_fixed", r"fixed asset|gross block|plant|machinery|furniture|fixture|computer|vehicle|building|\bland\b|equipment|"
                         r"capital work|intangible|goodwill|software|air condition|\bmotor\b"),
         ("investments", r"investment|fixed deposit|\bfdr?\b|shares? of|mutual fund"),
         ("loans_advances", r"loan|advance|deposit|prepaid|receivable from (?:government|revenue)|\btds\b|\btcs\b|tax credit|\bitc\b|gst"),
         ("inventories", r"inventor|stock"), ("debtors", r"debtor|receivable"), ("cash", r"\bcash\b|\bbank\b|balance with"),
         ("other_assets", r"accrued|miscellaneous|preliminary|other (?:current )?asset")]
INCOME = [("other_income", r"other income|interest|discount (?:received|income)|dividend|commission received|rent received|miscellaneous income"),
          ("closing_stock", r"closing (?:stock|inventor)"), ("export", r"export"),
          ("sales", r"sales?\b|turnover|revenue|receipts?|fees?\b|service|consultan|job work|commission income|income from")]
EXPENSE = [("opening_stock", r"opening (?:stock|inventor)"), ("tax_provision", r"provision.*tax|income[ -]?tax"),
           ("purchases", r"purchase"), ("raw_material", r"raw material"), ("stores", r"stores|spare|consumable"),
           ("power", r"power|fuel|electric"), ("auditors", r"audit"), ("personnel", r"salar|wages|staff|personnel|bonus|labou?r|remuneration"),
           ("insurance", r"insurance"), ("depreciation_exp", r"depreciation|amorti[sz]ation"), ("interest", r"interest|finance (?:cost|charge)"),
           ("selling", r"advertis|selling|marketing|commission|promotion|brokerage"),
           ("admin", r"rent\b|office|admin|print|stationery|telephone|internet|professional|legal|consult|bank charge|travel|conveyance|"
                     r"repair|maintenance|rates|fees|postage|software|subscription|municipal"),
           ("excise", r"excise|service tax|gst on sales")]
_SKIP = re.compile(r"^(?:particulars?|liabilit(?:y|ies)|assets?|amount.*|income|expenditure|expenses|note.*|sch(?:edule)?.*|rs\.?|₹|"
                   r"(?:to |by )?(?:gross|net) (?:profit|loss).*|(?:to |by )?.*transferred.*|balance (?:c/d|b/d|carried|brought).*|sr\.? ?no\.?)$", re.I)
_TOTAL = re.compile(r"^(?:grand |sub[ -]?)?total\b", re.I)


def _match(rules, text: str) -> str:
    low = text.lower()
    return next((key for key, pattern in rules if re.search(pattern, low)), "")


# ── reading ────────────────────────────────────────────────────────────────────

def parse(rows: List[List[Cell]], slack: float = 0) -> Dict[str, Any]:
    """`slack`: how far left of the second side's heading its lines may start (points on a PDF; none for table columns)."""
    whole = "\n".join(" ".join(t for _, t in row) for row in rows)
    unit = re.search(r"(?:amounts?|rs\.?|rupees|₹|figures?)\s*(?:are\s*)?\(?\s*in\s*['’]?\s*(hundred|thousand|lakh|lac|crore|million)s?", whole, re.I)
    factor = _UNITS[unit[1].lower()] if unit else 1
    years = sorted({int(y) for y in re.findall(r"31(?:st\b|day\b|of\b|[\s./’'-]){0,8}(?:03|march)\b[\s.,/-]*(20\d\d)", whole, re.I)}, reverse=True)
    two_years = len(years) > 1 or bool(re.search(r"previous (?:year|period)", whole, re.I))

    figures: Dict[str, List[float]] = {}
    totals: Dict[Tuple[str, int], float] = {}
    sums: Dict[str, List[float]] = {"liability": [0, 0], "asset": [0, 0]}
    printed: Dict[str, List[float]] = {}
    unplaced: List[str] = []
    statement, split, sides = "bs", None, ["liability", "asset"]
    groups = {"liability": "", "asset": "", "income": "", "expense": ""}
    below = ""                                        # the side being read, when one is below the other
    skip_columns: set = set()
    previous_columns: set = set()

    def add(key: str, values: List[float]):
        row = figures.setdefault(key, [0.0, 0.0])
        for year, value in enumerate(values[:2]):
            row[year] += value * factor

    def place(side: str, label: str, values: List[float]):
        group = groups[side]
        text = re.sub(r"^(?:to|by)\s+", "", label, flags=re.I)
        if side in ("liability", "asset"):
            rules = LIABILITY if side == "liability" else ASSET
            if side == "asset" and re.search(r"profit (?:and|&) loss|accumulated loss|p\s*&\s*l", text, re.I):
                add("reserves", [-v for v in values])        # a loss shown among the assets
                sums["asset"][0] += values[0] * factor
                sums["asset"][1] += (values[1] if len(values) > 1 else 0) * factor
                return
            key = _match(rules, text) or _match(rules, group)
            if not key:
                key = "other_liabilities" if side == "liability" else "other_assets"
                unplaced.append(f"{label} ({values[0] * factor:,.0f}) is put under other {'liabilities' if side == 'liability' else 'assets'}.")
            for year, value in enumerate(values[:2]):
                sums[side][year] += (-value if key == "depreciation" else value) * factor
            add(key, [abs(v) for v in values] if key == "depreciation" else values)
            return
        if side == "income":
            key = _match(INCOME, text) or _match(INCOME, group)
            if key in ("sales", "export"):
                kind = ("services" if re.search(r"service|fee|consult|receipt|job work|commission", text, re.I)
                        else "manufactured" if re.search(r"manufactur", text, re.I) else "traded")
                key = f"{'exp' if key == 'export' else 'dom'}_{kind}"
            key = key or "other_income"
        else:
            key = _match(EXPENSE, text) or _match(EXPENSE, group)
            if not key:
                key = "other_expenses"
        add(key, values)

    for row in rows:
        joined = " ".join(t for _, t in row)
        low = joined.lower()
        has_number = any(_amount(t) is not None for _, t in row)
        if not has_number or len(row) == 1:
            if re.search(r"balance\s*sheet", low):
                statement, split, sides, below = "bs", None, ["liability", "asset"], ""
            elif re.search(r"profit\s*(?:and|&)\s*loss|income\s*(?:and|&)\s*expenditure|trading\s*account", low) and len(low) < 120 \
                    and not (split is not None and statement == "bs"):
                statement, split, sides, below = "pl", None, ["expense", "income"], ""
        # a heading row that names both sides says where the second one starts
        heads = [(pos, t.lower()) for pos, t in row if _amount(t) is None]
        pairs = (("liabilit", "asset"), ("expenditure", "income"), ("expense", "income"))
        found = None
        for one, two in pairs:
            a = next((pos for pos, t in heads if t.startswith(one) or (one in t and len(t) < 24)), None)
            b = next((pos for pos, t in heads if (t.startswith(two) or (two in t and len(t) < 24)) and pos != a), None)
            if a is not None and b is not None:
                found = (one, two, a, b)
                break
        if found:
            one, two, a, b = found
            statement = "bs" if one == "liabilit" else "pl"
            names = ["liability", "asset"] if statement == "bs" else ["expense", "income"]
            sides = names if a < b else names[::-1]
            split, below = max(a, b), ""
            skip_columns = {pos for pos, t in heads if re.match(r"(?:note|sch)", t)}
            previous_columns = {pos for pos, t in heads if "previous" in t}
            continue
        if heads and re.search(r"previous|note|sch", low) and not has_number:
            skip_columns |= {pos for pos, t in heads if re.match(r"(?:note|sch)", t)}
            previous_columns |= {pos for pos, t in heads if "previous" in t}
        if split is None and len(row) <= 2 and not has_number:
            if re.search(r"\bassets\b", low) and "liabilit" not in low:
                below = "asset"
            elif re.search(r"liabilit|equity|partners?'? funds?", low) and not re.search(r"assets", low):
                below = "liability"
            elif re.fullmatch(r"\W*(?:income|revenue)\W*", low):
                below = "income"
            elif re.fullmatch(r"\W*(?:expenses|expenditure)\W*", low):
                below = "expense"

        if split is None:
            halves = [(below, row)]
        else:
            halves = [(sides[0], [c for c in row if c[0] < split - slack]), (sides[1], [c for c in row if c[0] >= split - slack])]
        for side, cells in halves:
            if not cells:
                continue
            label, values, was = [], [], []
            for pos, text in cells:
                value = _amount(text)
                if value is None:
                    if not values:
                        label.append(text)
                elif pos not in skip_columns:
                    (was if pos in previous_columns else values).append(value)
            name = " ".join(label).strip(" :-")
            if len(values) > 1 and re.fullmatch(r"\d{1,2}", cells[len(label)][1] if len(label) < len(cells) else ""):
                values = values[1:]                  # a note number in front of the amounts
            if values and two_years and len(values) > 1:
                values, was = values[:1], was or values[1:2]
            if not name:
                continue
            if _TOTAL.match(name):
                if values and statement == "bs" and side in sums:
                    printed[side] = [values[0] * factor, (was[0] if was else 0) * factor]
                continue
            if _SKIP.match(name):
                continue
            if not side:                             # one column and no heading yet: decide by the words
                liability, asset = _match(LIABILITY[:-1], name), _match(ASSET, name)
                side = "liability" if liability and not asset else "asset" if asset else ""
            if not side:
                continue
            if not values and not was:
                if len(name) < 80 and not re.search(r"\bllp\b|balance sheet|account", name, re.I):
                    groups[side] = name
                continue
            place(side, name, [values[0] if values else 0.0] + was[:1])

    # closing less opening stock is what Form 8 asks for
    closing, opening = figures.pop("closing_stock", None), figures.pop("opening_stock", None)
    if closing or opening:
        figures["stock_change"] = [(closing or [0, 0])[y] - (opening or [0, 0])[y] for y in (0, 1)]

    def text(value: float) -> str:
        return str(int(round(value))) if abs(value - round(value)) < 0.005 else f"{value:.2f}"

    used = [any(row[y] for row in figures.values()) for y in (0, 1)]
    accounts = {k: [text(row[0]) if used[0] else "", text(row[1]) if used[1] else ""] for k, row in figures.items()}

    notes = unplaced[:8]
    for side, value in printed.items():
        for year, name in ((0, "This year"), (1, "Last year")):
            if used[year] and value[year] and abs(value[year] - sums[side][year]) > 1:
                notes.append(f"{name}: the {side} lines read add up to {sums[side][year]:,.0f}, but the sheet’s total is "
                             f"{value[year]:,.0f}. Check them.")
    if factor > 1:
        notes.append(f"The accounts are in {unit[1].lower()}s: the figures are filled in full rupees.")
    owner = next((" ".join(t for _, t in row).strip() for row in rows[:12]
                  if re.search(r"\bLLP\b|LIMITED LIABILITY PARTNERSHIP", " ".join(t for _, t in row), re.I)), "")
    return {"accounts": accounts, "notes": notes, "year": years[0] if years else 0, "llp": owner[:120]}


def read(name: str, raw: bytes, progress=None) -> Dict[str, Any]:
    result = parse(rows_of(name, raw, progress), slack=12 if name.lower().endswith(".pdf") else 0)
    if not result["accounts"]:
        result["notes"] = ["No figures could be read from the accounts. Type them on step 4."]
    return result
