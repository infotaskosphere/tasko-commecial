"""The draft of Form AOC-4, set out as the MCA form is: the same pages, numbering, boxes, circles and tables.

The figures and answers are worked out in roc_aoc4_forms; this file only places them. Black is what the papers or the
person said, highlighted yellow was worked out, assumed or faintly read, `__________` is still needed, an empty box does not apply.
The national emblem and the Registrar's own registration lines are left off, and every page says it is a draft.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.roc_aoc4_forms import (CRORE, _Accounts, _day, _fig, _figures, _is_csr, _net_worth, _num, _related_total,
                                    _slash, _typed, ans)
from backend.roc_compliance_text import BLANK, v
from backend.roc_eform import (B, C, H, box, circle, grid, head, line, note, page, q, radios, rule, space)

FORMS = ("aoc4_form",)

YES_NO = (("Yes", 420.0), ("No", 510.0))
YES_NO_NA = (("Yes", 70.0), ("No", 250.0), ("Not Applicable", 410.0))
AUDITOR_FRAME = (23.0, 576.0)


def _plain(d: Dict[str, Any], key: str) -> str:
    """A box that only a typed answer fills; otherwise it stays empty."""
    return v(d["aoc"][key]) if d["aoc"].get(key) else ""


def _answer(d: Dict[str, Any], key: str, default: str, sure: bool = False) -> Tuple[str, bool]:
    typed = str(d["aoc"].get(key, "") or "").strip()
    return (typed[:1].upper() + typed[1:], True) if typed else (default, sure)


def _yes_no(d: Dict[str, Any], label: str, key: str, default: str, sure: bool = False, after: float = 18, h: float = 14) -> str:
    picked, known = _answer(d, key, default, sure)
    return radios(label, YES_NO, picked, known, h=h, after=after)


def _two(value: Optional[float]) -> str:
    return "" if value is None else f"{value:.2f}"


def _title(number: str, about: str, rule_text: str) -> str:
    """The top of the first page: the form's name on the left, the language on the right."""
    return (space(10) +
            grid([33, 345, 437, 515, 576], [
                (22, [C(f'<span style="font-size:14pt">{number}</span>', bold=True), C(), C('<span style="font-size:12pt">Form language</span>', colspan=2)]),
                (50, [C(f"<p style=\"margin:0\"><b>{about}</b></p><p style=\"margin:0\">{rule_text}</p>", rowspan=1), C(),
                      C(circle("English", True)), C(circle("Hindi", False))])], after=10))


def _table(xs: Sequence[float], heads: Sequence[str], rows: Sequence[Tuple[float, Sequence[C]]], after: float = 16,
           head_height: float = 40) -> str:
    top = [(head_height, [H(x, valign="top") for x in heads])] if heads else []
    return grid(xs, top + list(rows), after=after, head=1 if heads else 0)


def _row(label: str, cells: Sequence[str], height: float = 25) -> Tuple[float, List[C]]:
    return height, [C(label, "all", valign="middle")] + [B(x) for x in cells]


def _span(label: str, columns: int, height: float = 25, bold: bool = False) -> Tuple[float, List[C]]:
    return height, [C(label, "all", valign="middle", colspan=columns, bold=bold)]


def _field(value: str) -> str:
    """A small box inside a table cell."""
    return (f'<table data-form="1" style="width:100%;border-collapse:collapse;margin:0 0 2pt"><colgroup><col style="width:100%"></colgroup>'
            f'<tbody><tr style="height:16pt"><td style="border:0.5pt solid #000;padding:2pt 4pt 2pt 4pt">'
            f'<p style="margin:0">{value}</p></td></tr></tbody></table>')


def _signatories(xs: Sequence[float], first: str, last: str, signers: Sequence[Dict[str, Any]], when: str, sure: bool) -> str:
    rows = [(29, [B(ans(s.get("din"))), B(ans(s.get("name"))), B(ans("Director" if s.get("name") else "")), B(ans(when, sure))])
            for s in signers]
    return _table(xs, [first, "Name", "Designation", last], rows, head_height=29)


def _framed(rows: Sequence[Tuple[float, str, C, Optional[C]]], after: float) -> str:
    """The ruled box round the auditor's details. Each row is (height, label, what stands at the box, or two things)."""
    x1, x2 = AUDITOR_FRAME
    edges = [x1, 44, 395, 417, 482, 560, x2]
    out: List[Tuple[float, List[C]]] = [(6, [C("", "top left"), C("", "top", colspan=4), C("", "top right")])]
    for height, label, first, second in rows:
        answer = [first, second] if second else [first]
        if not second:
            answer = [C(pad="0pt 0pt 0pt 0pt"), C(first.body, first.border, first.align, colspan=2, pad=first.pad)]
            cells = [C(label, colspan=1, pad="2pt 8pt 0pt 0pt")] + answer
        else:
            cells = [C(label, pad="2pt 8pt 0pt 0pt"), C(first.body, colspan=2, pad=first.pad), C(second.body, pad=second.pad)]
        out.append((height, [C("", "left")] + cells + [C("", "right")]))
        out.append((13, [C("", "left"), C(colspan=4), C("", "right")]))
    out.append((4, [C("", "bottom left"), C("", "bottom", colspan=4), C("", "bottom right")]))
    return grid(edges, out, after=after)


