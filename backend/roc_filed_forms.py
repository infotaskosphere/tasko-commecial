"""Last year's filed MCA forms: what they can give this year's drafts.

A filed e-form (AOC-4, MGT-7 / MGT-7A, ADT-1, the report extracts; LLP Form 8 and Form 11) is a digital PDF with its labels on the left, the
answers in boxes on the right and a small black dot beside the chosen Yes or No. Only details that usually stay the
same from year to year are taken; meeting dates and resolution numbers are not, and of the figures only those of an
LLP's Form 8, as "last year". Values the MCA prints with
stars (PAN, email, telephone) are left out. Loaded by the reading worker, so it imports nothing of the server.
"""
from __future__ import annotations

import io
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

MAX_PAGES = 60
CIN = re.compile(r"\b([UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})\b")
PAN = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
DATE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
SHORT_WORDS = {"a", "an", "and", "of", "the", "for", "or", "to", "in", "on", "by", "as", "at", "not", "all", "its", "new",
               "oil", "gas", "tea", "tax", "air", "car", "law", "art", "tv", "it", "is", "no", "non", "use", "own", "via", "per"}
SRN = r"(?:[A-Z]{1,2}\d{7,8}|\d-\d{10,13})"
LLPIN = re.compile(r"\b([A-Z]{3}-\d{4})\b")
KINDS = (("LLP Form 8", r"llp form no\.?\s*8\b"), ("LLP Form 11", r"llp form no\.?\s*11\b"), ("Extract of Board's report", r"extract of board.?s report"),
         ("Extract of Auditor's report", r"extract of auditor.?s report"),
         ("MGT-7A", r"form no\.?\s*mgt-?7a\b"), ("MGT-7", r"form no\.?\s*mgt-?7\b"),
         ("ADT-1", r"form no\.?\s*adt-?1\b"), ("AOC-4", r"form no\.?\s*aoc-?4\b"))
# boxes of the auditor, taken only when the form names the same auditor as this year
AUDITOR_KEYS = ("auditor_pan", "auditor_area", "auditor_city", "auditor_district", "auditor_state", "adt1_srn")


class Page:
    """One page as the reader sees it: the words with where they stand, the chosen-answer dots and the ruled tables."""

    def __init__(self, words: Sequence[Dict[str, Any]], dots: Sequence[Tuple[float, float]] = (),
                 tables: Sequence[List[List[str]]] = (), width: float = 612.0):
        self.words = sorted(words, key=lambda w: (w["top"], w["x0"]))
        self.dots, self.tables, self.width = list(dots), list(tables), width
        self.lines: List[Tuple[float, List[Dict[str, Any]]]] = []
        for word in self.words:
            if self.lines and word["top"] - self.lines[-1][0] <= 3:
                self.lines[-1][1].append(word)
            else:
                self.lines.append((word["top"], [word]))
        self.lines = [(top, sorted(row, key=lambda w: w["x0"])) for top, row in self.lines]

    def text(self) -> str:
        return "\n".join(" ".join(w["text"] for w in row) for _, row in self.lines)


def pages_of(raw: bytes) -> List[Page]:
    import pdfplumber
    pages = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for sheet in pdf.pages[:MAX_PAGES]:
            words = [{"text": w["text"], "x0": w["x0"], "top": w["top"]} for w in sheet.extract_words()]
            dots = [(c["x0"], c["top"]) for c in sheet.curves
                    if c.get("fill") and 2.5 <= c["width"] <= 6 and _dark(c.get("non_stroking_color"))]
            try:
                tables = [[[_unwrap(cell or "") for cell in row] for row in t] for t in sheet.extract_tables()]
            except (ValueError, TypeError, KeyError) as exc:
                logger.warning("roc filed forms: a table could not be read: %s", exc)
                tables = []
            pages.append(Page(words, dots, tables, sheet.width))
            sheet.close()
    return pages


def _unwrap(cell: str) -> str:
    """A table cell on one line; a word the narrow column cut in two ("CONSTRUCT / ION") is put together again."""
    out = ""
    for line in cell.split("\n"):
        words = line.split()
        if not words:
            continue
        first, last = words[0], (out.split() or [""])[-1]
        cut = len(last) >= 8 and last.isalpha() and first.isalpha() and len(first) <= 3 and first.lower() not in SHORT_WORDS
        out = out + ("" if cut or not out else " ") + " ".join(words)
    return out


