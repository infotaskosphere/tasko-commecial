"""The drafts of LLP Form 8 (Statement of Account and Solvency) and Form 11 (annual return).

Every line follows the MCA web form, without the emblem, marked DRAFT. Figures of Form 8 are typed beside the preview,
both years in rupees; totals and profit are worked out here, so they always add up. What the app assumed is highlighted yellow.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from backend.roc_aoc4_forms import _ask, _day, _fig, _head, _num, _part, _slash, _typed, ans, marked
from backend.roc_compliance_text import BLANK, p, table, together, v

FORMS = ("llp_form8", "llp_form11")
LAKH = 100_000

LIABILITIES = [("contribution", "Contribution received"),
               ("reserves", "Reserves and surplus (including surplus being the profit / loss made during year)"),
               ("secured_loans", "Secured loans"), ("unsecured_loans", "Unsecured loans"), ("short_borrowings", "Short term borrowings"),
               ("creditors", "Creditors / Trade payables - Advance from customers"), ("other_liabilities", "Other liabilities"),
               ("prov_tax", "Provisions: for taxation"), ("prov_contingencies", "Provisions: for contingencies"),
               ("prov_insurance", "Provisions: for insurance"), ("prov_other", "Other provisions (if any)")]
ASSETS = [("gross_fixed", "Gross fixed assets (including intangible assets)"), ("depreciation", "Less: depreciation and amortization"),
          ("investments", "Investments"), ("loans_advances", "Loans and advances"), ("inventories", "Inventories"),
          ("debtors", "Debtors / trade receivables"), ("cash", "Cash and cash equivalents"), ("other_assets", "Other assets")]
DOMESTIC = [("dom_manufactured", "(a) Sale of goods manufactured"), ("dom_traded", "(b) Sale of goods traded"),
            ("dom_services", "(c) Sale or supply of services")]
EXPORT = [("exp_manufactured", "(a) Sale of goods manufactured"), ("exp_traded", "(b) Sale of goods traded"),
          ("exp_services", "(c) Sale or supply of services")]
EXPENSES = [("raw_material", "Raw material consumed"), ("purchases", "Purchases made for re-sale"),
            ("stores", "Consumption of stores and spare parts"), ("power", "Power and fuel"), ("personnel", "Personnel expenses"),
            ("admin", "Administrative expenses"), ("auditors", "Payment to auditors"), ("selling", "Selling expenses"),
            ("insurance", "Insurance expenses"), ("depreciation_exp", "Depreciation and amortization"), ("interest", "Interest"),
            ("other_expenses", "Other expenses")]
KEYS = [k for k, _ in LIABILITIES + ASSETS + DOMESTIC + EXPORT + EXPENSES] + \
       ["gross_turnover", "excise", "other_income", "stock_change", "tax_provision", "to_partners", "to_reserves"]


class Statement:
    """One year's figures and the totals that follow from them."""

    def __init__(self, accounts: Dict[str, List[str]], year: int):
        self.typed: Dict[str, Optional[float]] = {}
        for key in KEYS:
            row = accounts.get(key) or []
            self.typed[key] = _num(row[year]) if len(row) > year else None
        self.entered = any(x is not None for x in self.typed.values())

    def __getitem__(self, key: str) -> float:
        return self.typed.get(key) or 0.0

    def total(self, keys: List[Tuple[str, str]]) -> float:
        return round(sum(self[k] for k, _ in keys), 2)

    @property
    def net_fixed(self) -> float:
        return round(self["gross_fixed"] - self["depreciation"], 2)

    @property
    def liabilities(self) -> float:
        return self.total(LIABILITIES)

    @property
    def assets(self) -> float:
        return round(self.net_fixed + self.total(ASSETS[2:]), 2)

    @property
    def breakup(self) -> float:
        return round(self.total(DOMESTIC) + self.total(EXPORT), 2)

    @property
    def gross_turnover(self) -> float:
        return self["gross_turnover"] if self.typed["gross_turnover"] is not None else round(self.breakup + self["excise"], 2)

    @property
    def net_turnover(self) -> float:
        return round(self.gross_turnover - self["excise"], 2)

    @property
    def income(self) -> float:
        return round(self.net_turnover + self["other_income"] + self["stock_change"], 2)

    @property
    def expenditure(self) -> float:
        return self.total(EXPENSES)

    @property
    def before_tax(self) -> float:
        return round(self.income - self.expenditure, 2)

    @property
    def after_tax(self) -> float:
        return round(self.before_tax - self["tax_provision"], 2)


