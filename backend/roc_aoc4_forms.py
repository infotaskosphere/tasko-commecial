"""The four AOC-4 drafts: Form AOC-4, Form AOC-2, and the extracts of the Auditor's and the Board's reports.

Every question and number follows the MCA web forms, without the emblem, marked DRAFT. What comes from the signed
papers, the master data, the app's own Directors' report or was typed is black. What the app worked out, assumed or
read from a faint scan is highlighted yellow, to be checked before filing. What nothing says is a blank line.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend import roc_compliance_text as text
from backend.roc_compliance_text import BLANK, b, p, table, together, v

MARK = "background-color:#ffff00"                     # the yellow highlight, on screen and in Word and PDF
FORMS = ("aoc4_form", "aoc2_form", "audit_extract", "board_extract")
CRORE = 10_000_000


def marked(body: str) -> str:
    return f'<span style="{MARK}">{body}</span>'


def ans(value: Any, sure: bool = True) -> str:
    """An answer: highlighted when it is worked out, assumed or faintly read."""
    body = v(value)
    return body if sure or body == BLANK else marked(body)


def _num(value: Any) -> Optional[float]:
    s = str(value if value is not None else "").replace(",", "").strip()
    if not s or s == "-":
        return None
    negative = s.startswith("(") and s.endswith(")")
    try:
        number = float(s.strip("()"))
    except ValueError:
        return None
    return -number if negative else number


def _fig(n: Optional[float]) -> str:
    """Absolute rupees, as the form asks: no commas, no rounding into lakhs."""
    if n is None:
        return ""
    body = f"{abs(n):.2f}".rstrip("0").rstrip(".")
    return f"-{body}" if n < 0 and body != "0" else body


def _day(value: Any) -> Optional[date]:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(value or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


def _slash(value: Any) -> str:
    d = _day(value)
    return d.strftime("%d/%m/%Y") if d else str(value or "").strip()


def _typed(d: Dict[str, Any], key: str, default: str = "", sure: bool = False) -> str:
    """What the person typed for this box; else the default, highlighted unless it is certain."""
    typed = d["aoc"].get(key, "")
    return ans(typed) if typed else (ans(default, sure) if default else BLANK)


# ── layout ─────────────────────────────────────────────────────────────────────

def _head(d: Dict[str, Any], form: str, title: str, rule_text: str) -> str:
    running = (f'<div data-running-head="1">' + p(marked(b("DRAFT")) + f" &middot; {form} &middot; {v(d['name'])} &middot; FY {v(d['fy'])}",
                                                  "right", 0) + text.rule() + "</div>")
    return (running + text.center(b(title), 4) + text.center(rule_text, 6) +
            text.center("Highlighted in " + marked("yellow") + ": worked out, assumed or faintly read. Check each one before filing.", 10))


def _part(title: str) -> str:
    return p(b(title), "left", 4, keep=True)


def _ask(rows: Sequence[Tuple[str, str]], widths: Tuple[int, int] = (60, 40)) -> str:
    return table([[q, a] for q, a in rows], list(widths), head=0)


def _paragraphs(d: Dict[str, Any], key: str, missing: str = "NA") -> str:
    """A section of the auditor's report as printed, the faintly read words highlighted."""
    report = d["report"]
    body = report.get(key, "")
    if not body:
        if not report.get("opinion") and not report.get("legal"):
            return p(BLANK, "left", 8)
        return p(missing if not report.get("scanned") else marked(missing), "left", 8)
    unsure = sorted((w for w in d["unsure"].get(key, []) if w), key=len, reverse=True)
    pattern = re.compile("(" + "|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in unsure) + ")") if unsure else None
    out = []
    for line in body.split("\n"):
        pieces = pattern.split(line) if pattern else [line]
        out.append(p("".join(marked(html.escape(x, quote=False)) if i % 2 else html.escape(x, quote=False)
                             for i, x in enumerate(pieces)), "justify", 4))
    return "".join(out)


def _declaration(d: Dict[str, Any], lead: str) -> str:
    signer = d["sign1"]
    return together(_part("Declaration"),
                    p(f"{lead} vide resolution number {_typed(d, 'resolution_no')} dated {_typed(d, 'resolution_date')} to sign this "
                      "form and declare that all the requirements of the Companies Act, 2013 and the rules made thereunder in respect of "
                      "the subject matter of this form and matters incidental thereto have been complied with."),
                    p("Whatever is stated in this form and in the attachments thereto is true, correct and complete, no information "
                      "material to the subject matter of this form has been suppressed or concealed, and all the required attachments "
                      "have been completely and legibly attached."),
                    _ask([("To be digitally signed by (DIN)", ans(signer.get("din"))), ("Name", ans(signer.get("name"))),
                          ("Designation", ans("Director" if signer.get("name") else ""))]))


# ── what the accounts say ──────────────────────────────────────────────────────