def aoc4_form(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    details, auditor = d["details"], d["auditor"]
    now, was = _figures(d, 0), _figures(d, 1)
    fy_end = int(d["year_end"][-4:])
    signed_fs = _slash(details.get("signed_on"))
    approved = d["report_date"]
    met = approved in d["meetings"]
    agm_due = f"31/12/{fy_end}" if d["first_year"] else f"30/09/{fy_end}"
    signers = [s for s in (d["sign1"], d["sign2"]) if s.get("name")] or [{}]
    signer = d["sign1"]
    firm = details.get("firm_name", "")
    address = auditor.get("address", "")
    pin = re.search(r"\b([1-9]\d{2}\s?\d{3})\b", address)
    held = bool(d["agm"]) and _day(d["agm"]) is not None and _day(d["agm"]) <= date.today()
    out: List[str] = []
    add = out.append

    # ── page 1 ──
    add(_title("Form No. AOC-4", "Form for filing financial statement and other documents<br>with the Registrar",
               "[Pursuant to section 137 of the Companies Act, 2013 and<br>sub-rule (1) of Rule 12 of Companies (Accounts) Rules, 2014]"))
    add(line("Refer instruction kit for filing the form", italic=True, x=33, after=8))
    add(line("All fields marked in * are mandatory", italic=True, x=33, after=10))
    add(line("Figures appearing in the e-Form should be entered in Absolute Rupees only. Figures should not be rounded off in any other "
             "unit like<br>hundreds, thousands, lakhs, millions or crores", italic=True, x=33, after=8))
    add(rule(after=14))
    add(head("SEGMENT- I: GENERAL INFORMATION OF THE COMPANY AND PARTICULARS IN RESPECT OF BALANCE SHEET", after=14))
    add(head("Part A - General information of the Company", after=18))
    add(q("1 (a) *Corporate identity number (CIN)", ans(d["cin"])))
    add(q("(b) Authorised capital of the company as on the date of filing", ans(details.get("authorized_capital")), x=42))
    add(q("(c) Number of members of the company as on the date of filing",
          _typed(d, "members", str(len(d["members"])) if d["members"] else ""), x=42))
    add(q("2 (a) *Name of the company", ans(d["name"]), h=32))
    add(q("(b) *Address of the registered office of the company", ans(d["office"]), x=42, h=45))
    add(q("(c) *e-mail ID of the company", ans(d["email"]), x=42))
    add(line("3 Financial year to which financial statements relates", after=18))
    add(q("*From (DD/MM/YYYY)", ans(f"01/04/{fy_end - 1}"), x=42))
    add(q("*To (DD/MM/YYYY)", ans(d["year_end"]), x=42))
    add(q("4 (a) *Date of Board of directors' meeting in which financial statements are approved<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;(DD/MM/YYYY)",
          ans(approved, met)))
    add(q("(b) (i) *Nature of financial statements" + note("Provisional un-adopted Financial statements/Adopted Financial statements/"
          "Revised Financial<br>statements u/s 130/Revised Financial statements u/s 131)"), ans("Adopted Financial statements"),
          x=42, tall=40, after=2))
    add(page())

    # ── page 2 ──
    add(q("(ii) Nature of revision" + note("(Financial statement/Directors’ Report/Both)"), "", x=62))
    add(line("(iii) Whether provisional financial statements filed earlier", x=62, after=14))
    add(radios("", YES_NO_NA, "Not Applicable", True, x=62))
    add(line("(iv) Whether adopted in adjourned AGM", x=62, after=14))
    add(radios("", YES_NO_NA, "No", True, x=62))
    add(q("(v) Date of adjourned AGM in which financial statements were adopted<br>(DD/MM/YYYY)", "", x=62))
    add(q("(vi) SRN of form INC-28", "", x=62, h=23, after=12))
    add(q("(vii) SRN of form AOC-4", "", x=62, h=23, after=12))
    add(q("(viii) Date of order of competent authority (DD/MM/YYYY)", "", x=62, h=23, after=12))
    add(head("Signatory Details", after=4))
    add(line("(c) Details of director(s), manager, secretary, CEO, CFO, Interim Resolution Professional (IRP), Resolution Professional (RP) or"
             "<br>Liquidator, of the company who have signed the financial statements", after=8))
    add(line("Provide Director Identification number (DIN) in case of director, Managing Director and Income -tax permanent account number"
             "<br>(Income-tax PAN) in case of manager, secretary, CEO, CFO, IRP, RP, liquidator", x=38, after=12))
    add(_signatories([48, 163, 262, 361, 552], "DIN or Income-tax PAN", "Date of signing of financial statements<br>(DD/MM/YYYY)",
                     signers, signed_fs or approved, bool(signed_fs)))
    add(q("5 (a) Date of Board of directors' meeting in which boards' report referred under section<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;134 was "
          "approved (DD/MM/YYYY)", ans(approved, met), after=8))
    add(line("(b) Details of director(s), IRP, RP, Liquidator who have signed the Boards' report", x=42, after=12))
    add(_signatories([50, 165, 264, 363, 554], "DIN/PAN", "Date of signing of board's report<br>(DD/MM/YYYY)", signers, approved, met))
    add(q("6 *Date of signing of reports on the financial statements by the auditors (DD/MM/YYYY)", ans(signed_fs), after=2))
    add(page())

    # ── page 3 ──
    add(head("AGM Details", after=10))
    add(line("7 (a) * Whether annual general meeting (AGM) held", after=12))
    picked, known = _answer(d, "agm_held", "Yes" if d["agm"] else None, held)
    add(radios("", (("Yes", 72.0), ("No", 260.0), ("Not Applicable", 430.0)), picked, known, x=72, after=14))
    add(q("(b) If yes, date of AGM (DD/MM/YYYY)", ans(d["agm"]), x=42))
    add(q("(c) Due date of AGM (DD/MM/YYYY)", ans(agm_due), x=42, after=14))
    add(radios("(d) Whether any extension for AGM granted", YES_NO, "No", True, x=42))
    add(q("(e) SRN of GNL-1", "", x=42))
    add(q("(f) Due date of AGM after grant of extension (DD/MM/YYYY)", "", x=42))
    add(head("Subsidiary Details", after=12))
    add(_yes_no(d, "8 (a) *Whether the company is a subsidiary company as defined under clause (87) of<br>section 2", "is_subsidiary", "No", True, h=26))
    add(q("(b) CIN/any other registration number of the holding company, if applicable", _plain(d, "holding_cin"), x=42))
    add(q("(c) Name of the holding company", _plain(d, "holding_name"), x=42))
    add(q("(d) Provision pursuant to which the company has become a subsidiary" + note("&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;(Section 2(87)(i)/Section 2(87)(ii))"),
          "", x=42))
    add(_yes_no(d, "(e) *Whether the company has a subsidiary company as defined under clause(87) of<br>section 2 or the company has an "
                   "associate company, or a joint venture as defined<br>under clause (6) of section 2", "has_subsidiary", "No", True, h=38, after=14))
    add(head("Auditor Details", after=14))
    add(grid([35, 151, 294, 313, 417, 560], [(25, [C("9 *SRN of Form ADT-1", pad="7pt 0pt 0pt 4pt"), box(_typed(d, "adt1_srn")), C(),
                                                   C("*Number of Auditors", pad="5pt 0pt 0pt 0pt"), box(ans("1"))])], after=10))
    membership = ans(details.get("frn"), False) if firm else ans(auditor.get("mem_no"))
    add(_framed([
        (26, "(a) *Income-tax PAN of auditor or auditor's firm", box(_typed(d, "auditor_pan")), None),
        (16, "(b) *Category of auditor", C(circle("Individual", not firm, bool(firm))), C(circle("Auditor's firm", bool(firm), bool(firm)))),
        (26, "(c) *Membership number of auditor or auditor's firm's registration number", box(membership), None),
    ], after=2))
    add(page())

    # ── page 4 ──
    blank = C()
    add(_framed([
        (26, "(d) *Name of the auditor or auditor's firm", box(ans(firm or auditor.get("name"), bool(firm) or bool(auditor.get("name")))), None),
        (14, "(e) Address of the auditor or auditor's firm", blank, None),
        (32, "&nbsp;&nbsp;&nbsp;&nbsp;*Address Line 1", box(ans(address)), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;Address Line 2", box(_plain(d, "auditor_address2")), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*Country", box(ans("India" if address else "", False)), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*Pin Code/Zip Code", box(ans(pin[1].replace(" ", "") if pin else "", False)), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*Area/Locality", box(_typed(d, "auditor_area")), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*City", box(_typed(d, "auditor_city", d["place"])), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*District", box(_typed(d, "auditor_district")), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;*State/UT", box(_typed(d, "auditor_state")), None),
        (14, "(f) Details of the member signing for the above firm", blank, None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;(i) Name of the member", box(v(auditor.get("name")) if firm and auditor.get("name") else ""), None),
        (26, "&nbsp;&nbsp;&nbsp;&nbsp;(ii) Membership number", box(v(auditor.get("mem_no")) if firm and auditor.get("mem_no") else ""), None),
    ], after=8))
    add(head("General Information and Other Applicant Details", after=12))
    add(q("10 (a) *Type of Industry<br><span style=\"font-size:10pt\">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Note: In case the type of industry is "
          "other than Banking or Power or Insurance or<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;NBFC, then select Commercial and Industrial "
          "(C&amp;I)</span>" + note("(Commercial &amp; Industrial/Banking Company/Insurance Company/Power Company/Non-banking Financial<br>"
          "Company (NBFC) registered with RBI"), ans("Commercial & Industrial"), tall=62, after=10))
    add(radios("(b) *Whether Schedule III of the Companies Act, 2013 is applicable", YES_NO, "Yes", True, x=48, after=14))
    add(radios("11 *Whether consolidated financial statements required or not", YES_NO, "No", True, after=14))
    add(_yes_no(d, "12 (a) *Whether company is maintaining books of account and other relevant books<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;and papers in "
                   "electric form", "books_electronic", "Yes", h=26, after=2))
    add(page())

    # ── page 5 ──
    add(line("(b) Complete Postal Address of the Place of maintenance of computer servers (Storing Accounting and data)", x=42, after=14))
    for i, label in enumerate(("Address Line 1", "Address Line 2", "Country", "Pin Code/Zip Code", "Area/Locality", "City", "District", "State/UT")):
        add(q(label, _plain(d, "server_address") if not i else "", x=49, after=14 if i != 1 else 30, h=25))
    add(line("(c) Particulars of the service provider (if any)", x=42, after=16))
    add(q("(i) Name of the service provider", _plain(d, "service_provider"), x=49, h=25))
    add(q("(ii) Internet protocol address of service provider", "", x=49, h=25))
    add(q("(iii) Location of the service provider", "", x=49, h=25, after=18))
    picked, known = _answer(d, "cloud", "No")
    add(radios("(iv) Whether books of account and other books and papers are maintained on cloud", (("Yes", 447.0), ("No", 500.0)), picked, known, x=49))
    add(q("(v) Address as provided by the service provider", "", x=49, h=25, after=20))
    add(rule(after=8))
    add(head("I Part B - Balance Sheet", x=33, after=12))
    add(head("PART I -- BALANCE SHEET", x=33, after=2))
    add(page())

    # ── pages 6 and 7: the balance sheet ──
    def line_of(label: str, key: str, height: float = 25) -> Tuple[float, List[C]]:
        return height, [C("", "all"), C(label, "all", valign="middle"), B(acc.cell(key, 0)), B(acc.cell(key, 1)), B("")]

    def nil_of(label: str, number: str = "", height: float = 25, bold: bool = False) -> Tuple[float, List[C]]:
        values = [ans("0", acc.tallies[y]) if acc.read[y] else BLANK for y in (0, 1)]
        return height, [B(f"<b>{number}</b>" if number else ""), C(label, "all", valign="middle", bold=bold), B(values[0]), B(values[1]), B("")]

    def section(number: str, label: str, bold: bool = True, height: float = 24) -> Tuple[float, List[C]]:
        return height, [B(f"<b>{number}</b>" if number else ""), C(label, "all", valign="middle", colspan=4, bold=bold)]

    def total_of(keys: List[str]) -> Tuple[float, List[C]]:
        values = [ans(_two(acc.total(keys, y)) if acc.read[y] else "", acc.tallies[y]) for y in (0, 1)]
        return 25, [C("", "all"), C("Total", "all", bold=True, valign="middle"), B(values[0]), B(values[1]), B("")]

    def period(when: str, title: str) -> str:
        return (f'<p style="margin:0"><b>Figures as at the end of<br>{title}<br>Period) (in Rs.)</b></p><p style="margin:0">&nbsp;</p>'
                f'{_field(when)}<p style="margin:0"><b>(DD/MM/YYYY)</b></p>')

    columns = [57, 79, 231, 351, 471, 563]
    heading = (133, [C("", "all"), H("Particulars", valign="top", align="left"), C(period(d["year_end"], "(Current Reporting"), "all"),
                     C(period(f"31/03/{fy_end - 1}", "(Previous Reporting"), "all"),
                     H("Reason for change<br>in pre-filled figures<br>of previous<br>reporting period", valign="top", align="left")])
    add(grid(columns, [
        heading, section("I", "EQUITY AND LIABILITIES"), section("(1)", "Shareholders' Funds"),
        line_of("(a) Share capital", "share_capital"), line_of("(b) Reserves and surplus", "reserves"),
        nil_of("(c) Money received against share<br>warrants", height=39),
        nil_of("Share application money pending<br>allotment", "(2)", 39, True), section("(3)", "Non - current liabilities"),
        line_of("(a) Long term borrowings", "long_term_borrowings"), line_of("(b) Deferred tax liabilities (net)", "deferred_tax_liability"),
        line_of("(c) Other long-term liabilities", "other_long_term_liabilities"), line_of("(d) Long term provisions", "long_term_provisions"),
        section("(4)", "Current liabilities"), line_of("(a) Short term borrowings", "short_term_borrowings"),
        section("", "(b) Trade payables", False), line_of("(i) Total outstanding dues of<br>micro enterprises and small<br>enterprises", "payables_msme", 38),
        line_of("(ii) Total outstanding dues of<br>creditors other<br>than micro enterprises and small<br>enterprises", "payables_other", 50),
        line_of("(c) Other current liabilities", "other_current_liabilities"), line_of("(d) Short term provisions", "short_term_provisions"),
        total_of(acc.LIABILITIES), section("II", "ASSETS"), section("1", "Non-current assets")], after=0, head=1))
    add(page())
    add(grid(columns, [
        section("", "(a) Property Plant and Equipment and Intangible Assets", False, 41),
        line_of("&nbsp;&nbsp;&nbsp;(i) Property Plant and Equipment", "ppe"), line_of("&nbsp;&nbsp;&nbsp;(ii) Intangible assets", "intangibles"),
        line_of("&nbsp;&nbsp;&nbsp;(iii) Capital work -in- progress", "cwip"),
        nil_of("&nbsp;&nbsp;&nbsp;(iv) Intangible assets under<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;development", height=41),
        line_of("(b) Non-current Investments", "non_current_investments"), line_of("(c) Deferred tax assets (net)", "deferred_tax_asset"),
        line_of("(d) Long term loans and advances", "long_term_loans"), line_of("(e) Other non-current assets", "other_non_current_assets"),
        section("2", "Current assets"), line_of("(a) Current Investments", "current_investments"), line_of("(b) Inventories", "inventories"),
        line_of("(c) Trade receivables", "trade_receivables"), line_of("(d) Cash and cash equivalents", "cash"),
        line_of("(e) Short term loans and advances", "short_term_loans"), line_of("(f) Other current assets", "other_current_assets"),
        total_of(acc.ASSETS)], after=10))

    # ── the break-ups: the balance sheet gives one figure; which sub-line it belongs to is in the notes, so it is
    #    put in the general line and left highlighted yellow ──
    add(head("II Break-up of figures in Balance sheet (Amount in Rupees)", x=33, after=12))

    def pair(key: Optional[str], two: bool = False) -> List[str]:
        cells = []
        for y in (0, 1):
            value = acc.balance(key, y) if key else (0.0 if acc.read[y] else None)
            cells.append(ans(_two(value) if two else _fig(value), value == 0 and acc.tallies[y]))
        return cells

    def part(label: str, key: Optional[str] = None, height: float = 25, two: bool = False) -> Tuple[float, List[C]]:
        return _row(label, pair(key, two) + [""], height)

    def unsecured(label: str, key: str, lender: Optional[str], height: float = 25, two: bool = False) -> Tuple[float, List[C]]:
        cells = []
        for y in (0, 1):
            value = acc.borrowed(key, y, "unsecured", lender)
            cells.append(ans("" if value is None else _two(value) if two else _fig(value),
                             value is not None and (bool(value) or acc.tallies[y])))
        return _row(label, cells + [""], height)

    def blank_row(label: str, height: float) -> Tuple[float, List[C]]:
        return _row(label, ["", "", ""], height)

    heads = ["Particulars", "Current reporting<br>period", "Previous reporting period",
             "Reason for change in pre-<br>filled figures of previous<br>reporting period"]
    add(head("A Details of long term borrowings (unsecured)", x=33, after=14))
    add(_table([57, 203, 304, 438, 562], heads, [
        part("1 Bonds/ debentures"), _span("2 Term Loans", 4),
        unsecured("&nbsp;&nbsp;&nbsp;&nbsp;a From banks", "long_term_borrowings", "banks", 27),
        part("&nbsp;&nbsp;&nbsp;&nbsp;b From other parties", None, 27), part("3 Deferred payment liabilities")], after=0))
    add(page())
    add(_table([57, 203, 304, 438, 562], [], [
        unsecured("4 Deposits", "long_term_borrowings", "deposits"),
        unsecured("5 Loans and advances from<br>related parties", "long_term_borrowings", "related parties", 38),
        part("6 Long term maturities of<br>financial lease obligations", None, 33),
        unsecured("7 Other loans &amp; advances", "long_term_borrowings", "other", 18),
        unsecured("Total long-term borrowings<br>(unsecured)", "long_term_borrowings", None, 33, True),
        blank_row("8 Out of above total, aggregate<br>amount guaranteed by directors", 33)], after=10))
    add(head("B Details of short-term borrowings (unsecured)", x=33, after=14))
    add(_table([57, 201, 297, 427, 561], heads, [
        _span("1 Loans repayable on demand", 4), unsecured("&nbsp;&nbsp;&nbsp;&nbsp;a From banks", "short_term_borrowings", "banks"),
        part("&nbsp;&nbsp;&nbsp;&nbsp;b From other parties"),
        unsecured("2 Loans and advances from<br>related parties", "short_term_borrowings", "related parties", 33),
        unsecured("3 Deposits", "short_term_borrowings", "deposits"),
        unsecured("4 Other loans and advances", "short_term_borrowings", "other"),
        unsecured("Total short-term borrowings<br>(unsecured)", "short_term_borrowings", None, 33, True),
        part("5 Out of above total, aggregate<br>amount guaranteed by directors", None, 49)]))
    add(head("C Details of long-term loans and advances (unsecured, considered good)", x=33, after=14))
    add(_table([57, 214, 310, 435, 566], heads, [part("1 Capital advances", None, 23)], after=0))
    add(page())

    def loans(label: str, key: Optional[str]) -> List[Tuple[float, List[C]]]:
        return [part("2 Loans and advances to " + label, None, 38), part("3 Other loans and advances", key, 23),
                part("Total long term loan and advances", key, 30, True),
                _span("4 Less: Provision/ allowance for bad and doubtful loans and advances", 4, 23),
                part("&nbsp;&nbsp;&nbsp;&nbsp;a From related parties", None, 23), part("&nbsp;&nbsp;&nbsp;&nbsp;b From others", None, 23)]

    add(_table([57, 214, 310, 435, 566], [], loans("other<br>related parties", "long_term_loans") + [
        part("5 Net long term loan and advances<br>(unsecured, considered good)", "long_term_loans", 44, True),
        blank_row("6 Loans and advances due by<br>directors/ other officers of the<br>company", 44)], after=10))
    add(head("D Details of long-term loans and advances (doubtful)", x=33, after=14))
    add(_table([57, 214, 310, 435, 566], heads, [part("1 Capital advances", None, 23)] + loans("related<br>parties", None) + [
        part("5 Net long term loan and advances<br>(doubtful)", None, 38, True),
        blank_row("6 Loans and advances due by<br>directors/ other officers of the<br>company", 44)]))
    add(head("E Details of trade receivables", x=33, after=2))
    add(page())

    # ── page 10 ──
    add(_table([57, 174, 311, 442, 565], ["Particulars", "Current reporting period", "Previous reporting period",
                                         "Reason for change in pre-<br>filled figures of previous<br>reporting period"], [
        part("1 Secured, considered<br>good", None, 33), part("2 Unsecured, considered<br>good", "trade_receivables", 33),
        part("3 Doubtful"), part("Total trade receivables", "trade_receivables", 25, True),
        part("4 Less: provision/<br>allowance for bad<br>and doubtful debts", None, 56),
        part("5 Net trade receivables", "trade_receivables", 25, True),
        blank_row("6 Debt due by (directors/<br>others officers of the<br>company)", 52)]))

    worth = _net_worth(acc, 0)
    borrowed = (acc.balance("long_term_borrowings", 0) or 0) + (acc.balance("short_term_borrowings", 0) or 0)
    secured = [acc.borrowed(k, 0, "secured") for k in ("long_term_borrowings", "short_term_borrowings")]
    secured_loan = None if None in secured or not acc.read[0] else sum(secured)
    fixed_assets = (acc.balance("ppe", 0) or 0) + (acc.balance("intangibles", 0) or 0)
    related, related_sure = _related_total(d)
    depreciation = acc.account("depreciation", 0)

    def item(number: int, label: str, value: str, height: float = 23, percent: bool = False) -> Tuple[float, List[C]]:
        cells = [B(str(number)), C(label, "all", valign="middle")]
        if percent:
            return height, cells + [B(value), B(ans("0.00"))]
        return height, cells + [B(value, colspan=2)]

    items = ["Amount of issue for contracts without payment received in cash during reporting<br>period", "Share application money given",
             "Share application money given during the reporting period", "Share application money received during the reporting period",
             "Share application money received and due for refund", "Paid-up capital held by foreign company",
             "Paid-up capital held by foreign holding and/ or through its subsidiaries", "Number of shares bought back during the reporting period",
             "Deposits accepted or renewed during the reporting period", "Deposits matured and claimed but not paid during the reporting period",
             "Deposits matured and claimed but not paid", "Deposits matured, but not claimed", "Unclaimed matured debentures",
             "Debentures claimed but not paid", "Interest on deposits accrued and due but not paid", "Unpaid dividend",
             "Investment in subsidiary companies", "Investment in government companies", "Capital reserve",
             "Amount due for transfer to Investor Education and Protection Fund (IEPF)", "Inter-corporate deposits",
             "Gross value of transaction as per AS- 18 (if applicable)", "Capital subsidies or grants received from government authority(ies)",
             "Calls unpaid by directors", "Calls unpaid by others", "Forfeited shares (amount originally paid-up)", "Forfeited shares reissued",
             "Borrowing from foreign institutional agencies", "Borrowing from foreign companies", "Inter-corporate borrowings -secured",
             "Inter-corporate borrowings -unsecured", "Commercial Paper", "Conversion of warrants into equity shares during the reporting period",
             "Conversion of warrants into preference shares during the reporting period",
             "Conversion of warrants into debentures during the reporting period",
             "Warrants issued during the reporting period (In foreign currency)", "Warrants issued during the reporting period (In Rupees)",
             "Default in payment of short-term borrowings and interest thereon", "Default in payment of long-term borrowings and interest thereon"]
    rows = [item(n, text, ans(related, related_sure) if n == 22 else ans("0"), 33 if n == 1 else 23, n in (6, 7))
            for n, text in enumerate(items, 1)]
    add(head("III Financial parameters - Balance sheet items (Amount in Rupees) as on financial year end date", x=33, after=14))
    table = [57, 78, 423, 504, 562]
    add(grid(table, rows[:14], after=0))
    add(page())
    add(grid(table, rows[14:] + [
        (23, [B("40"), C("Whether any operating lease has been converted to financial lease or vice-versa", "all", valign="middle"),
              B(f"{circle('Yes', False)}&nbsp;&nbsp;&nbsp;{circle('No', True)}", colspan=2)]),
        (52, [C("", "all"), C('<p style="margin:0">(b) Provide details of such conversion</p>' + _field("&nbsp;"), "all", colspan=3)]),
        item(41, "Net Worth of the company", ans(_fig(worth), acc.tallies[0]))], after=0))
    add(page())
    add(grid(table, [
        item(42, "Number of sharehoders to whom shares allotted under private placement during<br>the reporting period", ans("0"), 44),
        item(43, "Secured Loan", ans("" if secured_loan is None else _fig(secured_loan), acc.tallies[0])),
        item(44, "Gross Property Plant and Equipment and Intangible Assets", ans(_fig(fixed_assets), not fixed_assets and acc.tallies[0])),
        item(45, "Depreciation and amortization", ans(_fig(depreciation or 0.0), depreciation is not None or not fixed_assets)),
        item(46, "Miscellaneous expenditure to the extent not written off or adjusted", ans("0")),
        item(47, "Unhedged Foreign Exchange Exposure", ans("0"))], after=10))

    add(head("IV Share capital raised during the reporting period (Amount in Rupees)", x=33, after=14))
    face = _num(d["face_value"]) or 10
    shares_held = _num(d["total_shares"])
    capital = [acc.balance("share_capital", 0), acc.balance("share_capital", 1)]
    end_shares = shares_held or (capital[0] / face if capital[0] is not None else None)
    opening = capital[1] if not d["first_year"] else 0.0
    start_shares = None if opening is None else (end_shares if opening == capital[0] else opening / face)
    agrees = not shares_held or capital[0] is None or abs(shares_held * face - capital[0]) <= 1
    change = None if capital[0] is None or opening is None else capital[0] - opening
    up, down = change is not None and change > 0, change is not None and change < 0

    def cap(label: str, values: Sequence[str], height: float = 24, bold: bool = False) -> Tuple[float, List[C]]:
        return height, [C(label, "all", valign="middle", bold=bold)] + [B(x) for x in values]

    def capital_row(label: str, shares: Optional[float], amount: Optional[float], sure: bool, two: bool = False) -> Tuple[float, List[C]]:
        fmt = _two if two else _fig
        return cap(label, [ans(fmt(shares), sure), ans(fmt(amount), sure), ans(fmt(amount), sure), ""], bold=True)

    def nil(label: str, height: float = 24) -> Tuple[float, List[C]]:
        return cap(label, [ans("0"), ans("0"), ans("0"), ""], height)

    def moved(label: str, amount: float, sure: bool) -> Tuple[float, List[C]]:
        return cap(label, [ans(_two(amount / face), sure), ans(_two(amount), sure), ans(_two(amount), sure), ans("0.00")], bold=True)

    def other(label: str, on: bool) -> Tuple[float, List[C]]:
        text = f'<p style="margin:0">{label}</p>' + _field("&nbsp;")
        if not on:
            return 40, [C(text, "all"), B(""), B(""), B(""), B("")]
        value = [ans(_fig(abs(change) / face), False)] + [ans(_fig(abs(change)), False)] * 2
        return 40, [C(text, "all")] + [B(x) for x in value] + [B("")]

    columns = [57, 224, 299, 384, 469, 568]
    cap_heads = ["Particulars", "Number of<br>shares", "Total Nominal<br>Amount", "Total Paid-up<br>amount", "Total premium"]
    add(_table(columns, cap_heads, [
        _span("(i) Equity shares", 5, 24, True), capital_row("At the beginning of the year", start_shares, opening, agrees and change == 0),
        moved("(a) Increase during the year", max(change or 0, 0), not up),
        nil("i Public Issues"), nil("ii Rights issue"), nil("iii Bonus issue"), nil("iv Private Placement/ Preferential<br>allotment", 33),
        nil("v ESOPs"), nil("vi Sweat equity shares allotted"), nil("vii Conversion of Preference share"), nil("viii Conversion of Debentures"),
        nil("ix GDRs/ADRs"), other("x Others, specify", up), moved("(b) Decrease during the year", max(-(change or 0), 0), not down),
        nil("i Buy-back of shares"), nil("ii Shares forfeited"), nil("iii Reduction of share capital")], after=0, head_height=38))
    add(page())
    preference = lambda label: nil(label)
    zero = lambda label: cap(label, [ans("0.00"), ans("0.00"), ans("0.00"), ans("0.00")], bold=True)
    add(grid(columns, [
        other("iv Others, specify", down), capital_row("(c) At the end of the year", end_shares, capital[0], agrees, True),
        _span("(ii) Preference shares", 5, 24, True), preference("At the beginning of the year"), zero("(a) Increase during the year"),
        preference("i Issues of shares"), preference("ii Re-issue of forfeited shares"), other("iii Others, specify", False),
        zero("(b) Decrease during the year"), preference("i Redemption of shares"), preference("ii Shares forfeited"),
        preference("iii Reduction of share capital"), other("iv Others, specify", False),
        cap("(c) At the end of the year", [ans("0.00"), ans("0.00"), ans("0.00"), ""], bold=True)], after=14))
    add(head("V Details of Specified Bank Notes (SBN) held and transacted during the period from 8th November 2016, to 30th December"
             "<br>2016, as provided in the Table below :-", x=33, after=14))
    add(_table([57, 230, 308, 447, 561], ["Particulars", "SBNs", "Other denomination notes", "Total"], [
        _row(x, ["", "", ""], 25) for x in ("1 Closing cash in hand as on 08.11.2016", "2 (+) Permitted receipts", "3 (-) Permitted payments",
                                            "4 (-) Amount deposited in Banks", "5 Closing cash in hand as on 30.12.2016")], head_height=25))
    add(head("VI Details related to cost records and cost audit", x=33, after=16))
    add(_yes_no(d, "1 Whether maintenance of cost records by the company has been mandated under<br>Companies (Cost Records and Audit) Rules, 2014",
                "cost_records", "No", h=26, after=2))
    add(page())

    # ── pages 14 to 17: profit and loss ──
    heading_of = "&nbsp;&nbsp;&nbsp;&nbsp;If yes, Central Excise Tariff Act Heading in which the product/ service is covered"
    add(q(heading_of, "", h=26))
    add(_yes_no(d, "2 Whether audit of cost records of the company has been mandated under Rules<br>&nbsp;&nbsp;specified in SN1",
                "cost_audit", "No", True, h=26))
    add(q(heading_of, "", h=26))
    add(rule(after=12))
    add(head("SEGMENT II: INFORMATION AND PARTICULARS IN RESPECT OF PROFIT AND LOSS ACCOUNT", x=33, after=10))
    add(head("I Statement of Profit and Loss", x=33, after=12))
    out.extend(_profit_and_loss(d, acc, now, was, fy_end, related, related_sure, end_shares))

    # ── pages 18 to 22 ──
    applies, csr_known = _is_csr(d, acc)
    paid = acc.balance("share_capital", 0) or 0
    public = details.get("company_type") == "public"
    secretarial = (public and (paid >= 50 * CRORE or (now["revenue"] or 0) >= 250 * CRORE)) or borrowed >= 100 * CRORE
    add(head("IV Details related to principal products or services of the company", x=33, after=12))
    add(q("*Total number of product/ services category(ies)", _typed(d, "product_count", "1"), x=33))
    add(_table([65, 133, 192, 273, 358, 430, 567],
               ["Product or<br>service<br>category code<br>(ITC/ NPCS 4<br>digit code)", "Description<br>of the<br>product or<br>service<br>category",
                "Turnover of the<br>product or<br>service category<br>(in Rupees)",
                "Highest turnover<br>contributing<br>product or service<br>code (ITC/ NPCS 8<br>digit code)",
                "Description of<br>the product or<br>service", "Turnover of highest<br>contributing product or<br>service (in Rupees)"],
               [(66, [B(_typed(d, "product_code")), B(_typed(d, "product_desc")), B(_typed(d, "product_turnover", _fig(now["revenue"]))),
                      B(_typed(d, "product_code8")), B(_typed(d, "product_desc8")), B(_typed(d, "product_turnover8", _fig(now["revenue"])))])],
               after=14, head_height=66))
    add(line("Note - Please refer to `Indian Trade Classification' based on harmonized commodity description and coding system issues by the<br>"
             "ministry of Commerce &amp; Industry for Product Codes and National Product Classification for Services (NPCS) for Services codes<br>"
             "issued by Ministry of Statistics &amp; Programme Implementation, Government of India.", x=33, after=12))
    add(rule(after=10))
    add(head("SEGMENT III: DISCLOSURE ABOUT RELATED PARTY TRANSACTIONS", x=33, after=14))
    add(radios("1 *Whether any transactions entered with related party?", YES_NO, "Yes" if d["related_amounts"] else "No",
               bool(d["related_amounts"]), x=33, after=10))
    add(rule(after=8))
    add(head("SEGMENT IV: AUDITOR'S REPORT", x=33, after=12))
    add(line("I (a) In case of a government company, whether Comptroller and Auditor-General of India (CAG of India) has commented upon or<br>"
             "supplemented the audit report under section 143 of the Companies Act, 2013", x=33, after=12))
    add(radios("", YES_NO_NA, "Not Applicable", True, after=14))
    add(line("(b) If yes, provide following details:-", x=42, after=12))
    add(_table([57, 86, 297, 561], ["S.<br>No.", "Provide details of comment(s) or supplement(s)<br>received from CAG of India",
                                   "Board of Director's reply(ies) on comments received from<br>CAG of India"],
               [(24, [B(""), B(""), B("")])], head_height=33))
    add(radios("(c) Whether Comptroller and Auditor-General&nbsp; of India has conducted supplementary<br>or test audit under section 143",
               YES_NO, "", True, x=42, h=26, after=2))
    add(page())

    add(radios("II Whether the auditors have reported as to whether company had provided requisite<br>&nbsp;&nbsp;&nbsp;disclosures in its "
               "financial statements as to holdings as well as dealings in Specified<br>&nbsp;&nbsp;&nbsp;Bank Notes during the period from 8th "
               "November 2016, to 30th December 2016,<br>&nbsp;&nbsp;&nbsp;and if so, whether these are in accordance with the books of accounts "
               "maintained<br>&nbsp;&nbsp;&nbsp;by the company", (("Yes", 420.0), ("No", 523.0)), "", True, x=33, h=62, after=24))
    add(head("SEGMENT-V REPORTING OF CORPORATE SOCIAL RESPONSIBILITY", x=33, after=14))
    add(q("1 CSR applicability pursuant to" + note("&nbsp;&nbsp;(Section 135/Report for unspent CSR amount/Not applicable)"),
          ans("Section 135" if applies else "Not applicable", csr_known and not applies), x=33, after=12))
    add(rule(after=10))
    add(head("SEGMENT-VI MISCELLANEOUS", x=33, after=16))
    add(radios("1 *Whether the Secretarial Audit is applicable", YES_NO, "Yes" if secretarial else "No", not secretarial, x=33))
    add(radios("2 Whether secretarial audit report has been qualified or has any observation or other<br>&nbsp;&nbsp;remarks", YES_NO,
               "" if not secretarial else None, True, x=33, h=26, after=14))
    add(q("3 Number of observations made", "", x=33, h=23, after=12))
    add(line("5 Details of signatories of secretarial audit report", x=33, after=14))
    for label in ("(a) Category of secretarial auditor", "(b) Name of secretarial audit firm",
                  "(c) Firms registration number of secretarial audit firm", "(d) Membership number of secretarial auditor",
                  "(e) Certificate of practice number of secretarial auditor", "(f) Address of secretarial auditor",
                  "(g) Permanent account number of secretarial auditor or secretarial auditor's firm",
                  "(h) Date of signing secretarial audit report (DD/MM/YYYY)"):
        add(q(label, BLANK if secretarial else "", x=42, h=23, after=11))
    add(rule(after=6))
    add(head("Attachments", x=33, after=2))
    add(page())

    for label, value, tall in (
            ("(a) *Copy of financial statements duly authenticated as per<br>&nbsp;&nbsp;&nbsp;&nbsp;section 134 (including auditors' report and other documents)", "To attach", 0),
            ("(b) Supplementary or test audit report under section 143", "", 0), ("(c) Details of comments of CAG of India", "", 0),
            ("(d) Secretarial Audit Report", "To attach" if secretarial else "", 0),
            ("(e) Statement of the facts and reasons for not adopting the<br>financial statement in the annual general meeting (AGM)", "", 0),
            ("(f) Statement of the fact and reasons for not holding the AGM", "", 0), ("(g) Optional attachment(s), if any", "", 0)):
        add(q(label, value, x=42, h=26, after=13))
    add(rule(after=8))
    add(head("Declaration", x=33, after=14))
    add(grid([33, 388, 475, 480, 576], [(20, [C("I am authorised by the Board of Directors of the Company vide resolution number*", pad="4pt 0pt 0pt 0pt"),
                                             box(_typed(d, "resolution_no"), pad="3pt 4pt 2pt 7pt"), C(), C("dated*", pad="4pt 0pt 0pt 0pt")])], after=8))
    add(grid([33, 135, 141, 576], [(20, [box(_typed(d, "resolution_date"), pad="3pt 4pt 2pt 7pt"), C(),
                                         C("to sign this form and declare that all the requirements of Companies Act, 2013 and the rules", pad="4pt 0pt 0pt 0pt")])], after=10))
    add(line("made thereunder in respect of the subject matter of this form and matters incidental thereto have been complied with. I further"
             "<br>declare that:", x=33, after=22))
    add(line("1&nbsp; Whatever is stated in this form and in the attachments thereto is true, correct and complete and no information<br>material "
             "to the subject matter of this form has been suppressed or concealed and is as per the original records<br>maintained by the company.",
             x=33, after=14))
    add(line("2&nbsp; All the required attachments have been completely and legibly attached to this form", x=33, after=16))
    add(q("<b>*To be digitally signed by</b>", "", x=33, h=32))
    add(q("*Designation" + note("(Director/Manager/Secretary/CEO/CFO/Interim Resolution Professional (IRP)/ Resolution Professional<br>"
                                "(RP)/Liquidator)"), ans("Director" if signer.get("name") else ""), x=33, tall=36))
    add(q("*Director identification number of the director; or PAN of the manager or CEO or<br>CFO or Interim Resolution Professional (IRP) or "
          "Resolution Professional (RP) or<br>Liquidator; or Membership number of the secretary", ans(signer.get("din")), x=33, tall=36, after=18))
    add(rule(after=6))
    add(head("Certificate by Practicing Professional", x=33, after=2))
    add(page())

    add(line("I declare that I have been duly engaged for the purpose of certification of this form. It is hereby certified that I have gone<br>"
             "through the provisions of the Companies Act, 2013 and Rules thereunder for the subject matter of this form and matters<br>incidental "
             "thereto and I have verified the above particulars (including attachment(s)) from the original/certified records<br>maintained by the "
             "Company/applicant which is subject matter of this form and found them to be true, correct and complete<br>and no information material "
             "to this form has been suppressed. I further certify that:", x=33, after=14))
    add(line("1&nbsp; The said records have been properly prepared, signed by the required officers of the Company and maintained<br>as per the "
             "relevant provisions of the Companies Act, 2013 and were found to be in order.", x=33, after=12))
    add(line("2&nbsp; All the required attachments have been completely and legibly attached to this form", x=33, after=12))
    add(line("3&nbsp; It is understood that I shall be liable for action under Section 448 of the Companies Act, 2013 for wrong certification, "
             "if any<br>found at any stage", x=33, after=14))
    add(q("<b>To be digitally signed by</b>", "", x=35, h=32, after=16))
    for words in ("Chartered accountant (in whole-time practice) or", "Cost accountant (in whole-time practice) or",
                  "Company secretary (in whole-time practice)"):
        add(line(circle(words, False), x=33, after=11))
    add(line("Whether associate or fellow:", x=33, after=14))
    add(radios("", (("Associate", 33.0), ("Fellow", 133.0)), "", True, x=33, after=14))
    add(q("Membership number", "", x=33, h=26, after=14))
    add(q("Certificate of practice number", "", x=33, h=26, after=14))
    add(rule(after=10))
    add(head("Note: Attention is drawn to provisions of Section 448 and 449 of the Companies Act, 2013 which provide for punishment for false<br>"
             "statement / certificate and punishment for false evidence respectively", x=33, after=22))
    add(rule(after=14))
    add(head("For Office use only:", x=33, after=16))
    add(q("eForm Service request number (SRN)", "", x=33, after=16))
    add(q("eForm filing date (DD/MM/YYYY)", "", x=33, after=16))
    add(q("Digital signature of the authorising officer", "", x=33, h=32, after=2))
    add(page())
    add(q("Date of signing (DD/MM/YYYY)", "", x=42, h=26))
    return "".join(out)


def _profit_and_loss(d: Dict[str, Any], acc: _Accounts, now: Dict[str, Any], was: Dict[str, Any], fy_end: int,
                     related: str, related_sure: bool, shares: Optional[float]) -> List[str]:
    years = (now, was)
    has = [y["revenue"] is not None for y in years]

    def cells(values: List[Optional[float]], sure: List[bool], two: bool = False) -> List[str]:
        return [ans((_two if two else _fig)(values[y]), sure[y]) if has[y] else BLANK for y in (0, 1)]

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
    before = [None if not has[y] else (years[y]["total_revenue"] or 0) - (years[y]["total_expenses"] or 0) - (years[y]["prior_period"] or 0)
              for y in (0, 1)]
    after = [None if not has[y] else before[y] - (years[y]["exceptional"] or 0) for y in (0, 1)]
    sure = [True, True]
    eps: Dict[str, List[str]] = {}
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

    def row(number: str, label: str, values: List[str], height: float = 24) -> Tuple[float, List[C]]:
        return height, [B(number), C(label, "all", valign="middle")] + [B(x) for x in values] + [B("")]

    def title(number: str, label: str, height: float = 24, bold: bool = True) -> Tuple[float, List[C]]:
        return height, [B(number), C(label, "all", valign="middle", colspan=4, bold=bold)]

    def period(start: int, what: str) -> str:
        return (f'<p style="margin:0"><b>Figures for the period<br>({what} reporting<br>period)</b></p>'
                f'<p style="margin:0"><b>From</b></p>{_field(f"01/04/{start}")}<p style="margin:0"><b>(DD/MM/YYYY)</b></p>'
                f'<p style="margin:0"><b>To</b></p>{_field(f"31/03/{start + 1}")}<p style="margin:0"><b>(DD/MM/YYYY)</b></p>')

    columns = [57, 92, 230, 344, 457, 562]
    heading = (152, [C("", "all"), H("Particulars", valign="top", align="left"), C(period(fy_end - 1, "Current"), "all"),
                     C(period(fy_end - 2, "Previous"), "all"),
                     H("Reason for change in<br>pre-filled figures of<br>previous reporting<br>period", valign="top", align="left")])
    bold = lambda label: f"<b>{label}</b>"
    first = [
        heading, title("(I)", "Revenue from operations"), title("", "Domestic turnover", bold=False),
        row("", "(i) Sale of goods manufactured", turnover("manufactured")), row("", "(ii) Sale of goods traded", turnover("traded")),
        row("", "(iii) Sale or supply of services", turnover("services")), title("", "Export turnover", bold=False),
        row("", "(i) Sale of goods manufactured", zero()), row("", "(ii) Sale of goods traded", zero()),
        row("", "(iii) Sale or supply of services", zero()), title("(II)", "Other Income"), row("", "(i) Dividend income", cells(dividend, sure)),
        row("", "(ii) Interest income", cells(interest, sure)), row("", "iii) Net gain/loss on sale of<br>investments", zero(), 36)]
    second = [
        row("", "(iv)Other non-operating income<br>(net of expenses directly<br>attributable to such income)", cells(other, [not x for x in other]), 41),
        row("(III)", "<b>Total Income</b> (I+II)", cells([years[y]["total_revenue"] for y in (0, 1)], sure, True)), title("(IV)", "Expenses"),
        row("", "(a) Cost of materials consumed", account("materials", True), 27), row("", "(b) Purchases of stock in trade", account("purchases", True), 27),
        row("", "(c) Changes in inventories of<br>-Finished goods", account("inventory_change", True), 39),
        row("", "&nbsp;&nbsp;&nbsp;-Work-in-progress", zero(), 23), row("", "&nbsp;&nbsp;&nbsp;-Stock in trade", zero(), 23),
        row("", "(d) Employee benefit expenses", account("employee", True)), row("", "(e) Managerial remuneration", account("managerial", False), 23),
        row("", "(f) Payment to Auditors", account("audit_fee", False), 22), row("", "(g) Insurance expenses", account("insurance", False), 22),
        row("", "(h) Power and fuel", account("power", False), 22), row("", "(i) Finance cost", account("finance", True), 23),
        row("", "(j) Depreciation and<br>amortization expenses", account("depreciation", True), 33), row("", "(k) Other expenses", cells(rest, rest_sure), 23),
        row("", bold("Total expenses"), cells([years[y]["total_expenses"] for y in (0, 1)], sure, True), 23),
        row("(V)", bold("Profit before exceptional and<br>extraordinary items and tax<br>(III-IV)"), cells(before, sure, True), 40),
        row("(VI)", "Exceptional items", cells([years[y]["exceptional"] for y in (0, 1)], sure), 23),
        row("(VII)", bold("Profit before extraordinary<br>items and tax (V-VI)"), cells(after, sure, True), 33),
        row("(VIII)", "Extraordinary items", zero(), 23), row("(IX)", bold("Profit before tax (VII-VIII)"), cells(after, sure, True), 23),
        title("(X)", "Tax Expense", 22),
        row("", "(i) Current tax", cells([None if not has[y] else (years[y]["current_tax"] or 0) + (years[y]["earlier_tax"] or 0) for y in (0, 1)],
                                        [not years[y]["earlier_tax"] for y in (0, 1)]), 22)]
    third = [
        row("", "(ii) Deferred tax", cells([years[y]["deferred_tax"] for y in (0, 1)], sure), 22),
        row("(XI)", bold("Profit/(Loss) for the period<br>from continuing operations<br>(IX-X)"), cells([years[y]["pat"] for y in (0, 1)], sure, True), 44),
        row("(XII)", bold("Profit /(Loss) from<br>discontinuing operations"), zero(), 33),
        row("(XIII)", "Tax expense of&nbsp; discontinuing<br>operations", zero(), 32),
        row("(XIV)", bold("Profit/ (Loss) from<br>discontinuing operations (after<br>tax) (XII-XIII)"), cells([0.0 if has[y] else None for y in (0, 1)], sure, True), 44),
        row("(XV)", bold("Profit /(Loss) (XI+XIV)"), cells([years[y]["pat"] for y in (0, 1)], sure, True), 22),
        title("(XVI)", "Earnings per equity share before extraordinary items", 36), row("", "(i) Basic", eps["eps_basic"], 20),
        row("", "(ii) Diluted", eps["eps_diluted"], 20), title("(XVII)", "Earnings per equity share after extraordinary items", 20),
        row("", "(i) Basic", eps["eps_basic"], 20), row("", "(ii) Diluted", eps["eps_diluted"], 20)]
    out = [grid(columns, first, after=0, head=1), page(), grid(columns, second, after=0), page(), grid(columns, third, after=14)]

    heads = ["Particulars", "Current reporting period", "Previous reporting period",
             "Reason for change in pre-<br>filled figures of previous<br>reporting period"]
    money = lambda label, values=None, height=24: _row(label, (values or zero()) + [""], height)
    total = lambda label: _row(label, [ans("0.00") if has[y] else BLANK for y in (0, 1)] + [""], 33)
    out += [
        head("II Detailed Profit and Loss items (Amount in Rupees)", x=33, after=12), head("A Details of earning in foreign exchange", x=33, after=14),
        _table([57, 170, 295, 428, 562], heads, [
            money("1 Export of goods<br>calculated on FOB basis", height=38), money("2 Interest and dividend"), money("3 Royalty"),
            money("4 Know- how"), money("5 Professional and<br>consultation fees", height=33), money("6 Other income"),
            total("7 Total Earning in Foreign<br>Exchange")], after=2, head_height=44),
        page(),
        _table([57, 165, 260, 362, 484], heads[:3] + ["Reason for change in pre-filled<br>figures of previous reporting<br>period"], [
            _span("1 Import of goods calculated on CIF basis", 4, 22), money("(i) Raw material", height=22),
            money("(ii) Component and<br>spare parts", height=33), money("(iii) Capital goods", height=20), _span("2 Expenditure on account of", 4, 22),
            money("&nbsp;&nbsp;Royalty", height=22), money("&nbsp;&nbsp;Know-how", height=22), money("&nbsp;&nbsp;Professional and<br>&nbsp;&nbsp;consultation fees", height=33),
            money("&nbsp;&nbsp;Interest", height=22), money("&nbsp;&nbsp;Other matters", height=22), money("&nbsp;&nbsp;Dividend paid", height=22),
            total("3 Total Expenditure in<br>foreign exchange")], after=16, head_height=44),
    ]

    def item(number: str, label: str, value: str, height: float = 23) -> Tuple[float, List[C]]:
        return height, [B(number), C(label, "all", valign="middle"), B(value, colspan=2)]

    def current(values: List[str]) -> str:
        return values[0]

    table = [57, 78, 423, 504, 562]
    out += [
        head("III Financial parameters - Profit and loss account items (Amount in Rupees) during the reporting period", x=33, after=20),
        grid(table, [
            (26, [B("1"), C("Proposed Dividend", "all", valign="middle"), B(current(zero())), B(current(zero()))]),
            item("2", "Earnings per share (in Rupees)<br>(a) Basic", eps["eps_basic"][0], 41), item("", "(b) Diluted", eps["eps_diluted"][0], 26),
            item("3", "Income in foreign currency", current(zero())), item("4", "Expenditure in foreign currency", current(zero())),
            item("5", "Revenue subsidies or grants received from government authority(ies)", current(zero())),
            item("6", "Rent paid", account("rent", False)[0]), item("7", "Consumption of stores and spare parts", account("stores", True)[0]),
            item("8", "Gross value of the transaction with the related parties as per AS-18 (if applicable)", ans(related, related_sure), 33)], after=0),
        page(),
        grid(table, [item("9", "Bad debts of related parties as per AS-18 (if applicable)", current(zero())),
                     item("10", "Contribution made under sub-section (3) of section 182", current(zero()))], after=14),
    ]
    return out