def _dark(colour: Any) -> bool:
    values = colour if isinstance(colour, (list, tuple)) else [colour]
    try:
        return all(float(v) < 0.5 for v in values) if len(values) != 4 else float(values[3]) > 0.5
    except (TypeError, ValueError):
        return False


class Form:
    def __init__(self, pages: List[Page]):
        self.pages = pages
        self.masked: List[str] = []

    def find(self, label: str, after: str = "") -> Optional[Tuple[Page, float, str]]:
        """The first line carrying the label (only past the line `after`, where one is given)."""
        waiting = bool(after)
        for page in self.pages:
            for top, row in page.lines:
                line = " ".join(w["text"] for w in row)
                if waiting:
                    waiting = not re.search(after, line, re.I)
                    continue
                if re.search(label, line, re.I):
                    return page, top, line
        return None

    def right(self, label: str, after: str = "", above: float = 9, below: float = 15, start: float = 0.62) -> str:
        """The answer in the box to the right of a label; it may sit a little above or below the label's own line."""
        found = self.find(label, after)
        if not found:
            return ""
        page, top, _ = found
        words = [w for w in page.words if w["x0"] >= page.width * start and top - above <= w["top"] <= top + below]
        value = " ".join(w["text"] for w in words).strip()
        if "*" in value:
            self.masked.append(re.sub(r"\\", "", label))
            return ""
        return value

    def chosen(self, label: str, after: str = "") -> str:
        """Yes or No, by the dot beside it."""
        found = self.find(label, after)
        if not found:
            return ""
        page, top, _ = found
        for word in page.words:
            if word["text"] in ("Yes", "No") and abs(word["top"] - top) <= 14:
                if any(0 < word["x0"] - x <= 16 and abs(y - word["top"]) <= 8 for x, y in page.dots):
                    return word["text"]
        return ""

    def line(self, pattern: str) -> str:
        for page in self.pages:
            found = re.search(pattern, page.text(), re.I)
            if found:
                return found.group(1).strip()
        return ""

    def table(self, header: str) -> List[List[str]]:
        """The rows under the header of the first table whose top rows carry these words."""
        for page in self.pages:
            for rows in page.tables:
                for i, row in enumerate(rows[:3]):
                    if re.search(header, " ".join(row), re.I):
                        return rows[i + 1:]
        return []


def _iso(text: str) -> str:
    found = DATE.search(text or "")
    return f"{found[3]}-{found[2]}-{found[1]}" if found else ""


def _digits(text: str, lengths: Sequence[int] = (6,)) -> str:
    value = re.sub(r"\s", "", text or "")
    return value if value.isdigit() and len(value) in lengths else ""


def kind_of(pages: List[Page]) -> str:
    head = "\n".join(p.text() for p in pages[:2])
    return next((name for name, pattern in KINDS if re.search(pattern, head, re.I)), "")


def _annual_return(f: Form, out: Dict[str, Any]) -> None:
    boxes = out["boxes"]
    year_to = _iso(f.right(r"To date\)|\(b\) To \(DD"))
    out["fy_end"] = int(year_to[:4]) if year_to else out["fy_end"]
    for key, word in (("latitude", "Latitude"), ("longitude", "Longitude")):
        boxes[key] = f.line(rf"{word} details\s+(-?\d{{1,3}}\.\d+)")
    site = f.right(r"\(e\) Website")
    boxes["website"] = site if re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?", site) else ""
    category = f.right(r"Category of the Company")
    boxes["company_category"] = category if category.lower().startswith(("company limited", "unlimited")) else ""
    sub = f.right(r"Sub-category of the Company")
    boxes["company_subcategory"] = sub if re.search(r"company", sub, re.I) else ""
    boxes["rta"] = _digits(f.right(r"Number of Registrar and Transfer Agent", above=6, below=8), (1, 2))
    boxes["female_members"] = f.line(r"Individual\s*-\s*Female\s+(\d+)\b")
    boxes["previous_agm_date"] = _iso(f.right(r"\(b\) If yes, date of AGM", above=6, below=8))
    out["incorporated"] = _iso(f.right(r"Date of Incorporation"))
    for row in f.table(r"Business Activity\s*Code"):
        cells = [c for c in row if c]
        if len(cells) >= 6 and cells[0].isdigit() and len(cells[1]) <= 2 and cells[1].isalpha():
            boxes.update(activity_group=cells[1], activity_group_desc=cells[2], activity_code=cells[3], activity_desc=cells[4])
            if cells[5] in ("100", "100.00"):          # a share of turnover is this year's only when it is the whole of it
                boxes["activity_turnover"] = "100"
            break