class _Accounts:
    """Balance sheet and profit and loss figures of both years, with whether each can be relied on."""
    LIABILITIES = ["share_capital", "reserves", "minority_interest", "long_term_borrowings", "deferred_tax_liability", "other_long_term_liabilities",
                   "long_term_provisions", "short_term_borrowings", "payables_msme", "payables_other", "trade_payables",
                   "other_current_liabilities", "short_term_provisions"]
    ASSETS = ["ppe", "intangibles", "cwip", "non_current_investments", "deferred_tax_asset", "long_term_loans",
              "other_non_current_assets", "current_investments", "inventories", "trade_receivables", "cash", "short_term_loans",
              "other_current_assets"]

    def __init__(self, d: Dict[str, Any]):
        self.d = d
        self.rows = {str(r[0]).strip().lower(): [_num(x) for x in (list(r[1:3]) + ["", ""])[:2]] for r in d["statements"] if r}
        self.read = [any(self._row(k)[y] is not None for k in self.LIABILITIES + self.ASSETS) for y in (0, 1)]
        self.tallies = [self.read[y] and abs(self.total(self.LIABILITIES, y) - self.total(self.ASSETS, y)) <= self.slack
                        for y in (0, 1)]

    @property
    def slack(self) -> float:
        return _num(self.d["details"].get("tolerance")) or 2

    def _row(self, key: str) -> List[Optional[float]]:
        return self.rows.get(key.replace("_", " ").lower(), [None, None])

    def balance(self, key: str, year: int) -> Optional[float]:
        """A line that is not in a balance sheet that was read is nil."""
        value = self._row(key)[year]
        if key in ("payables_msme", "payables_other") and value is None and self._row("trade_payables")[year]:
            return None                        # there are payables, but the accounts did not give the split
        return 0.0 if value is None and self.read[year] else value

    def total(self, keys: List[str], year: int) -> float:
        return sum(self._row(k)[year] or 0.0 for k in keys)

    def cell(self, key: str, year: int) -> str:
        value = self.balance(key, year)
        return ans(_fig(value), self.tallies[year] or bool(self._row(key)[year]))

    def borrowed(self, key: str, year: int, secured: str, lender: Optional[str] = None) -> Optional[float]:
        """The part of a borrowing line that is `secured` or "unsecured" (by one kind of lender, or all), from the
        break-up in the notes; None when there is money borrowed and no break-up that adds up to it."""
        total = self.balance(key, year)
        if total is None:
            return None
        start = f"{key.replace('_', ' ').lower()} - "
        parts = {name[len(start):]: row[year] for name, row in self.rows.items() if name.startswith(start) and row[year] is not None}
        if not parts:
            return 0.0 if not total else None
        if abs(sum(parts.values()) - total) > self.slack:          # the line or a part was changed by hand
            return None
        return sum(v for name, v in parts.items()
                   if name.startswith(secured + ",") and (lender is None or name.endswith(", " + lender)))

    def account(self, key: str, year: int) -> Optional[float]:
        row = self.d["accounts"].get(key) or []
        return _num(row[year]) if len(row) > year else None

    def faint(self, key: str) -> bool:
        row = self.d["accounts"].get(key) or []
        return len(row) > 2 and row[2] == "?"


def _figures(d: Dict[str, Any], year: int) -> Dict[str, Optional[float]]:
    """The totals the Directors' report works out, as numbers."""
    f = (d["fin"] if year == 0 else d.get("prev")) or {}
    keys = ("revenue", "other_income", "total_revenue", "total_expenses", "prior_period", "exceptional", "pbt", "current_tax",
            "deferred_tax", "earlier_tax", "pat")
    out = {k: _num(f.get(k)) for k in keys}
    if year == 1 and d.get("first_year"):
        return {k: None for k in keys}
    if out["pat"] is not None:
        for k in ("other_income", "prior_period", "exceptional", "current_tax", "deferred_tax", "earlier_tax"):
            out[k] = out[k] or 0.0
    return out


def _net_worth(acc: _Accounts, year: int) -> Optional[float]:
    capital, reserves = acc.balance("share_capital", year), acc.balance("reserves", year)
    return None if capital is None or reserves is None else capital + reserves


def _is_csr(d: Dict[str, Any], acc: _Accounts) -> Tuple[bool, bool]:
    """(Section 135 applies, the figures to say so are there)."""
    now = _figures(d, 0)
    worth, turnover, profit = _net_worth(acc, 0), now["revenue"], now["pat"]
    applies = (worth or 0) >= 500 * CRORE or (turnover or 0) >= 1000 * CRORE or (profit or 0) >= 5 * CRORE
    return applies, turnover is not None and profit is not None