def statements(accounts: Dict[str, List[str]]) -> Tuple[Statement, Statement]:
    return Statement(accounts, 0), Statement(accounts, 1)


def problems(accounts: Dict[str, List[str]]) -> List[str]:
    """What is plainly wrong in the figures typed for Form 8."""
    out = []
    for name, s in zip(("This year", "Last year"), statements(accounts)):
        if not s.entered:
            continue
        if abs(s.liabilities - s.assets) > 0.5:
            out.append(f"{name}: the statement of assets and liabilities does not tally "
                       f"(liabilities {_fig(s.liabilities)}, assets {_fig(s.assets)}).")
        if s.typed["gross_turnover"] is not None and s.breakup and abs(s.breakup - s.net_turnover) > 0.5:
            out.append(f"{name}: the domestic and export turnover add up to {_fig(s.breakup)}, not the net turnover {_fig(s.net_turnover)}.")
    return out


def _money(s: Statement, value: float, assumed: bool = False) -> str:
    if not s.entered:
        return BLANK
    return marked(_fig(value)) if assumed else _fig(value)


def _two(head: str, rows: List[List[str]]) -> str:
    return table([[head, "Current reporting period (Rs.)", "Previous reporting period (Rs.)"]] + rows, [52, 24, 24],
                 aligns=["left", "right", "right"])


def _start(d: Dict[str, Any], end_year: int) -> str:
    """A financial year starts on 1 April, or on the day the LLP was formed if that is later."""
    born = _day(d["details"].get("date_of_incorporation"))
    first = date(end_year - 1, 4, 1)
    if born and first < born <= date(end_year, 3, 31):
        return born.strftime("%d/%m/%Y")
    return first.strftime("%d/%m/%Y")