def _financial_statements(f: Form, out: Dict[str, Any]) -> None:
    boxes = out["boxes"]
    year_to = _iso(f.right(r"^To \(DD|\bTo \(DD/MM/YYYY\)", above=8, below=10))
    out["fy_end"] = int(year_to[:4]) if year_to else out["fy_end"]
    boxes["adt1_srn"] = f.line(rf"SRN of Form ADT-?1\s+({SRN})\b")
    boxes["auditor_pan"] = (PAN.search(f.right(r"Income-tax PAN of auditor")) or [""])[0]
    section = r"Address of the auditor or auditor"
    boxes["auditor_city"] = f.right(r"^\*?City\b", after=section, above=6, below=10)
    boxes["auditor_state"] = f.right(r"^\*?State/UT", after=section, above=6, below=10)
    number = f.right(r"Membership number of auditor or auditor", above=2, below=24).replace(" ", "")
    member = _digits(f.right(r"\(ii\) Membership number", after=r"Details of the member signing"))
    out["auditor_ids"] = [x for x in (number, member) if x]
    one, two = f.find(r"Address Line 1", section), f.find(r"Address Line 2", section)
    room = min(20, two[1] - one[1] - 10) if one and two and two[0] is one[0] else 20    # stop short of the next line's answer
    line1 = f.right(r"Address Line 1", after=section, above=10, below=room)
    line2 = f.right(r"Address Line 2", after=section, above=8, below=14)
    out["auditor_address"] = " ".join(x for x in (line1, line2) if x).strip(" ,")
    electronic = f.chosen(r"maintaining books of account and other relevant")
    boxes["books_electronic"] = electronic
    if electronic == "Yes":
        boxes["cloud"] = f.chosen(r"maintained on cloud")
        boxes["service_provider"] = f.right(r"\(i\) Name of the service provider", above=6, below=10)
    boxes["cost_records"] = f.chosen(r"maintenance of cost records by the company")
    boxes["cost_audit"] = f.chosen(r"audit of cost records of the company")
    for row in f.table(r"category code"):
        cells = [c for c in row if c]
        if len(cells) >= 6 and re.fullmatch(r"\d{4}", cells[0]) and re.fullmatch(r"\d{8}", cells[3]):
            boxes.update(product_code=cells[0], product_desc=cells[1], product_code8=cells[3], product_desc8=cells[4])
            break
    boxes["product_count"] = _digits(f.right(r"Total number of product/ ?services? category", above=6, below=24), (1, 2))


def _auditor_appointment(f: Form, out: Dict[str, Any]) -> None:
    boxes = out["boxes"]
    firm_pan = PAN.search(f.right(r"4 \(f\) ?\(i\) .{0,3}Income Tax", above=6, below=16))
    own_pan = PAN.search(f.right(r"4 \(h\) ?\(i\) .{0,3}Income Tax", above=6, below=16))
    boxes["auditor_pan"] = (firm_pan or own_pan or [""])[0]
    section = r"Address of the auditor's firm" if firm_pan else r"4 \(h\) ?\(ii\) Address"
    for key, label in (("auditor_area", r"Area/Locality"), ("auditor_city", r"^\*?City\b"),
                       ("auditor_district", r"^\*?District\b"), ("auditor_state", r"^\*?State/UT")):
        boxes[key] = f.right(label, after=section, above=6, below=10)
    lines = [f.right(rf"Address Line {n}", after=section, above=6, below=10) for n in (1, 2)]
    out["auditor_address"] = " ".join(x for x in lines if x).strip(" ,")
    frn = re.sub(r"\s", "", f.right(r"4 \(e\) Firm Registration Number", above=6, below=10))
    member = _digits(f.right(r"4 \(g\) .{0,3}Membership Number"))
    out["auditor_ids"] = [x for x in (frn, member) if x]
    meeting = _iso(f.right(r"3 \(d\) If yes, date of AGM", above=6, below=10))
    out["since"] = meeting[:4]
    boxes["adt1_srn"] = out["srn"]


