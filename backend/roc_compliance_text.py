"""Fixed wording of the annual compliance papers (ROC Sphere → Pvt Annual Compliance / LLP Annual Compliance).

The Pvt Ltd wording follows the firm's own formats; only names, dates, numbers and figures change. The auditor's
consent and certificate, and every LLP paper, are standard drafts for the professional to check.
Each function returns editable-page HTML. A missing detail shows as a blank line.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional

BLANK = "__________"
LINE = "1.15"


def v(value: Any) -> str:
    """A filled-in detail, or a blank line so the gap is obvious."""
    text = str(value if value is not None else "").strip()
    return html.escape(text, quote=False) if text else BLANK


def b(text: str) -> str:
    return f"<b>{text}</b>"


def p(text: str, align: str = "justify", after: int = 8, keep: bool = False) -> str:
    """keep: stays on the same page as what follows (a heading, or the line that introduces a table)."""
    stay = ";page-break-after:avoid" if keep else ""
    return f'<p style="text-align:{align};margin:0 0 {after}pt;line-height:{LINE}{stay}">{text}</p>'


def center(text: str, after: int = 8, keep: bool = False) -> str:
    return p(text, "center", after, keep)


def left(text: str, after: int = 0, keep: bool = False) -> str:
    return p(text, "left", after, keep)


def together(*parts: str) -> str:
    """One block that is never split over two pages: the closing words, the signatures, the place and date."""
    return '<div style="page-break-inside:avoid">' + "".join(parts) + "</div>"


def gap(lines: int = 1) -> str:
    return '<p style="margin:0"><br></p>' * lines


def rule() -> str:
    return '<hr style="border:0;border-top:1px solid #000;margin:2pt 0 10pt">'


def heading(no: int, text: str) -> str:
    return p(f"<b>{no}&nbsp;&nbsp;&nbsp;<u>{text}:</u></b>", "left", 6, keep=True)


def table(rows: List[List[str]], widths: List[int], head: int = 1, aligns: List[str] | None = None, tall: bool = False) -> str:
    out = ['<table border="1" style="width:100%;border-collapse:collapse;margin:0 0 10pt;border:1px solid #000">']
    for r, row in enumerate(rows):
        if r == 0 and head:
            out.append("<thead>")
        if r == head:
            out.append(("</thead>" if head else "") + "<tbody>")
        out.append("<tr>")
        for i, cell in enumerate(row):
            align = "center" if r < head else (aligns[i] if aligns else "left")
            body = b(cell) if r < head and cell else cell
            extra = gap(2) if tall and r >= head and i == 0 else ""
            out.append(f'<td style="width:{widths[i]}%;border:1px solid #000;padding:2pt 4pt;vertical-align:top">'
                       f'<p style="margin:0;text-align:{align}">{body}</p>{extra}</td>')
        out.append("</tr>")
    out.append(("</tbody>" if len(rows) > head else "</thead>") + "</table>")
    return "".join(out)


def letterhead(d: Dict[str, Any], email_label: str = "EMAIL I’D") -> str:
    lines = [v(d["name"]), f"REG ADD: {v(d['office'])}", f"{d['id_label']}: {v(d['cin'])}", f"{email_label}: {v(d['email'])}"]
    # marked so that the downloaded file prints it at the top of every page of the paper, as the firm's own reports do
    return '<div data-running-head="1">' + center("<b>" + "<br>".join(lines) + "</b>", 0) + rule() + "</div>"


def signer(person: Dict[str, str], title: str, id_label: str) -> List[str]:
    return [b(v(person.get("name"))), b(title), b(f"{id_label}: {v(person.get('din'))}")]


def one_signature(d: Dict[str, Any]) -> str:
    return (gap(4) + left("------------------------------------------") +
            left("<br>".join(signer(d["sign1"], d["title"], d["din_label"]))))


def two_signatures(d: Dict[str, Any], space: int = 4) -> str:
    def cell(person):
        lines = "<br>".join(["_______________________________"] + signer(person, d["title"], d["din_label"]))
        return f'<td style="width:50%;vertical-align:top;border:0"><p style="margin:0;text-align:left">{lines}</p></td>'
    return gap(space) + f'<table style="width:100%;border-collapse:collapse;border:0"><tr>{cell(d["sign1"])}{cell(d["sign2"])}</tr></table>'


def place_date(d: Dict[str, Any]) -> str:
    return gap() + left(b(f"PLACE: {v(d['place'])}<br>Date: {v(d['report_date'])}"))


def auditor_heading(a: Dict[str, Any]) -> str:
    """The auditor as a letter names them: the firm with its registration number, else the person."""
    if a.get("firm"):
        return f"M/s. {v(a['firm'])}<br>Chartered Accountants<br>FRN: {v(a.get('frn'))}"
    return f"{v(a['name'])}<br>{v(a['title'])}"


def auditor_named(a: Dict[str, Any]) -> str:
    if a.get("firm"):
        return f"<b>M/s. {v(a['firm'])}</b>, Chartered Accountants (FRN: {v(a.get('frn'))})"
    return f"{b(v(a['name']) + ' (MEM NO. ' + v(a['mem_no']) + ')')}, Chartered Accountants"


def auditor_address(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    return left(b(f"TO,<br>{auditor_heading(a)}<br>Add: {v(a['address'])}"), 10)


def company_to(d: Dict[str, Any]) -> str:
    return left(b(f"TO,<br>THE BOARD OF DIRECTORS<br>{v(d['name'])}<br>{v(d['office'])}"), 10)


def auditor_signature(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    who = f"{v(a['name'])}<br>{v(a['title'])}<br>MEM NO: {v(a['mem_no'])}"
    if a.get("firm"):
        who = f"{v(a['name'])}<br>{v(a.get('role'))}<br>MEM NO: {v(a['mem_no'])}"
    head = left(b(f"For M/s. {v(a['firm'])}<br>Chartered Accountants<br>FRN: {v(a.get('frn'))}"), 4) if a.get("firm") else ""
    return head + gap(4) + left("------------------------------------------") + left(b(who)) + gap() + left(
        b(f"PLACE: {v(d['place'])}<br>Date: {v(d['consent_date'])}"))


# ── auditor appointment ────────────────────────────────────────────────────────

def consent_request(d: Dict[str, Any]) -> str:
    return (letterhead(d, "Email id") + left(f"Date: {v(d['request_date'])}", 10) + auditor_address(d) +
            p("<b>Sub:</b> Proposal for appointment as Statutory Auditors of the Company.") +
            p("Dear Sir,") +
            p(f"The company is planning to hold <b>Annual General Meeting</b> on <b>{v(d['agm_long'])}</b> and in accordance with "
              "provisions of Section 139 of Companies Act, 2013, we need your consent and certificate under section 141 of "
              "Companies Act, 2013 for your appointment as Statutory Auditor of Company.", after=14) +
            together(left("Thanking You,<br>Yours Faithfully,", 12), left(f"For And on Behalf Of<br>{b(v(d['name']))}"), one_signature(d)))


def auditor_consent(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    firm = bool(a.get("firm"))
    return (left(b(f"{auditor_heading(a)}<br>{v(a['address'])}"), 0) + rule() +
            left(f"Date: {v(d['consent_date'])}", 10) + company_to(d) +
            p("<b>Sub:</b> Consent to act as Statutory Auditor of the Company.") + p("Dear Sir,") +
            p(f"With reference to your letter dated {v(d['request_date'])}, "
              + ("we hereby give our consent for our firm" if firm else "I hereby give my consent") + " to be appointed as Statutory "
              f"Auditor of {b(v(d['name']))} under Section 139(1) of the Companies Act, 2013, to hold office from the conclusion "
              f"of the Annual General Meeting to be held on {v(d['agm_long'])} till the conclusion of the Annual General Meeting "
              f"to be held in the year {v(d['until_year'])}, if so appointed by the members.", after=14) +
            together(left("Thanking You,<br>Yours Faithfully,"), auditor_signature(d)))


def auditor_certificate(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    items = [
        ("The firm is eligible for appointment and is not disqualified" if a.get("firm") else
         "I am eligible for appointment and am not disqualified") +
        " for appointment under the Companies Act, 2013, the Chartered Accountants Act, 1949 and the rules or regulations "
        "made thereunder;",
        "the proposed appointment is as per the term provided under the Act;",
        "the proposed appointment is within the limits laid down by or under the authority of the Act;",
        f"the list of proceedings against {'the firm or any of its partners' if a.get('firm') else 'me'} pending with respect to professional matters of conduct, as disclosed below, is true "
        "and correct.",
    ]
    lis = "".join(f'<li style="text-align:justify;margin:0 0 4pt">{t}</li>' for t in items)
    return (left(b(f"{auditor_heading(a)}<br>{v(a['address'])}"), 0) + rule() +
            left(f"Date: {v(d['consent_date'])}", 10) + company_to(d) +
            center(b("CERTIFICATE"), 2) +
            center("[Pursuant to the second proviso to Section 139(1) of the Companies Act, 2013 and Rule 4(1) of the "
                   "Companies (Audit and Auditors) Rules, 2014]") +
            p(f"With reference to the proposed appointment as Statutory Auditor of {b(v(d['name']))}, "
              f"{'we certify' if a.get('firm') else 'I certify'} that:") +
            f'<ol style="margin:0 0 10pt;padding-left:36pt">{lis}</ol>' +
            together(p(f"Pending proceedings with respect to professional matters of conduct: {v(a.get('proceedings') or 'NIL')}."),
                     auditor_signature(d)))


def resolution(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    return (letterhead(d, "Email id") +
            p(b(f"CERTIFIED TRUE COPY OF RESOLUTION PASSED IN ANNUAL GENERAL MEETING OF THE MEMBERS OF {v(d['name'])} HELD ON "
                f"{v(d['agm_long'])}, AT {v(d['agm_time'])} AT THE REGISTERED OFFICE OF THE COMPANY SITUATED AT {v(d['office'])}"), after=2) +
            rule() +
            p("<b>“RESOLVED THAT</b> pursuant to the provisions of Section 139 and other applicable provisions, if any, of the "
              f"Companies Act, 2013, and the Rules framed there under, as amended from time to time, {auditor_named(a)}, "
              "be and is hereby appointed as Auditor of the Company to hold office from the conclusion of this "
              "Annual General Meeting (AGM) till the conclusion of the AGM of the Company to be held in the year "
              f"{v(d['until_year'])}, at such remuneration as may be agreed upon between the Board of Directors and Statutory Auditor.", after=14) +
            together(left(b(f"CERTIFIED TRUE COPY OF RESOLUTION<br>{v(d['name'])}")), one_signature(d)))


def intimation(d: Dict[str, Any]) -> str:
    a = d["auditor"]
    return (letterhead(d, "Email id") + left(b(v(d["agm_long"])), 10) + auditor_address(d) +
            p("<b>Sub:</b> Intimation of the Appointment as Statutory Auditors of the Company.") + p("Dear Sir,") +
            p("We are pleased to inform you that "
              + (f"your firm i.e., {auditor_named(a)} is appointed" if a.get("firm") else f"you, {auditor_named(a)}, are appointed")
              + " as Statutory Auditors of the Company in Annual General meeting of the Company, held on "
              f"{b(v(d['agm_long']))} for the {b('Financial Year ' + v(d['next_fy']) + ' to ' + v(d['last_fy']))}, on such terms and "
              "conditions and at remuneration as mutually agreed.", after=14) +
            together(left("Thanking You,<br>Yours Faithfully,", 12), left(f"For And On Behalf Of<br>{b(v(d['name']))}"), one_signature(d)))


# ── annual return papers ───────────────────────────────────────────────────────

def auditor_words(d: Dict[str, Any]) -> str:
    """The Statutory Auditor paragraph: an auditor appointed at an earlier AGM is told apart from one the Board chose."""
    a, since = d["auditor"], d.get("auditor_since")
    who = f"M/s. {v(a['name'])}. Chartered Accountants, (M. NO.: {v(a['mem_no'])})"
    firm = str(d["details"].get("firm_name") or "").strip()
    if firm:                                    # the appointment is of the firm, through the partner who signs
        firm = re.sub(r"(?i)^m/s\.?\s*", "", firm)
        who = (f"M/s. {v(firm)}, Chartered Accountants, (FRN: {v(d['details'].get('frn'))}), represented by "
               f"{v(a['name'])} (M. NO.: {v(a['mem_no'])}),")
    agm = _year_of(d)
    if since and not d.get("first_year") and since < agm:
        start = f"{who} were appointed as Auditors of the Company at the Annual General Meeting held in {since}"
        if not d["appointing"]:
            return f"{start} to hold office till the conclusion of the Annual General Meeting to be held in {since + 5}."
        return (f"{start} and hold office till the conclusion of the ensuing Annual General Meeting. The Board recommends their "
                f"re-appointment for a further term of five years, till the conclusion of the Annual General Meeting to be held in {agm + 5}.")
    return (f"At the Board Meeting held on {v(a['bm_date_long'])}, {who} "
            f"were appointed as Auditors of the Company for financial year {v(d['fy'])} who shall hold office till the conclusion of Annual "
            f"General Meeting to be held for the financial year {v(d['fy_long'])}.")


def _year_of(d: Dict[str, Any]) -> int:
    return int(d["until_year"]) - 5 if d.get("until_year") else int(d["year_end"][-4:])


def _when(value: Any) -> Optional[date]:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(value or "").strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


def _board_words(d: Dict[str, Any]) -> str:
    """A company in its first year has first directors, appointed by the incorporation itself."""
    born, people = _when(d["details"].get("date_of_incorporation")), d.get("people") or []
    if d.get("first_year") and born and people and all(_when(x.get("appointed")) == born for x in people):
        names = [v(x["name"]) for x in people]
        who = f"{', '.join(names[:-1])} and {names[-1]} are its first directors" if len(names) > 1 else f"{names[0]} is its first director"
        return f"The Company was incorporated on {born:%d/%m/%Y} and {who}. There has been no change in the constitution of Board since then."
    return "There has been no change in the constitution of Board during the year under review i.e. the structure of the Board remains same."


def _capital_words(d: Dict[str, Any]) -> str:
    """What the balance sheet shows: shares may be issued at any time after the company is formed."""
    def figure(value: Any) -> Optional[float]:
        try:
            return float(str(value or "").replace(",", "").strip())
        except ValueError:
            return None

    row = next((r for r in d.get("statements") or [] if r and str(r[0]).strip().lower() == "share capital"), [])
    now = figure(row[1]) if len(row) > 1 else None
    before = figure(row[2]) if len(row) > 2 else None
    fy = v(d["fy"])
    if d.get("first_year"):
        paid = now or figure(d["details"].get("paid_up_capital"))
        if paid:
            return f"The paid-up share capital of the Company as on {v(d['year_end_long'])} was Rs. {paid:.0f}/-."
    elif now is not None and before is not None and abs(now - before) >= 1:
        moved = "increased" if now > before else "reduced"
        how = " by the issue of further shares" if now > before else ""
        return (f"During the Financial Year {fy}, the paid-up share capital of the Company was {moved} "
                f"from Rs. {before:.0f}/- to Rs. {now:.0f}/-{how}.")
    return f"During the Financial Year {fy}, there was no change in the share capital of the Company."


def report_words(d: Dict[str, Any]) -> Dict[str, Any]:
    """The wording of the Directors' report, so the Board's report extract of AOC-4 says the same thing."""
    f = d["fin"]
    fy, end_mixed, a = v(d["fy"]), v(d["year_end_mixed"]), d["auditor"]
    result = f"incurred loss of Rs. {v(f['pat_abs'])}/-" if d["is_loss"] else f"earned profit of Rs. {v(f['pat_abs'])}/-"
    prev = d.get("prev") or ({} if not d.get("first_year") else None)

    def before(key: str) -> str:
        return "" if prev is None else f" (previous year Rs. {v(prev.get(key, ''))}/-)"

    kind = d["details"].get("company_type")
    s8, public = kind == "section_8", kind == "public"
    return {
        "state": (f"During the year under review, the revenue from operations of the company was Rs. {v(f['revenue'])}/-{before('revenue')}. "
                  f"The total expenses were Rs. {v(f['total_expenses'])}/-{before('total_expenses')}. The company has {result} at the end of the financial year."),
        "business": "During the year under review, there was no change in the nature of business activities of the Company.",
        "dividend": ("The Company, being a company registered under Section 8 of the Companies Act, 2013, is prohibited from declaration or "
                     "payment of any dividend." if s8 else
                     "The Board of Directors of your company, after considering holistically the relevant circumstances, has decided that it "
                     "would be prudent, not to recommend any Dividend for the year under review."),
        "reserves": f"During the year under review the company has {result} and the same has been transferred to the Reserves &amp; Surplus A/c.",
        "fixed": [
            ("Particulars of Loan, Guarantees and Investments under Section 186",
             "The company has not made any loan or given guarantee or provided security or made investment under section 186 of the Companies Act 2013 during the year under review."),
            ("Particulars of Contracts or Arrangements with Related Parties",
             "The particulars of contracts or arrangements with related parties referred to in Section 188(1) of the Companies Act 2013 are given in Form AOC-2, annexed to this report."
             if d["related"]["arms"] or d["related"]["other"] else
             "The Company has not entered into related parties’ transaction as defined under Section 188 of the Companies Act 2013 during the year under review."),
            ("Details Of Fraud Reported By Auditors",
             f"There is no fraud reported by auditors under section (12) of Section 143 of the Companies Act, 2013, for the financial year {fy}."),
            ("Explanation or Comments on Qualifications, Reservations or Adverse Remark Or Disclaimers made by the Auditors and Practicing Company Secretary in their Reports",
             "There were no qualifications, reservations or adverse remarks made by the Auditors in their report. The provision relating to submission of Secretarial Audit Report is not applicable to the Company."),
            ("Material changes and commitment if any affecting the financial position of the company occurred between the end of the financial year to which this financial statement relates and the date of the report",
             "No material changes and commitments affecting the financial position of the Company occurred between the end of the financial year to which this financial statement relates on the date of this report."),
            ("Details of significant &amp; material orders passed by the regulators or courts or tribunal",
             "During the year under review no such significant and material orders passed by the regulators or courts or tribunals impacting the going concern status and company’s operations in future."),
            ("Details of Subsidiary, Joint Venture or Associates", "The Company does not have any Subsidiary, Joint venture or Associate Company."),
            ("Conservation of Energy, Technology, Absorption, Foreign Exchange Earnings and Outgo",
             "The particulars as required under the provisions of Section 134(3) (m) of the Companies Act, 2013 in respect of conservation of energy and technology absorption have not been furnished considering the nature of activities undertaken by the company during the year under review."),
            ("Risk Management Policy",
             ("As the Company being a Section 8 Company, " if s8 else "As the Company being a Public Company, " if public else
              "As the Company being a Private Company, ") + "the element of risk threatening the Company’s existence is very minimal and does not have any Risk management Policy. However regular measures have been taken by the Company depending upon the scale and operations of the Company."),
        ],
        "board_change": _board_words(d),
        "capital": _capital_words(d),
        "independent": "The provisions of Section 149 pertaining to the appointment of Independent Directors does not apply to our Company.",
        "csr": "The Company is not required to constitute a Corporate Social Responsibility Committee as it does not fall within purview of Section 135(1) of the Companies Act, 2013 and hence it is not required to formulate policy on corporate social responsibility.",
        "s178": "The provisions of Section 178(1) relating to constitution of Nomination and Remuneration Committee are not applicable to the Company and hence the Company has not devised any policy relating to appointment of Directors, payment of Managerial remuneration, Directors qualifications, positive attributes, independence of Directors and other related matters as provided under Section 178(3) of the Companies Act, 2013.",
        "deposits": "The company has neither accepted nor renewed any deposits during the year under review.",
        "auditor": auditor_words(d),
        "cost": "The provision of cost audit as per section 148 does not apply to our company.",
        "audit_committee": "The provisions of Section 177 of the Companies Act, 2013 read with Rule 6 and 7 of the Companies (Meetings of the Board and its Powers) Rules, 2013 is not applicable to the Company.",
        "posh": "As per the requirement of the Sexual Harassment of Women at Workplace (Prevention, Prohibition &amp; Redressal) Act, 2013 and rules made there under, Your Company has adopted a Sexual Harassment Policy for women to ensure healthy working environment without fear of prejudice, gender bias and sexual harassment.",
        "comment": "The observations/ qualifications/ reservations/ adverse remarks, if any, of the Statutory Auditors, when read together with the relevant notes to the accounts and accounting policies are self-explanatory and do not call for any further comment",
        "consolidated": f"Company doesn’t have any subsidiaries so there is no need to prepare consolidated financial statement for the F. Y. {fy}.",
        "ifc": "The company has in place adequate internal financial controls with reference to financial statements. During the year, such controls were tested and no reportable material weakness in the design and operations was observed.",
        "ack": "Your directors would like to express their sincere appreciation for the assistance and co-operation received from the banks, Government authorities, customers, vendors and members during the year under review. Your directors also wish to place on record their deep sense of appreciation for the committed services by the Company’s executives, staff and workers.",
        "duties": [
                f"in the preparation of the annual accounts for the financial year ended {end_mixed}, the applicable accounting standards had been followed along with proper explanation relating to material departures;",
                f"the directors had selected such accounting policies and applied them consistently and made judgments and estimates that are reasonable and prudent so as to give a true and fair view of the state of affairs of the Company as at {end_mixed} and of the profit /loss of the Company for that period;",
                "the directors had taken proper and sufficient care for the maintenance of adequate accounting records in accordance with the provisions of the Companies Act 2013 for safeguarding the assets of the company and for preventing and detecting fraud and other irregularities;",
                "the directors had prepared the annual accounts on a going concern basis;",
                "the directors had devised proper systems to ensure compliance with the provisions of all applicable laws and that such systems were adequate and operating effectively."],
        "maternity": "The Company has complied with the provisions of the Maternity Benefit Act, 1961.",
    }


def directors_report(d: Dict[str, Any]) -> str:
    f = d["fin"]
    fy = v(d["fy"])
    end = v(d["year_end_long"])
    end_mixed = v(d["year_end_mixed"])
    loss = d["is_loss"]
    result = f"incurred loss of Rs. {v(f['pat_abs'])}/-" if loss else f"earned profit of Rs. {v(f['pat_abs'])}/-"
    # this year beside last year, always; only a company in its first year has nothing to put beside it
    prev = d.get("prev") or ({} if not d.get("first_year") else None)
    years = [f] + ([prev] if prev is not None else [])
    ends = [end_mixed, v(d["prev_year_end_mixed"])]
    fin_rows = [["Particulars"] + [f"Year ended {ends[i]}" for i in range(len(years))]] + [
        [label] + [v(y.get(key, "")) if key else "" for y in years] for label, key in (
        ("Revenue from Operations", "revenue"), ("Other Income", "other_income"), ("<b>Total Revenue</b>", "total_revenue"),
        ("<b>Total Expenses</b>", "total_expenses"), ("<b>Profit/(Loss) before tax and prior period expense</b>", "pbt_before_prior"),
        ("Prior period expense", "prior_period"), ("<b>Profit/(Loss) before tax &amp; Exceptional Items/Extraordinary items</b>", "pbt_before_exceptional"),
        ("Less: Exceptional Items/Extraordinary items", "exceptional"), ("<b>Profit/(Loss) before tax</b>", "pbt"),
        ("Less: Tax Expense", ""), ("Current Tax", "current_tax"), ("Deferred Tax", "deferred_tax"), ("Tax of earlier years", "earlier_tax"), ("<b>Profit/(Loss) after tax</b>", "pat"))
        if key != "earlier_tax" or any(y.get(key) not in (None, "", "-", "0") for y in years)]
    def before(key: str) -> str:
        return "" if prev is None else f" (previous year Rs. {v(prev.get(key, ''))}/-)"

    w = report_words(d)
    meetings = d["meetings"]
    strength = len(d["people"])
    meet_rows = [["Sr. No.", "Date of Meeting", "Board Strength", "No. of directors present"]] + [
        [f"{i}.", v(m), str(strength), d["meeting_present"][i - 1]] for i, m in enumerate(meetings, 1)]
    att_rows = [["S.N.", "Name of Director", "No. of meeting held", "No. of meeting attended", "% of attendance"]] + [
        [str(i), v(x["name"]), v(d["meeting_count"]), v(x["attended"]), v(x["attendance"])] for i, x in enumerate(d["people"], 1)]
    a = d["auditor"]
    kind = d["details"].get("company_type")
    s8, public = kind == "section_8", kind == "public"
    out = [letterhead(d), center(f"<b><u>DIRECTORS’ REPORT FOR THE FINANCIAL YEAR {fy}</u></b>"),
           left(b(f"To,<br>The Members,<br>{v(d['name'])}"), 8),
           p("Your directors have pleasure in presenting their Annual Report on the business and operations of the company together "
             f"with the Audited Statement of Accounts for the year ended {v(d['year_end_intro'])}."),
           heading(1, "Financial Summary"),
           p(f"The Financial Results of the Company during the Financial Year ended on {end_mixed} are as under:", keep=True),
           left(b("(Amount in Rs.)"), 4, keep=True), table(fin_rows, [56, 22, 22] if len(years) > 1 else [72, 28], aligns=["left"] + ["right"] * len(years)),
           heading(2, "State of Affairs"),
           p(w["state"]),
           heading(3, "Change in Nature of Business"),
           p(w["business"]),
           heading(4, "Dividend"),
           p(w["dividend"]),
           heading(5, "Amounts Transferred to Reserves"),
           p(w["reserves"]),
           heading(6, "Changes in Share Capital, If Any"),
           p(w["capital"]),
           heading(7, "Web link of Annual Return"),
           p("The Company doesn’t have any website. The extract of the Annual Return of the Company is attached with the Board’s Report."),
           heading(8, "Meetings"), left(b("Board Meetings:"), 6, keep=True),
           p(f"During the Financial Year {fy}, {v(d['meeting_count'])} ({v(d['meeting_count_words'])}) meetings of the Board of Directors of the company were held.", keep=True),
           table(meet_rows, [12, 30, 26, 32], aligns=["left", "left", "center", "center"]),
           left("PRESENCE/ATTENDANCE OF DIRECTORS IN THE MEETINGS:", 6, keep=True),
           table(att_rows, [8, 34, 20, 20, 18], aligns=["left", "left", "center", "center", "center"])]
    out += [heading(no, title) + p(body) for no, (title, body) in enumerate(w["fixed"], 9)]
    out += [heading(18, "Details of Directors and Key Managerial Personnel"),
            left("<b>(A) Details of Directors and Key Managerial Personnel</b>", keep=True),
            p(w["board_change"]),
            left("<b>(B) Declaration by Independent Director</b>", keep=True),
            p(w["independent"]),
            heading(19, "Corporate Social Responsibility (CSR) Policy"),
            p(w["csr"]),
            heading(20, "Company’s Policy Relating to Directors Appointment, Payment of Remuneration and Discharge of their Duties"),
            p(w["s178"]),
            heading(21, "Directors Responsibility Statement"),
            p("In accordance with the provisions of Section 134(5) of the Companies Act 2013, your directors confirm that:", keep=True),
            '<ol style="list-style-type:lower-alpha;margin:0 0 10pt;padding-left:36pt">' + "".join(f'<li style="text-align:justify">{t}</li>' for t in w["duties"]) + "</ol>",
            heading(22, "Deposits"), p(w["deposits"]),
            heading(23, "Statutory Auditor"),
            p(w["auditor"]),
            heading(24, "Cost Record"), p(w["cost"]),
            heading(25, "Disclosure of Composition of Audit Committee and providing Vigil Mechanism"),
            p(w["audit_committee"]),
            heading(26, "Prevention of Sexual Harassment of women at workplace"),
            p(w["posh"]),
            # Rule 8(5)(x), as substituted from 14 July 2025: the three counts are stated
            table([["Sexual harassment complaints in the year", "Number"],
                   ["Received", v(d["posh"][0])], ["Disposed of", v(d["posh"][1])], ["Pending for more than ninety days", v(d["posh"][2])]],
                  [72, 28], aligns=["left", "right"]),
            p(w["maternity"]) if d["maternity"] else "",
            heading(27, "Board’s Comment on The Auditors’ Report"),
            p(w["comment"]),
            heading(28, "Consolidated Financial Statements"),
            p(w["consolidated"]),
            heading(29, "Internal Financial Control"),
            p(w["ifc"]),
            together(heading(30, "Acknowledgment"),
                     p(w["ack"]),
                     left(f"For and on behalf of the Board of Directors<br>{b(v(d['name']))}"), two_signatures(d), place_date(d))]
    return "".join(out)


def list_directors(d: Dict[str, Any]) -> str:
    rows = [["SR. NO.", "DIN", "NAME OF DIRECTORS", "BEGIN DATE"]] + [
        [f"{i}.", v(x["din"]), v(x["name"]), v(x["appointed"])] for i, x in enumerate(d["people"], 1)]
    return (letterhead(d) + gap() + center(f"<b><u>LIST OF DIRECTORS AS ON {v(d['year_end'])}</u></b>", 14) +
            table(rows, [10, 17, 52, 21]) + together(gap(), left(f"For and on behalf of the Board of Directors<br>{b(v(d['name']))}"),
                                                     two_signatures(d), place_date(d)))


def list_shareholders(d: Dict[str, Any]) -> str:
    rows = [["Sr. No.", "Name &amp; Address of Shareholders", "Folio No.", "Type of Shares", "No of Shares", "Amount per Share (In Rs.)", "Total Amount"]]
    rows += [[f"{i}.", f"{v(m['name'])}<br>R/O- {v(m['address'])}", v(m["folio"]), "EQUITY", v(m["shares"]), v(d["face_value"]), v(m["amount"])]
             for i, m in enumerate(d["members"], 1)]
    rows.append(["", "<b>TOTAL</b>", "", "", b(v(d["total_shares"])), "", b(v(d["total_amount"]))])
    return (letterhead(d) + center(f"<b>LIST OF SHAREHOLDERS AS ON {v(d['year_end'])}</b>") +
            table(rows, [7, 31, 10, 13, 11, 14, 14], aligns=["left", "left", "center", "center", "center", "center", "center"]) +
            together(left(f"For and on behalf of the Board of Directors<br>{b(v(d['name']))}"), two_signatures(d), place_date(d)))


def s8_declaration(d: Dict[str, Any]) -> str:
    """Filed with MGT-7 for a Section 8 company, signed by the practising professional. The Date and UDIN are left
    for that person to fill on signing."""
    c = d["certifier"]
    signing = "<br>".join(["Signature: ___________________", b(v(c["name"]).upper()), b(v(c["title"]).upper()),
                           b(f"CP No.: {v(c['cp_no'])}"), b(f"Membership No.: {v(c['mem_no'])}"), b("UDIN:")])
    cell = lambda text, width: (f'<td style="width:{width}%;vertical-align:top;border:0">'
                                f'<p style="margin:0;text-align:left;line-height:{LINE}">{text}</p></td>')
    return (gap(2) + center(b("<u>DECLARATION</u>"), 24, keep=True) +
            p(f"I, hereby declare that {b(v(d['name']))} ({v(d['cin'])}), being a company incorporated under Section 8 of the "
              "Companies Act, 2013, has a turnover below the threshold limit as prescribed under the Companies Act, 2013 for the "
              f"financial year {v(d['fy'])}.", after=14) +
            p("However, it is further declared that as per the provisions of the Companies Act, 2013 and the rules made "
              "thereunder, every company including a Section 8 Company is mandatorily required to file its Annual Return in Form "
              "MGT-7, irrespective of its turnover or profit.", after=14) +
            p("Accordingly, Form MGT-7 is being filed by the company for the relevant financial year in compliance with the "
              "statutory requirements of the Companies Act, 2013.", after=14) +
            together(p("This declaration is made true and correct to the best of my knowledge and belief and is issued for record and "
                       "compliance purposes.", after=14), gap(4),
                     '<table style="width:100%;border-collapse:collapse;border:0"><tr>' +
                     cell(b(f"Place: {v(d['place'])}<br>Date:"), 55) + cell(signing, 45) + "</tr></table>"))


def _attendance_table(names: List[str], who: str = "NAME OF MEMBERS") -> str:
    rows = [["SR NO", who, "SIGNATURE"]] + [[f"{i}.", v(n), ""] for i, n in enumerate(names, 1)]
    return table(rows, [14, 56, 30], aligns=["center", "left", "left"], tall=True)


def agm_notice(d: Dict[str, Any]) -> str:
    return (letterhead(d) + center(b("SHORTER NOTICE OF ANNUAL GENERAL MEETING"), 12) +
            p(f"NOTICE is hereby given that the Annual General Meeting (AGM) of {v(d['name'])} will be held on {v(d['agm_day'])} at "
              f"{v(d['agm_time'])} at {v(d['office'])} to transact the following business:") +
            left(b("ORDINARY BUSINESS"), 6) +
            '<ol style="margin:0 0 10pt;padding-left:36pt">' +
            f"<li style=\"text-align:justify\">To receive, consider and adopt the Audited Financial Statements of the Company for the financial "
            f"year ended {v(d['year_end_mixed'])}, together with the Reports of the Board of Directors and Auditors thereon.</li>"
            + ("<li style=\"text-align:justify\">To appoint Statutory Auditors of the Company and to fix their remuneration.</li>"
             if d["appointing"] else "") + "</ol>" +
            left(b("NOTES:"), 6) +
            p("This AGM is being convened at a shorter notice than prescribed under Section 101(1) of the Companies Act, 2013, with "
              "the consent of the requisite majority of Members entitled to vote at the Meeting.") +
            p("A Member entitled to attend and vote at the AGM is entitled to appoint a Proxy to attend and vote on his/her behalf. "
              + ("A proxy for a member of a Section 8 company must also be a member." if d["details"].get("company_type") == "section_8"
                 else "A Proxy need not be a Member of the Company.")) +
            p(f"The Audited Financial Statements, Auditor’s Report, and Board’s Report were approved and signed by the Board of "
              f"Directors on {v(d['report_date'])}.") +
            together(p("Members are requested to bring their attendance slip duly filled in at the meeting."), gap(),
                     left(f"By Order of the Board<br>For {b(v(d['name']))}"), one_signature(d), place_date(d)))


def agm_attendance(d: Dict[str, Any]) -> str:
    return (letterhead(d) + center(b("ANNUAL GENERAL MEETING"), 12) + center(b("ATTENDANCE SHEET"), 12) +
            p(b(f"ATTENDANCE SHEET OF THE ANNUAL GENERAL MEETING OF MEMBERS OF M/S {v(d['name'])} HELD ON {v(d['agm_day'])} AT THE "
                "REGISTERED OFFICE OF COMPANY."), after=2) + rule() + gap() + _attendance_table([m["name"] for m in d["members"]]))


def bm_attendance(d: Dict[str, Any], meeting_day: str, number: int = 1) -> str:
    return (letterhead(d) + gap() + center(b("BOARD MEETING"), 12) + center(b("ATTENDANCE SHEET"), 12) +
            p(b(f"ATTENDANCE SHEET OF THE MEETING OF BOARD OF DIRECTORS OF M/S {v(d['name'])} HELD ON {v(meeting_day)} AT THE "
                "REGISTERED OFFICE OF COMPANY."), after=2) + rule() +
            # Secretarial Standard 1: the register shows the meeting's number, date, time and place
            left(b(f"MEETING NO.: {number:02d}/{v(d['fy'])}<br>TIME: {v(d['meeting_time'])}<br>PLACE: REGISTERED OFFICE OF THE COMPANY"), 10) +
            _attendance_table([x["name"] for x in d["people"]], "NAME OF DIRECTORS"))


# ── director disclosures ───────────────────────────────────────────────────────

def mbp1(d: Dict[str, Any], person: Dict[str, Any]) -> str:
    """Form MBP-1, section 184(1) read with rule 9(1)."""
    rows = [["Sl. No.", "Names of the Companies / bodies corporate / firms / association of individuals",
             "Nature of interest or concern / Change in interest or concern", "Shareholding",
             "Date on which interest or concern arose / changed"]]
    rows += [[f"{i}.", v(x["name"]) + (f"<br>{v(x['cin'])}" if x["cin"] else ""), v(x["nature"]), v(x["shareholding"]), v(x["since"])]
             for i, x in enumerate(person["interests"], 1)] or [["", "NIL", "NIL", "NIL", "NIL"]]
    return (center(b("FORM MBP - 1"), 4) + center(b("Notice of interest by director"), 4) +
            center("[Pursuant to section 184 (1) and rule 9(1)]", 14) +
            left(f"To,<br>The Board of Directors<br>{b(v(d['name']))}<br>{v(d['office'])}", 10) + left("Dear Sir(s),", 8) +
            p(f"I, {b(v(person['name']))}, son/daughter/spouse of {b(v(person['relative']))}, resident of {b(v(person['address']))}, "
              "being a director in the company hereby give notice of my interest or concern in the following company or companies, "
              "bodies corporate, firms or other association of individuals:-") +
            table(rows, [7, 32, 25, 18, 18], aligns=["left", "left", "left", "center", "center"]) +
            together(gap(3), left("------------------------------------------"),
                     left("<br>".join([b(v(person["name"])), b(d["title"]), b(f"{d['din_label']}: {v(person['din'])}")])), gap(),
                     left(b(f"PLACE: {v(d['disclosure_place'])}<br>Date: {v(d['disclosure_date'])}"))))


def interest_list(d: Dict[str, Any], person: Dict[str, Any]) -> str:
    rows = [["Sr. No.", "CIN/LLPIN", "Name of Company/LLP"]]
    rows += [[f"{i}.", v(x["cin"] or "-"), v(x["name"])] for i, x in enumerate(person["interests"], 1)] or [["", "NIL", "NIL"]]
    return (center(b(v(d["name"])), 4) + center(b("Detail of LLP(s) and/or Company(s) in which Director is interested"), 14) +
            left(b(f"Name: {v(person['name'])}<br>Designation: Director<br>{d['din_label']}: {v(person['din'])}"), 10) +
            table(rows, [10, 30, 60]) +
            together(gap(3), left("------------------------------------------"), left(b(v(person["name"]))),
                     left(b(f"DATE: {v(d['disclosure_date'])}<br>PLACE: {v(d['disclosure_place'])}"))))


# ── LLP (standard drafts) ──────────────────────────────────────────────────────

def llp_resolution(d: Dict[str, Any]) -> str:
    end = v(d["year_end_long"])
    return (letterhead(d) +
            p(b(f"CERTIFIED TRUE COPY OF RESOLUTION PASSED AT THE MEETING OF THE DESIGNATED PARTNERS OF {v(d['name'])} HELD ON "
                f"{v(d['meeting_long'])} AT THE REGISTERED OFFICE OF THE LLP"), after=2) + rule() +
            p(f"<b>“RESOLVED THAT</b> the Statement of Account and Solvency of the LLP for the financial year {v(d['fy'])}, ending on {end}, "
              "as placed before the meeting, be and is hereby approved, pursuant to Section 34 of the Limited Liability Partnership Act, 2008 "
              "and the rules made thereunder.") +
            p(f"<b>RESOLVED FURTHER THAT</b> {b(v(d['sign1']['name']))} and {b(v(d['sign2']['name']))}, Designated Partners, be and are hereby "
              "authorised to sign the said statement and to file Form 8 and Form 11 with the Registrar of Companies, and to do all acts "
              "necessary for this purpose.”", after=14) +
            together(left(b(f"CERTIFIED TRUE COPY<br>For {v(d['name'])}")), two_signatures(d), place_date(d)))


def llp_solvency(d: Dict[str, Any]) -> str:
    return (letterhead(d) + center(b("STATEMENT OF SOLVENCY"), 2) +
            center("[Declaration of the Designated Partners under Section 34 of the Limited Liability Partnership Act, 2008]") +
            p(f"We, the Designated Partners of {b(v(d['name']))}, declare that in our opinion the LLP is able to pay its debts in full as "
              f"they become due in the normal course of business, as at {v(d['year_end_long'])}.") +
            together(p("We further declare that we are responsible for maintaining proper books of account, for safeguarding the assets of the "
                       "LLP and for preventing and detecting fraud and other irregularities, and that the Statement of Account has been prepared "
                       "from those books."), two_signatures(d), place_date(d)))


def llp_partners(d: Dict[str, Any]) -> str:
    rows = [["SR. NO.", "DPIN / DIN", "NAME OF PARTNER", "DATE OF JOINING", "CONTRIBUTION (Rs.)"]] + [
        [f"{i}.", v(x["din"]), v(x["name"]), v(x["appointed"]), v(x.get("contribution"))] for i, x in enumerate(d["people"], 1)]
    rows.append(["", "", "<b>TOTAL</b>", "", b(v(d["total_contribution"]))])
    return (letterhead(d) + center(f"<b><u>LIST OF PARTNERS AND CONTRIBUTION AS ON {v(d['year_end'])}</u></b>", 14) +
            table(rows, [8, 15, 37, 16, 24]) + together(gap(), left(f"For and on behalf of<br>{b(v(d['name']))}"), two_signatures(d), place_date(d)))


def llp_attendance(d: Dict[str, Any]) -> str:
    return (letterhead(d) + center(b("MEETING OF DESIGNATED PARTNERS"), 12) + center(b("ATTENDANCE SHEET"), 12) +
            p(b(f"ATTENDANCE SHEET OF THE MEETING OF DESIGNATED PARTNERS OF {v(d['name'])} HELD ON {v(d['meeting_day'])} AT THE "
                "REGISTERED OFFICE OF THE LLP."), after=2) + gap(2) + _attendance_table([x["name"] for x in d["people"]]))


# ── Form AOC-2 ────────────────────────────────────────────────────────────────

def _particulars(rows: List[List[str]], nil: bool = False) -> str:
    # with nothing to report, a wide middle column keeps each particular on one line and the form on one page
    return table([["SL. No.", "Particulars", "Details"]] + [[f"{chr(96 + n)})", label, value] for n, (label, value) in enumerate(rows, 1)],
                 [11, 74, 15] if nil else [10, 45, 45], aligns=["center", "left", "left"])


def aoc2(d: Dict[str, Any]) -> str:
    """Section 134(3)(h) and rule 8(2) of the Companies (Accounts) Rules, 2014. One table for each related party."""
    def cell(party, key):
        deals = party["deals"] if party else []
        if not party:
            return "-NIL-"
        values = [v(x[key]) for x in deals]
        if len(set(values)) == 1 and key not in ("nature", "amount"):
            return values[0]
        return "<br>".join(f"{n}. {x}" for n, x in enumerate(values, 1)) if len(values) > 1 else values[0]

    def who(party):
        return f"{v(party['party'])}<br>{v(party['relation'])}" if party else "-NIL-"

    out = [center(b("FORM NO. AOC-2"), 4),
           center("(Pursuant to clause (h) of sub-section (3) of section 134 of the Act and Rule 8(2) of the Companies (Accounts) Rules, 2014)", 8),
           p("Form for disclosure of particulars of contracts/arrangements entered into by the company with related parties referred to in "
             "sub-section (1) of section 188 of the Companies Act, 2013 including certain arm’s length transactions under third proviso thereto."),
           left(b("1. Details of contracts or arrangements or transactions not at arm’s length basis"), 6, keep=True)]
    for party in d["related"]["other"] or [None]:
        out.append(_particulars([
            ["Name(s) of the related party and nature of relationship", who(party)],
            ["Nature of contracts/arrangements/transactions", cell(party, "nature")],
            ["Duration of the contracts/arrangements/transactions", cell(party, "duration")],
            ["Salient terms of the contracts or arrangements or transactions including the value, if any", cell(party, "amount")],
            ["Justification for entering into such contracts or arrangements or transactions", cell(party, "justification")],
            ["Date(s) of approval by the Board", cell(party, "approval")],
            ["Amount paid as advances, if any", cell(party, "advance")],
            ["Date on which the special resolution was passed in general meeting as required under first proviso to section 188",
             cell(party, "special")]], nil=not party))
    out.append(left(b("2. Details of material contracts or arrangements or transactions at arm’s length basis"), 6, keep=True))
    for party in d["related"]["arms"] or [None]:
        out.append(_particulars([
            ["Name(s) of the related party and nature of relationship", who(party)],
            ["Nature of contracts/arrangements/transactions", cell(party, "nature")],
            ["Duration of the contracts/arrangements/transactions", cell(party, "duration")],
            ["Salient terms of the contracts or arrangements or transactions including the value, if any", cell(party, "amount")],
            ["Date(s) of approval by the Board, if any", cell(party, "approval")],
            ["Amount paid as advances, if any", cell(party, "advance")]], nil=not party))
    out.append(together(left(f"For and on behalf of the Board of Directors<br>{b(v(d['name']))}"), two_signatures(d, 2), place_date(d)))
    return "".join(out)


# ── data sheets: what to type into the MCA form ───────────────────────────────

def _sheet(d: Dict[str, Any], title: str, rows: List[List[str]]) -> str:
    return (letterhead(d) + gap() + center(f"<b><u>{title}</u></b>", 14) +
            table([["PARTICULARS", "DETAILS"]] + [[label, v(value)] for label, value in rows], [38, 62]))


def adt1_sheet(d: Dict[str, Any]) -> str:
    x, a = d["details"], d["auditor"]
    return _sheet(d, "FORM ADT-1 — DATA SHEET", [
        ["CIN", d["cin"]], ["Company", d["name"]], ["Email", d["email"]], ["Auditor", a["name"]],
        ["Firm", x.get("firm_name")], ["Firm registration no.", x.get("frn")], ["Membership no.", a["mem_no"]],
        ["Auditor's PAN", ""], ["Auditor's address", a["address"]], ["Date of AGM", d["agm_day"]],
        ["Term", f"FY {d['next_fy']} to {d['last_fy']}" if d["next_fy"] else ""], ["Previous auditor", ""]])


def aoc4_sheet(d: Dict[str, Any]) -> str:
    x = d["details"]
    head = _sheet(d, f"FORM AOC-4 — DATA SHEET FOR FY {d['fy']}", [
        ["Date of AGM", d["agm_day"]], ["Auditor", d["auditor"]["name"]], ["Firm registration no.", x.get("frn")],
        ["Membership no.", d["auditor"]["mem_no"]], ["UDIN", x.get("udin")],
        ["Audit report signed on", x.get("signed_on")], ["Opinion", x.get("opinion")],
        ["Authorised capital (Rs.)", x.get("authorized_capital")], ["Paid-up capital (Rs.)", x.get("paid_up_capital")]])
    if not d["statements"]:
        return head
    rows = [["ITEM", "THIS YEAR", "PREVIOUS YEAR"]] + [[v(c) for c in (row + ["", "", ""])[:3]] for row in d["statements"]]
    return head + gap() + left(f"Amounts in {v(x.get('unit_name'))}.", 6) + table(rows, [52, 24, 24])


def return_sheet(d: Dict[str, Any]) -> str:
    return _sheet(d, f"ANNUAL RETURN ({d['details'].get('form') or 'MGT-7 / MGT-7A'}) — DATA SHEET FOR FY {d['fy']}", [
        ["CIN", d["cin"]], ["Company", d["name"]], ["Registered office", d["office"]], ["Email", d["email"]],
        ["Date of AGM", d["agm_day"]], ["Number of members", str(len(d["members"])) if d["members"] else ""],
        ["Total shares", d["total_shares"]], ["Paid-up capital (Rs.)", d["details"].get("paid_up_capital")],
        ["Number of directors", str(len(d["people"])) if d["people"] else ""],
        ["Number of board meetings", d["meeting_count"]],
        ["Board meetings held on", ", ".join(x for x in d["meetings"] if x)],
        ["Directors' attendance", ", ".join(f"{x['name']}: {x['attended']} of {d['meeting_count']}" for x in d["people"]) if d["meeting_count"] else ""]])
