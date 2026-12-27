"""The four AOC-4 drafts: Form AOC-4, Form AOC-2, and the extracts of the Auditor's and the Board's reports.

Every question and number follows the MCA web forms, without the emblem, marked DRAFT. What comes from the signed
papers, the master data, the app's own Directors' report or was typed is black. What the app worked out, assumed or
read from a faint scan is red, to be checked before filing. What nothing says is a blank line.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend import roc_compliance_text as text
from backend.roc_compliance_text import BLANK, b, p, table, together, v

RED = "#c00000"
RED_MARK = f"color:{RED}"
FORMS = ("aoc4_form", "aoc2_form", "audit_extract", "board_extract")
CRORE = 10_000_000


def red(body: str) -> str:
    return f'<span style="{RED_MARK}">{body}</span>'


def ans(value: Any, sure: bool = True) -> str:
    """An answer: red when it is worked out, assumed or faintly read."""
    body = v(value)
    return body if sure or body == BLANK else red(body)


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
    """What the person typed for this box; else the default, red unless it is certain."""
    typed = d["aoc"].get(key, "")
    return ans(typed) if typed else (ans(default, sure) if default else BLANK)


# ── layout ─────────────────────────────────────────────────────────────────────

def _head(d: Dict[str, Any], form: str, title: str, rule_text: str) -> str:
    running = (f'<div data-running-head="1">' + p(red(b("DRAFT")) + f" &middot; {form} &middot; {v(d['name'])} &middot; FY {v(d['fy'])}",
                                                  "right", 0) + text.rule() + "</div>")
    return (running + text.center(b(title), 4) + text.center(rule_text, 6) +
            text.center("Shown in " + red("red") + ": worked out, assumed or faintly read. Check each one before filing.", 10))


def _part(title: str) -> str:
    return p(b(title), "left", 4, keep=True)


def _ask(rows: Sequence[Tuple[str, str]], widths: Tuple[int, int] = (60, 40)) -> str:
    return table([[q, a] for q, a in rows], list(widths), head=0)


def _years(d: Dict[str, Any], rows: Sequence[Sequence[str]], first: str = "Particulars",
           heads: Optional[List[str]] = None) -> str:
    heads = heads or [f"Current period (Rs.)<br>{v(d['year_end'])}", f"Previous period (Rs.)<br>31/03/{int(d['year_end'][-4:]) - 1}"]
    return table([[first] + heads] + [list(r) for r in rows], [52, 24, 24], aligns=["left", "right", "right"])


def _paragraphs(d: Dict[str, Any], key: str, missing: str = "NA") -> str:
    """A section of the auditor's report as printed, the faintly read words in red."""
    report = d["report"]
    body = report.get(key, "")
    if not body:
        if not report.get("opinion") and not report.get("legal"):
            return p(BLANK, "left", 8)
        return p(missing if not report.get("scanned") else red(missing), "left", 8)
    unsure = sorted((w for w in d["unsure"].get(key, []) if w), key=len, reverse=True)
    pattern = re.compile("(" + "|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in unsure) + ")") if unsure else None
    out = []
    for line in body.split("\n"):
        pieces = pattern.split(line) if pattern else [line]
        out.append(p("".join(red(html.escape(x, quote=False)) if i % 2 else html.escape(x, quote=False)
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
    LIABILITIES = ["share_capital", "reserves", "long_term_borrowings", "deferred_tax_liability", "other_long_term_liabilities",
                   "long_term_provisions", "short_term_borrowings", "payables_msme", "payables_other", "other_current_liabilities",
                   "short_term_provisions"]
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
        return 0.0 if value is None and self.read[year] else value

    def total(self, keys: List[str], year: int) -> float:
        return sum(self._row(k)[year] or 0.0 for k in keys)

    def cell(self, key: str, year: int) -> str:
        value = self.balance(key, year)
        return ans(_fig(value), self.tallies[year] or bool(self._row(key)[year]))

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


# ── Form AOC-4 ─────────────────────────────────────────────────────────────────

def aoc4_form(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    details, auditor = d["details"], d["auditor"]
    now, was = _figures(d, 0), _figures(d, 1)
    fy_end = int(d["year_end"][-4:])
    signed_fs = _slash(details.get("signed_on"))
    approved = d["report_date"]
    agm_due = (f"31/12/{fy_end}" if d["first_year"] else f"30/09/{fy_end}")
    signers = [s for s in (d["sign1"], d["sign2"]) if s.get("name")] or [{}]

    def signatories(when: str, sure: bool) -> str:
        return table([["DIN or PAN", "Name", "Designation", "Date of signing"]] +
                     [[ans(s.get("din")), ans(s.get("name")), ans("Director" if s.get("name") else ""), ans(when, sure)] for s in signers],
                     [18, 44, 18, 20])

    firm = details.get("firm_name", "")
    address = auditor.get("address", "")
    pin = re.search(r"\b([1-9]\d{2}\s?\d{3})\b", address)
    out = [
        _head(d, "Form AOC-4", "FORM NO. AOC-4<br>Form for filing financial statement and other documents with the Registrar",
              "[Pursuant to section 137 of the Companies Act, 2013 and sub-rule (1) of Rule 12 of the Companies (Accounts) Rules, 2014]"),
        p("Figures are in absolute rupees.", "left", 6),
        _part("SEGMENT I: GENERAL INFORMATION OF THE COMPANY AND PARTICULARS IN RESPECT OF BALANCE SHEET"),
        _part("Part A - General information of the Company"),
        _ask([("1 (a) Corporate identity number (CIN)", ans(d["cin"])),
              ("(b) Authorised capital of the company as on the date of filing", ans(details.get("authorized_capital"))),
              ("(c) Number of members of the company as on the date of filing",
               _typed(d, "members", str(len(d["members"])) if d["members"] else "")),
              ("2 (a) Name of the company", ans(d["name"])), ("(b) Address of the registered office of the company", ans(d["office"])),
              ("(c) e-mail ID of the company", ans(d["email"])),
              ("3 Financial year: From (DD/MM/YYYY)", ans(f"01/04/{fy_end - 1}")), ("To (DD/MM/YYYY)", ans(d["year_end"])),
              ("4 (a) Date of Board meeting in which financial statements are approved", ans(approved, approved in d["meetings"])),
              ("(b) (i) Nature of financial statements", ans("Adopted Financial statements")), ("(ii) Nature of revision", "NA"),
              ("(iii) Whether provisional financial statements filed earlier", ans("No")),
              ("(iv) Whether adopted in adjourned AGM", ans("No")), ("(v) Date of adjourned AGM", "NA"),
              ("(vi) SRN of form INC-28", "NA"), ("(vii) SRN of form AOC-4", "NA"), ("(viii) Date of order of competent authority", "NA")]),
        p("(c) Details of director(s) and others who have signed the financial statements", "left", 3, keep=True),
        signatories(signed_fs or approved, bool(signed_fs)),
        _ask([("5 (a) Date of Board meeting in which the Board's report under section 134 was approved", ans(approved, approved in d["meetings"]))]),
        p("(b) Details of director(s) who have signed the Board's report", "left", 3, keep=True),
        signatories(approved, approved in d["meetings"]),
        _ask([("6 Date of signing of reports on the financial statements by the auditors", ans(signed_fs)),
              ("7 (a) Whether annual general meeting (AGM) held", _typed(d, "agm_held", "Yes" if d["agm"] else "", bool(d["agm"]) and _day(d["agm"]) <= date.today())),
              ("(b) If yes, date of AGM", ans(d["agm"])), ("(c) Due date of AGM", ans(agm_due, not d["first_year"])),
              ("(d) Whether any extension for AGM granted", ans("No")), ("(e) SRN of GNL-1", "NA"),
              ("(f) Due date of AGM after grant of extension", "NA"),
              ("8 (a) Whether the company is a subsidiary company as defined under section 2(87)", _typed(d, "is_subsidiary", "No", True)),
              ("(b) CIN of the holding company", _typed(d, "holding_cin", "NA", True)), ("(c) Name of the holding company", _typed(d, "holding_name", "NA", True)),
              ("(d) Provision pursuant to which the company has become a subsidiary", "NA"),
              ("(e) Whether the company has a subsidiary, associate company or joint venture", _typed(d, "has_subsidiary", "No", True)),
              ("9 SRN of Form ADT-1", _typed(d, "adt1_srn")), ("Number of Auditors", ans("1")),
              ("(a) Income-tax PAN of auditor or auditor's firm", _typed(d, "auditor_pan")),
              ("(b) Category of auditor", ans("Auditor's firm" if firm else "Individual", bool(firm))),
              # a firm is known by its registration number, not by the member who signs: kept red to be confirmed
              ("(c) Membership number of auditor or auditor's firm's registration number",
               ans(details.get("frn"), False) if firm else ans(auditor.get("mem_no"))),
              ("(d) Name of the auditor or auditor's firm", ans(firm or auditor.get("name"), bool(firm) or bool(auditor.get("name")))),
              ("(e) Address Line 1", ans(address)), ("Country", ans("India" if address else "", False)),
              ("Pin Code", ans(pin[1].replace(" ", "") if pin else "", False)), ("City", _typed(d, "auditor_city", d["place"])),
              ("State/UT", _typed(d, "auditor_state")),
              ("(f) (i) Name of the member signing for the firm", ans(auditor.get("name"))), ("(ii) Membership number", ans(auditor.get("mem_no"))),
              ("10 (a) Type of Industry", ans("Commercial & Industrial")), ("(b) Whether Schedule III of the Companies Act, 2013 is applicable", ans("Yes")),
              ("11 Whether consolidated financial statements required", ans("No")),
              ("12 (a) Whether books of account and other relevant books and papers are maintained in electronic form", _typed(d, "books_electronic", "Yes")),
              ("(b) Complete postal address of the place of maintenance of computer servers", _typed(d, "server_address")),
              ("(c) Particulars of the service provider, if any", ""), ("(i) Name of the service provider", _typed(d, "service_provider", "NA")),
              ("(ii) Internet protocol address of the service provider", "NA"), ("(iii) Location of the service provider", "NA"),
              ("(iv) Whether books are maintained on cloud", _typed(d, "cloud", "No")), ("(v) Address as provided by the service provider", "NA")]),
    ]

    def line(label: str, key: str) -> List[str]:
        return [label, acc.cell(key, 0), acc.cell(key, 1)]

    nil = lambda label: [label] + [ans("0", acc.tallies[y]) if acc.read[y] else BLANK for y in (0, 1)]

    def total(label: str, keys: List[str]) -> List[str]:
        return [b(label)] + [ans(_fig(acc.total(keys, y)) if acc.read[y] else "", acc.tallies[y]) for y in (0, 1)]

    out += [
        _part("Part B - Balance Sheet (PART I - BALANCE SHEET)"),
        _years(d, [
            [b("I EQUITY AND LIABILITIES"), "", ""], ["(1) Shareholders' Funds", "", ""], line("(a) Share capital", "share_capital"),
            line("(b) Reserves and surplus", "reserves"), nil("(c) Money received against share warrants"),
            nil("(2) Share application money pending allotment"), ["(3) Non-current liabilities", "", ""],
            line("(a) Long term borrowings", "long_term_borrowings"), line("(b) Deferred tax liabilities (net)", "deferred_tax_liability"),
            line("(c) Other long-term liabilities", "other_long_term_liabilities"), line("(d) Long term provisions", "long_term_provisions"),
            ["(4) Current liabilities", "", ""], line("(a) Short term borrowings", "short_term_borrowings"), ["(b) Trade payables", "", ""],
            line("(i) Micro enterprises and small enterprises", "payables_msme"), line("(ii) Creditors other than micro and small enterprises", "payables_other"),
            line("(c) Other current liabilities", "other_current_liabilities"), line("(d) Short term provisions", "short_term_provisions"),
            total("Total", acc.LIABILITIES),
            [b("II ASSETS"), "", ""], ["1 Non-current assets", "", ""], ["(a) Property, Plant and Equipment and Intangible Assets", "", ""],
            line("(i) Property, Plant and Equipment", "ppe"), line("(ii) Intangible assets", "intangibles"), line("(iii) Capital work-in-progress", "cwip"),
            nil("(iv) Intangible assets under development"), line("(b) Non-current Investments", "non_current_investments"),
            line("(c) Deferred tax assets (net)", "deferred_tax_asset"), line("(d) Long term loans and advances", "long_term_loans"),
            line("(e) Other non-current assets", "other_non_current_assets"), ["2 Current assets", "", ""],
            line("(a) Current Investments", "current_investments"), line("(b) Inventories", "inventories"),
            line("(c) Trade receivables", "trade_receivables"), line("(d) Cash and cash equivalents", "cash"),
            line("(e) Short term loans and advances", "short_term_loans"), line("(f) Other current assets", "other_current_assets"),
            total("Total", acc.ASSETS)]),
    ]

    # break-ups: the balance sheet gives one figure; which sub-line it belongs to is in the notes, so it is put in
    # the general line and left red
    def pair(key: Optional[str], sure_if_nil: bool = True) -> List[str]:
        cells = []
        for y in (0, 1):
            value = acc.balance(key, y) if key else (0.0 if acc.read[y] else None)
            cells.append(ans(_fig(value), value == 0 and sure_if_nil and acc.tallies[y]))
        return cells

    def under(label: str) -> Optional[List[str]]:
        return [label[:-1], "", ""] if label.endswith("~") else None

    def breakup(title: str, key: str, lines: List[str], into: int, totals: List[str], after: List[str]) -> List[Any]:
        rows = [under(label) or [label] + (pair(key) if i == into else pair(None)) for i, label in enumerate(lines)]
        rows += [[b(t)] + pair(key) for t in totals]
        rows += [under(a) or ([a[:-1]] + pair(key) if a.endswith("=") else [a] + pair(None)) for a in after]
        return [_part(title), _years(d, rows)]

    loans = ["1 Capital advances", "2 Loans and advances to other related parties", "3 Other loans and advances"]
    out += [_part("II Break-up of figures in Balance sheet (Amount in Rupees)")]
    out += breakup("A Details of long term borrowings (unsecured)", "long_term_borrowings",
                   ["1 Bonds/ debentures", "2 Term loans~", "a From banks", "b From other parties", "3 Deferred payment liabilities",
                    "4 Deposits", "5 Loans and advances from related parties", "6 Long term maturities of finance lease obligations",
                    "7 Other loans and advances"], 8, ["Total long-term borrowings (unsecured)"],
                   ["8 Out of above total, aggregate amount guaranteed by directors"])
    out += breakup("B Details of short-term borrowings (unsecured)", "short_term_borrowings",
                   ["1 Loans repayable on demand~", "a From banks", "b From other parties",
                    "2 Loans and advances from related parties", "3 Deposits", "4 Other loans and advances"], 5,
                   ["Total short-term borrowings (unsecured)"], ["5 Out of above total, aggregate amount guaranteed by directors"])
    out += breakup("C Details of long-term loans and advances (unsecured, considered good)", "long_term_loans", loans, 2,
                   ["Total long term loans and advances"],
                   ["4 Less: provision/ allowance for bad and doubtful loans and advances~", "a From related parties", "b From others",
                    "5 Net long term loans and advances (unsecured, considered good)=", "6 Loans and advances due by directors/ other officers"])
    out += [_part("D Details of long-term loans and advances (doubtful)"),
            _years(d, [under(label) or [label] + pair(None) for label in
                       loans + ["Total long term loans and advances", "4 Less: provision/ allowance for bad and doubtful loans and advances~",
                                "a From related parties", "b From others", "5 Net long term loans and advances (doubtful)",
                                "6 Loans and advances due by directors/ other officers"]])]
    out += breakup("E Details of trade receivables", "trade_receivables",
                   ["1 Secured, considered good", "2 Unsecured, considered good", "3 Doubtful"], 1, ["Total trade receivables"],
                   ["4 Less: provision for bad and doubtful debts", "5 Net trade receivables=", "6 Debt due by directors/ other officers"])

    worth = _net_worth(acc, 0)
    borrowed = (acc.balance("long_term_borrowings", 0) or 0) + (acc.balance("short_term_borrowings", 0) or 0)
    fixed_assets = (acc.balance("ppe", 0) or 0) + (acc.balance("intangibles", 0) or 0)
    related, related_sure = _related_total(d)
    depreciation = acc.account("depreciation", 0)
    params: List[Tuple[str, str]] = []
    for no, label in enumerate((
            "Amount of issue for contracts without payment received in cash during reporting period", "Share application money given",
            "Share application money given during the reporting period", "Share application money received during the reporting period",
            "Share application money received and due for refund", "Paid-up capital held by foreign company (number and %)",
            "Paid-up capital held by foreign holding company and/ or through its subsidiaries (number and %)",
            "Number of shares bought back during the reporting period", "Deposits accepted or renewed during the reporting period",
            "Deposits matured and claimed but not paid during the reporting period", "Deposits matured and claimed but not paid",
            "Deposits matured, but not claimed", "Unclaimed matured debentures", "Debentures claimed but not paid",
            "Interest on deposits accrued and due but not paid", "Unpaid dividend", "Investment in subsidiary companies",
            "Investment in government companies", "Capital reserve",
            "Amount due for transfer to Investor Education and Protection Fund (IEPF)", "Inter-corporate deposits",
            "Gross value of transaction as per AS-18 (if applicable)", "Capital subsidies or grants received from government authorities",
            "Calls unpaid by directors", "Calls unpaid by others", "Forfeited shares (amount originally paid-up)", "Forfeited shares reissued",
            "Borrowing from foreign institutional agencies", "Borrowing from foreign companies", "Inter-corporate borrowings - secured",
            "Inter-corporate borrowings - unsecured", "Commercial Paper", "Conversion of warrants into equity shares during the period",
            "Conversion of warrants into preference shares during the period", "Conversion of warrants into debentures during the period",
            "Warrants issued during the reporting period (in foreign currency)", "Warrants issued during the reporting period (in Rupees)",
            "Default in payment of short-term borrowings and interest thereon", "Default in payment of long-term borrowings and interest thereon"), 1):
        value = ans(related, related_sure) if no == 22 else ans("0")
        params.append((f"{no} {label}", value))
    params += [("40 (a) Whether any operating lease has been converted to financial lease or vice-versa", ans("No")),
               ("(b) Details of such conversion", "NA"), ("41 Net Worth of the company", ans(_fig(worth), acc.tallies[0])),
               ("42 Number of shareholders to whom shares allotted under private placement during the period", ans("0")),
               ("43 Secured Loan", ans("0") if not borrowed and acc.tallies[0] else ans("0", False)),
               ("44 Gross Property, Plant and Equipment and Intangible Assets", ans(_fig(fixed_assets), not fixed_assets and acc.tallies[0])),
               ("45 Depreciation and amortization", ans(_fig(depreciation or 0.0), depreciation is not None or not fixed_assets)),
               ("46 Miscellaneous expenditure to the extent not written off or adjusted", ans("0")),
               ("47 Unhedged Foreign Exchange Exposure", ans("0"))]
    out += [_part("III Financial parameters - Balance sheet items (Amount in Rupees) as on financial year end date"),
            _ask(params, (74, 26))]

    face = _num(d["face_value"]) or 10
    held = _num(d["total_shares"])
    capital = [acc.balance("share_capital", 0), acc.balance("share_capital", 1)]
    end_shares = held or (capital[0] / face if capital[0] is not None else None)
    opening = capital[1] if not d["first_year"] else 0.0
    start_shares = None if opening is None else (end_shares if opening == capital[0] else opening / face)
    agrees = not held or capital[0] is None or abs(held * face - capital[0]) <= 1
    change = None if capital[0] is None or opening is None else capital[0] - opening

    def capital_row(label: str, shares: Optional[float], amount: Optional[float], sure: bool) -> List[str]:
        return [label, ans(_fig(shares), sure), ans(_fig(amount), sure), ans(_fig(amount), sure), ans("0")]

    nil4 = lambda label: [label, ans("0"), ans("0"), ans("0"), ans("0")]
    up = change is not None and change > 0
    down = change is not None and change < 0
    other = lambda label, on: ([label, ans(_fig(abs(change) / face), False), ans(_fig(abs(change)), False), ans(_fig(abs(change)), False), ans("0", False)]
                               if on else nil4(label))
    rows = [["Particulars", "Number of shares", "Total nominal amount", "Total paid-up amount", "Total premium"],
            [b("(i) Equity shares"), "", "", "", ""],
            capital_row("At the beginning of the year", start_shares, opening, agrees and change == 0),
            ["(a) Increase during the year", "", "", "", ""]]
    rows += [nil4(x) for x in ("i Public Issues", "ii Rights issue", "iii Bonus issue", "iv Private Placement/ Preferential allotment",
                               "v ESOPs", "vi Sweat equity shares allotted", "vii Conversion of Preference share",
                               "viii Conversion of Debentures", "ix GDRs/ADRs")]
    rows += [other("x Others, specify", up), ["(b) Decrease during the year", "", "", "", ""]]
    rows += [nil4(x) for x in ("i Buy-back of shares", "ii Shares forfeited", "iii Reduction of share capital")]
    rows += [other("iv Others, specify", down), capital_row("(c) At the end of the year", end_shares, capital[0], agrees),
             [b("(ii) Preference shares"), "", "", "", ""]]
    rows += [nil4(x) for x in ("At the beginning of the year", "(a) Increase during the year", "i Issues of shares",
                               "ii Re-issue of forfeited shares", "iii Others, specify", "(b) Decrease during the year",
                               "i Redemption of shares", "ii Shares forfeited", "iii Reduction of share capital", "iv Others, specify",
                               "(c) At the end of the year")]
    out += [_part("IV Share capital raised during the reporting period (Amount in Rupees)"),
            table(rows, [40, 15, 15, 15, 15], aligns=["left"] + ["right"] * 4),
            _part("V Details of Specified Bank Notes (SBN) held and transacted from 8 November 2016 to 30 December 2016"),
            table([["Particulars", "SBNs", "Other denomination notes", "Total"]] +
                  [[x, "", "", ""] for x in ("1 Closing cash in hand as on 08.11.2016", "2 (+) Permitted receipts", "3 (-) Permitted payments",
                                             "4 (-) Amount deposited in Banks", "5 Closing cash in hand as on 30.12.2016")], [52, 16, 16, 16]),
            _part("VI Details related to cost records and cost audit"),
            _ask([("1 Whether maintenance of cost records has been mandated under the Companies (Cost Records and Audit) Rules, 2014", _typed(d, "cost_records", "No")),
                  ("If yes, Central Excise Tariff Act Heading", "NA"),
                  ("2 Whether audit of cost records has been mandated", _typed(d, "cost_audit", "No", True)),
                  ("If yes, Central Excise Tariff Act Heading", "NA")], (74, 26))]

    out += _profit_and_loss(d, acc, now, was, fy_end, related, related_sure, end_shares)

    applies, known = _is_csr(d, acc)
    paid = acc.balance("share_capital", 0) or 0
    public = details.get("company_type") == "public"
    secretarial = (public and (paid >= 50 * CRORE or (now["revenue"] or 0) >= 250 * CRORE)) or borrowed >= 100 * CRORE
    out += [
        _part("SEGMENT III: DISCLOSURE ABOUT RELATED PARTY TRANSACTIONS"),
        _ask([("1 Whether any transactions entered with related party?", ans("Yes" if d["related_amounts"] else "No", bool(d["related_amounts"])))]),
        _part("SEGMENT IV: AUDITOR'S REPORT"),
        _ask([("I (a) In case of a government company, whether the C&amp;AG has commented upon or supplemented the audit report under section 143", ans("Not Applicable")),
              ("(b) Details of comments and the Board's replies", "NA"),
              ("(c) Whether the C&amp;AG has conducted supplementary or test audit under section 143", ans("No")),
              ("II Whether the auditors have reported on disclosures of holdings and dealings in Specified Bank Notes (8 November 2016 to 30 December 2016)", ans("No"))]),
        _part("SEGMENT V: REPORTING OF CORPORATE SOCIAL RESPONSIBILITY"),
        _ask([("1 CSR applicability pursuant to (Section 135 / Report for unspent CSR amount / Not applicable)",
               ans("Section 135" if applies else "Not applicable", known and not applies))]),
        _part("SEGMENT VI: MISCELLANEOUS"),
        _ask([("1 Whether the Secretarial Audit is applicable", ans("Yes" if secretarial else "No", not secretarial)),
              ("2 Whether the secretarial audit report has been qualified or has any observation", ans("No", not secretarial)),
              ("3 Number of observations made", ans("0", not secretarial)),
              ("5 Details of signatories of the secretarial audit report", "")]
             + [(x, BLANK if secretarial else "NA") for x in (
                 "(a) Category of secretarial auditor", "(b) Name of secretarial audit firm", "(c) Firm's registration number",
                 "(d) Membership number", "(e) Certificate of practice number", "(f) Address of secretarial auditor",
                 "(g) PAN of secretarial auditor or firm", "(h) Date of signing the secretarial audit report")]),
        _part("Attachments"),
        _ask([("(a) Copy of financial statements duly authenticated as per section 134 (including auditors' report and other documents)", "To attach"),
              ("(b) Supplementary or test audit report under section 143", "NA"), ("(c) Details of comments of C&amp;AG of India", "NA"),
              ("(d) Secretarial Audit Report", "To attach" if secretarial else "NA"),
              ("(e) Statement of facts and reasons for not adopting the financial statements in the AGM", "NA"),
              ("(f) Statement of facts and reasons for not holding the AGM", "NA"), ("(g) Optional attachment(s), if any", "")]),
        _declaration(d, "I am authorised by the Board of Directors of the Company"),
        together(_part("Certificate by Practising Professional"),
                 p("I declare that I have been duly engaged for the purpose of certification of this form. It is hereby certified that I "
                   "have gone through the provisions of the Companies Act, 2013 and Rules thereunder for the subject matter of this form "
                   "and have verified the above particulars from the original/certified records maintained by the Company and found them "
                   "to be true, correct and complete. To be completed and signed by the certifying professional."),
                 _ask([("Chartered accountant / Cost accountant / Company secretary (in whole-time practice)", BLANK),
                       ("Whether associate or fellow", BLANK), ("Membership number", BLANK), ("Certificate of practice number", BLANK)])),
    ]
    return "".join(out)


def _profit_and_loss(d: Dict[str, Any], acc: _Accounts, now: Dict[str, Any], was: Dict[str, Any], fy_end: int,
                     related: str, related_sure: bool, shares: Optional[float]) -> List[str]:
    years = (now, was)
    heads = [f"Current period (Rs.)<br>01/04/{fy_end - 1} to 31/03/{fy_end}", f"Previous period (Rs.)<br>01/04/{fy_end - 2} to 31/03/{fy_end - 1}"]
    has = [y["revenue"] is not None for y in years]

    def cells(values: List[Optional[float]], sure: List[bool]) -> List[str]:
        return [ans(_fig(values[y]), sure[y]) if has[y] else BLANK for y in (0, 1)]

    def account(key: str, sure_if_missing: bool) -> List[str]:
        values = [acc.account(key, y) for y in (0, 1)]
        return cells([x or 0.0 for x in values], [(x is not None and not acc.faint(key)) or (x is None and sure_if_missing) for x in values])

    # which kind of turnover: what the notes call it, else judged from what the company buys and makes
    split: Dict[str, List[float]] = {k: [0.0, 0.0] for k in ("manufactured", "traded", "services")}
    guessed = [True, True]
    for y in (0, 1):
        revenue = years[y]["revenue"] or 0.0
        services, products = acc.account("sale_services", y), acc.account("sale_products", y)
        kind = "traded" if acc.account("purchases", y) else ("manufactured" if acc.account("materials", y) else "services")
        if services and products and abs(services + products - revenue) <= acc.slack:
            split["services"][y], split[kind if kind != "services" else "traded"][y], guessed[y] = services, products, False
            continue
        if services and abs(services - revenue) <= acc.slack:
            kind, guessed[y] = "services", False
        split[kind][y] = revenue
    turnover = lambda kind: [ans(_fig(split[kind][y]), not (guessed[y] and split[kind][y])) if has[y] else BLANK for y in (0, 1)]
    zero = lambda: [ans("0") if has[y] else BLANK for y in (0, 1)]

    interest = [acc.account("interest_income", y) or 0.0 for y in (0, 1)]
    dividend = [acc.account("dividend_income", y) or 0.0 for y in (0, 1)]
    other = [(years[y]["other_income"] or 0.0) - interest[y] - dividend[y] for y in (0, 1)]
    parts = ("materials", "purchases", "inventory_change", "employee", "managerial", "audit_fee", "insurance", "power", "finance", "depreciation")
    rest, rest_sure = [0.0, 0.0], [True, True]
    for y in (0, 1):
        total = years[y]["total_expenses"] or 0.0
        rest[y] = total - sum(acc.account(k, y) or 0.0 for k in parts)
        printed = acc.account("other_expenses", y)
        inside = sum(acc.account(k, y) or 0.0 for k in ("managerial", "audit_fee", "insurance", "power"))
        rest_sure[y] = rest[y] >= 0 and printed is not None and abs(printed - inside - rest[y]) <= acc.slack
    before = [None if not has[y] else (years[y]["total_revenue"] or 0) - (years[y]["total_expenses"] or 0) - (years[y]["prior_period"] or 0) for y in (0, 1)]
    after = [None if not has[y] else before[y] - (years[y]["exceptional"] or 0) for y in (0, 1)]
    sure = [True, True]
    eps = {}
    for key in ("eps_basic", "eps_diluted"):
        eps[key] = []
        for y in (0, 1):
            printed = acc.account(key, y)
            if printed is not None:
                eps[key].append(ans(f"{printed:.2f}", not acc.faint(key)))
            elif has[y] and shares:
                eps[key].append(ans(f"{(years[y]['pat'] or 0) / shares:.2f}", False))
            else:
                eps[key].append(BLANK)
    head = lambda label: [label, "", ""]
    out = [
        _part("SEGMENT II: INFORMATION AND PARTICULARS IN RESPECT OF PROFIT AND LOSS ACCOUNT"),
        _part("I Statement of Profit and Loss"),
        _years(d, [
            head("(I) Revenue from operations"), head("Domestic turnover"), ["(i) Sale of goods manufactured"] + turnover("manufactured"),
            ["(ii) Sale of goods traded"] + turnover("traded"), ["(iii) Sale or supply of services"] + turnover("services"),
            head("Export turnover"), ["(i) Sale of goods manufactured"] + zero(), ["(ii) Sale of goods traded"] + zero(),
            ["(iii) Sale or supply of services"] + zero(), head("(II) Other Income"), ["(i) Dividend income"] + cells(dividend, sure),
            ["(ii) Interest income"] + cells(interest, sure), ["(iii) Net gain/loss on sale of investments"] + zero(),
            ["(iv) Other non-operating income"] + cells(other, [not x for x in other]),
            [b("(III) Total Income (I+II)")] + cells([years[y]["total_revenue"] for y in (0, 1)], sure),
            head("(IV) Expenses"), ["(a) Cost of materials consumed"] + account("materials", True),
            ["(b) Purchases of stock in trade"] + account("purchases", True),
            ["(c) Changes in inventories of finished goods, work-in-progress and stock in trade"] + account("inventory_change", True),
            ["(d) Employee benefit expenses"] + account("employee", True), ["(e) Managerial remuneration"] + account("managerial", False),
            ["(f) Payment to Auditors"] + account("audit_fee", False), ["(g) Insurance expenses"] + account("insurance", False),
            ["(h) Power and fuel"] + account("power", False), ["(i) Finance cost"] + account("finance", True),
            ["(j) Depreciation and amortization expenses"] + account("depreciation", True), ["(k) Other expenses"] + cells(rest, rest_sure),
            [b("Total expenses")] + cells([years[y]["total_expenses"] for y in (0, 1)], sure),
            ["(V) Profit before exceptional and extraordinary items and tax (III-IV)"] + cells(before, sure),
            ["(VI) Exceptional items"] + cells([years[y]["exceptional"] for y in (0, 1)], sure),
            ["(VII) Profit before extraordinary items and tax (V-VI)"] + cells(after, sure), ["(VIII) Extraordinary items"] + zero(),
            ["(IX) Profit before tax (VII-VIII)"] + cells(after, sure), head("(X) Tax Expense"),
            ["(i) Current tax"] + cells([None if not has[y] else (years[y]["current_tax"] or 0) + (years[y]["earlier_tax"] or 0) for y in (0, 1)],
                                        [not years[y]["earlier_tax"] for y in (0, 1)]),
            ["(ii) Deferred tax"] + cells([years[y]["deferred_tax"] for y in (0, 1)], sure),
            ["(XI) Profit/(Loss) for the period from continuing operations (IX-X)"] + cells([years[y]["pat"] for y in (0, 1)], sure),
            ["(XII) Profit/(Loss) from discontinuing operations"] + zero(), ["(XIII) Tax expense of discontinuing operations"] + zero(),
            ["(XIV) Profit/(Loss) from discontinuing operations after tax (XII-XIII)"] + zero(),
            [b("(XV) Profit/(Loss) (XI+XIV)")] + cells([years[y]["pat"] for y in (0, 1)], sure),
            head("(XVI) Earnings per equity share before extraordinary items"), ["(i) Basic"] + eps["eps_basic"], ["(ii) Diluted"] + eps["eps_diluted"],
            head("(XVII) Earnings per equity share after extraordinary items"), ["(i) Basic"] + eps["eps_basic"], ["(ii) Diluted"] + eps["eps_diluted"],
        ], heads=heads),
    ]
    total_row = lambda label: [b(label)] + [red("0") if has[y] else BLANK for y in (0, 1)]
    out += [
        _part("II Detailed Profit and Loss items (Amount in Rupees)"), _part("A Details of earning in foreign exchange"),
        _years(d, [[x] + zero() for x in ("1 Export of goods calculated on FOB basis", "2 Interest and dividend", "3 Royalty", "4 Know-how",
                                           "5 Professional and consultation fees", "6 Other income")] + [total_row("7 Total earning in foreign exchange")], heads=heads),
        _part("B Details of expenditure in foreign exchange"),
        _years(d, [head("1 Import of goods calculated on CIF basis")] +
               [[x] + zero() for x in ("(i) Raw material", "(ii) Component and spare parts", "(iii) Capital goods")] + [head("2 Expenditure on account of")] +
               [[x] + zero() for x in ("Royalty", "Know-how", "Professional and consultation fees", "Interest", "Other matters", "Dividend paid")] +
               [total_row("3 Total expenditure in foreign exchange")], heads=heads),
        _part("III Financial parameters - Profit and loss account items (Amount in Rupees) during the reporting period"),
        _years(d, [["1 Proposed Dividend"] + zero(), head("2 Earnings per share (in Rupees)"), ["(a) Basic"] + eps["eps_basic"],
                   ["(b) Diluted"] + eps["eps_diluted"], ["3 Income in foreign currency"] + zero(), ["4 Expenditure in foreign currency"] + zero(),
                   ["5 Revenue subsidies or grants received from government authorities"] + zero(), ["6 Rent paid"] + account("rent", False),
                   ["7 Consumption of stores and spare parts"] + account("stores", True),
                   # the note read gives this year's transactions only
                   ["8 Gross value of the transaction with related parties as per AS-18 (if applicable)", ans(related, related_sure),
                    ans("0") if has[1] and not d["related_amounts"] else BLANK],
                   ["9 Bad debts of related parties as per AS-18 (if applicable)"] + zero(),
                   ["10 Contribution made under sub-section (3) of section 182"] + zero()], heads=heads),
        _part("IV Details related to principal products or services of the company"),
        _ask([("Total number of product/ service categories", _typed(d, "product_count", "1")),
              ("Product or service category code (ITC/ NPCS 4 digit code)", _typed(d, "product_code")),
              ("Description of the product or service category", _typed(d, "product_desc")),
              ("Turnover of the product or service category (Rs.)", _typed(d, "product_turnover", _fig(now["revenue"]))),
              ("Highest turnover contributing product or service code (ITC/ NPCS 8 digit code)", _typed(d, "product_code8")),
              ("Description of the product or service", _typed(d, "product_desc8")),
              ("Turnover of highest contributing product or service (Rs.)", _typed(d, "product_turnover8", _fig(now["revenue"])))]),
    ]
    return out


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


def audit_extract(d: Dict[str, Any]) -> str:
    report = d["report"]
    have = bool(report.get("opinion") or report.get("legal"))
    qualified = _qualified(d)
    applies = report.get("caro_applies", "")
    # CARO 2020, paragraph 1(2)(iii), leaves out every Section 8 company, so a silent report still answers "No"
    exempt = d["details"].get("company_type") == "section_8" and applies != "yes"
    applies = "no" if exempt else applies
    head = _head(d, "Extract of Auditor's Report", "Extract of Auditor's Report (Standalone)",
                 "[Pursuant to Section 143(2) of the Companies Act, 2013 read with Rule 12 of the Companies (Accounts) Rules, 2014 and "
                 "Rule 11 of the Companies (Audit and Auditors) Rules, 2014]")
    out = [head]
    if not have:
        out.append(p(red("The auditor's report has not been read for this company yet. Upload it in step 1 (Upload documents) "
                         "to fill this extract."), "left", 8))

    def q(label: str, key: str, missing: str = "NA") -> str:
        return p(b(label), "left", 3, keep=True) + _paragraphs(d, key, missing)

    basis = "qualified_basis" if report.get("qualified_basis") else "basis"
    emphasis = report.get("emphasis", "")
    out += [_ask([("Name of the company", ans(d["name"]))]), _part("1 Report of the auditor"),
            q(f"(a) Opinion of the auditor{f' ({qualified})' if qualified else ''}", "opinion", ""),
            q("(b) Basis of Opinion", basis, ""), q("(c) Emphasis of matter", "emphasis") if emphasis or not report.get("uncertainty") else q("(c) Emphasis of matter", "uncertainty"),
            q("(d) Key audit matters", "kam"), q("(e) Other information (if any)", "other_info"),
            _part("Auditor's remarks"),
            _ask([("2 Number of qualifications, reservation or adverse remark or disclaimer", ans("1" if qualified else "0", have and not qualified))]),
            table([["S. No.", "Type of remark", "Auditor's comments based on the remark"],
                   ["1" if qualified else "", ans(qualified, False) if qualified else "", "See 1(b) above" if qualified else ""]], [10, 30, 60]),
            _part("Management responsibility"),
            q("3 Responsibilities of Management and Those Charged with Governance for the Financial Statements", "management", ""),
            _part("Auditor responsibility"),
            q("4 Auditor's Responsibilities for the Audit of the Standalone Financial Statements", "auditor_resp", ""),
            _part("Other details"),
            q("5 (a) State other matters as per Rule 11 of Companies (Audit and Auditors) Rules, 2014", "rule11", ""),
            q("5 (b) State any other matters, if any", "other_matter"),
            q("6 (a) Report on Other Legal and Regulatory requirements", "legal", ""),
            _ask([("6 (b) Whether Companies (Auditor's Report) Order (CARO) is applicable on company",
                   ans({"yes": "Yes", "no": "No"}.get(applies, ""), exempt or not report.get("scanned")))]),
            p(b("(c) Auditor's comments on the items specified under CARO"), "left", 3, keep=True)]
    rows = [["Particulars", "Auditor's comments on the report", "Details on the comments provided"]]
    for label, clause in CARO_ROWS:
        said = report.get(f"caro_{clause}", "") if clause else ""
        if said and applies != "no":
            unsure = d["unsure"].get(f"caro_{clause}", [])
            body = html.escape(said, quote=False).replace("\n", "<br>")
            rows.append([label, f"Clause 3({clause})", red(body) if unsure else body])
        elif applies == "no":
            rows.append([label, "NA", "NA"])
        else:
            rows.append([label, BLANK, BLANK])
    out += [table(rows, [28, 18, 54]), q("(d) Reporting on the Internal Financial Controls", "ifc", ""),
            _part("Attachments"), _ask([("(a) Optional attachment(s), if any", "")]),
            together(_part("Declaration by director"),
                     p("I am authorised to sign this form and declare that all the requirements of the Companies Act, 2013 and the rules "
                       "made thereunder in respect of the subject matter of this form and matters incidental thereto have been complied with."),
                     p("I also declare that the information stated in this form is in line with the Auditor's Report attached with form AOC-4."),
                     _ask([("To be digitally signed by (DIN)", ans(d["sign1"].get("din"))), ("Name", ans(d["sign1"].get("name"))),
                           ("Designation", ans("Director" if d["sign1"].get("name") else ""))]))]
    return "".join(out)


# ── Extract of Board's Report ──────────────────────────────────────────────────

def board_extract(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    w = text.report_words(d)
    fixed = dict((title, body) for title, body in w["fixed"])
    by = lambda start: next(body for title, body in fixed.items() if title.startswith(start))
    now = _figures(d, 0)
    details = d["details"]
    kind = details.get("company_type")
    capital, revenue = acc.balance("share_capital", 0), now["revenue"]
    known = capital is not None and revenue is not None
    small = kind not in ("public", "section_8") and known and capital <= 10 * CRORE and revenue <= 100 * CRORE
    applies, csr_known = _is_csr(d, acc)
    qualified = _qualified(d)
    held = any(acc.balance(k, 0) for k in ("non_current_investments", "current_investments", "long_term_loans", "short_term_loans"))
    pat = now["pat"]
    fy_end = int(d["year_end"][-4:])
    joined = any(date(fy_end - 1, 4, 1) <= (_day(x["appointed"]) or date.min) <= date(fy_end, 3, 31) for x in d["people"])
    complaints = any(_num(x) for x in d["posh"])

    def say(label: str, body: str, sure: bool = True) -> Tuple[str, str]:
        return (label, body if sure else red(body))

    meetings = [["S. No.", "Date of meeting", "Total directors on the date of meeting", "Number of directors attended", "% of attendance"]]
    for i, day in enumerate(d["meetings"], 1):
        present = d["meeting_present"][i - 1]
        meetings.append([str(i), v(day), str(len(d["people"])), ans(present),
                         ans(f"{int(present) * 100 / len(d['people']):.2f}" if d["people"] else "")])
    out = [
        _head(d, "Extract of Board's Report", "Extract of Board's Report",
              "[Pursuant to Section 134 of the Companies Act, 2013 and Rules 8, 8A and 12 of the Companies (Accounts) Rules, 2014]"),
        _ask([("Name of the Company", ans(d["name"])),
              ("1 Web address, if any, where the annual return under section 92(3) has been placed", _typed(d, "web_address", "NA"))]),
        _part("2 Disclosure with regard to Meetings of the Board"),
        _ask([("(a) Whether the Company is an OPC or Small Company as at the FY end date", ans("Yes" if small else "No", known))]),
        _ask([("(b) Board meetings: (i) Number of meetings held", ans(d["meeting_count"]))]),
        table(meetings, [10, 26, 26, 20, 18], aligns=["left", "left", "center", "center", "center"]),
        _ask([("(c) Committee meetings: (i) Number of meetings held", ans("0"))]),
        _part("Important disclosures"),
        p(b("3 Directors' Responsibility Statement"), "left", 3, keep=True),
        p("In accordance with the provisions of Section 134(5) of the Companies Act 2013, your directors confirm that:", keep=True),
        "".join(p(f"{letter}) {body}") for letter, body in zip("abcde", w["duties"])),
        _ask([("4 Frauds reported by auditors under section 143(12)", by("Details Of Fraud")),
              ("5 Declaration given by Independent Directors under section 149(6)", w["independent"]),
              ("6 Disclosure under section 178(1) on directors' appointment and remuneration", w["s178"])], (34, 66)),
        _part("Audit Remarks"), p(b("7 Auditor's Remarks"), "left", 3, keep=True),
        table([["S. No.", "Qualifications, reservations, adverse remarks or disclaimer in the auditors' report", "Directors' comments as per Board's report"],
               ["1", red(html.escape((d["report"].get("qualified_basis") or qualified)[:600], quote=False)) if qualified else "NIL",
                red(w["comment"]) if qualified else "NIL"]], [8, 46, 46]),
        p(b("8 Secretarial auditor's remarks"), "left", 3, keep=True),
        table([["S. No.", "Qualification, reservation or adverse remark in the secretarial auditor's report", "Directors' comments"], ["1", "NA", "NA"]], [8, 46, 46]),
        _part("Section 186 details"),
        _ask([("9 Details of loan, guarantee, investment or security given by the company as per section 186", ""),
              say("(a) Whether any loan or guarantee is given by the company or securities of any other body corporate purchased?", "No", not held),
              ("(b) Whether the Company falls in the category provided under section 186(11)?", "No"),
              say("(c) Are there any reportable transactions on which section 186 applies?", "No", not held),
              ("(d) Brief details as to why transaction is not reportable", "NA"),
              ("10 Table for enquiring the details", ""), say("Number of transactions", "0", not held)], (60, 40)),
        _ask([("11 Description of state of company's affairs", w["state"] if revenue is not None else BLANK),
              ("12 Disclosure relating to amounts, if any, proposed to be carried to any reserves", ""),
              ("(a) Brief description", w["reserves"] if pat is not None else BLANK), ("(b) Amount (in INR)", ans(_fig(pat), False)),
              ("13 Disclosures relating to amount recommended to be paid as dividend", ""),
              ("(a) Brief description", w["dividend"]), ("(b) Amount (in INR)", "0"),
              ("14 Material changes and commitments between the end of the FY and the date of report", by("Material changes")),
              ("15 Development and implementation of risk management policy", by("Risk Management"))], (34, 66)),
        _part("CSR details"),
        _ask([("16 Details on the policy on corporate social responsibility developed and implemented during the year", ""),
              ("(a)(i) Whether CSR is applicable as per section 135", ans("Yes" if applies else "No", csr_known and not applies)),
              ("(ii) Turnover (in Rs.)", ans(_fig(revenue), False) if applies else "NA"),
              ("(iii) Net worth (in Rs.)", ans(_fig(_net_worth(acc, 0)), False) if applies else "NA"),
              ("(b) Net profits for last three financial years", ""),
              ("(i) Financial year ended", BLANK if applies else "NA"), ("(ii) Profit before tax (in Rs.)", BLANK if applies else "NA"),
              ("(iii) Net profit computed u/s 198 (in Rs.)", BLANK if applies else "NA"),
              ("17 Average net profit of the last three financial years (Rs.)", BLANK if applies else "NA"),
              ("18 Prescribed CSR expenditure (Rs.)", BLANK if applies else "NA"),
              ("19 (a) Total amount spent on CSR for the financial year (Rs.)", BLANK if applies else "NA"),
              ("(b) Amount spent in local area (Rs.)", BLANK if applies else "NA"),
              ("(c) Manner in which the amount was spent", BLANK if applies else "NA"),
              ("20 Details of implementing agencies", BLANK if applies else "NA"),
              ("21 (a) Explanation for not spending", BLANK if applies else "NA"), ("(b) If others, specify", BLANK if applies else "NA"),
              ("22 Whether a responsibility statement of the CSR Committee is enclosed to the Board's Report", ans("No", not applies))]),
        _part("23 Disclosures under Rule 8/8A of the Companies (Accounts) Rules, 2014"),
        _ask([("(a) Technology absorption", by("Conservation of Energy")), ("(b) Energy conservation", by("Conservation of Energy")),
              say("(c) Foreign exchange earnings and outgo", "There were no Foreign Exchange Earnings and Outgo during the year.", False),
              ("(d) Performance of subsidiaries, associates and joint venture companies", by("Details of Subsidiary")),
              ("(e) Disclosure as per rule 8(5) of the Companies (Accounts) Rules, 2014", ""),
              ("(i) Companies which have become or ceased to be subsidiaries, joint ventures or associates during the year", "NA"),
              ("(ii) Opinion of the Board on the independent directors appointed during the year", "NA"),
              ("(iii) Adequacy of internal financial controls with reference to the Financial Statements", w["ifc"]),
              ("(iv) Maintenance of cost records under section 148(1)", w["cost"]),
              ("(v) Application made or proceeding pending under the Insolvency and Bankruptcy Code, 2016", red("NA")),
              ("(vi) Difference in valuation at the time of one time settlement and while taking loan", red("NA")),
              ("(vii) Financial summary or highlights", w["state"] if revenue is not None else BLANK),
              ("(viii) Change in nature of business", w["business"]),
              say("(ix) Directors or key managerial personnel appointed or resigned during the year", w["board_change"], not joined)], (34, 66)),
        p(b("(f) Disclosures relating to deposits covered under Chapter V of the Act"), "left", 3, keep=True),
        _ask([(x, "0") for x in ("(i) Deposits accepted during the year", "(ii) Deposits remained unpaid or unclaimed at end of year",
                                 "(iii) Default in repayment of deposits or interest, beginning of year", "(iv) Maximum default during the year",
                                 "(v) Default at end of year", "(vi) Number of cases of default, beginning of year",
                                 "(vii) Maximum number of cases of default during the year", "(viii) Number of cases of default, end of year",
                                 "(ix) Deposits not in compliance with Chapter V of the Act")], (74, 26)),
        _ask([("(g) Significant and material orders passed by regulators, courts or tribunals", by("Details of significant")),
              ("(h) Manner of formal annual evaluation of the Board, its committees and directors", "NA"),
              ("(i) Disclosure for compliance with other statutory laws", ""),
              ("(a) Compliance with provisions on the Internal Complaints Committee under the Sexual Harassment Act, 2013", w["posh"]),
              ("(i) Number of Sexual Harassment Complaints received", ans(d["posh"][0])),
              ("(ii) Number of Sexual Harassment Complaints disposed of", ans(d["posh"][1])),
              say("(iii) Number of Sexual Harassment Complaints beyond 90 days", v(d["posh"][2]), not complaints),
              ("(b) Statement that the company has complied with the Maternity Benefit Act", w["maternity"] if d["maternity"] else red("NA")),
              ("(j) Number of employees as on the closure of financial year: Female", _typed(d, "employees_female")),
              ("Male", _typed(d, "employees_male")), ("Transgender", _typed(d, "employees_transgender")),
              ("24 (i) Number of other matters to be included in Director's Report", ans("0")),
              ("(ii) Heading for the matter", "NA"), ("(iii) Reference to section/rule", "NA"), ("(iv) Brief description", "NA")], (34, 66)),
        _part("Attachments"),
        _ask([("(a) Company CSR policy as per section 135(4)", "To attach" if applies else "NA"), ("(b) Details of other entity(s)", "NA"),
              ("(c) Details of remaining CSR activities", "NA"), ("(d) Optional attachment(s), if any", "")]),
        _declaration(d, "I am authorised by the Board of Directors of the Company"),
    ]
    return "".join(out)
