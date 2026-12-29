"""What the AOC-4 drafts need from the signed papers, beyond the figures (ROC Sphere).

The auditor's report section by section (opinion, basis, responsibilities, Rule 11 matters, legal and regulatory
requirements, internal financial controls, CARO clause by clause) and the lines of the accounts that only AOC-4
asks for. Words read from a scan with low confidence are listed, so the drafts can show them in red.
Pure text work: no database, so it runs in the reading process with roc_reader_parse.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from backend import roc_reader_parse as parse

# the longest each section may be kept: an audit report is a few pages, and the saved draft has a size limit
CAPS = {"opinion": 3000, "qualified_basis": 2500, "basis": 2000, "uncertainty": 1500, "emphasis": 2000, "kam": 3000,
        "other_info": 1500, "management": 4500, "auditor_resp": 7000, "other_matter": 2000, "legal": 9000,
        "rule11": 6000, "ifc": 4000}
CARO_CAP = 700
MAX_UNSURE = 40

_HEADS: List[Tuple[str, str]] = [
    ("title", r"independent\s+auditor\W{0,2}s?\s+report"),
    ("qualified_basis", r"basis\s+(?:for|of)\s+(?:our\s+)?(?:qualified|adverse|disclaimer)(?:\s+of)?(?:\s+opinion)?"),
    ("basis", r"basis\s+(?:for|of)\s+(?:our\s+)?opinion"),
    ("opinion", r"(?:report\s+on\s+the\s+(?:audit\s+of\s+the\s+)?(?:standalone\s+)?financial\s+statements\s+)?"
                r"(?:(?:qualified|adverse)\s+opinion|disclaimer\s+of\s+opinion|opinion)"),
    ("uncertainty", r"material\s+uncertainty\b.{0,40}going\s+concern"),
    ("emphasis", r"emphasis\s+of\s+matters?(?:\s+paragraph)?"),
    ("kam", r"key\s+audit\s+matters?"),
    ("other_info", r"(?:other\s+information|information\s+other\s+than\s+the\s+financial\s+statements)\b.{0,90}"),
    ("management", r"(?:management\W{0,2}s?\s+(?:and\s+board\s+of\s+directors\W{0,2}\s+)?responsibilit(?:y|ies)\b.{0,100}"
                   r"|responsibilit(?:y|ies)\s+of\s+(?:the\s+)?(?:management|board)\b.{0,100}"
                   r"|board\s+of\s+directors\W{0,2}s?\s+responsibilit(?:y|ies)\b.{0,100})"),
    ("auditor_resp", r"auditor\W{0,2}s?\W{0,2}\s*responsibilit(?:y|ies)\b.{0,100}"),
    ("legal", r"report\s+on\s+other\s+legal\s+(?:and|&)\s+regulatory\s+requirements?"),
    ("other_matter", r"other\s+matters?"),
]
_MARKER = re.compile(r"^\s*(?:\(?[a-z]\)|\(?[ivxl]{1,5}\)|(?:ii|iii|iv|vi|vii|viii|ix|i)\.|[a-h]\.|\d{1,2}[.)])\s+", re.I)
_SIGN_OFF = re.compile(r"^\W*(?:\w{1,3}\s+)?(?:for|jor|f0r)\b[^.]{0,80}(?:&\s*co\b|associates|chartered\s+accountants|\bllp\b)\W*$"
                       r"|^\W*chartered\s+accountants\W*$|^\W*UDIN\b", re.I)
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_ORDINAL = re.compile(rf"\b([0-3]?\d)\s*[%\"'`°!]+t?\s+(?=(?:{_MONTHS}|day)\b)")
_ROMAN = {"i": 1, "v": 5, "x": 10}
# CARO 2020 paragraph 3, clause by clause
CARO_ITEMS = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi",
              "xvii", "xviii", "xix", "xx", "xxi"]


def _strip_marker(text: str) -> str:
    return re.sub(r"^\s*(?:\(?[a-z0-9]{1,4}\)|[IVX]+\.|[A-Z]\.|\d{1,2}[.)])\s*", "", text, flags=re.I).strip()


def _unjunk(text: str) -> str:
    """Without what a scan makes of a bullet or a margin in front of a line: "a Auditor's", "_ Report", "5. | Management"."""
    return re.sub(r"^(?:[^A-Za-z0-9(]+|[a-z]\s+(?=[A-Z])|\d{1,2}[.)]\s*\|?\s*|[IVX]{1,4}\.\s+)+", "", text)


def _heading(text: str) -> str:
    bare = _strip_marker(_unjunk(text)).strip(" :.-–—\"“”'|")
    if not bare or len(bare) > 130:
        return ""
    if re.search(r"\bsection\s+of\b|\bwe\b|\bdescribed\b|[a-z]\.\s+[A-Z][a-z]", bare):     # the middle of a paragraph
        return ""
    if re.match(r"^annexure\b", bare, re.I) and len(bare) <= 90 and not re.search(r"\bto\s+(?:this|our)\s+report\b|\breferred\b", bare, re.I):
        return "annexure"
    # a heading is written as one: it starts with a capital and is not the middle of a sentence
    if not bare[0].isupper() or bare.endswith((",", ";")):
        return ""
    for key, pattern in _HEADS:
        if re.fullmatch(pattern, bare, re.I):
            return key
    return ""


def _footers(pages: List[parse.Page]) -> set:
    """(page number, line index) of a printed letterhead or footer and of the stamps over it: at the very top or foot
    of a scanned page, and made of the same words as the same place on two other pages, however badly each was read."""
    # the foot of the lowest print on any page stands for the foot of the paper
    height = max((x.box[3] for page in pages if page.scanned for x in page.lines), default=0)

    def band(page: parse.Page, line: parse.Line) -> int:
        if not height:
            return 0
        return -1 if line.box[3] < height * 0.09 else (1 if line.box[1] > height * 0.86 else 0)

    words = lambda t: {w for w in re.findall(r"[a-z]{4,}|\d{4,}", t.lower())}
    edges = [[(band(page, x), x.box[1], words(x.text)) for x in page.lines if band(page, x)] for page in pages]
    out = set()
    for n, page in enumerate(pages):
        if not page.scanned:
            continue
        for i, line in enumerate(page.lines):
            at = band(page, line)
            if not at or _heading(line.text):
                continue
            own = words(line.text)
            conf = sum(w.conf for w in line.words) / max(len(line.words), 1)
            # other pages with much the same line at much the same place: text that merely shares words is not that
            alike = sum(any(there == at and abs(y - line.box[1]) < height * 0.05 and len(own & theirs) >= 0.65 * len(own)
                            for there, y, theirs in other) for k, other in enumerate(edges) if k != n) if own else 0
            if alike >= 2 or (len(own) >= 3 and alike >= 1 and conf < 60) or (not own and conf < 80):
                out.add((page.number, i))
    return out


def _lines(pages: List[parse.Page]) -> List[Tuple[parse.Line, str, bool]]:
    """(line, text, from a scan) with the letterheads and page numbers that repeat on every page left out."""
    seen: Counter = Counter()
    plain = lambda t: re.sub(r"\d+", "#", re.sub(r"^(?:\S{1,2}\s+)+", "", re.sub(r"\s+", " ", t).strip())).strip().lower()
    for page in pages:
        for key in {plain(x.text) for x in page.lines[:8] + page.lines[-8:]}:      # a letterhead can be 6 lines
            seen[key] += 1
    repeated = {k for k, n in seen.items() if n >= 3 and len(k) > 6}
    footer = _footers(pages)
    out = []
    for page in pages:
        for i, line in enumerate(page.lines):
            text = re.sub(r"\s+", " ", line.text).strip(" |")
            edge = i < 8 or i >= len(page.lines) - 8
            address = edge and len(text) < 160 and re.search(r"www\.|e-?mail\s*[:\-]|@\w+\.|\b(?:phone|mobile|mob\.)\s*(?:no\.?)?\s*[:\-]|[-,]\s*[1-9]\d{5}\b\W*$", text, re.I)
            if (page.number, i) in footer:
                continue
            if page.scanned and re.fullmatch(r"(?:\w{1,3}\s+)?FR\.?\s*N[oO]\b.{0,12}", text):
                continue
            if not text or address or (edge and plain(text) in repeated and not _heading(text)) or re.fullmatch(r"(?:page\s*)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?", text, re.I):
                continue
            if page.scanned and line.words and sum(w.conf for w in line.words) / len(line.words) < 50:
                continue                        # a stamp or a signature read as letters
            if page.scanned:                  # the rubber stamp beside a line: "… this report. fos FR No \\"
                text = re.sub(r"(?<=[.;:])\s+(?:\w{1,3}\s+)?FR\.?\s*N[oO]\b[^A-Za-z0-9]*(?:\b\w{1,2}\b\W*){0,3}$", "", text)
            out.append((line, text, page.scanned))
    return out


def _doubtful(line: parse.Line) -> List[str]:
    return [w.text for w in line.words
            if w.conf < parse.SURE and (len(w.text.strip(".,;:()")) >= 3 or re.search(r"\d", w.text))]


class _Section:
    def __init__(self) -> None:
        self.parts: List[str] = []
        self.unsure: List[str] = []
        self.last_width = 0

    def add(self, text: str, line: parse.Line, scanned: bool) -> None:
        if scanned:                    # a round or star bullet comes out of a scan as "°", "«", "*" or a lone "e"
            text = re.sub(r"^\s*(?:\*?\s?[°«»¢*•·]|e(?=\s+[A-Z][a-z]))\s*", "• ", text)
        width = line.box[2] - line.box[0]
        new = (not self.parts or bool(_MARKER.match(text)) or text.startswith("• ")
               or (self.parts[-1].rstrip().endswith((".", ":", ";")) and width and self.last_width and self.last_width < width * 0.7))
        if new:
            self.parts.append(text)
        elif self.parts[-1].endswith("-") and text[:1].islower():
            self.parts[-1] = self.parts[-1][:-1] + text
        else:
            self.parts[-1] += " " + text
        self.last_width = width
        if scanned:
            self.unsure += _doubtful(line)

    def text(self, cap: int) -> Tuple[str, List[str]]:
        body = "\n".join(self.parts).strip()
        unsure = list(self.unsure)

        def mend(m: "re.Match[str]") -> str:            # "31% March" is how a scan reads "31st March"
            n = int(m[1])
            word = f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
            unsure.append(word)
            return word + " "
        body = re.sub(r"(?m)^A (?=(?:We|Our|The)\b)", "", body)      # a bullet sign read as the letter A
        body = _ORDINAL.sub(mend, body)
        # the rupee sign comes out of a scan as "%": "cash losses of %81.109 thousand"
        body = re.sub(r"(?<![\d.])%(?=\d[\d,]*(?:\.\d+)?\s*(?:thousand|lakh|crore|million)s?\b)", "₹", body)
        if len(body) > cap:
            body = body[:cap].rsplit(" ", 1)[0] + " …"
        kept = [w for w in dict.fromkeys(unsure) if w in body][:MAX_UNSURE]
        return body, kept


def _roman(text: str) -> int:
    total, last = 0, 0
    for ch in reversed(text.lower()):
        value = _ROMAN.get(ch, 0)
        total += value if value >= last else -value
        last = max(last, value)
    return total


def report_sections(pages: List[parse.Page]) -> Dict[str, Any]:
    """{"text": {section: words}, "unsure": {section: [doubtful words]}, "scanned": bool}"""
    sections: Dict[str, _Section] = {}
    caro: Dict[str, _Section] = {}
    started = False
    current: Optional[str] = None
    annexure = ""                          # "", "new" (just begun), "caro", "ifc" or "other"
    clause = 0
    title_kind = ""
    skip_heading_tail = False
    rows = _lines(pages)
    for index, (line, text, scanned) in enumerate(rows):
        if skip_heading_tail:
            skip_heading_tail = False
            if re.fullmatch(r"(?:for\s+the\s+)?(?:standalone\s+)?(?:financial\s+)?(?:statements?|governance.{0,60})\W*", text, re.I):
                continue
        head = _heading(text)
        if head == "title":
            started, current, annexure = True, None, ""
            continue
        if not started:
            if head == "opinion":
                started = True
            else:
                continue
        if head == "annexure":
            annexure, current, clause = "new", None, 0
            continue
        if annexure:
            if annexure in ("new", "other"):
                near = text + " " + " ".join(t for _, t, _ in rows[index + 1:index + 4])
                if re.search(r"auditor\W{0,2}s?\W{0,2}\s*report\)?\s*order|\bCARO\b", near, re.I):
                    annexure = "caro"
                elif re.search(r"internal\s+financial\s+controls?", near, re.I):
                    annexure = "ifc"
                elif annexure == "new":
                    annexure = "other"
            if _SIGN_OFF.match(text):
                current, annexure = None, "other"
                continue
            if annexure == "caro":
                m = re.match(r"^\s*(?:3\s*)?\(?([ivx]{1,5})\s*[).]\s*(.*)", text, re.I) or re.match(r"^\s*(\d{1,2})[.)]\s+(.*)", text)
                if m:
                    number = int(m[1]) if m[1].isdigit() else _roman(m[1])
                    if clause < number <= min(len(CARO_ITEMS), clause + 6):     # a sub-item (i) inside a clause is not clause 1 again
                        clause = number
                        text = m[2]
                if clause and text:
                    caro.setdefault(CARO_ITEMS[clause - 1], _Section()).add(text, line, scanned)
            elif annexure == "ifc":
                if _strip_marker(text).strip(" :.").lower() == "opinion":
                    current = "ifc"
                    sections["ifc"] = _Section()
                elif current == "ifc":
                    if re.match(r"^(?:meaning|inherent\s+limitations|basis|auditor|management)\b", _strip_marker(text), re.I) and len(text) < 100:
                        current = None
                    else:
                        sections["ifc"].add(text, line, scanned)
            continue
        if head:
            if head == "opinion":
                bare = _strip_marker(text).lower()
                title_kind = next((k for k in ("Qualified Opinion", "Adverse Opinion", "Disclaimer of Opinion") if k.lower() in bare), title_kind)
            current, skip_heading_tail = head, True
            sections.setdefault(head, _Section())
            continue
        if _SIGN_OFF.match(text):
            current = None
            continue
        if current:
            sections[current].add(text, line, scanned)

    out: Dict[str, str] = {}
    unsure: Dict[str, List[str]] = {}
    for key, section in sections.items():
        body, doubt = section.text(CAPS.get(key, 2000))
        if body:
            out[key] = body
            if doubt:
                unsure[key] = doubt
    for key, section in caro.items():
        body, doubt = section.text(CARO_CAP)
        if body:
            out[f"caro_{key}"] = body
            if doubt:
                unsure[f"caro_{key}"] = doubt

    legal = out.get("legal", "")
    for m in re.finditer(r"with\s+respect\s+to\s+the\s+other\s+matters?\s+to\s+be\s+included", legal, re.I):
        if re.search(r"rule\s*11\b", legal[m.start():m.start() + 260], re.I):
            out["rule11"] = legal[m.start():][:CAPS["rule11"]]
            if unsure.get("legal"):
                unsure["rule11"] = [w for w in unsure["legal"] if w in out["rule11"]]
            break
    if "ifc" not in out:          # no separate report: what the report itself says, usually that none is needed
        found = re.search(r"[^\n]*internal\s+financial\s+controls?[^\n]{0,40}?(?:exempt|not\s+applicable)[^\n]*"
                          r"|[^\n]*(?:exempt|not\s+applicable)[^\n]{0,200}internal\s+financial\s+controls?[^\n]*", legal, re.I)
        if found:
            out["ifc"] = _strip_marker(found[0])[:CAPS["ifc"]]
            unsure["ifc"] = [w for w in unsure.get("legal", []) if w in out["ifc"]]
    if title_kind:
        out["opinion_title"] = title_kind
    return {"text": out, "unsure": {k: v for k, v in unsure.items() if v}, "scanned": any(p.scanned for p in pages)}


# ── lines of the accounts that only AOC-4 asks for ─────────────────────────────

ACCOUNT_LINES: List[Tuple[str, str]] = [
    ("materials", r"cost\s+of\s+(?:raw\s+)?materials?\s+consumed"),
    ("purchases", r"^(?:net\s+)?purchases?\s+of\s+(?:stock|traded)"),
    ("inventory_change", r"changes?\s+in\s+(?:the\s+)?inventor"),
    ("employee", r"employees?\W{0,2}\s*benefits?\s+expenses?|^salar(?:y|ies)\s+(?:and|&)\s+wages"),
    ("finance", r"^finance\s+costs?|^finance\s+charges|^interest\s+(?:and|&)\s+finance"),
    ("depreciation", r"depreciation"),
    ("other_expenses", r"^other\s+expenses?"),
    ("managerial", r"(?:directors?\W{0,2}s?|managerial)\s+remuneration|remuneration\s+to\s+directors?"),
    ("audit_fee", r"audit(?:or)?\W{0,2}s?\s*(?:fees?|remuneration)|payments?\s+to\s+(?:the\s+)?auditors?|statutory\s+audit"),
    ("insurance", r"^insurance"),
    ("power", r"power\s+(?:and|&)\s+fuel|^electricity"),
    ("rent", r"^(?:office\s+)?rent\b(?!\s*(?:income|received))"),
    ("stores", r"stores\s+(?:and|&)\s+spares?"),
    ("bad_debts", r"bad\s+debts?"),
    ("interest_income", r"^interest\s+(?:income|received|earned|on\s+(?:fd|fixed|deposit|income|bank))"),
    ("dividend_income", r"^dividend\s+(?:income|received)"),
    ("sale_services", r"^(?:revenue\s+from\s+)?sale\s+of\s+services|^service\s+(?:income|charges\s+income)|^professional\s+(?:fees\s+)?income|^consultancy\s+income"),
    ("sale_products", r"^(?:revenue\s+from\s+)?sale\s+of\s+(?:products|goods|traded)"),
    ("eps_basic", r"^(?:\(?\w{1,2}\)\s*)?basic\b|basic\s+(?:eps|earnings)"),
    ("eps_diluted", r"^(?:\(?\w{1,2}\)\s*)?diluted\b|diluted\s+(?:eps|earnings)"),
]
PER_SHARE = {"eps_basic", "eps_diluted"}        # rupees a share: never scaled by the unit of the statements


def account_lines(pages: List[parse.Page], columns: int = 2, paise: int = 0) -> Dict[str, Dict[str, Any]]:
    """key -> {"current", "previous", "sure"} in the unit of the statements; the first line that carries the name."""
    out: Dict[str, Dict[str, Any]] = {}
    for page in pages:
        for line in page.lines:
            if not re.search(r"[A-Za-z]{3}", line.text):
                continue
            label, values = parse.split_row(line, columns, 0 if re.search(r"basic|diluted", line.text, re.I) else paise)
            if not values or not label:
                continue
            if columns == 2 and len(values) == 1 and values[0][0] == 0:
                values = values * 2
            for key, pattern in ACCOUNT_LINES:
                if key not in out and re.search(pattern, label, re.I):
                    out[key] = {"current": values[0][0], "previous": values[1][0] if len(values) > 1 else None,
                                "sure": not page.scanned or all(c >= parse.SURE for _, c in values)}
                    break
    return out