def _related_total(d: Dict[str, Any]) -> Tuple[str, bool]:
    """AS-18 value: nil for an Ind AS company (AS-18 does not apply to it), else what the related party note adds up to."""
    said = " ".join(d["report"].get(k, "") for k in ("opinion", "management", "legal"))
    if re.search(r"Indian Accounting Standards|\bInd[ -]AS\b", said):
        return "0", True
    amounts = [_num(x) for x in d["related_amounts"]]
    total = sum(x for x in amounts if x is not None)
    return _fig(total), not amounts


def _qualified(d: Dict[str, Any]) -> str:
    """The kind of opinion when it is not clean, else ""."""
    title = d["report"].get("opinion_title", "")
    if title:
        return title
    said = str(d["details"].get("opinion") or "")
    return said if said and not re.search(r"unqualified|unmodified|clean", said, re.I) else ""


# ── Form AOC-2 ─────────────────────────────────────────────────────────────────

def aoc2_form(d: Dict[str, Any]) -> str:
    def deals(group: str) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
        return [(party, deal) for party in d["related"][group] for deal in party["deals"]]

    def block(no: int, party: Dict[str, Any], deal: Dict[str, Any], arms: bool) -> str:
        ok = deal["answered"]            # not yet gone through on screen: all of it is as read from the notes
        rows = [("Corporate identity number (CIN), FCRN, LLPIN, FLLPIN, PAN or other registration number", ans(party.get("cin"), ok)),
                ("Name(s) of the related party", ans(party["party"], ok)), ("Nature of relationship", ans(party["relation"], ok)),
                ("Nature of contracts/ arrangements/ transactions", ans(deal["nature"], ok)),
                ("Duration of the contracts/ arrangements/ transactions", ans(deal["duration"] if deal["duration"] != "-" else "NA", ok)),
                ("Salient terms including actual/ expected contractual amount", ans(deal["amount"], ok))]
        if not arms:
            rows.append(("Justification for entering into such contracts or arrangements or transactions", ans(deal["justification"], ok)))
        rows += [("Date of approval by the Board (DD/MM/YYYY)", ans(deal["approval"], ok)),
                 ("Amount paid as advances, if any", ans(deal["advance"] if deal["advance"] != "-" else "NA", ok))]
        if not arms:
            rows += [("Date on which the resolution was passed in general meeting under the first proviso to section 188",
                      ans(deal["special"] if deal["special"] != "-" else "", ok)), ("SRN of MGT-14", BLANK)]
        return p(b(f"Block - {no}"), "left", 3, keep=True) + _ask(rows, (50, 50))

    other, arms = deals("other"), deals("arms")
    waiting = any(not deal["answered"] for _, deal in other + arms)
    out = [_head(d, "Form AOC-2", "FORM NO. AOC-2<br>Form for disclosure of particulars of contracts/ arrangements entered into by the company "
                                  "with related parties",
                 "[Pursuant to clause (h) of sub-section (3) of section 134 of the Act and Rule 8(2) of the Companies (Accounts) Rules, 2014]"),
           _ask([("Name of the Company", ans(d["name"]))]),
           _part("1. Details of contracts or arrangements or transactions not at arm's length basis"),
           _ask([("Number of contracts or arrangements or transactions not at arm's length basis", ans(str(len(other)), not waiting))])]
    out += [block(i, party, deal, False) for i, (party, deal) in enumerate(other, 1)]
    out += [_part("2. Details of material contracts or arrangements or transactions at arm's length basis"),
            _ask([("Number of material contracts or arrangements or transactions at arm's length basis", ans(str(len(arms)), not waiting))])]
    out += [block(i, party, deal, True) for i, (party, deal) in enumerate(arms, 1)]
    out += [_part("Attachments"), _ask([("Optional Attachment", "")]),
            _declaration(d, "I am authorised by the Board of Directors of the Company")]
    return "".join(out)


# ── Extract of Auditor's Report (Standalone) ───────────────────────────────────

CARO_ROWS = [("Property, Plant and Equipment and Intangible Assets", "i"), ("Inventories", "ii"), ("Loans given by the company", "iii"),
             ("Loan to Directors and Investment by the Company", "iv"), ("Acceptance of Public Deposits", "v"),
             ("Maintenance of Cost records", "vi"), ("Statutory dues", "vii"), ("Term loans", "ix"), ("The utilization of funds", ""),
             ("Fraud noticed", "xi"), ("Disclosure of unrecorded Income", "viii"), ("Nidhi Company", "xii"),
             ("Related Party Transactions", "xiii"), ("Private placement or Preferential Issues", "x"), ("Non-Cash Transactions", "xv"),
             ("Registration under RBI Act", "xvi"), ("Internal audit", "xiv"), ("Cash losses", "xvii"),
             ("Resignation of the statutory auditors", "xviii"), ("Material uncertainty", "xix"),
             ("Transfer of unspent CSR amount to Fund specified in Schedule VII/ special account", "xx")]
