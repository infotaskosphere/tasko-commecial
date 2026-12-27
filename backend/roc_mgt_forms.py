"""The drafts of Form ADT-1 (appointment of auditor), Form MGT-7A (abridged annual return) and Form MGT-7 (annual return).

Every question follows the MCA web form, without the emblem, marked DRAFT. What the papers and the person's own
entries say is black; what the app worked out or assumed is red, to be checked before filing; what nothing says is a
blank line. The boxes no paper answers are typed beside the preview (`aoc` in the request).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from backend.roc_aoc4_forms import (_Accounts, _ask, _day, _fig, _head, _net_worth, _num, _part, _slash, _typed, ans, red)
from backend.roc_compliance_text import BLANK, b, p, table, together, v

FORMS = ("adt1_form", "mgt7a_form", "mgt7_form", "mgt8_form")


def _yes(value: bool, sure: bool = False) -> str:
    return ans("Yes" if value else "No", sure)


def _pin(address: str) -> str:
    found = re.search(r"(?<!\d)([1-9]\d{2}\s?\d{3})(?!\d)", address or "")
    return found[1].replace(" ", "") if found else ""


def _caption(title: str) -> str:
    return p(title, "left", 3, keep=True)


def _agm_year(d: Dict[str, Any]) -> int:
    """The year in which the meeting that appoints is held: its accounting years run from that April."""
    agm = _day(d["agm"])
    if agm:
        return agm.year if agm.month >= 4 else agm.year - 1
    return int(d["year_end"][-4:])


def _rotates(d: Dict[str, Any]) -> str:
    """Rule 5: auditors rotate in public companies from Rs. 10 crore of paid-up capital and private ones from Rs. 50 crore."""
    details = d["details"]
    paid = _num(details.get("paid_up_capital")) or 0
    limit = 100_000_000 if details.get("company_type") == "public" else 500_000_000
    return "Yes" if paid >= limit and details.get("company_type") != "section_8" else "No"


# ── Form ADT-1 ─────────────────────────────────────────────────────────────────

def adt1_form(d: Dict[str, Any]) -> str:
    details, auditor = d["details"], d["auditor"]
    firm, frn = details.get("firm_name", ""), details.get("frn", "")
    address = auditor.get("address", "")
    agm = d["agm"]
    first = _agm_year(d)
    category = d["aoc"].get("auditor_category") or ("Auditor's firm" if firm or frn else "Individual")
    is_firm = "firm" in category.lower()
    nature = d["aoc"].get("appointment_nature", "")
    try:
        past = min(10, max(0, int(d["aoc"].get("previous_years") or 0)))
    except ValueError:
        past = 0
    since = d.get("auditor_since")
    if not d["aoc"].get("previous_years") and since and since < first and not d.get("first_year"):
        past = min(10, first - since)                 # the present auditor, appointed again
    nature_cell = ans(nature) if nature else red("Re-appointment of Auditors in AGM" if past else "Appointment of Auditors in AGM")
    signer = d["sign1"]

    def of_firm(value: str) -> str:
        return value if is_firm else "NA"

    out = [
        _head(d, "Form ADT-1", "FORM NO. ADT-1<br>Notice to the Registrar by company for appointment of auditor",
              "[Pursuant to section 139 of the Companies Act, 2013 and Rule 4(2) of the Companies (Audit and Auditors) Rules, 2014]"),
        _part("Company Information"),
        _ask([("1. Corporate Identity Number (CIN)", ans(d["cin"])), ("2 (a) Name of the company", ans(d["name"])),
              ("(b) Address of the registered office of the company", ans(d["office"])), ("(c) Email ID of the company", ans(d["email"]))]),
        _part("Appointment and Auditor Details"),
        _ask([("3 (a) Whether company is falling under any class of companies as per section 139(2)", _typed(d, "class_139_2", _rotates(d))),
              ("(b) Nature of appointment", nature_cell),
              ("(c) Whether auditor(s) has been appointed in the annual general meeting (AGM)", _yes(True, bool(agm))),
              ("(d) If yes, date of AGM (DD/MM/YYYY)", ans(agm)),
              ("4 (a) Date of appointment (DD/MM/YYYY)", ans(agm)),
              ("(b) Whether joint auditors have been appointed", _typed(d, "joint_auditors", "No")),
              ("(c) Number of auditor(s) appointed", _typed(d, "auditor_count", "1")),
              ("(d) Category of Auditor", ans(category, bool(d["aoc"].get("auditor_category")))),
              ("(e) Firm Registration Number", of_firm(ans(frn))),
              ("(f) Name of the Auditor's Firm", of_firm(ans(firm))),
              ("(f)(i) Income Tax PAN of auditor's firm", of_firm(_typed(d, "auditor_pan"))),
              ("(f)(ii) Address of the auditor's firm", of_firm(ans(address, False) if address else BLANK)),
              ("(g) Membership Number of Auditor signing the balance sheet of the company", ans(auditor.get("mem_no"))),
              ("(h) Name of the Auditor", ans(auditor.get("name"))),
              ("(h)(i) Income Tax PAN of auditor", _typed(d, "auditor_pan"))]),
        _caption("(h)(ii) Address of the auditor"),
        _ask([("Address Line 1", ans(address)), ("Address Line 2", _typed(d, "auditor_address2", "-", True)),
              ("Country", ans("India", False)), ("Pin Code", ans(_pin(address))), ("Area / Locality", _typed(d, "auditor_area")),
              ("City", _typed(d, "auditor_city")), ("District", _typed(d, "auditor_district")),
              ("State / UT", _typed(d, "auditor_state")), ("Email ID", _typed(d, "auditor_email"))]),
        _ask([("(i) Period of account for which appointed: From (DD/MM/YYYY)", ans(f"01/04/{first}", bool(agm))),
              ("To (DD/MM/YYYY)", ans(f"31/03/{first + 5}", bool(agm))),
              ("(j) Number of financial year(s) to which appointment relates", ans("5", False)),
              ("(k) Whether the appointment of auditor is within the limits of twenty companies (section 141(3)(g))",
               _typed(d, "within_20", "Yes")),
              ("(l) Has the auditor or the firm previously conducted audit of this company (Rule 6)",
               ans("Yes") if past else _typed(d, "audited_before", "No")),
              ("(m)-(n) Number of financial year(s) of the previous tenure", ans(str(past)) if past else "NA")]),
    ]
    if past:
        rows = [["(o) S. no.", "(p) Firm Registration Number", "(q) Membership Number", "(r) FY Start Date", "(s) FY End Date"]]
        for i in range(past):
            year = first - past + i
            rows.append([str(i + 1), of_firm(red(v(frn))) if frn else red("NA"), red(v(auditor.get("mem_no"))),
                         red(f"01/04/{year}"), red(f"31/03/{year + 1}")])
        out.append(table(rows, [10, 24, 22, 22, 22]))
    out += [
        _ask([("5. Whether the recommendation of the Audit Committee u/s 177 has been considered by the Board", _typed(d, "audit_committee", "Not Applicable")),
              ("6. SRN of INC-28 for order of the Tribunal", "NA"),
              ("7 (a) Auditor appointed due to casual vacancy due to", "NA"), ("(b) SRN of relevant form", "NA"),
              ("(c) Date of casual vacancy", "NA"), ("(d) Registration number of the firm who vacated the office", "NA"),
              ("(e) Membership number of the auditor", "NA"), ("(f) Reasons of the casual vacancy", "NA")]),
        _part("Attachments"),
        _ask([("(a) Copy of the intimation sent by company", "Intimation to auditor (signed)"),
              ("(b) Copy of written consent given by auditor", "Auditor's consent and certificate (signed)"),
              ("(c) Copy of resignation letter", "NA"), ("(d) Copy of Central Government Order", "NA"),
              ("(e) Optional attachment(s)", _typed(d, "adt_optional", "AGM resolution", True))]),
        together(_part("Declaration"),
                 p(f"I am authorised by the Board of Directors of the Company vide resolution number {_typed(d, 'resolution_no')} dated "
                   f"{_typed(d, 'resolution_date', agm)} to sign this form and declare that all the requirements of the Companies Act, "
                   "2013 and the rules made thereunder in respect of the subject matter of this form and matters incidental thereto "
                   "have been complied with. I also declare that all the information given herein above is true, correct and complete "
                   "including the attachments to this form and nothing material has been suppressed."),
                 _ask([("To be digitally signed by", ans(signer.get("name"))),
                       ("Designation", ans("Director" if signer.get("name") else "")),
                       ("Director identification number (DIN)", ans(signer.get("din")))])),
    ]
    return "".join(out)


# ── Form MGT-7A ────────────────────────────────────────────────────────────────

def _grid(head: List[str], rows: List[List[str]], widths: List[int]) -> str:
    return table([head] + rows, widths, aligns=["left"] + ["center"] * (len(head) - 1))


def _count(value: Optional[float], sure: bool = True) -> str:
    return BLANK if value is None else ans(_fig(value), sure)


def _capital(d: Dict[str, Any], acc: _Accounts) -> Dict[str, Any]:
    """Shares and rupees of the equity capital, at the end and the beginning of the year."""
    face = _num(d["face_value"]) or None
    authorised = _num(d["details"].get("authorized_capital"))
    paid = _num(d["details"].get("paid_up_capital"))
    members = sum(m["_n"] for m in d["members"]) or None
    if paid is None:
        paid = acc.balance("share_capital", 0)
    shares = members if members is not None else (paid / face if paid is not None and face else None)
    if paid is None and shares is not None and face:
        paid = shares * face
    agrees = members is not None and face is not None and paid is not None and abs(members * face - paid) < 0.5
    before = acc.balance("share_capital", 1)
    return {"face": face, "authorised": authorised, "auth_shares": authorised / face if authorised is not None and face else None,
            "paid": paid, "shares": shares, "agrees": agrees, "before": before,
            "before_shares": before / face if before is not None and face else None}


def _break_up(c: Dict[str, Any], full: bool = False) -> str:
    """`full` is Form MGT-7, which also asks about public issues and GDRs; MGT-7A does not, so it numbers differently."""
    rise = c["paid"] - c["before"] if c["paid"] is not None and c["before"] is not None else None
    same = rise is not None and abs(rise) < 0.5
    face = c["face"]

    def line(label: str, amount: Optional[float], sure: bool) -> List[str]:
        shares = amount / face if amount is not None and face else None
        return [label, _count(shares, sure), _count(amount, sure), _count(amount, sure), ""]

    rows = [["<b>(i) Equity shares</b>", "", "", "", ""],
            line("<b>At the beginning of the year</b>", c["before"], True),
            line("<b>Increase during the year</b>", max(rise, 0) if rise is not None else None, same)]
    ways = ["Rights issue", "Bonus issue", "Private placement / preferential allotment", "ESOPs", "Sweat equity shares allotted",
            "Conversion of preference shares", "Conversion of debentures", "Others"]
    if full:
        ways = ["Public issues"] + ways[:-1] + ["GDRs/ADRs", "Others"]
    numbers = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
    rows += [line(f"{numbers[n]} {x}", 0.0 if same else None, True) for n, x in enumerate(ways)]
    rows.append(line("<b>Decrease during the year</b>", max(-rise, 0) if rise is not None else None, same))
    rows += [line(x, 0.0 if same else None, True) for x in
             ("i Buy-back of shares", "ii Shares forfeited", "iii Reduction of share capital", "iv Others")]
    rows.append(line("<b>At the end of the year</b>", c["paid"], c["agrees"]))
    rows.append(["<b>(ii) Preference shares</b>", "", "", "", ""])
    rows += [[x, red("0"), red("0"), red("0"), red("0")] for x in (
        "At the beginning of the year", "Increase during the year", "i Issues of shares", "ii Re-issue of forfeited shares", "iii Others",
        "Decrease during the year", "i Redemption of shares", "ii Shares forfeited", "iii Reduction of share capital", "iv Others",
        "At the end of the year")]
    return _grid(["Particulars", "Number of shares", "Total nominal amount", "Total paid-up amount", "Total premium"], rows,
                 [39, 16, 15, 15, 15])


HOLDERS = ("1 Individual / Hindu Undivided Family: (i) Indian", "(ii) Non-resident Indian (NRI)", "(iii) Foreign national (other than NRI)",
           "2 Government: (i) Central Government", "(ii) State Government", "(iii) Government companies", "3 Insurance companies",
           "4 Banks", "5 Financial institutions", "6 Foreign institutional investors", "7 Mutual funds", "8 Venture capital",
           "9 Body corporate (not mentioned above)", "10 Others")
_BODY = re.compile(r"\b(PRIVATE|PVT|LIMITED|LTD|LLP|TRUST|SOCIETY|INC)\b")


def _public(d: Dict[str, Any]) -> set:
    """The shareholders typed as not being promoters."""
    return {" ".join(x.split()).upper() for x in re.split(r"[,;\n]", d["aoc"].get("public_holders", "")) if x.strip()}


def _sides(d: Dict[str, Any]) -> Dict[bool, List[Dict[str, Any]]]:
    """True: promoters. False: everyone else."""
    others = _public(d)
    return {True: [m for m in d["members"] if m["name"] not in others], False: [m for m in d["members"] if m["name"] in others]}


def _pattern(d: Dict[str, Any], promoters: bool) -> str:
    """All shareholders are taken as promoters unless typed otherwise; marked red to be checked."""
    total = sum(m["_n"] for m in d["members"])
    mine_list = _sides(d)[promoters]
    held = {0: 0.0, 12: 0.0}
    for m in mine_list:
        held[12 if _BODY.search(m["name"]) else 0] += m["_n"]
    rows = []
    for i, label in enumerate(HOLDERS):
        n = held.get(i, 0.0)
        share = f"{n * 100 / total:.2f}" if total else "0.00"
        rows.append([label, red(_fig(n)) if d["members"] else BLANK, red(share) if d["members"] else BLANK, red("0"), red("0.00")])
    mine = sum(held.values())
    rows.append(["<b>Total</b>", red(_fig(mine)) if d["members"] else BLANK,
                 red(f"{mine * 100 / total:.2f}" if total else "0.00") if d["members"] else BLANK, red("0"), red("0.00")])
    return _grid(["Category", "Equity shares", "Equity %", "Pref. shares", "Pref. %"], rows, [44, 16, 14, 14, 12])


def _attendance(d: Dict[str, Any]) -> Dict[str, Any]:
    """Who was entitled to attend each board meeting (appointed by then) and who did."""
    held = list(zip(d["meetings"], d["meeting_away"]))
    meetings, people = [], {x["name"]: [0, 0] for x in d["people"]}
    for day, away in held:
        when = _day(day)
        there = [x for x in d["people"] if not (when and _day(x["appointed"]) and _day(x["appointed"]) > when)]
        came = [x for x in there if x["name"] not in away]
        meetings.append((day, len(there), len(came)))
        for x in there:
            people[x["name"]][0] += 1
            people[x["name"]][1] += x["name"] not in away
    return {"meetings": meetings, "people": people}


def _percent(part: int, whole: int) -> str:
    return f"{part * 100 / whole:.2f}" if whole else BLANK


def _nil_table(head: List[str], widths: List[int]) -> str:
    return table([head, ["NIL"] + [""] * (len(head) - 1)], widths)


def mgt7a_form(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    details = d["details"]
    c = _capital(d, acc)
    fy_end = int(d["year_end"][-4:])
    agm = d["agm"]
    held = bool(agm) and _day(agm) is not None and _day(agm) <= date.today()
    opc = bool(re.search(r"\bOPC\b|ONE PERSON", d["name"]))
    n_members = len(d["members"])
    members = str(n_members) if n_members else ""
    turnover = _num((d["fin"] or {}).get("revenue"))
    worth = _net_worth(acc, 0)
    attendance = _attendance(d)
    signer = d["sign1"]
    previous_agm = _slash(d["aoc"].get("previous_agm_date", ""))
    office = ans(d["office"])
    females = _num(d["aoc"].get("female_members"))
    bodies = sum(1 for m in d["members"] if _BODY.search(m["name"]))

    def shares_table(kind: str, values: List[str], amounts: List[str]) -> str:
        return _grid(["Particulars", "Authorised capital", "Issued capital", "Subscribed capital", "Paid up capital"],
                     [[f"Total number of {kind} shares"] + values, [f"Total amount of {kind} shares (in rupees)"] + amounts], [32, 17, 17, 17, 17])

    number = [_count(c["auth_shares"])] + [_count(c["shares"], c["agrees"])] * 3
    amount = [_count(c["authorised"])] + [_count(c["paid"])] * 3
    face = _count(c["face"], False)

    out = [
        _head(d, "Form MGT-7A", "FORM NO. MGT-7A<br>Abridged Annual Return for OPCs and Small Companies",
              "[Pursuant to sub-section (1) of section 92 of the Companies Act, 2013 and sub-rule (1) of rule 11 of the Companies "
              "(Management and Administration) Rules, 2014]"),
        _part("I REGISTRATION AND OTHER DETAILS"),
        _ask([("i Corporate Identity Number (CIN)", ans(d["cin"])),
              ("ii (a) Financial year for which the annual return is being filed: From (DD/MM/YYYY)", ans(_slash(details.get("date_of_incorporation")) if d["first_year"] else f"01/04/{fy_end - 1}")),
              ("(b) To (DD/MM/YYYY)", ans(d["year_end"])), ("(c) Type of annual filing", _typed(d, "filing_type", "Original", True)),
              ("(d) SRN of MGT-7A / MGT-7 filed earlier for the same financial year", _typed(d, "earlier_srn", "NA", True))]),
        _grid(["iii Particulars", "As on filing date", "As on the financial year end date"],
              [["Name of the company", ans(d["name"]), ans(d["name"])], ["Registered office address", office, ans(d["office"], False)],
               ["Latitude details", _typed(d, "latitude"), _typed(d, "latitude")],
               ["Longitude details", _typed(d, "longitude"), _typed(d, "longitude")]], [26, 37, 37]),
        _ask([("(a) Photograph of the registered office showing external building and name", "Attach the photograph"),
              ("(b) Permanent Account Number (PAN) of the company", ans(details.get("pan"))),
              ("(c) e-mail ID of the company", ans(d["email"])), ("(d) Telephone number with STD code", _typed(d, "telephone")),
              ("(e) Website", _typed(d, "website", "-", True)),
              ("iv Date of Incorporation", ans(_slash(details.get("date_of_incorporation")))),
              ("v (a) Class of Company (as on the financial year end date)", ans("One Person Company" if opc else "Private", not opc)),
              ("(b) Category of the Company", _typed(d, "company_category", "Company limited by shares")),
              ("(c) Sub-category of the Company", _typed(d, "company_subcategory", "Non-government company")),
              ("vi Whether the form is filed for", ans("OPC" if opc else "Small Company", False)),
              ("vii Whether company is having share capital", _yes(True, c["paid"] is not None)),
              ("viii (a) Whether Annual General Meeting (AGM) held", _yes(True, held) if agm else BLANK),
              ("(b) If yes, date of AGM", ans(agm, held)), ("(c) Due date of AGM", ans(f"30/09/{fy_end}", not d["first_year"])),
              ("(d) Whether any extension for AGM granted", _typed(d, "agm_extension", "No")),
              ("(e) SRN of the GNL-1 application for extension", "NA"), ("(f) Extended due date of AGM", "NA"),
              ("(g) Reasons for not holding the AGM", "NA")]),
        _part("II PRINCIPAL BUSINESS ACTIVITIES OF THE COMPANY"),
    ]
    activity = [d["aoc"].get(k, "") for k in ("activity_group", "activity_group_desc", "activity_code", "activity_desc", "activity_turnover")]
    out.append(_ask([("i Number of business activities", ans("1") if any(activity) else red("0"))]))
    out.append(_grid(["S. No.", "Main activity group code", "Description of main activity group", "Business activity code",
                      "Description of business activity", "% of turnover"],
                     [["1"] + [ans(x) if x else ("-" if not any(activity) else BLANK) for x in activity]], [8, 14, 24, 14, 24, 16]))
    out += [
        _part("III PARTICULARS OF ASSOCIATE COMPANIES (INCLUDING JOINT VENTURES)"),
        _ask([("i Number of companies for which information is to be given", _typed(d, "associates", "0"))]),
        _part("IV SHARE CAPITAL, DEBENTURES AND OTHER SECURITIES OF THE COMPANY"),
        _caption("i (a) Equity share capital"),
        shares_table("equity", number, amount),
        _ask([("Number of classes", ans("1", False)), ("Class of shares", _typed(d, "share_class", "EQUITY")),
              ("Nominal value per share (in rupees)", face)]),
        _caption("(b) Preference share capital"),
        shares_table("preference", [red("0")] * 4, [red("0.00")] * 4),
        _ask([("(c) Total amount of unclassified shares", red("0"))]),
        _caption("(d) Break-up of paid-up share capital"),
        _break_up(c),
        _ask([("ii Details of share / debenture transfers since closure date of last financial year", _typed(d, "transfers", "Nil"))]),
        _caption("iii Debentures (outstanding as at the end of financial year)"),
        _ask([("(a) Non-convertible debentures: number of classes", _typed(d, "debentures_nc", "0")),
              ("(b) Partly convertible debentures: number of classes", red("0")),
              ("(c) Fully convertible debentures: number of classes", red("0")),
              ("iv Securities (other than shares and debentures)", red("0"))]),
        _part("V TURNOVER AND NET WORTH OF THE COMPANY (as defined in the Companies Act, 2013)"),
        _ask([("i Turnover", _count(turnover)), ("ii Net worth of the Company", _count(worth, acc.tallies[0]))]),
        _part("VI SHARE HOLDING PATTERN"),
        _caption("A Promoters"),
        _pattern(d, True),
        _ask([("Total number of shareholders (promoters)", ans(str(len(_sides(d)[True])), False) if members else BLANK)]),
        _caption("B Other than promoters"),
        _pattern(d, False),
        _ask([("Total number of shareholders (other than promoters)", red(str(len(_sides(d)[False])))),
              ("Total number of shareholders (promoters + other than promoters)", ans(members))]),
    ]
    male = None if females is None or not n_members else n_members - bodies - females
    out.append(_grid(["Break-up of total number of shareholders", "Number"],
                     [["1 Individual - Female", _count(females)], ["2 Individual - Male", _count(male, False)],
                      ["3 Individual - Transgender", red("0")], ["4 Other than individuals", ans(str(bodies), False) if n_members else BLANK],
                      ["<b>Total</b>", ans(members)]], [70, 30]))
    out += [
        _part("VII NUMBER OF PROMOTERS, MEMBERS, DEBENTURE HOLDERS"),
        _grid(["Details", "At the beginning of the year", "At the end of the year"],
              [["Promoters"] + [ans(str(len(_sides(d)[True])), False) if members else BLANK] * 2,
               ["Members (other than promoters)"] + [red(str(len(_sides(d)[False])))] * 2, ["Debenture holders", red("0"), red("0")]], [46, 27, 27]),
        _part("VIII MEETINGS OF MEMBERS / BOARD / COMMITTEES"),
        _caption("A Members' meetings"),
    ]
    if d["first_year"]:
        out.append(_ask([("Number of meetings held", red("0"))]))
    else:
        out += [_ask([("Number of meetings held", ans("1", False))]),
                _grid(["Type of meeting", "Date of meeting", "Members entitled to attend", "Members attended", "% of shares"],
                      [["Annual General Meeting", ans(previous_agm or f"30/09/{fy_end - 1}", bool(previous_agm)),
                        ans(members, False) if members else BLANK, ans(members, False) if members else BLANK, red("100")]], [30, 18, 18, 17, 17])]
    meetings = attendance["meetings"]
    out += [_caption("B Board meetings"),
            _ask([("Number of meetings held", ans(d["meeting_count"]))]),
            _grid(["S. No.", "Date of meeting", "Directors associated on the date", "Directors attended", "% of attendance"],
                  [[str(i), ans(day), ans(str(there)), ans(str(came)), ans(_percent(came, there))]
                   for i, (day, there, came) in enumerate(meetings, 1)] or [["1", BLANK, BLANK, BLANK, BLANK]], [10, 25, 25, 20, 20]),
            _caption("C Attendance of directors"),
            _grid(["DIN", "Name of the Director", "Meetings entitled", "Meetings attended", "Percent",
                   f"At AGM of {v(agm)}"],
                  [[ans(x["din"]), ans(x["name"]), ans(str(attendance["people"][x["name"]][0]) if meetings else ""),
                    ans(str(attendance["people"][x["name"]][1]) if meetings else ""),
                    ans(_percent(attendance["people"][x["name"]][1], attendance["people"][x["name"]][0]) if meetings else ""),
                    red("Yes") if held else BLANK] for x in d["people"]] or [[BLANK] * 6], [15, 27, 14, 14, 12, 18]),
            _part("IX REMUNERATION OF DIRECTORS"),
            _ask([("Remuneration to managing director, whole-time directors, manager and other directors", _typed(d, "remuneration", "Nil"))]),
            _part("X MATTERS RELATED TO CERTIFICATION OF COMPLIANCES AND DISCLOSURES"),
            _ask([("A Whether the company has made compliances and disclosures in respect of applicable provisions during the year",
                   _typed(d, "compliances", "Yes")), ("B If No, give reasons / observations", "NA")]),
            _part("XI PENALTY AND PUNISHMENT - DETAILS THEREOF"),
            _ask([("A Penalties / punishment imposed on company / directors / officers", _typed(d, "penalties", "Nil")),
                  ("B Compounding of offences", _typed(d, "compounding", "Nil"))]),
            _part("XII DETAILS OF SHAREHOLDER / DEBENTURE HOLDER"),
            _ask([("Number of shareholder / debenture holder", ans(members))]),
            _part("XIII ATTACHMENTS"),
            _ask([("(a) List of share holders, debenture holders", "List of shareholders"),
              # a small company at these figures still needs the company secretary's certificate (rule 11(2))
              ("(b) Optional attachment(s)", red("Form MGT-8: certificate of a company secretary in practice")
               if (c["paid"] or 0) >= 100_000_000 or (turnover or 0) >= 500_000_000 else "-")]),
            _part("XIV DECLARATION UNDER RULE 9(4) OF THE COMPANIES (MANAGEMENT AND ADMINISTRATION) RULES, 2014"),
            _ask([("(a) DIN / PAN / Membership number of Designated Person", ans(signer.get("din"), False)),
                  ("(b) Name of the Designated Person", ans(signer.get("name"), False))]),
            together(_part("Declaration"),
                     p(f"I am authorised by the Board of Directors of the Company vide resolution number {_typed(d, 'resolution_no')} dated "
                       f"{_typed(d, 'resolution_date', agm)} to sign this form and declare that all the requirements of the Companies "
                       "Act, 2013 and the rules made thereunder in respect of the subject matter of this form and matters incidental "
                       "thereto have been complied with. I further declare that:"),
                     p("1 Whatever is stated in this form and in the attachments thereto is true, correct and complete and no information "
                       "material to the subject matter of this form has been suppressed or concealed and is as per the original records "
                       "maintained by the company.<br>2 All the required attachments have been completely and legibly attached to this form."),
                     _ask([("To be digitally signed by", ans(signer.get("name"))),
                           ("Designation", ans("Director" if signer.get("name") else "")),
                           ("DIN of the Director", ans(signer.get("din")))])),
            ]
    return "".join(out)


# ── Form MGT-7 ─────────────────────────────────────────────────────────────────

CRORE = 10_000_000


def _holding(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A company among the shareholders with more than half the shares is the holding company."""
    total = sum(m["_n"] for m in d["members"])
    return [{"name": m["name"], "percent": m["_n"] * 100 / total} for m in d["members"]
            if total and m["_n"] * 2 > total and re.search(r"\b(PRIVATE|PVT|LIMITED|LTD|LLP)\b", m["name"])]