def _board_report(f: Form, out: Dict[str, Any]) -> None:
    site = f.right(r"1 Web address", above=16, below=20)
    out["boxes"]["web_address"] = site if re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?", site) else ""


# the rows of Form 8 in the order they are printed: the figure's name in the app, and its label
FORM8 = (("contribution", r"Contribution received"), ("reserves", r"Reserves and surplus"), ("secured_loans", r"Secured loans"),
         ("unsecured_loans", r"Unsecured loans"), ("short_borrowings", r"Short term borrowings"), ("creditors", r"Creditors"),
         ("other_liabilities", r"Other liabilities \(to specify"), ("prov_tax", r"for taxation"), ("prov_contingencies", r"for contingencies"),
         ("prov_insurance", r"for insurance"), ("prov_other", r"other provisions"), ("gross_fixed", r"Gross Fixed assets"),
         ("depreciation", r"Less: depreciation"), ("investments", r"^Investments"), ("loans_advances", r"Loans and advances"),
         ("inventories", r"^Inventories"), ("debtors", r"^Debtors"), ("cash", r"Cash and cash"), ("other_assets", r"Other assets \(to specify"),
         ("gross_turnover", r"Gross turnover"), ("excise", r"Less: Excise"), ("", r"Domestic turnover"),
         ("dom_manufactured", r"Sale of goods manufactured"), ("dom_traded", r"Sale of goods traded"), ("dom_services", r"Sale or supply of services"),
         ("", r"Export turnover"), ("exp_manufactured", r"Sale of goods manufactured"), ("exp_traded", r"Sale of goods traded"),
         ("exp_services", r"Sale or supply of services"), ("other_income", r"^Other income"), ("stock_change", r"Increase/ ?\(decrease\)"),
         ("raw_material", r"Raw material consumed"), ("purchases", r"Purchases made"), ("stores", r"Consumption of stores"),
         ("power", r"Power and fuel"), ("personnel", r"^Personnel"), ("admin", r"^Administrative"), ("auditors", r"Payment to auditors"),
         ("selling", r"^Selling"), ("insurance", r"^Insurance expenses"), ("depreciation_exp", r"Depreciation and amorti"),
         ("interest", r"^Interest"), ("other_expenses", r"^Other expenses"), ("tax_provision", r"Provision for Tax"),
         ("to_partners", r"Profit transferred to Partners"), ("to_reserves", r"Profit transferred to Reserves"))
AMOUNT = re.compile(r"^\(?-?\d[\d,]*(\.\d+)?\)?$")


def _llp_identity(f: Form, out: Dict[str, Any]) -> None:
    head = "\n".join(p.text() for p in f.pages[:2])
    out["cin"] = (LLPIN.search(head) or ["", ""])[1]
    out["company"] = f.right(r"Name of (the )?Limited Liability Partnership", above=4, below=16, start=0.55)


def _llp_statement(f: Form, out: Dict[str, Any]) -> None:
    _llp_identity(f, out)
    day = re.search(r"Solvency as at.*?(\d{4})-(\d{1,2})-(\d{1,2})", "\n".join(p.text() for p in f.pages[:2]))
    out["fy_end"] = int(day[1]) if day else 0
    out["boxes"]["police_station"] = f.right(r"\(d\) Jurisdiction of Police Station", above=6, below=10, start=0.55)
    lines = [(page, top, " ".join(w["text"] for w in row)) for page in f.pages for top, row in page.lines]
    at = 0
    for key, label in FORM8:
        found = next((i for i in range(at, len(lines)) if re.search(label, lines[i][2].strip(" ()IVab"), re.I)
                      or re.search(label, lines[i][2], re.I)), None)
        if found is None:
            continue
        at = found + 1
        if not key:
            continue
        page, top, _ = lines[found]
        numbers = [w for w in page.words if w["x0"] > page.width * 0.4 and AMOUNT.match(w["text"]) and -3 <= w["top"] - top <= 24]
        if not numbers:
            continue
        near = min(numbers, key=lambda w: abs(w["top"] - top))["top"]
        pair = sorted((w for w in numbers if abs(w["top"] - near) <= 3), key=lambda w: w["x0"])
        if len(pair) == 2:
            out["figures"][key] = [_amount(w["text"]) for w in pair]


