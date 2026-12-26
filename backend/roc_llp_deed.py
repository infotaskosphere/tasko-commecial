"""LLP agreement (deed) and supplementary LLP agreement for ROC Sphere → LLP Compliance.

Standard wording for the professional to check and change on the page. Clauses are numbered here, so adding or
removing one never leaves a gap or a wrong cross-reference. A missing detail shows as a blank line.
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.roc_compliance_text import b, center, gap, left, p, table, together, v

ACT = "Limited Liability Partnership Act, 2008"
_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen",
         "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen")
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def words(n: int) -> str:
    """A whole number in words, the Indian way: 125000 is One Lakh Twenty Five Thousand."""
    if n < 20:
        return _ONES[n] or "Zero"
    if n < 100:
        return f"{_TENS[n // 10]} {_ONES[n % 10]}".strip()
    for size, name in ((10_000_000, "Crore"), (100_000, "Lakh"), (1_000, "Thousand"), (100, "Hundred")):
        if n >= size:
            rest = n % size
            return f"{words(n // size)} {name}" + (f" {words(rest)}" if rest else "")
    return ""


def indian(n: float) -> str:
    """1,00,000"""
    whole, paise = f"{n:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(groups + [tail])
    return text if paise == "00" else f"{text}.{paise}"


def rupees(n: float | None) -> str:
    if not n:
        return f"Rs. {v('')}/- (Rupees {v('')} only)"
    return f"Rs. {indian(n)}/- (Rupees {words(int(n))} only)"


class Clauses:
    """Headings and sub-clauses that number themselves."""

    def __init__(self) -> None:
        self.out: List[str] = []
        self.no = 0
        self.sub = 0

    def head(self, title: str) -> "Clauses":
        self.no, self.sub = self.no + 1, 0
        self.out.append(p(f"<b>{self.no}.&nbsp;&nbsp;<u>{title}</u></b>", "left", 6, keep=True))
        return self

    def add(self, *texts: str) -> "Clauses":
        for t in texts:
            self.sub += 1
            self.out.append(p(f"{self.no}.{self.sub}&nbsp;&nbsp;{t}"))
        return self

    def list(self, items: List[str]) -> "Clauses":
        self.out.append('<ol style="list-style-type:lower-alpha;margin:0 0 8pt;padding-left:40pt">' +
                        "".join(f'<li style="text-align:justify">{t}</li>' for t in items) + "</ol>")
        return self

    def html(self) -> str:
        return "".join(self.out)


def _lines(value: str, blank: str = "") -> List[str]:
    return [v(x.strip()) for x in str(value or "").splitlines() if x.strip()] or [v(blank)]


def _partner(x: Dict[str, Any]) -> str:
    return (f"{b(v(x['name']))}, son/daughter/spouse of {v(x['relative'])}, residing at {v(x['address'])}"
            + (f" (DPIN: {x['din']})" if x["din"] else ""))


def _designated(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [x for x in d["people"] if x["designated"]]


def _total(d: Dict[str, Any]) -> float:
    return sum(x["_contribution"] for x in d["people"])


def _share(x: Dict[str, Any]) -> str:
    return f"{v(x['share'])}%"


def _shares_table(d: Dict[str, Any]) -> str:
    rows = [["Sr. No.", "Name of Partner", "Share in Profit / Loss"]]
    rows += [[f"{i}.", v(x["name"]), _share(x)] for i, x in enumerate(d["people"], 1)]
    rows.append(["", "<b>TOTAL</b>", b(f"{d['share_total']}%" if d["share_total"] else v(""))])
    return table(rows, [12, 58, 30], aligns=["center", "left", "center"])


def _contribution_table(d: Dict[str, Any], people: List[Dict[str, Any]], last: str) -> str:
    rows = [["Sr. No.", "Name of Partner", last, "Contribution (Rs.)"]]
    if not people:
        rows.append(["", "NIL", "NIL", "NIL"])
    for i, x in enumerate(people, 1):
        extra = "NIL" if last == "Nominee" else _share(x)
        rows.append([f"{i}.", v(x["name"]), extra, v(indian(x["_contribution"]) + "/-" if x["_contribution"] else "")])
    total = sum(x["_contribution"] for x in people)
    if people:
        rows.append(["", "<b>TOTAL</b>", "", b(v(indian(total) + "/-" if total else ""))])
    return table(rows, [10, 45, 18, 27], aligns=["center", "left", "center", "right"])


def _signatures(d: Dict[str, Any]) -> str:
    people = d["people"] or [{"name": "", "designated": True}]
    rows = "".join(
        f'<tr><td style="width:60%;vertical-align:top;border:0">{gap()}<p style="margin:0;text-align:left">'
        f"{i}. {b(v(x['name']))}<br>{'Designated Partner' if x['designated'] else 'Partner'}</p></td>"
        f'<td style="width:40%;vertical-align:top;border:0">{gap()}<p style="margin:0;text-align:left">'
        "<br>____________________________</p></td></tr>" for i, x in enumerate(people, 1))
    witnesses = [["Witness", "Name, address and occupation", "Signature"], ["1.", gap(3), ""], ["2.", gap(3), ""]]
    return together(p(b("IN WITNESS WHEREOF, the parties have signed this Agreement on the day and year first written above."), "left", 12),
                    left(f"Signed and delivered for and on behalf of {b(v(d['name']))}", 6),
                    f'<table style="width:100%;border-collapse:collapse;border:0">{rows}</table>', gap(2),
                    table(witnesses, [14, 56, 30]))


def _other_clauses(c: Clauses, d: Dict[str, Any]) -> None:
    """The working of the LLP: the same in the deed and in a supplementary deed that replaces it."""
    deed = d["deed"]
    rate, city = v(deed["interest_rate"]), v(deed["city"])
    c.head("PARTNERS, ADMISSION AND TRANSFER").add(
        "There shall be at least two partners and at least two designated partners, one of whom shall be resident in India. "
        "There is no upper limit on the number of partners.",
        "No person shall be admitted as a partner without the written consent of all the existing partners. An incoming partner shall "
        "give prior consent to act as partner. His or her contribution and share in profit and loss shall be as agreed by all the partners.",
        "No partner shall sell, assign, transfer or charge the whole or any part of his or her interest in the LLP without the prior "
        "written consent of all the other partners. A transfer made without that consent is of no effect, and the partner making it "
        "shall make good any loss caused to the LLP or the other partners.")
    c.head("DESIGNATED PARTNERS, MANAGEMENT AND REMUNERATION").add(
        "The business shall be managed by the designated partners, who shall devote such time and attention to it as it requires. "
        "Designated partners may be changed by the unanimous decision of the partners.",
        "The designated partners shall be responsible for all acts, matters and things required of the LLP for compliance with the "
        f"{ACT}, including the filing of documents, returns and statements, and shall be liable to the penalties imposed for contravention.",
        "A designated partner is entitled to reasonable remuneration for services rendered, as mutually agreed, credited to his or her "
        "account once the book profit is ascertained. The partners may unanimously reduce or waive it.")
    c.head("INTEREST").add(
        f"Interest on the contribution of partners, and on any sum advanced by a partner beyond the contribution, shall be paid at "
        f"{rate}% per annum or such lower rate as the partners agree. The partners may unanimously decide not to pay interest.")
    c.head("DUTIES AND RESTRICTIONS").add(
        "Every partner shall be just and faithful to the others, render true accounts and full information of all things affecting the "
        "LLP, and account to it for any benefit drawn without its consent from its transactions, property, name or business connection.",
        "Every partner shall indemnify the LLP and the other partners for any loss caused by his or her fraud, gross negligence or "
        "wilful misconduct.",
        "No partner shall, without the written consent of the other partners:")
    c.list(["use any money, property or credit of the LLP except in the ordinary course of its business and for its benefit;",
            "lend money or give credit on behalf of the LLP, or deal with a person whom the other partners have in writing forbidden;",
            "stand surety or give security for any person, or do anything by which the property of the LLP may be seized;",
            "assign, mortgage or charge any share in the property of the LLP, or make another person a partner in it;",
            "release or compound a debt due to the LLP except on payment in full."])
    c.head("OTHER BUSINESS OF PARTNERS").add(
        "A partner may carry on a separate and independent business, provided it does not use the name or property of the LLP.",
        "A partner may lend money to and transact other business with the LLP with the same rights and obligations as a person who is "
        "not a partner.")
    c.head("INTELLECTUAL PROPERTY, ASSETS AND GOODWILL").add(
        "All intellectual property, domain names, data, agreements with third parties, equipment, goodwill and other assets acquired "
        "for the business belong to the LLP, and no partner shall use them as his or her own.")
    c.head("MEETINGS").add(
        "A meeting of designated partners or of partners may be called by giving at least 3 days’ notice by hand, post or email. A "
        "meeting may be called at shorter notice if a majority agrees in writing before or after it.",
        "The quorum for a meeting of designated partners is two designated partners, present in person or by video. Decisions are "
        "taken unanimously, each person having one vote, and recorded in the minutes within 30 days.",
        "Alteration of this Agreement, admission or expulsion of a partner, appointment of a designated partner, further capital, "
        "change of business, sale, merger or winding up require the consent of all the partners.")
    c.head("BANKING AND BORROWING").add(
        "The LLP shall keep one or more bank accounts in its name. All receipts shall be deposited in them and they shall be operated "
        "by the designated partners or persons authorised by resolution.",
        "The LLP may borrow from banks, financial institutions, partners or others, and secure the borrowing on its assets, with the "
        "consent of all the partners.")
    c.head("BOOKS, ACCOUNTS AND AUDIT").add(
        "The accounting year runs from 1st April to 31st March. The first year runs from incorporation to the following 31st March.",
        "Proper books of account shall be kept at the registered office and be open to every partner to inspect and copy.",
        "The Statement of Account and Solvency shall be prepared within six months of the end of each financial year and filed, with "
        "the Annual Return, within the time set by law. The accounts shall be audited when the turnover or contribution crosses the "
        "limits in Rule 24 of the Limited Liability Partnership Rules, 2009, or when the partners so decide.")
    c.head("RETIREMENT, CESSATION AND EXPULSION").add(
        "A partner may resign by giving the other partners written notice of not less than 30 days, or a shorter notice they accept.",
        "A retiring partner is entitled to the amount of his or her contribution and share of accumulated profit, less any loss and any "
        "sum due to the LLP, and shall not thereafter use the name of the LLP.",
        "On the death of a partner, an heir may be admitted with the consent of the remaining partners; otherwise the heirs or legal "
        "representatives shall be paid what was due to the deceased partner. Insolvency ends a partner’s rights except to the amount "
        "standing to his or her credit.",
        "No partner may be expelled except for fraud or acting against the interest of the LLP in bad faith, after a written notice "
        "giving at least 7 days to reply, and with the consent of all the other partners.")
    c.head("LIABILITY, SUCCESSION AND INDEMNITY").add(
        "The liability of a partner is limited to his or her agreed contribution, except as the law otherwise provides.",
        "The LLP has perpetual succession. The death, retirement or insolvency of a partner does not dissolve it.",
        "The LLP is not bound by anything done by a partner who has no authority to do it, where the person dealing with that partner "
        "knows this or does not know or believe him or her to be a partner.",
        "The LLP shall indemnify each partner for payments made and liabilities incurred in the proper conduct of its business or to "
        "preserve its business or property, except where caused by that partner’s fraud or wilful misconduct.")
    c.head("WINDING UP").add(f"The LLP may be wound up with the consent of all the partners, or as the {ACT} provides.")
    c.head("DISPUTES AND GOVERNING LAW").add(
        "The partners shall first try to settle any dispute arising out of this Agreement amicably. A dispute not settled within 30 "
        f"days shall be referred to arbitration under the Arbitration and Conciliation Act, 1996. The seat of arbitration is {city}.",
        f"This Agreement is governed by the laws of India, and the courts at {city} have jurisdiction.")
    c.head("AMENDMENT AND OTHER MATTERS").add(
        "No change in this Agreement is valid unless made by a written supplementary agreement signed as required, and filed with the "
        "Registrar.",
        f"Matters not provided for here are governed by the {ACT} and its First Schedule.")


def _title(d: Dict[str, Any], heading: str) -> str:
    number = f" (LLPIN: {v(d['cin'])})" if d["cin"] else ""
    return (center("<i>To be executed on stamp paper of the value required in the State</i>", 10) +
            center(b(heading), 2) + center(b(f"(As per Section 23 of the {ACT})"), 2) +
            center(b(v(d["name"]) + number), 14))


def llp_deed(d: Dict[str, Any]) -> str:
    deed = d["deed"]
    out = [_title(d, "LLP AGREEMENT"),
           p(f"THIS LLP Agreement is made at {v(d['place'])} on this {v(deed['deed_long'])}."), center(b("BETWEEN"))]
    out += [p(f"{i}.&nbsp;&nbsp;{_partner(x)} (hereinafter called the {b('Partner of the ' + words_ordinal(i) + ' Part')});")
            for i, x in enumerate(d["people"], 1)] or [p(v(""))]
    out.append(p("which expressions include, unless repugnant to the context, their heirs, successors, legal representatives and "
                 f"permitted assigns. The designated partners are {_names(_designated(d))}."))
    out.append(p(f"The parties wish to carry on business as a limited liability partnership under the {ACT} and to record its terms. "
                 "IT IS AGREED AS FOLLOWS:"))
    c = Clauses()
    c.head("NAME, COMMENCEMENT AND REGISTERED OFFICE").add(
        f"The business shall be carried on in the name and style of {b(v(d['name']))} (the “LLP”).",
        "This Agreement comes into force on the date of registration of the LLP, or if later, on the date it is signed.",
        f"The registered office of the LLP is at {v(d['office'])}, or such other place as the partners agree.")
    c.head("BUSINESS").add("The business of the LLP is:")
    c.list(_lines(deed["business"]))
    c.add("The LLP may do all things incidental to that business, and may take up other business with the consent of all the partners.")
    c.head("CONTRIBUTION").add(f"The total contribution of the LLP is {rupees(_total(d))}, brought in by the partners as follows:")
    c.out.append(_contribution_table(d, d["people"], "Share in Profit"))
    c.add("Further contribution, when required, shall be brought in by the partners in proportion to their contribution, unless they "
          "all agree otherwise. Contribution may be money, or other property or benefit permitted by law.")
    c.head("SHARING OF PROFIT AND LOSS").add("The profits and losses of the LLP shall be shared as follows:")
    c.out.append(_shares_table(d))
    c.head("AFTER INCORPORATION").add(
        "The designated partners shall file this Agreement with the Registrar in Form 3 within 30 days of incorporation.",
        "The LLP may repay to a partner the costs properly spent on its promotion and registration.")
    _other_clauses(c, d)
    return "".join(out) + c.html() + _signatures(d)


def llp_supplementary(d: Dict[str, Any]) -> str:
    deed = d["deed"]
    full = deed["form"] != "changes"
    original = v(deed["original_long"])
    joining = [x for x in d["people"] if x["joining"]]
    changes = [v(x.strip()) for x in deed["changes"].splitlines() if x.strip()]
    if joining:
        changes.insert(0, f"Admission of {len(joining)} new partner{'s' if len(joining) > 1 else ''}: {_names(joining)}.")
    out = [_title(d, "SUPPLEMENTARY LLP AGREEMENT"),
           p(f"THIS Supplementary Agreement (“Agreement”) of {b(v(d['name']))} is made at {v(d['place'])} on this "
             f"{v(deed['deed_long'])}, " + ("in supersession of" if full else "as a supplement to") +
             f" the LLP Agreement dated {original} (the “Original LLP Agreement”)."),
           center(b("BETWEEN")),
           p(f"A.&nbsp;&nbsp;{b(v(d['name']))}, a limited liability partnership incorporated under the {ACT} with LLPIN {v(d['cin'])} "
             f"and having its registered office at {v(d['office'])} (the “LLP”);"),
           p(f"B.&nbsp;&nbsp;{b('the designated partners set out in Schedule I')}; and"),
           p(f"C.&nbsp;&nbsp;{b('the partners set out in Schedule II')},"),
           p("which expressions include, unless repugnant to the context, their heirs, successors and permitted assigns, "
             "each a “Party” and together the “Parties”."),
           p(f"WHEREAS the partners entered into the Original LLP Agreement dated {original} for the LLP;"),
           p("AND WHEREAS the partners have decided to make the following changes:")]
    out.append('<ol style="list-style-type:lower-alpha;margin:0 0 8pt;padding-left:40pt">' +
               "".join(f'<li style="text-align:justify">{t}</li>' for t in changes or [v("")]) + "</ol>")
    out.append(p("NOW IT IS AGREED AS FOLLOWS:"))
    c = Clauses()
    c.head("EFFECT OF THIS AGREEMENT").add(
        "The changes set out above take effect from the date of this Agreement.",
        (f"This Agreement supersedes the Original LLP Agreement dated {original}, without affecting anything already done under it."
         if full else
         f"All other terms of the Original LLP Agreement dated {original}, and of any earlier supplement, continue unchanged. "
         "Where they differ from this Agreement, this Agreement prevails."),
        "The designated partners shall file this Agreement with the Registrar in Form 3 within 30 days of its date, with any other "
        "form the change requires.")
    if full:
        c.head("NAME, REGISTERED OFFICE AND BUSINESS").add(
            f"The business shall be carried on in the name and style of {b(v(d['name']))}, with its registered office at "
            f"{v(d['office'])}.", "The business of the LLP is:")
        c.list(_lines(deed["business"]))
    c.head("PARTNERS AFTER THE CHANGE").add(
        f"The designated partners are {_names(_designated(d))}, as set out in Schedule I.",
        f"The total contribution of the LLP is {rupees(_total(d))}, held as set out in Schedules I and II.",
        "Profits and losses shall be shared in the ratio set out in Schedule III.")
    if full:
        _other_clauses(c, d)
    out.append(c.html())
    out.append(_signatures(d))
    others = [x for x in d["people"] if not x["designated"]]
    out.append('<hr data-pb="1">' + center(b("SCHEDULE I"), 4) + center(b("DESIGNATED PARTNERS"), 8) +
               _contribution_table(d, _designated(d), "Nominee") + gap() +
               center(b("SCHEDULE II"), 4) + center(b("PARTNERS"), 8) + _contribution_table(d, others, "Share in Profit") + gap() +
               center(b("SCHEDULE III"), 4) + center(b("PROFIT SHARING RATIO"), 8) + _shares_table(d))
    return "".join(out)


def _names(people: List[Dict[str, Any]]) -> str:
    names = [b(v(x["name"])) for x in people] or [v("")]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def words_ordinal(n: int) -> str:
    names = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth")
    return names[n - 1] if 1 <= n <= len(names) else f"{n}th"