def _class_of(d: Dict[str, Any]) -> Tuple[str, bool]:
    kind = d["details"].get("company_type")
    if kind == "public":
        return "Public company", True
    return "Private company", kind == "private" or bool(re.search(r"\b(PRIVATE|PVT)\b", d["name"]))


def _changes(d: Dict[str, Any], start: date) -> List[Dict[str, Any]]:
    """Directors appointed during the year."""
    end = date(start.year + 1, 3, 31)
    return [x for x in d["people"] if _day(x["appointed"]) and start < _day(x["appointed"]) <= end]


def _holding_of(d: Dict[str, Any], name: str) -> float:
    return sum(m["_n"] for m in d["members"] if m["name"] == name)


def _board(d: Dict[str, Any], start: date) -> str:
    """Directors who hold shares are taken as promoters unless typed as not being one; all as executive."""
    others, total = _public(d), sum(m["_n"] for m in d["members"])
    new = {x["name"] for x in _changes(d, start)}
    promoter = [x for x in d["people"] if _holding_of(d, x["name"]) and x["name"] not in others]
    rest = [x for x in d["people"] if x not in promoter]

    def line(label: str, group: List[Dict[str, Any]], known: bool = True) -> List[str]:
        begun = sum(x["name"] not in new for x in group)
        share = sum(_holding_of(d, x["name"]) for x in group) * 100 / total if total else 0.0
        mark = (lambda v: red(v)) if known else (lambda v: v)
        return [label, mark(str(begun)), "0", mark(str(len(group))), "0", mark(f"{share:.2f}" if group else "0"), "0"]

    zero = ["0"] * 6
    rows = [line("<b>A Promoter</b>", promoter), line("<b>B Non-Promoter</b>", rest), line("i Non-Independent", rest), ["ii Independent"] + zero,
            ["<b>C Nominee Directors representing</b>"] + zero, ["i Banks and FIs"] + zero, ["ii Investing institutions"] + zero,
            ["iii Government"] + zero, ["iv Small shareholders"] + zero, ["v Others"] + zero, line("<b>Total</b>", d["people"], False)]
    return table([["Category", "Start: Exec.", "Start: Non-exec.", "End: Exec.", "End: Non-exec.", "% held: Exec.", "% held: Non-exec."]]
                 + rows, [34, 11, 11, 11, 11, 11, 11], aligns=["left"] + ["center"] * 6)