def _amount(text: str) -> str:
    value = text.replace(",", "")
    return "-" + value[1:-1] if value.startswith("(") else value


def _llp_return(f: Form, out: Dict[str, Any]) -> None:
    _llp_identity(f, out)
    year_to = _iso(f.right(r"\(b\) .{0,3}Financial year \(To date\)", above=6, below=10))
    out["fy_end"] = int(year_to[:4]) if year_to else 0
    boxes = out["boxes"]
    boxes["police_station"] = f.right(r"\(c\) .{0,3}Jurisdiction of Police Station for the registered", above=6, below=10)
    boxes["other_police_station"] = f.right(r"\(e\) .{0,3}Jurisdiction of Police Station for the other", above=4, below=10)
    boxes["other_address"] = f.right(r"\(d\) Other address", above=4, below=12)
    boxes["classification"] = f.right(r"Business Classification", above=6, below=10)
    boxes["activity_code"] = _digits(f.right(r"Principal business activities", above=6, below=10), (1, 2, 3, 4, 5, 6, 8))
    boxes["contribution_received"] = _digits(f.right(r"Total contribution received", above=6, below=10), range(1, 14))
    partner: Dict[str, str] = {}
    lines = [(page, top, " ".join(w["text"] for w in row)) for page in f.pages for top, row in page.lines]

    def value(page: Page, top: float) -> str:
        words = [w["text"] for w in page.words if w["x0"] >= page.width * 0.62 and top - 9 <= w["top"] <= top + 9]
        text = " ".join(words)
        return "" if "*" in text else text

    for page, top, line in lines:
        if partner and re.search(r"body corporate details|bodies corporate as partners", line, re.I):
            break                             # the individuals are over; what follows has boxes of the same names
        if re.search(r"^\(a\) .{0,3}Designation\b", line):
            partner = {"designated": "designated" in value(page, top).lower()}
            out["partners"].append(partner)
        elif not partner and not out["partners"]:
            continue
        elif re.search(r"\bDPIN\b.*permanent account", line, re.I):
            partner["din"] = _digits(value(page, top + 6), (8,))
        elif re.search(r"^\(c\) .{0,3}Name$|^\(c\) .{0,3}Name\s+[A-Z]", line):
            partner["name"] = value(page, top)
        elif re.search(r"Date of Appointment", line):
            partner["appointed"] = _iso(value(page, top))
        elif re.search(r"Obligation of contribution", line) and re.search(r"^\(\w\)", line):
            partner["contribution"] = _digits(value(page, top), range(1, 14))
    out["partners"] = [p for p in out["partners"] if p.get("name") and p.get("din")]


READERS = {"LLP Form 8": _llp_statement, "LLP Form 11": _llp_return, "MGT-7": _annual_return, "MGT-7A": _annual_return, "AOC-4": _financial_statements,
           "ADT-1": _auditor_appointment, "Extract of Board's report": _board_report}


def parse(name: str, pages: List[Page]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"file": name, "kind": kind_of(pages), "boxes": {}, "cin": "", "company": "", "fy_end": 0,
                           "incorporated": "", "since": "", "auditor_ids": [], "auditor_address": "", "masked": [], "srn": "",
                           "figures": {}, "partners": [],
                           "scanned": not any(len(p.words) > 20 for p in pages)}
    form = Form(pages)
    for page in pages[:3]:
        text = page.text()
        out["cin"] = out["cin"] or (CIN.search(text) or ["", ""])[1]
        srn = re.search(rf"({SRN})_SRN_FORM", text)
        out["srn"] = out["srn"] or (srn[1] if srn else "")
    out["company"] = form.right(r"Name of the company", above=6, below=10)
    if out["kind"] in READERS:
        READERS[out["kind"]](form, out)
    out["boxes"] = {k: " ".join(str(v).split())[:200] for k, v in out["boxes"].items() if v and "*" not in str(v)}
    out["masked"] = sorted(set(form.masked))
    return out