def _signers(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [s for s in (d["sign1"], d["sign2"]) if s.get("name")] or [{}]


def llp_form8(d: Dict[str, Any]) -> str:
    now, was = statements(d["accounts"])
    years = (now, was)
    end = int(d["year_end"][-4:])
    contribution = sum(x["_contribution"] for x in d["people"])
    signers = _signers(d)
    first = signers[0]
    newborn = d["first_year"] and not was.entered          # formed this year: there is no year before

    def money(s: Statement, value: float, assumed: bool = False) -> str:
        return "-" if newborn and s is was else _money(s, value, assumed)

    def line(label: str, value) -> List[str]:
        return [label] + [money(s, value(s)) for s in years]

    def rows(keys: List[Tuple[str, str]]) -> List[List[str]]:
        return [line(label, lambda s, key=k: s[key]) for k, label in keys]

    named = lambda key, fallback: d["aoc"].get(key) or fallback
    liabilities = [(k, f"Other liabilities: {v(named('other_liabilities_name', 'current liabilities'))}") if k == "other_liabilities" else (k, t)
                   for k, t in LIABILITIES]
    assets = [(k, f"Other assets: {v(named('other_assets_name', 'current assets'))}") if k == "other_assets" else (k, t) for k, t in ASSETS]
    solvent = not now.entered or now.liabilities - now["contribution"] - now["reserves"] <= now.assets + 0.5
    contingent = d["aoc"].get("contingent_desc", "")

    out = [
        _head(d, "LLP Form 8", "LLP FORM NO. 8<br>Statement of Account &amp; Solvency",
              "[Pursuant to rule 24 of Limited Liability Partnership Rules, 2009]"),
        _ask([("1. Statement of Account and Solvency or Charge", "Statement of Account and Solvency")]),
        _part("LLP details"),
        _ask([("2. Statement of Account and Solvency as at (DD/MM/YYYY)", ans(d["year_end"])),
              ("3 (a) Limited Liability Partnership Identification Number (LLPIN)", ans(d["cin"])),
              ("(b) Name of Limited Liability Partnership", ans(d["name"])),
              ("(c) Address of registered office of the LLP", ans(d["office"])),
              ("(d) Jurisdiction of Police Station", _typed(d, "police_station")), ("(e) Email ID", ans(d["email"])),
              ("(f) Total monetary value of obligation of contribution as on above date", ans(_fig(contribution) if contribution else ""))]),
        _part("Part A: Statement of Solvency"),
        p(f"4 (a) We, being the designated partners of {v(d['name'])}, do solemnly affirm and sincerely declare that we have made a full "
          "inquiry into the affairs of this Limited Liability Partnership, and that, having done so, have formed the opinion that the "
          f"LLP {ans('is' if solvent else 'is not', now.entered and solvent)} able to pay its debts in full as they become due in the normal course of business."),
        p(f"(b) We append a Statement of the Assets and Liabilities as at {v(d['year_end'])} and Income and Expenditure for the period "
          f"ended on {v(d['year_end'])} being latest practicable date before the making of this declaration."),
        p(f"(c) Statement indicating creation of charges or modification or satisfaction thereof filed till the present financial year: "
          f"{_typed(d, 'charges_filed', 'Not applicable')}."),
        p(f"(d) We declare that the turnover {ans('exceeds' if now.gross_turnover > 40 * LAKH else 'does not exceed', now.entered)} "
          "40 lakh rupees."),
        p(f"(e) We declare that the obligation of contribution {ans('exceeds' if contribution > 25 * LAKH else 'does not exceed', bool(contribution))} "
          "25 lakh rupees."),
        p("(f) The partners have taken proper care and responsibility for maintenance of adequate accounting records and preparation of "
          "accounts in accordance with the provisions of the LLP Act and the Rules made thereunder."),
        p("(g) We make this statement conscientiously believing it to be true, and by virtue of the provisions of the Limited Liability "
          "Partnership Act, 2008, the rules made thereunder."),
        _part("Part B: Statement of Account"),
        p(f"5. Statement of Assets and Liabilities as at {v(d['year_end'])}", "left", 3, keep=True),
        _two("Particulars: contribution and liabilities",
             [["<b>(1) Partner's funds</b>", "", ""]] + rows(liabilities[:2]) + [["<b>(2) Liabilities</b>", "", ""]] + rows(liabilities[2:]) +
             [line("<b>Total</b>", lambda s: s.liabilities)]),
        _two("Particulars: assets",
             rows(assets[:2]) + [line("Net fixed assets", lambda s: s.net_fixed)] + rows(assets[2:]) + [line("<b>Total</b>", lambda s: s.assets)]),
        _ask([("6 (a) Whether there are any contingent liabilities to report?", ans("Yes") if contingent else marked("No"))]),
    ]
    if contingent:
        out.append(table([["S. No.", "Description of contingent liability", "Amount"],
                          ["1", v(contingent), v(d["aoc"].get("contingent_amount"))]], [10, 65, 25]))
    out += [
        p("7. Statement of Income and Expenditure (in Rs.)", "left", 3, keep=True),
        _two("Particulars",
             [["From (DD/MM/YYYY)", ans(_start(d, end)),
               "-" if newborn else ans(_slash(d["aoc"].get("previous_from", "")) or _start(d, end - 1))],
              ["To (DD/MM/YYYY)", ans(d["year_end"]), "-" if newborn else ans(f"31/03/{end - 1}")], ["<b>Income</b>", "", ""],
              line("Gross turnover", lambda s: s.gross_turnover)] + rows([("excise", "Less: Excise duty or service tax")]) +
             [line("Net turnover", lambda s: s.net_turnover), ["(I) Domestic turnover", "", ""]] + rows(DOMESTIC) +
             [["(II) Export turnover", "", ""]] + rows(EXPORT) +
             rows([("other_income", "Other income"), ("stock_change", "Increase / (decrease) in stocks")]) +
             [line("<b>Total income</b>", lambda s: s.income), ["<b>Expenses</b>", "", ""]] + rows(EXPENSES) +
             [line("<b>Total expenditure</b>", lambda s: s.expenditure), line("Net profit or net loss (before taxes)", lambda s: s.before_tax)] +
             rows([("tax_provision", "Provision for tax")]) + [line("<b>Profit after tax</b>", lambda s: s.after_tax)] +
             [["Profit transferred to Partners' account"] +
              [money(s, s["to_partners"] if s.typed["to_partners"] is not None else s.after_tax - s["to_reserves"], s.typed["to_partners"] is None)
               for s in years]] + rows([("to_reserves", "Profit transferred to Reserves and surplus")])),
        _ask([("8. Optional attachment(s)", _typed(d, "form8_optional", "-", True))]),
        _part("Signature of designated partners"),
        table([["DPIN", "Name", "Designation"]] + [[ans(s.get("din")), ans(s.get("name")), ans("Designated Partner" if s.get("name") else "")]
                                                    for s in signers], [22, 48, 30]),
        together(_part("Certificate"),
                 _ask([("Certificate by", _typed(d, "certificate_by", "Designated partner"))]),
                 p("It is hereby certified that I have verified the particulars contained in the Statement of Account and Solvency "
                   f"including the statement of assets and liabilities as at {v(d['year_end'])} and the income and expenditure for the "
                   f"period ending {v(d['year_end'])} from the accounting records and other books and papers of {v(d['name'])} and "
                   "found them to be true and fair."),
                 _ask([("DPIN / Income-tax PAN / Membership Number", ans(first.get("din"), False)),
                       ("Name of the designated partner / authorized representative / auditor", ans(first.get("name"), False))])),
    ]
    return "".join(out)


_BODY = re.compile(r"\b(PRIVATE|PVT|LIMITED|LTD|LLP|TRUST|SOCIETY|INC)\b")


def llp_form11(d: Dict[str, Any]) -> str:
    end = int(d["year_end"][-4:])
    everyone = d["people"]
    persons = [x for x in everyone if not _BODY.search(x["name"])]
    bodies = [x for x in everyone if _BODY.search(x["name"])]
    designated = sum(x["designated"] for x in everyone)
    contribution = sum(x["_contribution"] for x in everyone)
    received = _num(d["aoc"].get("contribution_received"))
    turnover = statements(d["accounts"])[0]
    signer = _signers(d)[0]

    out = [
        _head(d, "LLP Form 11", "LLP FORM NO. 11<br>Annual Return of Limited Liability Partnership (LLP)",
              "[Pursuant to rule 25(1) of Limited Liability Partnership Rules, 2009]"),
        _part("LLP details"),
        _ask([("1 (a) Financial year (From date)", ans(_start(d, end))), ("(b) Financial year (To date)", ans(d["year_end"])),
              ("2. Limited Liability Partnership identification number (LLPIN)", ans(d["cin"])),
              ("3 (a) Name of the Limited Liability Partnership (LLP)", ans(d["name"])),
              ("(b) Address of the registered office of the LLP", ans(d["office"])),
              ("(c) Jurisdiction of Police Station for the registered office", _typed(d, "police_station")),
              ("(d) Other address declared under section 13(2) for service of documents", _typed(d, "other_address", "-", True)),
              ("(e) Jurisdiction of Police Station for the other address", _typed(d, "other_police_station", "-", True)),
              ("(f) e-mail ID", ans(d["email"])),
              ("4. Business Classification (Business / Profession / Service / Occupation / Others)", _typed(d, "classification", "Business")),
              ("5. Principal business activities of the LLP (code)", _typed(d, "activity_code"))]),
        p(f"6. Details as on 31st March of the period for which annual return is being filed", "left", 3, keep=True),
        _ask([("(a) Total number of designated partners", ans(str(designated))),
              ("(b) Total number of partners", ans(str(len(everyone) - designated))),
              ("(c) Total obligation of contribution of partners of the LLP (in Rs.)", ans(_fig(contribution) if contribution else "")),
              ("(d) Total contribution received from all the partners of the LLP (in Rs.)",
               ans(_fig(received)) if received is not None else (marked(_fig(contribution)) if contribution else BLANK))]),
        _part("7. Detail of individual(s) as partners"),
    ]
    for x in persons:
        others = x["interests"]
        llps = [i for i in others if re.fullmatch(r"[A-Z]{3}-\d{4}", i["cin"])]
        companies = [i for i in others if i not in llps]
        listed = [{"cin": d["cin"], "name": d["name"]}] + others
        out.append(together(
            _ask([("(a) Designation", ans("Designated Partner" if x["designated"] else "Partner")),
                  ("(b) DPIN / Income-tax PAN / Passport number", ans(x["din"])), ("(c) Name", ans(x["name"])),
                  ("(d) Date of Appointment", ans(x["appointed"])), ("(e) Date of Cessation", "-"),
                  ("(f) Date of change in designation", "-"), ("(g) Previous Designation", "-"), ("(h) Previous Name, if any", "-"),
                  ("(i) Obligation of contribution", ans(_fig(x["_contribution"]) if x["_contribution"] else "")),
                  ("(j) Contribution received and accounted for",
                   marked(_fig(x["_contribution"])) if x["_contribution"] else BLANK),
                  ("(k) Whether resident in India", marked("Yes")),
                  ("(l) Number of limited liability partnership(s) in which he/she is a partner", marked(str(len(llps) + 1))),
                  ("(m) Number of company(s) in which he/she is a director", marked(str(len(companies))))]),
            table([["S. no.", "CIN / LLPIN", "Name of Company / LLP"]] +
                  [[str(n), ans(i["cin"], n == 1), ans(i["name"], n == 1)] for n, i in enumerate(listed, 1)], [10, 30, 60])))
    if not persons:
        out.append(p(BLANK))
    out.append(_part("8. Details of bodies corporate as partners"))
    if bodies:
        out.append(table([["Name of the body corporate", "Obligation of contribution", "Contribution received", "Registration number and address"]] +
                         [[ans(x["name"]), ans(_fig(x["_contribution"]) if x["_contribution"] else ""),
                           marked(_fig(x["_contribution"])) if x["_contribution"] else BLANK, BLANK] for x in bodies], [34, 20, 20, 26]))
    else:
        out.append(p(marked("Nil")))
    resident = str(len(persons))
    out += [
        p("9. Summary of designated partner / partner(s) as on 31st March", "left", 3, keep=True),
        table([["Category", "Number of partners (not designated)", "Designated partners resident in India", "Others", "Total"],
               ["Individuals", str(sum(not x["designated"] for x in persons)), marked(str(sum(x["designated"] for x in persons))), marked("0"), resident],
               ["LLPs, companies and other bodies", str(sum(not x["designated"] for x in bodies)),
                str(sum(x["designated"] for x in bodies)), marked("0"), str(len(bodies))],
               ["<b>Total</b>", str(len(everyone) - designated), marked(str(designated)), marked("0"), str(len(everyone))]],
              [32, 22, 22, 12, 12], aligns=["left"] + ["center"] * 4),
        _ask([("10. Penalties imposed on the LLP and on partners / designated partners", _typed(d, "penalties", "Nil")),
              ("11. Particulars of compounding offences", _typed(d, "compounding", "Nil")),
              ("12. Whether turnover of the LLP exceeds 5 crores",
               ans("Yes" if turnover.gross_turnover > 500 * LAKH else "No", turnover.entered)),
              ("13. Optional attachment(s)", _typed(d, "form11_optional", "-", True))]),
        together(_part("Particulars of the person signing and submitting the form"),
                 _ask([("Name", ans(signer.get("name"))), ("Designation", ans("Designated Partner" if signer.get("name") else "")),
                       ("DPIN", ans(signer.get("din")))]),
                 p("Verification: to the best of my knowledge and belief, the information given in this form and its attachment is correct "
                   "and complete."),
                 p("Certificate: I certify that the Annual Return contains true and correct information."),
                 _ask([("To be digitally signed by Designated Partner (DPIN)", ans(signer.get("din"), False))])),
    ]
    return "".join(out)