def mgt7_form(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    details = d["details"]
    c = _capital(d, acc)
    fy_end = int(d["year_end"][-4:])
    start = date(fy_end - 1, 4, 1)
    agm = d["agm"]
    held = bool(agm) and _day(agm) is not None and _day(agm) <= date.today()
    n_members = len(d["members"])
    members = str(n_members) if n_members else ""
    sides = _sides(d)
    promoters, others = (str(len(sides[True])), str(len(sides[False]))) if n_members else ("", "")
    turnover = _num((d["fin"] or {}).get("revenue"))
    worth = _net_worth(acc, 0)
    attendance = _attendance(d)
    signer = d["sign1"]
    previous_agm = _slash(d["aoc"].get("previous_agm_date", ""))
    klass, klass_sure = _class_of(d)
    holding = _holding(d)
    bodies = sum(1 for m in d["members"] if _BODY.search(m["name"]))
    females = _num(d["aoc"].get("female_members"))
    male = None if females is None or not n_members else n_members - bodies - females
    change = _changes(d, start)
    certifier = d["certifier"]
    needs_mgt8 = (c["paid"] or 0) >= 10 * CRORE or (turnover or 0) >= 50 * CRORE
    meetings = attendance["meetings"]

    def shares_table(kind: str, number: List[str], amount: List[str]) -> str:
        return _grid(["Particulars", "Authorised capital", "Issued capital", "Subscribed capital", "Paid up capital"],
                     [[f"Total number of {kind} shares"] + number, [f"Total amount of {kind} shares (in rupees)"] + amount], [32, 17, 17, 17, 17])

    number = [_count(c["auth_shares"])] + [_count(c["shares"], c["agrees"])] * 3
    amount = [_count(c["authorised"])] + [_count(c["paid"])] * 3
    face = _count(c["face"], False)

    out = [
        _head(d, "Form MGT-7", "FORM NO. MGT-7<br>Annual Return (other than OPCs and Small Companies)",
              "[Pursuant to sub-section (1) of section 92 of the Companies Act, 2013 and sub-rule (1) of rule 11 of the Companies "
              "(Management and Administration) Rules, 2014]"),
        _part("I REGISTRATION AND OTHER DETAILS"),
        _ask([("i Corporate Identity Number (CIN)", ans(d["cin"])),
              ("ii (a) Financial year for which the annual return is being filed: From (DD/MM/YYYY)",
               ans(_slash(details.get("date_of_incorporation")) if d["first_year"] else f"01/04/{fy_end - 1}")),
              ("(b) To (DD/MM/YYYY)", ans(d["year_end"])), ("(c) Type of annual filing", _typed(d, "filing_type", "Original", True)),
              ("(d) SRN of MGT-7 filed earlier for the same financial year", _typed(d, "earlier_srn", "NA", True))]),
        _grid(["iii Particulars", "As on filing date", "As on the financial year end date"],
              [["Name of the company", ans(d["name"]), ans(d["name"])], ["Registered office address", ans(d["office"]), ans(d["office"], False)],
               ["Latitude details", _typed(d, "latitude"), _typed(d, "latitude")],
               ["Longitude details", _typed(d, "longitude"), _typed(d, "longitude")]], [26, 37, 37]),
        _ask([("(a) Photograph of the registered office showing external building and name", "Attach the photograph"),
              ("(b) Permanent Account Number (PAN) of the company", ans(details.get("pan"))),
              ("(c) e-mail ID of the company", ans(d["email"])), ("(d) Telephone number with STD code", _typed(d, "telephone")),
              ("(e) Website", _typed(d, "website", "-", True)),
              ("iv Date of Incorporation", ans(_slash(details.get("date_of_incorporation")))),
              ("v (a) Class of Company (as on the financial year end date)", ans(klass, klass_sure)),
              ("(b) Category of the Company", _typed(d, "company_category", "Company limited by shares")),
              ("(c) Sub-category of the Company", _typed(d, "company_subcategory", "Indian Non-Government company")),
              ("vi Whether company is having share capital", _yes(True, c["paid"] is not None)),
              ("vii (a) Whether shares listed on recognized Stock Exchange(s)", _yes(False, klass_sure and klass.startswith("Private"))),
              ("viii Number of Registrar and Transfer Agent", _typed(d, "rta", "0")),
              ("ix (a) Whether Annual General Meeting (AGM) held", _yes(True, held) if agm else BLANK),
              ("(b) If yes, date of AGM", ans(agm, held)), ("(c) Due date of AGM", ans(f"30/09/{fy_end}", not d["first_year"])),
              ("(d) Whether any extension for AGM granted", _typed(d, "agm_extension", "No")),
              ("(e) SRN of the GNL-1 application for extension", "NA"), ("(f) Extended due date of AGM", "NA"),
              ("(g) Reasons for not holding the AGM", "NA")]),
        _part("II PRINCIPAL BUSINESS ACTIVITIES OF THE COMPANY"),
    ]
    activity = [d["aoc"].get(k, "") for k in ("activity_group", "activity_group_desc", "activity_code", "activity_desc", "activity_turnover")]
    out += [
        _ask([("i Number of business activities", ans("1") if any(activity) else red("1"))]),
        _grid(["S. No.", "Main activity group code", "Description of main activity group", "Business activity code",
               "Description of business activity", "% of turnover"],
              [["1"] + [ans(x) if x else BLANK for x in activity]], [8, 14, 24, 14, 24, 16]),
        _part("III PARTICULARS OF HOLDING, SUBSIDIARY AND ASSOCIATE COMPANIES (INCLUDING JOINT VENTURES)"),
        _ask([("i Number of companies for which information is to be given", _typed(d, "associates", str(len(holding))))]),
    ]
    if holding:
        out.append(_grid(["Name of the company", "CIN / FCRN", "Holding / Subsidiary / Associate / Joint Venture", "% of shares held"],
                         [[ans(x["name"]), _typed(d, "holding_cin"), red("Holding"), ans(f"{x['percent']:.2f}", False)] for x in holding],
                         [36, 28, 22, 14]))
    out += [
        _part("IV SHARE CAPITAL, DEBENTURES AND OTHER SECURITIES OF THE COMPANY"),
        _caption("i (a) Equity share capital"),
        shares_table("equity", number, amount),
        _ask([("Number of classes", ans("1", False))]),
        _grid([f"Class of shares: {_typed(d, 'share_class', 'EQUITY')}", "Authorised capital", "Issued capital", "Subscribed capital", "Paid up capital"],
              [["Number of equity shares"] + number, ["Nominal value per share (in rupees)"] + [face] * 4,
               ["Total amount of equity shares (in rupees)"] + amount], [32, 17, 17, 17, 17]),
        _caption("(b) Preference share capital"),
        shares_table("preference", [red("0")] * 4, [red("0.00")] * 4),
        _ask([("Number of classes", red("0")), ("(c) Unclassified share capital: total amount of unclassified shares", red("0"))]),
        _caption("(d) Break-up of paid-up share capital"),
        _break_up(c, full=True),
        _ask([("Shares held in dematerialised form (the rest are physical)", _typed(d, "demat_shares", "0")),
              ("ISIN of the equity shares of the company", _typed(d, "isin", "-", True)),
              ("ii Details of stock split / consolidation during the year (for each class of shares)", _typed(d, "stock_split", "0")),
              ("iii Details of shares / debentures transfers since closure date of last financial year", _typed(d, "transfers", "Nil"))]),
        _caption("iv Debentures (outstanding as at the end of financial year)"),
        _ask([("(a) Non-convertible debentures: number of classes", _typed(d, "debentures_nc", "0")),
              ("(b) Partly convertible debentures: number of classes", red("0")),
              ("(c) Fully convertible debentures: number of classes", red("0"))]),
        _grid(["(d) Summary of indebtedness", "Opening", "Increase", "Decrease", "Closing"],
              [[x] + [red("0.00")] * 4 for x in ("Non-convertible debentures", "Partly convertible debentures", "Fully convertible debentures", "<b>Total</b>")],
              [36, 16, 16, 16, 16]),
        _ask([("v Securities (other than shares and debentures)", red("0"))]),
        _part("V TURNOVER AND NET WORTH OF THE COMPANY (as defined in the Companies Act, 2013)"),
        _ask([("i Turnover", _count(turnover)), ("ii Net worth of the Company", _count(worth, acc.tallies[0]))]),
        _part("VI SHARE HOLDING PATTERN"),
        _caption("A Promoters"),
        _pattern(d, True),
        _ask([("Total number of shareholders (promoters)", ans(promoters, False))]),
        _caption("B Public / Other than promoters"),
        _pattern(d, False),
        _ask([("Total number of shareholders (other than promoters)", ans(others, False)),
              ("Total number of shareholders (Promoters + Public / Other than promoters)", ans(members))]),
        _grid(["Break-up of total number of shareholders", "Number"],
              [["1 Individual - Female", _count(females)], ["2 Individual - Male", _count(male, False)],
               ["3 Individual - Transgender", red("0")], ["4 Other than individuals", ans(str(bodies), False) if n_members else BLANK],
               ["<b>Total</b>", ans(members)]], [70, 30]),
        _ask([("C Details of Foreign institutional investors (FIIs) holding shares of the company", red("Nil"))]),
        _part("VII NUMBER OF PROMOTERS, MEMBERS, DEBENTURE HOLDERS"),
        _grid(["Details", "At the beginning of the year", "At the end of the year"],
              [["Promoters", ans(promoters, False), ans(promoters, False)], ["Members (other than promoters)", ans(others, False), ans(others, False)],
               ["Debenture holders", red("0"), red("0")]], [46, 27, 27]),
        _part("VIII DETAILS OF DIRECTORS AND KEY MANAGERIAL PERSONNEL"),
        _caption("A Composition of Board of Directors"),
        _board(d, start),
        _ask([("Number of Directors and Key managerial personnel (who is not director) as on the financial year end date",
               ans(str(len(d["people"])) if d["people"] else "", False))]),
        _caption("B (i) Details of directors and Key managerial personnel as on the closure of financial year"),
        _grid(["Name", "DIN / PAN", "Designation", "Number of equity shares held", "Date of cessation (after closure of the year)"],
              [[ans(x["name"]), ans(x["din"]), ans(x.get("designation") or "Director", bool(x.get("designation"))),
                ans(_fig(_holding_of(d, x["name"])), bool(d["members"])), "-"] for x in d["people"]] or [[BLANK] * 5], [32, 17, 21, 16, 14]),
        _ask([("B (ii) Particulars of change in director(s) and Key managerial personnel during the year", ans(str(len(change)), False))]),
    ]
    if change:
        out.append(_grid(["Name", "DIN / PAN", "Designation", "Appointed on", "Change"],
                         [[ans(x["name"]), ans(x["din"]), ans(x.get("designation") or "Director", bool(x.get("designation"))),
                           ans(x["appointed"]), red("Appointment")] for x in change], [29, 16, 19, 18, 18]))
    out += [
        _part("IX MEETINGS OF MEMBERS / CLASS OF MEMBERS / BOARD / COMMITTEES OF THE BOARD OF DIRECTORS"),
        _caption("A Members / class / requisitioned / NCLT / court convened meetings"),
    ]
    if d["first_year"]:
        out.append(_ask([("Number of meetings held", red("0"))]))
    else:
        out += [_ask([("Number of meetings held", ans("1", False))]),
                _grid(["Type of meeting", "Date of meeting", "Members entitled to attend", "Members attended", "% of shares"],
                      [["Annual General Meeting", ans(previous_agm or f"30/09/{fy_end - 1}", bool(previous_agm)),
                        ans(members, False), ans(members, False), red("100")]], [30, 18, 18, 17, 17])]
    out += [
        _caption("B Board meetings"),
        _ask([("Number of meetings held", ans(d["meeting_count"]))]),
        _grid(["S. No.", "Date of meeting", "Directors as on the date", "Directors attended", "% of attendance"],
              [[str(i), ans(day), ans(str(there)), ans(str(came)), ans(_percent(came, there))]
               for i, (day, there, came) in enumerate(meetings, 1)] or [["1", BLANK, BLANK, BLANK, BLANK]], [10, 25, 25, 20, 20]),
        _caption("C Committee meetings"),
        _ask([("Number of meetings held", _typed(d, "committee_meetings", "0"))]),
        _caption("D Attendance of directors"),
        _grid(["Name of the Director", "Bd. held", "Bd. came", "Bd. %", "Cttee held", "Cttee came", "Cttee %",
               f"At AGM of {v(agm)}"],
              [[ans(x["name"]), ans(str(attendance["people"][x["name"]][0]) if meetings else ""),
                ans(str(attendance["people"][x["name"]][1]) if meetings else ""),
                ans(_percent(attendance["people"][x["name"]][1], attendance["people"][x["name"]][0]) if meetings else ""),
                red("0"), red("0"), red("0"), red("Yes") if held else BLANK] for x in d["people"]] or [[BLANK] * 8],
              [23, 9, 9, 12, 9, 9, 9, 20]),
        _part("X REMUNERATION OF DIRECTORS AND KEY MANAGERIAL PERSONNEL"),
        _ask([("Remuneration", _typed(d, "remuneration", "Nil")),
              ("A Managing Director, Whole-time Directors and / or Manager", "-"), ("B CEO, CFO and Company secretary", "-"),
              ("C Other directors", "-")]),
        _part("XI MATTERS RELATED TO CERTIFICATION OF COMPLIANCES AND DISCLOSURES"),
        _ask([("A Whether the company has made compliances and disclosures in respect of applicable provisions of the Companies Act, "
               "2013 during the year", _typed(d, "compliances", "Yes")), ("B If No, give reasons / observations", "NA")]),
        _part("XII PENALTY AND PUNISHMENT - DETAILS THEREOF"),
        _ask([("A Penalties / punishment imposed on company / directors / officers", _typed(d, "penalties", "Nil")),
              ("B Compounding of offences", _typed(d, "compounding", "Nil"))]),
        _part("XIII DETAILS OF SHAREHOLDER / DEBENTURE HOLDER"),
        _ask([("Number of shareholder / debenture holder", ans(members))]),
        _part("XIV ATTACHMENTS"),
        _ask([("(a) List of share holders, debenture holders", "Details of shareholder or debenture holder (Excel)"),
              ("(b) Optional attachment(s)", _typed(d, "mgt_optional", "-", True))]),
        _part("XV COMPLIANCE OF SUB-SECTION (2) OF SECTION 92"),
    ]
    if needs_mgt8 or d["aoc"].get("certify_mgt7"):
        out.append(_ask([("Company secretary in whole time practice certifying the annual return (Form MGT-8)", ans(certifier.get("name"))),
                         ("Membership number (associate / fellow)", ans(certifier.get("mem_no"))),
                         ("Certificate of practice number", ans(certifier.get("cp_no"))),
                         ("Date and place", BLANK)]))
    else:
        out.append(p(red("Not applicable: not a listed company, paid-up capital below Rs. 10 crore and turnover below Rs. 50 crore.")))
    out += [
        _part("XVI DECLARATION UNDER RULE 9(4) OF THE COMPANIES (MANAGEMENT AND ADMINISTRATION) RULES, 2014"),
        _ask([("(a) DIN / PAN / Membership number of Designated Person", ans(signer.get("din"), False)),
              ("(b) Name of the Designated Person", ans(signer.get("name"), False))]),
        together(_part("Declaration"),
                 p(f"I am authorised by the Board of Directors of the Company vide resolution number {_typed(d, 'resolution_no')} dated "
                   f"{_typed(d, 'resolution_date', agm)} to sign this form and declare that all the requirements of the Companies "
                   "Act, 2013 and the rules made thereunder in respect of the subject matter of this form and matters incidental "
                   "thereto have been complied with. I further declare that:"),
                 p("1 Whatever is stated in this form and in the attachments thereto is true, correct and complete and no information "
                   "material to the subject matter of this form has been suppressed or concealed and is as per the original records "
                   "maintained by the company.<br>2 All the required attachments have been completely and legibly attached to this form."),
                 _ask([("To be digitally signed by", ans(signer.get("name"))),
                       ("Designation", ans("Director" if signer.get("name") else "")),
                       ("DIN of the Director", ans(signer.get("din"))),
                       ("Company secretary, or company secretary in practice where there is none: name", ans(certifier.get("name"))),
                       ("Membership number / certificate of practice number",
                        ans(" / ".join(x for x in (certifier.get("mem_no"), certifier.get("cp_no")) if x)))])),
    ]
    return "".join(out)


# ── Form MGT-8 ─────────────────────────────────────────────────────────────────

def mgt8_form(d: Dict[str, Any]) -> str:
    """The certificate of a company secretary in practice (rule 11(2)). Every point follows what is known of the company
    and is red until typed: the secretary certifies it only after seeing the registers and records."""
    acc = _Accounts(d)
    details = d["details"]
    c = _capital(d, acc)
    certifier = d["certifier"]
    kind = details.get("company_type")
    klass = {"section_8": "a company registered under section 8", "public": "a Public Limited company"}.get(kind, "a Private Limited company")
    since = d.get("auditor_since")
    rise = c["paid"] - c["before"] if c["paid"] is not None and c["before"] is not None else 0
    shares = ("The company has not issued or allotted any shares and there was no reduction of share capital or conversion of "
              "shares or securities during the period under review." if abs(rise) < 0.5 else
              f"The paid-up share capital {'increased' if rise > 0 else 'was reduced'} by Rs. {_fig(abs(rise))} during the period under "
              "review, in compliance with the provisions of the Act.")
    borrowed = sum(acc.balance(k, 0) or 0 for k in ("long_term_borrowings", "short_term_borrowings"))
    related = any(d["related"].values())
    # section 135 looks at the year before; where that is not filled, at this year
    profit = _num((d.get("prev") or {}).get("pbt")) or _num((d["fin"] or {}).get("pbt")) or 0
    sales = _num((d.get("prev") or {}).get("revenue")) or _num((d["fin"] or {}).get("revenue")) or 0
    csr = profit >= 50_000_000 or sales >= 10_000_000_000 or (_net_worth(acc, 0) or 0) >= 5_000_000_000
    if d["appointing"]:
        auditor = "The company has made appointment of auditor as per the provisions of section 139 of the Act."
    else:
        auditor = ("No appointment of auditor was due; the auditor appointed at the Annual General Meeting"
                   f"{f' held in {since}' if since else ''} continues in office as per section 139 of the Act.")
    points = [
        ("m8_class", f"The company is {klass} having share capital."),
        ("m8_registers", "The company has maintained all registers and records and made entries therein within the time prescribed."),
        ("m8_filings", "The company has filed all the forms and returns as stated in the annual return with the Registrar of Companies "
                       "within the prescribed time, and was not required to file any form with the Regional Director, Central "
                       "Government, the Tribunal, Court or other authorities."),
        ("m8_meetings", "The company has called, convened and held the meetings of the Board of Directors or its committees, if any, "
                        "and of the members on the dates stated in the annual return, with proper notice; the proceedings, including "
                        "circular resolutions and resolutions passed by postal ballot, if any, are recorded in the minute books and "
                        "registers kept for the purpose and signed."),
        ("m8_members_register", "There was no requirement to close the Register of Members."),
        ("m8_loans185", "As per the information provided, the company has not made any advance or loan to its directors or to persons, "
                        "firms or companies referred to in section 185 of the Act."),
        ("m8_related", "Contracts and arrangements with related parties were entered into as specified in section 188 of the Act."
                       if related else "The company has not entered into any contract or arrangement with related parties under section 188 of the Act."),
        ("m8_shares", shares),
        ("m8_abeyance", "There was no occasion to keep in abeyance the rights to dividend, rights shares and bonus shares pending "
                        "registration of transfer of shares."),
        ("m8_dividend", "The company has not declared any dividend and was not required to transfer any unpaid or unclaimed dividend or "
                        "other amount to the Investor Education and Protection Fund under section 125 of the Act."),
        ("m8_signing", f"The audited financial statements for the year ended on {d['year_end_mixed']} are signed as per section 134 of the "
                       "Act and the report of the directors is as per sub-sections (3), (4) and (5) thereof."),
        ("m8_auditor", auditor),
        ("m8_approvals", "There was no occasion to obtain approvals from the Central Government, Tribunal, Regional Director, Registrar, "
                         "Court or other authorities during the year under review."),
        ("m8_deposits", "The company has not accepted, renewed or repaid any deposits from the public during the financial year."),
        ("m8_borrowings", "The company has borrowings; charges, where required, were created or modified as per the provisions of the Act."
                          if borrowed else "The company has not borrowed money from banks or others and has not created or modified any charge."),
        ("m8_loans186", "The company has not made any loan or investment or given any guarantee or security under section 186 of the Act."),
        ("m8_moa", "The company has not altered its Memorandum of Association or Articles of Association during the year under review."),
        ("m8_csr", "The provisions of section 135 of the Act relating to Corporate Social Responsibility are applicable to the company "
                   "and it has complied with them, including spending or transfer of the unspent amount and the related disclosures."
                   if csr else "The provisions of section 135 of the Act relating to Corporate Social Responsibility are not applicable to "
                               "the company."),
    ]
    lines = "".join(f'<li style="text-align:justify;margin:0 0 4pt">{_typed(d, key, text_)}</li>' for key, text_ in points)
    cp, mem = certifier.get("cp_no"), certifier.get("mem_no")
    return "".join([
        _head(d, "Form MGT-8", "FORM NO. MGT-8<br>Certificate by a company secretary in practice",
              "[Pursuant to section 92(2) of the Companies Act, 2013 and rule 11(2) of the Companies (Management and "
              "Administration) Rules, 2014]"),
        p(f"I/We have examined the registers, records and books and papers of {ans(d['name'])} (CIN: {ans(d['cin'])}) having its "
          f"registered office at {ans(d['office'])}, as required to be maintained under the Companies Act, 2013 and the rules made "
          f"thereunder, for the financial year ended on {ans(d['year_end'])}. I hereby certify that:"),
        p("A. The Annual Return states the facts as at the close of the aforesaid financial year correctly and adequately."),
        p("B. During the aforesaid financial year the company has complied with the provisions of the Act and the rules made "
          "thereunder in respect of:", keep=True),
        f'<ul style="margin:0 0 10pt;padding-left:36pt">{lines}</ul>',
        p(b("C. Observation / Qualification"), "left", 4, keep=True),
        p(_typed(d, "m8_observation", "There were no observations or qualifications in respect of the above compliances.")),
        p(b("D. Certification"), "left", 4, keep=True),
        p("I further certify that the company has not committed any offence under the Act during the said financial year, "
          "except as mentioned above."),
        together(table([["Place: " + BLANK + "<br><br>Date: " + BLANK,
                         "Signature: " + BLANK + "<br><br>" + ans(certifier.get("name")) + "<br>PRACTISING COMPANY SECRETARY<br>"
                         "CP No.: " + ans(cp) + "<br>Membership No.: " + ans(mem) + "<br>UDIN: " + _typed(d, "m8_udin")]], [45, 55], head=0)),
    ])