def read(name: str, raw: bytes) -> Dict[str, Any]:
    try:
        return parse(name, pages_of(raw))
    except Exception as exc:                              # one unreadable extra file must not lose the whole reading
        logger.warning("roc filed forms: %s could not be read: %s", name, exc)
        return {"file": name, "kind": "", "boxes": {}, "failed": True}


def _bare(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower().replace("private", "pvt").replace("limited", "ltd"))


def _number(text: Any) -> str:
    return re.sub(r"\s", "", str(text)).upper().lstrip("0")


COMPANY_FORMS = "AOC-4, MGT-7, MGT-7A, ADT-1 or the report extracts"
LLP_FORMS = "LLP Form 8 or Form 11"


def combine(found: List[Dict[str, Any]], company: Dict[str, str], fy_end: int = 0) -> Dict[str, Any]:
    """What the forms together give this company, newest last so that it wins, and what was left out and why.

    `company`: cin, name, mem_no and frn as they stand this year; `fy_end`: the year the new papers close in."""
    out: Dict[str, Any] = {"boxes": {}, "since": "", "incorporated": "", "auditor_address": "", "accounts": {},
                           "partners": [], "used": [], "notes": []}
    llp = bool(company.get("llp"))
    masked: set = set()
    mine = {_number(x) for x in (company.get("mem_no"), company.get("frn")) if x}
    for one in sorted(found, key=lambda x: (x.get("fy_end") or 0, x.get("kind") == "ADT-1")):
        name, kind = one["file"], one.get("kind", "")
        if one.get("failed") or one.get("scanned"):
            out["notes"].append(f"{name}: could not be read (a scan, or the file is damaged). Upload the PDF downloaded from the MCA portal.")
            continue
        if not kind:
            out["notes"].append(f"{name}: not one of {LLP_FORMS if llp else COMPANY_FORMS}, so nothing was taken.")
            continue
        if kind.startswith("LLP ") != llp:
            out["notes"].append(f"{name}: {kind} is {'an LLP' if not llp else 'a company'} form, so nothing was taken.")
            continue
        cin, theirs = company.get("cin", "").upper(), one.get("cin", "")
        if (cin and theirs and cin != theirs) or (not theirs and one.get("company") and company.get("name")
                                                  and _bare(one["company"]) != _bare(company["name"])):
            out["notes"].append(f"{name}: this is {one.get('company') or theirs}'s form, not this company's. Nothing was taken from it.")
            continue
        boxes = dict(one.get("boxes") or {})
        ids = {_number(x) for x in one.get("auditor_ids") or []}
        other_auditor = bool(ids and mine and not ids & mine)
        if other_auditor:
            for key in AUDITOR_KEYS:
                boxes.pop(key, None)
            out["notes"].append(f"{name}: it names another auditor, so the auditor's details were not taken.")
        elif kind in ("ADT-1", "AOC-4"):
            out["auditor_address"] = one.get("auditor_address") or out["auditor_address"]
            out["since"] = one.get("since") or out["since"]
        # only the return filed for the year just before this one gives "last year's AGM"
        if "previous_agm_date" in boxes and (not fy_end or one.get("fy_end") != fy_end - 1):
            boxes.pop("previous_agm_date")
        out["boxes"].update(boxes)
        out["partners"] = one.get("partners") or out["partners"]
        # Form 8 gives figures: this year's form fills both years, last year's fills "last year"
        for key, (now, before) in (one.get("figures") or {}).items():
            if fy_end and one.get("fy_end") == fy_end:
                out["accounts"][key] = [now, before]
            elif fy_end and one.get("fy_end") == fy_end - 1:
                out["accounts"].setdefault(key, ["", now])
        out["incorporated"] = one.get("incorporated") or out["incorporated"]
        masked.update(one.get("masked") or [])
        year = f" (FY {one['fy_end'] - 1}-{one['fy_end'] % 100:02d})" if one.get("fy_end") else ""
        out["used"].append(f"{kind}{year}")
    if out["used"]:
        out["notes"].insert(0, f"Read {', '.join(out['used'])}: {len(out['boxes'])} details for the drafts. Please check them.")
    if masked:
        out["notes"].append("PAN, email or telephone printed with stars in the filed form were not taken.")
    return out
